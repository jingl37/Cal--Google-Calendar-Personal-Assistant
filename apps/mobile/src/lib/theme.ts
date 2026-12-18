import { useColorScheme } from 'react-native';

// The calendar stays calm; the mascot carries the personality.
const light = {
  background: '#FBFAF7',
  surface: '#FFFFFF',
  surfaceMuted: '#F3F1EC',
  border: '#E8E5DE',
  text: '#1F1D2B',
  textMuted: '#6B6880',
  accent: '#7C6CF2',
  accentSoft: '#EEEBFF',
  danger: '#D64545',
  success: '#2E9E6A',
  warning: '#C98A1B',
};

const dark: typeof light = {
  background: '#141318',
  surface: '#1E1D24',
  surfaceMuted: '#26252D',
  border: '#33313B',
  text: '#F4F3F8',
  textMuted: '#A3A0B5',
  accent: '#9A8DF7',
  accentSoft: '#2C2847',
  danger: '#F06B6B',
  success: '#4CC38A',
  warning: '#E5A93B',
};

export type Palette = typeof light;

export function usePalette(): Palette {
  return useColorScheme() === 'dark' ? dark : light;
}

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 };
export const radius = { sm: 8, md: 12, lg: 16, pill: 999 };
export const type = {
  title: { fontSize: 28, fontWeight: '700' as const, letterSpacing: -0.4 },
  heading: { fontSize: 17, fontWeight: '600' as const },
  body: { fontSize: 15, fontWeight: '400' as const, lineHeight: 21 },
  small: { fontSize: 13, fontWeight: '400' as const },
  label: { fontSize: 12, fontWeight: '600' as const, letterSpacing: 0.4 },
};
