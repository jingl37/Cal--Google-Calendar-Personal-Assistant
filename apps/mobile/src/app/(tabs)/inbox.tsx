import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Mascot } from '@/components/mascot';
import { Button, Card, Notice, Screen } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import type { InboxItem } from '@/lib/types';
import { space, type, usePalette } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const ACCEPT_LABELS: Record<InboxItem['kind'], string> = {
  proposed_event: 'Add to calendar',
  proposed_task: 'Add task',
  outside_change: 'Accept change',
  deadline_risk: 'Block the time',
  conflict: 'Got it',
};

export default function InboxScreen() {
  const palette = usePalette();
  const { offerUndo } = useUndo();
  const inbox = useApi<{ items: InboxItem[] }>('/api/inbox');
  const [working, setWorking] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);

  async function decide(item: InboxItem, choice: 'accept' | 'dismiss') {
    setWorking(item.id);
    setProblem(null);
    try {
      const result = await api<{ action_id?: string }>(`/api/inbox/${item.id}/${choice}`, { method: 'POST' });
      inbox.setData((current) => current && { items: current.items.filter((i) => i.id !== item.id) });
      if (result.action_id) offerUndo({ actionIds: [result.action_id], message: 'Done. Changed your mind?' });
    } catch (error) {
      setProblem({ id: item.id, text: error instanceof ApiError ? error.message : "Couldn't save that." });
    } finally {
      setWorking(null);
    }
  }

  const items = inbox.data?.items ?? [];

  return (
    <Screen title="Inbox" subtitle="Things Cal caught or noticed, waiting for your call" refreshing={inbox.loading}>
      {inbox.error ? <Notice text={inbox.error} tone="danger" /> : null}
      {inbox.data && items.length === 0 && (
        <View style={styles.empty}>
          <Mascot size={72} color={palette.accent} mood="happy" />
          <Text style={[type.heading, { color: palette.text, marginTop: space.md }]}>All caught up</Text>
          <Text style={[type.body, { color: palette.textMuted, textAlign: 'center', marginTop: space.xs }]}>
            Plans Cal finds, deadlines at risk and double bookings show up here.
          </Text>
        </View>
      )}
      {items.map((item) => (
        <Card key={item.id} style={{ marginTop: space.md }}>
          <Text style={[type.heading, { color: palette.text }]}>{item.title}</Text>
          {item.body ? <Text style={[type.body, { color: palette.textMuted, marginTop: space.xs }]}>{item.body}</Text> : null}
          <View style={styles.actions}>
            <View style={{ flex: 1 }}>
              <Button label={ACCEPT_LABELS[item.kind]} onPress={() => decide(item, 'accept')} busy={working === item.id} />
            </View>
            {item.kind !== 'conflict' && (
              <View style={{ flex: 1 }}>
                <Button label="Not now" kind="secondary" onPress={() => decide(item, 'dismiss')} disabled={working === item.id} />
              </View>
            )}
          </View>
          {problem?.id === item.id ? <Notice text={problem.text} tone="danger" /> : null}
        </Card>
      ))}
    </Screen>
  );
}

const styles = StyleSheet.create({
  empty: { alignItems: 'center', marginTop: 64, paddingHorizontal: space.xl },
  actions: { flexDirection: 'row', gap: space.sm, marginTop: space.md },
});
