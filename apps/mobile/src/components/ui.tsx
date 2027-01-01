import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  ActivityIndicator, Animated, Modal, Platform, Pressable, ScrollView, StyleSheet, Text, View,
  type GestureResponderEvent, type RefreshControlProps, type StyleProp, type TextStyle, type ViewStyle,
} from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';

import { haptic } from '@/lib/haptics';
import { useLayout, VP } from '@/lib/layout';
import { palette, radius, shadow, space, type } from '@/lib/theme';

/** Room for the tab bar and Dado standing on it. */
export const TAB_BAR_SPACE = 160;

/** A tab screen: cream background, big title, room for the floating tab bar. */
export function Screen({ title, right, children, refreshControl, scroll = true, column }: {
  title?: string;
  /** Settings and lists read better in one column on a wide screen. */
  column?: boolean;
  right?: ReactNode;
  children: ReactNode;
  refreshControl?: React.ReactElement<RefreshControlProps>;
  scroll?: boolean;
}) {
  const { wide } = useLayout();
  const content = [styles.content, wide && styles.wideContent, wide && column && { maxWidth: 760 }];
  const header = title ? (
    <View style={styles.header}>
      <Text accessibilityRole="header" style={[type.title, { color: palette.text, flex: 1 }]}>{title}</Text>
      {right}
    </View>
  ) : null;
  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: palette.background }}>
      {scroll ? (
        <ScrollView contentContainerStyle={content} keyboardShouldPersistTaps="handled"
          showsVerticalScrollIndicator={false} refreshControl={refreshControl}>
          {header}
          {children}
        </ScrollView>
      ) : (
        <View style={[content, { flex: 1 }]}>
          {header}
          {children}
        </View>
      )}
    </SafeAreaView>
  );
}

export function Card({ children, style, tone = 'surface' }: { children: ReactNode; style?: StyleProp<ViewStyle>; tone?: 'surface' | 'lime' }) {
  return (
    <View style={[styles.card, { backgroundColor: tone === 'lime' ? palette.lime : palette.surface }, tone === 'surface' && shadow.card, style]}>
      {children}
    </View>
  );
}

/** A pressable that shrinks a touch and taps back, like a native control. */
export function Tap({ onPress, onLongPress, children, style, label, role = 'button', disabled, selected, expanded, hint }: {
  onPress?: () => void;
  onLongPress?: () => void;
  children: ReactNode;
  style?: StyleProp<ViewStyle>;
  label?: string;
  role?: 'button' | 'link' | 'checkbox' | 'switch' | 'tab';
  disabled?: boolean;
  selected?: boolean;
  expanded?: boolean;
  hint?: string;
}) {
  const scale = useState(() => new Animated.Value(1))[0];
  const { outer, inner } = splitLayout(style);
  const to = (value: number) => Animated.spring(scale, { toValue: value, useNativeDriver: true, speed: 40, bounciness: 6 }).start();
  return (
    <Pressable
      accessibilityRole={role}
      accessibilityLabel={label}
      accessibilityHint={hint}
      aria-disabled={disabled}
      aria-expanded={expanded}
      aria-selected={role === 'checkbox' || role === 'switch' ? undefined : selected}
      aria-checked={role === 'checkbox' || role === 'switch' ? !!selected : undefined}
      disabled={disabled}
      onPressIn={() => to(0.96)}
      onPressOut={() => to(1)}
      onPress={() => { haptic.tap(); onPress?.(); }}
      onLongPress={onLongPress ? () => { haptic.pick(); onLongPress(); } : undefined}
      delayLongPress={350}
      style={outer}>
      <Animated.View style={[inner, { transform: [{ scale }], opacity: disabled ? 0.5 : 1 }]}>{children}</Animated.View>
    </Pressable>
  );
}

const OUTER_KEYS = new Set(['flex', 'flexGrow', 'flexShrink', 'flexBasis', 'alignSelf', 'position', 'left', 'right', 'top', 'bottom', 'zIndex',
  'margin', 'marginTop', 'marginBottom', 'marginLeft', 'marginRight', 'marginHorizontal', 'marginVertical']);

/** Placement styles go on the touch target; looks go on the part that shrinks. */
function splitLayout(style: StyleProp<ViewStyle>) {
  const flat = (StyleSheet.flatten(style) ?? {}) as Record<string, unknown>;
  const outer: Record<string, unknown> = {};
  const inner: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(flat)) (OUTER_KEYS.has(key) ? outer : inner)[key] = value;
  if (outer.position === 'absolute') {
    // The touch target takes the box; the inner view fills it.
    if (inner.width !== undefined) outer.width = inner.width;
    if (inner.height !== undefined) outer.height = inner.height;
  }
  // The browser's focus ring follows the target's corners.
  if (inner.borderRadius !== undefined) outer.borderRadius = inner.borderRadius;
  if (Platform.OS === 'web') outer.outlineColor = palette.text;
  if (outer.flex !== undefined || outer.flexGrow !== undefined) inner.flexGrow = 1;
  return { outer: outer as ViewStyle, inner: inner as ViewStyle };
}

export function Button({ label, onPress, kind = 'primary', disabled, busy, style, height = 58 }: {
  label: string;
  onPress: () => void;
  kind?: 'primary' | 'soft' | 'surface' | 'danger';
  disabled?: boolean;
  busy?: boolean;
  style?: StyleProp<ViewStyle>;
  height?: number;
}) {
  const background = { primary: palette.text, soft: palette.background, surface: palette.surface, danger: palette.danger }[kind];
  const color = kind === 'primary' || kind === 'danger' ? palette.white : palette.text;
  return (
    <Tap onPress={onPress} disabled={disabled || busy} label={label}
      style={[styles.button, { height, borderRadius: height / 2, backgroundColor: background }, kind === 'surface' && shadow.float, style]}>
      {busy ? <ActivityIndicator color={color} /> : <Text numberOfLines={1} adjustsFontSizeToFit style={[type.strong, { color, fontSize: height >= 56 ? 18 : 16 }]}>{label}</Text>}
    </Tap>
  );
}

export function RoundButton({ onPress, label, children, size = 52, dark }: {
  onPress: () => void;
  label: string;
  children: ReactNode;
  size?: number;
  dark?: boolean;
}) {
  return (
    <Tap onPress={onPress} label={label}
      style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: dark ? palette.text : palette.surface, alignItems: 'center', justifyContent: 'center' }}>
      {children}
    </Tap>
  );
}

export function Toggle({ value, onChange, label }: { value: boolean; onChange: (next: boolean) => void; label: string }) {
  const x = useState(() => new Animated.Value(value ? 1 : 0))[0];
  useEffect(() => {
    Animated.spring(x, { toValue: value ? 1 : 0, useNativeDriver: false, speed: 30, bounciness: 8 }).start();
  }, [value, x]);
  return (
    <Tap role="switch" selected={value} label={label} onPress={() => onChange(!value)} style={{ width: 56, height: 44, justifyContent: 'center' }}>
      <Animated.View style={[styles.track, { backgroundColor: x.interpolate({ inputRange: [0, 1], outputRange: [palette.switchOff, palette.text] }) }]}>
        <Animated.View style={[styles.knob, { transform: [{ translateX: x.interpolate({ inputRange: [0, 1], outputRange: [0, 22] }) }] }]} />
      </Animated.View>
    </Tap>
  );
}

export function Notice({ text, tone = 'muted', style }: { text: string; tone?: 'muted' | 'danger'; style?: StyleProp<TextStyle> }) {
  return (
    <Text accessibilityLiveRegion={tone === 'danger' ? 'assertive' : 'none'}
      style={[type.small, { color: tone === 'danger' ? palette.danger : palette.textMuted, marginTop: space.sm }, tone === 'danger' && { fontWeight: '600' }, style]}>
      {text}
    </Text>
  );
}

/**
 * A bottom sheet: slides up over a dimmed screen, drag it down or tap
 * outside to close. Used for actions on a to-do or event, and settings.
 */
export function Sheet({ visible, onClose, title, children }: { visible: boolean; onClose: () => void; title?: string; children: ReactNode }) {
  const insets = useSafeAreaInsets();
  const { wide } = useLayout();
  const [mounted, setMounted] = useState(visible);
  const y = useState(() => new Animated.Value(600))[0];
  const fade = useState(() => new Animated.Value(0))[0];
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; }, [onClose]);

  if (visible && !mounted) setMounted(true);

  useEffect(() => {
    if (visible) {
      y.setValue(600);
      Animated.parallel([
        Animated.spring(y, { toValue: 0, useNativeDriver: true, speed: 18, bounciness: 4 }),
        Animated.timing(fade, { toValue: 1, duration: 200, useNativeDriver: true }),
      ]).start();
    } else {
      Animated.parallel([
        Animated.timing(y, { toValue: 600, duration: 200, useNativeDriver: true }),
        Animated.timing(fade, { toValue: 0, duration: 200, useNativeDriver: true }),
      ]).start(() => setMounted(false));
    }
  }, [visible, y, fade]);

  const dragFrom = useRef<number | null>(null);
  const drag = {
    onTouchStart: (e: GestureResponderEvent) => { dragFrom.current = e.nativeEvent.pageY; },
    onTouchMove: (e: GestureResponderEvent) => {
      if (dragFrom.current === null) return;
      const dy = e.nativeEvent.pageY - dragFrom.current;
      if (dy > 6) y.setValue(dy);
    },
    onTouchEnd: (e: GestureResponderEvent) => {
      if (dragFrom.current === null) return;
      const dy = e.nativeEvent.pageY - dragFrom.current;
      dragFrom.current = null;
      if (dy > 110) close.current();
      else if (dy > 6) Animated.spring(y, { toValue: 0, useNativeDriver: true, speed: 20, bounciness: 4 }).start();
    },
  };

  if (!mounted) return null;
  return (
    <Modal transparent visible animationType="none" onRequestClose={onClose} statusBarTranslucent>
      <Animated.View style={[StyleSheet.absoluteFill, { backgroundColor: 'rgba(47,71,51,0.28)', opacity: fade }]}>
        <Pressable accessibilityLabel="Close" style={{ flex: 1 }} onPress={onClose} />
      </Animated.View>
      {wide ? (
        // Wide screens: a panel slides in from the right instead (VectorLab surfaces).
        <Animated.View accessibilityViewIsModal style={[styles.panel, {
          transform: [{ translateX: y.interpolate({ inputRange: [0, 600], outputRange: [0, 480] }) }],
        }]}>
          <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: space.md }}>
            <Text accessibilityRole="header" style={[type.heading, { color: palette.text, fontSize: 22, flex: 1 }]}>{title}</Text>
            <Tap label="Close" onPress={onClose} style={styles.close}><Text style={{ fontSize: 22, color: palette.text }}>{'\u00D7'}</Text></Tap>
          </View>
          <ScrollView>{children}</ScrollView>
        </Animated.View>
      ) : (
      <Animated.View {...drag}
        style={[styles.sheet, { paddingBottom: insets.bottom + space.lg, transform: [{ translateY: y }] }]}>
        <View style={styles.grabber} />
        {title ? <Text accessibilityRole="header" style={[type.heading, { color: palette.text, fontSize: 22, marginBottom: space.md }]}>{title}</Text> : null}
        {children}
      </Animated.View>
      )}
    </Modal>
  );
}

/** A labeled text field: the label always shows above (VectorLab labels). */
export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string | null; children: ReactNode }) {
  return (
    <View style={{ gap: 6 }}>
      <Text style={[type.small, { color: palette.text, fontWeight: '600' }]}>{label}</Text>
      {children}
      {error ? <Notice tone="danger" text={error} style={{ marginTop: 0 }} /> : hint ? <Text style={[type.caption, { color: palette.textMuted }]}>{hint}</Text> : null}
    </View>
  );
}

export const inputStyle: TextStyle = {
  height: 54, borderRadius: 18, paddingHorizontal: 18, backgroundColor: palette.background, color: palette.text, fontSize: 17,
};

/** A pill to pick one of a few values. Selected is dark green. */
export function Chip({ label, selected, onPress, a11y }: { label: string; selected?: boolean; onPress: () => void; a11y?: string }) {
  return (
    <Tap role="checkbox" selected={selected} label={a11y ?? label} onPress={onPress}
      style={[styles.chip, { backgroundColor: selected ? palette.text : palette.background }]}>
      <Text style={[type.strong, { fontSize: 16, color: selected ? palette.white : palette.text }]}>{label}</Text>
    </Tap>
  );
}

export function SheetRow({ label, detail, onPress, tone = 'normal', icon }: {
  label: string;
  detail?: string;
  onPress: () => void;
  tone?: 'normal' | 'danger';
  icon?: ReactNode;
}) {
  return (
    <Tap onPress={onPress} label={label} style={styles.sheetRow}>
      {icon ? <View style={styles.iconTile}>{icon}</View> : null}
      <View style={{ flex: 1 }}>
        <Text style={[type.strong, { color: tone === 'danger' ? palette.danger : palette.text, fontSize: 18 }]}>{label}</Text>
        {detail ? <Text style={[type.small, { color: palette.textMuted }]}>{detail}</Text> : null}
      </View>
    </Tap>
  );
}

/** "Are you sure?" only for deletes and sign-out; the button names what happens. */
export function Confirm({ visible, title, body, confirmLabel, cancelLabel = 'Keep it', tone = 'danger', onConfirm, onCancel }: {
  visible: boolean;
  title: string;
  body?: string;
  confirmLabel: string;
  cancelLabel?: string;
  tone?: 'danger' | 'primary';
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Modal transparent visible={visible} animationType="fade" onRequestClose={onCancel} statusBarTranslucent>
      <View style={styles.dialogBackdrop}>
        <View accessibilityViewIsModal style={styles.dialog}>
          <Text accessibilityRole="header" style={[type.heading, { color: palette.text, fontSize: 22, textAlign: 'center' }]}>{title}</Text>
          {body ? <Text style={[type.body, { color: palette.textMuted, textAlign: 'center', marginTop: space.sm }]}>{body}</Text> : null}
          <View style={{ gap: space.sm, marginTop: space.xl }}>
            <Button label={confirmLabel} kind={tone} height={52} onPress={onConfirm} />
            <Button label={cancelLabel} kind="soft" height={52} onPress={onCancel} />
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  content: { paddingHorizontal: space.xl, paddingTop: space.lg, paddingBottom: TAB_BAR_SPACE + 40, gap: 18 },
  wideContent: { width: '100%', maxWidth: VP.page, alignSelf: 'center', paddingHorizontal: 40, paddingTop: 32, paddingBottom: 56 },
  panel: { position: 'absolute', top: 0, right: 0, bottom: 0, width: 440, backgroundColor: palette.surface, padding: 24, ...shadow.float },
  chip: { minHeight: 44, paddingHorizontal: 18, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  close: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center', backgroundColor: palette.background },
  header: { flexDirection: 'row', alignItems: 'center', minHeight: 52, gap: space.md },
  card: { borderRadius: radius.card, padding: space.lg },
  button: { alignItems: 'center', justifyContent: 'center', paddingHorizontal: 18 },
  track: { width: 56, height: 34, borderRadius: 17, padding: 3 },
  knob: { width: 28, height: 28, borderRadius: 14, backgroundColor: '#FFFFFF' },
  sheet: {
    position: 'absolute', left: 0, right: 0, bottom: 0,
    backgroundColor: palette.surface, borderTopLeftRadius: 32, borderTopRightRadius: 32,
    paddingHorizontal: space.xl, paddingTop: space.sm, ...shadow.float,
  },
  grabber: { alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: palette.line, marginBottom: space.md },
  sheetRow: { minHeight: 60, flexDirection: 'row', alignItems: 'center', gap: 14 },
  iconTile: { width: 42, height: 42, borderRadius: 14, backgroundColor: palette.limeSoft, alignItems: 'center', justifyContent: 'center' },
  dialogBackdrop: { flex: 1, backgroundColor: 'rgba(47,71,51,0.35)', alignItems: 'center', justifyContent: 'center', padding: 28 },
  dialog: { width: '100%', maxWidth: 360, backgroundColor: palette.surface, borderRadius: 32, padding: 24 },
});
