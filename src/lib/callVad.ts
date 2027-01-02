/**
 * Full-duplex voice-activity state machine for the immersive voice call.
 *
 * The microphone pipeline feeds every captured block here regardless of whether
 * the assistant is idle, thinking, speaking or operating the computer. A rolling
 * pre-roll keeps the beginning of a barge-in utterance, and speech onset is
 * confirmed in ~100 ms instead of the old 320 ms / high-RMS gate.
 *
 * Pure TypeScript (no Web Audio dependencies) so the decision logic can be unit
 * tested deterministically in Node.
 */

export type VadMode = 'idle' | 'turn' | 'barge' | 'paused';

export interface CallVadOptions {
  sampleRate: number;
  /** Minimum voiced time before an utterance is emitted. */
  minSpeechMs?: number;
  /** Confirmation time to start a normal user turn. */
  turnOnsetMs?: number;
  /** Confirmation time for hands-free barge-in (shorter for instant interruptions). */
  bargeTriggerMs?: number;
  /** Ignore barge triggers for a short moment after arming (AEC settle). */
  bargeCooldownMs?: number;
  /** Minimum RMS threshold (normalized 0..1) for a normal turn. */
  minTurnRms?: number;
  /** Minimum RMS threshold for barge-in. */
  minBargeRms?: number;
  /** Multiplier over the tracked noise floor for normal turns. */
  turnNoiseFactor?: number;
  /** Multiplier over the tracked noise floor for barge-in. */
  bargeNoiseFactor?: number;
  /** Trailing silence that closes a normal user turn. */
  turnSilenceMs?: number;
  /** Trailing silence that closes a barge-in utterance. */
  bargeSilenceMs?: number;
  /** Rolling audio kept before speech onset. */
  preRollMs?: number;
  /** Hard cap on one utterance duration. */
  maxDurationMs?: number;
  /** Initial ambient noise estimate. */
  initialNoiseFloor?: number;
}

export type CallVadEvent =
  | { type: 'barge'; speechMs: number }
  | { type: 'utterance'; samples: Float32Array; durationMs: number; speechMs: number; bargeIn: boolean }
  | { type: 'too_short'; bargeIn: boolean };

export interface CallVadFrame {
  events: CallVadEvent[];
  /** RMS of the current block (0..1). */
  rms: number;
  /** Block duration in milliseconds. */
  blockMs: number;
  /** Normalized meter value for the orb visualizer. */
  level: number;
}

interface CaptureState {
  chunks: Float32Array[];
  totalSamples: number;
  bargeIn: boolean;
  speechMs: number;
  silenceMs: number;
  startedAtMs: number;
  silenceLimitMs: number;
}

const DEFAULTS = {
  minSpeechMs: 120,
  turnOnsetMs: 42,
  bargeTriggerMs: 100,
  bargeCooldownMs: 70,
  minTurnRms: 0.0075,
  minBargeRms: 0.0085,
  turnNoiseFactor: 2.4,
  bargeNoiseFactor: 2.2,
  turnSilenceMs: 650,
  bargeSilenceMs: 600,
  preRollMs: 500,
  maxDurationMs: 45000,
  initialNoiseFloor: 0.003,
};

const NOISE_FLOOR_MIN = 0.0012;
const NOISE_FLOOR_MAX = 0.025;

export function rmsOf(samples: Float32Array): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = samples[i];
    sum += v * v;
  }
  return Math.sqrt(sum / samples.length);
}

export function levelFromRms(rms: number): number {
  return Math.max(0, Math.min(1, Math.pow(rms * 9, 0.7)));
}

export class CallVad {
  readonly sampleRate: number;
  private readonly cfg: Required<Omit<CallVadOptions, 'sampleRate'>>;
  private mode: VadMode = 'idle';
  private capture: CaptureState | null = null;
  private preRoll: Float32Array[] = [];
  private preRollSamples = 0;
  private speechRunMs = 0;
  private noiseFloor: number;
  private armedAtMs = 0;
  private lastRms = 0;

  constructor(options: CallVadOptions) {
    if (!(options.sampleRate > 0)) throw new Error('CallVad requires a positive sampleRate');
    this.sampleRate = options.sampleRate;
    const merged = { ...DEFAULTS, ...options };
    this.cfg = {
      minSpeechMs: merged.minSpeechMs,
      turnOnsetMs: merged.turnOnsetMs,
      bargeTriggerMs: merged.bargeTriggerMs,
      bargeCooldownMs: merged.bargeCooldownMs,
      minTurnRms: merged.minTurnRms,
      minBargeRms: merged.minBargeRms,
      turnNoiseFactor: merged.turnNoiseFactor,
      bargeNoiseFactor: merged.bargeNoiseFactor,
      turnSilenceMs: merged.turnSilenceMs,
      bargeSilenceMs: merged.bargeSilenceMs,
      preRollMs: merged.preRollMs,
      maxDurationMs: merged.maxDurationMs,
      initialNoiseFloor: merged.initialNoiseFloor,
    };
    this.noiseFloor = Math.max(NOISE_FLOOR_MIN, Math.min(NOISE_FLOOR_MAX, merged.initialNoiseFloor));
  }

  getMode(): VadMode {
    return this.mode;
  }

  isCapturing(): boolean {
    return this.capture !== null;
  }

  getNoiseFloor(): number {
    return this.noiseFloor;
  }

  getLastRms(): number {
    return this.lastRms;
  }

  /** Update silence / duration options when the call enters listening. */
  setListenOptions(opts: { silenceMs?: number; maxDurationSec?: number }): void {
    if (typeof opts.silenceMs === 'number' && Number.isFinite(opts.silenceMs)) {
      this.cfg.turnSilenceMs = Math.max(250, Math.min(2000, opts.silenceMs));
    }
    if (typeof opts.maxDurationSec === 'number' && Number.isFinite(opts.maxDurationSec)) {
      this.cfg.maxDurationMs = Math.max(1000, Math.min(120000, opts.maxDurationSec * 1000));
    }
    this.cfg.bargeSilenceMs = Math.max(300, Math.min(1200, Math.min(this.cfg.turnSilenceMs, this.cfg.bargeSilenceMs)));
  }

  setMode(mode: VadMode, nowMs: number): void {
    if (mode === 'paused') {
      this.mode = 'paused';
      this.capture = null;
      this.preRoll = [];
      this.preRollSamples = 0;
      this.speechRunMs = 0;
      return;
    }
    if (this.mode === 'paused') {
      // Resuming from pause: start clean, keep calibrated noise floor.
      this.capture = null;
      this.preRoll = [];
      this.preRollSamples = 0;
      this.speechRunMs = 0;
    }
    if (mode === 'barge') {
      this.mode = 'barge';
      this.armedAtMs = nowMs;
      if (!this.capture) this.speechRunMs = 0;
      return;
    }
    this.mode = mode;
    if (mode === 'idle' && !this.capture) {
      this.speechRunMs = 0;
    } else if (mode === 'turn' && !this.capture) {
      this.speechRunMs = 0;
    }
  }

  reset(): void {
    this.capture = null;
    this.preRoll = [];
    this.preRollSamples = 0;
    this.speechRunMs = 0;
  }

  private adaptNoise(rms: number): void {
    if (rms > 0.04) return;
    // Faster tracking while the noise floor is still far from the observed level.
    const alpha = rms < 0.004 ? 0.08 : 0.05;
    this.noiseFloor = Math.max(NOISE_FLOOR_MIN, Math.min(NOISE_FLOOR_MAX, this.noiseFloor * (1 - alpha) + rms * alpha));
  }

  private pushPreRoll(block: Float32Array): void {
    this.preRoll.push(block);
    this.preRollSamples += block.length;
    const maxSamples = Math.floor((this.cfg.preRollMs / 1000) * this.sampleRate);
    while (this.preRollSamples > maxSamples && this.preRoll.length > 1) {
      const removed = this.preRoll.shift()!;
      this.preRollSamples -= removed.length;
    }
  }

  private startCapture(bargeIn: boolean, speechMs: number, startMs: number, nowMs: number): void {
    const chunks = this.preRoll.slice();
    let totalSamples = this.preRollSamples;
    const maxSamples = Math.floor((this.cfg.preRollMs / 1000) * this.sampleRate);
    // Very long blocks: keep only the most recent maxSamples from the tail.
    if (totalSamples > maxSamples && chunks.length > 1) {
      let drop = totalSamples - maxSamples;
      while (drop > 0 && chunks.length > 1) {
        const first = chunks[0];
        if (first.length <= drop) {
          chunks.shift();
          totalSamples -= first.length;
          drop -= first.length;
        } else {
          chunks[0] = first.subarray(first.length - drop);
          totalSamples -= drop;
          drop = 0;
        }
      }
    }
    this.capture = {
      chunks,
      totalSamples,
      bargeIn,
      speechMs,
      silenceMs: 0,
      startedAtMs: startMs,
      silenceLimitMs: bargeIn ? this.cfg.bargeSilenceMs : this.cfg.turnSilenceMs,
    };
    this.preRoll = [];
    this.preRollSamples = 0;
    this.speechRunMs = 0;
    void nowMs;
  }

  private finishCapture(): CallVadEvent {
    const capture = this.capture!;
    this.capture = null;
    this.speechRunMs = 0;
    this.preRoll = [];
    this.preRollSamples = 0;
    if (capture.speechMs < this.cfg.minSpeechMs) {
      return { type: 'too_short', bargeIn: capture.bargeIn };
    }
    const samples = new Float32Array(capture.totalSamples);
    let offset = 0;
    for (const chunk of capture.chunks) {
      samples.set(chunk, offset);
      offset += chunk.length;
    }
    return {
      type: 'utterance',
      samples,
      durationMs: (capture.totalSamples / this.sampleRate) * 1000,
      speechMs: capture.speechMs,
      bargeIn: capture.bargeIn,
    };
  }

  process(samples: Float32Array, nowMs: number): CallVadFrame {
    const rms = rmsOf(samples);
    this.lastRms = rms;
    const blockMs = (samples.length / this.sampleRate) * 1000;
    const level = levelFromRms(rms);
    const events: CallVadEvent[] = [];
    if (this.mode === 'paused' || samples.length === 0) {
      return { events, rms, blockMs, level };
    }

    if (this.capture) {
      const capture = this.capture;
      const block = new Float32Array(samples);
      capture.chunks.push(block);
      capture.totalSamples += block.length;
      const captureThreshold = Math.max(0.006, this.noiseFloor * 2.0);
      if (rms >= captureThreshold) {
        capture.speechMs += blockMs;
        capture.silenceMs = 0;
      } else if (rms <= captureThreshold * 0.75) {
        capture.silenceMs += blockMs;
      }
      const tooLong = nowMs - capture.startedAtMs >= this.cfg.maxDurationMs;
      // Always close on trailing silence, even if the burst was too short —
      // otherwise a cough/short syllable would hold the capture open for 45s.
      if (capture.silenceMs >= capture.silenceLimitMs || tooLong) {
        events.push(this.finishCapture());
      }
      return { events, rms, blockMs, level };
    }

    this.pushPreRoll(new Float32Array(samples));

    if (this.mode === 'idle') {
      this.adaptNoise(rms);
      return { events, rms, blockMs, level };
    }

    if (this.mode === 'barge' && nowMs - this.armedAtMs < this.cfg.bargeCooldownMs) {
      this.adaptNoise(rms);
      return { events, rms, blockMs, level };
    }

    const isBarge = this.mode === 'barge';
    const threshold = isBarge
      ? Math.max(this.cfg.minBargeRms, this.noiseFloor * this.cfg.bargeNoiseFactor)
      : Math.max(this.cfg.minTurnRms, this.noiseFloor * this.cfg.turnNoiseFactor);

    if (rms >= threshold) {
      this.speechRunMs += blockMs;
      if (isBarge) {
        if (this.speechRunMs >= this.cfg.bargeTriggerMs) {
          const speechMs = this.speechRunMs;
          this.startCapture(true, speechMs, nowMs - speechMs, nowMs);
          events.push({ type: 'barge', speechMs });
        }
      } else if (this.speechRunMs >= this.cfg.turnOnsetMs) {
        const speechMs = this.speechRunMs;
        this.startCapture(false, speechMs, nowMs - speechMs, nowMs);
      }
    } else {
      this.speechRunMs = Math.max(0, this.speechRunMs - blockMs * 0.8);
      if (this.speechRunMs === 0) this.adaptNoise(rms);
    }

    return { events, rms, blockMs, level };
  }

  /** Force-close an active capture (e.g. the user taps "说完了，立即发送"). */
  flush(nowMs: number): CallVadEvent[] {
    if (!this.capture) return [];
    const capture = this.capture;
    const tooLong = nowMs - capture.startedAtMs >= this.cfg.maxDurationMs;
    void tooLong;
    return [this.finishCapture()];
  }
}
