import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { AgendaRow } from '@/components/agenda-row';
import { Mascot } from '@/components/mascot';
import { Button, Card, Notice, Screen, Section } from '@/components/ui';
import { api, ApiError, query } from '@/lib/api';
import { deviceTimeZone, endOfToday, formatDay, isoDate, localIso } from '@/lib/time';
import type { Agenda, Brief, TaskItem } from '@/lib/types';
import { radius, space, type, usePalette } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const CHECK_IN_HOUR = 18;

export default function TodayScreen() {
  const palette = usePalette();
  const { offerUndo } = useUndo();
  const timezone = deviceTimeZone();
  const today = new Date();
  const brief = useApi<Brief>(`/api/brief${query({ timezone })}`);
  const agenda = useApi<Agenda>(`/api/agenda${query({ date: isoDate(today), timezone })}`);
  const [newTask, setNewTask] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const reloadAll = () => {
    brief.reload();
    agenda.reload();
  };

  async function addTask() {
    const title = newTask.trim();
    if (!title) return;
    setBusy(true);
    setProblem(null);
    try {
      const result = await api<{ action_id: string }>('/api/tasks', {
        method: 'POST',
        body: { title, due_at: localIso(endOfToday()) },
      });
      setNewTask('');
      reloadAll();
      offerUndo({ actionIds: [result.action_id], message: `Added "${title}"`, onUndone: reloadAll });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't add that task.");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(task: TaskItem) {
    const status = task.status === 'done' ? 'open' : 'done';
    try {
      const result = await api<{ action_id: string }>(`/api/tasks/${task.id}`, { method: 'PATCH', body: { status } });
      reloadAll();
      if (status === 'done') offerUndo({ actionIds: [result.action_id], message: 'Nice, checked off.', onUndone: reloadAll });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't update that task.");
    }
  }

  async function checkIn(task: TaskItem, choice: 'done' | 'roll') {
    try {
      const result = await api<{ action_ids: string[] }>('/api/tasks/check-in', {
        method: 'POST',
        body: { [choice]: [task.id], timezone },
      });
      reloadAll();
      offerUndo({
        actionIds: result.action_ids,
        message: choice === 'done' ? 'Checked off.' : `Moved "${task.title}" to tomorrow`,
        onUndone: reloadAll,
      });
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
    }
  }

  const items = agenda.data?.items ?? [];
  const openToday = items.filter((item): item is TaskItem => item.kind === 'task' && item.status === 'open');
  const alerts = brief.data?.new_alerts.filter((alert) => alert.policy === 'instant') ?? [];
  const showCheckIn = today.getHours() >= CHECK_IN_HOUR && openToday.length > 0;

  return (
    <Screen title="Today" subtitle={formatDay(today)} refreshing={brief.loading || agenda.loading}>
      <Card style={styles.briefCard}>
        <Mascot size={52} color={palette.accent} mood={brief.error ? 'oops' : 'idle'} />
        <View style={{ flex: 1 }}>
          <Text style={[type.heading, { color: palette.text }]}>{brief.data?.greeting ?? 'Hi!'}</Text>
          <Text style={[type.body, { color: palette.textMuted, marginTop: 2 }]}>
            {brief.error ?? brief.data?.line ?? 'Looking at your day…'}
          </Text>
        </View>
      </Card>

      {alerts.length > 0 && (
        <Pressable accessibilityRole="link" onPress={() => router.push('/inbox')}>
          <Card style={{ marginTop: space.md, borderColor: palette.warning }}>
            <Text style={[type.heading, { color: palette.text }]}>
              {alerts.length === 1 ? alerts[0].title : `${alerts.length} things need you`}
            </Text>
            <Text style={[type.small, { color: palette.textMuted, marginTop: 2 }]}>Open Inbox to decide</Text>
          </Card>
        </Pressable>
      )}

      {agenda.data && !agenda.data.google_connected && (
        <Card style={{ marginTop: space.md }}>
          <Text style={[type.heading, { color: palette.text }]}>Bring in your calendars</Text>
          <Text style={[type.body, { color: palette.textMuted, marginVertical: space.sm }]}>
            Connect Google Calendar so Cal can see your whole week.
          </Text>
          <Button label="Connect Google Calendar" onPress={() => router.push('/me')} />
        </Card>
      )}

      {showCheckIn && (
        <Section title="Did you finish?">
          {openToday.map((task) => (
            <Card key={task.id} style={{ marginBottom: space.sm }}>
              <Text style={[type.heading, { color: palette.text }]}>{task.title}</Text>
              <View style={styles.checkInRow}>
                <View style={{ flex: 1 }}><Button label="Done" onPress={() => checkIn(task, 'done')} /></View>
                <View style={{ flex: 1 }}><Button label="Move to tomorrow" kind="secondary" onPress={() => checkIn(task, 'roll')} /></View>
              </View>
            </Card>
          ))}
        </Section>
      )}

      <Section title="Your day">
        {agenda.error ? <Notice text={agenda.error} tone="danger" /> : null}
        {agenda.data && items.length === 0 ? (
          <Notice text="Nothing scheduled. Ask Cal to plan something, or enjoy the space." />
        ) : null}
        {items.map((item) => (
          <AgendaRow key={`${item.kind}-${item.id}`} item={item} onToggleTask={toggle} />
        ))}
      </Section>

      <Section title="Add a task for today">
        <View style={[styles.addRow, { borderColor: palette.border, backgroundColor: palette.surface }]}>
          <TextInput
            accessibilityLabel="New task"
            value={newTask}
            onChangeText={setNewTask}
            onSubmitEditing={addTask}
            placeholder="e.g. Finish problem set 4"
            placeholderTextColor={palette.textMuted}
            returnKeyType="done"
            style={[type.body, styles.input, { color: palette.text }]}
          />
          <Pressable accessibilityRole="button" onPress={addTask} disabled={busy || !newTask.trim()} hitSlop={8}>
            <Text style={[type.heading, { color: newTask.trim() ? palette.accent : palette.textMuted }]}>Add</Text>
          </Pressable>
        </View>
        {problem ? <Notice text={problem} tone="danger" /> : null}
      </Section>

      {(agenda.data?.undated_tasks.length ?? 0) > 0 && (
        <Section title="Someday">
          {agenda.data?.undated_tasks.map((task) => <AgendaRow key={task.id} item={task} onToggleTask={toggle} />)}
        </Section>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  briefCard: { marginTop: space.lg, flexDirection: 'row', alignItems: 'center', gap: space.md },
  checkInRow: { flexDirection: 'row', gap: space.sm, marginTop: space.md },
  addRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderRadius: radius.md,
    paddingHorizontal: space.md,
  },
  input: { flex: 1, minHeight: 44 },
});
