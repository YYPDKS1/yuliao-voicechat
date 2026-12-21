import { useCallback, useEffect, useRef, useState } from 'react';
import { base64ToArrayBuffer, getAudioContext } from '../lib/audio';
import type { BackendClient } from '../lib/backend';
import type { WSMessage } from '../types';

export interface SpeechState {
  messageId: string | null;
  phase: 'idle' | 'synthesizing' | 'playing';
}

interface SpeechSession {
  messageId: string;
  cancelled: boolean;
  started: boolean;
  rate: number;
  // Playback queue shared by every TTS request of this message.
  buffered: number;
  released: boolean;
  queue: AudioBuffer[];
  nextStartTime: number;
  activeSources: Set<AudioBufferSourceNode>;
  decodeChain: Promise<void>;
  watchTimer: number | null;
  lastClock: number;
  stallMs: number;
  // Streaming text / sequential TTS request state.
  currentRequestId: string | null;
  inFlight: boolean;
  decodeDone: boolean;
  pendingTexts: string[];
  inputDone: boolean;
  rawText: string;
  buffer: string;
  sentAny: boolean;
  firstSegmentSent: boolean;
}

// Breeze TTS 2 streams small PCM chunks; start playback once this much audio is queued.
// Kept short so the first words are audible as early as possible.
const PREBUFFER_SECONDS = 0.28;
const WATCH_INTERVAL_MS = 500;
const STALL_LIMIT_MS = 2000;
// Speak the first sentence as soon as it is complete, then batch the rest.
const FIRST_SEGMENT_MAX = 26;
const NEXT_SEGMENT_MAX = 90;
const MAX_REQUEST_CHARS = 320;

const SENTENCE_END = new Set(['。', '！', '？', '!', '?', '；', ';', '…', '\n']);
const SOFT_BREAK = new Set(['，', ',', '、', '：', ':']);
const CLOSERS = /[”’"）)】\]]/;

function extractSegments(s: SpeechSession, force: boolean): string[] {
  const out: string[] = [];
  let guard = 0;
  while (s.buffer && guard++ < 40) {
    const buf = s.buffer;
    const limit = s.firstSegmentSent ? NEXT_SEGMENT_MAX : FIRST_SEGMENT_MAX;
    let cut = -1;
    for (let i = 0; i < buf.length; i++) {
      const ch = buf[i];
      const isDot = ch === '.' && (i + 1 >= buf.length || /\s/.test(buf[i + 1]));
      if (SENTENCE_END.has(ch) || isDot) {
        let j = i + 1;
        while (j < buf.length && CLOSERS.test(buf[j])) j++;
        // Wait for the next chunk before splitting on a trailing "." (decimals, abbreviations).
        if (ch === '.' && j >= buf.length && !force) {
          cut = -1;
          break;
        }
        cut = j;
        break;
      }
    }
    if (cut < 0 && buf.length >= limit) {
      const windowEnd = Math.min(buf.length, limit + 12);
      for (let i = windowEnd - 1; i >= 4; i--) {
        if (SOFT_BREAK.has(buf[i])) {
          cut = i + 1;
          break;
        }
      }
      if (cut < 0 && buf.length >= limit + 24) cut = limit;
    }
    if (cut < 0 && force) cut = buf.length;
    if (cut <= 0) break;
    const seg = buf.slice(0, cut).trim();
    s.buffer = buf.slice(cut).replace(/^\s+/, '');
    if (seg) out.push(seg);
    else if (!s.buffer) break;
  }
  return out;
}

function clearWatch(s: SpeechSession) {
  if (s.watchTimer !== null) {
    window.clearTimeout(s.watchTimer);
    s.watchTimer = null;
  }
}

function stopSources(s: SpeechSession) {
  for (const source of s.activeSources) {
    source.onended = null;
    try {
      source.stop();
    } catch {
      /* already stopped */
    }
  }
  s.activeSources.clear();
}

export function useSpeech(
  client: BackendClient,
  onError: (message: string) => void,
  onDone?: (messageId: string) => void,
) {
  const [state, setState] = useState<SpeechState>({ messageId: null, phase: 'idle' });
  const sessionRef = useRef<SpeechSession | null>(null);
  const seqRef = useRef(0);
  const errorRef = useRef(onError);
  errorRef.current = onError;
  const doneRef = useRef(onDone);
  doneRef.current = onDone;

  const finishSession = useCallback((s: SpeechSession, notifyDone = false) => {
    clearWatch(s);
    if (sessionRef.current === s) {
      sessionRef.current = null;
      setState({ messageId: null, phase: 'idle' });
      if (notifyDone) doneRef.current?.(s.messageId);
    }
  }, []);

  const failSession = useCallback(
    (s: SpeechSession, message: string) => {
      if (s.cancelled) return;
      s.cancelled = true;
      clearWatch(s);
      stopSources(s);
      s.queue = [];
      errorRef.current(message);
      finishSession(s);
    },
    [finishSession],
  );

  const maybeFinish = useCallback(
    (s: SpeechSession) => {
      if (s.cancelled || sessionRef.current !== s) return;
      if (
        s.inputDone &&
        s.decodeDone &&
        !s.inFlight &&
        s.pendingTexts.length === 0 &&
        s.queue.length === 0 &&
        s.activeSources.size === 0
      ) {
        finishSession(s, true);
      }
    },
    [finishSession],
  );

  // Safety net: if the audio output stalls (AudioContext clock stops advancing) or a
  // source's `ended` event never arrives, release the UI instead of staying on "停止朗读".
  const armWatch = useCallback(
    (s: SpeechSession) => {
      if (s.watchTimer !== null || s.cancelled || sessionRef.current !== s) return;
      const tick = () => {
        s.watchTimer = null;
        if (s.cancelled || sessionRef.current !== s) return;
        if (s.activeSources.size === 0 && s.queue.length === 0 && s.inputDone && s.decodeDone && !s.inFlight) {
          finishSession(s, true);
          return;
        }
        const ctx = getAudioContext();
        const now = ctx.currentTime;
        if (now > s.lastClock + 0.005) {
          s.lastClock = now;
          s.stallMs = 0;
        } else {
          s.stallMs += WATCH_INTERVAL_MS;
        }
        if (s.decodeDone && s.queue.length === 0 && s.activeSources.size > 0) {
          if (s.stallMs >= STALL_LIMIT_MS || now > s.nextStartTime + 0.6) {
            stopSources(s);
            finishSession(s, true);
            return;
          }
        }
        s.watchTimer = window.setTimeout(tick, WATCH_INTERVAL_MS);
      };
      s.watchTimer = window.setTimeout(tick, WATCH_INTERVAL_MS);
    },
    [finishSession],
  );

  const schedule = useCallback(
    (s: SpeechSession) => {
      if (s.cancelled || sessionRef.current !== s || !s.released) return;
      const ctx = getAudioContext();
      if (s.nextStartTime < ctx.currentTime + 0.02) {
        s.nextStartTime = ctx.currentTime + 0.04;
      }
      while (s.queue.length > 0) {
        const buffer = s.queue.shift()!;
        s.buffered = Math.max(0, s.buffered - buffer.duration);
        const source = ctx.createBufferSource();
        source.buffer = buffer;
        source.playbackRate.value = s.rate;
        source.connect(ctx.destination);
        const startAt = s.nextStartTime;
        source.start(startAt);
        s.nextStartTime += buffer.duration / s.rate;
        s.activeSources.add(source);
        if (!s.started) {
          s.started = true;
          setState({ messageId: s.messageId, phase: 'playing' });
        }
        source.onended = () => {
          s.activeSources.delete(source);
          maybeFinish(s);
        };
      }
      if (s.started) armWatch(s);
    },
    [armWatch, maybeFinish],
  );

  const sendNext = useCallback(
    (s: SpeechSession): boolean => {
      if (s.cancelled || sessionRef.current !== s || s.inFlight || s.pendingTexts.length === 0) return false;
      let text = '';
      while (s.pendingTexts.length > 0) {
        const next = s.pendingTexts[0];
        if (text && text.length + next.length > MAX_REQUEST_CHARS) break;
        s.pendingTexts.shift();
        if (text && /[A-Za-z0-9.,!?;:]$/.test(text) && /^[A-Za-z0-9]/.test(next)) text += ' ';
        text += next;
      }
      const clean = text.trim();
      if (!clean) return sendNext(s);
      const requestId = `tts-${Date.now().toString(36)}-${++seqRef.current}`;
      s.currentRequestId = requestId;
      s.inFlight = true;
      s.decodeDone = false;
      s.sentAny = true;
      s.firstSegmentSent = true;
      const ok = client.synthesize(requestId, clean);
      if (!ok) {
        failSession(s, '本地服务连接已断开，无法朗读。');
        return false;
      }
      return true;
    },
    [client, failSession],
  );

  const stop = useCallback(() => {
    const s = sessionRef.current;
    if (!s) return;
    s.cancelled = true;
    clearWatch(s);
    if (s.inFlight && s.currentRequestId) client.cancelTts(s.currentRequestId);
    stopSources(s);
    s.queue = [];
    s.pendingTexts = [];
    sessionRef.current = null;
    setState({ messageId: null, phase: 'idle' });
  }, [client]);

  const beginStream = useCallback(
    (messageId: string, rate = 1) => {
      if (!messageId) return;
      stop();
      const ctx = getAudioContext();
      if (ctx.state === 'suspended') {
        void ctx.resume().catch(() => {});
      }
      const safeRate = Number.isFinite(rate) ? Math.max(0.6, Math.min(1.8, rate)) : 1;
      const session: SpeechSession = {
        messageId,
        cancelled: false,
        started: false,
        rate: safeRate,
        buffered: 0,
        released: false,
        queue: [],
        nextStartTime: 0,
        activeSources: new Set(),
        decodeChain: Promise.resolve(),
        watchTimer: null,
        lastClock: 0,
        stallMs: 0,
        currentRequestId: null,
        inFlight: false,
        decodeDone: false,
        pendingTexts: [],
        inputDone: false,
        rawText: '',
        buffer: '',
        sentAny: false,
        firstSegmentSent: false,
      };
      sessionRef.current = session;
      setState({ messageId, phase: 'synthesizing' });
    },
    [stop],
  );

  // Feed LLM deltas while the reply is still streaming. Returns true when this delta
  // launched the first TTS request (so callers can flip to the "speaking" phase).
  const pushStreamDelta = useCallback(
    (delta: string): boolean => {
      const s = sessionRef.current;
      if (!s || s.cancelled || !delta) return false;
      s.rawText += delta;
      s.buffer += delta;
      const segs = extractSegments(s, false);
      if (segs.length > 0) s.pendingTexts.push(...segs);
      return sendNext(s);
    },
    [sendNext],
  );

  const finishStream = useCallback(
    (finalText?: string) => {
      const s = sessionRef.current;
      if (!s || s.cancelled) return;
      if (typeof finalText === 'string' && finalText) {
        if (!s.rawText) {
          s.rawText = finalText;
          s.buffer += finalText;
        } else if (finalText.startsWith(s.rawText)) {
          const suffix = finalText.slice(s.rawText.length);
          if (suffix) {
            s.rawText += suffix;
            s.buffer += suffix;
          }
        }
      }
      s.inputDone = true;
      const segs = extractSegments(s, true);
      if (segs.length > 0) s.pendingTexts.push(...segs);
      if (!s.sentAny && s.pendingTexts.length === 0) {
        finishSession(s);
        return;
      }
      if (!s.inFlight) {
        if (s.pendingTexts.length > 0) {
          sendNext(s);
        } else {
          s.decodeDone = true;
          maybeFinish(s);
        }
      }
    },
    [finishSession, maybeFinish, sendNext],
  );

  const speak = useCallback(
    (text: string, messageId: string, rate = 1) => {
      if (!text || !text.trim()) return;
      if (sessionRef.current?.messageId === messageId) {
        stop();
        return;
      }
      beginStream(messageId, rate);
      pushStreamDelta(text);
      finishStream();
    },
    [beginStream, finishStream, pushStreamDelta, stop],
  );

  const handleEvent = useCallback(
    (msg: WSMessage) => {
      const type = msg.type;
      if (
        type !== 'tts_start' &&
        type !== 'tts_chunk' &&
        type !== 'tts_done' &&
        type !== 'tts_error' &&
        type !== 'tts_cancelled'
      ) {
        return;
      }
      const s = sessionRef.current;
      if (!s || !s.currentRequestId || msg.request_id !== s.currentRequestId) return;
      if (type === 'tts_cancelled') {
        finishSession(s);
        return;
      }
      if (type === 'tts_error') {
        failSession(s, msg.message || '语音合成失败，请稍后再试。');
        return;
      }
      if (type === 'tts_chunk') {
        if (!msg.wav) return;
        let bytes: ArrayBuffer;
        try {
          bytes = base64ToArrayBuffer(msg.wav);
        } catch {
          return;
        }
        s.decodeChain = s.decodeChain
          .then(async () => {
            if (s.cancelled || sessionRef.current !== s) return;
            const ctx = getAudioContext();
            if (ctx.state === 'suspended') {
              await ctx.resume().catch(() => {});
            }
            let decoded: AudioBuffer;
            try {
              decoded = await ctx.decodeAudioData(bytes.slice(0));
            } catch {
              failSession(s, '音频数据解码失败，请重试。');
              return;
            }
            if (s.cancelled || sessionRef.current !== s) return;
            s.queue.push(decoded);
            s.buffered += decoded.duration;
            if (!s.released && s.buffered / s.rate >= PREBUFFER_SECONDS) {
              s.released = true;
            }
            schedule(s);
          })
          .catch(() => {});
        return;
      }
      if (type === 'tts_done') {
        const finishRequest = () => {
          if (s.cancelled || sessionRef.current !== s) return;
          s.inFlight = false;
          s.released = true;
          schedule(s);
          if (s.pendingTexts.length > 0) {
            sendNext(s);
          } else if (s.inputDone) {
            s.decodeDone = true;
            maybeFinish(s);
          }
        };
        s.decodeChain = s.decodeChain.then(finishRequest).catch(finishRequest);
      }
    },
    [failSession, finishSession, maybeFinish, schedule, sendNext],
  );

  useEffect(() => {
    return () => {
      const s = sessionRef.current;
      if (s) {
        s.cancelled = true;
        clearWatch(s);
        if (s.inFlight && s.currentRequestId) client.cancelTts(s.currentRequestId);
        stopSources(s);
      }
    };
  }, [client]);

  return { state, speak, stop, handleEvent, beginStream, pushStreamDelta, finishStream };
}