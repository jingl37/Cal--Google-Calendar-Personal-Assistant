import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { brain } from '@/components/dado/brain';
import { Button, Notice } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { dayOf, deviceTimeZone, formatDay, formatTime, fromIsoDate } from '@/lib/time';
import type { Idea } from '@/lib/types';
import { palette, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';

/** Something fun for a free stretch. You pick what goes on the calendar. */
export function IdeaCard({ idea, answer, onAnswer }: { idea: Idea; answer?: 'added' | 'dropped'; onAnswer: (answer?: 'added' | 'dropped') => void }) {
  const { toast } = useUndo();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function choose(add: boolean) {
    setBusy(true);
    setProblem(null);
    try {
      const { title, start, end } = idea;
      if (add) {
        const result = await api<{ action_ids: string[] }>('/api/events', { method: 'POST', body: { title, start, end, timezone: deviceTimeZone() } });
        haptic.success();
        brain.play(['happy', 1400]);
        onAnswer('added');
        toast({ message: `Added "${title}"`, actionIds: result.action_ids, onUndone: () => onAnswer() });
      } else {
        await api('/api/ideas/turn-down', { method: 'POST', body: { title } });
        brain.play(['nope', 1200]);
        onAnswer('dropped');
      }
    } catch (error) {
      haptic.warn();
      setProblem(error instanceof ApiError ? error.message : 'Couldn\u2019t save that. Try again.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={[styles.card, answer === 'dropped' && { opacity: 0.6 }]}>
      <View style={{ gap: 4 }}>
        <Text style={[type.small, { color: palette.textMuted }]}>
          {formatDay(fromIsoDate(dayOf(idea.start)))}, {formatTime(idea.start)} to {formatTime(idea.end)}
        </Text>
        <Text style={[type.heading, { color: palette.text }]}>{idea.title}</Text>
        {idea.why ? <Text style={[type.body, { color: palette.text }]}>{idea.why}</Text> : null}
      </View>
      {answer ? <Text style={[type.strong, { color: palette.text }]}>{answer === 'added' ? 'Added' : 'Not for you'}</Text> : (
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <Button label="Add" height={50} style={{ flex: 1 }} busy={busy} onPress={() => choose(true)} />
          <Button label="Not for me" kind="soft" height={50} style={{ flex: 1 }} disabled={busy} onPress={() => choose(false)} />
        </View>
      )}
      {problem ? <Notice tone="danger" text={problem} style={{ marginTop: 0 }} /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { width: '100%', maxWidth: 560, padding: 16, borderRadius: 28, backgroundColor: palette.surface, gap: 14 },
});
