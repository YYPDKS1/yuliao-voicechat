import { useCallback, useEffect, useRef } from 'react';
import { arrayBufferToBase64, downsampleTo16k, encodeWav16k, mapMicError } from '../lib/audio';
import { CallVad, type CallVadEvent, type VadMode } from '../lib/callVad';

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

const LEVEL_BARS = 36;
const PROCESSOR_SIZE = 1024;
const DEFAULT_SILENCE_MS = 650;
const DEFAULT_MAX_SEC = 45;
const PREROLL_MS = 500;
// Confirmation window for hands-free barge-in. With ~21 ms audio blocks this
// reacts in ~100 ms, while the 500 ms pre-roll keeps the first syllable.
const BARGE_TRIGGER_MS = 100;
const BARGE_COOLDOWN_MS = 70;
const WATCHDOG_INTERVAL_MS = 1000;
const STALL_RECOVER_MS = 2500;
const RECOVER_COOLDOWN_MS = 3500;
const MIC_CONSTRAINT_ATTEMPTS: MediaStreamConstraints[] = [
  {
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      channelCount: { ideal: 1 },
    },
    video: false,
  },
  { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }, video: false },
  { audio: { echoCancellation: true, noiseSuppression: true }, video: false },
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

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

/**
 * Full-duplex microphone pipeline for the immersive voice call.
 *
 * The microphone stream, AudioContext and VAD are opened once and stay hot for
 * the whole call (including while the assistant is thinking, speaking, working
 * or while ASR is still in flight). Every block is continuously pushed through
 * `CallVad`: in `turn` mode it captures the next user utterance; in `barge`
 * mode it listens for an interruption and keeps capturing the same speech from
 * the pre-roll as soon as the user starts talking.
 */
export function useCallAudio(options: CallAudioOptions) {
  const optsRef = useRef(options);
  optsRef.current = options;

  const levelsRef = useRef<number[]>(new Array(LEVEL_BARS).fill(0));
  const desiredModeRef = useRef<VadMode>('idle');
  const listenOptsRef = useRef<{ silenceMs: number; maxDurationSec: number }>({
    silenceMs: DEFAULT_SILENCE_MS,
    maxDurationSec: DEFAULT_MAX_SEC,
  });
  const lifecycleRef = useRef(0);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const sinkRef = useRef<GainNode | null>(null);
  const vadRef = useRef<CallVad | null>(null);
  const openingRef = useRef<Promise<boolean> | null>(null);
  const recoveringRef = useRef(false);
  const lastRecoverAtRef = useRef(0);
  const lastBlockAtRef = useRef(0);
  const watchdogRef = useRef<number | null>(null);
  const recoverRef = useRef<(reason: string) => void>(() => {});

  const teardownStream = useCallback(() => {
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
    const stream = streamRef.current;
    if (stream) {
      for (const track of stream.getTracks()) {
        track.onended = null;
        track.onunmute = null;
        try {
          track.stop();
        } catch {
          /* ignore */
        }
      }
    }
    const ctx = ctxRef.current;
    if (ctx) void ctx.close().catch(() => {});
    procRef.current = null;
    sourceRef.current = null;
    sinkRef.current = null;
    streamRef.current = null;
    ctxRef.current = null;
    vadRef.current = null;
    openingRef.current = null;
  }, []);

  const deliverUtterance = useCallback((samples: Float32Array, sampleRate: number, bargeIn: boolean) => {
    try {
      const down = downsampleTo16k(samples, sampleRate);
      if (down.length < 16000 * 0.16) {
        optsRef.current.onTooShort(bargeIn);
        return;
      }
      const wav = encodeWav16k(down, 16000);
      optsRef.current.onUtterance(arrayBufferToBase64(wav), down.length / 16000, { bargeIn });
    } catch (err) {
      optsRef.current.onError(`处理录音失败：${(err as Error)?.message || '未知错误'}`);
    }
  }, []);

  const handleVadEvents = useCallback(
    (events: CallVadEvent[], sampleRate: number) => {
      for (const ev of events) {
        if (ev.type === 'barge') {
          // Stop the assistant synchronously inside this audio callback so
          // playback and the model stream stop within a single block.
          optsRef.current.onBargeIn();
        } else if (ev.type === 'utterance') {
          const { samples, bargeIn } = ev;
          window.setTimeout(() => deliverUtterance(samples, sampleRate, bargeIn), 0);
        } else if (ev.type === 'too_short') {
          const { bargeIn } = ev;
          window.setTimeout(() => optsRef.current.onTooShort(bargeIn), 0);
        }
      }
    },
    [deliverUtterance],
  );

  const handleAudioProcess = useCallback(
    (ev: AudioProcessingEvent) => {
      const vad = vadRef.current;
      const ctx = ctxRef.current;
      if (!vad || !ctx) return;
      const input = ev.inputBuffer.getChannelData(0);
      const copy = new Float32Array(input.length);
      copy.set(input);
      const frame = vad.process(copy, performance.now());
      lastBlockAtRef.current = performance.now();
      if (desiredModeRef.current !== 'paused') {
        const bars = levelsRef.current;
        for (let i = 0; i < LEVEL_BARS - 1; i++) bars[i] = bars[i + 1];
        bars[LEVEL_BARS - 1] = frame.level;
      }
      if (frame.events.length > 0) handleVadEvents(frame.events, vad.sampleRate);
    },
    [handleVadEvents],
  );

  const startWatchdog = useCallback(() => {
    if (watchdogRef.current !== null) return;
    const token = lifecycleRef.current;
    watchdogRef.current = window.setInterval(() => {
      if (lifecycleRef.current !== token) return;
      const stream = streamRef.current;
      const ctx = ctxRef.current;
      if (!stream || !ctx) return;
      const mode = desiredModeRef.current;
      if (mode === 'paused') return;
      const track = stream.getAudioTracks()[0];
      if (!track || track.readyState === 'ended') {
        recoverRef.current('track-ended');
        return;
      }
      if (ctx.state === 'suspended') void ctx.resume().catch(() => {});
      const stalled = performance.now() - lastBlockAtRef.current > STALL_RECOVER_MS;
      if (stalled && !recoveringRef.current && performance.now() - lastRecoverAtRef.current > RECOVER_COOLDOWN_MS) {
        recoverRef.current('audio-stalled');
      }
    }, WATCHDOG_INTERVAL_MS);
  }, []);

  const openStream = useCallback(
    (notifyError: boolean): Promise<boolean> => {
      const token = lifecycleRef.current;
      if (openingRef.current) return openingRef.current;
      const p = (async () => {
        let stream: MediaStream | null = null;
        let lastErr: unknown = null;
        for (let i = 0; i < MIC_CONSTRAINT_ATTEMPTS.length; i++) {
          try {
            stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINT_ATTEMPTS[i]);
            break;
          } catch (err) {
            lastErr = err;
            if (!isRetryableMicError(err) || i === MIC_CONSTRAINT_ATTEMPTS.length - 1) break;
            await delay(120);
            if (lifecycleRef.current !== token) return false;
          }
        }
        if (!stream) {
          console.warn('[call-audio] getUserMedia failed', lastErr);
          if (lifecycleRef.current === token && notifyError) optsRef.current.onError(mapMicError(lastErr));
          return false;
        }
        if (lifecycleRef.current !== token) {
          stream.getTracks().forEach((t) => t.stop());
          return false;
        }
        const track = stream.getAudioTracks()[0];
        if (!track) {
          stream.getTracks().forEach((t) => t.stop());
          if (lifecycleRef.current === token && notifyError) optsRef.current.onError('没有检测到可用的麦克风。');
          return false;
        }
        try {
          await track.applyConstraints({
            echoCancellation: true,
            noiseSuppression: true,
            autoGainControl: true,
          });
        } catch {
          /* optional best-effort enforcement */
        }
        if (lifecycleRef.current !== token) {
          stream.getTracks().forEach((t) => t.stop());
          return false;
        }
        try {
          const settings = track.getSettings?.() ?? {};
          console.info('[call-audio] duplex mic ready', {
            echoCancellation: settings.echoCancellation,
            noiseSuppression: settings.noiseSuppression,
            autoGainControl: settings.autoGainControl,
            sampleRate: settings.sampleRate,
            channelCount: settings.channelCount,
          });
        } catch {
          /* diagnostics only */
        }

        let ctx: AudioContext | null = null;
        try {
          const Ctor: typeof AudioContext =
            window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
          try {
            // Use the device's native sample rate: forcing 16 kHz made echo
            // cancellation and Bluetooth/device switching flaky on Windows.
            ctx = new Ctor({ latencyHint: 'interactive' });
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
          const vad = new CallVad({
            sampleRate: ctx.sampleRate,
            preRollMs: PREROLL_MS,
            bargeTriggerMs: BARGE_TRIGGER_MS,
            bargeCooldownMs: BARGE_COOLDOWN_MS,
            turnSilenceMs: listenOptsRef.current.silenceMs,
            bargeSilenceMs: Math.min(600, listenOptsRef.current.silenceMs),
            maxDurationMs: listenOptsRef.current.maxDurationSec * 1000,
          });
          vad.setListenOptions(listenOptsRef.current);
          vad.setMode(desiredModeRef.current, performance.now());

          streamRef.current = stream;
          ctxRef.current = ctx;
          sourceRef.current = source;
          procRef.current = proc;
          sinkRef.current = sink;
          vadRef.current = vad;
          lastBlockAtRef.current = performance.now();
          proc.onaudioprocess = handleAudioProcess;
          track.onended = () => {
            if (lifecycleRef.current === token) recoverRef.current('track-ended');
          };
          track.onunmute = () => {
            const c = ctxRef.current;
            if (c && c.state === 'suspended') void c.resume().catch(() => {});
          };
          startWatchdog();
          return true;
        } catch (err) {
          console.warn('[call-audio] audio pipeline setup failed', err);
          stream.getTracks().forEach((t) => t.stop());
          if (ctx) void ctx.close().catch(() => {});
          if (lifecycleRef.current === token && notifyError) optsRef.current.onError(mapMicError(err));
          return false;
        }
      })();
      openingRef.current = p;
      void p.finally(() => {
        if (openingRef.current === p) openingRef.current = null;
      });
      return p;
    },
    [handleAudioProcess, startWatchdog],
  );

  const ensureStream = useCallback(
    async (notifyError = true): Promise<boolean> => {
      const token = lifecycleRef.current;
      const existing = streamRef.current;
      const ctx = ctxRef.current;
      if (existing && ctx && vadRef.current) {
        const track = existing.getAudioTracks()[0];
        if (track && track.readyState === 'live') {
          if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
          return lifecycleRef.current === token;
        }
        teardownStream();
      }
      return openStream(notifyError);
    },
    [openStream, teardownStream],
  );

  const applyMode = useCallback((mode: VadMode) => {
    desiredModeRef.current = mode;
    const ctx = ctxRef.current;
    if (ctx && mode !== 'paused' && ctx.state === 'suspended') void ctx.resume().catch(() => {});
    const vad = vadRef.current;
    if (vad) {
      if (mode !== 'paused') vad.setListenOptions(listenOptsRef.current);
      vad.setMode(mode, performance.now());
    }
  }, []);

  const recoverStream = useCallback(
    async (reason: string) => {
      if (recoveringRef.current) return;
      const token = lifecycleRef.current;
      recoveringRef.current = true;
      lastRecoverAtRef.current = performance.now();
      const savedMode = desiredModeRef.current;
      console.warn('[call-audio] recovering microphone pipeline:', reason);
      teardownStream();
      let ok = false;
      try {
        for (let attempt = 1; attempt <= 3; attempt++) {
          await delay(220 * attempt);
          if (lifecycleRef.current !== token) break;
          ok = await openStream(false);
          if (ok) break;
        }
      } catch (err) {
        console.warn('[call-audio] recovery failed', err);
        ok = false;
      }
      if (lifecycleRef.current !== token) return;
      recoveringRef.current = false;
      if (ok) {
        applyMode(savedMode);
      } else {
        optsRef.current.onError('麦克风连接中断且未能自动恢复，请检查设备后重试。');
      }
    },
    [applyMode, openStream, teardownStream],
  );
  recoverRef.current = (reason: string) => {
    void recoverStream(reason);
  };

  const listen = useCallback(
    async (opts?: CallAudioListenOptions): Promise<boolean> => {
      const token = lifecycleRef.current;
      listenOptsRef.current = {
        silenceMs: opts?.silenceMs ?? DEFAULT_SILENCE_MS,
        maxDurationSec: opts?.maxDurationSec ?? DEFAULT_MAX_SEC,
      };
      desiredModeRef.current = 'turn';
      const ok = await ensureStream(true);
      if (!ok || lifecycleRef.current !== token) return false;
      const ctx = ctxRef.current;
      if (ctx && ctx.state === 'suspended') await ctx.resume().catch(() => {});
      if (lifecycleRef.current !== token) return false;
      const vad = vadRef.current;
      if (vad) {
        vad.setListenOptions(listenOptsRef.current);
        // If a barge-in capture is already running, keep collecting it; the
        // next utterance simply finishes in normal turn mode.
        vad.setMode('turn', performance.now());
      }
      return true;
    },
    [ensureStream],
  );

  const arm = useCallback((): boolean => {
    desiredModeRef.current = 'barge';
    const ctx = ctxRef.current;
    if (ctx && ctx.state === 'suspended') void ctx.resume().catch(() => {});
    if (streamRef.current && vadRef.current && ctx) {
      vadRef.current.setListenOptions(listenOptsRef.current);
      vadRef.current.setMode('barge', performance.now());
      return true;
    }
    // Stream was lost between turns or user enabled barge-in as the reply started.
    void ensureStream(true).then((ok) => {
      if (ok && desiredModeRef.current === 'barge') {
        vadRef.current?.setListenOptions(listenOptsRef.current);
        vadRef.current?.setMode('barge', performance.now());
      }
    });
    return true;
  }, [ensureStream]);

  const disarm = useCallback(() => {
    applyMode('idle');
  }, [applyMode]);

  const pause = useCallback(() => {
    applyMode('paused');
    levelsRef.current.fill(0);
  }, [applyMode]);

  const finishNow = useCallback(() => {
    const vad = vadRef.current;
    if (!vad || !vad.isCapturing()) return;
    const events = vad.flush(performance.now());
    if (events.length > 0) handleVadEvents(events, vad.sampleRate);
  }, [handleVadEvents]);

  const stop = useCallback(() => {
    lifecycleRef.current += 1;
    desiredModeRef.current = 'idle';
    if (watchdogRef.current !== null) {
      window.clearInterval(watchdogRef.current);
      watchdogRef.current = null;
    }
    recoveringRef.current = false;
    teardownStream();
    levelsRef.current.fill(0);
  }, [teardownStream]);

  useEffect(() => {
    return () => {
      stop();
    };
  }, [stop]);

  return { listen, arm, disarm, pause, finishNow, stop, levelsRef };
}
