import AsyncStorage from '@react-native-async-storage/async-storage';
// The legacy API is the one Expo Go ships; the new object API needs a dev build.
import * as Calendar from 'expo-calendar/legacy';
import { useCallback, useEffect, useState } from 'react';
import { Platform } from 'react-native';

import type { EventItem } from './types';

const KEY = 'cal.deviceCalendars';

export type DeviceCalendar = { id: string; title: string; color: string; source: string; writable: boolean };
type Prefs = { enabled: boolean; hidden: string[] };

/** Apple Calendar lives on the phone (EventKit), so only iOS and Android can read it. */
export const deviceCalendarsSupported = Platform.OS === 'ios' || Platform.OS === 'android';

async function readPrefs(): Promise<Prefs> {
  try {
    const raw = await AsyncStorage.getItem(KEY);
    return raw ? { enabled: false, hidden: [], ...JSON.parse(raw) } : { enabled: false, hidden: [] };
  } catch {
    return { enabled: false, hidden: [] };
  }
}

async function writePrefs(prefs: Prefs) {
  await AsyncStorage.setItem(KEY, JSON.stringify(prefs));
}

/** Ask once for calendar access. Returns false if the person says no. */
export async function connectDeviceCalendars(): Promise<boolean> {
  if (!deviceCalendarsSupported) return false;
  const { status } = await Calendar.requestCalendarPermissionsAsync();
  const ok = status === 'granted';
  await writePrefs({ ...(await readPrefs()), enabled: ok });
  return ok;
}

export async function disconnectDeviceCalendars() {
  await writePrefs({ ...(await readPrefs()), enabled: false });
}

async function listCalendars(): Promise<DeviceCalendar[]> {
  const calendars = await Calendar.getCalendarsAsync(Calendar.EntityTypes.EVENT);
  return calendars.map((c) => ({
    id: c.id, title: c.title, color: c.color ?? '#AEC867',
    source: c.source?.name ?? 'iPhone', writable: !!c.allowsModifications,
  }));
}

/** The phone's calendars and the person's choices about them. */
export function useDeviceCalendars() {
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  const [calendars, setCalendars] = useState<DeviceCalendar[]>([]);

  const refresh = useCallback(async () => {
    const next = await readPrefs();
    if (next.enabled) {
      const { status } = await Calendar.getCalendarPermissionsAsync();
      if (status !== 'granted') next.enabled = false;
    }
    setPrefs(next);
    setCalendars(next.enabled ? await listCalendars().catch(() => []) : []);
  }, []);

  useEffect(() => {
    // Reading saved prefs is an outside system; the state update lands later.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (deviceCalendarsSupported) refresh();
  }, [refresh]);

  async function setVisible(id: string, visible: boolean) {
    const current = prefs ?? (await readPrefs());
    const hidden = visible ? current.hidden.filter((h) => h !== id) : [...new Set([...current.hidden, id])];
    const next = { ...current, hidden };
    setPrefs(next);
    await writePrefs(next);
  }

  return { enabled: !!prefs?.enabled, ready: prefs !== null, hidden: prefs?.hidden ?? [], calendars, refresh, setVisible };
}

/** Events from the phone's visible calendars, shaped like Cal's own. View only for now. */
export async function deviceEvents(from: Date, to: Date): Promise<EventItem[]> {
  if (!deviceCalendarsSupported) return [];
  const prefs = await readPrefs();
  if (!prefs.enabled) return [];
  const { status } = await Calendar.getCalendarPermissionsAsync();
  if (status !== 'granted') return [];
  const calendars = (await listCalendars()).filter((c) => !prefs.hidden.includes(c.id));
  if (!calendars.length) return [];
  const byId = new Map(calendars.map((c) => [c.id, c]));
  const events = await Calendar.getEventsAsync(calendars.map((c) => c.id), from, to);
  return events.map((e) => {
    const calendar = byId.get(e.calendarId);
    return {
      id: `device:${e.id}:${String(e.startDate)}`,
      kind: 'event' as const,
      title: e.title || 'Busy',
      description: e.notes ?? '',
      location: e.location ?? '',
      start: new Date(e.startDate).toISOString(),
      end: new Date(e.endDate).toISOString(),
      allDay: !!e.allDay,
      timezone: e.timeZone ?? '',
      color: calendar?.color ?? '#AEC867',
      origin: 'apple',
      source: { type: 'device', calendarId: e.calendarId, calendarName: calendar?.title ?? 'iPhone', writable: false },
    };
  });
}
