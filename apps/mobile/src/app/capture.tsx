import { Image } from 'expo-image';
import { router } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Icon } from '@/components/icons';
import { Button, Card, Notice, RoundButton, Tap } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { appendFile, pickAttachment, type Picked } from '@/lib/attach';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { deviceTimeZone } from '@/lib/time';
import type { InboxItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';

/**
 * Paste a message, or pick a screenshot of one, and Dado finds the plans in it.
 * They land in "Waiting for you"; the message itself is not kept.
 */
export default function CaptureScreen() {
  const { wide } = useLayout();
  const [text, setText] = useState('');
  const [picture, setPicture] = useState<Picked | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function choose() {
    setProblem(null);
    try {
      const file = await pickAttachment('photos');
      if (file) setPicture(file);
    } catch (caught) {
      setProblem(caught instanceof Error ? caught.message : 'That didn\u2019t open. Try again.');
    }
  }

  async function find() {
    if (!text.trim() && !picture) { setProblem('Paste a message or choose a screenshot first.'); return; }
    setProblem(null);
    setBusy(true);
    brain.play(['focus', 0]);
    try {
      const form = new FormData();
      form.append('timezone', deviceTimeZone());
      if (text.trim()) form.append('text', text.trim());
      if (picture) await appendFile(form, 'file', picture);
      const { items, found } = await api<{ items: InboxItem[]; found: number }>('/api/extract', { method: 'POST', body: form });
      if (!items.length) {
        brain.play(['nope', 1200]);
        setProblem(found ? 'Those plans are already waiting for you.' : 'I didn\u2019t find a plan in that one.');
        return;
      }
      haptic.success();
      brain.play(['happy', 1400]);
      setText('');
      setPicture(null);
      router.replace('/inbox');
    } catch (error) {
      brain.play(['nope', 1200]);
      setProblem(error instanceof ApiError ? error.message : 'I couldn\u2019t read that. Try again.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <View style={styles.header}>
        <RoundButton label="Close" onPress={() => router.back()} size={48}><Icon name="close" size={22} /></RoundButton>
        <Text accessibilityRole="header" style={[type.heading, styles.title]}>Plans from a message</Text>
        <View style={{ width: 48 }} />
      </View>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={[styles.body, wide && { maxWidth: 720 }]} keyboardShouldPersistTaps="handled">
          <Card style={{ gap: space.md }}>
            <TextInput value={text} onChangeText={(t) => { setText(t); setProblem(null); }} multiline maxLength={12000}
              accessibilityLabel="The message" placeholder="Paste the message here" placeholderTextColor={palette.textMuted}
              textAlignVertical="top" style={styles.input} />
            {picture ? (
              <View style={styles.picture}>
                <Image source={{ uri: picture.uri }} accessibilityLabel="Your screenshot" style={styles.thumb} contentFit="cover" />
                <Text style={[type.body, { flex: 1, color: palette.text }]}>Screenshot</Text>
                <Tap label="Remove the screenshot" onPress={() => setPicture(null)} style={styles.remove}><Icon name="close" size={18} /></Tap>
              </View>
            ) : (
              <Button label="Choose a screenshot" kind="soft" height={50} onPress={choose} />
            )}
          </Card>
          <Text style={[type.small, { color: palette.textMuted, textAlign: 'center' }]}>Cal reads it once and doesn&apos;t keep it. Nothing is added until you say yes.</Text>
        </ScrollView>
        <View style={[styles.footer, wide && { maxWidth: 720 }]}>
          <Button label="Find the plans" busy={busy} onPress={find} />
          {problem ? <Notice tone="danger" text={problem} /> : null}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingVertical: space.md },
  title: { fontSize: 22, flex: 1, textAlign: 'center', color: palette.text },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 24, gap: 14 },
  input: { minHeight: 180, borderRadius: 18, padding: 18, backgroundColor: palette.background, color: palette.text, fontSize: 17, lineHeight: 24 },
  picture: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  thumb: { width: 56, height: 56, borderRadius: 16, backgroundColor: palette.limeSoft },
  remove: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  footer: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: space.md, gap: space.sm },
});
