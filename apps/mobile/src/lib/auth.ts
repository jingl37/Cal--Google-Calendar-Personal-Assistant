import * as AppleAuthentication from 'expo-apple-authentication';
import * as Crypto from 'expo-crypto';
import * as Linking from 'expo-linking';
import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';

import { api } from './api';
import { supabase } from './supabase';

WebBrowser.maybeCompleteAuthSession();

const CALENDAR_SCOPE = 'https://www.googleapis.com/auth/calendar';

export type SignInResult = { ok: true } | { ok: false; message: string } | { ok: false; cancelled: true };

/**
 * Where Google sign-in comes back to on the phone.
 *
 * In Expo Go the app's own address holds the Mac's IP (exp://10.0.0.5:8081/...).
 * Supabase refuses every IP address except this device's own, even when the
 * Redirect URLs list allows it, and sends people to the Site URL instead.
 * iOS closes the sign-in window on the exp:// part alone and hands the address
 * to the app without opening it, so 127.0.0.1 works in place of the Mac's IP.
 */
export function phoneReturnAddress(address: string): string {
  return Platform.OS === 'ios' ? address.replace(/^(exps?:\/\/)\d{1,3}(\.\d{1,3}){3}(?=[:/]|$)/, (_, scheme) => `${scheme}127.0.0.1`) : address;
}

/**
 * Sign in with Google and connect that Google Calendar in the same step.
 * Supabase hands back Google's tokens with the session; the backend stores
 * them encrypted, so the refresh token never stays on the phone.
 */
export async function signInWithGoogle(): Promise<SignInResult> {
  if (Platform.OS === 'web') {
    // On the website, go to Google in the same tab and come back to
    // /auth-callback, which finishes the sign-in. Popups get blocked or lost.
    const { error } = await supabase.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${window.location.origin}/auth-callback`,
        scopes: CALENDAR_SCOPE,
        queryParams: { access_type: 'offline', prompt: 'consent' },
      },
    });
    return error ? { ok: false, message: error.message } : { ok: false, cancelled: true };
  }
  const redirectTo = phoneReturnAddress(Linking.createURL('auth-callback'));
  if (__DEV__) console.log(`[Lately] Google sign-in returns to ${redirectTo}`);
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

  if (__DEV__) {
    const sent = new URL(data.url).searchParams.get('redirect_to');
    if (sent !== redirectTo) console.log(`[Lately] Supabase was asked to return to ${sent}`);
  }
  const result = await WebBrowser.openAuthSessionAsync(data.url, redirectTo);
  if (result.type !== 'success') return { ok: false, cancelled: true };

  const params = Linking.parse(result.url).queryParams ?? {};
  if (typeof params.error_description === 'string') return { ok: false, message: params.error_description };
  if (typeof params.code !== 'string') return { ok: false, message: "Google didn't send Lately a sign-in code. Try again." };

  return finishGoogleSignIn(params.code);
}

/** Trade Google's one-time code for a session, and hand the calendar tokens to the backend. */
export async function finishGoogleSignIn(code: string): Promise<SignInResult> {
  const exchanged = await supabase.auth.exchangeCodeForSession(code);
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

export type FieldError = { field: 'name' | 'email' | 'password'; message: string };

/** Sign in with an email and password. Problems come back with the field they belong to. */
export async function signInWithPassword(email: string, password: string): Promise<SignInResult | FieldError> {
  const { error } = await supabase.auth.signInWithPassword({ email: email.trim().toLowerCase(), password });
  return error ? fieldError(error.message) : { ok: true };
}

/** Create an account. If Supabase wants the email confirmed first, say so. */
export async function createAccount(name: string, email: string, password: string): Promise<SignInResult | FieldError> {
  const { data, error } = await supabase.auth.signUp({
    email: email.trim().toLowerCase(),
    password,
    options: { data: { full_name: name.trim() } },
  });
  if (error) return fieldError(error.message);
  if (!data.session) return { field: 'email', message: 'Confirm your email from your inbox, then sign in' };
  return { ok: true };
}

function fieldError(message: string): FieldError | SignInResult {
  if (/invalid login|invalid credentials/i.test(message)) return { ok: false, message: 'Wrong email or password' };
  if (/not confirmed/i.test(message)) return { field: 'email', message: 'Confirm your email from your inbox, then sign in' };
  if (/already registered|already exists/i.test(message)) return { field: 'email', message: 'That email already has an account' };
  if (/password/i.test(message) && /least|short|weak|characters/i.test(message)) return { field: 'password', message: 'Use a password with 6 or more characters' };
  if (/email/i.test(message) && /invalid|valid/i.test(message)) return { field: 'email', message: 'Check your email address' };
  if (/rate|security purposes|too many/i.test(message)) return { field: 'password', message: 'Wait a minute, then try again' };
  return { ok: false, message };
}
