import { Image } from 'expo-image';
import { useEffect, useRef } from 'react';
import { View, type ViewInstance, type ViewStyle } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue } from 'react-native-reanimated';

import { brain, POSES, type Pose } from './brain';

const GAZE = require('../../../assets/dado/gaze.webp');
const EXPR = require('../../../assets/dado/expr.webp');
const REACT = require('../../../assets/dado/react.webp');

// The sheets keep the part of each 480 px render cell that Dado ever covers.
const CELL = 480;
const CROP = { x: 12, y: 50, w: 428, h: 384 };
const SHEETS = { gaze: [9, 7], expr: [8, 8], react: [6, 4] } as const;
const TICK_MS = 40;
const REACT_MS = 1600;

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
  const cellSize = (size * 4) / 3;
  const scale = cellSize / CELL;
  const w = CROP.w * scale;
  const h = CROP.h * scale;
  const left = -size / 6 + CROP.x * scale;
  const top = -size / 6 + CROP.y * scale;

  const gaze = useSharedValue({ x: 4, y: 2 });
  const expr = useSharedValue({ x: 0, y: 0 });
  const react = useSharedValue({ x: 0, y: 0 });
  const layer = useSharedValue<'gaze' | 'expr' | 'react'>('gaze');
  const breathe = useSharedValue(1);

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
    const id = setInterval(() => {
      const f = Math.min(23, Math.floor(((Date.now() - started) / (brain.still ? 1 : REACT_MS)) * 24));
      react.value = { x: f % 6, y: Math.floor(f / 6) };
      if (f >= 23) clearInterval(id);
    }, TICK_MS);
    return () => {
      clearInterval(id);
      layer.value = 'gaze';
    };
  }, [reacting, layer, react]);

  useEffect(() => {
    const b = { row: -1, f: 0, x: 0, y: 0, tx: 0, ty: 0, blink: 60, n: 0, key: '' };
    const id = setInterval(() => {
      if (reacting) return;
      b.n += 1;
      const name = brain.act ?? (moodRef.current === 'screen' ? brain.screenMood : moodRef.current);
      const pose = name && name !== 'drowsy' ? POSES[name] : null;
      const drowsy = name === 'drowsy';

      if (brain.still) {
        b.row = pose ? pose[0] : -1;
        b.f = pose ? (name === 'nope' ? 0 : Math.max(0, pose[1])) : 0;
      } else if (b.row >= 0 && (!pose || pose[0] !== b.row)) {
        // Leave a pose by playing it backwards (run and nope just cut).
        if (b.row === 4 || b.row === 7) b.row = -1;
        else if (--b.f < 0) b.row = -1;
      } else if (pose && b.row < 0) {
        b.row = pose[0];
        b.f = 0;
      } else if (pose) {
        if (pose[1] < 0) { if (b.n % 2) b.f = (b.f + 1) % 8; }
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
        expr.value = { x: b.f, y: b.row };
        layer.value = 'expr';
      } else {
        gaze.value = { x: col, y: row };
        layer.value = 'gaze';
      }
    }, TICK_MS);
    return () => clearInterval(id);
  }, [reacting, gaze, expr, layer, breathe]);

  const gazeStyle = useAnimatedStyle(() => ({
    opacity: layer.value === 'gaze' ? 1 : 0,
    transform: [{ translateX: -gaze.value.x * w }, { translateY: -gaze.value.y * h }],
  }));
  const exprStyle = useAnimatedStyle(() => ({
    opacity: layer.value === 'expr' ? 1 : 0,
    transform: [{ translateX: -expr.value.x * w }, { translateY: -expr.value.y * h }],
  }));
  const reactStyle = useAnimatedStyle(() => ({
    opacity: layer.value === 'react' ? 1 : 0,
    transform: [{ translateX: -react.value.x * w }, { translateY: -react.value.y * h }],
  }));
  const body = useAnimatedStyle(() => ({
    transform: [{ scaleX: 1 - (breathe.value - 1) * 0.45 }, { scaleY: breathe.value }],
  }));

  return (
    <View ref={view} pointerEvents="none" accessible={false} importantForAccessibility="no-hide-descendants"
      style={[{ width: size, height: size }, style]}>
      <Animated.View style={[{ position: 'absolute', left, top, width: w, height: h, overflow: 'hidden', transformOrigin: '50% 84%' }, body]}>
        {(['gaze', 'expr', 'react'] as const).map((name) => {
          const [cols, rows] = SHEETS[name];
          const source = name === 'gaze' ? GAZE : name === 'expr' ? EXPR : REACT;
          const animated = name === 'gaze' ? gazeStyle : name === 'expr' ? exprStyle : reactStyle;
          return (
            <Animated.View key={name} style={[{ position: 'absolute', left: 0, top: 0, width: w * cols, height: h * rows }, animated]}>
              <Image source={source} style={{ width: w * cols, height: h * rows }} contentFit="fill" cachePolicy="memory" />
            </Animated.View>
          );
        })}
      </Animated.View>
    </View>
  );
}
