import AsyncStorage from '@react-native-async-storage/async-storage';
import { router } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain, type Pose } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { AppleMark, GoogleMark, Icon } from '@/components/icons';
import { Button, Card, Chip, Field, inputStyle, Notice, Tap } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { connectDeviceCalendars, deviceCalendarsSupported, sendDeviceEvents, useDeviceCalendars } from '@/lib/device-calendar';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { askForNotifications } from '@/lib/notify';
import { useSession } from '@/lib/session';
import { deviceTimeZone } from '@/lib/time';
import type { AccountsPayload, Calendar } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useGoogleConnect } from '@/lib/use-google-connect';

const WELCOMED_KEY = 'cal.welcomed';
const BRIEF = [['07:00', '7 AM'], ['07:30', '7:30'], ['08:00', '8 AM'], ['09:00', '9 AM']] as const;
const QUIET = [['21:00', '08:00', '9 PM to 8 AM'], ['22:00', '07:00', '10 PM to 7 AM'], ['23:00', '08:00', '11 PM to 8 AM'], ['00:00', '09:00', 'Midnight to 9 AM']] as const;
const STEPS = ['name', 'calendars', 'default', 'rhythm', 'done'] as const;
type Step = typeof STEPS[number];
const POSE: Record<Step, Pose> = { name: 'newday', calendars: 'ready', default: 'focus', rhythm: 'drowsy', done: 'happy' };

/**
 * First-run setup, one question per step so it takes a minute:
 * your name, where your plans live, where new plans go, and when Dado may
 * nudge you. Every step can be skipped and changed later on Me.
 */
export default function WelcomeScreen() {
  const { session } = useSession();
  const { wide } = useLayout();
  const [step, setStep] = useState<Step>('name');
  const [name, setName] = useState<string>(() => session?.user.user_metadata?.full_name?.split(' ')[0] ?? '');
  const [accounts, setAccounts] = useState<AccountsPayload | null>(null);
  const [defaultId, setDefaultId] = useState<string | null>(null);
  const [brief, setBrief] = useState('08:00');
  const [quiet, setQuiet] = useState<readonly [string, string]>(['22:00', '07:00']);
  const [reminders, setReminders] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const phone = useDeviceCalendars();
  const google = useGoogleConnect((payload) => { setAccounts(payload); brain.play(['happy', 1800]); haptic.success(); });

  const writable: Calendar[] = [
    ...(accounts?.cal_calendar ? [accounts.cal_calendar] : []),
    ...(accounts?.accounts ?? []).flatMap((a) => a.calendars.filter((c) => c.writable)),
  ];
  const index = STEPS.indexOf(step);

  function go(next: Step) {
    setProblem(null);
    brain.play([POSE[next], next === 'done' ? 2600 : 1400]);
    setStep(next);
  }

  async function loadAccounts() {
    try {
      const payload = await api<AccountsPayload>('/api/accounts');
      setAccounts(payload);
      setDefaultId(payload.default_calendar_id);
      return payload;
    } catch {
      return null;
    }
  }

  async function next() {
    if (step === 'name') {
      await loadAccounts();
      go('calendars');
    } else if (step === 'calendars') {
      const payload = accounts ?? (await loadAccounts());
      const choices = (payload?.accounts ?? []).flatMap((a) => a.calendars.filter((c) => c.writable));
      // With only Cal's own calendar there is nothing to pick.
      go(choices.length ? 'default' : 'rhythm');
    } else if (step === 'default') {
      go('rhythm');
    } else if (step === 'rhythm') {
      await finish();
    }
  }

  function back() {
    if (index === 0) return;
    let previous = STEPS[index - 1];
    if (previous === 'default' && writable.length <= 1) previous = 'calendars';
    go(previous);
  }

  async function finish() {
    setBusy(true);
    setProblem(null);
    try {
      await api('/api/profile', {
        method: 'PUT',
        body: {
          display_name: name.trim() || undefined, timezone: deviceTimeZone(), morning_brief_time: brief,
          quiet_start: quiet[0], quiet_end: quiet[1], reminders: reminders ?? true, onboarded: true,
        },
      });
      if (defaultId && defaultId !== accounts?.default_calendar_id) {
        await api(`/api/calendars/${defaultId}`, { method: 'PATCH', body: { is_default: true } });
      }
      await AsyncStorage.setItem(WELCOMED_KEY, '1');
      haptic.success();
      go('done');
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : 'Couldn\u2019t save that. Try again.');
    } finally {
      setBusy(false);
    }
  }

  async function skipAll() {
    await AsyncStorage.setItem(WELCOMED_KEY, '1');
    api('/api/profile', { method: 'PUT', body: { onboarded: true, timezone: deviceTimeZone() } }).catch(() => {});
    router.back();
  }

  const connectedGoogle = accounts?.accounts.filter((a) => a.provider === 'google') ?? [];

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        {step !== 'done' && (
          <View style={styles.top}>
            <Tap label="Back" onPress={back} disabled={index === 0} style={[styles.topButton, index === 0 && { opacity: 0 }]}>
              <Icon name="back" size={24} />
            </Tap>
            <View accessibilityLabel={`Step ${Math.min(index + 1, 4)} of 4`} style={styles.dots}>
              {STEPS.slice(0, 4).map((s, i) => (
                <View key={s} style={[styles.dot, i <= index && { backgroundColor: palette.text, width: i === index ? 24 : 8 }]} />
              ))}
            </View>
            <Tap label="Skip setup" onPress={skipAll} style={styles.topButton}>
              <Text style={[type.strong, { color: palette.textMuted }]}>Skip</Text>
            </Tap>
          </View>
        )}

        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={[styles.body, wide && { paddingTop: 48 }]}>
          <View style={{ alignItems: 'center' }}>
            <Dado size={step === 'done' ? 240 : 150} />
          </View>

          {step === 'name' && (
            <>
              <Title text="Hi! I'm Dado." sub="I'll keep track of your classes, plans and to-dos. Setup takes about a minute." />
              <Card style={{ gap: space.md }}>
                <Field label="What should I call you?">
                  <TextInput value={name} onChangeText={setName} placeholder="First name" placeholderTextColor={palette.textMuted}
                    autoCapitalize="words" autoComplete="given-name" returnKeyType="next" onSubmitEditing={next}
                    accessibilityLabel="What should I call you?" style={inputStyle} />
                </Field>
              </Card>
            </>
          )}

          {step === 'calendars' && (
            <>
              <Title text={`Where do your plans live${name ? `, ${name.trim()}` : ''}?`} sub="Connect as many as you like. I'll show them all in one week." />
              <Card style={{ gap: 4 }}>
                <Source icon={<GoogleMark size={24} />} title="Google Calendar"
                  detail={connectedGoogle.length ? connectedGoogle.map((a) => a.account_email).join(', ') : 'Personal, school or work'}
                  done={connectedGoogle.length > 0} action={connectedGoogle.length ? 'Add another' : 'Connect'}
                  busy={google.busy} onPress={google.connect} />
                {deviceCalendarsSupported && (
                  <Source icon={<AppleMark size={22} />} title={Platform.OS === 'ios' ? 'Apple Calendar' : 'Calendars on this phone'}
                    detail={phone.enabled ? `${phone.calendars.length} calendar${phone.calendars.length === 1 ? '' : 's'} on this phone` : 'iCloud and anything else on this phone'}
                    done={phone.enabled} action={phone.enabled ? 'On' : 'Allow'}
                    onPress={async () => {
                      if (phone.enabled) return;
                      const ok = await connectDeviceCalendars();
                      await phone.refresh();
                      if (ok) { brain.play(['happy', 1800]); haptic.success(); sendDeviceEvents().catch(() => {}); } else setProblem('No problem. You can allow it later in Settings.');
                    }} />
                )}
                <Source icon={<Icon name="camera" />} title="Class schedule or syllabus" detail="Snap it after setup and I'll add every class"
                  action="Later" muted onPress={() => setProblem('You\u2019ll see "Add my class schedule" at the end.')} />
              </Card>
              {google.error ? <Notice tone="danger" text={google.error} /> : null}
            </>
          )}

          {step === 'default' && (
            <>
              <Title text="Where should new plans go?" sub="When you ask me to add something, it goes to Cal and to this calendar." />
              <Card style={{ gap: 2 }}>
                {writable.map((calendar) => {
                  const selected = (defaultId ?? accounts?.default_calendar_id) === calendar.id;
                  const isCal = calendar.id === accounts?.cal_calendar?.id;
                  return (
                    <Tap key={calendar.id} role="checkbox" selected={selected} label={isCal ? 'Only in Cal' : calendar.name}
                      onPress={() => { haptic.pick(); setDefaultId(calendar.id); }} style={styles.option}>
                      <View style={[styles.swatch, { backgroundColor: calendar.color || palette.lime }]} />
                      <View style={{ flex: 1 }}>
                        <Text style={[type.strong, { color: palette.text }]} numberOfLines={1}>{isCal ? 'Only in Cal' : calendar.name}</Text>
                        <Text style={[type.caption, { color: palette.textMuted }]} numberOfLines={1}>
                          {isCal ? 'Keep new plans private to this app' : accounts?.accounts.find((a) => a.id === calendar.account_id)?.account_email}
                        </Text>
                      </View>
                      <View style={[styles.radio, selected && styles.radioOn]}>{selected ? <Icon name="check" size={16} color={palette.white} weight={3} /> : null}</View>
                    </Tap>
                  );
                })}
              </Card>
            </>
          )}

          {step === 'rhythm' && (
            <>
              <Title text="When should I nudge you?" sub="One brief in the morning and a check-in before bed. I stay quiet in between unless something clashes." />
              <Card style={{ gap: space.lg }}>
                <Field label="Morning brief">
                  <View style={styles.chips}>
                    {BRIEF.map(([value, label]) => <Chip key={value} label={label} selected={brief === value} onPress={() => setBrief(value)} />)}
                  </View>
                </Field>
                <Field label="Quiet hours" hint="I sleep and hold anything that isn't urgent.">
                  <View style={styles.chips}>
                    {QUIET.map(([start, end, label]) => (
                      <Chip key={start} label={label} selected={quiet[0] === start} onPress={() => { setQuiet([start, end]); brain.play(['sleep', 1200]); }} />
                    ))}
                  </View>
                </Field>
                {Platform.OS !== 'web' && (
                  <Field label="Reminders on this phone">
                    {reminders ? (
                      <View style={styles.okRow}><Icon name="check" weight={2.6} /><Text style={[type.body, { color: palette.text }]}>Reminders are on</Text></View>
                    ) : (
                      <Button label="Turn on reminders" kind="soft" height={52} onPress={async () => {
                        const ok = await askForNotifications();
                        setReminders(ok);
                        if (ok) brain.play(['ready', 1400]); else setProblem('Reminders stay off for now. Turn them on later in Settings.');
                      }} />
                    )}
                  </Field>
                )}
              </Card>
            </>
          )}

          {step === 'done' && (
            <>
              <Title text={`You're all set${name ? `, ${name.trim()}` : ''}!`} sub="Got a class schedule or syllabus? Snap it and I'll fill in your term." />
              <View style={{ gap: space.sm }}>
                <Button label="Add my class schedule" onPress={() => { router.back(); router.push('/import'); }} />
                <Button label="Go to Cal" kind="soft" onPress={() => router.back()} />
              </View>
            </>
          )}

          {problem ? <Notice text={problem} tone={problem.startsWith('Couldn') ? 'danger' : 'muted'} /> : null}
        </ScrollView>

        {step !== 'done' && (
          <View style={[styles.footer, wide && styles.footerWide]}>
            <Button label={step === 'rhythm' ? 'Finish setup' : 'Continue'} busy={busy} onPress={next} />
          </View>
        )}
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

function Title({ text, sub }: { text: string; sub: string }) {
  return (
    <View style={{ gap: 8 }}>
      <Text accessibilityRole="header" style={[type.title, { fontSize: 32, lineHeight: 36, color: palette.text, textAlign: 'center' }]}>{text}</Text>
      <Text style={[type.body, { color: palette.textMuted, textAlign: 'center' }]}>{sub}</Text>
    </View>
  );
}

function Source({ icon, title, detail, action, done, busy, muted, onPress }: {
  icon: React.ReactNode; title: string; detail: string; action: string; done?: boolean; busy?: boolean; muted?: boolean; onPress: () => void;
}) {
  return (
    <View style={styles.source}>
      <View style={styles.sourceIcon}>{icon}</View>
      <View style={{ flex: 1 }}>
        <Text style={[type.strong, { color: palette.text }]}>{title}</Text>
        <Text style={[type.caption, { color: palette.textMuted }]} numberOfLines={2}>{detail}</Text>
      </View>
      <Tap label={`${action} ${title}`} onPress={onPress} disabled={busy}
        style={[styles.sourceButton, { backgroundColor: done ? palette.limeSoft : muted ? palette.background : palette.text }]}>
        {done ? <Icon name="check" size={18} weight={2.8} /> : null}
        <Text style={[type.strong, { fontSize: 15, color: done || muted ? palette.text : palette.white }]}>{busy ? 'Opening\u2026' : action}</Text>
      </Tap>
    </View>
  );
}

const styles = StyleSheet.create({
  top: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingHorizontal: space.lg, paddingTop: space.sm },
  topButton: { minWidth: 48, height: 48, alignItems: 'center', justifyContent: 'center' },
  dots: { flexDirection: 'row', gap: 6, alignItems: 'center' },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: palette.line },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 24, gap: 22 },
  footer: { paddingHorizontal: space.xl, paddingBottom: space.md, paddingTop: space.sm },
  footerWide: { width: '100%', maxWidth: 560, alignSelf: 'center' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  option: { minHeight: 64, flexDirection: 'row', alignItems: 'center', gap: 14, paddingHorizontal: 4 },
  swatch: { width: 14, height: 14, borderRadius: 7 },
  radio: { width: 28, height: 28, borderRadius: 14, borderWidth: 2, borderColor: palette.ring, alignItems: 'center', justifyContent: 'center' },
  radioOn: { backgroundColor: palette.text, borderColor: palette.text },
  okRow: { flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 44 },
  source: { minHeight: 72, flexDirection: 'row', alignItems: 'center', gap: 14 },
  sourceIcon: { width: 44, height: 44, borderRadius: 14, backgroundColor: palette.background, alignItems: 'center', justifyContent: 'center' },
  sourceButton: { minHeight: 44, minWidth: 84, paddingHorizontal: 16, borderRadius: 22, flexDirection: 'row', gap: 6, alignItems: 'center', justifyContent: 'center' },
});
