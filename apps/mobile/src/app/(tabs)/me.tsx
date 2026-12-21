import { router } from 'expo-router';
import { useState, type ReactNode } from 'react';
import { Platform, RefreshControl, StyleSheet, Text, View } from 'react-native';

import { brain, useScreenMood, type Pose } from '@/components/dado/brain';
import { Icon, type IconName } from '@/components/icons';
import { Card, Confirm, Notice, Screen, Sheet, SheetRow, Tap, Toggle } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { connectDeviceCalendars, deviceCalendarsSupported, disconnectDeviceCalendars, useDeviceCalendars } from '@/lib/device-calendar';
import { askForNotifications, syncReminders } from '@/lib/notify';
import { useSession } from '@/lib/session';
import { supabase } from '@/lib/supabase';
import type { Account, AccountsPayload, Calendar, Profile } from '@/lib/types';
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
  const [sheet, setSheet] = useState<'quiet' | 'brief' | { calendar: Calendar } | { account: Account } | null>(null);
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

  const p = profile.data;
  const voice = VOICES.find((v) => v.key === p?.dado_voice) ?? VOICES[0];
  const name = p?.display_name || session?.user.user_metadata?.full_name || session?.user.email?.split('@')[0] || 'You';
  const contact = session?.user.email || session?.user.phone || '';
  const list = accounts.data?.accounts ?? [];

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
            if (p) syncReminders({ ...p, reminders: on }, []).catch(() => {});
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
        <Row icon="heart" label="What Dado knows" sub="See and forget what Dado has learned" onPress={() => router.push('/memory')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="camera" label="Add a class schedule" sub="From a photo, screenshot or PDF" onPress={() => router.push('/import')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
        <Row icon="sparkle" label="Run setup again" onPress={() => router.push('/welcome')}>
          <Icon name="arrow" size={20} color={palette.textMuted} />
        </Row>
      </Card>

      <Card style={styles.list}>
        {accounts.error ? <Notice tone="danger" text={accounts.error} /> : null}
        {list.map((account) => (
          <View key={account.id}>
            <Tap label={`${account.label || 'Google'} account options`} onPress={() => setSheet({ account })} style={styles.accountHead}>
              <Text style={[type.caption, { color: palette.textMuted, flex: 1 }]} numberOfLines={1}>{(account.label || 'Google').toUpperCase()} · {account.account_email}</Text>
              {account.status === 'needs_reconnect' ? <Text style={[type.caption, { color: palette.danger, fontWeight: '700' }]}>Reconnect</Text> : null}
            </Tap>
            {account.calendars.map((calendar) => (
              <Row key={calendar.id} dot={calendar.color} label={calendar.name}
                sub={calendar.is_default ? 'New events go here' : calendar.writable ? undefined : 'View only'}
                onPress={() => setSheet({ calendar })}>
                <Toggle label={`Show ${calendar.name}`} value={calendar.visible} onChange={(visible) => {
                  brain.play(visible ? ['happy', 1100] : ['nope', 0]);
                  changeAccounts(`/api/calendars/${calendar.id}`, 'PATCH', { visible });
                }} />
              </Row>
            ))}
          </View>
        ))}
        <Row icon="plus" label={list.length ? 'Connect another Google account' : 'Connect Google Calendar'} onPress={google.connect} />
        {google.error ? <Notice tone="danger" text={google.error} style={{ marginBottom: space.sm }} /> : null}
      </Card>

      {deviceCalendarsSupported && (
        <Card style={styles.list}>
          <View style={styles.accountHead}>
            <Text style={[type.caption, { color: palette.textMuted, flex: 1 }]}>{Platform.OS === 'ios' ? 'APPLE CALENDAR' : 'THIS PHONE'} · VIEW ONLY</Text>
          </View>
          <Row icon="phone" label={Platform.OS === 'ios' ? 'Show Apple Calendar' : 'Show calendars on this phone'}
            sub={phone.enabled ? `${phone.calendars.length} calendars on this phone` : 'iCloud and other calendars on this phone'}>
            <Toggle label="Show calendars on this phone" value={phone.enabled} onChange={async (on) => {
              if (on) {
                const ok = await connectDeviceCalendars();
                if (ok) brain.play(['happy', 1400]); else setProblem('Cal can\u2019t see your calendars. Allow it in Settings, then try again.');
              } else {
                await disconnectDeviceCalendars();
                brain.play(['nope', 0]);
              }
              phone.refresh();
            }} />
          </Row>
          {phone.enabled && phone.calendars.map((c) => (
            <Row key={c.id} dot={c.color} label={c.title} sub={c.source}>
              <Toggle label={`Show ${c.title}`} value={!phone.hidden.includes(c.id)} onChange={(visible) => phone.setVisible(c.id, visible)} />
            </Row>
          ))}
        </Card>
      )}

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
      <Sheet visible={!!sheet && typeof sheet === 'object' && 'calendar' in sheet} onClose={() => setSheet(null)}
        title={sheet && typeof sheet === 'object' && 'calendar' in sheet ? sheet.calendar.name : ''}>
        {sheet && typeof sheet === 'object' && 'calendar' in sheet && (
          sheet.calendar.writable ? (
            <SheetRow icon={<Icon name="calendar" />} label={sheet.calendar.is_default ? 'This is your default' : 'Make it the default'}
              detail="New events from Cal and Dado go here"
              onPress={() => changeAccounts(`/api/calendars/${sheet.calendar.id}`, 'PATCH', { is_default: true })} />
          ) : <Text style={[type.body, { color: palette.textMuted }]}>View only. Cal reads it but never changes it.</Text>
        )}
      </Sheet>
      <Sheet visible={!!sheet && typeof sheet === 'object' && 'account' in sheet} onClose={() => setSheet(null)}
        title={sheet && typeof sheet === 'object' && 'account' in sheet ? sheet.account.account_email : ''}>
        {sheet && typeof sheet === 'object' && 'account' in sheet && (
          <>
            {sheet.account.status === 'needs_reconnect' && <SheetRow icon={<Icon name="link" />} label="Reconnect" onPress={() => { setSheet(null); google.connect(); }} />}
            <SheetRow icon={<Icon name="trash" color={palette.danger} />} label="Remove this account" tone="danger"
              onPress={() => { const a = sheet.account; setSheet(null); setTimeout(() => setConfirm(a), 250); }} />
          </>
        )}
      </Sheet>
      <Confirm visible={confirm === 'signout'} title="Log out of Cal?" body="Your calendars and to-dos stay saved for next time."
        confirmLabel="Log out" cancelLabel="Stay" onConfirm={() => { setConfirm(null); supabase.auth.signOut(); }} onCancel={() => setConfirm(null)} />
      <Confirm visible={!!confirm && confirm !== 'signout'} title={`Remove ${confirm && confirm !== 'signout' ? confirm.account_email : ''}?`}
        body="Cal stops reading this account. Nothing is deleted from Google."
        confirmLabel="Remove account" onConfirm={() => { if (confirm && confirm !== 'signout') changeAccounts(`/api/accounts/${confirm.id}`, 'DELETE'); setConfirm(null); }}
        onCancel={() => setConfirm(null)} />
    </Screen>
  );
}

function Row({ icon, dot, label, sub, onPress, children }: {
  icon?: IconName;
  dot?: string;
  label: string;
  sub?: string;
  onPress?: () => void;
  children?: ReactNode;
}) {
  const body = (
    <View style={styles.row}>
      {icon ? <Icon name={icon} /> : <View style={[styles.dot, { backgroundColor: dot }]} />}
      <View style={{ flex: 1 }}>
        <Text style={[type.body, { fontSize: 18, color: palette.text }]} numberOfLines={1}>{label}</Text>
        {sub ? <Text style={[type.caption, { color: palette.textMuted }]}>{sub}</Text> : null}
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
  dot: { width: 12, height: 12, borderRadius: 6, marginHorizontal: 5 },
  value: { fontSize: 16, color: palette.text, textDecorationLine: 'underline' },
  valueButton: { minHeight: 44, minWidth: 76, alignItems: 'flex-end', justifyContent: 'center' },
  detail: { fontSize: 16, color: palette.textMuted },
  accountHead: { minHeight: 36, flexDirection: 'row', alignItems: 'center', paddingTop: space.sm },
});
