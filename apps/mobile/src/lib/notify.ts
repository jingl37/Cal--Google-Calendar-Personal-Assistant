import Constants from 'expo-constants';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect } from 'react';
import { Platform } from 'react-native';

import { api } from './api';
import type { Profile, TaskItem } from './types';

const TAG = 'cal';
const supported = Platform.OS === 'ios' || Platform.OS === 'android';

if (supported) {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: false, shouldSetBadge: false }),
  });
}

export async function notificationsAllowed(): Promise<boolean> {
  if (!supported) return false;
  return (await Notifications.getPermissionsAsync()).granted;
}

/** Ask once, at a moment that explains why (setup, or turning Reminders on). */
export async function askForNotifications(): Promise<boolean> {
  if (!supported) return false;
  const current = await Notifications.getPermissionsAsync();
  if (current.granted) return true;
  if (!current.canAskAgain) return false;
  return (await Notifications.requestPermissionsAsync()).granted;
}

/** Give the server this phone's push token. Expo Go can't always get one; that's fine. */
export async function registerDevice() {
  if (!supported || !(await notificationsAllowed())) return;
  try {
    const projectId = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
    if (!projectId) return;
    const { data } = await Notifications.getExpoPushTokenAsync({ projectId });
    await api('/api/devices', { method: 'POST', body: { token: data, platform: Platform.OS } });
  } catch {
    // No push token in this build: local reminders still work.
  }
}

function minutes(hhmm: string | undefined, fallback: number): number {
  if (!hhmm) return fallback;
  const [h, m] = hhmm.split(':').map(Number);
  return Number.isFinite(h) ? h * 60 + (m || 0) : fallback;
}

function inQuiet(at: number, start: number, end: number): boolean {
  return start <= end ? at >= start && at < end : at >= start || at < end;
}

/**
 * Plan the phone's local reminders from the profile and open to-dos:
 * the morning brief, the evening "Did you finish?" check-in, and a nudge
 * 15 minutes before any to-do with a time. Quiet hours hold them all.
 */
export async function syncReminders(profile: Profile, tasks: TaskItem[]) {
  if (!supported || !(await notificationsAllowed())) return;
  const scheduled = await Notifications.getAllScheduledNotificationsAsync();
  await Promise.all(scheduled.filter((n) => n.content.data?.tag === TAG)
    .map((n) => Notifications.cancelScheduledNotificationAsync(n.identifier)));
  if (!profile.reminders) return;

  const quietStart = minutes(profile.quiet_start, 21 * 60);
  const quietEnd = minutes(profile.quiet_end, 8 * 60);
  const brief = minutes(profile.morning_brief_time?.slice(0, 5), 8 * 60);
  // The check-in lands an hour before quiet hours, or at 8 PM.
  const checkIn = inQuiet(20 * 60, quietStart, quietEnd) ? (quietStart - 60 + 1440) % 1440 : 20 * 60;

  const daily = (at: number, title: string, body: string, url: string) => Notifications.scheduleNotificationAsync({
    content: { title, body, data: { tag: TAG, url } },
    trigger: { type: Notifications.SchedulableTriggerInputTypes.DAILY, hour: Math.floor(at / 60), minute: at % 60 },
  });

  await daily(brief, 'Good morning!', 'Dado has your day ready.', '/');
  await daily(checkIn, 'Did you finish?', 'Check off today\u2019s to-dos or move the rest to tomorrow.', '/todo');

  const now = Date.now();
  for (const task of tasks) {
    if (task.status !== 'open' || !task.due || task.due.length <= 10) continue;
    const at = new Date(task.due).getTime() - 15 * 60_000;
    const local = new Date(at);
    if (at <= now || inQuiet(local.getHours() * 60 + local.getMinutes(), quietStart, quietEnd)) continue;
    await Notifications.scheduleNotificationAsync({
      content: { title: task.title, body: 'Coming up in 15 minutes.', data: { tag: TAG, url: '/todo' } },
      trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: local },
    });
  }
}

/** Tapping a reminder opens the screen it is about. */
export function useNotificationRouting() {
  useEffect(() => {
    if (!supported) return;
    const open = (response: Notifications.NotificationResponse | null) => {
      const url = response?.notification.request.content.data?.url;
      if (typeof url === 'string') router.navigate(url as never);
    };
    Notifications.getLastNotificationResponseAsync().then(open).catch(() => {});
    const sub = Notifications.addNotificationResponseReceivedListener(open);
    return () => sub.remove();
  }, []);
}
