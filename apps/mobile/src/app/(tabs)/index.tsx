import { router, useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { brain } from '@/components/nico/brain';
import { Nico } from '@/components/nico/nico';
import { Icon } from '@/components/icons';
import { useTalkToNico } from '@/components/tab-bar';
import { RoundButton, Tap } from '@/components/ui';
import { query } from '@/lib/api';
import { haptic } from '@/lib/haptics';
import { useLayout } from '@/lib/layout';
import { openChat } from '@/lib/open-chat';
import { useSidebar } from '@/lib/sidebar';
import { deviceTimeZone } from '@/lib/time';
import type { Home } from '@/lib/types';
import { palette, shadow, type } from '@/lib/theme';
import { useApi } from '@/lib/use-api';
import { useHoldToTalk } from '@/lib/voice';

const REFRESH_MS = 60_000;

/**
 * Home is Nico's room. Nico's pose follows your day (asleep in quiet hours,
 * perking up before an event, quiet during one) and thought bubbles lead to
 * your to-dos, your next event and anything waiting for you. Tap Nico to talk.
 */
export default function HomeScreen() {
  const { width, height, wide } = useLayout();
  const side = useSidebar();
  const home = useApi<Home>(`/api/home${query({ timezone: deviceTimeZone() })}`);
  const { reacting, talk } = useTalkToNico();
  // Hold Nico to talk: let go and the words go straight to the chat.
  const voice = useHoldToTalk((text) => openChat({ prompt: text }));
  const listening = voice.state !== 'idle';
  const { reload } = home;
  const today = new Date();
  const stageWidth = wide ? Math.min(width - side.width - side.balance, 760) : width;
  const size = wide ? Math.min(380, height * 0.48) : Math.min(350, width - 40, height * 0.42);
  const data = home.data;
  // Two pills share one row: on a phone they need the room.
  const tight = !wide && !!data && data.alerts > 0 && styles.pillTight;

  useFocusEffect(useCallback(() => {
    const id = setInterval(reload, REFRESH_MS);
    return () => clearInterval(id);
  }, [reload]));

  const hello = data ? `${data.greeting} ${data.brief}` : undefined;
  const todoText = data && data.todo.total > 0
    ? data.todo.left === 0 ? 'All to\u2011dos done!' : `${data.todo.left} to\u2011do${data.todo.left === 1 ? '' : 's'} left`
    : null;
  const eventText = data?.next_event?.label ?? (data && !data.google_connected ? 'Connect your calendar' : null);

  return (
    <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: palette.background }}>
      <View style={[styles.header, !wide && { paddingTop: 17 }]}>
        <Text style={[type.body, { fontSize: 20, color: palette.textMuted }]}>
          {today.toLocaleDateString([], { weekday: 'long' })}
        </Text>
        <Text accessibilityRole="header" style={[type.hero, { color: palette.text }, !wide && { marginTop: 14 }]}>
          {today.toLocaleDateString([], { month: 'long', day: 'numeric' })}
        </Text>
        {/* On a phone it's level with the weekday, and a long date such as September 30 passes below it. */}
        <View style={[styles.mail, wide && { top: 20, right: 24 }]}>
          <RoundButton label="Waiting for you" onPress={() => router.push('/inbox')} size={wide ? 52 : 44}>
            <Icon name="mail" size={wide ? 24 : 22} />
          </RoundButton>
        </View>
      </View>

      <View style={[styles.stage, { width: stageWidth, alignSelf: 'center' }]}>
        <View style={styles.bubbles}>
          {todoText && !reacting && (
            <Bubble size={108} delay={0} tail="right" label={todoText} onPress={() => router.navigate('/todo')}
              style={{ left: 20, top: 0 }} />
          )}
          {eventText && !reacting && (
            <Bubble size={128} delay={800} tail="left" label={eventText}
              onPress={() => router.navigate(data?.google_connected ? '/calendar' : '/me')}
              style={{ right: 22, top: -4 }} />
          )}
        </View>

        <Pressable accessibilityRole="button" accessibilityLabel="Talk to Nico"
          accessibilityHint="Tap to open the chat, or press and hold to say something"
          onPress={() => { if (!listening) talk({ hello }); }}
          onLongPress={() => { haptic.pick(); brain.play(['ready', 0]); voice.start(); }}
          onPressOut={() => { if (listening) { brain.rest(); voice.stop(); } }}
          delayLongPress={300}
          style={{ width: size, height: size, alignSelf: 'center', marginTop: height < 700 ? 78 : 96 }}>
          <Nico size={size} mood={data?.mood ?? null} reacting={reacting} />
        </Pressable>

        <View style={styles.footer}>
          {data && data.alerts > 0 && !reacting ? (
            <Drift delay={1200}>
              <Tap onPress={() => router.push('/inbox')} label={`${data.alerts} things need you`} style={[styles.pill, { backgroundColor: palette.lime }, tight]}>
                <Text style={styles.pillText}>{data.alerts === 1 ? '1 thing needs you' : `${data.alerts} things need you`}</Text>
              </Tap>
            </Drift>
          ) : null}
          {!reacting && (
            <Drift delay={400} style={{ flexShrink: 1 }}>
              <Tap onPress={() => talk({ hello })} label={data?.line ?? 'Tap me to talk'} style={[styles.pill, tight, listening && { maxWidth: stageWidth - 60 }]}>
                <Text style={styles.pillText} numberOfLines={2}>
                  {listening ? (voice.state === 'thinking' ? 'Got it\u2026' : voice.heard || 'I\u2019m listening\u2026')
                    : voice.error ?? (home.error ? 'I can\u2019t reach Lately' : data?.line ?? 'Tap me, or hold to talk')}
                </Text>
                <View style={[styles.dot, { left: '50%', marginLeft: -9, top: -9, width: 18, height: 18 }]} />
                <View style={[styles.dot, { left: '50%', marginLeft: 1, top: -24, width: 10, height: 10 }]} />
              </Tap>
            </Drift>
          )}
        </View>
      </View>
    </SafeAreaView>
  );
}

/** Gently bob up and down, like the bubbles in the design. */
function Drift({ delay, children, style }: { delay: number; children: React.ReactNode; style?: StyleProp<ViewStyle> }) {
  const y = useState(() => new Animated.Value(0))[0];
  useEffect(() => {
    if (brain.still) return;
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(y, { toValue: -7, duration: 2200, delay, useNativeDriver: true }),
      Animated.timing(y, { toValue: 0, duration: 2200, useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [delay, y]);
  return <Animated.View style={[style, { transform: [{ translateY: y }] }]}>{children}</Animated.View>;
}

function Bubble({ size, label, onPress, style, delay, tail }: {
  size: number;
  label: string;
  onPress: () => void;
  style: StyleProp<ViewStyle>;
  delay: number;
  tail: 'left' | 'right';
}) {
  return (
    <View style={[{ position: 'absolute' }, style]}>
      <Drift delay={delay}>
        <Tap onPress={onPress} label={label}
          style={[styles.bubble, { width: size, height: size, borderRadius: size / 2 }]}>
          <Text style={styles.bubbleText} numberOfLines={4}>{label}</Text>
          <View style={[styles.dot, { width: 18, height: 18, bottom: -8 }, tail === 'right' ? { right: 0 } : { left: 2 }]} />
          <View style={[styles.dot, { width: 10, height: 10, bottom: -22 }, tail === 'right' ? { right: -12 } : { left: -10 }]} />
        </Tap>
      </Drift>
    </View>
  );
}

const styles = StyleSheet.create({
  header: { alignItems: 'center', paddingTop: 24 },
  mail: { position: 'absolute', top: 6, right: 16 },
  stage: { flex: 1 },
  bubbles: { position: 'absolute', left: 0, right: 0, top: 8, height: 140, zIndex: 2 },
  bubble: { backgroundColor: palette.surface, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 10, ...shadow.float },
  bubbleText: { ...type.strong, fontWeight: '700', fontSize: 15, lineHeight: 19, color: palette.text, textAlign: 'center' },
  dot: { position: 'absolute', borderRadius: 18, backgroundColor: palette.surface },
  // Centered under Nico.
  footer: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 14, paddingHorizontal: 20, marginTop: 30 },
  pill: { height: 60, borderRadius: 30, paddingHorizontal: 24, backgroundColor: palette.surface, alignItems: 'center', justifyContent: 'center', ...shadow.float },
  pillTight: { paddingHorizontal: 15 },
  pillText: { ...type.strong, fontWeight: '700', fontSize: 17, color: palette.text },
});
