import { Square } from 'lucide-react';
import type { ComputerPreview } from '../types';

interface ComputerDockProps {
  preview: ComputerPreview;
  aiName?: string;
  onStop: () => void;
}

export function ComputerDock({ preview, aiName = 'AI', onStop }: ComputerDockProps) {
  const mice = preview.mice ?? [];
  const subs = mice.filter((m) => m.role === 'sub');
  const shotW = Math.max(1, preview.width || 1);
  const shotH = Math.max(1, preview.height || 1);
  const busyCount = mice.filter((m) => m.busy).length;
  return (
    <aside className="computer-dock" role="status" aria-live="polite" aria-label={`${aiName} 正在操作电脑`}>
      <div className="computer-dock-head">
        <span className="computer-dock-live">
          <span className="computer-dock-dot" aria-hidden="true" />
          {aiName} 正在操作电脑
        </span>
        <span className="computer-dock-meta">
          {mice.length > 1 && (
            <span
              className="computer-dock-mice"
              title={`多鼠标并发：1 个主鼠标 + ${subs.length} 个子鼠标（最多 40 路）${busyCount ? `，${busyCount} 路正在动作` : ''}`}
            >
              主 1 + 子 {subs.length}
              <em>/ 40 路</em>
            </span>
          )}
          <span className="computer-dock-steps">
            {preview.stepCount > 0 ? `第 ${preview.stepCount} 步` : '看屏幕'}
          </span>
        </span>
      </div>
      {preview.dataUrl && (
        <div className="computer-dock-shot">
          <img src={preview.dataUrl} alt="最新屏幕截图" draggable={false} />
          {mice.map((m) => {
            const left = `${Math.min(100, Math.max(0, (m.x / shotW) * 100))}%`;
            const top = `${Math.min(100, Math.max(0, (m.y / shotH) * 100))}%`;
            const shortLabel = m.role === 'main' ? '主' : m.label.replace('子鼠标 ', '子');
            return (
              <span
                key={m.id}
                className={`computer-dock-mouse ${m.role === 'main' ? 'main' : 'sub'} ${m.busy ? 'busy' : ''} ${
                  m.pressed && m.pressed.length > 0 ? 'pressed' : ''
                }`}
                style={{ left, top, ['--mouse-color' as string]: m.color || '#2563eb' }}
                title={`${m.label}${m.busy ? ' · 动作中' : ''}`}
              >
                <svg viewBox="0 0 21 24" aria-hidden="true">
                  <path
                    d="M2.2 2.2 L2.2 19.2 L6.8 14.9 L10.1 22.2 L13.1 20.8 L9.8 13.7 L16.6 13.7 Z"
                    fill="var(--mouse-color)"
                    stroke="#fff"
                    strokeWidth="1.7"
                    strokeLinejoin="round"
                  />
                </svg>
                <span>{shortLabel}</span>
              </span>
            );
          })}
        </div>
      )}
      <div className="computer-dock-title" title={preview.lastTitle}>
        {preview.lastTitle || '正在查看屏幕…'}
      </div>
      <div className="computer-dock-foot">
        <span className="computer-dock-hint">
          Esc / Ctrl+Alt+Esc 立即停止{subs.length > 0 ? ' · 虚拟子鼠标' : ''}
        </span>
        <button type="button" className="computer-dock-stop" onClick={onStop} title="停止操作 (Esc)">
          <Square size={11} fill="currentColor" strokeWidth={0} />
          <span>停止</span>
        </button>
      </div>
    </aside>
  );
}