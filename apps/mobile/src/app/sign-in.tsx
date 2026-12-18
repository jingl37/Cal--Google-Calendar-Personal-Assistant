import { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Mascot } from '@/components/mascot';
import { Button, Notice } from '@/components/ui';
import { missingConfig } from '@/lib/config';
import { supabase } from '@/lib/supabase';
import { radius, space, type, usePalette } from '@/lib/theme';

export default function SignInScreen() {
  const palette = usePalette();
  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; tone: 'muted' | 'danger' } | null>(null);

  async function submit() {
    setBusy(true);
    setMessage(null);
    const result = mode === 'signup'
      ? await supabase.auth.signUp({ email: email.trim(), password })
      : await supabase.auth.signInWithPassword({ email: email.trim(), password });
    if (result.error) setMessage({ text: result.error.message, tone: 'danger' });
    else if (mode === 'signup' && !result.data.session) {
      setMessage({ text: 'Check your email to confirm your account, then sign in.', tone: 'muted' });
      setMode('signin');
    }
    setBusy(false);
  }

  const input = [type.body, styles.input, { color: palette.text, borderColor: palette.border, backgroundColor: palette.surface }];

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={styles.body}>
        <View style={{ alignItems: 'center', marginBottom: space.xl }}>
          <Mascot size={88} color={palette.accent} mood="happy" />
          <Text style={[type.title, { color: palette.text, marginTop: space.md }]}>Hi, I&apos;m Cal</Text>
          <Text style={[type.body, { color: palette.textMuted, textAlign: 'center', marginTop: space.xs }]}>
            All your calendars, tasks and plans in one place.
          </Text>
        </View>

        {missingConfig.length > 0 && (
          <Notice tone="danger" text={`Missing settings: ${missingConfig.join(', ')}. Add them to apps/mobile/.env and restart.`} />
        )}

        <Text style={[type.label, { color: palette.textMuted }]}>EMAIL</Text>
        <TextInput
          accessibilityLabel="Email"
          value={email}
          onChangeText={setEmail}
          autoCapitalize="none"
          autoComplete="email"
          keyboardType="email-address"
          textContentType="emailAddress"
          style={input}
        />
        <Text style={[type.label, { color: palette.textMuted, marginTop: space.md }]}>PASSWORD</Text>
        <TextInput
          accessibilityLabel="Password"
          value={password}
          onChangeText={setPassword}
          secureTextEntry
          autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
          textContentType={mode === 'signup' ? 'newPassword' : 'password'}
          onSubmitEditing={submit}
          style={input}
        />
        <View style={{ marginTop: space.lg }}>
          <Button label={mode === 'signup' ? 'Create account' : 'Sign in'} onPress={submit} busy={busy} disabled={!email || !password} />
        </View>
        {message ? <Notice text={message.text} tone={message.tone} /> : null}
        <Pressable accessibilityRole="button" onPress={() => setMode(mode === 'signup' ? 'signin' : 'signup')} style={{ marginTop: space.lg, alignSelf: 'center' }} hitSlop={8}>
          <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>
            {mode === 'signup' ? 'Have an account? Sign in' : 'New here? Create an account'}
          </Text>
        </Pressable>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  body: { flex: 1, justifyContent: 'center', padding: space.xl },
  input: { minHeight: 48, borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.md, paddingHorizontal: space.md, marginTop: space.xs },
});
