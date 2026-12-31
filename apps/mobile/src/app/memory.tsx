import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { Icon } from '@/components/icons';
import { Confirm, inputStyle, Notice, RoundButton, Tap } from '@/components/ui';
import { api, ApiError, query } from '@/lib/api';
import { useLayout } from '@/lib/layout';
import { deviceTimeZone } from '@/lib/time';
import type { Profile } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';

type Fact = { id: string; fact: string; kind?: 'habit' | 'fact' };

/**
 * What Dado knows: habits it noticed and facts from chats, each with Forget.
 * This page is the privacy promise, so nothing Dado remembers is hidden.
 */
export default function MemoryScreen() {
  const { toast } = useUndo();
  const { wide } = useLayout();
  const [facts, setFacts] = useState<Fact[] | null>(null);
  const [canForget, setCanForget] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [forgetting, setForgetting] = useState<Fact | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const list = await api<Fact[] | { facts: Fact[] }>(`/api/memory${query({ timezone: deviceTimeZone() })}`);
        if (live) setFacts(Array.isArray(list) ? list : list.facts);
      } catch (caught) {
        if (caught instanceof ApiError && caught.status === 404) {
          // Older server: read the plain list on the profile, without Forget.
          try {
            const profile = await api<Profile>('/api/profile');
            if (live) { setFacts((profile.facts ?? []).map((fact, i) => ({ id: String(i), fact }))); setCanForget(false); }
          } catch (inner) {
            if (live) setError(inner instanceof ApiError ? inner.message : 'Couldn\u2019t load this.');
          }
        } else if (live) setError(caught instanceof ApiError ? caught.message : 'Couldn\u2019t load this.');
      }
    })();
    return () => { live = false; };
  }, []);

  async function forget(fact: Fact) {
    setForgetting(null);
    const before = facts;
    setFacts((list) => list?.filter((f) => f.id !== fact.id) ?? null);
    brain.play(['nope', 1200]);
    try {
      const result = await api<{ action_id?: string | null }>(`/api/memory/${encodeURIComponent(fact.id)}`, { method: 'DELETE' });
      toast({ message: 'Forgotten', actionIds: result.action_id ? [result.action_id] : undefined, onUndone: () => setFacts(before) });
    } catch (caught) {
      setFacts(before);
      toast({ message: caught instanceof ApiError ? caught.message : 'Couldn\u2019t forget that. Try again.' });
    }
  }

  const shown = (facts ?? []).filter((f) => f.fact.toLowerCase().includes(search.trim().toLowerCase()));

  const groups = [
    { title: 'Habits I noticed', list: shown.filter((f) => f.kind === 'habit') },
    { title: 'From our chats', list: shown.filter((f) => f.kind !== 'habit') },
  ].filter((group) => group.list.length > 0);

  const row = (fact: Fact, i: number) => (
    <View key={fact.id} style={[styles.row, i > 0 && styles.hairline]}>
      <Text style={[type.body, { flex: 1, color: palette.text }]}>{fact.fact}</Text>
      {canForget ? (
        // A habit comes back with Undo, so only facts ask first.
        <Tap label={`Forget ${fact.fact}`} onPress={() => (fact.kind === 'habit' ? forget(fact) : setForgetting(fact))} style={styles.forget}>
          <Text style={[type.strong, { fontSize: 15, color: palette.text }]}>Forget</Text>
        </Tap>
      ) : null}
    </View>
  );

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <View style={styles.header}>
        <RoundButton label="Back" onPress={() => router.back()} size={48}><Icon name="back" size={24} /></RoundButton>
        <Text accessibilityRole="header" style={[type.heading, { fontSize: 22, flex: 1, textAlign: 'center', color: palette.text }]}>What Dado knows</Text>
        <View style={{ width: 48 }} />
      </View>
      <ScrollView contentContainerStyle={[styles.body, wide && { maxWidth: 760 }]} keyboardShouldPersistTaps="handled">
        <View style={styles.intro}>
          <Dado size={96} />
          <Text style={[type.body, { color: palette.textMuted, flex: 1 }]}>
            I learn from our chats and your calendar so my ideas fit you. Forget anything that&apos;s wrong or private.
          </Text>
        </View>

        {(facts?.length ?? 0) > 6 && (
          <TextInput value={search} onChangeText={setSearch} placeholder="Search what Dado knows" placeholderTextColor={palette.textMuted}
            accessibilityLabel="Search what Dado knows" style={[inputStyle, { backgroundColor: palette.surface }]} />
        )}

        {groups.length < 2 && <View style={styles.frame}>
          {error ? <View style={styles.row}><Notice tone="danger" text={error} style={{ marginTop: 0 }} /></View> : null}
          {facts === null && !error ? <View style={styles.row}><Text style={[type.body, { color: palette.textMuted }]}>Loading…</Text></View> : null}
          {facts && facts.length === 0 ? (
            <View style={[styles.row, { flexDirection: 'column', alignItems: 'flex-start', gap: 10 }]}>
              <Text style={[type.strong, { color: palette.text }]}>Nothing yet</Text>
              <Text style={[type.small, { color: palette.textMuted }]}>Tell Dado about your week or your favorite coffee spot, and it shows up here. So do habits, once I spot a few weeks of them.</Text>
              <Tap label="Chat with Dado" onPress={() => router.push('/chat')} style={styles.cta}>
                <Text style={[type.strong, { color: palette.white }]}>Chat with Dado</Text>
              </Tap>
            </View>
          ) : null}
          {facts && facts.length > 0 && shown.length === 0 ? (
            <View style={styles.row}><Text style={[type.body, { color: palette.textMuted }]}>Nothing matches &ldquo;{search}&rdquo;.</Text></View>
          ) : null}
          {groups.length === 1 ? groups[0].list.map(row) : null}
        </View>}
        {groups.length > 1 ? groups.map((group) => (
          <View key={group.title} style={{ gap: 10 }}>
            <Text accessibilityRole="header" style={[type.heading, { color: palette.text, paddingHorizontal: 4 }]}>{group.title}</Text>
            <View style={styles.frame}>{group.list.map(row)}</View>
          </View>
        )) : null}
        {!canForget && facts && facts.length > 0 ? <Notice text="Forgetting single facts arrives with the next server update." /> : null}
      </ScrollView>

      <Confirm visible={!!forgetting} title={`Forget \u201C${forgetting?.fact ?? ''}\u201D?`}
        body="Dado stops using this for suggestions. This can't be undone." confirmLabel="Forget it"
        onConfirm={() => forgetting && forget(forgetting)} onCancel={() => setForgetting(null)} />
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingVertical: space.md },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 40, gap: 16 },
  intro: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  frame: { backgroundColor: palette.surface, borderRadius: 24, borderWidth: 1, borderColor: palette.line, overflow: 'hidden' },
  row: { minHeight: 64, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 18, paddingVertical: 12 },
  hairline: { borderTopWidth: 1, borderTopColor: palette.line },
  forget: { minHeight: 44, paddingHorizontal: 16, borderRadius: 22, backgroundColor: palette.background, justifyContent: 'center' },
  cta: { minHeight: 44, paddingHorizontal: 18, borderRadius: 22, backgroundColor: palette.text, justifyContent: 'center' },
});
