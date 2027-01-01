import { Image } from 'expo-image';
import { useEffect, useRef, useState } from 'react';
import { Platform, View, type ViewInstance, type ViewStyle } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, type SharedValue } from 'react-native-reanimated';
import Svg, { Path } from 'react-native-svg';

import { brain, POSES, type Pose } from './brain';
import { DIGIT_HEIGHT, DIGITS, PLACES, type Place } from './page-number';

// Each sheet keeps the part of a 480 px render cell that Dado covers in it
// (crop = [x, y, w, h] on that 480 px grid, whatever the file's resolution).
type Sheet = { source: number; cols: number; rows: number; crop: readonly [number, number, number, number] };
const CELL = 480;
const OLD_CROP = [12, 50, 428, 384] as const;

// Small sheets: enough for the corner button and the chat header.
const SMALL = {
  gaze: { source: require('../../../assets/dado/gaze.webp'), cols: 9, rows: 7, crop: OLD_CROP },
  expr: [{ source: require('../../../assets/dado/expr.webp'), cols: 8, rows: 8, crop: OLD_CROP }],
  react: { source: require('../../../assets/dado/react.webp'), cols: 6, rows: 4, crop: OLD_CROP },
};
// Sharp sheets, rendered at 960 px (see cube/hd.py), for a big Dado. Each
// expression is its own file so only the one on screen is decoded.
const HD_EXPR = [8, 50, 432, 384] as const;
const HD = {
  gaze: { source: require('../../../assets/dado/hd/gaze.webp'), cols: 9, rows: 7, crop: [8, 114, 394, 312] as const },
  expr: [
    require('../../../assets/dado/hd/expr-0.webp'), require('../../../assets/dado/hd/expr-1.webp'),
    require('../../../assets/dado/hd/expr-2.webp'), require('../../../assets/dado/hd/expr-3.webp'),
    require('../../../assets/dado/hd/expr-4.webp'), require('../../../assets/dado/hd/expr-5.webp'),
    require('../../../assets/dado/hd/expr-6.webp'), require('../../../assets/dado/hd/expr-7.webp'),
  ].map((source) => ({ source, cols: 8, rows: 1, crop: HD_EXPR })),
  react: { source: require('../../../assets/dado/hd/react.webp'), cols: 6, rows: 4, crop: [10, 100, 420, 328] as const },
};
/** From this size up the small sheets would be stretched and look soft. */
const HD_FROM = 120;
const TICK_MS = 40;
const REACT_MS = 1600;
const INK = '#3F5344';
// The same 4x4 matrix has another name in the browser.
const WEB = Platform.OS === 'web';
const NUMBER = { width: 90, height: 60, gap: 5 };
/** In the "new day" pose, the page that flips away first still shows yesterday. */
const NEW_DAY = { row: POSES.newday[0], flipped: 4 };

/**
 * Dado, the yellow calendar cube. `size` matches the design's box (Home uses
 * 350, the corner button 64). `mood` is its resting pose; reactions played
 * on the brain take over for a moment. `reacting` plays the page-flip peek
 * used when you tap Dado to talk.
 */
export function Dado({ size, mood = null, reacting = false, style }: {
  size: number;
  /** A pose, or 'screen' to follow whatever the visible screen asks for. */
  mood?: Pose | null | 'screen';
  reacting?: boolean;
  style?: ViewStyle;
}) {
  const hd = size >= HD_FROM;
  const set = hd ? HD : SMALL;
  const scale = (size * 4) / 3 / CELL;
  // The box every layer sits in: the expression crop, which is the largest.
  const [ox, oy, ow, oh] = set.expr[0].crop;
  const left = -size / 6 + ox * scale;
  const top = -size / 6 + oy * scale;
  const frame = (s: Sheet) => ({
    left: (s.crop[0] - ox) * scale, top: (s.crop[1] - oy) * scale, w: s.crop[2] * scale, h: s.crop[3] * scale,
  });
  const fg = frame(set.gaze);
  const fe = frame(set.expr[0]);
  const fr = frame(set.react);

  // With the sharp sheets, the expression on screen is one file: which one is
  // loaded, and which one Dado has asked for.
  const [exprFile, setExprFile] = useState(0);
  const exprReady = useRef(hd ? -1 : 0);
  const exprWanted = useRef(0);
  const exprAt = (row: number) => {
    if (!hd) return true;
    if (exprReady.current === row) return true;
    if (exprWanted.current !== row) { exprWanted.current = row; setExprFile(row); }
    return false;
  };

  const gaze = useSharedValue({ x: 4, y: 2 });
  const expr = useSharedValue({ x: 0, y: 0 });
  const react = useSharedValue({ x: 0, y: 0 });
  const layer = useSharedValue<'gaze' | 'expr' | 'react'>('gaze');
  const breathe = useSharedValue(1);

  // The number on the page: today's date, placed on each frame as it shows.
  const today = useToday();
  const place = useSharedValue<Place>(PLACES.gaze[22]);
  const old = useSharedValue(false);

  const view = useRef<ViewInstance>(null);
  const rect = useRef({ x: 0, y: 0, width: size, height: size });
  const moodRef = useRef(mood);
  useEffect(() => { moodRef.current = mood; }, [mood]);

  // Keep the window position fresh so the eyes aim at the right place.
  useEffect(() => {
    const measure = () => view.current?.measureInWindow((x, y, width, height) => {
      if (width) rect.current = { x, y, width, height };
    });
    measure();
    const id = setInterval(measure, 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (!reacting) return;
    const started = Date.now();
    layer.value = 'react';
    old.value = false;
    const id = setInterval(() => {
      const f = Math.min(23, Math.floor(((Date.now() - started) / (brain.still ? 1 : REACT_MS)) * 24));
      react.value = { x: f % 6, y: Math.floor(f / 6) };
      place.value = PLACES.react[f];
      if (f >= 23) clearInterval(id);
    }, TICK_MS);
    return () => {
      clearInterval(id);
      layer.value = 'gaze';
      place.value = PLACES.gaze[gaze.value.y * 9 + gaze.value.x];
    };
  }, [reacting, layer, react, gaze, place, old]);

  useEffect(() => {
    const b = { row: -1, f: 0, x: 0, y: 0, tx: 0, ty: 0, blink: 60, n: 0, step: 0, key: '' };
    const id = setInterval(() => {
      if (reacting) return;
      b.n += 1;
      const name = brain.act ?? (moodRef.current === 'screen' ? brain.screenMood : moodRef.current);
      const pose = name && name !== 'drowsy' ? POSES[name] : null;
      const drowsy = name === 'drowsy';

      if (brain.still) {
        b.row = pose && exprAt(pose[0]) ? pose[0] : -1;
        b.f = pose ? (name === 'nope' ? 0 : Math.max(0, pose[1])) : 0;
      } else if (b.row >= 0 && (!pose || pose[0] !== b.row)) {
        // Leave a pose by playing it backwards (run and nope just cut).
        if (b.row === 4 || b.row === 7) b.row = -1;
        else if (--b.f < 0) b.row = -1;
      } else if (pose && b.row < 0) {
        // Wait on the gaze pose until this expression's file is ready.
        if (exprAt(pose[0])) { b.row = pose[0]; b.f = 0; b.step = 0; }
      } else if (pose) {
        if (pose[1] === -2) {
          // Up and down and up again, for as long as something loads.
          if (b.n % 3) b.step += 1;
          b.f = 7 - Math.abs(7 - (b.step % 14));
        } else if (pose[1] < 0) { if (b.n % 2) b.f = (b.f + 1) % 8; }
        else if (b.f !== pose[1]) b.f += b.f < pose[1] ? 1 : -1;
        else if (name === 'nope') brain.rest();
      }

      // Where to look: the field being typed in, the last touch, or a glance around.
      const r = rect.current;
      const clamp = (v: number) => Math.max(-1, Math.min(1, v));
      if (brain.field === 'think') {
        b.tx = 0.6; b.ty = 1;
      } else if (brain.point && Date.now() - brain.pointAt < 2800) {
        b.tx = clamp((brain.point.x - r.x - r.width * 0.58) / 170);
        b.ty = clamp((r.y + r.height * 0.6 - brain.point.y) / 170);
      } else if (!brain.field && b.n % 45 === 0 && !brain.still) {
        b.tx = [0, -0.6, 0.7, 0, 0.4][Math.floor(Math.random() * 5)];
        b.ty = [0, 0, 0.5, -0.3][Math.floor(Math.random() * 4)];
      }
      b.x += (b.tx - b.x) * 0.34;
      b.y += (b.ty - b.y) * 0.34;

      if (!brain.still) b.blink -= 1;
      if (b.blink < -5) b.blink = drowsy ? 30 : 50 + Math.random() * 70;
      const lid = b.blink < 0 ? (b.blink < -1 && b.blink > -5 ? 6 : 5) : drowsy ? 5 : 0;
      const col = Math.round(b.x * 4) + 4;
      const row = lid || 2 - Math.round(b.y * 2);

      breathe.value = name === 'sleep' && !brain.still ? 1 + 0.018 * Math.sin(b.n / 14) : 1;
      const key = b.row >= 0 ? `e${b.row}-${b.f}` : `g${col}-${row}`;
      if (key === b.key) return;
      b.key = key;
      if (b.row >= 0) {
        expr.value = { x: b.f, y: hd ? 0 : b.row };
        layer.value = 'expr';
        place.value = PLACES.expr[b.row * 8 + b.f];
        old.value = b.row === NEW_DAY.row && b.f < NEW_DAY.flipped;
      } else {
        gaze.value = { x: col, y: row };
        layer.value = 'gaze';
        place.value = PLACES.gaze[row * 9 + col];
        old.value = false;
      }
    }, TICK_MS);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reacting, gaze, expr, layer, breathe, hd, place, old]);

  const gazeShow = useAnimatedStyle(() => ({ opacity: layer.value === 'gaze' ? 1 : 0 }));
  const gazeStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: -gaze.value.x * fg.w }, { translateY: -gaze.value.y * fg.h }],
  }));
  const exprShow = useAnimatedStyle(() => ({ opacity: layer.value === 'expr' ? 1 : 0 }));
  const exprStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: -expr.value.x * fe.w }, { translateY: -expr.value.y * fe.h }],
  }));
  const reactShow = useAnimatedStyle(() => ({ opacity: layer.value === 'react' ? 1 : 0 }));
  const reactStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: -react.value.x * fr.w }, { translateY: -react.value.y * fr.h }],
  }));
  const body = useAnimatedStyle(() => ({
    transform: [{ scaleX: 1 - (breathe.value - 1) * 0.45 }, { scaleY: breathe.value }],
  }));

  return (
    <View ref={view} pointerEvents="none" accessible={false} importantForAccessibility="no-hide-descendants"
      style={[{ width: size, height: size }, style]}>
      <Animated.View style={[{ position: 'absolute', left, top, width: ow * scale, height: oh * scale, transformOrigin: '50% 84%' }, body]}>
        {(['gaze', 'expr', 'react'] as const).map((name) => {
          const sheet: Sheet = name === 'gaze' ? set.gaze : name === 'expr' ? set.expr[hd ? exprFile : 0] : set.react;
          const f = name === 'gaze' ? fg : name === 'expr' ? fe : fr;
          const animated = name === 'gaze' ? gazeStyle : name === 'expr' ? exprStyle : reactStyle;
          const file = exprFile;
          return (
            <Animated.View key={name} style={[{ position: 'absolute', left: f.left, top: f.top, width: f.w, height: f.h, overflow: 'hidden' }, name === 'gaze' ? gazeShow : name === 'expr' ? exprShow : reactShow]}>
              <Animated.View style={[{ width: f.w * sheet.cols, height: f.h * sheet.rows }, animated]}>
                <Image source={sheet.source} style={{ width: f.w * sheet.cols, height: f.h * sheet.rows }}
                  contentFit="fill" cachePolicy="memory" transition={0}
                  onLoad={name === 'expr' ? () => { exprReady.current = file; } : undefined} />
              </Animated.View>
            </Animated.View>
          );
        })}
        <PageNumber day={today.getDate()} place={place} old={old} scale={scale} ox={ox} oy={oy} />
        <PageNumber day={new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1).getDate()} yesterday
          place={place} old={old} scale={scale} ox={ox} oy={oy} />
      </Animated.View>
    </View>
  );
}

/** Today, kept right when the day changes while Dado is on screen. */
function useToday(): Date {
  const [today, setToday] = useState(() => new Date());
  useEffect(() => {
    // Checked now and then instead of timed to midnight: timers stop while a phone or laptop sleeps.
    const id = setInterval(() => setToday((was) => {
      const now = new Date();
      return now.toDateString() === was.toDateString() ? was : now;
    }), 5000);
    return () => clearInterval(id);
  }, []);
  return today;
}

/** A day of the month lying on Dado's page, tilted and bent along with it. */
function PageNumber({ day, yesterday = false, place, old, scale, ox, oy }: {
  day: number; yesterday?: boolean; place: SharedValue<Place>; old: SharedValue<boolean>; scale: number; ox: number; oy: number;
}) {
  const w = NUMBER.width * scale;
  const h = NUMBER.height * scale;
  const style = useAnimatedStyle(() => {
    const [a, b, c, d, x, y] = place.value;
    const matrix = [a, b, 0, 0, c, d, 0, 0, 0, 0, 1, 0, (x - ox) * scale - w / 2, (y - oy) * scale - h / 2, 0, 1];
    return {
      opacity: old.value === yesterday ? 1 : 0,
      transform: [(WEB ? { matrix3d: matrix } : { matrix }) as { matrix: number[] }],
    };
  });
  const digits = String(day).split('').map(Number);
  const total = digits.reduce((sum, n) => sum + DIGITS[n][0], NUMBER.gap * (digits.length - 1));
  const starts = digits.map((_, i) => digits.slice(0, i).reduce((sum, n) => sum + DIGITS[n][0] + NUMBER.gap, -total / 2));
  return (
    <Animated.View style={[{ position: 'absolute', left: 0, top: 0, width: w, height: h }, style]}>
      <Svg width={w} height={h} viewBox={`${-NUMBER.width / 2} ${-NUMBER.height / 2} ${NUMBER.width} ${NUMBER.height}`}>
        {digits.map((n, i) => (
          <Path key={i} d={DIGITS[n][1]} fill={INK} transform={`translate(${starts[i]} ${-DIGIT_HEIGHT / 2})`} />
        ))}
      </Svg>
    </Animated.View>
  );
}
