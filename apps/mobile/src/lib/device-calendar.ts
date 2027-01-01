import AsyncStorage from '@react-native-async-storage/async-storage';
// The legacy API is the one Expo Go ships; the new object API needs a dev build.
import * as Calendar from 'expo-calendar/legacy';
import { useCallback, useEffect, useState } from 'react';
import { Platform } from 'react-native';

import { api } from './api';
import { addDays, isoDate } from './time';
import type { EventItem } from './types';

const KEY = 'cal.deviceCalendars';
const SENT_KEY = 'cal.deviceCalendars.sent';
const SEND_BACK = 7;
const SEND_AHEAD = 90;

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

/** Stop showing them, and remove Lately's copy from the server. */
export async function disconnectDeviceCalendars() {
  await writePrefs({ ...(await readPrefs()), enabled: false });
  await AsyncStorage.removeItem(SENT_KEY);
  await api('/api/accounts/device', { method: 'DELETE' });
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

/**
 * Send the visible calendars' events to Lately, so Nico can plan around them and
 * the website shows them. Hidden calendars never leave the phone. Skips the
 * upload when nothing changed since the last one.
 */
export async function sendDeviceEvents(): Promise<void> {
  if (!deviceCalendarsSupported) return;
  const prefs = await readPrefs();
  if (!prefs.enabled) return;
  const { status } = await Calendar.getCalendarPermissionsAsync();
  if (status !== 'granted') return;
  const today = new Date();
  const from = addDays(new Date(today.getFullYear(), today.getMonth(), today.getDate()), -SEND_BACK);
  const to = addDays(from, SEND_BACK + SEND_AHEAD);
  const calendars = (await listCalendars()).filter((c) => !prefs.hidden.includes(c.id));
  const events = calendars.length ? await Calendar.getEventsAsync(calendars.map((c) => c.id), from, to) : [];
  const body = {
    start: from.toISOString(),
    end: to.toISOString(),
    calendars: calendars.map((c) => ({
      id: c.id, name: c.title, color: /^#[0-9a-f]{6}$/i.test(c.color) ? c.color : c.color.slice(0, 7).padEnd(7, '0'),
      events: events.filter((e) => e.calendarId === c.id).map((e) => ({
        id: e.id, title: (e.title || 'Busy').slice(0, 500), all_day: !!e.allDay,
        ...allDayOrTimes(e), location: (e.location ?? '').slice(0, 1000), notes: (e.notes ?? '').slice(0, 8000), timezone: e.timeZone ?? '',
      })),
    })),
  };
  const fingerprint = JSON.stringify(body);
  if ((await AsyncStorage.getItem(SENT_KEY)) === hash(fingerprint)) return;
  await api('/api/accounts/device/events', { method: 'POST', body });
  await AsyncStorage.setItem(SENT_KEY, hash(fingerprint));
}

/** All-day events as dates, ending the day after; the phone ends them just before midnight. */
function allDayOrTimes(e: { startDate: string | Date; endDate: string | Date; allDay: boolean }): { start: string; end: string } {
  const start = new Date(e.startDate);
  const end = new Date(e.endDate);
  if (!e.allDay) return { start: start.toISOString(), end: end.toISOString() };
  const last = new Date(Math.max(start.getTime(), end.getTime() - 1000));
  return { start: isoDate(start), end: isoDate(addDays(last, 1)) };
}

/** A short fingerprint, only to notice changes. */
function hash(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i += 1) h = ((h * 33) ^ text.charCodeAt(i)) >>> 0;
  return `${text.length}:${h}`;
}

/**
 * Events from the phone's visible calendars, shaped like Lately's own. Null when
 * they aren't switched on here, so Lately's saved copy can be shown instead.
 */
export async function deviceEvents(from: Date, to: Date): Promise<EventItem[] | null> {
  if (!deviceCalendarsSupported) return null;
  const prefs = await readPrefs();
  if (!prefs.enabled) return null;
  const { status } = await Calendar.getCalendarPermissionsAsync();
  if (status !== 'granted') return null;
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
      ...allDayOrTimes(e),
      allDay: !!e.allDay,
      timezone: e.timeZone ?? '',
      color: calendar?.color ?? '#AEC867',
      origin: 'apple',
      source: { type: 'device', calendarId: e.calendarId, calendarName: calendar?.title ?? 'iPhone', writable: false },
    };
  });
}
