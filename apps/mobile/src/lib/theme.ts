// "Fresh greens, yellow Dado" (J's pick, Dec 20). Light only: the cream and
// lime palette is the brand, so the app keeps it in dark mode too.
export const palette = {
  background: '#F0E8D2', // cream
  surface: '#FBF8EF', // warm white cards
  sunken: '#F0E8D2', // inputs inside cards
  lime: '#AEC867', // progress, main event, busy days
  limeDeep: '#749857', // progress track
  limeSoft: '#DCE6BF', // selected tab, small icon tiles
  text: '#2F4733', // dark green text and buttons
  textMuted: '#5B6552',
  line: '#DED5BF',
  ring: '#8A8A72',
  switchOff: '#B3AE9B',
  danger: '#B3261E',
  white: '#FFFFFF',
  busy: ['#FBF8EF', '#E3EACB', '#C6D996', '#9FBE63'] as const,
};

export type Palette = typeof palette;

/** Kept as a hook so screens read the same palette however it is chosen later. */
export function usePalette(): Palette {
  return palette;
}

export const shadow = {
  card: { shadowColor: '#3C4628', shadowOpacity: 0.06, shadowRadius: 14, shadowOffset: { width: 0, height: 2 }, elevation: 2 },
  float: { shadowColor: '#3C4628', shadowOpacity: 0.1, shadowRadius: 20, shadowOffset: { width: 0, height: 6 }, elevation: 4 },
};

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 32 };
export const radius = { sm: 14, md: 18, lg: 22, card: 28, pill: 999 };
export const type = {
  hero: { fontSize: 42, fontWeight: '700' as const, letterSpacing: -1.2, lineHeight: 46 },
  title: { fontSize: 40, fontWeight: '700' as const, letterSpacing: -1.2, lineHeight: 44 },
  heading: { fontSize: 19, fontWeight: '700' as const },
  body: { fontSize: 17, fontWeight: '400' as const, lineHeight: 22 },
  strong: { fontSize: 17, fontWeight: '600' as const },
  small: { fontSize: 15, fontWeight: '400' as const },
  caption: { fontSize: 13, fontWeight: '400' as const },
};
