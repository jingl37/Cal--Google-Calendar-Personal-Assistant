import { router } from 'expo-router';
import { useState } from 'react';
import { Platform, ScrollView, StyleSheet, Text, View } from 'react-native';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { Icon } from '@/components/icons';
import { Button, Card, Notice, RoundButton } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { dayOf, formatDay, formatTime, fromIsoDate } from '@/lib/time';
import type { InboxItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const WEB = Platform.OS === 'web';
const ACCEPT_LABELS: Record<InboxItem['kind'], string> = {
  proposed_event: 'Add to calendar',
  proposed_task: 'Add to-do',
  outside_change: 'Keep it',
  deadline_risk: 'Block the time',
  conflict: 'Got it',
};

type OutsideChange = { applied?: boolean; from?: string; to?: string | null };

function moment(iso: string): string {
  const day = formatDay(fromIsoDate(dayOf(iso)));
  return iso.length === 10 ? day : `${day}, ${formatTime(iso)}`;
}

/** "Was … Now …" for an event that moved outside Cal. */
function movedText(item: InboxItem): string | null {
  const { from, to } = item.payload as OutsideChange;
  return item.kind === 'outside_change' && from && to && from !== to ? `Was ${moment(from)}.\nNow ${moment(to)}.` : null;
}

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
      const result = await api<{ action_id?: string; action_ids?: string[] }>(`/api/inbox/${item.id}/${choice}`, { method: 'POST' });
      inbox.setData((current) => current && { items: current.items.filter((i) => i.id !== item.id) });
      if (choice === 'accept') { haptic.success(); brain.play(['happy', 1400]); }
      const ids = result.action_ids ?? (result.action_id ? [result.action_id] : []);
      if (ids.length) toast({ message: 'Done.', actionIds: ids, onUndone: inbox.reload });
    } catch (error) {
      setProblem({ id: item.id, text: error instanceof ApiError ? error.message : "Couldn't save that." });
      // The card may have changed, such as new times for a block.
      if (error instanceof ApiError && error.status === 409) inbox.reload();
    } finally {
      setWorking(null);
    }
  }

  const items = inbox.data?.items ?? [];
  return (
    <ScrollView contentContainerStyle={[{ padding: space.xl, gap: space.md }, WEB && styles.page]}>
      <View style={styles.header}>
        {/* On a phone this is a sheet you swipe away. On the website it's a page. */}
        {WEB ? (
          <RoundButton label="Back" onPress={() => (router.canGoBack() ? router.back() : router.replace('/'))} size={48}>
            <Icon name="back" size={24} />
          </RoundButton>
        ) : null}
        <Text accessibilityRole="header" style={[type.title, { fontSize: 32, color: palette.text, flexShrink: 1 }]}>Waiting for you</Text>
      </View>
      {inbox.error ? <Notice tone="danger" text={inbox.error} /> : null}
      {inbox.data && items.length === 0 && (
        <View style={styles.empty}>
          <Dado size={150} mood="happy" />
          <Text style={[type.heading, { color: palette.text }]}>All caught up</Text>
        </View>
      )}
      {items.map((item) => {
        const moved = movedText(item);
        // Cal can't undo a change on a calendar it only reads, so there is nothing to decide.
        const told = item.kind === 'conflict' || (item.kind === 'deadline_risk' && Array.isArray(item.payload.proposed_blocks) && !item.payload.proposed_blocks.length) || (item.kind === 'outside_change' && !!(item.payload as OutsideChange).applied);
        return (
        <Card key={item.id} style={{ gap: 6 }}>
          <Text style={[type.heading, { color: palette.text }]}>{item.title}</Text>
          {item.body ? <Text style={[type.body, { color: palette.textMuted }]}>{item.body}</Text> : null}
          {moved ? <Text style={[type.body, { color: palette.text }]}>{moved}</Text> : null}
          <View style={styles.actions}>
            <Button label={told ? 'Got it' : ACCEPT_LABELS[item.kind]} height={50} style={{ flex: 1 }} onPress={() => decide(item, 'accept')} busy={working === item.id} />
            {!told && (
              <Button label={item.kind === 'outside_change' ? 'Put it back' : 'Not now'} kind="soft" height={50} style={{ flex: 1 }} onPress={() => decide(item, 'dismiss')} disabled={working === item.id} />
            )}
          </View>
          {problem?.id === item.id ? <Notice tone="danger" text={problem.text} /> : null}
        </Card>
        );
      })}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { width: '100%', maxWidth: 680, alignSelf: 'center' },
  header: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  empty: { alignItems: 'center', gap: space.sm, marginTop: space.lg },
  actions: { flexDirection: 'row', gap: space.sm, marginTop: space.sm },
});
