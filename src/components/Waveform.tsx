import { useEffect, useRef, type RefObject } from 'react';

interface WaveformProps {
  levelsRef: RefObject<number[]>;
  barCount?: number;
}

export function Waveform({ levelsRef, barCount = 36 }: WaveformProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let raf = 0;
    let w = 0;
    let h = 0;
    let dpr = 1;
    let t = 0;
    const display = new Array<number>(barCount).fill(0);

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1;
      w = Math.max(1, rect.width);
      h = Math.max(1, rect.height);
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    resize();

    const draw = () => {
      t += 0.033;
      const target = levelsRef.current || [];
      const color = getComputedStyle(canvas).color || '#0d0d0d';
      ctx.clearRect(0, 0, w, h);
      const gap = w < 260 ? 3 : 4;
      const barW = Math.max(2, Math.min(5, (w - gap * (barCount - 1)) / barCount));
      const total = barCount * barW + gap * (barCount - 1);
      const startX = Math.max(0, (w - total) / 2);
      ctx.fillStyle = color;
      for (let i = 0; i < barCount; i++) {
        const tv = target[i] ?? 0;
        const idle = 0.1 + 0.06 * Math.sin(t * 2.4 + i * 0.55) + 0.035 * Math.sin(t * 1.3 + i * 1.1);
        const dest = Math.min(1, Math.max(idle, tv));
        display[i] += (dest - display[i]) * (dest > display[i] ? 0.32 : 0.11);
        const barH = Math.max(3, Math.min(h - 2, display[i] * (h - 6)));
        const x = startX + i * (barW + gap);
        const y = (h - barH) / 2;
        const r = Math.min(barW / 2, barH / 2);
        ctx.beginPath();
        if (typeof ctx.roundRect === 'function') ctx.roundRect(x, y, barW, barH, r);
        else ctx.rect(x, y, barW, barH);
        ctx.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [barCount, levelsRef]);

  return <canvas ref={canvasRef} className="waveform-canvas" aria-hidden="true" />;
}