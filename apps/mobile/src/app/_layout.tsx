import { DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { View } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

import { brain } from '@/components/dado/brain';
import { SessionProvider, useSession } from '@/lib/session';
import { palette } from '@/lib/theme';
import { UndoProvider } from '@/lib/undo';

SplashScreen.preventAutoHideAsync();

const theme = {
  ...DefaultTheme,
  colors: { ...DefaultTheme.colors, background: palette.background, card: palette.surface, text: palette.text, primary: palette.text },
};

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      {/* Dado's eyes follow wherever a finger lands, on any screen. */}
      <View style={{ flex: 1, backgroundColor: palette.background }}
        onTouchStart={(e) => brain.touch(e.nativeEvent.pageX, e.nativeEvent.pageY)}
        onTouchMove={(e) => brain.touch(e.nativeEvent.pageX, e.nativeEvent.pageY)}>
        <SessionProvider>
          <UndoProvider>
            <Root />
          </UndoProvider>
        </SessionProvider>
      </View>
    </SafeAreaProvider>
  );
}

function Root() {
  const { session, loading } = useSession();

  useEffect(() => {
    if (!loading) SplashScreen.hideAsync();
  }, [loading]);

  if (loading) return null;

  return (
    <ThemeProvider value={theme}>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: palette.background } }}>
        <Stack.Protected guard={!!session}>
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="chat" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
          <Stack.Screen name="welcome" options={{ presentation: 'fullScreenModal', animation: 'fade', gestureEnabled: false }} />
          <Stack.Screen name="event" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
          <Stack.Screen name="import" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
          <Stack.Screen name="capture" options={{ presentation: 'fullScreenModal', animation: 'slide_from_bottom' }} />
          <Stack.Screen name="memory" />
          <Stack.Screen name="ideas" />
          <Stack.Screen name="inbox" options={{
            presentation: 'formSheet', sheetAllowedDetents: [0.6, 1], sheetGrabberVisible: true, sheetCornerRadius: 32,
            contentStyle: { backgroundColor: palette.background },
          }} />
        </Stack.Protected>
        <Stack.Protected guard={!session}>
          <Stack.Screen name="sign-in" />
        </Stack.Protected>
      </Stack>
    </ThemeProvider>
  );
}
