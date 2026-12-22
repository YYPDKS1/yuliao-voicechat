import { useEffect, useRef, useState } from 'react';
import { ExternalLink, Eye, EyeOff, KeyRound, Loader2, X } from 'lucide-react';
import { Logo } from './Logo';

interface KeyDialogProps {
  open: boolean;
  saving: boolean;
  hint?: string;
  error?: string | null;
  providerName?: string;
  keyUrl?: string;
  placeholder?: string;
  onSave: (apiKey: string) => void;
  onClose: () => void;
  onOpenSettings: () => void;
}

export function KeyDialog({
  open,
  saving,
  hint,
  error,
  providerName = 'AI 服务',
  keyUrl,
  placeholder = 'sk-...',
  onSave,
  onClose,
  onOpenSettings,
}: KeyDialogProps) {
  const [value, setValue] = useState('');
  const [visible, setVisible] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) {
      setValue('');
      setVisible(false);
      window.setTimeout(() => inputRef.current?.focus(), 60);
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !saving) onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, saving, onClose]);

  if (!open) return null;

  const canSave = value.trim().length > 0 && !saving;
  const keyLabel = providerName.endsWith('API') ? `${providerName} Key` : `${providerName} API Key`;
  const submit = () => {
    if (canSave) onSave(value.trim());
  };

  return (
    <div className="modal-overlay" onMouseDown={(e) => e.target === e.currentTarget && !saving && onClose()}>
      <div className="modal-card key-dialog" role="dialog" aria-modal="true" aria-labelledby="key-dialog-title">
        <button type="button" className="modal-close" aria-label="关闭" onClick={onClose} disabled={saving}>
          <X size={18} />
        </button>
        <div className="key-dialog-head">
          <Logo size={40} />
          <h2 id="key-dialog-title">连接 {providerName}</h2>
          <p>输入你的 {keyLabel} 即可开始对话。Key 只保存在本机配置文件中，不会发送给其他服务。</p>
        </div>

        {hint && (
          <div className="key-hint">
            <KeyRound size={14} strokeWidth={1.8} />
            <span>已保存：{hint}，留空直接关闭即可继续使用。</span>
          </div>
        )}

        <div className="field">
          <label htmlFor="key-dialog-input">{keyLabel}</label>
          <div className="input-wrap">
            <input
              id="key-dialog-input"
              ref={inputRef}
              type={visible ? 'text' : 'password'}
              value={value}
              placeholder={placeholder}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => setValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  submit();
                }
              }}
            />
            <button
              type="button"
              className="input-icon-btn"
              title={visible ? '隐藏 API Key' : '显示 API Key'}
              aria-label={visible ? '隐藏 API Key' : '显示 API Key'}
              onClick={() => setVisible((v) => !v)}
            >
              {visible ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </div>

        {error && <div className="form-error">{error}</div>}

        <div className="key-dialog-links">
          {keyUrl ? (
            <button
              type="button"
              className="link-btn"
              onClick={() => {
                if (window.voiceChat?.openExternal) void window.voiceChat.openExternal(keyUrl);
                else window.open(keyUrl, '_blank', 'noopener,noreferrer');
              }}
            >
              获取 {keyLabel}
              <ExternalLink size={13} strokeWidth={1.9} />
            </button>
          ) : (
            <span />
          )}
          <button type="button" className="link-btn" onClick={onOpenSettings} disabled={saving}>
            更多设置
          </button>
        </div>

        <div className="key-dialog-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={saving}>
            稍后再说
          </button>
          <button type="button" className="btn btn-primary" onClick={submit} disabled={!canSave}>
            {saving && <Loader2 size={15} className="spin" />}
            保存并开始
          </button>
        </div>
      </div>
    </div>
  );
}