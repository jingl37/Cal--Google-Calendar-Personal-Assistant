import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { RefreshControl, StyleSheet, Text, View } from 'react-native';

import { brain, useScreenMood } from '@/components/dado/brain';
import { Icon } from '@/components/icons';
import { Card, Confirm, Notice, RoundButton, Screen, Sheet, SheetRow, Tap } from '@/components/ui';
import { WeekStrip } from '@/components/week-strip';
import { api, ApiError, query } from '@/lib/api';
import { deviceEvents } from '@/lib/device-calendar';
import { useLayout } from '@/lib/layout';
import { addDays, dayOf, deviceTimeZone, formatDay, formatRange, formatTime, fromIsoDate, isoDate, startOfWeek } from '@/lib/time';
import type { Agenda, EventItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useSwipe } from '@/lib/use-swipe';
import { useUndo } from '@/lib/undo';

const HOUR = 60;
const TONES = [[palette.lime, palette.text], [palette.limeSoft, palette.text], [palette.text, palette.white]] as const;

/** Every local day an event touches; an all-day end date is the day after. */
function daysOf(event: EventItem): string[] {
  const first = fromIsoDate(dayOf(event.start));
  const end = event.allDay ? addDays(fromIsoDate(event.end.slice(0, 10)), -1) : fromIsoDate(isoDate(new Date(new Date(event.end).getTime() - 1)));
  const days = [isoDate(first)];
  for (let day = addDays(first, 1); isoDate(day) <= isoDate(end) && days.length < 60; day = addDays(day, 1)) days.push(isoDate(day));
  return days;
}

function hours(iso: string): number {
  const d = new Date(iso);
  return d.getHours() + d.getMinutes() / 60;
}

/** Side-by-side columns for events that overlap, like any calendar app. */
function layout(events: EventItem[], day: string) {
  const placed: { event: EventItem; col: number; cols: number; start: number; end: number }[] = [];
  let cluster: typeof placed = [];
  let clusterEnd = -1;
  const flush = () => {
    const cols = Math.max(1, ...cluster.map((p) => p.col + 1));
    cluster.forEach((p) => { p.cols = cols; });
    cluster = [];
  };
  for (const event of [...events].sort((a, b) => Date.parse(a.start) - Date.parse(b.start))) {
    // An event that runs past midnight is cut at the edges of this day.
    const start = dayOf(event.start) < day ? 0 : hours(event.start);
    const end = Math.max(start + 0.5, dayOf(event.end) > day ? 24 : hours(event.end));
    if (start >= clusterEnd) flush();
    const used = new Set(cluster.filter((p) => p.end > start).map((p) => p.col));
    let col = 0;
    while (used.has(col)) col += 1;
    const item = { event, col, cols: 1, start, end };
    cluster.push(item);
    placed.push(item);
    clusterEnd = Math.max(clusterEnd, end);
  }
  flush();
  return placed;
}

export default function CalendarScreen() {
  const { toast } = useUndo();
  const timezone = deviceTimeZone();
  // A long month name doesn't fit next to the buttons on a phone.
  const { medium } = useLayout();
  const [view, setView] = useState<'week' | 'month'>('week');
  const [selected, setSelected] = useState(() => new Date());
  const [open, setOpen] = useState<EventItem | null>(null);
  const [confirming, setConfirming] = useState<EventItem | null>(null);
  const [whole, setWhole] = useState(false);

  const monthStart = new Date(selected.getFullYear(), selected.getMonth(), 1);
  const monthDays = new Date(selected.getFullYear(), selected.getMonth() + 1, 0).getDate();
  const from = view === 'week' ? startOfWeek(selected) : monthStart;
  const agenda = useApi<Agenda>(`/api/agenda${query({ date: isoDate(from), days: view === 'week' ? 7 : monthDays, timezone })}`);

  const rangeDays = view === 'week' ? 7 : monthDays;
  const rangeKey = `${isoDate(from)}:${rangeDays}`;
  const [phone, setPhone] = useState<{ key: string; events: EventItem[] | null }>({ key: '', events: null });
  useEffect(() => {
    // Calendars on this phone (Apple Calendar) are read here, fresher than the copy Cal keeps.
    let live = true;
    const [start, days] = rangeKey.split(':');
    const begin = new Date(`${start}T00:00:00`);
    deviceEvents(begin, addDays(begin, Number(days))).then((list) => { if (live) setPhone({ key: rangeKey, events: list }); }).catch(() => {});
    return () => { live = false; };
  }, [rangeKey, agenda.data]);

  const local = phone.key === rangeKey ? phone.events : null;
  const saved = (agenda.data?.items ?? []).filter((i): i is EventItem => i.kind === 'event' && !(local && i.source.type === 'device'));
  // A Google calendar that is also on the iPhone would show everything twice.
  const same = (e: EventItem) => `${e.title}|${Date.parse(e.start)}|${Date.parse(e.end)}`;
  const known = new Set(saved.map(same));
  const events = [...saved, ...(local ?? []).filter((e) => !known.has(same(e)))];
  const counts = new Map<string, number>();
  events.forEach((e) => daysOf(e).forEach((d) => counts.set(d, (counts.get(d) ?? 0) + 1)));
  const dayEvents = events.filter((e) => daysOf(e).includes(isoDate(selected)));
  const timedEvents = dayEvents.filter((e) => !e.allDay);
  const placed = layout(timedEvents, isoDate(selected));
  const clash = placed.some((p) => p.cols > 1);

  const screenMood = clash ? 'clash' : agenda.data && dayEvents.length === 0 ? 'happy' : null;
  useScreenMood(screenMood);

  async function remove(event: EventItem, series: boolean) {
    setConfirming(null);
    if (event.source.type === 'device') return;
    const account = event.source.type === 'cal' ? 'cal' : event.source.accountId;
    try {
      const result = await api<{ action_id: string | null }>(
        `/api/events/${encodeURIComponent(event.id)}${query({ account_id: account, calendar_id: event.source.calendarId, series: series ? 'true' : undefined })}`,
        { method: 'DELETE' });
      brain.play(['nope', 0]);
      agenda.reload();
      toast({ message: `Deleted "${event.title}"`, actionIds: result.action_id ? [result.action_id] : [], onUndone: agenda.reload });
    } catch (error) {
      toast({ message: error instanceof ApiError ? error.message : "Couldn't delete that." });
    }
  }

  const first = placed.length ? Math.floor(Math.min(...placed.map((p) => p.start))) : 9;
  const last = placed.length ? Math.ceil(Math.max(...placed.map((p) => p.end))) : 17;
  const startHour = Math.max(0, Math.min(9, first));
  const endHour = Math.min(24, Math.max(17, last));
  const now = new Date();
  const nowHour = now.getHours() + now.getMinutes() / 60;
  const showNow = isoDate(now) === isoDate(selected) && nowHour >= startHour && nowHour <= endHour;

  return (
    <Screen
      title={selected.toLocaleDateString([], { month: medium ? 'long' : 'short' })}
      right={
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <View accessibilityRole="radiogroup" style={styles.segment}>
          {(['week', 'month'] as const).map((v) => (
            <Tap key={v} role="tab" selected={view === v} label={v === 'week' ? 'Week' : 'Month'} onPress={() => setView(v)}
              style={[styles.segmentButton, view === v && { backgroundColor: palette.text }]}>
              <Text style={[type.strong, { fontSize: 15, color: view === v ? palette.white : palette.text }]}>{v === 'week' ? 'Week' : 'Month'}</Text>
            </Tap>
          ))}
        </View>
        <RoundButton label="Add an event" onPress={() => router.push({ pathname: '/event', params: { day: isoDate(selected) } })}><Icon name="plus" size={24} weight={2.6} /></RoundButton>
        </View>
      }
      refreshControl={<RefreshControl refreshing={agenda.loading && !!agenda.data} onRefresh={agenda.reload} tintColor={palette.text} />}>
      {view === 'week' ? (
        <>
          <WeekStrip selected={selected} onSelect={setSelected} busy={new Set(counts.keys())} />
          {agenda.error ? <Notice tone="danger" text={agenda.error} /> : null}
          {dayEvents.filter((e) => e.allDay).map((e) => (
            <Tap key={e.id} label={`${e.title}, all day`} onPress={() => setOpen(e)} style={styles.allDay}>
              <Text style={[type.strong, { color: palette.text }]} numberOfLines={1}>{e.title}</Text>
              <Text style={[type.caption, { color: palette.text }]}>All day</Text>
            </Tap>
          ))}
          <View style={{ height: (endHour - startHour) * HOUR + 12, marginTop: 8 }}>
            {Array.from({ length: endHour - startHour + 1 }, (_, i) => startHour + i).map((h) => (
              <View key={h} style={[styles.hourLine, { top: (h - startHour) * HOUR }]}>
                <Text style={styles.hourLabel}>{h === 12 ? 'Noon' : h === 0 || h === 24 ? '12 AM' : h === startHour ? `${((h + 11) % 12) + 1} ${h < 12 ? 'AM' : 'PM'}` : `${((h + 11) % 12) + 1}`}</Text>
                <View style={{ flex: 1, height: 1, backgroundColor: palette.line }} />
              </View>
            ))}
            {placed.map((p, i) => {
              const [bg, fg] = TONES[i % TONES.length];
              const top = (p.start - startHour) * HOUR + 2;
              const height = Math.max(40, (p.end - p.start) * HOUR - 3);
              return (
                <View key={p.event.id} style={{ position: 'absolute', top, height, left: `${0}%`, right: 0, paddingLeft: 56 }} pointerEvents="box-none">
                  <View style={{ flex: 1, flexDirection: 'row' }} pointerEvents="box-none">
                    <View style={{ flex: p.col }} pointerEvents="none" />
                    <Tap label={`${p.event.title}, ${formatRange(p.event.start, p.event.end, false)}`} onPress={() => setOpen(p.event)}
                      style={[styles.block, { backgroundColor: bg, flex: 1, height }]}>
                      <Text style={[type.strong, { color: fg, fontWeight: '700', flexShrink: 1 }]} numberOfLines={height > 64 ? 2 : 1}>{p.event.title}</Text>
                      {p.cols === 1 ? <Text style={[type.caption, { fontSize: 14, color: fg }]}>{formatTime(p.event.start)}</Text> : null}
                    </Tap>
                    <View style={{ flex: p.cols - p.col - 1 }} pointerEvents="none" />
                  </View>
                </View>
              );
            })}
            {showNow && (
              <View pointerEvents="none" style={[styles.nowLine, { top: (nowHour - startHour) * HOUR }]}>
                <View style={styles.nowDot} />
                <View style={{ flex: 1, height: 2, backgroundColor: palette.text }} />
              </View>
            )}
            {agenda.data && dayEvents.length === 0 && (
              <View style={[styles.free, { top: HOUR + 3 }]}>
                <Text style={[type.strong, { color: palette.text, fontWeight: '700' }]}>Nothing planned. Enjoy it!</Text>
              </View>
            )}
          </View>
          {clash ? <Notice text="Two things overlap on this day. Tap one to move it, or ask Dado." /> : null}
          {agenda.data && events.length === 0 && (
            <Tap label="Add your class schedule" hint="Pick a photo, screenshot or PDF" onPress={() => router.push('/import')} style={styles.importRow}>
              <View style={styles.importIcon}><Icon name="camera" /></View>
              <View style={{ flex: 1 }}>
                <Text style={[type.strong, { color: palette.text }]}>Add your class schedule</Text>
                <Text style={[type.small, { color: palette.textMuted }]}>Snap your timetable or syllabus and Dado fills your week</Text>
              </View>
              <Icon name="arrow" size={20} color={palette.textMuted} />
            </Tap>
          )}
        </>
      ) : (
        <MonthGrid month={monthStart} selected={selected} counts={counts} onSelect={setSelected}
          onMonth={(delta) => setSelected(new Date(selected.getFullYear(), selected.getMonth() + delta, 1))}>
          <Card style={{ minHeight: 140 }}>
            <Text style={[type.heading, { color: palette.text, marginBottom: 4 }]}>
              {isoDate(selected) === isoDate(now) ? 'Today' : formatDay(selected)}{clash ? ', double-booked' : ''}
            </Text>
            {dayEvents.length === 0 && agenda.data ? <Text style={[type.body, { fontSize: 18, color: palette.text, marginTop: 8 }]}>Nothing planned. Enjoy it!</Text> : null}
            {dayEvents.map((e) => (
              <Tap key={e.id} label={e.title} onPress={() => setOpen(e)} style={styles.monthRow}>
                <Text numberOfLines={1} style={[type.strong, { width: 86, color: palette.text, fontWeight: '700' }]}>{e.allDay ? 'All day' : formatTime(e.start)}</Text>
                <Text style={[type.body, { flex: 1, color: palette.text }]} numberOfLines={1}>{e.title}</Text>
              </Tap>
            ))}
          </Card>
        </MonthGrid>
      )}

      <Sheet visible={!!open} onClose={() => setOpen(null)} title={open?.title}>
        {open && (
          <View style={{ gap: 4 }}>
            <Detail icon="clock" text={`${formatDay(fromIsoDate(dayOf(open.start)))}, ${formatRange(open.start, open.end, open.allDay)}`} />
            {open.location ? <Detail icon="pin" text={open.location} /> : null}
            <Detail icon="calendar" text={sourceLabel(open)} />
            <View style={{ height: space.md }} />
            {open.source.writable && (
              <>
                <SheetRow icon={<Icon name="edit" />} label="Edit event" detail={open.repeats ? 'Changes only this one' : undefined}
                  onPress={() => { const e = open; setOpen(null); router.push({ pathname: '/event', params: { event: JSON.stringify(e) } }); }} />
                <SheetRow icon={<Icon name="sparkle" />} label="Ask Dado to move it"
                  onPress={() => { const t = open.title; setOpen(null); router.push({ pathname: '/chat', params: { prompt: `Move "${t}" on ${formatDay(selected)} to another good time.` } }); }} />
              </>
            )}
            {open.source.writable && (
              <SheetRow icon={<Icon name="trash" color={palette.danger} />} label={open.repeats ? 'Delete only this one' : 'Delete event'} tone="danger"
                onPress={() => { const e = open; setOpen(null); setWhole(false); setTimeout(() => setConfirming(e), 250); }} />
            )}
            {open.source.writable && open.repeats && (
              <SheetRow icon={<Icon name="trash" color={palette.danger} />} label="Delete every one" detail="Past and future" tone="danger"
                onPress={() => { const e = open; setOpen(null); setWhole(true); setTimeout(() => setConfirming(e), 250); }} />
            )}
          </View>
        )}
      </Sheet>
      <Confirm visible={!!confirming} title={whole ? `Delete every "${confirming?.title}"?` : `Delete "${confirming?.title}"?`}
        body={confirming?.source.type === 'google' ? 'It is removed from Google Calendar too. You can undo for a few seconds.' : 'You can undo this for a few seconds after.'}
        confirmLabel={whole ? 'Delete every one' : 'Delete event'} onConfirm={() => confirming && remove(confirming, whole)} onCancel={() => setConfirming(null)} />
    </Screen>
  );
}

function sourceLabel(event: EventItem): string {
  const s = event.source;
  if (s.type === 'cal') return 'Cal';
  if (s.type === 'device') return `${s.calendarName} · Apple Calendar (view only)`;
  return [s.accountLabel, s.calendarName].filter(Boolean).join(' · ') + (s.writable ? '' : ' (view only)');
}

function Detail({ icon, text }: { icon: 'clock' | 'pin' | 'calendar'; text: string }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 36 }}>
      <Icon name={icon} size={20} color={palette.textMuted} />
      <Text style={[type.body, { color: palette.text, flex: 1 }]}>{text}</Text>
    </View>
  );
}

function MonthGrid({ month, selected, counts, onSelect, onMonth, children }: {
  month: Date;
  selected: Date;
  counts: Map<string, number>;
  onSelect: (day: Date) => void;
  onMonth: (delta: number) => void;
  children: React.ReactNode;
}) {
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const lead = month.getDay();
  const today = isoDate(new Date());
  const swipe = useSwipe(onMonth);

  return (
    <View style={{ gap: 10 }}>
      <View {...swipe} accessibilityHint="Swipe left or right to change the month">
        <View style={styles.grid}>
          {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((d, i) => (
            <Text key={i} style={[styles.cell, styles.weekday]}>{d}</Text>
          ))}
          {Array.from({ length: lead }, (_, i) => <View key={`b${i}`} style={styles.cell} />)}
          {Array.from({ length: days }, (_, i) => {
            const day = addDays(month, i);
            const key = isoDate(day);
            const on = key === isoDate(selected);
            const n = Math.min(3, counts.get(key) ?? 0);
            return (
              <View key={key} style={styles.cell}>
                <Tap label={`${formatDay(day)}, ${counts.get(key) ?? 0} events`} selected={on} onPress={() => onSelect(day)}
                  style={[styles.dayCell, { backgroundColor: on ? palette.text : palette.busy[n] }, !on && key === today && { borderWidth: 2, borderColor: palette.text }]}>
                  <Text style={[type.strong, { fontSize: 16, color: on ? palette.white : palette.text }]}>{day.getDate()}</Text>
                </Tap>
              </View>
            );
          })}
        </View>
      </View>
      <Text style={[type.caption, { fontSize: 14, color: palette.textMuted }]}>Darker days are busier</Text>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  importRow: { flexDirection: 'row', alignItems: 'center', gap: 14, padding: 16, borderRadius: 28, backgroundColor: palette.surface, minHeight: 76 },
  importIcon: { width: 44, height: 44, borderRadius: 14, backgroundColor: palette.limeSoft, alignItems: 'center', justifyContent: 'center' },
  segment: { flexDirection: 'row', padding: 4, borderRadius: 26, backgroundColor: palette.surface },
  segmentButton: { height: 44, paddingHorizontal: 15, borderRadius: 22, justifyContent: 'center' },
  hourLine: { position: 'absolute', left: 0, right: 0, height: 1, flexDirection: 'row', alignItems: 'center', gap: 10 },
  hourLabel: { width: 46, fontSize: 13, color: palette.textMuted },
  block: { borderRadius: 18, paddingHorizontal: 16, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginLeft: 2 },
  nowLine: { position: 'absolute', left: 50, right: 0, flexDirection: 'row', alignItems: 'center' },
  nowDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: palette.text, marginLeft: -5 },
  free: { position: 'absolute', left: 56, right: 0, height: 54, borderRadius: 18, backgroundColor: palette.lime, alignItems: 'center', justifyContent: 'center' },
  allDay: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', minHeight: 44, borderRadius: 18, paddingHorizontal: 16, backgroundColor: palette.limeSoft },
  grid: { flexDirection: 'row', flexWrap: 'wrap' },
  cell: { width: `${100 / 7}%`, padding: 3 },
  weekday: { height: 28, fontSize: 14, color: palette.textMuted, textAlign: 'center' },
  dayCell: { height: 44, borderRadius: 15, alignItems: 'center', justifyContent: 'center' },
  monthRow: { flexDirection: 'row', alignItems: 'center', gap: 14, minHeight: 40 },
});
