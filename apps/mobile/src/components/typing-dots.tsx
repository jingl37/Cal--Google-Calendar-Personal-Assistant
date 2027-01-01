import { useEffect, useState } from 'react';
import { Animated, Platform, StyleSheet, View } from 'react-native';

import { brain } from '@/components/dado/brain';
import { palette } from '@/lib/theme';

const HOP = 260;
const DOTS = [0, 1, 2];

/** Three dots that jump one after another while Dado thinks. */
export function TypingDots() {
  const [dots] = useState(() => DOTS.map(() => new Animated.Value(0)));
  useEffect(() => {
    if (brain.still) return;
    const to = (dot: Animated.Value, toValue: number) => Animated.timing(dot, { toValue, duration: HOP / 2, useNativeDriver: Platform.OS !== 'web' });
    const loop = Animated.loop(Animated.sequence([...dots.flatMap((dot) => [to(dot, -7), to(dot, 0)]), Animated.delay(HOP)]));
    loop.start();
    return () => loop.stop();
  }, [dots]);
  return (
    <View accessible role="status" accessibilityLabel="Dado is thinking" accessibilityLiveRegion="polite" style={styles.row}>
      {dots.map((y, i) => <Animated.View key={i} style={[styles.dot, { transform: [{ translateY: y }] }]} />)}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', alignItems: 'center', gap: 6, height: 24 },
  dot: { width: 9, height: 9, borderRadius: 5, backgroundColor: palette.text },
});
