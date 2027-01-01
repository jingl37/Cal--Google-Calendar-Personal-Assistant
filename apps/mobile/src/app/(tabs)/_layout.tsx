import AsyncStorage from '@react-native-async-storage/async-storage';
import { router } from 'expo-router';
import { Tabs } from 'expo-router/js-tabs';
import { useEffect } from 'react';
import { AppState } from 'react-native';

import { TabBar } from '@/components/tab-bar';
import { api } from '@/lib/api';
import { sendDeviceEvents } from '@/lib/device-calendar';
import { useLayout } from '@/lib/layout';
import { registerDevice, syncReminders, useNotificationRouting } from '@/lib/notify';
import { useSidebar } from '@/lib/sidebar';
import { palette } from '@/lib/theme';
import type { Profile, TaskItem } from '@/lib/types';

const WELCOMED_KEY = 'cal.welcomed';

/** First visit: walk through setup once. Later: keep the phone's reminders in step. */
function useAppChores() {
  useNotificationRouting();
  useEffect(() => {
    let checked = false;
    async function chores() {
      try {
        const profile = await api<Profile>('/api/profile');
        if (!checked) {
          checked = true;
          if (profile.onboarded === false && !(await AsyncStorage.getItem(WELCOMED_KEY))) {
            router.push('/welcome');
            return;
          }
        }
        const { tasks } = await api<{ tasks: TaskItem[] }>('/api/tasks');
        await registerDevice();
        await syncReminders(profile, tasks);
        await sendDeviceEvents();
      } catch {
        // Offline or signed out: try again next time the app opens.
      }
    }
    chores();
    const sub = AppState.addEventListener('change', (next) => { if (next === 'active') chores(); });
    return () => sub.remove();
  }, []);
}

export default function TabsLayout() {
  const { wide } = useLayout();
  const { balance } = useSidebar();
  useAppChores();
  return (
    <Tabs
      tabBar={(props) => <TabBar {...props} />}
      screenOptions={{
        headerShown: false, sceneStyle: { backgroundColor: palette.background, paddingRight: wide ? balance : 0 }, animation: wide ? 'fade' : 'shift',
        tabBarPosition: wide ? 'left' : 'bottom',
      }}>
      <Tabs.Screen name="index" />
      <Tabs.Screen name="todo" />
      <Tabs.Screen name="calendar" />
      <Tabs.Screen name="me" />
    </Tabs>
  );
}
