import { useSyncExternalStore } from 'react';
import { Platform } from 'react-native';

/** The website's sidebar: open or closed, remembered in this browser. */
const KEY = 'cal.sidebar';
export const SIDEBAR_WIDTH = 248;
/** Closed, a strip stays for the button that opens it again. */
export const SIDEBAR_CLOSED = 68;

const listeners = new Set<() => void>();
let open = true;
try {
  if (Platform.OS === 'web') open = localStorage.getItem(KEY) !== 'closed';
} catch {
  // Storage is blocked: start open every time.
}

function setOpen(next: boolean) {
  open = next;
  try { localStorage.setItem(KEY, next ? 'open' : 'closed'); } catch { /* not remembered, still works */ }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useSidebar() {
  const isOpen = useSyncExternalStore(subscribe, () => open, () => true);
  return { open: isOpen, width: isOpen ? SIDEBAR_WIDTH : SIDEBAR_CLOSED, setOpen };
}
