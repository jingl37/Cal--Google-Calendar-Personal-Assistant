import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/nico/brain';
import { Icon } from '@/components/icons';
import { Button, Card, Chip, Field, inputStyle, Notice, RoundButton, Toggle } from '@/components/ui';
import { WeekStrip } from '@/components/week-strip';
import { api, ApiError, query } from '@/lib/api';
import { goBack } from '@/lib/go-back';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { addDays, atMinutes, dayOf, deviceTimeZone, formatDay, formatTime, fromIsoDate, isoDate, localIso, parseTime } from '@/lib/time';
import type { AccountsPayload, EventItem } from '@/lib/types';
import { palette, space, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useUndo } from '@/lib/undo';

const REPEATS = [
  { label: 'Never', rule: () => null },
  { label: 'Every day', rule: () => 'RRULE:FREQ=DAILY' },
  { label: 'Weekdays', rule: () => 'RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR' },
  { label: 'Every week', rule: (day: Date) => `RRULE:FREQ=WEEKLY;BYDAY=${['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'][day.getDay()]}` },
];

function timeText(minutes: number): string {
  return formatTime(atMinutes(new Date(), minutes).toISOString());
}

function minutesOf(iso: string): number {
  const d = new Date(iso);
  return d.getHours() * 60 + d.getMinutes();
}

/** The next full hour, between 8 in the morning and 9 at night. */
function goodStart(): number {
  return Math.min(21, Math.max(8, new Date().getHours() + 1)) * 60;
}

/** Add an event by hand, or edit one. Clashes ask first; saving can be undone. */
export default function EventScreen() {
  const params = useLocalSearchParams<{ event?: string; day?: string }>();
  const [editing] = useState<EventItem | null>(() => (params.event ? JSON.parse(params.event) : null));
  const { wide } = useLayout();
  const { toast } = useUndo();
  const accounts = useApi<AccountsPayload>(editing ? null : '/api/accounts');

  const [title, setTitle] = useState(editing?.title ?? '');
  const [day, setDay] = useState(() => fromIsoDate(editing ? dayOf(editing.start) : params.day ?? isoDate(new Date())));
  const [allDay, setAllDay] = useState(editing?.allDay ?? false);
  const [starts, setStarts] = useState(() => timeText(editing && !editing.allDay ? minutesOf(editing.start) : goodStart()));
  // The length stays put when the start moves, like any calendar app.
  const [length, setLength] = useState(() => (editing && !editing.allDay ? Math.round((Date.parse(editing.end) - Date.parse(editing.start)) / 60000) : 60));
  const [endDraft, setEndDraft] = useState<string | null>(null);
  const [place, setPlace] = useState(editing?.location ?? '');
  const [notes, setNotes] = useState(editing?.description ?? '');
  const [repeat, setRepeat] = useState(0);
  const [onlyCal, setOnlyCal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [clash, setClash] = useState<{ reason: string; open: string[] } | null>(null);

  const from = parseTime(starts);
  const typedEnd = endDraft === null ? null : parseTime(endDraft);
  // An end "before" the start means after midnight.
  const minutes = endDraft === null || from === null ? length : typedEnd === null ? null : (typedEnd - from + 1440) % 1440;
  const timeProblem = allDay ? null
    : from === null || minutes === null ? 'Write times like 9:30 AM or 14:00'
    : minutes === 0 ? 'The end has to come after the start' : null;
  const daysLater = Math.floor(((from ?? 0) + (minutes ?? 0)) / 1440);
  const google = accounts.data?.accounts.some((a) => a.provider === 'google' && a.status === 'active');
  const defaultCalendar = accounts.data?.accounts.flatMap((a) => a.calendars).find((c) => c.is_default);

  function edit<T>(set: (value: T) => void) {
    return (value: T) => { set(value); setClash(null); setProblem(null); };
  }

  function settleEnd() {
    if (endDraft === null || timeProblem || minutes === null) return;
    setLength(minutes);
    setEndDraft(null);
  }

  function span(): { start: string; end: string } {
    if (allDay) {
      // Keep the length of a longer all-day event.
      const days = editing?.allDay ? Math.round((fromIsoDate(editing.end).getTime() - fromIsoDate(editing.start).getTime()) / 86400000) : 1;
      return { start: isoDate(day), end: isoDate(addDays(day, Math.max(1, days))) };
    }
    return { start: localIso(atMinutes(day, from ?? 0)), end: localIso(atMinutes(day, (from ?? 0) + (minutes ?? 0))) };
  }

  async function save(confirmed: boolean) {
    if (!title.trim()) { setProblem('Give it a name first.'); haptic.warn(); return; }
    if (timeProblem) { setProblem(timeProblem); haptic.warn(); return; }
    setBusy(true);
    setProblem(null);
    const body = { title: title.trim(), ...span(), location: place.trim(), description: notes, all_day: allDay };
    const timezone = deviceTimeZone();
    try {
      let result: { action_ids: string[] };
      if (editing) {
        const account = editing.source.type === 'google' ? editing.source.accountId : 'cal';
        result = await api(`/api/events/${encodeURIComponent(editing.id)}${query({
          account_id: account, calendar_id: editing.source.calendarId, timezone, confirmed: confirmed ? 'true' : undefined,
        })}`, { method: 'PUT', body });
      } else {
        const rule = REPEATS[repeat].rule(day);
        result = await api('/api/events', {
          method: 'POST', body: { ...body, timezone, confirmed, calendar: onlyCal ? 'cal' : 'default', recurrence: rule ? [rule] : null },
        });
      }
      haptic.success();
      brain.play(['happy', 1400]);
      goBack('/calendar');
      toast({ message: editing ? `Saved "${body.title}"` : `Added "${body.title}"`, actionIds: result.action_ids });
    } catch (caught) {
      haptic.warn();
      if (caught instanceof ApiError && caught.status === 409 && !confirmed && caught.alternatives !== undefined && caught.message !== 'Connect Google Calendar to continue.') {
        brain.play(['clash', 1600]);
        setClash({ reason: caught.message, open: caught.alternatives });
      } else setProblem(caught instanceof ApiError ? caught.message : "Couldn't save that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <View style={styles.header}>
          <RoundButton label="Close" onPress={() => goBack('/calendar')} size={48}><Icon name="close" size={24} /></RoundButton>
          <Text accessibilityRole="header" style={[type.heading, styles.heading]}>{editing ? 'Edit event' : 'New event'}</Text>
          <View style={{ width: 48 }} />
        </View>
        <ScrollView contentContainerStyle={[styles.body, wide && { maxWidth: 640 }]} keyboardShouldPersistTaps="handled" keyboardDismissMode="interactive">
          <Card style={styles.card}>
            <Field label="Name">
              <TextInput value={title} onChangeText={edit(setTitle)} autoFocus={!editing} placeholder="Study group" placeholderTextColor={palette.textMuted}
                accessibilityLabel="Name" returnKeyType="done" maxLength={300} style={inputStyle} />
            </Field>
            <Field label="Place">
              <TextInput value={place} onChangeText={edit(setPlace)} placeholder="Optional" placeholderTextColor={palette.textMuted}
                accessibilityLabel="Place" returnKeyType="done" style={inputStyle} />
            </Field>
          </Card>

          <Card style={styles.card}>
            <Text style={[type.strong, { color: palette.text }]}>{formatDay(day)}</Text>
            <View style={styles.week}>
              <RoundButton size={44} label="Week before" onPress={() => edit(setDay)(addDays(day, -7))}><Icon name="back" size={20} /></RoundButton>
              <View style={{ flex: 1 }}><WeekStrip selected={day} onSelect={edit(setDay)} /></View>
              <View style={{ transform: [{ rotate: '180deg' }] }}>
                <RoundButton size={44} label="Week after" onPress={() => edit(setDay)(addDays(day, 7))}><Icon name="back" size={20} /></RoundButton>
              </View>
            </View>
            <View style={styles.row}>
              <Text style={[type.body, { color: palette.text, flex: 1 }]}>All day</Text>
              <Toggle label="All day" value={allDay} onChange={edit(setAllDay)} />
            </View>
            {!allDay && (
              <View style={{ flexDirection: 'row', gap: space.md }}>
                <View style={{ flex: 1 }}>
                  <Field label="Starts">
                    <TextInput value={starts} onChangeText={edit(setStarts)} onBlur={() => { if (from !== null) setStarts(timeText(from)); }} selectTextOnFocus accessibilityLabel="Starts"
                      autoCorrect={false} returnKeyType="done" style={inputStyle} />
                  </Field>
                </View>
                <View style={{ flex: 1 }}>
                  <Field label={daysLater === 0 ? 'Ends' : daysLater === 1 ? 'Ends the next day' : `Ends ${daysLater} days later`}>
                    <TextInput value={endDraft ?? timeText((from ?? 0) + length)} onChangeText={edit(setEndDraft)} onBlur={settleEnd} selectTextOnFocus
                      accessibilityLabel="Ends" autoCorrect={false} returnKeyType="done" style={inputStyle} />
                  </Field>
                </View>
              </View>
            )}
            {timeProblem ? <Notice tone="danger" text={timeProblem} style={{ marginTop: 0 }} /> : null}
          </Card>

          <Card style={styles.card}>
            {editing ? (
              editing.repeats ? <Text style={[type.small, { color: palette.textMuted }]}>This one repeats. Your changes apply only to this day.</Text> : null
            ) : (
              <Field label="Repeats">
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
                  {REPEATS.map((r, i) => <Chip key={r.label} label={r.label} selected={repeat === i} onPress={() => edit(setRepeat)(i)} />)}
                </View>
              </Field>
            )}
            <Field label="Notes">
              <TextInput value={notes} onChangeText={edit(setNotes)} multiline placeholder="Optional" placeholderTextColor={palette.textMuted}
                accessibilityLabel="Notes" style={[inputStyle, { height: 96, paddingTop: 14, textAlignVertical: 'top' }]} />
            </Field>
            {!editing && google && defaultCalendar ? (
              <View style={styles.row}>
                <View style={{ flex: 1 }}>
                  <Text style={[type.body, { color: palette.text }]}>Only in Lately</Text>
                  {onlyCal ? null : <Text style={[type.caption, { color: palette.textMuted }]} numberOfLines={1}>{`Also goes to ${defaultCalendar.name}`}</Text>}
                </View>
                <Toggle label="Only in Lately" value={onlyCal} onChange={edit(setOnlyCal)} />
              </View>
            ) : null}
          </Card>
        </ScrollView>

        <View style={[styles.footer, wide && { maxWidth: 640 }]}>
          {problem ? <Notice tone="danger" text={problem} style={{ marginTop: 0, textAlign: 'center' }} /> : null}
          {clash ? (
            <View role="alert" style={{ gap: 2 }}>
              <Text style={[type.strong, { color: palette.text }]}>{clash.reason}</Text>
              {clash.open.length ? <Text style={[type.small, { color: palette.textMuted }]}>Free nearby: {clash.open.join(' or ')}.</Text> : null}
            </View>
          ) : null}
          <Button label={clash ? (editing ? 'Save it anyway' : 'Add it anyway') : editing ? 'Save changes' : 'Add event'} busy={busy} onPress={() => save(!!clash)} />
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingVertical: space.md },
  heading: { fontSize: 22, flex: 1, textAlign: 'center', color: palette.text },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 24, gap: 14 },
  card: { gap: 14, paddingVertical: 18 },
  week: { flexDirection: 'row', alignItems: 'center', gap: 4, marginHorizontal: -8 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 48 },
  footer: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingVertical: space.md, gap: 10 },
});
