import { useCallback, useEffect, useRef, useState } from 'react';
import type { ArmorVerdict } from '../types';

export type VoiceUIState =
  | 'idle'
  | 'connecting'
  | 'listening'
  | 'processing'
  | 'speaking'
  | 'interrupted'
  | 'reconnecting'
  | 'error';

export interface LiveTranscriptItem {
  id: string;
  role: 'user' | 'concierge' | 'system';
  text: string;
  armor?: ArmorVerdict;
}

interface UseGeminiLiveOptions {
  ownerId: string;
  projectId?: string;
  language?: 'en' | 'hi';
  onPlanCreated?: (projectId: string) => void;
  onProjectUpdated?: (projectId: string) => void;
  onBlueprintRequested?: (topic: string) => void;
}

function float32ToPcm16Bytes(float32: Float32Array): Uint8Array {
  const buffer = new ArrayBuffer(float32.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < float32.length; i++) {
    const sample = Math.max(-1, Math.min(1, float32[i]));
    view.setInt16(i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
  }
  return new Uint8Array(buffer);
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = '';
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToPcmFloat32(b64: string): Float32Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  const view = new DataView(bytes.buffer);
  const samples = new Float32Array(bytes.byteLength / 2);
  for (let i = 0; i < samples.length; i++) {
    samples[i] = view.getInt16(i * 2, true) / 32768.0;
  }
  return samples;
}

function resampleTo16k(input: Float32Array, inputRate: number): Float32Array {
  if (inputRate === 16000) return input;
  const ratio = inputRate / 16000;
  const outLen = Math.floor(input.length / ratio);
  const output = new Float32Array(outLen);
  for (let i = 0; i < outLen; i++) {
    output[i] = input[Math.floor(i * ratio)];
  }
  return output;
}

export function useGeminiLive({
  ownerId,
  projectId,
  language = 'en',
  onPlanCreated,
  onProjectUpdated,
  onBlueprintRequested,
}: UseGeminiLiveOptions) {
  const [uiState, setUiState] = useState<VoiceUIState>('idle');
  const [connected, setConnected] = useState(false);
  const [micActive, setMicActive] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [transcripts, setTranscripts] = useState<LiveTranscriptItem[]>([]);

  const mutedRef = useRef(false);
  mutedRef.current = muted;
  const micActiveRef = useRef(false);
  micActiveRef.current = micActive;
  const sessionActiveRef = useRef(false);
  const sessionIdRef = useRef<string | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const reconnectAttemptRef = useRef(0);

  const wsRef = useRef<WebSocket | null>(null);
  const prevLangRef = useRef(language);
  useEffect(() => {
    if (prevLangRef.current === language) return;
    prevLangRef.current = language;
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN && sessionActiveRef.current) {
      ws.send(JSON.stringify({ type: 'set_language', language }));
    }
  }, [language]);
  const captureCtxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const playCtxRef = useRef<AudioContext | null>(null);
  const nextPlayTimeRef = useRef(0);
  const activeSourcesRef = useRef<Set<AudioBufferSourceNode>>(new Set());

  const stopPlayback = useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.stop();
      } catch {
        // already stopped
      }
    }
    activeSourcesRef.current.clear();
    nextPlayTimeRef.current = 0;
    setSpeaking(false);
  }, []);

  const playAudioChunk = useCallback((b64: string) => {
    if (!playCtxRef.current) {
      playCtxRef.current = new AudioContext({ sampleRate: 24000 });
    }
    const ctx = playCtxRef.current;
    if (ctx.state === 'suspended') {
      void ctx.resume();
    }
    const samples = base64ToPcmFloat32(b64);
    const audioBuf = ctx.createBuffer(1, samples.length, 24000);
    audioBuf.copyToChannel(new Float32Array(samples), 0);
    const src = ctx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(ctx.destination);
    activeSourcesRef.current.add(src);
    setSpeaking(true);
    setUiState('speaking');
    src.onended = () => {
      activeSourcesRef.current.delete(src);
      if (activeSourcesRef.current.size === 0) {
        setSpeaking(false);
        setUiState((prev) =>
          prev === 'speaking' ? (micActiveRef.current ? 'listening' : 'idle') : prev
        );
      }
    };
    const startAt = Math.max(ctx.currentTime, nextPlayTimeRef.current);
    src.start(startAt);
    nextPlayTimeRef.current = startAt + audioBuf.duration;
  }, []);

  const stopMicHardware = useCallback(() => {
    setMicActive(false);
    setAudioLevel(0);
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (captureCtxRef.current) {
      void captureCtxRef.current.close();
      captureCtxRef.current = null;
    }
  }, []);

  const openWebSocket = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;
    setLiveError(null);
    setUiState((prev) => (prev === 'reconnecting' ? 'reconnecting' : 'connecting'));

    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const qs = new URLSearchParams({ owner_id: ownerId, lang: language });
    if (projectId) qs.set('project_id', projectId);
    if (sessionIdRef.current) qs.set('session_id', sessionIdRef.current);

    const ws = new WebSocket(`${proto}//${window.location.host}/ws/live?${qs.toString()}`);

    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data as string) as {
        type: string;
        session_id?: string;
        data?: string;
        text?: string;
        message?: string;
        project_id?: string;
        verdict?: ArmorVerdict;
        armor_verdict?: ArmorVerdict;
      };

      if (msg.type === 'ready') {
        setConnected(true);
        reconnectAttemptRef.current = 0;
        if (msg.session_id) {
          sessionIdRef.current = msg.session_id;
          setSessionId(msg.session_id);
        }
        setUiState(micActiveRef.current ? 'listening' : 'idle');
      } else if (msg.type === 'reconnecting') {
        setUiState('reconnecting');
      } else if (msg.type === 'audio' && msg.data) {
        playAudioChunk(msg.data);
      } else if (msg.type === 'turn_complete') {
        if (activeSourcesRef.current.size === 0) {
          setSpeaking(false);
          setUiState(micActiveRef.current ? 'listening' : 'idle');
        }
      } else if (msg.type === 'interrupted') {
        stopPlayback();
        setUiState('interrupted');
        window.setTimeout(() => {
          setUiState((prev) =>
            prev === 'interrupted' ? (micActiveRef.current ? 'listening' : 'idle') : prev
          );
        }, 250);
      } else if (msg.type === 'input_transcript' && msg.text) {
        setUiState((prev) => (prev === 'speaking' ? 'speaking' : 'processing'));
        setTranscripts((prev) => {
          const last = prev[prev.length - 1];
          if (last && last.role === 'user') {
            return [
              ...prev.slice(0, -1),
              { ...last, text: `${last.text} ${msg.text!}`.trim(), armor: msg.armor_verdict },
            ];
          }
          return [
            ...prev,
            {
              id: `${Date.now()}-${Math.random()}`,
              role: 'user',
              text: msg.text!,
              armor: msg.armor_verdict,
            },
          ];
        });
      } else if ((msg.type === 'output_transcript' || msg.type === 'output_text') && msg.text) {
        setTranscripts((prev) => {
          const last = prev[prev.length - 1];
          if (last && last.role === 'concierge') {
            return [...prev.slice(0, -1), { ...last, text: `${last.text} ${msg.text!}`.trim() }];
          }
          return [
            ...prev,
            { id: `${Date.now()}-${Math.random()}`, role: 'concierge', text: msg.text! },
          ];
        });
      } else if (msg.type === 'blocked' || msg.type === 'error') {
        setLiveError(msg.message ?? 'Live session error');
        setUiState('error');
        setTranscripts((prev) => [
          ...prev,
          {
            id: `${Date.now()}-${Math.random()}`,
            role: 'system',
            text: msg.message ?? 'Blocked or error',
          },
        ]);
      } else if (msg.type === 'plan_created' && msg.project_id) {
        onPlanCreated?.(msg.project_id);
      } else if (msg.type === 'project_updated' && msg.project_id) {
        onProjectUpdated?.(msg.project_id);
      } else if (msg.type === 'blueprint_requested') {
        onBlueprintRequested?.((msg as { topic?: string }).topic ?? 'Discussed System');
      } else if (msg.type === 'session_ended') {
        sessionActiveRef.current = false;
        setConnected(false);
        setUiState('idle');
      }
    };

    ws.onclose = () => {
      setConnected(false);
      wsRef.current = null;
      if (sessionActiveRef.current) {
        // Automatic reconnection with exponential backoff without making user re-click mic
        setUiState('reconnecting');
        const delay = Math.min(500 * Math.pow(2, reconnectAttemptRef.current), 8000);
        reconnectAttemptRef.current += 1;
        reconnectTimerRef.current = window.setTimeout(() => {
          if (sessionActiveRef.current) {
            openWebSocket();
          }
        }, delay);
      } else {
        setUiState('idle');
      }
    };

    ws.onerror = () => {
      setLiveError('WebSocket connection interrupted with Gemini Live.');
      if (!sessionActiveRef.current) {
        setUiState('error');
      }
    };

    wsRef.current = ws;
  }, [language, onBlueprintRequested, onPlanCreated, onProjectUpdated, ownerId, playAudioChunk, projectId, stopPlayback]);

  const startMic = useCallback(async () => {
    sessionActiveRef.current = true;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      openWebSocket();
    }
    if (streamRef.current) {
      setMicActive(true);
      setUiState('listening');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      streamRef.current = stream;
      const ctx = new AudioContext();
      captureCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(2048, 1, 1);
      processor.onaudioprocess = (event) => {
        if (mutedRef.current || wsRef.current?.readyState !== WebSocket.OPEN) {
          setAudioLevel(0);
          return;
        }
        const float32 = event.inputBuffer.getChannelData(0);
        let sum = 0;
        for (let i = 0; i < float32.length; i += 4) {
          sum += float32[i] * float32[i];
        }
        const rms = Math.sqrt(sum / (float32.length / 4));
        setAudioLevel(Math.min(1, rms * 5));
        const downsampled = resampleTo16k(float32, ctx.sampleRate);
        const pcm = float32ToPcm16Bytes(downsampled);
        wsRef.current.send(
          JSON.stringify({ type: 'audio', data: bytesToBase64(pcm) })
        );
      };
      source.connect(processor);
      processor.connect(ctx.destination);
      setMicActive(true);
      setUiState((prev) => (prev === 'connecting' ? 'connecting' : 'listening'));
    } catch (err) {
      const msg =
        err instanceof Error
          ? `Microphone access failed: ${err.message}`
          : 'Microphone permission denied';
      setLiveError(msg);
      setUiState('error');
    }
  }, [openWebSocket]);

  const pauseMic = useCallback(() => {
    setMicActive(false);
    setAudioLevel(0);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'audio_end' }));
    }
    setUiState('idle');
  }, []);

  const endConversation = useCallback(() => {
    sessionActiveRef.current = false;
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
    stopPlayback();
    stopMicHardware();
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: 'end_session' }));
      wsRef.current.close();
    }
    wsRef.current = null;
    sessionIdRef.current = null;
    setSessionId(null);
    setConnected(false);
    setMuted(false);
    setUiState('idle');
  }, [stopMicHardware, stopPlayback]);

  const sendLiveText = useCallback((text: string) => {
    if (wsRef.current?.readyState !== WebSocket.OPEN) return;
    setUiState('processing');
    wsRef.current.send(JSON.stringify({ type: 'text', text }));
    setTranscripts((prev) => [
      ...prev,
      { id: `${Date.now()}-${Math.random()}`, role: 'user', text },
    ]);
  }, []);

  useEffect(() => endConversation, [endConversation]);

  return {
    uiState,
    connected,
    micActive,
    muted,
    setMuted,
    speaking,
    audioLevel,
    sessionId,
    liveError,
    transcripts,
    connect: openWebSocket,
    disconnect: endConversation,
    startMic,
    stopMic: pauseMic,
    pauseMic,
    endConversation,
    stopPlayback,
    sendLiveText,
  };
}
