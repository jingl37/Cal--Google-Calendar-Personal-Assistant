import { Pressable, StyleSheet, Text, View } from 'react-native';

import { formatRange, formatTime } from '@/lib/time';
import type { AgendaItem, EventItem, TaskItem } from '@/lib/types';
import { radius, space, type, usePalette } from '@/lib/theme';

const ORIGIN_LABELS: Record<string, string> = {
  agent: 'Added by Cal',
  schedule: 'From your class schedule',
  syllabus: 'From a syllabus',
  message: 'From a message you shared',
  email: 'From an email',
  block: 'Time Cal blocked for a task',
};

function sourceLabel(item: EventItem): string {
  if (item.source.type === 'cal') return ORIGIN_LABELS[item.origin] ?? 'Cal';
  const parts = [item.source.accountLabel, item.source.calendarName].filter(Boolean);
  const label = [...new Set(parts)].join(' · ');
  return item.source.writable ? label : `${label} · view only`;
}

export function AgendaRow({ item, onToggleTask }: { item: AgendaItem; onToggleTask?: (task: TaskItem) => void }) {
  return item.kind === 'task' ? <TaskRow task={item} onToggle={onToggleTask} /> : <EventRow event={item} />;
}

function EventRow({ event }: { event: EventItem }) {
  const palette = usePalette();
  return (
    <View
      accessible
      accessibilityLabel={`${event.title}, ${formatRange(event.start, event.end, event.allDay)}`}
      style={[styles.row, { backgroundColor: palette.surface, borderColor: palette.border }]}>
      <View style={[styles.bar, { backgroundColor: event.color }]} />
      <View style={{ flex: 1 }}>
        <Text style={[type.heading, { color: palette.text }]} numberOfLines={1}>{event.title}</Text>
        <Text style={[type.small, { color: palette.textMuted, marginTop: 2 }]}>
          {formatRange(event.start, event.end, event.allDay)}{event.location ? ` · ${event.location}` : ''}
        </Text>
        <Text style={[type.small, { color: palette.textMuted, marginTop: 2 }]} numberOfLines={1}>{sourceLabel(event)}</Text>
      </View>
    </View>
  );
}

function TaskRow({ task, onToggle }: { task: TaskItem; onToggle?: (task: TaskItem) => void }) {
  const palette = usePalette();
  const done = task.status === 'done';
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityState={{ checked: done }}
      accessibilityLabel={task.title}
      onPress={() => onToggle?.(task)}
      style={[styles.row, { backgroundColor: palette.surface, borderColor: palette.border }]}>
      <View style={[styles.check, { borderColor: done ? palette.success : palette.textMuted, backgroundColor: done ? palette.success : 'transparent' }]}>
        {done ? <Text style={styles.tick}>✓</Text> : null}
      </View>
      <View style={{ flex: 1 }}>
        <Text style={[type.heading, { color: done ? palette.textMuted : palette.text, textDecorationLine: done ? 'line-through' : 'none' }]} numberOfLines={2}>
          {task.title}
        </Text>
        <Text style={[type.small, { color: palette.textMuted, marginTop: 2 }]}>
          {task.due ? `Due ${formatTime(task.due)}` : 'No due time'}
          {task.blocked ? ' · time blocked' : ''}
        </Text>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    padding: space.md,
    borderRadius: radius.md,
    borderWidth: StyleSheet.hairlineWidth,
    marginBottom: space.sm,
  },
  bar: { width: 4, alignSelf: 'stretch', borderRadius: 2 },
  check: { width: 22, height: 22, borderRadius: 11, borderWidth: 2, alignItems: 'center', justifyContent: 'center' },
  tick: { color: '#fff', fontSize: 13, fontWeight: '700' },
});
