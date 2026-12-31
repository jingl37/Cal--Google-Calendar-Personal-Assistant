import { router } from 'expo-router';
import { useRef, useState, type ReactNode } from 'react';
import { Platform, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';

import { brain, useScreenMood, type Pose } from '@/components/dado/brain';
import { AppleMark, GoogleMark, Icon, type IconName } from '@/components/icons';
import { Card, Confirm, Notice, Screen, Sheet, SheetRow, Tap, Toggle } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { connectDeviceCalendars, deviceCalendarsSupported, disconnectDeviceCalendars, sendDeviceEvents, useDeviceCalendars } from '@/lib/device-calendar';
import { askForNotifications, forgetDevice, registerDevice, syncReminders } from '@/lib/notify';
import { useSession } from '@/lib/session';
import { supabase } from '@/lib/supabase';
import type { Account, AccountsPayload, Profile, TaskItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useGoogleConnect } from '@/lib/use-google-connect';

const VOICES: { key: Profile['dado_voice']; label: string; pose: Pose }[] = [
  { key: 'cheerful', label: 'Cheerful', pose: 'happy' },
  { key: 'calm', label: 'Calm', pose: 'focus' },
  { key: 'sleepy', label: 'Sleepy', pose: 'drowsy' },
];
const QUIET = [['21:00', '08:00'], ['22:00', '07:00'], ['23:00', '08:00'], ['00:00', '09:00']] as const;
const BRIEF = ['07:00', '07:30', '08:00', '09:00'] as const;

function clock(hhmm: string | undefined): string {
  if (!hhmm) return '';
  const [h, m] = hhmm.split(':').map(Number);
  if (h === 0 && m === 0) return 'Midnight';
  return `${((h + 11) % 12) + 1}${m ? `:${String(m).padStart(2, '0')}` : ''} ${h < 12 ? 'AM' : 'PM'}`;
}

export default function MeScreen() {
  const { session } = useSession();
  const profile = useApi<Profile>('/api/profile');
  const accounts = useApi<AccountsPayload>('/api/accounts');
  const google = useGoogleConnect((payload) => accounts.setData(payload));
  const phone = useDeviceCalendars();
  const [sheet, setSheet] = useState<'quiet' | 'brief' | 'default' | null>(null);
  // Which calendar source is unfolded.
  const [open, setOpen] = useState<string | null>(null);
  // What was showing before a whole account was switched off, to bring back the same ones.
  const shownBefore = useRef<Record<string, string[]>>({});
  const [confirm, setConfirm] = useState<'signout' | Account | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useScreenMood(profile.data && !profile.data.reminders ? 'sleep' : null);

  async function saveProfile(changes: Partial<Profile>) {
    const before = profile.data;
    if (before) profile.setData({ ...before, ...changes });
    try {
      profile.setData(await api<Profile>('/api/profile', { method: 'PUT', body: changes }));
    } catch (error) {
      if (before) profile.setData(before);
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
    }
  }

  async function changeAccounts(path: string, method: 'PATCH' | 'DELETE', body?: unknown) {
    setSheet(null);
    try {
      accounts.setData(await api<AccountsPayload>(path, { method, body }));
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
    }
  }

  /** Switch a whole account on or off. Its calendars keep their own switches. */
  async function showAccount(account: Account, on: boolean) {
    const before = shownBefore.current[account.id];
    if (!on) shownBefore.current[account.id] = account.calendars.filter((c) => c.visible).map((c) => c.id);
    const change = account.calendars.filter((c) => c.visible !== on && (!on || !before?.length || before.includes(c.id)));
    const ids = new Set(change.map((c) => c.id));
    accounts.setData((data) => data && { ...data, accounts: data.accounts.map((a) => (a.id !== account.id ? a
      : { ...a, calendars: a.calendars.map((c) => (ids.has(c.id) ? { ...c, visible: on } : c)) })) });
    brain.play(on ? ['happy', 1400] : ['nope', 0]);
    try {
      await Promise.all(change.map((c) => api(`/api/calendars/${c.id}`, { method: 'PATCH', body: { visible: on } })));
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Couldn't save that.");
      accounts.reload();
    }
  }

  async function showPhone(on: boolean) {
    setProblem(null);
    if (on) {
      const ok = await connectDeviceCalendars();
      if (ok) { brain.play(['happy', 1400]); setOpen('phone'); sendDeviceEvents().catch(() => {}); }
      else setProblem('Cal can\u2019t see your calendars. Allow it in Settings, then try again.');
    } else {
      await disconnectDeviceCalendars().catch(() => setProblem('Cal couldn\u2019t remove its copy. Turn this on and off again when you\u2019re online.'));
      brain.play(['nope', 0]);
    }
    phone.refresh();
  }

  const p = profile.data;
  const voice = VOICES.find((v) => v.key === p?.dado_voice) ?? VOICES[0];
  const name = p?.display_name || session?.user.user_metadata?.full_name || session?.user.email?.split('@')[0] || 'You';
  const contact = session?.user.email || session?.user.phone || '';
  // Apple calendars are switched on and off in their own card, on the phone they come from.
  const list = (accounts.data?.accounts ?? []).filter((a) => a.provider === 'google' || !deviceCalendarsSupported);
  const cal = accounts.data?.cal_calendar;
  const choices = [...list.flatMap((a) => a.calendars).filter((c) => c.writable), ...(cal ? [{ ...cal, name: 'Only in Cal' }] : [])];
  const defaultId = accounts.data?.default_calendar_id ?? cal?.id;
  const defaultName = choices.find((c) => c.id === defaultId)?.name ?? '';
  const hasGoogle = list.some((a) => a.provider === 'google');

  return (
    <Screen title="Me" column refreshControl={<RefreshControl refreshing={false} onRefresh={() => { profile.reload(); accounts.reload(); }} tintColor={palette.text} />}>
      <Card style={styles.profile}>
        <View style={styles.avatar}><Text style={{ fontSize: 28, fontWeight: '600', color: palette.text }}>{name.slice(0, 1).toUpperCase()}</Text></View>
        <View style={{ flex: 1 }}>
          <Text style={{ fontSize: 24, fontWeight: '700', letterSpacing: -0.5, color: palette.text }} numberOfLines={1}>{name}</Text>
          <Text style={[type.small, { fontSize: 16, color: palette.textMuted }]} numberOfLines={1}>{contact}</Text>
        </View>
      </Card>

      <Card style={styles.list}>
        <Row icon="sparkle" label="Dado's voice">
          <Tap label={`Dado's voice: ${voice.label}. Tap to change.`} onPress={() => {
            const next = VOICES[(VOICES.indexOf(voice) + 1) % VOICES.length];
            brain.play([next.pose, 1800]);
            saveProfile({ dado_voice: next.key });
          }} style={styles.valueButton}>
            <Text style={styles.value}>{voice.label}</Text>
          </Tap>
        </Row>
        <Row icon="bell" label="Reminders">
          <Toggle label="Reminders" value={p?.reminders ?? true} onChange={async (on) => {
            if (on) brain.play(['ready', 1200]); else brain.rest();
            saveProfile({ reminders: on });
            if (on && Platform.OS !== 'web' && !(await askForNotifications())) {
              setProblem('Reminders are on, but notifications are off for Cal. Turn them on in Settings.');
            }
            if (!p) return;
            await registerDevice();
            const tasks = await api<{ tasks: TaskItem[] }>('/api/tasks').then((r) => r.tasks).catch(() => []);
            syncReminders({ ...p, reminders: on }, tasks).catch(() => {});
          }} />
        </Row>
        <Row icon="moon" label="Quiet hours" onPress={() => setSheet('quiet')}>
          <Text style={styles.detail}>{p ? `${clock(p.quiet_start)} to ${clock(p.quiet_end)}` : ''}</Text>
        </Row>
        <Row icon="sun" label="Morning brief" onPress={() => setSheet('brief')}>
          <Text style={styles.detail}>{clock(p?.morning_brief_time?.slice(0, 5) ?? '08:00')}</Text>
        </Row>
        <Row icon="tray" label="Waiting for you" onPress={() => router.push('/inbox')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
      </Card>

      <Card style={styles.list}>
        <Row icon="heart" label="What Dado knows" onPress={() => router.push('/memory')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="sun" label="Plan something fun" onPress={() => router.push('/ideas')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="tray" label="Plans from a message" onPress={() => router.push('/capture')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="camera" label="Schedule or syllabus" onPress={() => router.push('/import')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="sparkle" label="Run setup again" onPress={() => router.push('/welcome')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
      </Card>

      <Card style={styles.list}>
        {accounts.error ? <Notice tone="danger" text={accounts.error} /> : null}
        {list.map((account) => {
          const shown = account.calendars.filter((c) => c.visible);
          const label = account.account_email || account.label;
          return (
            <Source key={account.id} mark={account.provider === 'google' ? <GoogleMark /> : <AppleMark />} label={label}
              open={open === account.id} onOpen={() => setOpen(open === account.id ? null : account.id)}
              control={account.status === 'needs_reconnect'
                ? <Tap label={`Reconnect ${label}`} onPress={google.connect} style={styles.valueButton}><Text style={[styles.value, { color: palette.danger }]}>Reconnect</Text></Tap>
                : <Toggle label={`Show ${label}`} value={shown.length > 0} onChange={(on) => showAccount(account, on)} />}>
              {account.calendars.map((calendar) => (
                <Row key={calendar.id} dot={calendar.color} label={calendar.name}>
                  <Toggle label={`Show ${calendar.name}`} value={calendar.visible} onChange={(visible) => {
                    brain.play(visible ? ['happy', 1100] : ['nope', 0]);
                    changeAccounts(`/api/calendars/${calendar.id}`, 'PATCH', { visible });
                  }} />
                </Row>
              ))}
              {account.provider === 'google' ? (
                <Tap label={`Remove ${label}`} onPress={() => setConfirm(account)} style={styles.remove}>
                  <Text style={[type.body, { color: palette.danger }]}>Remove account</Text>
                </Tap>
              ) : null}
            </Source>
          );
        })}
        {deviceCalendarsSupported && (
          <Source mark={Platform.OS === 'ios' ? <AppleMark /> : <Icon name="calendar" />} label={Platform.OS === 'ios' ? 'Apple Calendar' : 'On this phone'}
            open={open === 'phone' && phone.enabled} onOpen={() => (phone.enabled ? setOpen(open === 'phone' ? null : 'phone') : showPhone(true))}
            control={<Toggle label="Show Apple Calendar" value={phone.enabled} onChange={showPhone} />}>
            {phone.calendars.map((c) => (
              <Row key={c.id} dot={c.color} label={c.title}>
                <Toggle label={`Show ${c.title}`} value={!phone.hidden.includes(c.id)}
                  onChange={(visible) => { phone.setVisible(c.id, visible).then(sendDeviceEvents).catch(() => {}); }} />
              </Row>
            ))}
          </Source>
        )}
        <Row icon="plus" label={hasGoogle ? 'Add Google account' : 'Connect Google Calendar'} onPress={google.connect} />
        {accounts.data ? (
          <Row icon="calendar" label="New events go to" onPress={() => setSheet('default')}>
            <Text style={[styles.detail, { flexShrink: 1, maxWidth: '36%' }]} numberOfLines={1}>{defaultName}</Text>
          </Row>
        ) : null}
        {google.error ? <Notice tone="danger" text={google.error} style={{ marginBottom: space.sm }} /> : null}
      </Card>

      {problem ? <Notice tone="danger" text={problem} /> : null}
      <Tap label="Log out" onPress={() => setConfirm('signout')} style={{ minHeight: 48, justifyContent: 'center', paddingLeft: 18 }}>
        <Text style={[type.body, { color: palette.text }]}>Log out</Text>
      </Tap>

      <Sheet visible={sheet === 'quiet'} onClose={() => setSheet(null)} title="Quiet hours">
        <Text style={[type.small, { color: palette.textMuted, marginBottom: space.sm }]}>Dado sleeps and holds anything that isn&apos;t urgent.</Text>
        {QUIET.map(([start, end]) => (
          <SheetRow key={start} label={`${clock(start)} to ${clock(end)}`} icon={p?.quiet_start?.startsWith(start) ? <Icon name="check" weight={2.6} /> : <Icon name="moon" />}
            onPress={() => { setSheet(null); brain.play(['sleep', 1500]); saveProfile({ quiet_start: start, quiet_end: end }); }} />
        ))}
      </Sheet>
      <Sheet visible={sheet === 'brief'} onClose={() => setSheet(null)} title="Morning brief">
        <Text style={[type.small, { color: palette.textMuted, marginBottom: space.sm }]}>Once a day, Dado sums up your day and anything that can wait.</Text>
        {BRIEF.map((time) => (
          <SheetRow key={time} label={clock(time)} icon={p?.morning_brief_time?.startsWith(time) ? <Icon name="check" weight={2.6} /> : <Icon name="sun" />}
            onPress={() => { setSheet(null); brain.play(['newday', 1600]); saveProfile({ morning_brief_time: time }); }} />
        ))}
      </Sheet>
      <Sheet visible={sheet === 'default'} onClose={() => setSheet(null)} title="New events go to">
        <ScrollView style={{ maxHeight: 420 }}>
          {choices.map((c) => (
            <SheetRow key={c.id} label={c.name} icon={c.id === defaultId ? <Icon name="check" weight={2.6} /> : <Icon name="calendar" />}
              onPress={() => changeAccounts(`/api/calendars/${c.id}`, 'PATCH', { is_default: true })} />
          ))}
        </ScrollView>
      </Sheet>
      <Confirm visible={confirm === 'signout'} title="Log out of Cal?" body="Your calendars and to-dos stay saved for next time."
        confirmLabel="Log out" cancelLabel="Stay" onConfirm={() => { setConfirm(null); forgetDevice().finally(() => supabase.auth.signOut()); }} onCancel={() => setConfirm(null)} />
      <Confirm visible={!!confirm && confirm !== 'signout'} title={`Remove ${confirm && confirm !== 'signout' ? confirm.account_email : ''}?`}
        body="Cal stops reading this account. Nothing is deleted from Google."
        confirmLabel="Remove account" onConfirm={() => { if (confirm && confirm !== 'signout') changeAccounts(`/api/accounts/${confirm.id}`, 'DELETE'); setConfirm(null); }}
        onCancel={() => setConfirm(null)} />
    </Screen>
  );
}

/** One place calendars come from. Press it to see each calendar; the switch turns the whole place on or off. */
function Source({ mark, label, open, onOpen, control, children }: {
  mark: ReactNode; label: string; open: boolean; onOpen: () => void; control: ReactNode; children: ReactNode;
}) {
  return (
    <View>
      <View style={styles.row}>
        <View style={{ flex: 1 }}>
          <Tap label={`${label} calendars`} hint={open ? 'Hides them' : 'Shows each one'} onPress={onOpen} style={styles.row}>
            <View style={styles.mark}>{mark}</View>
            <Text style={[type.body, { fontSize: 18, color: palette.text, flexShrink: 1 }]} numberOfLines={1}>{label}</Text>
            <View style={{ transform: [{ rotate: open ? '90deg' : '-90deg' }] }}><Icon name="back" size={16} color={palette.textMuted} /></View>
          </Tap>
        </View>
        {control}
      </View>
      {open ? <View style={styles.inside}>{children}</View> : null}
    </View>
  );
}

function Row({ icon, dot, label, onPress, children }: {
  icon?: IconName;
  dot?: string;
  label: string;
  onPress?: () => void;
  children?: ReactNode;
}) {
  const body = (
    <View style={styles.row}>
      {icon ? <Icon name={icon} /> : <View style={[styles.dot, { backgroundColor: dot }]} />}
      <View style={{ flex: 1 }}>
        <Text style={[type.body, { fontSize: 18, color: palette.text }]} numberOfLines={2}>{label}</Text>
      </View>
      {children}
    </View>
  );
  return onPress ? <Tap label={label} onPress={onPress}>{body}</Tap> : body;
}

const styles = StyleSheet.create({
  profile: { flexDirection: 'row', alignItems: 'center', gap: 16, padding: 18 },
  avatar: { width: 64, height: 64, borderRadius: 32, backgroundColor: palette.lime, alignItems: 'center', justifyContent: 'center' },
  list: { paddingVertical: 6, paddingHorizontal: 18 },
  row: { minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: 12 },
  mark: { width: 22, alignItems: 'center' },
  inside: { paddingLeft: 12, marginBottom: 8, borderRadius: 20, paddingRight: 0 },
  remove: { minHeight: 48, justifyContent: 'center', paddingLeft: 34 },
  dot: { width: 12, height: 12, borderRadius: 6, marginHorizontal: 5 },
  value: { fontSize: 16, color: palette.text, textDecorationLine: 'underline' },
  valueButton: { minHeight: 44, minWidth: 76, alignItems: 'flex-end', justifyContent: 'center' },
  detail: { fontSize: 16, color: palette.textMuted },
});
