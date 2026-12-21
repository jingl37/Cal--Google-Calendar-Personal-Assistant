import { useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon } from '@/components/icons';
import { palette, shadow, type } from '@/lib/theme';
import type { VoiceState } from '@/lib/voice';

/** The mic button: hold it while you talk, let go to send. */
export function HoldToTalkButton({ state, onStart, onStop, size = 60 }: {
  state: VoiceState; onStart: () => void; onStop: () => void; size?: number;
}) {
  const scale = useState(() => new Animated.Value(1))[0];
  const listening = state === 'listening';
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={listening ? 'Listening. Let go to send.' : 'Hold to talk to Dado'}
      accessibilityHint="Press and hold while you speak"
      onPressIn={() => { Animated.spring(scale, { toValue: 1.12, useNativeDriver: true, speed: 30 }).start(); onStart(); }}
      onPressOut={() => { Animated.spring(scale, { toValue: 1, useNativeDriver: true, speed: 30 }).start(); onStop(); }}
      style={{ width: size, height: size }}>
      <Animated.View style={[styles.button, {
        width: size, height: size, borderRadius: size / 2, transform: [{ scale }],
        backgroundColor: listening ? palette.lime : state === 'thinking' ? palette.limeSoft : palette.text,
      }]}>
        <Icon name="mic" size={26} color={listening || state === 'thinking' ? palette.text : palette.white} weight={2.4} />
      </Animated.View>
    </Pressable>
  );
}

/** What Dado is hearing while you hold, shown just above the composer. */
export function ListeningPill({ state, heard }: { state: VoiceState; heard: string }) {
  if (state === 'idle') return null;
  return (
    <View accessibilityLiveRegion="polite" style={styles.pill}>
      <View style={styles.dot} />
      <Text style={[type.strong, { color: palette.text, flex: 1 }]} numberOfLines={2}>
        {state === 'thinking' ? 'Got it, one sec\u2026' : heard || 'Listening\u2026 let go to send'}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  button: { alignItems: 'center', justifyContent: 'center' },
  pill: {
    marginHorizontal: 16, marginBottom: 8, minHeight: 52, borderRadius: 26, paddingHorizontal: 18,
    backgroundColor: palette.surface, flexDirection: 'row', alignItems: 'center', gap: 10, ...shadow.card,
  },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: palette.limeDeep },
});
