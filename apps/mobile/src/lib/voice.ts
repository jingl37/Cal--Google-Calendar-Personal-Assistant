import { RecordingPresets, requestRecordingPermissionsAsync, setAudioModeAsync, useAudioRecorder } from 'expo-audio';
import { useRef, useState } from 'react';
import { Platform } from 'react-native';

import { api, ApiError } from './api';
import { appendFile } from './attach';
import { haptic } from './haptics';

type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

function browserRecognition(): Recognition | null {
  if (Platform.OS !== 'web' || typeof window === 'undefined') return null;
  const w = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
  const Ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
  return Ctor ? new Ctor() : null;
}

export type VoiceState = 'idle' | 'listening' | 'thinking';

/**
 * Push-to-talk. Hold to listen, let go to get the words back.
 * In a browser the browser's own speech recognition does the work. On the
 * phone the clip goes to Lately's server to be turned into text.
 */
export function useHoldToTalk(onText: (text: string) => void) {
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const [state, setState] = useState<VoiceState>('idle');
  const [heard, setHeard] = useState('');
  const [error, setError] = useState<string | null>(null);
  const recognition = useRef<Recognition | null>(null);
  const transcript = useRef('');
  const startedAt = useRef(0);
  const wantStop = useRef(false);

  async function start() {
    if (state !== 'idle') return;
    setError(null);
    setHeard('');
    transcript.current = '';
    wantStop.current = false;
    startedAt.current = Date.now();
    haptic.pick();

    if (Platform.OS === 'web') {
      const rec = browserRecognition();
      if (!rec) {
        setError('This browser can\u2019t listen. Try Chrome or Safari, or type instead.');
        return;
      }
      rec.lang = navigator.language || 'en-US';
      rec.interimResults = true;
      rec.continuous = true;
      rec.onresult = (e) => {
        const words = Array.from(e.results).map((r) => r[0]?.transcript ?? '').join(' ').trim();
        transcript.current = words;
        setHeard(words);
      };
      rec.onerror = (e) => {
        if (e.error === 'not-allowed') setError('Allow the microphone for this site, then hold again.');
        else if (e.error !== 'aborted' && e.error !== 'no-speech') setError('I couldn\u2019t hear that. Try again.');
      };
      rec.onend = () => {
        recognition.current = null;
        setState('idle');
        const words = transcript.current.trim();
        if (words) onText(words);
      };
      recognition.current = rec;
      setState('listening');
      rec.start();
      return;
    }

    const permission = await requestRecordingPermissionsAsync();
    if (!permission.granted) {
      setError('Nico needs the microphone. Turn it on in Settings, or type instead.');
      return;
    }
    await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
    await recorder.prepareToRecordAsync();
    recorder.record();
    setState('listening');
    // Let go before recording began: stop right away.
    if (wantStop.current) stop();
  }

  async function stop() {
    wantStop.current = true;
    if (state === 'idle' && !recognition.current && !recorder.isRecording) return;
    haptic.tap();
    if (recognition.current) {
      recognition.current.stop();
      return;
    }
    if (!recorder.isRecording) return;
    await recorder.stop();
    await setAudioModeAsync({ allowsRecording: false });
    const uri = recorder.uri;
    if (Date.now() - startedAt.current < 500 || !uri) {
      setState('idle');
      setError('Hold a little longer while you talk.');
      return;
    }
    setState('thinking');
    try {
      const form = new FormData();
      await appendFile(form, 'file', { uri, name: 'voice.m4a', mime: 'audio/m4a' });
      const { text } = await api<{ text: string }>('/api/voice', { method: 'POST', body: form });
      if (text.trim()) onText(text.trim());
      else setError('I didn\u2019t catch any words. Try again.');
    } catch (caught) {
      setError(caught instanceof ApiError && (caught.status === 404 || caught.status === 405)
        ? 'Lately\u2019s server needs a restart to hear you. Type for now.'
        : caught instanceof ApiError ? caught.message : 'I couldn\u2019t hear that. Try again.');
    } finally {
      setState('idle');
    }
  }

  return { state, heard, error, start, stop, clearError: () => setError(null) };
}
