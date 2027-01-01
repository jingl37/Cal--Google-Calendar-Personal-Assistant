import { Image } from 'expo-image';
import { useEffect, useRef } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, { useAnimatedStyle, useFrameCallback, useSharedValue } from 'react-native-reanimated';

import { Tap } from '@/components/ui';
import { palette } from '@/lib/theme';
import { useToday } from '@/lib/today';

import { BAR_COLS, BAR_CROP, BAR_FEET, BAR_PLACES, BAR_ROWS } from './bar-dance';
import { brain } from './brain';
import { PageNumber } from './dado';
import { PLACES, type Place } from './page-number';

const SHEET = require('../../../assets/dado/blank/bar-sit.webp');
const SCALE = 0.28;
const [CX, CY, CW, CH] = BAR_CROP;
const W = CW * SCALE;
const H = (BAR_FEET - CY) * SCALE;
/** How far Dado is pushed down behind the bar, in points. */
const GONE = 86;
/** Sitting, the feet hang this far over the bar's edge. */
const OVER = 12;
/** Standing on the bar, the feet come this far over its edge. */
const LIP = 4;
const FRAME_MS = 33;
const LOOP = 48;
const LOOKS = 48;
const SIT_DOWN = 63;
const SIT_DOWN_FRAMES = 9;

// Dado comes in with a few hops along the bar. Each is one sway, facing right.
const HOPS = 3;
const HOP_FROM = 12;
const HOP_FRAMES = 12;
const LEAP = 9;

// What Dado is up to. A dance can start with the hops to its spot on the right.
const HIDE = 1;
const DANCE = 2;
const SITTING = 3;
const SHAKE = 4;
type Order = { kind: number; from: number; frames: number; hops?: number };
const HIDING: Order = { kind: HIDE, from: 0, frames: 0 };
const SHAKING: Order = { kind: SHAKE, from: 0, frames: 0 };
const SWAY: Order = { kind: DANCE, from: 0, frames: 24 };
const SPIN: Order = { kind: DANCE, from: 24, frames: 24 };
const DANCE_ONCE: Order = { kind: DANCE, from: 0, frames: LOOP };
const ARRIVE: Order = { kind: DANCE, from: 0, frames: LOOP, hops: HOPS };

/**
 * Dado on the phone's tab bar: pops up from behind it, hops along to the
 * right, dances, then sits on its edge and dances again now and then. Tap to talk. `away` is for Home,
 * where Dado is out on the page.
 */
export function BarDado({ tab, away, reacting, bottom, onPress }: {
  tab: string; away: boolean; reacting: boolean; /** The top edge of the bar, from the bottom of the screen. */ bottom: number; onPress: () => void;
}) {
  const { width } = useWindowDimensions();
  // As far right as the bar's top is still flat under Dado.
  const center = width - 72;
  const start = Math.round(width * 0.36) - center;
  const today = useToday();

  const order = useSharedValue<Order | null>(null);
  const doing = useSharedValue<Order>(HIDING);
  const since = useSharedValue(0);
  const next = useSharedValue(0);
  const down = useSharedValue(GONE);
  const speed = useSharedValue(0);
  const seated = useSharedValue(1);
  const along = useSharedValue(0);
  const leap = useSharedValue(0);
  const frame = useSharedValue(LOOKS + 2);
  const squash = useSharedValue(0);
  const hop = useSharedValue(0);
  const look = useSharedValue(0);
  const wander = useSharedValue({ to: 0, at: 0, blink: 0 });
  const place = useSharedValue<Place>(PLACES.gaze[22]);
  const noNumber = useSharedValue(false);
  // Set from the brain: asleep in quiet moods, and where a finger last touched.
  const asleep = useSharedValue(false);
  const touch = useSharedValue<number | null>(null);
  const still = useSharedValue(false);

  useEffect(() => {
    if (away) order.set(HIDING);
    else if (doing.get().kind === HIDE) order.set(ARRIVE);
    else if (!doing.get().hops) order.set(SWAY);
  }, [away, tab, order, doing]);
  useEffect(() => {
    if (reacting && !away) order.set(SPIN);
  }, [reacting, away, order]);

  const last = useRef<string | null>(null);
  useEffect(() => {
    const id = setInterval(() => {
      still.value = brain.still;
      const act = brain.act;
      asleep.value = act === 'sleep' || act === 'drowsy' || (!act && brain.screenMood === 'sleep');
      touch.value = brain.point && Date.now() - brain.pointAt < 2500 ? Math.max(-1, Math.min(1, (brain.point.x - center) / 130)) : null;
      if (act === last.current) return;
      last.current = act;
      if (away || reacting) return;
      if (act === 'nope') order.set(SHAKING);
      else if (act === 'happy' || act === 'ready' || act === 'newday') order.set(DANCE_ONCE);
    }, 120);
    return () => clearInterval(id);
  }, [away, reacting, center, order, asleep, touch, still]);

  useFrameCallback((info) => {
    const now = info.timestamp;
    const dt = Math.min(32, info.timeSincePreviousFrame ?? 16) / 1000;
    const asked = order.get();
    if (asked) {
      doing.set(asked);
      order.set(null);
      since.value = now;
      if (asked.hops) along.value = start;
    }
    const t = now - since.value;
    let { kind } = doing.get();
    const { from, frames } = doing.get();
    if (still.value && kind !== HIDE) kind = SITTING;
    if (kind === HIDE && down.value >= GONE) return;

    let show = -1;
    let hopping = false;
    leap.value = 0;
    const to = kind === HIDE ? GONE : 0;
    if (kind === DANCE) {
      // The dance starts once Dado is up on the bar.
      const exact = Math.max(0, (t - 200) / FRAME_MS);
      const n = Math.floor(exact) - (doing.get().hops ?? 0) * HOP_FRAMES;
      if (n < 0) {
        const done = exact / HOP_FRAMES;
        const part = Math.max(0, Math.min(1, ((done % 1) - 0.12) / 0.76));
        along.value = start * (1 - (Math.floor(done) + part) / HOPS);
        leap.value = Math.sin(Math.PI * part) * LEAP;
        hopping = true;
        show = HOP_FROM + (Math.floor(exact) % HOP_FRAMES);
      } else if (n < frames) {
        show = from + (n % LOOP);
      } else if (n < frames + SIT_DOWN_FRAMES) {
        show = SIT_DOWN + n - frames;
      } else {
        doing.set({ kind: SITTING, from: 0, frames: 0 });
        next.value = now + 9000 + Math.random() * 7000;
      }
    } else if (kind === SHAKE) {
      look.value = Math.sin(t / 55);
      if (t > 620) doing.set({ kind: SITTING, from: 0, frames: 0 });
      next.value = now + 9000;
    } else if (kind === SITTING && !asleep.value && !still.value && now > next.value) {
      order.set(DANCE_ONCE);
    }

    if (show < 0) {
      // Sitting: glance around, follow a finger, blink.
      const w = wander.value;
      if (now > w.at) wander.value = { to: [0, -1, 1, 0, 0.5, -0.5][Math.floor(Math.random() * 6)], at: now + 1800 + Math.random() * 2600, blink: Math.random() < 0.7 ? now : w.blink };
      if (still.value) look.value = 0;
      else if (kind !== SHAKE) look.value += ((asleep.value ? 0 : touch.value ?? wander.value.to) - look.value) * Math.min(1, dt * 9);
      const b = now - wander.value.blink;
      const lid = asleep.value ? 2 : still.value || b > 190 ? 0 : b > 55 && b < 135 ? 2 : 1;
      show = LOOKS + lid * 5 + Math.round(look.value * 2) + 2;
    }
    if (show !== frame.value) {
      frame.value = show;
      const at = BAR_PLACES[show];
      noNumber.value = !at;
      if (at) place.value = at;
    }

    // Cut short, Dado slides the rest of the way.
    if (!hopping && kind !== HIDE) along.value = still.value ? 0 : along.value * Math.max(0, 1 - dt * 9);
    const seat = show >= SIT_DOWN ? (show - SIT_DOWN + 1) / SIT_DOWN_FRAMES : show >= LOOKS ? 1 : 0;
    seated.value = seat;

    // Height off the bar, and a little squash when the feet land.
    const beat = (show % 12) / 12;
    hop.value = show < 24 ? Math.sin(Math.PI * beat) * 0.5 : show < 42 ? Math.sin((Math.PI * (show - 24)) / 18) : 0;
    const land = show < 24 ? Math.pow(Math.abs(Math.cos(Math.PI * beat)), 5) : show < 42 ? Math.max(0, 1 - (show - 24) / 3) : show < LOOP ? 1.4 - (show - 42) * 0.25 : 0;
    const squashTo = show < LOOP ? land * 0.085 : still.value ? 0 : Math.sin(now / 620) * 0.012;
    squash.value += (squashTo - squash.value) * Math.min(1, dt * 26);

    if (still.value) {
      down.value = to;
      speed.value = 0;
    } else {
      // A spring, so Dado pops up with a bounce.
      speed.value += ((to - down.value) * 380 - speed.value * (kind === HIDE ? 34 : 21)) * dt;
      down.value = Math.min(GONE, down.value + speed.value * dt);
      if (down.value >= GONE) speed.value = 0;
    }
  });

  // Hidden, Dado is cut off at the bar's top edge. Up on the bar, the feet may come over it.
  const clip = useAnimatedStyle(() => ({
    transform: [{ translateX: along.value }, { translateY: OVER * Math.max(0, Math.min(1, 1 - down.value / 9)) }],
  }));
  const body = useAnimatedStyle(() => {
    const up = Math.max(0, Math.min(1, 1 - down.value / 9));
    return {
      transform: [
        { translateY: down.value - leap.value - up * (OVER - LIP + 2 * seated.value) },
        { scaleX: 1 + squash.value * 0.7 }, { scaleY: 1 - squash.value },
      ],
    };
  });
  const sheet = useAnimatedStyle(() => ({
    transform: [{ translateX: -(frame.value % BAR_COLS) * W }, { translateY: -Math.floor(frame.value / BAR_COLS) * CH * SCALE }],
  }));
  const shade = useAnimatedStyle(() => ({
    opacity: Math.max(0, Math.min(1, 1 - down.value / 9)) * (0.2 - hop.value * 0.13),
    transform: [{ translateX: along.value }, { translateY: -4 * seated.value }, { scaleX: 3.5 - hop.value * 1.2 }, { scaleY: 0.45 }],
  }));

  const spot = useAnimatedStyle(() => ({ transform: [{ translateX: along.value }] }));

  return (
    <>
      <Animated.View pointerEvents="none" style={[styles.shade, { left: center - 8, bottom: bottom - 13 }, shade]} />
      <Animated.View pointerEvents="none" accessible={false} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
        style={[styles.clip, { left: center - W / 2, bottom }, clip]}>
        <Animated.View style={[styles.body, body]}>
          <View style={{ width: W, height: CH * SCALE, overflow: 'hidden' }}>
            <Animated.View style={[{ width: W * BAR_COLS, height: CH * SCALE * BAR_ROWS }, sheet]}>
              <Image source={SHEET} style={{ width: W * BAR_COLS, height: CH * SCALE * BAR_ROWS }} contentFit="fill" cachePolicy="memory" transition={0} />
            </Animated.View>
          </View>
          <PageNumber day={today.getDate()} place={place} old={noNumber} scale={SCALE} ox={CX} oy={CY} />
        </Animated.View>
      </Animated.View>
      {away ? null : (
        <Animated.View style={[styles.touch, { left: center - 36, bottom }, spot]}>
          <Tap onPress={onPress} label="Talk to Dado" hint="Opens the chat" style={styles.tap}>{null}</Tap>
        </Animated.View>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  clip: { position: 'absolute', width: W, height: H, overflow: 'hidden' },
  body: { width: W, height: H, transformOrigin: '50% 100%' },
  // A circle, flattened into the shadow under the feet.
  shade: { position: 'absolute', width: 16, height: 16, borderRadius: 8, backgroundColor: palette.text },
  touch: { position: 'absolute' },
  tap: { width: 72, height: 78, borderRadius: 24 },
});
