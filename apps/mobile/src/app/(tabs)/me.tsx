import { Alert, Pressable, StyleSheet, Switch, Text, View } from 'react-native';

import { Button, Card, Notice, Screen, Section } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { useSession } from '@/lib/session';
import { supabase } from '@/lib/supabase';
import type { Account, AccountsPayload, Calendar } from '@/lib/types';
import { radius, space, type, usePalette } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useGoogleConnect } from '@/lib/use-google-connect';

export default function MeScreen() {
  const palette = usePalette();
  const { session } = useSession();
  const accounts = useApi<AccountsPayload>('/api/accounts');
  const google = useGoogleConnect((payload) => accounts.setData(payload));

  async function change(path: string, method: 'PATCH' | 'DELETE', body?: unknown) {
    try {
      accounts.setData(await api<AccountsPayload>(path, { method, body }));
    } catch (error) {
      Alert.alert("Couldn't save that", error instanceof ApiError ? error.message : 'Try again in a moment.');
    }
  }

  function confirmRemove(account: Account) {
    Alert.alert(
      `Remove ${account.label || account.account_email}?`,
      'Cal stops reading this account. Nothing is deleted from Google.',
      [
        { text: 'Keep it', style: 'cancel' },
        { text: `Remove ${account.label || 'account'}`, style: 'destructive', onPress: () => change(`/api/accounts/${account.id}`, 'DELETE') },
      ],
    );
  }

  const list = accounts.data?.accounts ?? [];

  return (
    <Screen title="Me" subtitle={session?.user.email} refreshing={accounts.loading}>
      <Section title="Calendars">
        {accounts.error ? <Notice text={accounts.error} tone="danger" /> : null}
        {list.length === 0 && accounts.data ? (
          <Notice text="No calendars connected yet. Connect Google to see your week in one place." />
        ) : null}
        {list.map((account) => (
          <Card key={account.id} style={{ marginBottom: space.md }}>
            <View style={styles.accountHeader}>
              <View style={[styles.swatch, { backgroundColor: account.color }]} />
              <View style={{ flex: 1 }}>
                <Text style={[type.heading, { color: palette.text }]}>{account.label || 'Google'}</Text>
                <Text style={[type.small, { color: palette.textMuted }]}>{account.account_email}</Text>
              </View>
              <Pressable accessibilityRole="button" onPress={() => confirmRemove(account)} hitSlop={8}>
                <Text style={[type.small, { color: palette.danger, fontWeight: '600' }]}>Remove</Text>
              </Pressable>
            </View>
            {account.status === 'needs_reconnect' ? (
              <View style={{ marginTop: space.md }}>
                <Notice text="Google signed Cal out of this account." tone="danger" />
                <View style={{ marginTop: space.sm }}>
                  <Button label="Reconnect" onPress={google.connect} busy={google.busy} />
                </View>
              </View>
            ) : (
              account.calendars.map((calendar) => (
                <CalendarRow
                  key={calendar.id}
                  calendar={calendar}
                  onToggle={(visible) => change(`/api/calendars/${calendar.id}`, 'PATCH', { visible })}
                  onMakeDefault={() => change(`/api/calendars/${calendar.id}`, 'PATCH', { is_default: true })}
                />
              ))
            )}
          </Card>
        ))}
        <Button label={list.length ? 'Connect another Google account' : 'Connect Google Calendar'} onPress={google.connect} busy={google.busy} kind={list.length ? 'secondary' : 'primary'} />
        {google.error ? <Notice text={google.error} tone="danger" /> : null}
        <Notice text="New events go to your default calendar and stay in Cal too. View-only calendars are read, never changed." />
      </Section>

      <Section title="Account">
        <Button label="Sign out" kind="danger" onPress={() => supabase.auth.signOut()} />
      </Section>
    </Screen>
  );
}

function CalendarRow({ calendar, onToggle, onMakeDefault }: {
  calendar: Calendar;
  onToggle: (visible: boolean) => void;
  onMakeDefault: () => void;
}) {
  const palette = usePalette();
  return (
    <View style={[styles.calendarRow, { borderTopColor: palette.border }]}>
      <View style={[styles.dot, { backgroundColor: calendar.color }]} />
      <View style={{ flex: 1 }}>
        <Text style={[type.body, { color: palette.text }]} numberOfLines={1}>{calendar.name}</Text>
        {calendar.is_default ? (
          <Text style={[type.small, { color: palette.accent, fontWeight: '600' }]}>Default for new events</Text>
        ) : calendar.writable ? (
          <Pressable accessibilityRole="button" onPress={onMakeDefault} hitSlop={6}>
            <Text style={[type.small, { color: palette.textMuted }]}>Make default</Text>
          </Pressable>
        ) : (
          <Text style={[type.small, { color: palette.textMuted }]}>View only</Text>
        )}
      </View>
      <Switch
        accessibilityLabel={`Show ${calendar.name}`}
        value={calendar.visible}
        onValueChange={onToggle}
        disabled={calendar.is_default}
        trackColor={{ true: palette.accent, false: palette.border }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  accountHeader: { flexDirection: 'row', alignItems: 'center', gap: space.md },
  swatch: { width: 12, height: 12, borderRadius: radius.sm },
  calendarRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
    marginTop: space.md,
    paddingTop: space.md,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
  dot: { width: 8, height: 8, borderRadius: 4 },
});
