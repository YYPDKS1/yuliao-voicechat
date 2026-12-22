import { Square } from 'lucide-react';
import type { ComputerPreview } from '../types';

interface ComputerDockProps {
  preview: ComputerPreview;
  aiName?: string;
  onStop: () => void;
}

export function ComputerDock({ preview, aiName = 'AI', onStop }: ComputerDockProps) {
  return (
    <aside className="computer-dock" role="status" aria-live="polite" aria-label={`${aiName} 正在操作电脑`}>
      <div className="computer-dock-head">
        <span className="computer-dock-live">
          <span className="computer-dock-dot" aria-hidden="true" />
          {aiName} 正在操作电脑
        </span>
        <span className="computer-dock-steps">
          {preview.stepCount > 0 ? `第 ${preview.stepCount} 步` : '看屏幕'}
        </span>
      </div>
      {preview.dataUrl && (
        <div className="computer-dock-shot">
          <img src={preview.dataUrl} alt="最新屏幕截图" draggable={false} />
        </div>
      )}
      <div className="computer-dock-title" title={preview.lastTitle}>
        {preview.lastTitle || '正在查看屏幕…'}
      </div>
      <div className="computer-dock-foot">
        <span className="computer-dock-hint">Esc / Ctrl+Alt+Esc 立即停止</span>
        <button type="button" className="computer-dock-stop" onClick={onStop} title="停止操作 (Esc)">
          <Square size={11} fill="currentColor" strokeWidth={0} />
          <span>停止</span>
        </button>
      </div>
    </aside>
  );
}