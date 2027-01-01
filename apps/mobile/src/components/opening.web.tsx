import * as SplashScreen from 'expo-splash-screen';
import { useEffect } from 'react';

import { useToday } from '@/lib/today';

/** The website has no opening screen. Its tab icon shows today's Dado instead. */
export function Opening({ ready }: { ready: boolean }) {
  const day = useToday().getDate();

  useEffect(() => {
    if (ready) SplashScreen.hideAsync();
  }, [ready]);

  useEffect(() => {
    // A new element: some browsers ignore a changed address on the old one.
    document.querySelectorAll('link[rel~="icon"]').forEach((link) => link.remove());
    const link = document.createElement('link');
    link.rel = 'icon';
    link.type = 'image/png';
    link.href = `/tab/${day}.png`;
    document.head.appendChild(link);
  }, [day]);

  return null;
}
