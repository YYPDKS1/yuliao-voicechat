import { useCallback, useEffect, useRef } from 'react';
import { arrayBufferToBase64, concatFloat32, downsampleTo16k, encodeWav16k, mapMicError } from '../lib/audio';

export interface CallAudioListenOptions {
  silenceMs?: number;
  maxDurationSec?: number;
}

export interface CallAudioOptions {
  onUtterance: (wavBase64: string, durationSec: number, meta: { bargeIn: boolean }) => void;
  onBargeIn: () => void;
  onTooShort: (bargeIn: boolean) => void;
  onError: (message: string) => void;
}

type Mode = 'idle' | 'listening' | 'armed' | 'barge' | 'paused';

const LEVEL_BARS = 36;
const PROCESSOR_SIZE = 1024;
const DEFAULT_SILENCE_MS = 700;
const DEFAULT_MAX_SEC = 45;
const MIN_SPEECH_MS = 180;
const MIN_UTTERANCE_SEC = 0.28;
// Sustained speech needed to interrupt the assistant hands-free.
const BARGE_TRIGGER_MS = 320;
const BARGE_MIN_RMS = 0.032;
const BARGE_COOLDOWN_MS = 260;
const PREROLL_MAX_SAMPLES = 16000 * 0.6;
const MIC_CONSTRAINT_ATTEMPTS: MediaStreamConstraints[] = [
  {
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    video: false,
  },
  { audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 }, video: false },
  { audio: true, video: false },
];

function isRetryableMicError(err: unknown): boolean {
  const name = (err as { name?: string })?.name || '';
  return (
    name === 'NotReadableError' ||
    name === 'TrackStartError' ||
    name === 'OverconstrainedError' ||
    name === 'AbortError'
  );
}

/**
 * Persistent microphone pipeline for the immersive voice call.
 *
 * The microphone is opened once per call and stays hot across turns (no
 * getUserMedia / AudioContext setup between replies), which cuts per-turn
 * latency. While the assistant is thinking or speaking the same stream acts as
 * a barge-in monitor: sustained speech above the noise floor interrupts the
 * assistant immediately and keeps capturing what the user is saying.
 */
export function useCallAudio(options: CallAudioOptions) {
  const optsRef = useRef(options);
  optsRef.current = options;

  const modeRef = useRef<Mode>('idle');
  const capturingRef = useRef(false);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const sinkRef = useRef<GainNode | null>(null);
  const lifecycleRef = useRef(0);

  const listenOptsRef = useRef<{ silenceMs: number; maxDurationSec: number }>({
    silenceMs: DEFAULT_SILENCE_MS,
    maxDurationSec: DEFAULT_MAX_SEC,
  });
  const chunksRef = useRef<Float32Array[]>([]);
  const preRollRef = useRef<Float32Array[]>([]);
  const preRollSamplesRef = useRef(0);
  const speechStartedRef = useRef(false);
  const speechMsRef = useRef(0);
  const silenceMsRef = useRef(0);
  const noiseFloorRef = useRef(0.004);
  const bargeSpeechMsRef = useRef(0);
  const armedAtRef = useRef(0);
  const captureStartRef = useRef(0);
  const levelsRef = useRef<number[]>(new Array(LEVEL_BARS).fill(0));

  const stopCapture = useCallback((meta: { bargeIn: boolean }, cancelled = false) => {
    const chunks = chunksRef.current;
    chunksRef.current = [];
    preRollRef.current = [];
    preRollSamplesRef.current = 0;
    speechStartedRef.current = false;
    speechMsRef.current = 0;
    silenceMsRef.current = 0;
    bargeSpeechMsRef.current = 0;
    if (cancelled || chunks.length === 0) return;
    const ctx = ctxRef.current;
    const sr = ctx?.sampleRate || 16000;
    try {
      const all = concatFloat32(chunks);
      if (all.length < sr * MIN_UTTERANCE_SEC) {
        optsRef.current.onTooShort(meta.bargeIn);
        return;
      }
      const down = downsampleTo16k(all, sr);
      const wav = encodeWav16k(down, 16000);
      optsRef.current.onUtterance(arrayBufferToBase64(wav), down.length / 16000, meta);
    } catch (err) {
      optsRef.current.onError(`处理录音失败：${(err as Error)?.message || '未知错误'}`);
    }
  }, []);

  const processBlock = useCallback(
    (ev: AudioProcessingEvent) => {
      const mode = modeRef.current;
      if (mode === 'idle' || mode === 'paused') return;
      const ctx = ctxRef.current;
      if (!ctx) return;
      const input = ev.inputBuffer.getChannelData(0);
      const copy = new Float32Array(input.length);
      copy.set(input);
      let sum = 0;
      for (let i = 0; i < copy.length; i++) sum += copy[i] * copy[i];
      const rms = Math.sqrt(sum / copy.length);
      const bars = levelsRef.current;
      for (let i = 0; i < LEVEL_BARS - 1; i++) bars[i] = bars[i + 1];
      bars[LEVEL_BARS - 1] = Math.min(1, Math.pow(rms * 9, 0.7));

      const blockMs = (copy.length / ctx.sampleRate) * 1000;
      const now = performance.now();
      const silenceLimit = listenOptsRef.current.silenceMs;
      const maxMs = listenOptsRef.current.maxDurationSec * 1000;

      if (mode === 'listening' && capturingRef.current) {
        chunksRef.current.push(copy);
        if (!speechStartedRef.current) {
          noiseFloorRef.current = noiseFloorRef.current * 0.92 + rms * 0.08;
        }
        const threshold = Math.max(0.012, noiseFloorRef.current * 3.2);
        if (rms >= threshold) {
          speechStartedRef.current = true;
          speechMsRef.current += blockMs;
          silenceMsRef.current = 0;
        } else if (speechStartedRef.current && rms < threshold * 0.65) {
          silenceMsRef.current += blockMs;
        }
        if (
          (speechStartedRef.current && speechMsRef.current >= MIN_SPEECH_MS && silenceMsRef.current >= silenceLimit) ||
          now - captureStartRef.current >= maxMs
        ) {
          capturingRef.current = false;
          modeRef.current = 'idle';
          window.setTimeout(() => stopCapture({ bargeIn: false }), 0);
        }
        return;
      }

      if (mode === 'armed') {
        preRollRef.current.push(copy);
        preRollSamplesRef.current += copy.length;
        while (preRollSamplesRef.current > PREROLL_MAX_SAMPLES && preRollRef.current.length > 1) {
          const removed = preRollRef.current.shift()!;
          preRollSamplesRef.current -= removed.length;
        }
        if (now - armedAtRef.current < BARGE_COOLDOWN_MS) return;
        if (rms < 0.02) {
          noiseFloorRef.current = noiseFloorRef.current * 0.94 + rms * 0.06;
        }
        const threshold = Math.max(BARGE_MIN_RMS, noiseFloorRef.current * 4.2);
        if (rms >= threshold) {
          bargeSpeechMsRef.current += blockMs;
        } else {
          bargeSpeechMsRef.current = Math.max(0, bargeSpeechMsRef.current - blockMs * 0.9);
        }
        if (bargeSpeechMsRef.current >= BARGE_TRIGGER_MS) {
          modeRef.current = 'barge';
          capturingRef.current = true;
          chunksRef.current = preRollRef.current.slice();
          preRollRef.current = [];
          preRollSamplesRef.current = 0;
          captureStartRef.current = now - bargeSpeechMsRef.current;
          speechStartedRef.current = true;
          speechMsRef.current = bargeSpeechMsRef.current;
          silenceMsRef.current = 0;
          bargeSpeechMsRef.current = 0;
          optsRef.current.onBargeIn();
        }
        return;
      }

      if (mode === 'barge' && capturingRef.current) {
        chunksRef.current.push(copy);
        const threshold = Math.max(0.012, noiseFloorRef.current * 3.2);
        if (rms >= threshold) {
          speechMsRef.current += blockMs;
          silenceMsRef.current = 0;
        } else if (rms < threshold * 0.65) {
          silenceMsRef.current += blockMs;
        }
        if (
          (speechMsRef.current >= MIN_SPEECH_MS && silenceMsRef.current >= silenceLimit) ||
          now - captureStartRef.current >= maxMs
        ) {
          capturingRef.current = false;
          modeRef.current = 'idle';
          window.setTimeout(() => stopCapture({ bargeIn: true }), 0);
        }
      }
    },
    [stopCapture],
  );

  const ensureStream = useCallback(async (): Promise<boolean> => {
    if (streamRef.current && ctxRef.current) return true;
    const token = lifecycleRef.current;
    let stream: MediaStream | null = null;
    let lastErr: unknown = null;
    for (let i = 0; i < MIC_CONSTRAINT_ATTEMPTS.length; i++) {
      try {
        stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINT_ATTEMPTS[i]);
        break;
      } catch (err) {
        lastErr = err;
        if (!isRetryableMicError(err) || i === MIC_CONSTRAINT_ATTEMPTS.length - 1) break;
        await new Promise((resolve) => window.setTimeout(resolve, 120));
        if (lifecycleRef.current !== token) return false;
      }
    }
    if (!stream) {
      console.warn('[call-audio] getUserMedia failed', lastErr);
      if (lifecycleRef.current === token) optsRef.current.onError(mapMicError(lastErr));
      return false;
    }
    if (lifecycleRef.current !== token) {
      stream.getTracks().forEach((t) => t.stop());
      return false;
    }
    let ctx: AudioContext | null = null;
    try {
      const Ctor: typeof AudioContext =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      try {
        ctx = new Ctor({ sampleRate: 16000 });
      } catch {
        ctx = new Ctor();
      }
      if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
      if (lifecycleRef.current !== token) {
        stream.getTracks().forEach((t) => t.stop());
        void ctx.close().catch(() => {});
        return false;
      }
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(PROCESSOR_SIZE, 1, 1);
      const sink = ctx.createGain();
      sink.gain.value = 0;
      source.connect(proc);
      proc.connect(sink);
      sink.connect(ctx.destination);
      proc.onaudioprocess = processBlock;
      streamRef.current = stream;
      ctxRef.current = ctx;
      sourceRef.current = source;
      procRef.current = proc;
      sinkRef.current = sink;
      return true;
    } catch (err) {
      console.warn('[call-audio] audio pipeline setup failed', err);
      stream.getTracks().forEach((t) => t.stop());
      if (ctx) void ctx.close().catch(() => {});
      if (lifecycleRef.current === token) optsRef.current.onError(mapMicError(err));
      return false;
    }
  }, [processBlock]);

  const listen = useCallback(
    async (opts?: CallAudioListenOptions): Promise<boolean> => {
      const token = lifecycleRef.current;
      const ok = await ensureStream();
      if (!ok || lifecycleRef.current !== token) return false;
      const ctx = ctxRef.current;
      if (ctx && ctx.state === 'suspended') await ctx.resume().catch(() => {});
      if (lifecycleRef.current !== token) return false;
      listenOptsRef.current = {
        silenceMs: opts?.silenceMs ?? DEFAULT_SILENCE_MS,
        maxDurationSec: opts?.maxDurationSec ?? DEFAULT_MAX_SEC,
      };
      modeRef.current = 'listening';
      capturingRef.current = true;
      chunksRef.current = [];
      preRollRef.current = [];
      preRollSamplesRef.current = 0;
      speechStartedRef.current = false;
      speechMsRef.current = 0;
      silenceMsRef.current = 0;
      bargeSpeechMsRef.current = 0;
      captureStartRef.current = performance.now();
      noiseFloorRef.current = Math.min(0.02, Math.max(0.002, noiseFloorRef.current));
      return true;
    },
    [ensureStream],
  );

  const arm = useCallback((): boolean => {
    if (!streamRef.current || !ctxRef.current) return false;
    if (modeRef.current === 'barge' && capturingRef.current) return true;
    modeRef.current = 'armed';
    capturingRef.current = false;
    chunksRef.current = [];
    preRollRef.current = [];
    preRollSamplesRef.current = 0;
    armedAtRef.current = performance.now();
    bargeSpeechMsRef.current = 0;
    return true;
  }, []);

  const disarm = useCallback(() => {
    if (modeRef.current !== 'armed') return;
    modeRef.current = 'idle';
    preRollRef.current = [];
    preRollSamplesRef.current = 0;
    bargeSpeechMsRef.current = 0;
  }, []);

  const pause = useCallback(() => {
    capturingRef.current = false;
    modeRef.current = 'paused';
    chunksRef.current = [];
    preRollRef.current = [];
    preRollSamplesRef.current = 0;
    speechStartedRef.current = false;
    speechMsRef.current = 0;
    silenceMsRef.current = 0;
    bargeSpeechMsRef.current = 0;
    levelsRef.current.fill(0);
  }, []);

  const finishNow = useCallback(() => {
    const mode = modeRef.current;
    if (mode !== 'listening' && mode !== 'barge') return;
    capturingRef.current = false;
    modeRef.current = 'idle';
    stopCapture({ bargeIn: mode === 'barge' });
  }, [stopCapture]);

  const stop = useCallback(() => {
    lifecycleRef.current += 1;
    capturingRef.current = false;
    modeRef.current = 'idle';
    const proc = procRef.current;
    if (proc) {
      proc.onaudioprocess = null;
      try {
        proc.disconnect();
      } catch {
        /* ignore */
      }
    }
    try {
      sourceRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    try {
      sinkRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
    const ctx = ctxRef.current;
    if (ctx) void ctx.close().catch(() => {});
    procRef.current = null;
    sourceRef.current = null;
    sinkRef.current = null;
    streamRef.current = null;
    ctxRef.current = null;
    chunksRef.current = [];
    preRollRef.current = [];
    preRollSamplesRef.current = 0;
    levelsRef.current.fill(0);
  }, []);

  useEffect(() => {
    return () => {
      stop();
    };
  }, [stop]);

  return { listen, arm, disarm, pause, finishNow, stop, levelsRef };
}