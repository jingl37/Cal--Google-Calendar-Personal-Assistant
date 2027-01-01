import { Image } from 'expo-image';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { Animated, StyleSheet } from 'react-native';

import { DAYS } from '@/components/nico/days';
import { palette } from '@/lib/theme';
import { useToday } from '@/lib/today';

/** As wide as the splash image in app.config.ts, so only the number changes. */
const SIZE = 160;
/** Long enough to read the date. */
const SHOW_MS = 700;

/**
 * The opening screen with today's Nico. Phones only allow one fixed splash
 * picture, so that one has a heart on the page and this takes over from it.
 */
export function Opening({ ready }: { ready: boolean }) {
  const today = useToday();
  const [shown, setShown] = useState(false);
  const [done, setDone] = useState(false);
  const [opacity] = useState(() => new Animated.Value(1));

  useEffect(() => {
    if (!shown || !ready) return;
    const fade = Animated.timing(opacity, { toValue: 0, duration: 220, delay: SHOW_MS, useNativeDriver: true });
    fade.start(({ finished }) => { if (finished) setDone(true); });
    return () => fade.stop();
  }, [shown, ready, opacity]);

  const show = () => {
    SplashScreen.hideAsync();
    setShown(true);
  };

  if (done) return null;
  return (
    <Animated.View pointerEvents="none" accessible={false} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
      style={[StyleSheet.absoluteFill, styles.screen, { opacity }]}>
      <Image source={DAYS[today.getDate() - 1]} style={{ width: SIZE, height: SIZE }} contentFit="contain" transition={0}
        onLoad={show} onError={show} />
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  screen: { alignItems: 'center', justifyContent: 'center', backgroundColor: palette.background },
});
