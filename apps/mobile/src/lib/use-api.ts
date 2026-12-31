import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';

import { api, ApiError } from './api';

const listeners = new Set<() => void>();

/** Something changed on the server (an Undo, say): the screen in front loads again. */
export function announceChange() {
  listeners.forEach((listener) => listener());
}

/** Load a backend path, and load it again whenever the screen comes into focus. */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const latest = useRef(path);

  useEffect(() => {
    latest.current = path;
  }, [path]);

  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try {
      const result = await api<T>(path);
      // Ignore a slow answer for a path the screen has already moved past.
      if (latest.current === path) {
        setData(result);
        setError(null);
      }
    } catch (caught) {
      if (latest.current === path) setError(caught instanceof ApiError ? caught.message : 'Something went wrong.');
    } finally {
      if (latest.current === path) setLoading(false);
    }
  }, [path]);

  useFocusEffect(
    useCallback(() => {
      reload();
      listeners.add(reload);
      return () => { listeners.delete(reload); };
    }, [reload]),
  );

  return { data, error, loading, reload, setData };
}
