import { useRef } from 'react';
import type { GestureResponderEvent } from 'react-native';

import { haptic } from './haptics';

/** Sideways swipe on a view: left goes forward, right goes back. */
export function useSwipe(onSwipe: (direction: 1 | -1) => void) {
  const start = useRef<{ x: number; y: number } | null>(null);
  return {
    onTouchStart: (e: GestureResponderEvent) => {
      start.current = { x: e.nativeEvent.pageX, y: e.nativeEvent.pageY };
    },
    onTouchEnd: (e: GestureResponderEvent) => {
      const from = start.current;
      start.current = null;
      if (!from) return;
      const dx = e.nativeEvent.pageX - from.x;
      const dy = e.nativeEvent.pageY - from.y;
      if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
      haptic.pick();
      onSwipe(dx < 0 ? 1 : -1);
    },
  };
}
