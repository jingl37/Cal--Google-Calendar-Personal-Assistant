import { Image } from 'expo-image';
import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, type TextInputInstance, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain, type Pose } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { HoldToTalkButton, ListeningPill } from '@/components/hold-to-talk';
import { Icon, type IconName } from '@/components/icons';
import { RoundButton, Tap } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { appendFile, canTakePhotos, pickAttachment, type Picked, type PickFrom } from '@/lib/attach';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { useSession } from '@/lib/session';
import { dayOf, deviceTimeZone, formatTime, fromIsoDate } from '@/lib/time';
import type { ChatCard, ChatReply } from '@/lib/types';
import { palette, shadow, space, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';
import { useHoldToTalk } from '@/lib/voice';

type Message =
  | { id: string; role: 'you' | 'dado'; text: string; file?: Picked }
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
  const [choosing, setChoosing] = useState(false);
  const [attached, setAttached] = useState<Picked | null>(null);
  const [attachProblem, setAttachProblem] = useState<string | null>(null);
  const conversationId = useRef<string | null>(null);
  const input = useRef<TextInputInstance>(null);
  const sentPrompt = useRef(false);

  useEffect(() => () => { brain.watch(null); brain.rest(); }, []);
  const voice = useHoldToTalk((text) => send(text, attached));

  function react(mood: Pose) {
    brain.watch(null);
    brain.play([mood, REACT_MS[mood] ?? 1800]);
  }

  async function attach(from: PickFrom) {
    setChoosing(false);
    setAttachProblem(null);
    try {
      const file = await pickAttachment(from);
      if (!file) return;
      setAttached(file);
      brain.play(['gasp', 700], ['focus', 1200]);
      input.current?.focus();
    } catch (caught) {
      setAttachProblem(caught instanceof Error ? caught.message : 'That didn\u2019t open. Try again.');
    }
  }

  async function send(text: string, file: Picked | null = null) {
    const message = text.trim();
    if ((!message && !file) || busy) return;
    haptic.tap();
    setDraft('');
    setAttached(null);
    setChoosing(false);
    setMessages((m) => [...m, { id: `u${Date.now()}`, role: 'you', text: message, file: file ?? undefined }]);
    setBusy(true);
    brain.rest();
    brain.watch('think');
    try {
      const body = {
        message,
        conversation_id: conversationId.current,
        timezone: deviceTimeZone(),
        name: session?.user.user_metadata?.full_name ?? session?.user.email?.split('@')[0] ?? 'there',
      };
      let form: FormData | null = null;
      if (file) {
        form = new FormData();
        for (const [key, value] of Object.entries(body)) if (value) form.append(key, value);
        await appendFile(form, 'file', file);
      }
      const reply = await api<ChatReply>(form ? '/api/chat/attachment' : '/api/chat', { method: 'POST', body: form ?? body });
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
              <View style={{ gap: 6 }}>
                {item.file ? <SentFile file={item.file} /> : null}
                {item.text ? (
                  <View style={[styles.bubble, item.role === 'you' ? styles.you : styles.dado]}>
                    <Text selectable style={[styles.text, item.role === 'you' && { color: palette.white }]}>{item.text}</Text>
                  </View>
                ) : null}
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
        {attachProblem ? (
          <Tap label={attachProblem} onPress={() => setAttachProblem(null)} style={styles.voiceError}>
            <Text style={[type.small, { color: palette.text }]}>{attachProblem}</Text>
          </Tap>
        ) : null}
        {choosing ? (
          <View accessibilityRole="menu" style={styles.menu}>
            {canTakePhotos ? <MenuRow icon="camera" label="Take a picture" onPress={() => attach('camera')} /> : null}
            <MenuRow icon="image" label="Photo album" onPress={() => attach('photos')} />
            <MenuRow icon="file" label="Files" onPress={() => attach('files')} />
          </View>
        ) : null}
        {attached ? (
          <View style={styles.attached}>
            {attached.mime.startsWith('image/')
              ? <Image source={{ uri: attached.uri }} accessibilityLabel="Your photo" style={styles.thumb} contentFit="cover" />
              : <View style={styles.thumb}><Icon name="file" /></View>}
            <Text style={[type.small, { color: palette.text, flex: 1 }]} numberOfLines={1}>{attached.mime.startsWith('image/') ? 'Photo' : attached.name}</Text>
            <Tap label="Remove it" onPress={() => setAttached(null)} style={styles.detach}><Icon name="close" size={18} /></Tap>
          </View>
        ) : null}
        <View style={styles.composer}>
          <RoundButton label={choosing ? 'Close' : 'Add a photo or file'} onPress={() => setChoosing(!choosing)} size={52}>
            <Icon name={choosing ? 'close' : 'plus'} size={24} weight={2.4} />
          </RoundButton>
          <TextInput
            ref={input}
            accessibilityLabel="Message Dado"
            value={draft}
            onChangeText={(text) => { setDraft(text); watchCaret(text.length); }}
            onFocus={() => watchCaret(draft.length)}
            onBlur={() => brain.watch(null)}
            onSubmitEditing={() => send(draft, attached)}
            placeholder={attached ? 'Add a note (optional)' : 'Message Dado'}
            placeholderTextColor={palette.textMuted}
            returnKeyType="send"
            style={styles.input}
          />
          {draft.trim() || attached ? (
            <RoundButton label="Send" onPress={() => send(draft, attached)} size={60} dark>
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

function MenuRow({ icon, label, onPress }: { icon: IconName; label: string; onPress: () => void }) {
  return (
    <Tap label={label} onPress={onPress} style={styles.menuRow}>
      <Icon name={icon} />
      <Text style={[type.body, { color: palette.text }]}>{label}</Text>
    </Tap>
  );
}

function SentFile({ file }: { file: Picked }) {
  if (file.mime.startsWith('image/')) return <Image source={{ uri: file.uri }} accessibilityLabel="Your photo" style={styles.sentPhoto} contentFit="cover" />;
  return (
    <View style={[styles.bubble, styles.you, { flexDirection: 'row', alignItems: 'center', gap: 10 }]}>
      <Icon name="file" color={palette.white} />
      <Text style={[styles.text, { color: palette.white, flexShrink: 1 }]} numberOfLines={1}>{file.name}</Text>
    </View>
  );
}

function ChangeCard({ card, undone, onUndo }: { card: ChatCard; undone: boolean; onUndo: () => void }) {
  const start = card.start ? fromIsoDate(dayOf(card.start)) : null;
  const verb = card.action === 'delete' ? 'Removed' : card.action === 'update' ? 'Changed' : card.kind === 'task' ? 'New to-do' : 'Added';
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
  menu: { alignSelf: 'flex-start', minWidth: 220, marginHorizontal: space.lg, marginBottom: 8, paddingVertical: 6, borderRadius: 24, backgroundColor: palette.surface, ...shadow.float },
  menuRow: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 14, paddingHorizontal: 18 },
  attached: { flexDirection: 'row', alignItems: 'center', gap: 12, marginHorizontal: space.lg, marginBottom: 8, padding: 8, borderRadius: 22, backgroundColor: palette.surface },
  thumb: { width: 52, height: 52, borderRadius: 16, backgroundColor: palette.limeSoft, alignItems: 'center', justifyContent: 'center' },
  detach: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  sentPhoto: { alignSelf: 'flex-end', width: 200, height: 200, borderRadius: 24, borderBottomRightRadius: 6, backgroundColor: palette.limeSoft },
  chip: { height: 44, paddingHorizontal: 16, borderRadius: 22, backgroundColor: palette.surface, justifyContent: 'center' },
  composer: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: space.lg, paddingBottom: space.md },
  input: { flex: 1, minWidth: 0, height: 60, borderRadius: 30, paddingHorizontal: 24, backgroundColor: palette.surface, color: palette.text, fontSize: 17 },
});
