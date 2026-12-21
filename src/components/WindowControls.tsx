import { useEffect, useState } from 'react';
import { Copy, Minus, Square, X } from 'lucide-react';

export function WindowControls() {
  const [maximized, setMaximized] = useState(false);
  const bridge = window.voiceChat;

  useEffect(() => {
    if (!bridge) return;
    let disposed = false;
    void bridge.isMaximized().then((v) => {
      if (!disposed) setMaximized(v);
    });
    const off = bridge.onMaximizedChange((v) => setMaximized(v));
    return () => {
      disposed = true;
      off();
    };
  }, [bridge]);

  return (
    <div className="window-controls" role="group" aria-label="窗口控制">
      <button
        type="button"
        className="win-btn"
        title="最小化"
        aria-label="最小化"
        onClick={() => void window.voiceChat?.minimize()}
      >
        <Minus size={15} strokeWidth={1.7} />
      </button>
      <button
        type="button"
        className="win-btn"
        title={maximized ? '还原' : '最大化'}
        aria-label={maximized ? '还原' : '最大化'}
        onClick={() => {
          void window.voiceChat?.toggleMaximize().then((v) => {
            if (typeof v === 'boolean') setMaximized(v);
          });
        }}
      >
        {maximized ? <Copy size={13} strokeWidth={1.6} /> : <Square size={12} strokeWidth={1.7} />}
      </button>
      <button
        type="button"
        className="win-btn win-btn-close"
        title="关闭"
        aria-label="关闭"
        onClick={() => void window.voiceChat?.close()}
      >
        <X size={16} strokeWidth={1.7} />
      </button>
    </div>
  );
}