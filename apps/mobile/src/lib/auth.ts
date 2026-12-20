import * as AppleAuthentication from 'expo-apple-authentication';
import * as Crypto from 'expo-crypto';
import * as Linking from 'expo-linking';
import * as WebBrowser from 'expo-web-browser';

import { api } from './api';
import { supabase } from './supabase';

WebBrowser.maybeCompleteAuthSession();

const CALENDAR_SCOPE = 'https://www.googleapis.com/auth/calendar';

export type SignInResult = { ok: true } | { ok: false; message: string } | { ok: false; cancelled: true };

/**
 * Sign in with Google and connect that Google Calendar in the same step.
 * Supabase hands back Google's tokens with the session; the backend stores
 * them encrypted, so the refresh token never stays on the phone.
 */
export async function signInWithGoogle(): Promise<SignInResult> {
  const redirectTo = Linking.createURL('auth-callback');
  const { data, error } = await supabase.auth.signInWithOAuth({
    provider: 'google',
    options: {
      redirectTo,
      skipBrowserRedirect: true,
      scopes: CALENDAR_SCOPE,
      queryParams: { access_type: 'offline', prompt: 'consent' },
    },
  });
  if (error || !data.url) return { ok: false, message: error?.message ?? "Google sign-in didn't start." };

  const result = await WebBrowser.openAuthSessionAsync(data.url, redirectTo);
  if (result.type !== 'success') return { ok: false, cancelled: true };

  const params = Linking.parse(result.url).queryParams ?? {};
  if (typeof params.error_description === 'string') return { ok: false, message: params.error_description };
  if (typeof params.code !== 'string') return { ok: false, message: "Google didn't send Cal a sign-in code. Try again." };

  const exchanged = await supabase.auth.exchangeCodeForSession(params.code);
  if (exchanged.error) return { ok: false, message: exchanged.error.message };

  const session = exchanged.data.session;
  if (session?.provider_token) {
    try {
      await api('/api/accounts/google/token', {
        method: 'POST',
        body: { access_token: session.provider_token, refresh_token: session.provider_refresh_token ?? null, expires_in: 3600 },
      });
    } catch {
      // Signed in either way; the calendar can be connected again from Me.
    }
  }
  return { ok: true };
}

export function appleSignInAvailable(): Promise<boolean> {
  return AppleAuthentication.isAvailableAsync();
}

export async function signInWithApple(): Promise<SignInResult> {
  // Apple signs a hash of this nonce; Supabase checks it against the original.
  const rawNonce = Crypto.randomUUID();
  const hashedNonce = await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, rawNonce);
  try {
    const credential = await AppleAuthentication.signInAsync({
      requestedScopes: [AppleAuthentication.AppleAuthenticationScope.FULL_NAME, AppleAuthentication.AppleAuthenticationScope.EMAIL],
      nonce: hashedNonce,
    });
    if (!credential.identityToken) return { ok: false, message: "Apple didn't confirm the sign-in. Try again." };
    const { error } = await supabase.auth.signInWithIdToken({ provider: 'apple', token: credential.identityToken, nonce: rawNonce });
    return error ? { ok: false, message: error.message } : { ok: true };
  } catch (caught) {
    if ((caught as { code?: string }).code === 'ERR_REQUEST_CANCELED') return { ok: false, cancelled: true };
    return { ok: false, message: 'Sign in with Apple failed. Try again.' };
  }
}

/** Accepts "(416) 555-0134" or "+1 416 555 0134"; assumes +1 without a country code. */
export function normalizePhone(input: string): string | null {
  const digits = input.replace(/[^\d+]/g, '');
  if (digits.startsWith('+')) return /^\+\d{8,15}$/.test(digits) ? digits : null;
  if (/^\d{10}$/.test(digits)) return `+1${digits}`;
  if (/^1\d{10}$/.test(digits)) return `+${digits}`;
  return null;
}

export type Contact = { kind: 'phone' | 'email'; value: string };

/** Read "Phone or email" as one or the other, or null if it is neither yet. */
export function parseContact(input: string): Contact | null {
  const text = input.trim();
  if (text.includes('@')) return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(text) ? { kind: 'email', value: text.toLowerCase() } : null;
  const phone = normalizePhone(text);
  return phone ? { kind: 'phone', value: phone } : null;
}

/**
 * One way in for everyone: a one-time code by text or email. New people get
 * an account, returning people sign in, so there is no separate sign-up.
 */
export async function sendCode(contact: Contact): Promise<SignInResult> {
  const { error } = contact.kind === 'phone'
    ? await supabase.auth.signInWithOtp({ phone: contact.value })
    : await supabase.auth.signInWithOtp({ email: contact.value, options: { shouldCreateUser: true } });
  return error ? { ok: false, message: friendly(error.message) } : { ok: true };
}

export async function verifyCode(contact: Contact, token: string): Promise<SignInResult> {
  const { error } = contact.kind === 'phone'
    ? await supabase.auth.verifyOtp({ phone: contact.value, token, type: 'sms' })
    : await supabase.auth.verifyOtp({ email: contact.value, token, type: 'email' });
  return error ? { ok: false, message: friendly(error.message) } : { ok: true };
}

function friendly(message: string): string {
  if (/expired|invalid/i.test(message)) return "That code didn't work. Check it, or send a new one.";
  if (/rate|security purposes/i.test(message)) return 'Too many tries. Wait a minute, then send a new code.';
  if (/provider|sms|unsupported phone/i.test(message)) return "Text codes aren't set up yet. Use your email for now.";
  return message;
}
