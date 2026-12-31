import { Redirect, router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Platform, Text, View } from 'react-native';

import { Dado } from '@/components/dado/dado';
import { Button } from '@/components/ui';
import { finishGoogleSignIn } from '@/lib/auth';
import { palette, type } from '@/lib/theme';

/**
 * Google sign-in comes back here. On the phone the sign-in screen has
 * already finished the session, so this only moves on. On the website the
 * page itself trades the code for a session.
 */
export default function AuthCallback() {
  const params = useLocalSearchParams<{ code?: string; error_description?: string }>();
  const [problem, setProblem] = useState<string | null>(params.error_description ?? null);
  const started = useRef(false);

  useEffect(() => {
    if (Platform.OS !== 'web' || !params.code || started.current) return;
    started.current = true;
    finishGoogleSignIn(params.code).then((result) => {
      if (result.ok) router.replace('/');
      else if ('message' in result) setProblem(result.message);
    });
  }, [params.code]);

  if (Platform.OS !== 'web' || (!params.code && !problem)) return <Redirect href="/" />;

  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24, backgroundColor: palette.background }}>
      <Dado size={180} mood={problem ? 'nope' : 'ready'} />
      <Text style={[type.heading, { color: palette.text, textAlign: 'center' }]}>
        {problem ?? 'Signing you in\u2026'}
      </Text>
      {problem ? <Button label="Back to sign in" kind="soft" onPress={() => router.replace('/sign-in')} style={{ width: 260 }} /> : null}
    </View>
  );
}
