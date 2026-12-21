import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, type TextInputInstance, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain, type Pose } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { HoldToTalkButton, ListeningPill } from '@/components/hold-to-talk';
import { Icon } from '@/components/icons';
import { RoundButton, Tap } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { useSession } from '@/lib/session';
import { deviceTimeZone, formatTime } from '@/lib/time';
import type { ChatCard, ChatReply } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';
import { useHoldToTalk } from '@/lib/voice';

type Message =
  | { id: string; role: 'you' | 'dado'; text: string }
  | { id: string; role: 'card'; card: ChatCard; undone?: boolean };

const CHIPS = ['What\u2019s on today?', 'Find time to study', 'I\u2019m running late', 'Plan my evening'];
const REACT_MS: Record<string, number> = { happy: 2600, run: 3200, clash: 3600, ready: 1800, nope: 0 };

export default function ChatScreen() {
  const params = useLocalSearchParams<{ prompt?: string; hello?: string }>();
  const { wide } = useLayout();
  const { session } = useSession();
  const { toast } = useUndo();
  const [messages, setMessages] = useState<Message[]>(() => [{
    id: 'hello', role: 'dado', text: params.hello?.trim() || 'Hi! What are we planning?',
  }]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const conversationId = useRef<string | null>(null);
  const input = useRef<TextInputInstance>(null);
  const sentPrompt = useRef(false);

  useEffect(() => () => { brain.watch(null); brain.rest(); }, []);
  const voice = useHoldToTalk((text) => send(text));

  function react(mood: Pose) {
    brain.watch(null);
    brain.play([mood, REACT_MS[mood] ?? 1800]);
  }

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    haptic.tap();
    setDraft('');
    setMessages((m) => [...m, { id: `u${Date.now()}`, role: 'you', text: message }]);
    setBusy(true);
    brain.rest();
    brain.watch('think');
    try {
      const reply = await api<ChatReply>('/api/chat', {
        method: 'POST',
        body: {
          message,
          conversation_id: conversationId.current,
          timezone: deviceTimeZone(),
          name: session?.user.user_metadata?.full_name ?? session?.user.email?.split('@')[0] ?? 'there',
        },
      });
      conversationId.current = reply.conversation_id;
      setMessages((m) => [
        ...m,
        { id: `d${Date.now()}`, role: 'dado', text: reply.response },
        ...reply.cards.map((card) => ({ id: `c${card.action_id}`, role: 'card' as const, card })),
      ]);
      if (reply.cards.length) haptic.success();
      react(reply.mood ?? 'ready');
    } catch (error) {
      haptic.warn();
      setMessages((m) => [...m, {
        id: `e${Date.now()}`, role: 'dado',
        text: error instanceof ApiError ? error.message : 'Something went wrong. Try again.',
      }]);
      react('nope');
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (params.prompt && !sentPrompt.current) {
      sentPrompt.current = true;
      send(params.prompt);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.prompt]);

  async function undoCard(id: string, card: ChatCard) {
    try {
      await api(`/api/actions/${card.action_id}/undo`, { method: 'POST' });
      setMessages((m) => m.map((x) => (x.id === id && x.role === 'card' ? { ...x, undone: true } : x)));
      brain.play(['nope', 0]);
      toast({ message: `Undid "${card.title}"` });
    } catch (error) {
      toast({ message: error instanceof ApiError ? error.message : "Couldn't undo that." });
    }
  }

  function watchCaret(length: number) {
    input.current?.measureInWindow((x, y, width, height) => {
      brain.watch('text', { x: x + 24 + Math.min(length * 9, width - 70), y: y + height / 2 });
    });
  }

  const shown = [...messages].reverse();

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={[{ flex: 1 }, wide && { width: '100%', maxWidth: 800, alignSelf: 'center' }]}>
        <View style={styles.header}>
          <RoundButton label="Back to home" onPress={() => router.back()} size={48}>
            <Icon name="back" size={24} />
          </RoundButton>
          <Text accessibilityRole="header" style={[type.heading, { fontSize: 24, flex: 1, textAlign: 'center', color: palette.text }]}>Dado</Text>
          <View style={{ width: 68, height: 48 }}>
            <View style={{ position: 'absolute', right: -6, top: -18 }}>
              <Dado size={80} />
            </View>
          </View>
        </View>

        <FlatList
          inverted
          data={shown}
          keyExtractor={(m) => m.id}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ paddingHorizontal: space.lg, paddingVertical: space.md, gap: 12 }}
          ListHeaderComponent={busy ? <View style={[styles.bubble, styles.dado]}><Text style={styles.text}>Let me look…</Text></View> : undefined}
          renderItem={({ item }) => item.role === 'card'
            ? <ChangeCard card={item.card} undone={!!item.undone} onUndo={() => undoCard(item.id, item.card)} />
            : (
              <View style={[styles.bubble, item.role === 'you' ? styles.you : styles.dado]}>
                <Text selectable style={[styles.text, item.role === 'you' && { color: palette.white }]}>{item.text}</Text>
              </View>
            )}
        />

        <ScrollView horizontal showsHorizontalScrollIndicator={false} keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ gap: space.sm, paddingHorizontal: space.lg, paddingBottom: space.sm }} style={{ flexGrow: 0 }}>
          {CHIPS.map((chip) => (
            <Tap key={chip} label={chip} onPress={() => send(chip)} disabled={busy} style={styles.chip}>
              <Text style={[type.small, { color: palette.text }]}>{chip}</Text>
            </Tap>
          ))}
        </ScrollView>

        <ListeningPill state={voice.state} heard={voice.heard} />
        {voice.error ? (
          <Tap label={voice.error} onPress={voice.clearError} style={styles.voiceError}>
            <Text style={[type.small, { color: palette.text }]}>{voice.error}</Text>
          </Tap>
        ) : null}
        <View style={styles.composer}>
          <RoundButton label="Add a class schedule or syllabus" onPress={() => router.push('/import')} size={52}>
            <Icon name="plus" size={24} weight={2.4} />
          </RoundButton>
          <TextInput
            ref={input}
            accessibilityLabel="Message Dado"
            value={draft}
            onChangeText={(text) => { setDraft(text); watchCaret(text.length); }}
            onFocus={() => watchCaret(draft.length)}
            onBlur={() => brain.watch(null)}
            onSubmitEditing={() => send(draft)}
            placeholder="Message Dado"
            placeholderTextColor={palette.textMuted}
            returnKeyType="send"
            style={styles.input}
          />
          {draft.trim() ? (
            <RoundButton label="Send" onPress={() => send(draft)} size={60} dark>
              <Icon name="send" size={24} color={palette.white} weight={2.6} />
            </RoundButton>
          ) : (
            <HoldToTalkButton state={voice.state} onStart={() => { brain.play(['ready', 0]); voice.start(); }}
              onStop={() => { brain.rest(); voice.stop(); }} />
          )}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function ChangeCard({ card, undone, onUndo }: { card: ChatCard; undone: boolean; onUndo: () => void }) {
  const start = card.start ? new Date(card.start) : null;
  const verb = card.action === 'delete' ? 'Removed' : card.action === 'update' ? 'Moved' : card.kind === 'task' ? 'New to-do' : 'Added';
  const when = start && card.start && card.start.length > 10
    ? `${formatTime(card.start)}${card.end && card.end.length > 10 ? ` to ${formatTime(card.end)}` : ''}`
    : start ? 'All day' : 'Anytime';
  return (
    <View style={[styles.card, undone && { opacity: 0.6 }]}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 14 }}>
        <View style={styles.dateTile}>
          <Text style={{ fontSize: 13, color: palette.text }}>{start ? start.toLocaleDateString([], { weekday: 'short' }) : '—'}</Text>
          <Text style={{ fontSize: 24, fontWeight: '700', color: palette.text }}>{start ? start.getDate() : '✓'}</Text>
        </View>
        <View style={{ flex: 1 }}>
          <Text style={[type.caption, { color: palette.textMuted }]}>{undone ? 'Undone' : verb}</Text>
          <Text style={[type.heading, { color: palette.text, textDecorationLine: undone ? 'line-through' : 'none' }]} numberOfLines={2}>{card.title}</Text>
          <Text style={[type.small, { color: palette.textMuted }]}>{when}</Text>
        </View>
      </View>
      {!undone && (
        <View style={{ flexDirection: 'row', gap: 8 }}>
          <Tap label={`Undo ${card.title}`} onPress={onUndo} style={[styles.cardButton, { backgroundColor: palette.background }]}>
            <Text style={[type.strong, { color: palette.text }]}>Undo</Text>
          </Tap>
          <Tap label="See it" onPress={() => { router.back(); router.navigate(card.kind === 'task' ? '/todo' : '/calendar'); }}
            style={[styles.cardButton, { backgroundColor: palette.text }]}>
            <Text style={[type.strong, { color: palette.white }]}>{card.kind === 'task' ? 'See to-dos' : 'See calendar'}</Text>
          </Tap>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingTop: space.md, paddingBottom: space.md },
  bubble: { maxWidth: '78%', paddingVertical: 13, paddingHorizontal: 18 },
  you: { alignSelf: 'flex-end', backgroundColor: palette.text, borderRadius: 24, borderBottomRightRadius: 6 },
  dado: { alignSelf: 'flex-start', backgroundColor: palette.surface, borderRadius: 24, borderBottomLeftRadius: 6 },
  text: { ...type.body, color: palette.text },
  card: { alignSelf: 'stretch', padding: 16, borderRadius: 28, backgroundColor: palette.surface, gap: 14 },
  dateTile: { width: 56, height: 60, borderRadius: 18, backgroundColor: palette.lime, alignItems: 'center', justifyContent: 'center' },
  cardButton: { flex: 1, height: 50, borderRadius: 25, alignItems: 'center', justifyContent: 'center' },
  voiceError: { marginHorizontal: 16, marginBottom: 8, padding: 12, borderRadius: 18, backgroundColor: palette.limeSoft },
  chip: { height: 44, paddingHorizontal: 16, borderRadius: 22, backgroundColor: palette.surface, justifyContent: 'center' },
  composer: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: space.lg, paddingBottom: space.md },
  input: { flex: 1, minWidth: 0, height: 60, borderRadius: 30, paddingHorizontal: 24, backgroundColor: palette.surface, color: palette.text, fontSize: 17 },
});
