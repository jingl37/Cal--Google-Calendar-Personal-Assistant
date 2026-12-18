import { useEffect, useState } from 'react';
import { Animated, Easing } from 'react-native';
import Svg, { Circle, Ellipse, Path, Rect } from 'react-native-svg';

export type MascotMood = 'idle' | 'thinking' | 'happy' | 'oops';

/**
 * Stand-in for Cal's character until J picks one of the mascot directions in
 * the plan (page buddy, mochi clock or sprout). It already takes the moods
 * the real one needs, so swapping the drawing (or a Rive file) is local.
 */
export function Mascot({ size = 56, mood = 'idle', color = '#7C6CF2' }: { size?: number; mood?: MascotMood; color?: string }) {
  const [bob] = useState(() => new Animated.Value(0));

  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(bob, { toValue: 1, duration: mood === 'thinking' ? 350 : 1400, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
        Animated.timing(bob, { toValue: 0, duration: mood === 'thinking' ? 350 : 1400, easing: Easing.inOut(Easing.quad), useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [bob, mood]);

  const translateY = bob.interpolate({ inputRange: [0, 1], outputRange: [0, -size * 0.05] });
  const eyeY = mood === 'thinking' ? 21 : 24;

  return (
    <Animated.View style={{ width: size, height: size, transform: [{ translateY }] }}>
      <Svg width={size} height={size} viewBox="0 0 56 56">
        {/* body: a soft calendar page */}
        <Rect x={6} y={10} width={44} height={40} rx={14} fill={color} />
        <Rect x={6} y={10} width={44} height={12} rx={6} fill="#000" opacity={0.12} />
        <Circle cx={18} cy={9} r={3} fill={color} />
        <Circle cx={38} cy={9} r={3} fill={color} />
        {mood === 'oops' ? (
          <>
            <Path d="M17 23 l6 4 M23 23 l-6 4" stroke="#fff" strokeWidth={2.4} strokeLinecap="round" />
            <Path d="M33 23 l6 4 M39 23 l-6 4" stroke="#fff" strokeWidth={2.4} strokeLinecap="round" />
          </>
        ) : mood === 'happy' ? (
          <>
            <Path d="M17 27 q3 -5 6 0" stroke="#fff" strokeWidth={2.6} fill="none" strokeLinecap="round" />
            <Path d="M33 27 q3 -5 6 0" stroke="#fff" strokeWidth={2.6} fill="none" strokeLinecap="round" />
          </>
        ) : (
          <>
            <Ellipse cx={20} cy={eyeY + 2} rx={3} ry={3.6} fill="#fff" />
            <Ellipse cx={36} cy={eyeY + 2} rx={3} ry={3.6} fill="#fff" />
          </>
        )}
        <Ellipse cx={14} cy={35} rx={3.5} ry={2} fill="#fff" opacity={0.35} />
        <Ellipse cx={42} cy={35} rx={3.5} ry={2} fill="#fff" opacity={0.35} />
        <Path
          d={mood === 'oops' ? 'M24 40 q4 -3 8 0' : 'M24 37 q4 4 8 0'}
          stroke="#fff"
          strokeWidth={2.4}
          fill="none"
          strokeLinecap="round"
        />
      </Svg>
    </Animated.View>
  );
}
