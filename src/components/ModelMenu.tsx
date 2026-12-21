import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Monitor, Settings, Sparkles } from 'lucide-react';
import type { BackendConfig, ModelPreset } from '../types';
import { findPreset, modelDisplayName } from '../lib/format';

interface ModelMenuProps {
  config: BackendConfig;
  presets: ModelPreset[];
  onSelectPreset: (preset: ModelPreset) => void;
  onOpenModelSettings: () => void;
}

export function ModelMenu({ config, presets, onSelectPreset, onOpenModelSettings }: ModelMenuProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const current = findPreset(config, presets);
  const label = modelDisplayName(config);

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
                <span className="model-option-label">自定义模型与参数</span>
              </div>
              <span className="model-option-desc">填写模型名、Base URL、温度与系统提示词</span>
            </div>
          </button>
        </div>
      )}
    </div>
  );
}