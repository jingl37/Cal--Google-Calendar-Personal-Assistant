import Constants from 'expo-constants';
import { Platform } from 'react-native';

/**
 * In development the app finds the backend on the same computer that serves
 * the app bundle (port 8000), so a real iPhone works without typing the
 * Mac's Wi-Fi address. The website does the same with its own host name.
 * Set EXPO_PUBLIC_API_URL to override, e.g. for Render.
 */
function devApiUrl(): string {
  const host = Constants.expoConfig?.hostUri?.split(':')[0];
  // A tunnel (--tunnel) only carries the app bundle, not the backend, so a
  // tunnel host can't reach port 8000. Then EXPO_PUBLIC_API_URL must be set.
  const local = !!host && (/^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host === 'localhost' || host.endsWith('.local'));
  if (local) return `http://${host}:8000`;
  if (host) return '';
  // In the browser, the backend runs on the same computer as the page.
  if (Platform.OS === 'web' && typeof window !== 'undefined' && window.location?.hostname) {
    return `${window.location.protocol}//${window.location.hostname}:8000`;
  }
  return '';
}

// Values come from apps/mobile/.env (see .env.example). EXPO_PUBLIC_ values
// are bundled into the app, so only public keys belong here.
function apiUrl(): string {
  const set = process.env.EXPO_PUBLIC_API_URL ?? '';
  // "localhost" on a phone is the phone itself, so a localhost setting meant
  // for the website is swapped for the Mac's address there.
  if (set && Platform.OS !== 'web' && /\/\/(localhost|127\.0\.0\.1)(:|\/|$)/.test(set)) return devApiUrl();
  return set || devApiUrl();
}

export const config = {
  apiUrl: apiUrl().replace(/\/$/, ''),
  supabaseUrl: process.env.EXPO_PUBLIC_SUPABASE_URL ?? '',
  supabaseKey: process.env.EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? '',
  googleIosClientId: process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID ?? '',
};

export const missingConfig = (Object.entries({
  EXPO_PUBLIC_SUPABASE_URL: config.supabaseUrl,
  EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY: config.supabaseKey,
  EXPO_PUBLIC_API_URL: config.apiUrl,
}) as [string, string][]).filter(([, value]) => !value).map(([key]) => key);
