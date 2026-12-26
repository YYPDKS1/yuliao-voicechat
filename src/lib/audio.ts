/** WAV encoding/decoding and Web Audio helpers. */

export function concatFloat32(chunks: Float32Array[]): Float32Array {
  let total = 0;
  for (const c of chunks) total += c.length;
  const out = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.length;
  }
  return out;
}

export function downsampleTo16k(input: Float32Array, inputRate: number): Float32Array {
  const targetRate = 16000;
  if (Math.abs(inputRate - targetRate) < 1) return input;
  if (inputRate < targetRate) {
    // Rare: interpolate upward.
    const ratio = inputRate / targetRate;
    const length = Math.max(1, Math.round(input.length / ratio));
    const out = new Float32Array(length);
    for (let i = 0; i < length; i++) {
      const pos = i * ratio;
      const i0 = Math.floor(pos);
      const i1 = Math.min(input.length - 1, i0 + 1);
      const frac = pos - i0;
      out[i] = (input[i0] ?? 0) * (1 - frac) + (input[i1] ?? 0) * frac;
    }
    return out;
  }
  const ratio = inputRate / targetRate;
  const length = Math.max(1, Math.floor(input.length / ratio));
  const out = new Float32Array(length);
  for (let i = 0; i < length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j++) {
      sum += input[j];
      count++;
    }
    out[i] = count > 0 ? sum / count : 0;
  }
  return out;
}

export function encodeWav16k(samples: Float32Array, sampleRate = 16000): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeString = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  writeString(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, samples.length * 2, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }
  return buffer;
}

export function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  let binary = '';
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const sub = bytes.subarray(i, i + chunkSize);
    binary += String.fromCharCode.apply(null, Array.from(sub));
  }
  return btoa(binary);
}

export function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

let sharedCtx: AudioContext | null = null;

export function getAudioContext(): AudioContext {
  if (!sharedCtx) {
    const Ctor: typeof AudioContext = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    sharedCtx = new Ctor();
  }
  return sharedCtx;
}

export async function unlockAudio(): Promise<void> {
  try {
    const ctx = getAudioContext();
    if (ctx.state === 'suspended') await ctx.resume();
  } catch {
    // ignore
  }
}

export const CUSTOM_VOICE_SAMPLE_RATE = 24000;

export interface DecodedReferenceAudio {
  wavBase64: string;
  duration: number;
  filename: string;
  sampleRate: number;
}

/**
 * Decode any browser-supported audio file (wav/mp3/m4a/flac/ogg/webm) locally
 * and convert it to a 24 kHz mono 16-bit WAV ready for reference cloning.
 */
export async function decodeReferenceAudioFile(
  file: File,
  minSeconds = 2,
  maxSeconds = 60,
): Promise<DecodedReferenceAudio> {
  if (!file || file.size <= 0) throw new Error('音频文件是空的，请重新选择。');
  if (file.size > 32 * 1024 * 1024) throw new Error('音频文件过大，请控制在 30 MB 以内（60 秒以内）。');
  const raw = await file.arrayBuffer();
  const ctx = getAudioContext();
  if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
  let decoded: AudioBuffer;
  try {
    decoded = await ctx.decodeAudioData(raw.slice(0));
  } catch {
    throw new Error('无法解码这个音频文件，请换用 wav / mp3 / m4a / flac / ogg 格式后重试。');
  }
  const duration = decoded.duration;
  if (!Number.isFinite(duration) || duration <= 0) {
    throw new Error('无法读取这个音频文件的时长，请更换文件后重试。');
  }
  if (duration < minSeconds) {
    throw new Error(`参考音频太短了（${duration.toFixed(1)} 秒），请至少提供 ${minSeconds} 秒清晰的单人说话。`);
  }
  if (duration > maxSeconds) {
    throw new Error(`参考音频太长了（${duration.toFixed(1)} 秒），请控制在 ${maxSeconds} 秒以内。`);
  }
  const targetRate = CUSTOM_VOICE_SAMPLE_RATE;
  const frames = Math.max(1, Math.round(duration * targetRate));
  const OfflineCtor: typeof OfflineAudioContext | undefined =
    window.OfflineAudioContext ||
    (window as unknown as { webkitOfflineAudioContext?: typeof OfflineAudioContext }).webkitOfflineAudioContext;
  let samples: Float32Array;
  if (OfflineCtor) {
    const offline = new OfflineCtor(1, frames, targetRate);
    const src = offline.createBufferSource();
    src.buffer = decoded;
    src.connect(offline.destination);
    src.start(0);
    const rendered = await offline.startRendering();
    samples = rendered.getChannelData(0);
  } else {
    // Fallback for very old runtimes: manually downmix then linear-resample.
    const ch0 = decoded.getChannelData(0);
    const ch1 = decoded.numberOfChannels > 1 ? decoded.getChannelData(1) : null;
    const mono = new Float32Array(decoded.length);
    for (let i = 0; i < decoded.length; i++) {
      mono[i] = ch1 ? (ch0[i] + ch1[i]) * 0.5 : ch0[i];
    }
    const srcRate = decoded.sampleRate;
    samples = new Float32Array(frames);
    for (let i = 0; i < frames; i++) {
      const pos = (i * srcRate) / targetRate;
      const i0 = Math.floor(pos);
      const i1 = Math.min(mono.length - 1, i0 + 1);
      const frac = pos - i0;
      samples[i] = (mono[i0] ?? 0) * (1 - frac) + (mono[i1] ?? 0) * frac;
    }
  }
  let peak = 0;
  for (let i = 0; i < samples.length; i++) {
    const a = Math.abs(samples[i]);
    if (a > peak) peak = a;
  }
  if (peak < 0.002) {
    throw new Error('参考音频几乎没有声音，请上传清晰的人声录音。');
  }
  const wav = encodeWav16k(samples, targetRate);
  return {
    wavBase64: arrayBufferToBase64(wav),
    duration: samples.length / targetRate,
    filename: file.name,
    sampleRate: targetRate,
  };
}

export function mapMicError(err: unknown): string {
  const e = err as { name?: string; message?: string };
  switch (e?.name) {
    case 'NotAllowedError':
    case 'PermissionDeniedError':
    case 'SecurityError':
      return '无法访问麦克风，请在 Windows「设置 → 隐私和安全性 → 麦克风」中允许桌面应用使用麦克风。';
    case 'NotFoundError':
    case 'DevicesNotFoundError':
      return '没有检测到可用的麦克风，请在 Windows 声音设置中连接并选择正确的输入设备。';
    case 'NotReadableError':
    case 'TrackStartError':
      return '麦克风无法启动：它可能正被其他程序占用（会议、直播、录屏或语音软件），也可能是系统音频服务或驱动异常。请关闭可能占用麦克风的程序后重试；若仍失败，请检查 Windows 声音设置中的输入设备。';
    case 'OverconstrainedError':
      return '当前麦克风不支持所需的录音参数，请在 Windows 声音设置中更换默认输入设备后重试。';
    case 'AbortError':
      return '麦克风启动被中断，请重试。';
    default:
      return `无法启动麦克风：${e?.message || '未知错误'}`;
  }
}