import { useEffect, useRef, useState } from 'react';
import { Animated, KeyboardAvoidingView, Platform, Pressable, StyleSheet, Text, TextInput, type TextInputInstance, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { AppleMark, GoogleMark } from '@/components/icons';
import { Notice, Tap } from '@/components/ui';
import { createAccount, signInWithApple, signInWithGoogle, signInWithPassword, type FieldError, type SignInResult } from '@/lib/auth';
import { missingConfig } from '@/lib/config';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { palette } from '@/lib/theme';

type Field = 'name' | 'email' | 'password';
type Errors = Partial<Record<Field, string>>;

const DADO = 304;
const RED = '#B3261E';

/**
 * "Welcome back" and "Nice to meet you", as designed: email and password,
 * Apple and Google, and a link between the two. Dado watches you type, gasps
 * and covers its eyes for the password, and peeks when you tap Show.
 */
export default function SignInScreen() {
  const insets = useSafeAreaInsets();
  const [signup, setSignup] = useState(false);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const stage = useState(() => new Animated.Value(1))[0];
  const room = useRef(DADO);
  const field = useRef<Field | null>(null);
  const leaving = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const nameInput = useRef<TextInputInstance>(null);
  const emailInput = useRef<TextInputInstance>(null);
  const passInput = useRef<TextInputInstance>(null);

  useEffect(() => {
    brain.play(['newday', 1600]);
    return () => { clearTimeout(leaving.current); brain.watch(null); brain.rest(); };
  }, []);

  // Dado fills the room between the title and the form (smaller on sign-up,
  // as designed), and shrinks further when the keyboard takes space.
  const fit = (to = room.current, isSignup = signup) => Animated.spring(stage, {
    toValue: Math.max(0.3, Math.min(isSignup ? 0.76 : 1, to / DADO)), useNativeDriver: true, speed: 14, bounciness: 4,
  }).start();

  function clear(key: Field) {
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
    setProblem(null);
  }

  function look(input: TextInputInstance | null, length: number) {
    input?.measureInWindow((x, y, width, height) => {
      brain.watch('text', { x: x + 24 + Math.min(length * 9, width - 70), y: y + height / 2 });
    });
  }

  function typing(key: 'name' | 'email', input: TextInputInstance | null, length: number) {
    clearTimeout(leaving.current);
    field.current = key;
    brain.rest();
    look(input, length);
  }

  function secret() {
    clearTimeout(leaving.current);
    const was = field.current;
    field.current = 'password';
    brain.watch(null);
    if (show) brain.play(['focus', 0]);
    else if (was !== 'password') brain.play(['gasp', 620], ['cover', 0]);
  }

  function away() {
    clearTimeout(leaving.current);
    leaving.current = setTimeout(() => { field.current = null; brain.watch(null); brain.rest(); }, 160);
  }

  function peek() {
    clearTimeout(leaving.current);
    const next = !show;
    field.current = 'password';
    setShow(next);
    brain.play([next ? 'focus' : 'cover', 0]);
    passInput.current?.focus();
  }

  function swap() {
    clearTimeout(leaving.current);
    field.current = null;
    brain.watch(null);
    const next = !signup;
    setSignup(next);
    setErrors({});
    setProblem(null);
    fit(room.current, next);
    brain.play([next ? 'ready' : 'newday', 1600]);
  }

  function finish(result: SignInResult | FieldError) {
    if ('field' in result) {
      haptic.warn();
      brain.play(['nope', 0]);
      setErrors({ [result.field]: result.message });
    } else if (result.ok) {
      haptic.success();
      brain.play(['happy', 0]);
    } else if (!('cancelled' in result)) {
      haptic.warn();
      brain.play(['nope', 0]);
      setProblem(result.message);
    }
  }

  async function submit() {
    clearTimeout(leaving.current);
    field.current = null;
    brain.watch(null);
    const next: Errors = {
      name: signup && !name.trim() ? 'Add your name' : undefined,
      email: !/.@./.test(email) ? 'Add your email' : undefined,
      password: !password ? 'Add your password' : undefined,
    };
    setErrors(next);
    setProblem(null);
    if (next.name || next.email || next.password) {
      haptic.warn();
      brain.play(['nope', 0]);
      return;
    }
    setBusy(true);
    try {
      finish(await (signup ? createAccount(name, email, password) : signInWithPassword(email, password)));
    } finally {
      setBusy(false);
    }
  }

  async function social(action: () => Promise<SignInResult>) {
    if (busy) return;
    haptic.tap();
    setProblem(null);
    setBusy(true);
    try {
      finish(await action());
    } finally {
      setBusy(false);
    }
  }

  const { wide } = useLayout();
  const perk = () => { if (!field.current) brain.play(['ready', 700]); };

  return (
    <View style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={[{ flex: 1 }, wide && { width: '100%', maxWidth: 460, alignSelf: 'center', paddingVertical: 24 }]}>
        <Text accessibilityRole="header" style={[styles.title, { marginTop: Math.max(insets.top, 20) + 6 }]}>
          {signup ? 'Nice to meet you' : 'Welcome back'}
        </Text>

        <View style={styles.stage} onLayout={(e) => { room.current = e.nativeEvent.layout.height; fit(); }}>
          <Animated.View style={{ transform: [{ scale: stage }], transformOrigin: '50% 0%' }}>
            <Dado size={DADO} />
          </Animated.View>
        </View>

        <View style={[styles.form, { paddingBottom: Math.max(insets.bottom - 12, 16) }]}>
          {missingConfig.length > 0 && (
            <Notice tone="danger" text={`Missing settings: ${missingConfig.join(', ')}. Add them to apps/mobile/.env and restart Expo.`} />
          )}

          {signup && (
            <>
              <Label text="Name" error={errors.name} />
              <TextInput
                ref={nameInput}
                accessibilityLabel="Name"
                value={name}
                onChangeText={(t) => { setName(t); clear('name'); typing('name', nameInput.current, t.length); }}
                onFocus={() => typing('name', nameInput.current, name.length)}
                onBlur={away}
                onSubmitEditing={() => emailInput.current?.focus()}
                autoComplete="name"
                textContentType="name"
                returnKeyType="next"
                submitBehavior="submit"
                style={styles.input}
              />
            </>
          )}

          <Label text="Email" error={errors.email} />
          <TextInput
            ref={emailInput}
            accessibilityLabel="Email"
            value={email}
            onChangeText={(t) => { setEmail(t); clear('email'); typing('email', emailInput.current, t.length); }}
            onFocus={() => typing('email', emailInput.current, email.length)}
            onBlur={away}
            onSubmitEditing={() => passInput.current?.focus()}
            placeholder="name@example.com"
            placeholderTextColor={palette.textMuted}
            autoCapitalize="none"
            autoCorrect={false}
            autoComplete="email"
            keyboardType="email-address"
            textContentType={signup ? 'emailAddress' : 'username'}
            returnKeyType="next"
            submitBehavior="submit"
            style={styles.input}
          />

          <Label text="Password" error={errors.password} />
          <View>
            <TextInput
              ref={passInput}
              accessibilityLabel="Password"
              value={password}
              onChangeText={(t) => { setPassword(t); clear('password'); secret(); }}
              onFocus={secret}
              onBlur={away}
              onSubmitEditing={submit}
              secureTextEntry={!show}
              autoCapitalize="none"
              autoCorrect={false}
              autoComplete={signup ? 'new-password' : 'current-password'}
              textContentType={signup ? 'newPassword' : 'password'}
              returnKeyType="go"
              style={[styles.input, { paddingRight: 84 }]}
            />
            <Pressable accessibilityRole="button" accessibilityLabel={show ? 'Hide password' : 'Show password'} onPress={peek} style={styles.peek}>
              <Text style={styles.peekText}>{show ? 'Hide' : 'Show'}</Text>
            </Pressable>
          </View>

          <Tap label={signup ? 'Create account' : 'Sign in'} onPress={submit} disabled={busy} style={[styles.button, busy && { opacity: 0.7 }]}>
            <Text style={styles.buttonText}>{signup ? 'Create account' : 'Sign in'}</Text>
          </Tap>

          <View style={styles.socialRow}>
            <Tap label="Continue with Apple" onPress={() => { perk(); social(signInWithApple); }} style={styles.social}>
              <View style={{ marginTop: -3 }}><AppleMark size={24} /></View>
            </Tap>
            <Tap label="Continue with Google" onPress={() => { perk(); social(signInWithGoogle); }} style={styles.social}>
              <GoogleMark size={24} />
            </Tap>
          </View>

          {problem ? <Text role="alert" style={styles.problem}>{problem}</Text> : null}

          <View style={styles.footer}>
            <Text style={styles.footerText}>{signup ? 'Have an account? ' : 'New here? '}</Text>
            <Pressable accessibilityRole="button" onPress={swap} style={styles.swap}>
              <Text style={styles.swapText}>{signup ? 'Sign in' : 'Create an account'}</Text>
            </Pressable>
          </View>
        </View>
      </KeyboardAvoidingView>
    </View>
  );
}

function Label({ text, error }: { text: string; error?: string }) {
  return (
    <View style={styles.labelRow}>
      <Text style={styles.label}>{text}</Text>
      {error ? <Text role="alert" style={styles.error}>{error}</Text> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  title: { fontSize: 38, lineHeight: 42, fontWeight: '700', letterSpacing: -1.14, color: palette.text, textAlign: 'center', paddingHorizontal: 24 },
  stage: { flex: 1, alignItems: 'center', paddingTop: 8, overflow: 'visible', minHeight: 90 },
  form: { paddingHorizontal: 20, gap: 7 },
  labelRow: { flexDirection: 'row', justifyContent: 'space-between', paddingHorizontal: 10 },
  label: { fontSize: 15, lineHeight: 20, fontWeight: '600', color: palette.text },
  error: { fontSize: 15, lineHeight: 20, fontWeight: '600', color: RED },
  input: { height: 54, borderRadius: 27, paddingHorizontal: 22, backgroundColor: palette.surface, color: palette.text, fontSize: 17 },
  peek: { position: 'absolute', right: 8, top: 5, width: 68, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  peekText: { fontSize: 16, fontWeight: '600', color: palette.text },
  button: { height: 58, marginTop: 8, borderRadius: 29, backgroundColor: palette.text, alignItems: 'center', justifyContent: 'center' },
  buttonText: { fontSize: 18, fontWeight: '600', color: palette.white },
  socialRow: { flexDirection: 'row', justifyContent: 'center', gap: 16, paddingTop: 10 },
  social: {
    width: 56, height: 56, borderRadius: 28, backgroundColor: palette.surface, alignItems: 'center', justifyContent: 'center',
    shadowColor: '#3C4628', shadowOpacity: 0.1, shadowRadius: 10, shadowOffset: { width: 0, height: 2 }, elevation: 3,
  },
  problem: { fontSize: 15, lineHeight: 20, fontWeight: '600', color: RED, textAlign: 'center' },
  footer: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center' },
  footerText: { fontSize: 16, color: palette.textMuted },
  swap: { minHeight: 44, justifyContent: 'center', paddingHorizontal: 4 },
  swapText: { fontSize: 16, fontWeight: '700', color: palette.text, textDecorationLine: 'underline' },
});
