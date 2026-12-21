import type { BottomTabBarProps } from 'expo-router/js-tabs';
import { router } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Dado } from '@/components/dado/dado';
import { Icon, type IconName } from '@/components/icons';
import { Tap } from '@/components/ui';
import { haptic } from '@/lib/haptics';
import { palette, shadow } from '@/lib/theme';

const TABS: Record<string, { label: string; icon: IconName }> = {
  index: { label: 'Chat', icon: 'chat' },
  todo: { label: 'To-do', icon: 'todo' },
  calendar: { label: 'Calendar', icon: 'calendar' },
  me: { label: 'Me', icon: 'me' },
};

/** Open the chat with Dado after its little page-flip hello. */
export function useTalkToDado() {
  const [reacting, setReacting] = useState(false);
  function talk(params?: { prompt?: string; hello?: string }) {
    if (reacting) return;
    haptic.tap();
    setReacting(true);
    setTimeout(() => {
      setReacting(false);
      router.push({ pathname: '/chat', params: params ?? {} });
    }, params?.hello ? 1540 : 900);
  }
  return { reacting, talk };
}

/** The floating pill tab bar from the design, plus Dado in the corner. */
export function TabBar({ state, navigateToTab }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  const { reacting, talk } = useTalkToDado();
  const current = state.routes[state.index]?.name;

  return (
    <View pointerEvents="box-none" style={StyleSheet.absoluteFill}>
      {current !== 'index' && (
        <Tap onPress={() => talk()} label="Talk to Dado" hint="Opens the chat"
          style={[styles.corner, { bottom: insets.bottom + 100 }]}>
          <Dado size={64} mood="screen" reacting={reacting} />
        </Tap>
      )}
      <View accessibilityRole="tablist" style={[styles.bar, { bottom: Math.max(insets.bottom, 12) + 8 }]}>
        {state.routes.map((route, index) => {
          const tab = TABS[route.name];
          if (!tab) return null;
          const focused = state.index === index;
          return (
            <Tap key={route.key} role="tab" selected={focused} label={tab.label}
              onPress={() => {
                if (focused) return;
                haptic.pick();
                navigateToTab(route.key);
              }}
              style={[styles.tab, focused && { backgroundColor: palette.limeSoft }]}>
              <Icon name={tab.icon} size={24} color={focused ? palette.text : palette.textMuted} weight={focused ? 2.2 : 2} />
              <Text style={[styles.label, { color: focused ? palette.text : palette.textMuted, fontWeight: focused ? '700' : '600' }]}>{tab.label}</Text>
            </Tap>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    position: 'absolute', left: 16, right: 16, height: 68, borderRadius: 34, padding: 6,
    backgroundColor: palette.surface, flexDirection: 'row', gap: 2, ...shadow.float,
  },
  tab: { flex: 1, height: 56, borderRadius: 28, alignItems: 'center', justifyContent: 'center', gap: 2 },
  label: { fontSize: 12 },
  corner: { position: 'absolute', right: 22, width: 64, height: 64 },
});
