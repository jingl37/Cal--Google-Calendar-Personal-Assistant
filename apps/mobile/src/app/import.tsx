import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { router } from 'expo-router';
import { useState } from 'react';
import { Platform, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { Dado } from '@/components/dado/dado';
import { Icon, type IconName } from '@/components/icons';
import { Button, Card, Chip, Field, inputStyle, Notice, RoundButton, Sheet, Tap } from '@/components/ui';
import { api, ApiError } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { deviceTimeZone } from '@/lib/time';
import { palette, space, type } from '@/lib/theme';
import { useUndo } from '@/lib/undo';

type ClassItem = {
  name: string; days: string[]; start_time: string; end_time: string;
  location?: string | null; start_date?: string | null; end_date?: string | null;
};
type Upload = { response: string; conversation_id: string; classes: ClassItem[] };
type Picked = { uri: string; name: string; mime: string; file?: File };

const DAYS = [['monday', 'Mon'], ['tuesday', 'Tue'], ['wednesday', 'Wed'], ['thursday', 'Thu'], ['friday', 'Fri'], ['saturday', 'Sat'], ['sunday', 'Sun']] as const;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const TIME = /^([01]\d|2[0-3]):[0-5]\d$/;

function clock(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  if (!Number.isFinite(h)) return hhmm;
  return `${((h + 11) % 12) + 1}${m ? `:${String(m).padStart(2, '0')}` : ''} ${h < 12 ? 'AM' : 'PM'}`;
}

function dayList(days: string[]): string {
  return DAYS.filter(([d]) => days.includes(d)).map(([, short]) => short).join(', ') || 'No days yet';
}

/**
 * Snap a timetable or syllabus and Dado turns it into weekly classes.
 * Nothing reaches your calendar until you have looked over the list and
 * tapped Add. Each class can be fixed or removed first.
 */
export default function ImportScreen() {
  const { toast } = useUndo();
  const { wide } = useLayout();
  const [stage, setStage] = useState<'pick' | 'reading' | 'review' | 'adding' | 'done'>('pick');
  const [picked, setPicked] = useState<Picked | null>(null);
  const [draft, setDraft] = useState<Upload | null>(null);
  const [classes, setClasses] = useState<ClassItem[]>([]);
  const [term, setTerm] = useState({ start: '', end: '' });
  const [editing, setEditing] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState(0);

  async function choose(kind: 'camera' | 'photo' | 'file') {
    setProblem(null);
    let result: Picked | null = null;
    if (kind === 'file') {
      const doc = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/*'], copyToCacheDirectory: true });
      const asset = doc.canceled ? null : doc.assets[0];
      if (asset) result = { uri: asset.uri, name: asset.name, mime: asset.mimeType ?? 'application/pdf', file: asset.file };
    } else {
      if (kind === 'camera') {
        const permission = await ImagePicker.requestCameraPermissionsAsync();
        if (!permission.granted) { setProblem('Dado needs the camera for this. You can also choose a photo instead.'); return; }
      }
      const options: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.85 };
      const shot = kind === 'camera' ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
      const asset = shot.canceled ? null : shot.assets[0];
      if (asset) result = { uri: asset.uri, name: asset.fileName ?? 'schedule.jpg', mime: asset.mimeType ?? 'image/jpeg', file: asset.file };
    }
    if (result) read(result);
  }

  async function read(file: Picked) {
    setPicked(file);
    setStage('reading');
    brain.play(['focus', 0]);
    brain.watch('think');
    try {
      const form = new FormData();
      if (Platform.OS === 'web' && file.file) form.append('file', file.file, file.name);
      else form.append('file', { uri: file.uri, name: file.name, type: file.mime } as unknown as Blob);
      form.append('timezone', deviceTimeZone());
      const upload = await api<Upload>('/api/schedule/upload', { method: 'POST', body: form });
      setDraft(upload);
      setClasses(upload.classes);
      setTerm({ start: upload.classes.find((c) => c.start_date)?.start_date ?? '', end: upload.classes.find((c) => c.end_date)?.end_date ?? '' });
      setStage('review');
      haptic.success();
      brain.play(['gasp', 700], ['happy', 1800]);
    } catch (error) {
      setStage('pick');
      haptic.warn();
      brain.play(['nope', 1600]);
      setProblem(error instanceof ApiError ? error.message : 'I couldn\u2019t read that. Try a clearer photo or a PDF.');
    } finally {
      brain.watch(null);
    }
  }

  function remove(index: number) {
    const gone = classes[index];
    const before = classes;
    setClasses(classes.filter((_, i) => i !== index));
    brain.play(['nope', 900]);
    toast({ message: `Removed ${gone.name}`, local: () => setClasses(before) });
  }

  const termError = (term.start && !DATE.test(term.start)) || (term.end && !DATE.test(term.end))
    ? 'Use dates like 2027-01-11'
    : term.start && term.end && term.end < term.start ? 'The last day comes after the first day' : null;
  const ready = classes.length > 0 && DATE.test(term.start) && DATE.test(term.end) && !termError;

  async function addAll() {
    if (!draft || !ready) return;
    setProblem(null);
    setStage('adding');
    brain.play(['run', 0]);
    try {
      const final = classes.map((c) => ({ ...c, location: c.location || null, start_date: term.start, end_date: term.end }));
      await api(`/api/schedule/${draft.conversation_id}`, { method: 'PUT', body: { classes: final } });
      const result = await api<{ created: number; action_ids: string[] }>(
        `/api/schedule/${draft.conversation_id}/import?timezone=${encodeURIComponent(deviceTimeZone())}`, { method: 'POST' });
      setAdded(classes.length);
      setStage('done');
      haptic.success();
      brain.play(['happy', 2800]);
      toast({ message: `Added ${classes.length} classes`, actionIds: result.action_ids });
    } catch (error) {
      setStage('review');
      brain.play(['nope', 1400]);
      setProblem(error instanceof ApiError
        ? error.status === 409 ? 'Connect Google Calendar on Me first. Your list stays here.' : error.message
        : 'Couldn\u2019t add them. Try again.');
    }
  }

  async function cancel() {
    if (draft) api(`/api/schedule/${draft.conversation_id}`, { method: 'DELETE' }).catch(() => {});
    router.back();
  }

  const body = [styles.body, wide && { maxWidth: 720 }];

  return (
    <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: palette.background }}>
      <View style={styles.header}>
        <RoundButton label={stage === 'review' ? 'Cancel import' : 'Close'} onPress={cancel} size={48}>
          <Icon name={stage === 'review' ? 'close' : 'back'} size={22} />
        </RoundButton>
        <Text accessibilityRole="header" style={[type.heading, { fontSize: 22, flex: 1, textAlign: 'center', color: palette.text }]}>
          {stage === 'review' ? 'Check your classes' : 'Add your class schedule'}
        </Text>
        <View style={{ width: 48 }} />
      </View>

      <ScrollView contentContainerStyle={body} keyboardShouldPersistTaps="handled">
        {(stage === 'pick' || stage === 'reading') && (
          <>
            <View style={{ alignItems: 'center', gap: 12 }}>
              <Dado size={190} />
              <Text style={[type.body, { color: palette.textMuted, textAlign: 'center' }]}>
                {stage === 'reading'
                  ? `Reading ${picked?.name ?? 'your schedule'}\u2026 This takes a few seconds.`
                  : 'A timetable, course schedule or syllabus works. I\u2019ll show you everything before it goes on your calendar.'}
              </Text>
            </View>
            {stage === 'pick' && (
              <Card style={{ gap: 4 }}>
                {Platform.OS !== 'web' && <PickRow icon="camera" title="Take a photo" detail="Paper schedule or a screen" onPress={() => choose('camera')} />}
                <PickRow icon="image" title="Choose a photo or screenshot" detail="From your photos" onPress={() => choose('photo')} />
                <PickRow icon="file" title="Choose a PDF" detail="A syllabus or registration page" onPress={() => choose('file')} />
              </Card>
            )}
          </>
        )}

        {(stage === 'review' || stage === 'adding') && (
          <>
            <Text style={[type.body, { color: palette.textMuted }]}>
              I found {classes.length} class{classes.length === 1 ? '' : 'es'}. Tap one to fix it.
            </Text>
            <Card style={{ gap: space.md }}>
              <Text style={[type.heading, { color: palette.text }]}>Your term</Text>
              <View style={{ flexDirection: 'row', gap: space.md }}>
                <View style={{ flex: 1 }}>
                  <Field label="First day">
                    <TextInput value={term.start} onChangeText={(start) => setTerm({ ...term, start })} placeholder="YYYY-MM-DD"
                      placeholderTextColor={palette.textMuted} accessibilityLabel="First day of term" style={inputStyle} />
                  </Field>
                </View>
                <View style={{ flex: 1 }}>
                  <Field label="Last day">
                    <TextInput value={term.end} onChangeText={(end) => setTerm({ ...term, end })} placeholder="YYYY-MM-DD"
                      placeholderTextColor={palette.textMuted} accessibilityLabel="Last day of term" style={inputStyle} />
                  </Field>
                </View>
              </View>
              {termError ? <Notice tone="danger" text={termError} style={{ marginTop: 0 }} />
                : !term.start || !term.end ? <Notice text="Add the term dates so classes repeat until the last day." style={{ marginTop: 0 }} /> : null}
            </Card>

            <View style={[styles.grid, wide && { flexDirection: 'row', flexWrap: 'wrap' }]}>
              {classes.map((c, i) => (
                <View key={`${c.name}${i}`} style={wide ? { width: '49%' } : undefined}>
                <Tap label={`${c.name}, ${dayList(c.days)}, ${clock(c.start_time)} to ${clock(c.end_time)}. Tap to edit.`}
                  onPress={() => setEditing(i)} style={styles.classCard}>
                  <View style={styles.classTile}><Text style={{ fontSize: 20, fontWeight: '700', color: palette.text }}>{c.name.slice(0, 1).toUpperCase()}</Text></View>
                  <View style={{ flex: 1 }}>
                    <Text style={[type.strong, { color: palette.text }]} numberOfLines={1}>{c.name}</Text>
                    <Text style={[type.small, { color: palette.textMuted }]} numberOfLines={1}>{dayList(c.days)} · {clock(c.start_time)} to {clock(c.end_time)}</Text>
                    {c.location ? <Text style={[type.caption, { color: palette.textMuted }]} numberOfLines={1}>{c.location}</Text> : null}
                  </View>
                  <Tap label={`Remove ${c.name}`} onPress={() => remove(i)} style={styles.remove}>
                    <Icon name="close" size={18} color={palette.textMuted} />
                  </Tap>
                </Tap>
                </View>
              ))}
            </View>
            {classes.length === 0 ? <Notice text="Every class is removed. Undo, or pick a different file." /> : null}
          </>
        )}

        {stage === 'done' && (
          <View style={{ alignItems: 'center', gap: 16 }}>
            <Dado size={220} />
            <Text accessibilityRole="header" style={[type.title, { fontSize: 32, color: palette.text, textAlign: 'center' }]}>Your term is in!</Text>
            <Text style={[type.body, { color: palette.textMuted, textAlign: 'center' }]}>
              {added} class{added === 1 ? '' : 'es'} repeat every week until {term.end}. You can undo for a few seconds.
            </Text>
          </View>
        )}

        {problem ? <Notice tone="danger" text={problem} /> : null}
      </ScrollView>

      {(stage === 'review' || stage === 'adding') && (
        <View style={[styles.footer, wide && { maxWidth: 720, width: '100%', alignSelf: 'center' }]}>
          <Button label={`Add ${classes.length} class${classes.length === 1 ? '' : 'es'} to my calendar`} busy={stage === 'adding'}
            disabled={!ready} onPress={addAll} />
        </View>
      )}
      {stage === 'done' && (
        <View style={[styles.footer, wide && { maxWidth: 720, width: '100%', alignSelf: 'center' }]}>
          <Button label="See my week" onPress={() => { router.back(); router.navigate('/calendar'); }} />
        </View>
      )}

      <EditClass item={editing === null ? null : classes[editing] ?? null} onClose={() => setEditing(null)}
        onSave={(next) => { if (editing !== null) setClasses(classes.map((c, i) => (i === editing ? next : c))); setEditing(null); haptic.success(); }} />
    </SafeAreaView>
  );
}

function PickRow({ icon, title, detail, onPress }: { icon: IconName; title: string; detail: string; onPress: () => void }) {
  return (
    <Tap label={title} onPress={onPress} style={styles.pick}>
      <View style={styles.pickIcon}><Icon name={icon} /></View>
      <View style={{ flex: 1 }}>
        <Text style={[type.strong, { color: palette.text }]}>{title}</Text>
        <Text style={[type.caption, { color: palette.textMuted }]}>{detail}</Text>
      </View>
      <Icon name="arrow" size={20} color={palette.textMuted} />
    </Tap>
  );
}

/** Fix one class: name, days, times, place. A few fields, so a sheet. */
function EditClass({ item, onClose, onSave }: { item: ClassItem | null; onClose: () => void; onSave: (next: ClassItem) => void }) {
  const [form, setForm] = useState<ClassItem | null>(item);
  const [seen, setSeen] = useState<ClassItem | null>(item);
  if (item !== seen) { setSeen(item); setForm(item); }
  const f = form;
  const timeError = f && (!TIME.test(f.start_time) || !TIME.test(f.end_time)) ? 'Use 24-hour times like 09:30 or 14:00'
    : f && f.end_time <= f.start_time ? 'The class ends after it starts' : null;
  return (
    <Sheet visible={!!item} onClose={onClose} title="Edit class">
      {f && (
        <View style={{ gap: space.md }}>
          <Field label="Class name">
            <TextInput value={f.name} onChangeText={(name) => setForm({ ...f, name })} accessibilityLabel="Class name" style={inputStyle} />
          </Field>
          <Field label="Days">
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
              {DAYS.map(([day, short]) => (
                <Chip key={day} label={short} a11y={day} selected={f.days.includes(day)}
                  onPress={() => setForm({ ...f, days: f.days.includes(day) ? f.days.filter((d) => d !== day) : [...f.days, day] })} />
              ))}
            </View>
          </Field>
          <View style={{ flexDirection: 'row', gap: space.md }}>
            <View style={{ flex: 1 }}>
              <Field label="Starts">
                <TextInput value={f.start_time} onChangeText={(start_time) => setForm({ ...f, start_time })} placeholder="09:30"
                  placeholderTextColor={palette.textMuted} accessibilityLabel="Start time" style={inputStyle} />
              </Field>
            </View>
            <View style={{ flex: 1 }}>
              <Field label="Ends">
                <TextInput value={f.end_time} onChangeText={(end_time) => setForm({ ...f, end_time })} placeholder="10:50"
                  placeholderTextColor={palette.textMuted} accessibilityLabel="End time" style={inputStyle} />
              </Field>
            </View>
          </View>
          {timeError ? <Notice tone="danger" text={timeError} style={{ marginTop: 0 }} /> : null}
          <Field label="Room or building">
            <TextInput value={f.location ?? ''} onChangeText={(location) => setForm({ ...f, location })} placeholder="Optional"
              placeholderTextColor={palette.textMuted} accessibilityLabel="Room or building" style={inputStyle} />
          </Field>
          <Button label="Save class" height={52} disabled={!f.name.trim() || !f.days.length || !!timeError} onPress={() => onSave(f)} />
        </View>
      )}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: space.lg, paddingVertical: space.md },
  body: { width: '100%', maxWidth: 560, alignSelf: 'center', paddingHorizontal: space.xl, paddingBottom: 32, gap: 18 },
  footer: { paddingHorizontal: space.xl, paddingBottom: space.md, paddingTop: space.sm },
  grid: { gap: 10, justifyContent: 'space-between' },
  pick: { minHeight: 72, flexDirection: 'row', alignItems: 'center', gap: 14 },
  pickIcon: { width: 44, height: 44, borderRadius: 14, backgroundColor: palette.limeSoft, alignItems: 'center', justifyContent: 'center' },
  classCard: { minHeight: 80, flexDirection: 'row', alignItems: 'center', gap: 14, padding: 14, borderRadius: 24, backgroundColor: palette.surface },
  classTile: { width: 48, height: 48, borderRadius: 16, backgroundColor: palette.lime, alignItems: 'center', justifyContent: 'center' },
  remove: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
});
