import { getCalendars } from 'expo-localization';

/** The phone's time zone, so travel never leaves Lately on the wrong clock. */
export function deviceTimeZone(): string {
  return getCalendars()[0]?.timeZone ?? Intl.DateTimeFormat().resolvedOptions().timeZone ?? 'America/Toronto';
}

/** YYYY-MM-DD for a Date in the device's local time. */
export function isoDate(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

export function startOfWeek(date: Date): Date {
  const start = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  start.setDate(start.getDate() - start.getDay());
  return start;
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

export function formatRange(start: string, end: string, allDay: boolean): string {
  if (allDay) return 'All day';
  return `${formatTime(start)} – ${formatTime(end)}`;
}

export function formatDay(date: Date): string {
  return date.toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' });
}

/** Local ISO 8601 with offset, the shape the backend expects for times. */
export function localIso(date: Date): string {
  const pad = (n: number) => String(Math.trunc(Math.abs(n))).padStart(2, '0');
  const offset = -date.getTimezoneOffset();
  const sign = offset >= 0 ? '+' : '-';
  return `${isoDate(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}:00${sign}${pad(offset / 60)}:${pad(offset % 60)}`;
}

/** The local day an event starts on. All-day events are plain dates. */
export function dayOf(iso: string): string {
  return iso.length === 10 ? iso : isoDate(new Date(iso));
}

/** A plain date as local noon, so no time zone can move it to another day. */
export function fromIsoDate(day: string): Date {
  return new Date(`${day}T12:00:00`);
}

/** "9", "9:30 am", "2pm" or "14:00" as minutes after midnight; null if it isn't a time. */
export function parseTime(text: string): number | null {
  const match = /^\s*(\d{1,2})(?:[:.]?(\d{2}))?\s*([ap])?\.?\s*m?\.?\s*$/i.exec(text);
  if (!match) return null;
  let hour = Number(match[1]);
  const minute = Number(match[2] ?? 0);
  const half = match[3]?.toLowerCase();
  if (minute > 59 || hour > 23 || (half && (hour < 1 || hour > 12))) return null;
  if (half) hour = (hour % 12) + (half === 'p' ? 12 : 0);
  return hour * 60 + minute;
}

export function atMinutes(day: Date, minutes: number): Date {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate(), 0, minutes);
}

/** Tonight at 11:59 PM, the default due time for a task added "for today". */
export function endOfToday(): Date {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59);
}
