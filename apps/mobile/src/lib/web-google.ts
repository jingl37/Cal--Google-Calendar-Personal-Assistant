import * as Crypto from 'expo-crypto';

import { api } from './api';
import type { AccountsPayload } from './types';

const KEY = 'cal.googleConnect';
const MISSING = "That Google sign-in didn't start here. Try connecting again.";

type Pending = { verifier: string; state: string; clientId: string; back: string };

function base64Url(base64: string): string {
  return base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function random(): string {
  return base64Url(btoa(String.fromCharCode(...Crypto.getRandomBytes(32))));
}

function returnAddress(): string {
  return `${window.location.origin}/google-callback`;
}

/** Leave for Google's sign-in page. The one-time secret (PKCE) waits in this tab. */
export async function startWebGoogleConnect(): Promise<void> {
  const { client_id: clientId } = await api<{ client_id: string }>('/api/accounts/google/client');
  const pending: Pending = { verifier: random(), state: random(), clientId, back: window.location.pathname };
  const challenge = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, pending.verifier, { encoding: Crypto.CryptoEncoding.BASE64 });
  window.sessionStorage.setItem(KEY, JSON.stringify(pending));
  window.location.assign(`https://accounts.google.com/o/oauth2/v2/auth?${new URLSearchParams({
    client_id: clientId,
    redirect_uri: returnAddress(),
    response_type: 'code',
    scope: 'openid email https://www.googleapis.com/auth/calendar',
    code_challenge: base64Url(challenge),
    code_challenge_method: 'S256',
    state: pending.state,
    access_type: 'offline',
    prompt: 'consent select_account',
  })}`);
}

/** Back from Google: check it is our own request, then let the server finish. Returns the page to go to. */
export async function finishWebGoogleConnect(params: { code?: string; state?: string; error?: string }): Promise<{ back: string } | { problem: string }> {
  const saved = window.sessionStorage.getItem(KEY);
  window.sessionStorage.removeItem(KEY);
  const pending: Pending | null = saved ? JSON.parse(saved) : null;
  if (params.error === 'access_denied') return { back: pending?.back ?? '/me' };
  if (!pending || !params.code || params.state !== pending.state) return { problem: MISSING };
  await api<AccountsPayload>('/api/accounts/google/code', {
    method: 'POST',
    body: { code: params.code, code_verifier: pending.verifier, redirect_uri: returnAddress(), client_id: pending.clientId },
  });
  return { back: pending.back };
}
