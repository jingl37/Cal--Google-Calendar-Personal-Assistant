/**
 * Nico's shared brain: what it is doing (a pose) and where it is looking.
 *
 * Ported from the "Fresh greens, yellow Nico" design. Every Nico on screen
 * reads the same brain, so a reaction (happy when a to-do is checked off,
 * nope when something is undone) shows on whichever Nico is visible.
 */
import { useFocusEffect } from 'expo-router';
import { useCallback } from 'react';
import { AccessibilityInfo } from 'react-native';

export type Pose = 'gasp' | 'cover' | 'sleep' | 'focus' | 'happy' | 'clash' | 'run' | 'newday' | 'ready' | 'nope' | 'drowsy' | 'jump';

/** Row in the expression sheet and the frame the pose settles on (-1 loops, -2 goes back and forth). */
export const POSES: Record<Exclude<Pose, 'drowsy'>, [row: number, frame: number]> = {
  gasp: [0, 7],
  cover: [1, 7],
  sleep: [1, 7],
  focus: [1, 3],
  happy: [2, 7],
  clash: [3, 7],
  run: [4, -1],
  newday: [5, 7],
  ready: [6, 7],
  nope: [7, 7],
  jump: [2, -2],
};

/** What Nico watches: a text field as you type, a secret it hides from, or nothing. */
export type Field = 'text' | 'secret' | 'think' | null;

type Point = { x: number; y: number };

const state = {
  act: null as Pose | null,
  field: null as Field,
  point: null as Point | null,
  pointAt: 0,
  still: false,
  screenMood: null as Pose | null,
};
let timers: ReturnType<typeof setTimeout>[] = [];

AccessibilityInfo.isReduceMotionEnabled().then((on) => { state.still = on; }).catch(() => {});
AccessibilityInfo.addEventListener?.('reduceMotionChanged', (on) => { state.still = on; });

export const brain = {
  get act() { return state.act; },
  get field() { return state.field; },
  get point() { return state.point; },
  get pointAt() { return state.pointAt; },
  get still() { return state.still; },
  /** The resting pose the current screen asks for (the corner Nico shows it). */
  get screenMood() { return state.screenMood; },
  setScreenMood(pose: Pose | null) { state.screenMood = pose; },

  /** Play poses in order; a step of 0 ms holds until rest() or the next play. */
  play(...steps: [Pose, number][]) {
    timers.forEach(clearTimeout);
    timers = [];
    let at = 0;
    steps.forEach(([pose, ms]) => {
      timers.push(setTimeout(() => { state.act = pose; }, at));
      at += ms;
    });
    state.act = steps[0][0];
    const last = steps[steps.length - 1];
    if (last[1]) timers.push(setTimeout(() => { state.act = null; }, at));
  },

  rest() {
    timers.forEach(clearTimeout);
    timers = [];
    state.act = null;
  },

  /** A finger touched the screen at this window point. */
  touch(x: number, y: number) {
    state.point = { x, y };
    state.pointAt = Date.now();
  },

  /** Watch a field: Nico looks at the caret, covers its eyes for codes, or looks up to think. */
  watch(field: Field, point?: Point) {
    state.field = field;
    if (point) {
      state.point = point;
      state.pointAt = Date.now();
    }
  },
};

/** While a screen is in focus, the corner Nico rests in this pose. */
export function useScreenMood(pose: Pose | null) {
  useFocusEffect(useCallback(() => {
    brain.setScreenMood(pose);
    return () => brain.setScreenMood(null);
  }, [pose]));
}
