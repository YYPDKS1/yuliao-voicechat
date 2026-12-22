import { useEffect } from 'react';
import { Eye, Monitor, MousePointerClick, ShieldAlert, Square } from 'lucide-react';

interface ComputerModeDialogProps {
  open: boolean;
  aiName?: string;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ComputerModeDialog({ open, aiName = 'AI', onCancel, onConfirm }: ComputerModeDialogProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div
      className="computer-dialog-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onCancel();
      }}
    >
      <div className="computer-dialog" role="dialog" aria-modal="true" aria-label="开启电脑模式">
        <div className="computer-dialog-head">
          <div className="computer-dialog-icon">
            <Monitor size={22} strokeWidth={1.7} />
          </div>
          <div>
            <h2>开启电脑模式？</h2>
            <p>开启后，{aiName} 可以看见你的屏幕，并通过鼠标和键盘帮你完成任务。</p>
          </div>
        </div>

        <ul className="computer-dialog-list">
          <li>
            <Eye size={17} strokeWidth={1.8} />
            <div>
              <strong>看屏幕</strong>
              <span>操作前后会截取当前显示器的画面并发送给 {aiName}，用来辨认界面和确认结果；透明多鼠标浮层会被系统排除在截图之外。</span>
            </div>
          </li>
          <li>
            <MousePointerClick size={17} strokeWidth={1.8} />
            <div>
              <strong>操作电脑（支持多鼠标并发）</strong>
              <span>可以移动和点击鼠标、拖动、滚动、输入文字、按快捷键、打开应用和切换窗口。最多支持 40 路鼠标并发：1 个主鼠标 + 39 个虚拟子鼠标，子指针会显示在屏幕浮层上，不会出现在截图里。</span>
            </div>
          </li>
          <li>
            <Square size={17} strokeWidth={1.8} />
            <div>
              <strong>随时停止</strong>
              <span>点击停止按钮、按 Esc，或使用全局快捷键 Ctrl+Alt+Esc 立即中断并释放按键，即使焦点在别的窗口也有效。</span>
            </div>
          </li>
        </ul>

        <div className="computer-dialog-warning">
          <ShieldAlert size={17} strokeWidth={1.8} />
          <span>
            删除文件、发送消息或邮件、付款下单等不可逆的操作会先征求你的确认；开启前请先关闭屏幕上的密码、验证码等敏感内容。
          </span>
        </div>

        <div className="computer-dialog-actions">
          <button type="button" className="btn btn-ghost" onClick={onCancel}>
            取消
          </button>
          <button type="button" className="btn btn-primary computer-dialog-confirm" onClick={onConfirm}>
            开启电脑模式
          </button>
        </div>
      </div>
    </div>
  );
}