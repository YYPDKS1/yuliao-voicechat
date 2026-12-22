import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Monitor, Settings, Sparkles } from 'lucide-react';
import type { BackendConfig, ModelPreset } from '../types';
import { findPreset, modelDisplayName } from '../lib/format';

interface ModelMenuProps {
  config: BackendConfig;
  presets: ModelPreset[];
  providerName?: string;
  onSelectPreset: (preset: ModelPreset) => void;
  onOpenModelSettings: () => void;
}

export function ModelMenu({ config, presets, providerName, onSelectPreset, onOpenModelSettings }: ModelMenuProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const current = findPreset(config, presets);
  const label = modelDisplayName(config);
  const isDeepSeek = (config.provider || 'deepseek') === 'deepseek';

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  return (
    <div className="model-menu" ref={rootRef}>
      <button
        type="button"
        className={`model-trigger ${open ? 'open' : ''}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {config.thinking && <Sparkles size={14} strokeWidth={1.9} className="model-trigger-icon" />}
        <span className="model-trigger-label">{label}</span>
        <ChevronDown size={15} strokeWidth={1.8} className="model-trigger-chevron" />
      </button>

      {open && (
        <div className="model-dropdown" role="menu">
          {isDeepSeek ? (
            <>
              <div className="model-dropdown-title">选择模型</div>
              {presets.map((p) => {
                const active = current?.id === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={active}
                    className={`model-option ${active ? 'active' : ''}`}
                    onClick={() => {
                      setOpen(false);
                      if (!active) onSelectPreset(p);
                    }}
                  >
                    <div className="model-option-main">
                      <div className="model-option-top">
                        <span className="model-option-label">{p.label}</span>
                        {p.vision && (
                          <span className="model-option-badge">
                            <Monitor size={11} strokeWidth={2} />
                            电脑
                          </span>
                        )}
                        {p.thinking && (
                          <span className="model-option-badge">
                            <Sparkles size={11} strokeWidth={2} />
                            思考
                          </span>
                        )}
                      </div>
                      <span className="model-option-desc">{p.desc}</span>
                    </div>
                    <span className="model-option-check">{active && <Check size={16} strokeWidth={2} />}</span>
                  </button>
                );
              })}
            </>
          ) : (
            <>
              <div className="model-dropdown-title">{providerName || '当前服务商'} · 当前模型</div>
              <div className="model-option active model-option-current" role="menuitem" aria-disabled="true">
                <div className="model-option-main">
                  <div className="model-option-top">
                    <span className="model-option-label">{config.model}</span>
                    {config.thinking && (
                      <span className="model-option-badge">
                        <Sparkles size={11} strokeWidth={2} />
                        思考
                      </span>
                    )}
                  </div>
                  <span className="model-option-desc">
                    {config.protocol === 'anthropic' ? 'Anthropic 原生协议' : 'OpenAI 兼容协议'}
                  </span>
                </div>
                <span className="model-option-check">
                  <Check size={16} strokeWidth={2} />
                </span>
              </div>
            </>
          )}
          <div className="model-dropdown-divider" />
          <button
            type="button"
            role="menuitem"
            className="model-option model-option-settings"
            onClick={() => {
              setOpen(false);
              onOpenModelSettings();
            }}
          >
            <div className="model-option-main">
              <div className="model-option-top">
                <Settings size={14} strokeWidth={1.8} />
                <span className="model-option-label">模型与 API 设置</span>
              </div>
              <span className="model-option-desc">切换服务商、自动获取模型列表、测试连接</span>
            </div>
          </button>
        </div>
      )}
    </div>
  );
}