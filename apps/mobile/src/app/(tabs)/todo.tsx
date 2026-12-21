import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Animated, RefreshControl, StyleSheet, Text, TextInput, type TextInputInstance, View } from 'react-native';

import { brain, useScreenMood } from '@/components/dado/brain';
import { Icon, taskIcon } from '@/components/icons';
import { Button, Card, Confirm, Notice, RoundButton, Screen, Sheet, SheetRow, Tap } from '@/components/ui';
import { WeekStrip } from '@/components/week-strip';
import { api, ApiError, query } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { addDays, deviceTimeZone, formatTime, isoDate, localIso } from '@/lib/time';
import type { Agenda, TaskItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const CHECK_IN_HOUR = 18;

function endOf(day: Date) {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate(), 23, 59);
}

export default function TodoScreen() {
  const { toast } = useUndo();
  const timezone = deviceTimeZone();
  const [day, setDay] = useState(() => new Date());
  const isToday = isoDate(day) === isoDate(new Date());
  const agenda = useApi<Agenda>(`/api/agenda${query({ date: isoDate(day), timezone })}`);
  const [local, setLocal] = useState<Record<string, TaskItem['status']>>({});
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [acting, setActing] = useState<TaskItem | null>(null);
  const [confirming, setConfirming] = useState<TaskItem | null>(null);
  const input = useRef<TextInputInstance>(null);

  const status = (task: TaskItem) => local[task.id] ?? task.status;
  const tasks = (agenda.data?.items ?? []).filter((i): i is TaskItem => i.kind === 'task' && i.status !== 'dropped');
  const anytime = isToday ? agenda.data?.undated_tasks ?? [] : [];
  const done = tasks.filter((t) => status(t) === 'done').length;
  const total = tasks.length;
  const open = tasks.filter((t) => status(t) === 'open');
  const allDone = total > 0 && done === total;
  const reload = () => { setLocal({}); agenda.reload(); };

  useScreenMood(allDone ? 'happy' : null);

  async function toggle(task: TaskItem) {
    const next = status(task) === 'done' ? 'open' : 'done';
    setLocal((s) => ({ ...s, [task.id]: next }));
    const nowAllDone = next === 'done' && tasks.every((t) => t.id === task.id || status(t) === 'done');
    if (next === 'done') {
      if (nowAllDone) { haptic.success(); brain.play(['happy', 3000]); } else brain.play(['happy', 1100]);
    } else brain.play(['nope', 0]);
    try {
      const result = await api<{ action_id: string }>(`/api/tasks/${task.id}`, { method: 'PATCH', body: { status: next } });
      if (nowAllDone) toast({ message: 'All done for today!', actionIds: [result.action_id], onUndone: reload });
    } catch (error) {
      setLocal((s) => ({ ...s, [task.id]: task.status }));
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
    }
  }

  async function add() {
    const title = draft.trim();
    brain.watch(null);
    if (!title) { brain.play(['nope', 0]); setAdding(false); return; }
    setDraft('');
    setAdding(false);
    try {
      const result = await api<{ action_id: string }>('/api/tasks', { method: 'POST', body: { title, due_at: localIso(endOf(day)) } });
      brain.play(['happy', 1300]);
      haptic.success();
      reload();
      toast({ message: `Added "${title}"`, actionIds: [result.action_id], onUndone: reload });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't add that.");
    }
  }

  async function change(task: TaskItem, body: Record<string, unknown>, message: string) {
    setActing(null);
    try {
      const result = await api<{ action_id: string }>(`/api/tasks/${task.id}`, { method: 'PATCH', body });
      reload();
      toast({ message, actionIds: [result.action_id], onUndone: reload });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
    }
  }

  async function remove(task: TaskItem) {
    setConfirming(null);
    try {
      const result = await api<{ action_id: string }>(`/api/tasks/${task.id}`, { method: 'DELETE' });
      brain.play(['nope', 0]);
      reload();
      toast({ message: `Deleted "${task.title}"`, actionIds: [result.action_id], onUndone: reload });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't delete that.");
    }
  }

  async function rollAll() {
    try {
      const result = await api<{ action_ids: string[] }>('/api/tasks/check-in', { method: 'POST', body: { roll: open.map((t) => t.id), timezone } });
      brain.play(['happy', 1200]);
      reload();
      toast({ message: `Moved ${open.length} to tomorrow`, actionIds: result.action_ids, onUndone: reload });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't move them.");
    }
  }

  const row = (task: TaskItem) => (
    <TaskRow key={task.id} task={task} done={status(task) === 'done'} onToggle={() => toggle(task)} onMore={() => setActing(task)} />
  );

  return (
    <Screen column
      title="To-do"
      right={<RoundButton label="Add a to-do" onPress={() => { setAdding(true); setTimeout(() => input.current?.focus(), 50); }}><Icon name="plus" size={24} weight={2.6} /></RoundButton>}
      refreshControl={<RefreshControl refreshing={agenda.loading && !!agenda.data} onRefresh={reload} tintColor={palette.text} />}>
      <WeekStrip selected={day} onSelect={(d) => { setDay(d); setLocal({}); }} />

      <Card tone="lime" style={{ gap: 12, paddingHorizontal: 20 }}>
        <View style={{ flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between' }}>
          <Text style={{ fontSize: 36, fontWeight: '700', letterSpacing: -0.7, color: palette.text }}>{done}/{total}</Text>
          <Text style={[type.small, { color: palette.text }]}>{isToday ? 'done today' : `done ${day.toLocaleDateString([], { weekday: 'long' })}`}</Text>
        </View>
        <Progress value={total ? done / total : 0} />
      </Card>

      {isToday && new Date().getHours() >= CHECK_IN_HOUR && open.length > 0 && (
        <Card style={{ gap: 12 }}>
          <Text style={[type.heading, { color: palette.text }]}>{open.length} left for today. Did you finish?</Text>
          <Text style={[type.small, { color: palette.textMuted }]}>Tick what you did. I can move the rest to tomorrow.</Text>
          <Button label="Move the rest to tomorrow" height={50} onPress={rollAll} />
        </Card>
      )}

      <Card style={{ paddingVertical: 6 }}>
        {adding && (
          <View style={styles.addRow}>
            <TextInput
              ref={input}
              accessibilityLabel="New to-do"
              value={draft}
              onChangeText={(t) => {
                setDraft(t);
                input.current?.measureInWindow((x, y, w, h) => brain.watch('text', { x: x + 18 + Math.min(t.length * 9, w - 40), y: y + h / 2 }));
              }}
              onSubmitEditing={add}
              onBlur={() => { brain.watch(null); if (!draft.trim()) setAdding(false); }}
              placeholder="New to-do"
              placeholderTextColor={palette.textMuted}
              returnKeyType="done"
              style={styles.addInput}
            />
            <Button label="Add" height={48} onPress={add} />
          </View>
        )}
        {agenda.error ? <Notice tone="danger" text={agenda.error} style={{ marginVertical: space.md }} /> : null}
        {agenda.data && total === 0 && !adding ? (
          <Tap label="Add a to-do" onPress={() => { setAdding(true); setTimeout(() => input.current?.focus(), 50); }} style={styles.empty}>
            <Text style={[type.strong, { color: palette.text }]}>{isToday ? 'Nothing on your list yet' : 'Nothing planned for this day'}</Text>
            <Text style={[type.small, { color: palette.textMuted }]}>Tap + or tell Dado, like &quot;remind me to call Grandma at 7&quot;.</Text>
          </Tap>
        ) : null}
        {tasks.map(row)}
      </Card>

      {anytime.length > 0 && (
        <View style={{ gap: space.sm }}>
          <Text style={[type.heading, { color: palette.text, paddingHorizontal: 4 }]}>Anytime</Text>
          <Card style={{ paddingVertical: 6 }}>{anytime.map(row)}</Card>
        </View>
      )}
      {problem ? <Notice tone="danger" text={problem} /> : null}
      <Text style={[type.caption, { color: palette.textMuted, textAlign: 'center' }]}>Press and hold a to-do for more.</Text>

      <Sheet visible={!!acting} onClose={() => setActing(null)} title={acting?.title}>
        {acting && (
          <>
            <SheetRow icon={<Icon name="arrow" />} label="Move to tomorrow"
              onPress={() => change(acting, { due_at: localIso(endOf(addDays(day, 1))) }, `Moved "${acting.title}" to tomorrow`)} />
            {!isToday && (
              <SheetRow icon={<Icon name="sun" />} label="Do it today"
                onPress={() => change(acting, { due_at: localIso(endOf(new Date())) }, `Moved "${acting.title}" to today`)} />
            )}
            <SheetRow icon={<Icon name="clock" />} label="Find time for it" detail="Dado blocks time on your calendar"
              onPress={() => { const t = acting.title; setActing(null); router.push({ pathname: '/chat', params: { prompt: `Find time this week to work on "${t}" and block it.` } }); }} />
            <SheetRow icon={<Icon name="trash" color={palette.danger} />} label="Delete to-do" tone="danger"
              onPress={() => { const t = acting; setActing(null); setTimeout(() => setConfirming(t), 250); }} />
          </>
        )}
      </Sheet>
      <Confirm visible={!!confirming} title={`Delete "${confirming?.title}"?`} body="You can undo this for a few seconds after."
        confirmLabel="Delete to-do" onConfirm={() => confirming && remove(confirming)} onCancel={() => setConfirming(null)} />
    </Screen>
  );
}

function Progress({ value }: { value: number }) {
  const width = useState(() => new Animated.Value(value))[0];
  useEffect(() => {
    Animated.spring(width, { toValue: value, useNativeDriver: false, speed: 12, bounciness: 6 }).start();
  }, [value, width]);
  return (
    <View accessibilityRole="progressbar" accessibilityValue={{ min: 0, max: 100, now: Math.round(value * 100) }}
      style={{ height: 8, borderRadius: 4, backgroundColor: palette.limeDeep }}>
      <Animated.View style={{ height: 8, borderRadius: 4, backgroundColor: palette.text, width: width.interpolate({ inputRange: [0, 1], outputRange: ['0%', '100%'] }) }} />
    </View>
  );
}

function TaskRow({ task, done, onToggle, onMore }: { task: TaskItem; done: boolean; onToggle: () => void; onMore: () => void }) {
  const pop = useState(() => new Animated.Value(1))[0];
  useEffect(() => {
    if (!done) return;
    pop.setValue(0.6);
    Animated.spring(pop, { toValue: 1, useNativeDriver: true, speed: 20, bounciness: 14 }).start();
  }, [done, pop]);
  const time = task.due && !task.due.endsWith('23:59:00') && !/T23:59/.test(task.due) ? formatTime(task.due) : null;
  return (
    <Tap role="checkbox" selected={done} label={task.title} hint="Press and hold for more" onPress={onToggle} onLongPress={onMore} style={styles.row}>
      <View style={styles.tile}><Icon name={taskIcon(task.title)} /></View>
      <View style={{ flex: 1, opacity: done ? 0.72 : 1 }}>
        <Text style={[type.strong, { color: palette.text, textDecorationLine: done ? 'line-through' : 'none' }]} numberOfLines={2}>{task.title}</Text>
        {time || task.blocked ? (
          <Text style={[type.caption, { fontSize: 14, color: palette.textMuted }]}>{[time, task.blocked ? 'time blocked' : null].filter(Boolean).join(' · ')}</Text>
        ) : null}
      </View>
      {done ? (
        <Animated.View style={[styles.checked, { transform: [{ scale: pop }] }]}><Icon name="check" size={20} color={palette.white} weight={3} /></Animated.View>
      ) : <View style={styles.unchecked} />}
    </Tap>
  );
}

const styles = StyleSheet.create({
  row: { minHeight: 62, flexDirection: 'row', alignItems: 'center', gap: 14 },
  tile: { width: 42, height: 42, borderRadius: 14, backgroundColor: palette.limeSoft, alignItems: 'center', justifyContent: 'center' },
  checked: { width: 30, height: 30, borderRadius: 15, backgroundColor: palette.text, alignItems: 'center', justifyContent: 'center' },
  unchecked: { width: 30, height: 30, borderRadius: 15, borderWidth: 2.5, borderColor: palette.ring },
  addRow: { minHeight: 62, flexDirection: 'row', alignItems: 'center', gap: 10 },
  addInput: { flex: 1, height: 48, borderRadius: 24, paddingHorizontal: 18, backgroundColor: palette.background, color: palette.text, fontSize: 17 },
  empty: { paddingVertical: space.lg, gap: 4 },
});
