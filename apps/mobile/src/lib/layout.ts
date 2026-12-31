import { Platform, useWindowDimensions } from 'react-native';

// Three widths only (VectorLab viewports): narrow phones, medium tablets and
// small windows, wide desktops. The website switches to a sidebar at wide.
export const VP = { medium: 768, wide: 1024, page: 1120 } as const;

export type Layout = { wide: boolean; medium: boolean; web: boolean; width: number; height: number };

export function useLayout(): Layout {
  const { width, height } = useWindowDimensions();
  const web = Platform.OS === 'web';
  return { web, width, height, wide: web && width >= VP.wide, medium: width >= VP.medium };
}

export const SIDEBAR_WIDTH = 248;
