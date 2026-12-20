import { Tabs } from 'expo-router/js-tabs';

import { TabBar } from '@/components/tab-bar';
import { palette } from '@/lib/theme';

export default function TabsLayout() {
  return (
    <Tabs
      tabBar={(props) => <TabBar {...props} />}
      screenOptions={{ headerShown: false, sceneStyle: { backgroundColor: palette.background }, animation: 'shift' }}>
      <Tabs.Screen name="index" />
      <Tabs.Screen name="todo" />
      <Tabs.Screen name="calendar" />
      <Tabs.Screen name="me" />
    </Tabs>
  );
}
