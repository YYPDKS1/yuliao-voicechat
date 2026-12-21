import { useEffect, useRef, type RefObject } from 'react';
import type { VoiceCallPhase } from '../types';

interface VoiceOrbProps {
  phase: VoiceCallPhase;
  speechPhase: 'idle' | 'synthesizing' | 'playing';
  levelsRef: RefObject<number[]>;
}

interface Palette {
  core: [number, number, number];
  mid: [number, number, number];
  aura: [number, number, number];
  ring: number;
}

const PALETTES: Record<VoiceCallPhase, Palette> = {
  off: { core: [235, 238, 245], mid: [150, 158, 172], aura: [90, 98, 116], ring: 0.06 },
  connecting: { core: [240, 244, 255], mid: [170, 184, 220], aura: [100, 118, 170], ring: 0.12 },
  listening: { core: [255, 255, 255], mid: [212, 226, 255], aura: [132, 160, 255], ring: 0.2 },
  transcribing: { core: [250, 252, 255], mid: [190, 205, 240], aura: [120, 140, 200], ring: 0.24 },
  thinking: { core: [246, 248, 255], mid: [186, 196, 222], aura: [112, 126, 172], ring: 0.26 },
  working: { core: [246, 248, 255], mid: [176, 188, 224], aura: [104, 124, 196], ring: 0.3 },
  speaking: { core: [255, 255, 255], mid: [226, 236, 255], aura: [150, 176, 255], ring: 0.3 },
  paused: { core: [205, 210, 220], mid: [124, 130, 144], aura: [72, 78, 92], ring: 0.08 },
  error: { core: [255, 238, 232], mid: [255, 168, 150], aura: [190, 82, 70], ring: 0.14 },
};

const rgba = (c: [number, number, number], a: number) => `rgba(${c[0]}, ${c[1]}, ${c[2]}, ${a})`;

function blobPath(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  radius: number,
  t: number,
  seed: number,
  wobble: number,
) {
  const N = 84;
  const phase = seed * 1.73;
  ctx.beginPath();
  for (let i = 0; i <= N; i++) {
    const th = (i / N) * Math.PI * 2;
    const k =
      1 +
      wobble * Math.sin(3 * th + t * 0.62 + phase) +
      wobble * 0.62 * Math.sin(5 * th - t * 0.9 + phase * 2.1) +
      wobble * 0.42 * Math.sin(2 * th + t * 0.41 + seed) +
      wobble * 0.28 * Math.sin(7 * th + t * 1.35 + phase * 0.7);
    const x = cx + Math.cos(th) * radius * k;
    const y = cy + Math.sin(th) * radius * k;
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.closePath();
}

/**
 * Full-screen call visual: a monochrome, liquid light orb on black.
 * Reacts to real microphone energy while listening and synthesizes a soft
 * pulse while thinking / speaking so the call always feels alive.
 */
export function VoiceOrb({ phase, speechPhase, levelsRef }: VoiceOrbProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const phaseRef = useRef(phase);
  const speechPhaseRef = useRef(speechPhase);
  phaseRef.current = phase;
  speechPhaseRef.current = speechPhase;

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let width = 0;
    let height = 0;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const resize = () => {
      const w = canvas.clientWidth;
      const h = canvas.clientHeight;
      if (w <= 0 || h <= 0) return;
      const pxW = Math.round(w * dpr);
      const pxH = Math.round(h * dpr);
      if (canvas.width !== pxW || canvas.height !== pxH) {
        canvas.width = pxW;
        canvas.height = pxH;
      }
      width = w;
      height = h;
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
    const start = performance.now();
    let raf = 0;
    let energy = 0.12;
    let last = start;

    const energyTarget = (t: number) => {
      const p = phaseRef.current;
      const levels = levelsRef.current || [];
      if (p === 'listening') {
        let peak = 0;
        let sum = 0;
        for (let i = 0; i < levels.length; i++) {
          const v = levels[i] || 0;
          if (v > peak) peak = v;
          sum += v;
        }
        const avg = levels.length ? sum / levels.length : 0;
        return Math.min(1, 0.15 + Math.min(1, peak * 0.95) * 0.72 + Math.min(1, avg * 1.6) * 0.26);
      }
      switch (p) {
        case 'connecting':
          return 0.15 + 0.05 * Math.sin(t * 2.4);
        case 'transcribing':
          return 0.32 + 0.08 * Math.sin(t * 9.5);
        case 'thinking':
          return 0.24 + 0.09 * Math.sin(t * 2.7) + 0.04 * Math.sin(t * 4.9 + 1.2);
        case 'working':
          return 0.38 + 0.1 * Math.sin(t * 3.6) + 0.06 * Math.sin(t * 6.8 + 0.9) + 0.04 * Math.sin(t * 11.2);
        case 'speaking':
          if (speechPhaseRef.current === 'synthesizing') {
            return 0.3 + 0.08 * Math.sin(t * 4.2) + 0.05 * Math.sin(t * 7.4 + 0.7);
          }
          return (
            0.54 +
            0.2 * Math.abs(Math.sin(t * 4.4)) +
            0.14 * Math.sin(t * 8.9 + 1.1) +
            0.08 * Math.sin(t * 15.3 + 0.4)
          );
        case 'paused':
          return 0.05 + 0.022 * Math.sin(t * 1.3);
        case 'error':
          return 0.1 + 0.03 * Math.sin(t * 3.1);
        default:
          return 0.08;
      }
    };

    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      if (width <= 0 || height <= 0) return;
      const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
      last = now;
      const tRaw = reduceMotion ? 2.4 : (now - start) / 1000;
      const p = phaseRef.current;
      const pal = PALETTES[p];
      const target = Math.max(0.03, Math.min(1.05, energyTarget(tRaw)));
      const rate = target > energy ? 0.2 : 0.075;
      energy += (target - energy) * Math.min(1, rate * dt * 60);

      const S = Math.min(width, height);
      const cx = width / 2;
      const cy = height / 2;
      const baseR = S * 0.225;
      const pulse = 1 + energy * 0.1 + 0.018 * Math.sin(tRaw * 1.9);
      const R = baseR * pulse;
      const active = p === 'listening' || p === 'transcribing' || p === 'thinking' || p === 'speaking';

      ctx.clearRect(0, 0, width, height);

      // 1) Wide soft aura that lights the surrounding darkness.
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      const aura = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, R * 2.35);
      aura.addColorStop(0, rgba(pal.aura, 0.26 + energy * 0.16));
      aura.addColorStop(0.38, rgba(pal.aura, 0.12 + energy * 0.08));
      aura.addColorStop(0.72, rgba(pal.aura, 0.035));
      aura.addColorStop(1, rgba(pal.aura, 0));
      ctx.fillStyle = aura;
      ctx.fillRect(0, 0, width, height);
      ctx.restore();

      // 2) Delicate orbital rings — rotate slowly; speed up with energy.
      ctx.save();
      ctx.translate(cx, cy);
      const ringAlpha = pal.ring * (0.7 + energy * 0.9);
      ctx.strokeStyle = rgba(pal.mid, ringAlpha);
      ctx.lineWidth = Math.max(1, S * 0.0032);
      ctx.shadowColor = rgba(pal.aura, ringAlpha * 0.9);
      ctx.shadowBlur = S * 0.022;
      const ringR = R * (1.58 + 0.05 * Math.sin(tRaw * 1.1));
      for (let k = 0; k < 3; k++) {
        const rot = tRaw * (0.14 + energy * 0.22) + (k * Math.PI * 2) / 3;
        const span = Math.PI * (0.5 + 0.14 * (k % 2));
        ctx.beginPath();
        ctx.arc(0, 0, ringR, rot, rot + span);
        ctx.stroke();
      }
      if (active) {
        ctx.strokeStyle = rgba(pal.core, ringAlpha * 0.75);
        ctx.lineWidth = Math.max(0.8, S * 0.0022);
        ctx.beginPath();
        ctx.arc(0, 0, R * 1.3, -tRaw * 0.18, 0.5 - tRaw * 0.18);
        ctx.stroke();
      }
      ctx.restore();

      // 3) Layered liquid blobs, blended additively so they bloom like plasma.
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      const layers = [
        { scale: 1.24, amp: 0.075, alpha: 0.2, color: pal.aura, speed: 0.55, seed: 1.2 },
        { scale: 1.06, amp: 0.085, alpha: 0.34, color: pal.mid, speed: 0.72, seed: 2.7 },
        { scale: 0.9, amp: 0.075, alpha: 0.52, color: pal.mid, speed: 0.88, seed: 4.1 },
        { scale: 0.68, amp: 0.06, alpha: 0.9, color: pal.core, speed: 1.06, seed: 5.6 },
      ];
      layers.forEach((L, idx) => {
        const lr = R * (L.scale + energy * 0.05 * (1 - idx * 0.15));
        const wobble = L.amp * (0.72 + energy * (p === 'speaking' ? 0.75 : 0.9));
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(tRaw * 0.08 * (idx % 2 === 0 ? 1 : -1));
        ctx.translate(-cx, -cy);
        blobPath(ctx, cx, cy, lr, tRaw * L.speed + idx * 1.7, L.seed, wobble);
        const gx = cx - lr * 0.22;
        const gy = cy - lr * 0.28;
        const g = ctx.createRadialGradient(gx, gy, lr * 0.05, cx, cy, lr * 1.12);
        const a = Math.min(1, L.alpha * (0.72 + energy * (idx === 3 ? 0.35 : 0.5)));
        g.addColorStop(0, rgba(L.color, a));
        g.addColorStop(0.48, rgba(L.color, a * (idx === 3 ? 0.82 : 0.55)));
        g.addColorStop(0.82, rgba(L.color, a * 0.16));
        g.addColorStop(1, rgba(L.color, 0));
        ctx.fillStyle = g;
        ctx.fill();
        ctx.restore();
      });
      ctx.restore();

      // 4) Specular core highlight.
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      const hi = ctx.createRadialGradient(cx - R * 0.24, cy - R * 0.3, 0, cx - R * 0.24, cy - R * 0.3, R * 0.62);
      hi.addColorStop(0, rgba(pal.core, 0.85));
      hi.addColorStop(0.42, rgba(pal.core, 0.25));
      hi.addColorStop(1, rgba(pal.core, 0));
      ctx.fillStyle = hi;
      ctx.beginPath();
      ctx.arc(cx - R * 0.24, cy - R * 0.3, R * 0.62, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    };

    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [levelsRef]);

  return <canvas ref={canvasRef} className="voice-orb-canvas" aria-hidden="true" />;
}