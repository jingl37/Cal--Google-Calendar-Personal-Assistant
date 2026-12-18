import * as AppleAuthentication from 'expo-apple-authentication';
import { useEffect, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, useColorScheme, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { Mascot } from '@/components/mascot';
import { Button, Notice } from '@/components/ui';
import {
  appleSignInAvailable,
  normalizePhone,
  sendPhoneCode,
  signInWithApple,
  signInWithGoogle,
  verifyPhoneCode,
  type SignInResult,
} from '@/lib/auth';
import { missingConfig } from '@/lib/config';
import { supabase } from '@/lib/supabase';
import { radius, space, type, usePalette } from '@/lib/theme';

type Mode = 'choose' | 'phone' | 'code' | 'email';
type Message = { text: string; tone: 'muted' | 'danger' } | null;

export default function SignInScreen() {
  const palette = usePalette();
  const scheme = useColorScheme();
  const [mode, setMode] = useState<Mode>('choose');
  const [appleReady, setAppleReady] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<Message>(null);
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [newAccount, setNewAccount] = useState(false);

  useEffect(() => {
    appleSignInAvailable().then(setAppleReady).catch(() => setAppleReady(false));
  }, []);

  async function run(key: string, action: () => Promise<SignInResult>, after?: () => void) {
    setBusy(key);
    setMessage(null);
    try {
      const result = await action();
      if (result.ok) after?.();
      else if (!('cancelled' in result)) setMessage({ text: result.message, tone: 'danger' });
    } finally {
      setBusy(null);
    }
  }

  function sendCode() {
    const normalized = normalizePhone(phone);
    if (!normalized) {
      setMessage({ text: 'Enter a full phone number, like (416) 555-0134 or +44 7700 900123.', tone: 'danger' });
      return;
    }
    setPhone(normalized);
    run('phone', () => sendPhoneCode(normalized), () => {
      setMode('code');
      setMessage({ text: `We texted a code to ${normalized}.`, tone: 'muted' });
    });
  }

  async function emailSubmit() {
    setBusy('email');
    setMessage(null);
    const result = newAccount
      ? await supabase.auth.signUp({ email: email.trim(), password })
      : await supabase.auth.signInWithPassword({ email: email.trim(), password });
    if (result.error) setMessage({ text: result.error.message, tone: 'danger' });
    else if (newAccount && !result.data.session) {
      setMessage({ text: 'Check your email to confirm your account, then sign in.', tone: 'muted' });
      setNewAccount(false);
    }
    setBusy(null);
  }

  const input = [type.body, styles.input, { color: palette.text, borderColor: palette.border, backgroundColor: palette.surface }];
  const back = (
    <Pressable accessibilityRole="button" onPress={() => { setMode('choose'); setMessage(null); }} hitSlop={8} style={styles.link}>
      <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>Other ways to sign in</Text>
    </Pressable>
  );

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={styles.body} keyboardShouldPersistTaps="handled">
          <View style={{ alignItems: 'center', marginBottom: space.xl }}>
            <Mascot size={88} color={palette.accent} mood="happy" />
            <Text style={[type.title, { color: palette.text, marginTop: space.md }]}>Hi, I&apos;m Cal</Text>
            <Text style={[type.body, { color: palette.textMuted, textAlign: 'center', marginTop: space.xs }]}>
              All your calendars, tasks and plans in one place.
            </Text>
          </View>

          {missingConfig.length > 0 && (
            <Notice tone="danger" text={`Missing settings: ${missingConfig.join(', ')}. Add them to apps/mobile/.env and restart Expo.`} />
          )}

          {mode === 'choose' && (
            <View style={{ gap: space.md }}>
              {appleReady && (
                <AppleAuthentication.AppleAuthenticationButton
                  buttonType={AppleAuthentication.AppleAuthenticationButtonType.CONTINUE}
                  buttonStyle={scheme !== 'dark'
                    ? AppleAuthentication.AppleAuthenticationButtonStyle.BLACK
                    : AppleAuthentication.AppleAuthenticationButtonStyle.WHITE}
                  cornerRadius={radius.md}
                  style={{ height: 48 }}
                  onPress={() => run('apple', signInWithApple)}
                />
              )}
              <Button label="Continue with Google" kind="secondary" onPress={() => run('google', signInWithGoogle)} busy={busy === 'google'} />
              <Button label="Continue with phone number" kind="secondary" onPress={() => { setMode('phone'); setMessage(null); }} />
              <Text style={[type.small, { color: palette.textMuted, textAlign: 'center' }]}>
                Google also connects your Google Calendar.
              </Text>
              <Pressable accessibilityRole="button" onPress={() => { setMode('email'); setMessage(null); }} hitSlop={8} style={styles.link}>
                <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>Use email instead</Text>
              </Pressable>
            </View>
          )}

          {mode === 'phone' && (
            <View>
              <Text style={[type.label, { color: palette.textMuted }]}>PHONE NUMBER</Text>
              <TextInput
                accessibilityLabel="Phone number"
                value={phone}
                onChangeText={setPhone}
                keyboardType="phone-pad"
                autoComplete="tel"
                textContentType="telephoneNumber"
                placeholder="(416) 555-0134"
                placeholderTextColor={palette.textMuted}
                onSubmitEditing={sendCode}
                style={input}
              />
              <View style={{ marginTop: space.lg }}>
                <Button label="Text me a code" onPress={sendCode} busy={busy === 'phone'} disabled={!phone.trim()} />
              </View>
              {back}
            </View>
          )}

          {mode === 'code' && (
            <View>
              <Text style={[type.label, { color: palette.textMuted }]}>6-DIGIT CODE</Text>
              <TextInput
                accessibilityLabel="Code from the text message"
                value={code}
                onChangeText={(text) => setCode(text.replace(/\D/g, '').slice(0, 6))}
                keyboardType="number-pad"
                autoComplete="sms-otp"
                textContentType="oneTimeCode"
                onSubmitEditing={() => run('code', () => verifyPhoneCode(phone, code))}
                style={[input, { letterSpacing: 6, fontSize: 22 }]}
              />
              <View style={{ marginTop: space.lg }}>
                <Button label="Sign in" onPress={() => run('code', () => verifyPhoneCode(phone, code))} busy={busy === 'code'} disabled={code.length < 6} />
              </View>
              <Pressable accessibilityRole="button" onPress={() => { setCode(''); setMode('phone'); setMessage(null); }} hitSlop={8} style={styles.link}>
                <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>Use a different number</Text>
              </Pressable>
            </View>
          )}

          {mode === 'email' && (
            <View>
              <Text style={[type.label, { color: palette.textMuted }]}>EMAIL</Text>
              <TextInput accessibilityLabel="Email" value={email} onChangeText={setEmail} autoCapitalize="none" autoComplete="email"
                keyboardType="email-address" textContentType="emailAddress" style={input} />
              <Text style={[type.label, { color: palette.textMuted, marginTop: space.md }]}>PASSWORD</Text>
              <TextInput accessibilityLabel="Password" value={password} onChangeText={setPassword} secureTextEntry
                autoComplete={newAccount ? 'new-password' : 'current-password'} textContentType={newAccount ? 'newPassword' : 'password'}
                onSubmitEditing={emailSubmit} style={input} />
              <View style={{ marginTop: space.lg }}>
                <Button label={newAccount ? 'Create account' : 'Sign in'} onPress={emailSubmit} busy={busy === 'email'} disabled={!email || !password} />
              </View>
              <Pressable accessibilityRole="button" onPress={() => setNewAccount(!newAccount)} hitSlop={8} style={styles.link}>
                <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>
                  {newAccount ? 'Have an account? Sign in' : 'New here? Create an account'}
                </Text>
              </Pressable>
              {back}
            </View>
          )}

          {message ? <Notice text={message.text} tone={message.tone} /> : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  body: { flexGrow: 1, justifyContent: 'center', padding: space.xl },
  input: { minHeight: 48, borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.md, paddingHorizontal: space.md, marginTop: space.xs },
  link: { marginTop: space.lg, alignSelf: 'center' },
});
