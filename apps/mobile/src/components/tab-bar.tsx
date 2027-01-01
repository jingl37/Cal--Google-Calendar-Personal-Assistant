import type { BottomTabBarProps } from 'expo-router/js-tabs';
import { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Dado } from '@/components/dado/dado';
import { Icon, type IconName } from '@/components/icons';
import { Tap } from '@/components/ui';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { openChat } from '@/lib/open-chat';
import { SIDEBAR_WIDTH, useSidebar } from '@/lib/sidebar';
import { palette, shadow, type } from '@/lib/theme';

const TABS: Record<string, { label: string; icon: IconName }> = {
  index: { label: 'Chat', icon: 'chat' },
  todo: { label: 'To-do', icon: 'todo' },
  calendar: { label: 'Calendar', icon: 'calendar' },
  me: { label: 'Me', icon: 'me' },
};

/** Open the chat with Dado after its little page-flip hello. */
export function useTalkToDado() {
  const [reacting, setReacting] = useState(false);
  function talk(params: { prompt?: string; hello?: string } = {}) {
    if (reacting) return;
    haptic.tap();
    setReacting(true);
    setTimeout(() => {
      setReacting(false);
      openChat(params);
    }, params.hello ? 1540 : 900);
  }
  return { reacting, talk };
}

/** The floating pill tab bar from the design, plus Dado in the corner. */
export function TabBar(props: BottomTabBarProps) {
  const { wide } = useLayout();
  if (!wide) return <PillBar {...props} />;
  const { state, navigateToTab } = props;
  return <SideBar current={state.routes[state.index]?.name} onPick={(name) => {
    const route = state.routes.find((r) => r.name === name);
    if (route) navigateToTab(route.key);
  }} />;
}

/** On a wide screen the tabs become a sidebar that can be closed. The chat shows it too. */
export function SideBar({ current, onPick, inChat = false }: { current: string; onPick: (name: string) => void; inChat?: boolean }) {
  const { reacting, talk } = useTalkToDado();
  const { open, width, setOpen } = useSidebar();
  const toggle = (
    <Tap onPress={() => setOpen(!open)} label={open ? 'Close the sidebar' : 'Open the sidebar'} expanded={open} style={styles.toggle}>
      <Icon name="sidebar" size={22} />
    </Tap>
  );
  if (!open) return <View style={[styles.closed, { width }]}>{toggle}</View>;
  const dado = (
    <>
      <Dado size={112} mood="screen" reacting={reacting} />
      <Text style={[type.heading, { color: palette.text, marginTop: 4 }]}>Cal</Text>
    </>
  );
  return (
    <View style={styles.side}>
      <View style={{ alignItems: 'flex-end' }}>{toggle}</View>
      {inChat ? <View style={styles.sideDado}>{dado}</View>
        : <Tap onPress={() => talk()} label="Talk to Dado" hint="Opens the chat" style={styles.sideDado}>{dado}</Tap>}
      <View accessibilityRole="tablist" style={{ gap: 4 }}>
        {Object.entries(TABS).map(([name, tab]) => {
          const focused = name === current;
          return (
            <Tap key={name} role="tab" selected={focused} label={tab.label}
              onPress={() => { if (!focused || inChat) onPick(name); }}
              style={[styles.sideTab, focused && { backgroundColor: palette.limeSoft }]}>
              <Icon name={tab.icon} size={22} color={focused ? palette.text : palette.textMuted} weight={focused ? 2.2 : 2} />
              <Text style={[type.strong, { color: focused ? palette.text : palette.textMuted, fontWeight: focused ? '700' : '600' }]}>{tab.label}</Text>
            </Tap>
          );
        })}
      </View>
      <View style={{ flex: 1 }} />
      {inChat ? null : (
        <Tap onPress={() => talk()} label="Message Dado" style={styles.sideTalk}>
          <Icon name="chat" size={20} color={palette.white} />
          <Text style={[type.strong, { color: palette.white }]}>Message Dado</Text>
        </Tap>
      )}
    </View>
  );
}

function PillBar({ state, navigateToTab }: BottomTabBarProps) {
  const insets = useSafeAreaInsets();
  const { reacting, talk } = useTalkToDado();
  const current = state.routes[state.index]?.name;

  return (
    <View pointerEvents="box-none" style={StyleSheet.absoluteFill}>
      {/* Not on Me: Dado would sit on top of the switches there. */}
      {current !== 'index' && current !== 'me' && (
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
  side: { width: SIDEBAR_WIDTH, paddingHorizontal: 16, paddingTop: 12, paddingBottom: 24, backgroundColor: palette.surface, borderRightWidth: 1, borderRightColor: palette.line },
  closed: { alignItems: 'center', paddingTop: 12, backgroundColor: palette.background },
  toggle: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  sideDado: { alignItems: 'center', paddingBottom: 20 },
  sideTab: { height: 48, borderRadius: 24, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 16 },
  sideTalk: { height: 52, borderRadius: 26, backgroundColor: palette.text, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 10 },
});
