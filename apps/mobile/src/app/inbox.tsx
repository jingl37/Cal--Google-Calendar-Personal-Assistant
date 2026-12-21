import { useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { Button, Card, Notice } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import type { InboxItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const ACCEPT_LABELS: Record<InboxItem['kind'], string> = {
  proposed_event: 'Add to calendar',
  proposed_task: 'Add to-do',
  outside_change: 'Keep the change',
  deadline_risk: 'Block the time',
  conflict: 'Got it',
};

/** A sheet of things Dado caught or noticed, waiting for your call. */
export default function InboxSheet() {
  const { toast } = useUndo();
  const inbox = useApi<{ items: InboxItem[] }>('/api/inbox');
  const [working, setWorking] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ id: string; text: string } | null>(null);

  async function decide(item: InboxItem, choice: 'accept' | 'dismiss') {
    setWorking(item.id);
    setProblem(null);
    try {
      const result = await api<{ action_id?: string }>(`/api/inbox/${item.id}/${choice}`, { method: 'POST' });
      inbox.setData((current) => current && { items: current.items.filter((i) => i.id !== item.id) });
      if (choice === 'accept') { haptic.success(); brain.play(['happy', 1400]); }
      if (result.action_id) toast({ message: 'Done.', actionIds: [result.action_id], onUndone: inbox.reload });
    } catch (error) {
      setProblem({ id: item.id, text: error instanceof ApiError ? error.message : "Couldn't save that." });
    } finally {
      setWorking(null);
    }
  }

  const items = inbox.data?.items ?? [];
  return (
    <ScrollView contentContainerStyle={{ padding: space.xl, gap: space.md }}>
      <Text accessibilityRole="header" style={[type.title, { fontSize: 32, color: palette.text }]}>Waiting for you</Text>
      {inbox.error ? <Notice tone="danger" text={inbox.error} /> : null}
      {inbox.data && items.length === 0 && (
        <View style={styles.empty}>
          <Dado size={150} mood="happy" />
          <Text style={[type.heading, { color: palette.text }]}>All caught up</Text>
          <Text style={[type.body, { color: palette.textMuted, textAlign: 'center' }]}>Plans I find, deadlines at risk and double bookings show up here.</Text>
        </View>
      )}
      {items.map((item) => (
        <Card key={item.id} style={{ gap: 6 }}>
          <Text style={[type.heading, { color: palette.text }]}>{item.title}</Text>
          {item.body ? <Text style={[type.body, { color: palette.textMuted }]}>{item.body}</Text> : null}
          <View style={styles.actions}>
            <Button label={ACCEPT_LABELS[item.kind]} height={50} style={{ flex: 1 }} onPress={() => decide(item, 'accept')} busy={working === item.id} />
            {item.kind !== 'conflict' && (
              <Button label="Not now" kind="soft" height={50} style={{ flex: 1 }} onPress={() => decide(item, 'dismiss')} disabled={working === item.id} />
            )}
          </View>
          {problem?.id === item.id ? <Notice tone="danger" text={problem.text} /> : null}
        </Card>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  empty: { alignItems: 'center', gap: space.sm, marginTop: space.lg },
  actions: { flexDirection: 'row', gap: space.sm, marginTop: space.sm },
});
