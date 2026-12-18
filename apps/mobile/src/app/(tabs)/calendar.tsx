import { useState } from 'react';
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';

import { AgendaRow } from '@/components/agenda-row';
import { Notice, Screen } from '@/components/ui';
import { query } from '@/lib/api';
import { addDays, deviceTimeZone, formatDay, isoDate, startOfWeek } from '@/lib/time';
import type { AccountsPayload, Agenda, AgendaItem } from '@/lib/types';
import { radius, space, type, usePalette } from '@/lib/theme';
import { useApi } from '@/lib/use-api';

const CAL_FILTER = 'cal';

function filterKey(item: AgendaItem): string {
  if (item.kind === 'task' || item.source.type === 'cal') return CAL_FILTER;
  return item.source.accountId;
}

function sameDay(iso: string, day: Date): boolean {
  // All-day events arrive as YYYY-MM-DD; timed ones as full timestamps.
  return iso.length === 10 ? iso === isoDate(day) : isoDate(new Date(iso)) === isoDate(day);
}

export default function CalendarScreen() {
  const palette = usePalette();
  const timezone = deviceTimeZone();
  const [selected, setSelected] = useState(() => new Date());
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const weekStart = startOfWeek(selected);
  const week = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const agenda = useApi<Agenda>(`/api/agenda${query({ date: isoDate(weekStart), days: 7, timezone })}`);
  const accounts = useApi<AccountsPayload>('/api/accounts');

  const chips = [
    ...(accounts.data?.accounts ?? []).map((a) => ({ key: a.id, label: a.label || a.account_email, color: a.color })),
    { key: CAL_FILTER, label: 'Cal', color: palette.accent },
  ];
  const items = (agenda.data?.items ?? []).filter((item) => !hidden.has(filterKey(item)));
  const dayItems = items.filter((item) => sameDay(item.kind === 'task' ? item.due ?? '' : item.start, selected));
  const busyDays = new Set(items.map((item) => (item.kind === 'task' ? item.due ?? '' : item.start)).filter(Boolean).map((iso) => (iso.length === 10 ? iso : isoDate(new Date(iso)))));

  function toggleChip(key: string) {
    setHidden((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  return (
    <Screen
      title="Calendar"
      subtitle={selected.toLocaleDateString([], { month: 'long', year: 'numeric' })}
      refreshing={agenda.loading}
      right={
        <View style={styles.weekNav}>
          <Pressable accessibilityRole="button" accessibilityLabel="Previous week" hitSlop={10} onPress={() => setSelected(addDays(selected, -7))}>
            <Text style={[type.heading, { color: palette.accent }]}>‹</Text>
          </Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel="Today" hitSlop={10} onPress={() => setSelected(new Date())}>
            <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>Today</Text>
          </Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel="Next week" hitSlop={10} onPress={() => setSelected(addDays(selected, 7))}>
            <Text style={[type.heading, { color: palette.accent }]}>›</Text>
          </Pressable>
        </View>
      }>
      <View style={styles.week}>
        {week.map((day) => {
          const active = isoDate(day) === isoDate(selected);
          const isToday = isoDate(day) === isoDate(new Date());
          return (
            <Pressable
              key={isoDate(day)}
              accessibilityRole="button"
              accessibilityState={{ selected: active }}
              accessibilityLabel={formatDay(day)}
              onPress={() => setSelected(day)}
              style={[styles.day, { backgroundColor: active ? palette.accent : 'transparent' }]}>
              <Text style={[type.label, { color: active ? '#fff' : palette.textMuted }]}>
                {day.toLocaleDateString([], { weekday: 'narrow' })}
              </Text>
              <Text style={[type.heading, { color: active ? '#fff' : isToday ? palette.accent : palette.text }]}>{day.getDate()}</Text>
              <View style={[styles.dot, { backgroundColor: busyDays.has(isoDate(day)) ? (active ? '#fff' : palette.textMuted) : 'transparent' }]} />
            </Pressable>
          );
        })}
      </View>

      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips}>
        {chips.map((chip) => {
          const on = !hidden.has(chip.key);
          return (
            <Pressable
              key={chip.key}
              accessibilityRole="switch"
              accessibilityState={{ checked: on }}
              onPress={() => toggleChip(chip.key)}
              style={[styles.chip, { borderColor: on ? chip.color : palette.border, backgroundColor: on ? palette.surface : palette.surfaceMuted }]}>
              <View style={[styles.swatch, { backgroundColor: on ? chip.color : palette.border }]} />
              <Text style={[type.small, { color: on ? palette.text : palette.textMuted }]}>{chip.label}</Text>
            </Pressable>
          );
        })}
      </ScrollView>

      <Text style={[type.label, { color: palette.textMuted, marginTop: space.lg, marginBottom: space.sm }]}>
        {formatDay(selected).toUpperCase()}
      </Text>
      {agenda.error ? <Notice text={agenda.error} tone="danger" /> : null}
      {agenda.data && dayItems.length === 0 ? <Notice text="Free day. Ask Cal to fill it, or keep it that way." /> : null}
      {dayItems.map((item) => <AgendaRow key={`${item.kind}-${item.id}`} item={item} />)}
    </Screen>
  );
}

const styles = StyleSheet.create({
  weekNav: { flexDirection: 'row', alignItems: 'center', gap: space.lg, paddingTop: space.sm },
  week: { flexDirection: 'row', justifyContent: 'space-between', marginTop: space.lg },
  day: { width: 44, paddingVertical: space.sm, borderRadius: radius.md, alignItems: 'center', gap: 2 },
  dot: { width: 5, height: 5, borderRadius: 3, marginTop: 2 },
  chips: { gap: space.sm, marginTop: space.lg },
  chip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.xs,
    paddingHorizontal: space.md,
    minHeight: 32,
    borderRadius: radius.pill,
    borderWidth: 1,
  },
  swatch: { width: 8, height: 8, borderRadius: 4 },
});
