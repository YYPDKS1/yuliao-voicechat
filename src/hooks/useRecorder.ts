import { useCallback, useEffect, useRef, useState } from 'react';
import {
  arrayBufferToBase64,
  concatFloat32,
  downsampleTo16k,
  encodeWav16k,
  mapMicError,
} from '../lib/audio';

export type RecorderPhase = 'idle' | 'requesting' | 'recording';

interface UseRecorderOptions {
  autoStop: boolean;
  onAudio: (wavBase64: string, durationSec: number) => void;
  onError: (message: string) => void;
  onTooShort?: () => void;
  maxDurationSec?: number;
  silenceMs?: number;
}

const BAR_COUNT = 36;

export function useRecorder(options: UseRecorderOptions) {
  const [phase, setPhaseState] = useState<RecorderPhase>('idle');
  const [elapsedMs, setElapsedMs] = useState(0);
  const phaseRef = useRef<RecorderPhase>('idle');
  const levelRef = useRef(0);
  const levelsRef = useRef<number[]>(new Array(BAR_COUNT).fill(0));

  const optsRef = useRef(options);
  optsRef.current = options;
  /** Options snapshot for the current capture (supports per-call overrides). */
  const sessionOptsRef = useRef(options);

  const ctxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const sinkRef = useRef<GainNode | null>(null);
  const chunksRef = useRef<Float32Array[]>([]);
  const startTimeRef = useRef(0);
  const timerRef = useRef<number | null>(null);
  const finalizingRef = useRef(false);
  const attemptRef = useRef(0);
  const noiseFloorRef = useRef(0.004);
  const speechStartedRef = useRef(false);
  const speechMsRef = useRef(0);
  const silenceMsRef = useRef(0);
  const finishRef = useRef<(cancel: boolean) => void>(() => {});

  const setPhase = useCallback((next: RecorderPhase) => {
    phaseRef.current = next;
    setPhaseState(next);
  }, []);

  const cleanupCapture = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const proc = procRef.current;
    if (proc) {
      proc.onaudioprocess = null;
      try {
        proc.disconnect();
      } catch {
        /* ignore */
      }
      procRef.current = null;
    }
    try {
      sourceRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    sourceRef.current = null;
    try {
      sinkRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    sinkRef.current = null;
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        try {
          track.stop();
        } catch {
          /* ignore */
        }
      }
      streamRef.current = null;
    }
    const ctx = ctxRef.current;
    ctxRef.current = null;
    if (ctx) {
      try {
        void ctx.close().catch(() => {});
      } catch {
        /* ignore */
      }
    }
    levelRef.current = 0;
    levelsRef.current.fill(0);
  }, []);

  const finishInternal = useCallback(
    (cancel: boolean) => {
      if (phaseRef.current !== 'recording' || finalizingRef.current) return;
      finalizingRef.current = true;
      const ctx = ctxRef.current;
      if (ctx) {
        try {
          ctx.suspend().catch(() => {});
        } catch {
          /* ignore */
        }
      }
      const chunks = chunksRef.current.slice();
      const sampleRate = ctx?.sampleRate || 16000;
      cleanupCapture();
      setPhase('idle');
      setElapsedMs(0);

      try {
        if (!cancel) {
          const all = concatFloat32(chunks);
          const durationSec = all.length / sampleRate;
          if (durationSec < 0.3) {
            sessionOptsRef.current.onTooShort?.();
          } else {
            const down = downsampleTo16k(all, sampleRate);
            const wav = encodeWav16k(down, 16000);
            const base64 = arrayBufferToBase64(wav);
            sessionOptsRef.current.onAudio(base64, down.length / 16000);
          }
        }
      } catch (err) {
        sessionOptsRef.current.onError(`处理录音失败：${(err as Error)?.message || '未知错误'}`);
      } finally {
        chunksRef.current = [];
        finalizingRef.current = false;
      }
    },
    [cleanupCapture, setPhase],
  );
  finishRef.current = finishInternal;

  const start = useCallback(async (overrides?: Partial<UseRecorderOptions>): Promise<boolean> => {
    if (phaseRef.current !== 'idle') return false;
    const attempt = ++attemptRef.current;
    sessionOptsRef.current = overrides ? { ...optsRef.current, ...overrides } : optsRef.current;
    setPhase('requesting');
    // Some drivers/APOs reject echo-cancellation or 16 kHz processing chains with
    // NotReadableError ("microphone busy"); retry with progressively simpler constraints.
    const attempts: MediaStreamConstraints[] = [
      {
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        video: false,
      },
      { audio: { echoCancellation: true, noiseSuppression: true }, video: false },
      { audio: true, video: false },
    ];
    let stream: MediaStream | null = null;
    let lastErr: unknown = null;
    for (let i = 0; i < attempts.length; i++) {
      try {
        stream = await navigator.mediaDevices.getUserMedia(attempts[i]);
        lastErr = null;
        break;
      } catch (err) {
        lastErr = err;
        if (attempt !== attemptRef.current) return false;
        const name = (err as { name?: string })?.name || '';
        const retryable =
          name === 'NotReadableError' || name === 'TrackStartError' || name === 'OverconstrainedError' || name === 'AbortError';
        if (!retryable) break;
        if (i < attempts.length - 1) await new Promise((resolve) => window.setTimeout(resolve, 120));
      }
    }
    if (!stream) {
      if (attempt !== attemptRef.current) return false;
      setPhase('idle');
      console.warn('[recorder] getUserMedia failed:', lastErr);
      sessionOptsRef.current.onError(mapMicError(lastErr));
      return false;
    }
    if (attempt !== attemptRef.current) {
      stream.getTracks().forEach((t) => t.stop());
      return false;
    }
    try {
      const Ctor: typeof AudioContext =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      let ctx: AudioContext;
      try {
        ctx = new Ctor({ sampleRate: 16000 });
      } catch {
        ctx = new Ctor();
      }
      try {
        await ctx.resume();
      } catch {
        /* ignore */
      }
      if (attempt !== attemptRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        void ctx.close().catch(() => {});
        return false;
      }
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(2048, 1, 1);
      const sink = ctx.createGain();
      sink.gain.value = 0;

      chunksRef.current = [];
      speechStartedRef.current = false;
      speechMsRef.current = 0;
      silenceMsRef.current = 0;
      noiseFloorRef.current = 0.004;
      levelsRef.current.fill(0);
      levelRef.current = 0;
      finalizingRef.current = false;

      proc.onaudioprocess = (event: AudioProcessingEvent) => {
        if (phaseRef.current !== 'recording' || finalizingRef.current) return;
        const input = event.inputBuffer.getChannelData(0);
        const copy = new Float32Array(input.length);
        copy.set(input);
        chunksRef.current.push(copy);

        let sum = 0;
        for (let i = 0; i < copy.length; i++) sum += copy[i] * copy[i];
        const rms = Math.sqrt(sum / Math.max(1, copy.length));
        levelRef.current = levelRef.current * 0.55 + Math.min(1, rms * 7) * 0.45;
        levelsRef.current.shift();
        levelsRef.current.push(Math.min(1, rms * 7));

        const blockMs = (copy.length / ctx.sampleRate) * 1000;
        if (!speechStartedRef.current && rms < 0.02) {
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

        const elapsed = performance.now() - startTimeRef.current;
        const sopts = sessionOptsRef.current;
        const silenceLimit = sopts.silenceMs ?? 1500;
        const maxMs = (sopts.maxDurationSec ?? 60) * 1000;
        if (
          (sopts.autoStop &&
            speechStartedRef.current &&
            speechMsRef.current >= 220 &&
            silenceMsRef.current >= silenceLimit) ||
          elapsed >= maxMs
        ) {
          window.setTimeout(() => finishRef.current(false), 0);
        }
      };

      source.connect(proc);
      proc.connect(sink);
      sink.connect(ctx.destination);

      ctxRef.current = ctx;
      streamRef.current = stream;
      sourceRef.current = source;
      procRef.current = proc;
      sinkRef.current = sink;

      startTimeRef.current = performance.now();
      setElapsedMs(0);
      setPhase('recording');
      timerRef.current = window.setInterval(() => {
        setElapsedMs(performance.now() - startTimeRef.current);
      }, 100);
      return true;
    } catch (err) {
      stream.getTracks().forEach((t) => t.stop());
      cleanupCapture();
      setPhase('idle');
      sessionOptsRef.current.onError(mapMicError(err));
      return false;
    }
  }, [cleanupCapture, setPhase]);

  const finish = useCallback(() => {
    finishRef.current(false);
  }, []);

  const cancel = useCallback(() => {
    if (phaseRef.current === 'requesting') {
      attemptRef.current += 1;
      setPhase('idle');
      return;
    }
    finishRef.current(true);
  }, [setPhase]);

  useEffect(() => {
    return () => {
      attemptRef.current += 1;
      finishRef.current(true);
    };
  }, []);

  return { phase, elapsedMs, levelRef, levelsRef, start, finish, cancel };
}