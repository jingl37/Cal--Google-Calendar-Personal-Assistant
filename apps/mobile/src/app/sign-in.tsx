import { useEffect, useRef, useState } from 'react';
import { Animated, Keyboard, KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, type TextInputInstance, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { AppleMark, GoogleMark } from '@/components/icons';
import { Button, Notice, Tap } from '@/components/ui';
import {
  appleSignInAvailable, parseContact, sendCode, signInWithApple, signInWithGoogle, verifyCode,
  type Contact, type SignInResult,
} from '@/lib/auth';
import { missingConfig } from '@/lib/config';
import { haptic } from '@/lib/haptics';
import { palette, shadow, space, type } from '@/lib/theme';

type Message = { text: string; tone: 'muted' | 'danger' } | null;

/**
 * One sign-in screen for new and returning people (no separate sign-up):
 * Apple, Google, or a code sent to a phone number or email. Dado watches
 * you type and covers its eyes while you enter the code.
 */
export default function SignInScreen() {
  const [contactText, setContactText] = useState('');
  const [contact, setContact] = useState<Contact | null>(null);
  const [code, setCode] = useState('');
  const [showCode, setShowCode] = useState(false);
  const [appleReady, setAppleReady] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<Message>(null);
  const stage = useState(() => new Animated.Value(1))[0];
  const contactInput = useRef<TextInputInstance>(null);
  const codeInput = useRef<TextInputInstance>(null);

  useEffect(() => {
    appleSignInAvailable().then(setAppleReady).catch(() => setAppleReady(false));
    brain.play(['newday', 1600]);
    const shrink = (to: number) => Animated.spring(stage, { toValue: to, useNativeDriver: true, speed: 14, bounciness: 4 }).start();
    const show = Keyboard.addListener(Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow', () => shrink(0.62));
    const hide = Keyboard.addListener(Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide', () => shrink(1));
    return () => {
      show.remove();
      hide.remove();
      brain.watch(null);
    };
  }, [stage]);

  async function run(key: string, action: () => Promise<SignInResult>, after?: () => void) {
    setBusy(key);
    setMessage(null);
    try {
      const result = await action();
      if (result.ok) {
        haptic.success();
        brain.play(['happy', 0]);
        after?.();
      } else if (!('cancelled' in result)) {
        haptic.warn();
        brain.play(['nope', 0]);
        setMessage({ text: result.message, tone: 'danger' });
      }
    } finally {
      setBusy(null);
    }
  }

  function watchTyping(input: TextInputInstance | null, length: number) {
    input?.measureInWindow((x, y, width, height) => {
      brain.watch('text', { x: x + 24 + Math.min(length * 9, width - 70), y: y + height / 2 });
    });
  }

  function sendTheCode() {
    const parsed = parseContact(contactText);
    if (!parsed) {
      brain.play(['nope', 0]);
      setMessage({ text: 'Enter a phone number like (416) 555-0134, or an email address.', tone: 'danger' });
      return;
    }
    run('send', () => sendCode(parsed), () => {
      setContact(parsed);
      setCode('');
      setMessage({ text: parsed.kind === 'phone' ? `We texted a code to ${parsed.value}.` : `We emailed a code to ${parsed.value}.`, tone: 'muted' });
      setTimeout(() => codeInput.current?.focus(), 300);
    });
  }

  function onCodeFocus() {
    // Dado gasps, then politely covers its eyes. Show the code and it peeks.
    if (showCode) brain.play(['focus', 0]);
    else brain.play(['gasp', 620], ['cover', 0]);
  }

  function togglePeek() {
    const next = !showCode;
    setShowCode(next);
    brain.play([next ? 'focus' : 'cover', 0]);
    codeInput.current?.focus();
  }

  const title = contact ? (contact.kind === 'phone' ? 'Check your texts' : 'Check your email') : "Hi, I'm Dado";

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <Text accessibilityRole="header" style={[styles.title]}>{title}</Text>
        <Text style={[type.body, styles.subtitle]}>
          {contact ? 'Type the 6-digit code. I won\u2019t look.' : 'Your calendars, to-dos and plans, all in one place.'}
        </Text>

        <Pressable accessibilityLabel="Dado" onPress={() => { haptic.tap(); brain.play(['happy', 1100]); }} style={styles.stageWrap}>
          <Animated.View style={{ transform: [{ scale: stage }], transformOrigin: '50% 0%' }}>
            <Dado size={260} />
          </Animated.View>
        </Pressable>

        <View style={styles.bottom}>
          {missingConfig.length > 0 && (
            <Notice tone="danger" text={`Missing settings: ${missingConfig.join(', ')}. Add them to apps/mobile/.env and restart Expo.`} />
          )}

          {!contact ? (
            <>
              <Text nativeID="contactLabel" style={styles.label}>Phone or email</Text>
              <TextInput
                ref={contactInput}
                accessibilityLabelledBy="contactLabel"
                accessibilityLabel="Phone or email"
                value={contactText}
                onChangeText={(text) => { setContactText(text); watchTyping(contactInput.current, text.length); }}
                onFocus={() => watchTyping(contactInput.current, contactText.length)}
                onBlur={() => brain.watch(null)}
                onSubmitEditing={sendTheCode}
                placeholder="(416) 555-0134 or you@school.edu"
                placeholderTextColor={palette.textMuted}
                autoCapitalize="none"
                autoCorrect={false}
                autoComplete="email"
                keyboardType="email-address"
                textContentType="username"
                returnKeyType="send"
                style={styles.input}
              />
              <Button label="Text or email me a code" onPress={sendTheCode} busy={busy === 'send'} disabled={!contactText.trim()} style={{ marginTop: space.sm }} />
              <View style={styles.orRow}>
                <View style={styles.rule} />
                <Text style={[type.small, { color: palette.textMuted }]}>or continue with</Text>
                <View style={styles.rule} />
              </View>
              <View style={styles.socialRow}>
                {appleReady && (
                  <Tap label="Continue with Apple" onPress={() => run('apple', signInWithApple)} style={styles.social}>
                    <AppleMark size={24} />
                  </Tap>
                )}
                <Tap label="Continue with Google. This also connects Google Calendar." onPress={() => run('google', signInWithGoogle)} style={styles.social}>
                  <GoogleMark size={24} />
                </Tap>
              </View>
              <Text style={[type.caption, styles.fine]}>New here or coming back, it&apos;s the same. Google also brings in your Google Calendar.</Text>
            </>
          ) : (
            <>
              <Text nativeID="codeLabel" style={styles.label}>6-digit code</Text>
              <View>
                <TextInput
                  ref={codeInput}
                  accessibilityLabel="6-digit code"
                  value={code}
                  onChangeText={(text) => setCode(text.replace(/\D/g, '').slice(0, 6))}
                  onFocus={onCodeFocus}
                  onBlur={() => brain.rest()}
                  onSubmitEditing={() => code.length === 6 && run('verify', () => verifyCode(contact, code))}
                  secureTextEntry={!showCode}
                  keyboardType="number-pad"
                  autoComplete="one-time-code"
                  textContentType="oneTimeCode"
                  style={[styles.input, { paddingRight: 84, letterSpacing: 6, fontSize: 22 }]}
                />
                <Pressable accessibilityRole="button" onPress={togglePeek} style={styles.peek} hitSlop={6}>
                  <Text style={[type.strong, { color: palette.text, fontSize: 16 }]}>{showCode ? 'Hide' : 'Show'}</Text>
                </Pressable>
              </View>
              <Button label="Sign in" onPress={() => run('verify', () => verifyCode(contact, code))} busy={busy === 'verify'} disabled={code.length < 6} style={{ marginTop: space.sm }} />
              <View style={styles.links}>
                <Pressable accessibilityRole="button" onPress={() => { setContact(null); setMessage(null); brain.rest(); }} hitSlop={8} style={styles.link}>
                  <Text style={styles.linkText}>Use a different {contact.kind === 'phone' ? 'number' : 'email'}</Text>
                </Pressable>
                <Pressable accessibilityRole="button" onPress={() => run('send', () => sendCode(contact), () => setMessage({ text: 'Sent a new code.', tone: 'muted' }))} hitSlop={8} style={styles.link}>
                  <Text style={styles.linkText}>Send a new code</Text>
                </Pressable>
              </View>
            </>
          )}
          {message ? <Notice text={message.text} tone={message.tone} style={{ textAlign: 'center' }} /> : null}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  title: { ...type.title, fontSize: 38, color: palette.text, textAlign: 'center', marginTop: space.xl },
  subtitle: { color: palette.textMuted, textAlign: 'center', marginTop: space.xs, paddingHorizontal: 32 },
  stageWrap: { flex: 1, alignItems: 'center', justifyContent: 'center', minHeight: 140 },
  bottom: { paddingHorizontal: space.xl, paddingBottom: space.lg, gap: 7 },
  label: { ...type.strong, fontSize: 15, color: palette.text, paddingHorizontal: 10 },
  input: { height: 54, borderRadius: 27, paddingHorizontal: 22, backgroundColor: palette.surface, color: palette.text, fontSize: 17 },
  peek: { position: 'absolute', right: 8, top: 5, width: 68, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  orRow: { flexDirection: 'row', alignItems: 'center', gap: space.md, marginTop: space.md },
  rule: { flex: 1, height: 1, backgroundColor: palette.line },
  socialRow: { flexDirection: 'row', justifyContent: 'center', gap: space.lg, paddingTop: space.sm },
  social: { width: 56, height: 56, borderRadius: 28, backgroundColor: palette.surface, alignItems: 'center', justifyContent: 'center', ...shadow.float },
  fine: { color: palette.textMuted, textAlign: 'center', marginTop: space.sm, paddingHorizontal: space.lg },
  links: { flexDirection: 'row', justifyContent: 'space-between', marginTop: space.xs },
  link: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 10 },
  linkText: { ...type.strong, fontSize: 16, color: palette.text, textDecorationLine: 'underline' },
});
