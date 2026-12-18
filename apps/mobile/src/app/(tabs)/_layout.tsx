import { NativeTabs } from 'expo-router/native-tabs';
import { View } from 'react-native';

import { MascotButton } from '@/components/mascot-button';
import { usePalette } from '@/lib/theme';

export default function TabsLayout() {
  const palette = usePalette();
  return (
    <View style={{ flex: 1 }}>
      <NativeTabs backgroundColor={palette.surface} tintColor={palette.accent}>
        <NativeTabs.Trigger name="index">
          <NativeTabs.Trigger.Label>Today</NativeTabs.Trigger.Label>
          <NativeTabs.Trigger.Icon sf={{ default: 'sun.max', selected: 'sun.max.fill' }} />
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="calendar">
          <NativeTabs.Trigger.Label>Calendar</NativeTabs.Trigger.Label>
          <NativeTabs.Trigger.Icon sf="calendar" />
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="inbox">
          <NativeTabs.Trigger.Label>Inbox</NativeTabs.Trigger.Label>
          <NativeTabs.Trigger.Icon sf={{ default: 'tray', selected: 'tray.fill' }} />
        </NativeTabs.Trigger>
        <NativeTabs.Trigger name="me">
          <NativeTabs.Trigger.Label>Me</NativeTabs.Trigger.Label>
          <NativeTabs.Trigger.Icon sf={{ default: 'person.crop.circle', selected: 'person.crop.circle.fill' }} />
        </NativeTabs.Trigger>
      </NativeTabs>
      <MascotButton />
    </View>
  );
}
