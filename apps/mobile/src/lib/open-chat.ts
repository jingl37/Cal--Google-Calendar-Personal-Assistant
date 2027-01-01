import { router } from 'expo-router';

/**
 * Open the chat with a greeting or a first message. They stay in the app's
 * memory: in the address they'd end up in the browser's history.
 */
type Opening = { prompt?: string; hello?: string };
let opening: Opening = {};

export function openChat(next: Opening = {}) {
  opening = next;
  router.push('/chat');
}

export const chatOpening = () => opening;

/** A first message is sent once, even if the chat comes back on screen. */
export function usedChatOpening() {
  opening = {};
}
