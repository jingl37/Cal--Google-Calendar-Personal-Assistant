import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Animated, Pressable, StyleSheet, Text } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { brain } from '@/components/nico/brain';

import { api } from './api';
import { useLayout } from './layout';
import { haptic } from './haptics';
import { palette, shadow, type } from './theme';
import { announceChange } from './use-api';

/** actionIds undo on the server; local undoes a change that never left the phone. */
type Toast = { message: string; actionIds?: string[]; onUndone?: () => void; local?: () => void };
type ToastApi = {
  /** A short note at the bottom of the screen, with Undo when ids are given. */
  toast: (toast: Toast) => void;
  /** Kept for screens written before the redesign. */
  offerUndo: (offer: { actionIds: string[]; message: string; onUndone?: () => void }) => void;
};

const ToastContext = createContext<ToastApi>({ toast: () => {}, offerUndo: () => {} });
const VISIBLE_MS = 5000;

/**
 * Every change Lately makes comes with Undo (direct asks run right
 * away, and Undo is the safety net instead of "are you sure?").
 */
export function UndoProvider({ children }: { children: ReactNode }) {
  const insets = useSafeAreaInsets();
  const { wide } = useLayout();
  const [current, setCurrent] = useState<Toast | null>(null);
  const [status, setStatus] = useState<'idle' | 'working' | 'failed'>('idle');
  const y = useState(() => new Animated.Value(140))[0];
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const toast = useCallback((next: Toast) => {
    setCurrent(next);
    setStatus('idle');
  }, []);

  useEffect(() => {
    Animated.spring(y, { toValue: current ? 0 : 140, useNativeDriver: true, speed: 16, bounciness: 6 }).start();
    if (!current || status === 'working') return;
    timer.current = setTimeout(() => setCurrent(null), VISIBLE_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [current, status, y]);

  async function undo() {
    if (current?.local) {
      haptic.tap();
      current.local();
      setCurrent({ message: 'Undone' });
      return;
    }
    if (!current?.actionIds?.length) return;
    setStatus('working');
    haptic.tap();
    const left = [...current.actionIds];
    try {
      // Newest first, so a chain of changes unwinds in order.
      while (left.length) {
        await api(`/api/actions/${left[left.length - 1]}/undo`, { method: 'POST' });
        left.pop();
      }
      brain.play(['nope', 0]);
      current.onUndone?.();
      announceChange();
      setCurrent({ message: 'Undone' });
      setStatus('idle');
    } catch {
      // Trying again picks up where this stopped.
      setCurrent({ ...current, actionIds: left });
      setStatus('failed');
    }
  }

  const offerUndo = useCallback((offer: { actionIds: string[]; message: string; onUndone?: () => void }) => {
    if (offer.actionIds.length) toast(offer);
  }, [toast]);

  const canUndo = !!current?.actionIds?.length || !!current?.local;
  return (
    <ToastContext.Provider value={{ toast, offerUndo }}>
      {children}
      <Animated.View
        pointerEvents={current ? 'auto' : 'none'}
        accessibilityLiveRegion="polite"
        style={[styles.toast, { bottom: wide ? 32 : insets.bottom + 180 }, wide && { left: undefined, right: 32, width: 440 }, { transform: [{ translateY: y }], opacity: current ? 1 : 0 }]}>
        <Text style={[type.strong, styles.message]} numberOfLines={2}>
          {status === 'failed' ? "Couldn't undo that. Try again." : current?.message}
        </Text>
        {canUndo ? (
          <Pressable accessibilityRole="button" onPress={undo} disabled={status === 'working'} hitSlop={10} style={styles.undo}>
            <Text style={[type.strong, { color: palette.text }]}>{status === 'working' ? 'Undoing…' : 'Undo'}</Text>
          </Pressable>
        ) : null}
      </Animated.View>
    </ToastContext.Provider>
  );
}

export function useUndo() {
  return useContext(ToastContext);
}

const styles = StyleSheet.create({
  toast: {
    position: 'absolute', left: 16, right: 16, minHeight: 60, borderRadius: 30,
    backgroundColor: palette.text, paddingLeft: 22, paddingRight: 8, paddingVertical: 8,
    flexDirection: 'row', alignItems: 'center', gap: 12, ...shadow.float,
  },
  message: { flex: 1, color: palette.white },
  undo: { height: 44, paddingHorizontal: 18, borderRadius: 22, backgroundColor: palette.lime, alignItems: 'center', justifyContent: 'center' },
});
