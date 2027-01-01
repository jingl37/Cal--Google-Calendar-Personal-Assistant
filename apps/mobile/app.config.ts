import type { ExpoConfig } from 'expo/config';

// Google's iOS sign-in redirects to the client id written backwards, so the
// app must register that as a URL scheme.
const googleIosClientId = process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID ?? '';
const googleScheme = googleIosClientId ? googleIosClientId.split('.').reverse().join('.') : null;

// A hosted website can't find the backend on your computer, so stop the build
// on Vercel when a setting is missing. The site that is already live stays up.
if (process.env.VERCEL) {
  const missing = ['EXPO_PUBLIC_API_URL', 'EXPO_PUBLIC_SUPABASE_URL', 'EXPO_PUBLIC_SUPABASE_PUBLISHABLE_KEY']
    .filter((name) => !process.env[name]);
  if (missing.length) throw new Error(`Add these in Vercel under Settings > Environment Variables: ${missing.join(', ')}`);
}

const config: ExpoConfig = {
  name: 'Lately',
  // The slug, scheme and bundle id keep the app's first name: changing them signs
  // people out and breaks the sign-in return addresses. Nobody sees them.
  slug: 'cal',
  version: '0.1.0',
  orientation: 'portrait',
  icon: './assets/images/icon.png',
  scheme: 'cal',
  // The cream and lime palette is the brand, in light and dark mode alike.
  userInterfaceStyle: 'light',
  ios: {
    icon: './assets/images/icon.png',
    // Change to a bundle id you own before the first TestFlight build.
    bundleIdentifier: process.env.IOS_BUNDLE_ID ?? 'com.calassistant.app',
    supportsTablet: false,
    usesAppleSignIn: true,
    infoPlist: {
      ITSAppUsesNonExemptEncryption: false,
      ...(googleScheme ? { CFBundleURLTypes: [{ CFBundleURLSchemes: [googleScheme] }] } : {}),
    },
  },
  android: {
    adaptiveIcon: {
      backgroundColor: '#F0E8D2',
      foregroundImage: './assets/images/android-icon-foreground.png',
      backgroundImage: './assets/images/android-icon-background.png',
      monochromeImage: './assets/images/android-icon-monochrome.png',
    },
    predictiveBackGestureEnabled: false,
  },
  web: { output: 'single', favicon: './assets/images/favicon.png' },
  plugins: [
    'expo-router',
    'expo-localization',
    'expo-web-browser',
    'expo-apple-authentication',
    ['expo-calendar', { calendarPermission: 'Lately shows your Apple Calendar events next to your other plans and keeps a copy, so Nico can plan around them.' }],
    ['expo-image-picker', {
      cameraPermission: 'Snap a class schedule or syllabus and Nico adds your classes.',
      photosPermission: 'Pick a screenshot of your schedule and Nico adds your classes.',
    }],
    ['expo-audio', { microphonePermission: 'Hold Nico to talk instead of typing.' }],
    'expo-notifications',
    ['expo-splash-screen', { backgroundColor: '#F0E8D2', image: './assets/images/splash-icon.png', imageWidth: 160 }],
  ],
  // Push notifications need an Expo project id (`npx eas-cli@latest init` makes one).
  extra: { eas: { projectId: process.env.EXPO_PUBLIC_EAS_PROJECT_ID } },
  experiments: { typedRoutes: true, reactCompiler: true },
};

export default config;
