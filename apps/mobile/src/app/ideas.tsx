import { router } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { Icon } from '@/components/icons';
import { Button, Card, Notice, RoundButton } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { dayOf, deviceTimeZone, formatDay, formatTime, fromIsoDate } from '@/lib/time';
import { palette, space, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';

type Idea = { title: string; why: string; start: string; end: string };
type Answer = { ideas: Idea[]; free: boolean; knows_you: boolean };

/** Something fun for your free time, matched to what Dado knows. You pick what goes on the calendar. */
export default function IdeasScreen() {
  const { toast } = useUndo();
  const { wide } = useLayout();
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [thinking, setThinking] = useState(true);
  const [added, setAdded] = useState<string[]>([]);
  const [working, setWorking] = useState<string | null>(null);
  const [problem, setProblem] = useState<{ title: string; text: string } | null>(null);
  const seen = useRef<string[]>([]);

  const load = useCallback(async () => {
    try {
      const result = await api<Answer>('/api/ideas', { method: 'POST', body: { timezone: deviceTimeZone(), seen: seen.current.slice(-30) } });
      seen.current.push(...result.ideas.map((idea) => idea.title));
      setAnswer(result);
      setAdded([]);
      setError(null);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'I couldn\u2019t think of anything just now.');
    } finally {
      setThinking(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  function more() {
    setThinking(true);
    setProblem(null);
    load();
  }

  async function add(idea: Idea) {
    setWorking(idea.title);
    setProblem(null);
    try {
      const { title, start, end } = idea;
      const result = await api<{ action_ids: string[] }>('/api/events', { method: 'POST', body: { title, start, end, timezone: deviceTimeZone() } });
      haptic.success();
      brain.play(['happy', 1400]);
      setAdded((list) => [...list, title]);
      toast({ message: `Added "${title}"`, actionIds: result.action_ids, onUndone: () => setAdded((list) => list.filter((t) => t !== title)) });
    } catch (caught) {
      haptic.warn();
      setProblem({ title: idea.title, text: caught instanceof ApiError ? caught.message : 'Couldn\u2019t add that. Try again.' });
    } finally {
      setWorking(null);
    }
  }

  async function turnDown(idea: Idea) {
    setWorking(idea.title);
    setProblem(null);
    try {
      await api('/api/ideas/turn-down', { method: 'POST', body: { title: idea.title } });
      brain.play(['nope', 1200]);
      setAnswer((current) => current && { ...current, ideas: current.ideas.filter((i) => i.title !== idea.title) });
    } catch (caught) {
      setProblem({ title: idea.title, text: caught instanceof ApiError ? caught.message : 'Couldn\u2019t save that. Try again.' });
    } finally {
      setWorking(null);
    }
  }

  const ideas = answer?.ideas ?? [];
  const line = thinking ? 'Let me think\u2026'
    : error ?? (!answer?.free ? 'Your week is full. I\u2019ll have ideas once you have a free evening.'
      : ideas.length === 0 ? 'Want me to try again?'
        : answer.knows_you ? 'Here\u2019s what I\u2019d do with your free time.' : 'Tell me what you like, and my ideas get better.');

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <View style={styles.header}>
        <RoundButton label="Back" onPress={() => router.back()} size={48}><Icon name="back" size={24} /></RoundButton>
        <Text accessibilityRole="header" style={[type.heading, { fontSize: 22, flex: 1, textAlign: 'center', color: palette.text }]}>Plan something fun</Text>
        <View style={{ width: 48 }} />
      </View>
      <ScrollView contentContainerStyle={[styles.body, wide && { maxWidth: 760 }]}>
        <View style={styles.intro}>
          <Dado size={96} mood={thinking ? 'focus' : null} />
          <Text accessibilityLiveRegion="polite" style={[type.body, { color: palette.text, flex: 1 }]}>{line}</Text>
        </View>
        {ideas.map((idea) => {
          const done = added.includes(idea.title);
          return (
            <Card key={idea.title} style={{ gap: 6, opacity: thinking ? 0.5 : 1 }}>
              <Text style={[type.small, { color: palette.textMuted }]}>
                {formatDay(fromIsoDate(dayOf(idea.start)))}, {formatTime(idea.start)} to {formatTime(idea.end)}
              </Text>
              <Text style={[type.heading, { color: palette.text }]}>{idea.title}</Text>
              {idea.why ? <Text style={[type.body, { color: palette.text }]}>{idea.why}</Text> : null}
              {done ? <Text style={[type.strong, { color: palette.text, marginTop: space.sm }]}>On your calendar</Text> : (
                <View style={styles.actions}>
                  <Button label="Add" height={50} style={{ flex: 1 }} onPress={() => add(idea)} busy={working === idea.title} disabled={thinking} />
                  <Button label="Not for me" kind="soft" height={50} style={{ flex: 1 }} onPress={() => turnDown(idea)} disabled={thinking || working === idea.title} />
                </View>
              )}
              {problem?.title === idea.title ? <Notice tone="danger" text={problem.text} /> : null}
            </Card>
          );
        })}
        {error || (answer?.free && !thinking) ? (
          <Button label={error ? 'Try again' : 'Show me others'} kind="surface" height={50} onPress={more} busy={thinking} />
        ) : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingVertical: space.md },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 40, gap: 16 },
  intro: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  actions: { flexDirection: 'row', gap: space.sm, marginTop: space.sm },
});
