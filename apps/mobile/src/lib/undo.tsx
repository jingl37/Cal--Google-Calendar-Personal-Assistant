import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { api } from './api';
import { radius, space, usePalette } from './theme';

type Offer = { actionIds: string[]; message: string; onUndone?: () => void };
type UndoApi = { offerUndo: (offer: Offer) => void };

const UndoContext = createContext<UndoApi>({ offerUndo: () => {} });
const VISIBLE_MS = 6000;

/**
 * Every change Cal makes comes with Undo (J's rule: direct asks run right
 * away, and Undo is the safety net instead of "are you sure?").
 */
export function UndoProvider({ children }: { children: ReactNode }) {
  const palette = usePalette();
  const insets = useSafeAreaInsets();
  const [offer, setOffer] = useState<Offer | null>(null);
  const [status, setStatus] = useState<'idle' | 'working' | 'failed'>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const offerUndo = useCallback((next: Offer) => {
    if (!next.actionIds.length) return;
    setOffer(next);
    setStatus('idle');
  }, []);

  useEffect(() => {
    if (!offer || status === 'working') return;
    timer.current = setTimeout(() => setOffer(null), VISIBLE_MS);
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [offer, status]);

  async function undo() {
    if (!offer) return;
    setStatus('working');
    try {
      // Newest first, so a chain of changes unwinds in order.
      for (const id of [...offer.actionIds].reverse()) {
        await api(`/api/actions/${id}/undo`, { method: 'POST' });
      }
      offer.onUndone?.();
      setOffer(null);
      setStatus('idle');
    } catch {
      setStatus('failed');
    }
  }

  return (
    <UndoContext.Provider value={{ offerUndo }}>
      {children}
      {offer && (
        <View
          accessibilityLiveRegion="polite"
          style={[styles.toast, { bottom: insets.bottom + 136, backgroundColor: palette.text }]}>
          <Text style={[styles.message, { color: palette.background }]} numberOfLines={2}>
            {status === 'failed' ? "Couldn't undo that. Try again." : offer.message}
          </Text>
          <Pressable accessibilityRole="button" onPress={undo} disabled={status === 'working'} hitSlop={8}>
            <Text style={[styles.action, { color: palette.accentSoft }]}>{status === 'working' ? 'Undoing…' : 'Undo'}</Text>
          </Pressable>
        </View>
      )}
    </UndoContext.Provider>
  );
}

export function useUndo() {
  return useContext(UndoContext);
}

const styles = StyleSheet.create({
  toast: {
    position: 'absolute',
    left: space.lg,
    right: space.lg,
    borderRadius: radius.md,
    paddingHorizontal: space.lg,
    paddingVertical: space.md,
    flexDirection: 'row',
    alignItems: 'center',
    gap: space.md,
  },
  message: { flex: 1, fontSize: 14 },
  action: { fontSize: 15, fontWeight: '700' },
});
