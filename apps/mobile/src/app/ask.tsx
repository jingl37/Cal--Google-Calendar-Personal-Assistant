import { router } from 'expo-router';
import { useRef, useState } from 'react';
import { FlatList, KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Mascot, type MascotMood } from '@/components/mascot';
import { api, ApiError } from '@/lib/api';
import { useSession } from '@/lib/session';
import { deviceTimeZone } from '@/lib/time';
import type { ChatReply } from '@/lib/types';
import { radius, space, type, usePalette } from '@/lib/theme';
import { useUndo } from '@/lib/undo';

type Message = { id: string; role: 'user' | 'cal'; text: string };

const STARTERS = ['What does my week look like?', 'Find two hours to study before Friday', 'Remind me to email my TA tomorrow'];

export default function AskScreen() {
  const palette = usePalette();
  const { session } = useSession();
  const { offerUndo } = useUndo();
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState('');
  const [mood, setMood] = useState<MascotMood>('idle');
  const conversationId = useRef<string | null>(null);
  const list = useRef<FlatList<Message>>(null);

  async function send(text: string) {
    const message = text.trim();
    if (!message || mood === 'thinking') return;
    setDraft('');
    setMessages((current) => [...current, { id: `u${Date.now()}`, role: 'user', text: message }]);
    setMood('thinking');
    try {
      const reply = await api<ChatReply>('/api/chat', {
        method: 'POST',
        body: {
          message,
          conversation_id: conversationId.current,
          timezone: deviceTimeZone(),
          name: session?.user.email?.split('@')[0] ?? 'there',
        },
      });
      conversationId.current = reply.conversation_id;
      setMessages((current) => [...current, { id: `c${Date.now()}`, role: 'cal', text: reply.response }]);
      setMood(reply.action_ids.length ? 'happy' : 'idle');
      const n = reply.action_ids.length;
      if (n) offerUndo({ actionIds: reply.action_ids, message: n === 1 ? 'Cal made 1 change' : `Cal made ${n} changes` });
    } catch (error) {
      setMessages((current) => [...current, {
        id: `e${Date.now()}`,
        role: 'cal',
        text: error instanceof ApiError ? error.message : 'Something went wrong. Try again.',
      }]);
      setMood('oops');
    }
  }

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <View style={styles.header}>
          <Mascot size={40} mood={mood} color={palette.accent} />
          <Text style={[type.heading, { color: palette.text, flex: 1 }]}>{mood === 'thinking' ? 'Cal is thinking…' : 'Ask Cal'}</Text>
          <Pressable accessibilityRole="button" onPress={() => router.back()} hitSlop={10}>
            <Text style={[type.heading, { color: palette.accent }]}>Done</Text>
          </Pressable>
        </View>

        <FlatList
          ref={list}
          data={messages}
          keyExtractor={(m) => m.id}
          contentContainerStyle={{ padding: space.lg, gap: space.sm, flexGrow: 1 }}
          onContentSizeChange={() => list.current?.scrollToEnd({ animated: true })}
          ListEmptyComponent={
            <View style={{ gap: space.sm, marginTop: space.lg }}>
              <Text style={[type.body, { color: palette.textMuted }]}>Tell me what to add, move or plan. I&apos;ll do it right away, and you can undo anything.</Text>
              {STARTERS.map((starter) => (
                <Pressable key={starter} accessibilityRole="button" onPress={() => send(starter)}
                  style={[styles.starter, { borderColor: palette.border, backgroundColor: palette.surface }]}>
                  <Text style={[type.body, { color: palette.text }]}>{starter}</Text>
                </Pressable>
              ))}
            </View>
          }
          renderItem={({ item }) => (
            <View style={[styles.bubble, item.role === 'user'
              ? { alignSelf: 'flex-end', backgroundColor: palette.accent }
              : { alignSelf: 'flex-start', backgroundColor: palette.surface, borderColor: palette.border, borderWidth: StyleSheet.hairlineWidth }]}>
              <Text style={[type.body, { color: item.role === 'user' ? '#fff' : palette.text }]}>{item.text}</Text>
            </View>
          )}
        />

        <View style={[styles.composer, { borderTopColor: palette.border, backgroundColor: palette.surface }]}>
          <TextInput
            accessibilityLabel="Message Cal"
            value={draft}
            onChangeText={setDraft}
            placeholder="Message Cal"
            placeholderTextColor={palette.textMuted}
            multiline
            style={[type.body, styles.input, { color: palette.text }]}
          />
          <Pressable accessibilityRole="button" onPress={() => send(draft)} disabled={!draft.trim() || mood === 'thinking'} hitSlop={8}>
            <Text style={[type.heading, { color: draft.trim() ? palette.accent : palette.textMuted }]}>Send</Text>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: space.md, paddingHorizontal: space.lg, paddingVertical: space.md },
  starter: { borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.md, padding: space.md },
  bubble: { maxWidth: '85%', borderRadius: radius.lg, paddingHorizontal: space.md, paddingVertical: space.sm },
  composer: { flexDirection: 'row', alignItems: 'flex-end', gap: space.md, padding: space.md, borderTopWidth: StyleSheet.hairlineWidth },
  input: { flex: 1, maxHeight: 120, minHeight: 40, paddingTop: 10 },
});
