import * as AuthSession from 'expo-auth-session';
import * as WebBrowser from 'expo-web-browser';
import { useState } from 'react';
import { Platform } from 'react-native';

import { api, ApiError } from './api';
import { config } from './config';
import type { AccountsPayload } from './types';
import { startWebGoogleConnect } from './web-google';

WebBrowser.maybeCompleteAuthSession();

const discovery = {
  authorizationEndpoint: 'https://accounts.google.com/o/oauth2/v2/auth',
  tokenEndpoint: 'https://oauth2.googleapis.com/token',
};

/** Google's iOS clients redirect to the client id written backwards. */
function iosRedirectUri(clientId: string): string {
  return `${clientId.split('.').reverse().join('.')}:/oauthredirect`;
}

/**
 * Connect a Google account. Any number can be connected (personal, work,
 * club). The app only gets a one-time code; the backend trades it for tokens,
 * so refresh tokens never live on the phone.
 */
export function useGoogleConnect(onConnected: (payload: AccountsPayload) => void) {
  const clientId = config.googleIosClientId;
  const redirectUri = clientId ? iosRedirectUri(clientId) : AuthSession.makeRedirectUri();
  const [request, , promptAsync] = AuthSession.useAuthRequest(
    {
      clientId: clientId || 'missing',
      redirectUri,
      scopes: ['openid', 'email', 'https://www.googleapis.com/auth/calendar'],
      usePKCE: true,
      extraParams: { access_type: 'offline', prompt: 'consent select_account' },
    },
    discovery,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function connect() {
    if (Platform.OS === 'web') {
      // The website goes to Google in this tab and comes back to /google-callback.
      setError(null);
      setBusy(true);
      try {
        await startWebGoogleConnect();
      } catch (caught) {
        setBusy(false);
        setError(caught instanceof ApiError ? caught.message : "Google sign-in didn't start. Try again.");
      }
      return;
    }
    if (!clientId) {
      setError('Add EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID to apps/mobile/.env to connect Google.');
      return;
    }
    if (!request) return;
    setError(null);
    setBusy(true);
    try {
      const result = await promptAsync();
      if (result.type !== 'success') return;
      const payload = await api<AccountsPayload>('/api/accounts/google/code', {
        method: 'POST',
        body: { code: result.params.code, code_verifier: request.codeVerifier, redirect_uri: redirectUri, client_id: clientId },
      });
      onConnected(payload);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Google sign-in didn't finish. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return { connect, busy, error, ready: !!request };
}
