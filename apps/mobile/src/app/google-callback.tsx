import { Redirect, router, useLocalSearchParams, type Href } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Platform, Text, View } from 'react-native';

import { Dado } from '@/components/dado/dado';
import { Button } from '@/components/ui';
import { ApiError } from '@/lib/api';
import { palette, type } from '@/lib/theme';
import { finishWebGoogleConnect } from '@/lib/web-google';

/** The website comes back here after Connect Google Calendar. */
export default function GoogleCallback() {
  const params = useLocalSearchParams<{ code?: string; state?: string; error?: string }>();
  const [problem, setProblem] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    // Google's code works once, so never send it twice.
    if (Platform.OS !== 'web' || started.current) return;
    started.current = true;
    finishWebGoogleConnect(params).then((result) => {
      if ('back' in result) router.replace(result.back as Href);
      else setProblem(result.problem);
    }).catch((caught) => setProblem(caught instanceof ApiError ? caught.message : "Google Calendar didn't connect. Try again."));
  }, [params]);

  if (Platform.OS !== 'web') return <Redirect href="/" />;
  return (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', gap: 16, padding: 24, backgroundColor: palette.background }}>
      <Dado size={180} mood={problem ? 'nope' : 'ready'} />
      <Text role={problem ? 'alert' : undefined} style={[type.heading, { color: palette.text, textAlign: 'center', maxWidth: 420 }]}>
        {problem ?? 'Connecting your calendar\u2026'}
      </Text>
      {problem ? <Button label="Back to Me" kind="soft" onPress={() => router.replace('/me')} style={{ width: 260 }} /> : null}
    </View>
  );
}
