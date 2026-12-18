import type { ReactNode } from 'react';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, View, type ViewStyle } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { radius, space, type, usePalette } from '@/lib/theme';

export function Screen({ title, subtitle, children, refreshing, right }: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  refreshing?: boolean;
  right?: ReactNode;
}) {
  const palette = usePalette();
  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: palette.background }}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.header}>
          <View style={{ flex: 1 }}>
            <Text style={[type.title, { color: palette.text }]}>{title}</Text>
            {subtitle ? <Text style={[type.body, { color: palette.textMuted, marginTop: space.xs }]}>{subtitle}</Text> : null}
          </View>
          {refreshing ? <ActivityIndicator color={palette.textMuted} /> : right}
        </View>
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  const palette = usePalette();
  return (
    <View style={{ marginTop: space.xl }}>
      <Text style={[type.label, { color: palette.textMuted, marginBottom: space.sm }]}>{title.toUpperCase()}</Text>
      {children}
    </View>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: ViewStyle }) {
  const palette = usePalette();
  return (
    <View style={[{ backgroundColor: palette.surface, borderColor: palette.border, borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.lg, padding: space.lg }, style]}>
      {children}
    </View>
  );
}

export function Button({ label, onPress, kind = 'primary', disabled, busy }: {
  label: string;
  onPress: () => void;
  kind?: 'primary' | 'secondary' | 'danger';
  disabled?: boolean;
  busy?: boolean;
}) {
  const palette = usePalette();
  const background = kind === 'primary' ? palette.accent : 'transparent';
  const color = kind === 'primary' ? '#fff' : kind === 'danger' ? palette.danger : palette.accent;
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled || busy}
      style={({ pressed }) => [styles.button, {
        backgroundColor: background,
        borderColor: kind === 'primary' ? background : palette.border,
        opacity: disabled ? 0.5 : pressed ? 0.8 : 1,
      }]}>
      {busy ? <ActivityIndicator color={color} /> : <Text style={[type.heading, { color, fontSize: 15 }]}>{label}</Text>}
    </Pressable>
  );
}

export function Notice({ text, tone = 'muted' }: { text: string; tone?: 'muted' | 'danger' }) {
  const palette = usePalette();
  return <Text style={[type.small, { color: tone === 'danger' ? palette.danger : palette.textMuted, marginTop: space.sm }]}>{text}</Text>;
}

const styles = StyleSheet.create({
  content: { padding: space.lg, paddingBottom: 160 },
  header: { flexDirection: 'row', alignItems: 'flex-start', gap: space.md },
  button: {
    minHeight: 44,
    borderRadius: radius.md,
    borderWidth: StyleSheet.hairlineWidth,
    paddingHorizontal: space.lg,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
