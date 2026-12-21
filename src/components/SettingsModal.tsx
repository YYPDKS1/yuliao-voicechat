import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  KeyRound,
  Loader2,
  Moon,
  Play,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Square,
  Sun,
  Trash2,
  Volume2,
  X,
} from 'lucide-react';
import type { BackendConfig, BackendInfo, ConfigResponse, ModelPreset, Theme, VoiceOption, VoiceStyle } from '../types';
import { backend } from '../lib/backend';
import { getAudioContext } from '../lib/audio';
import { findPreset, formatDuration, languageLabel } from '../lib/format';
import { Logo } from './Logo';

export type SettingsTab = 'api' | 'voice' | 'general';

interface SettingsModalProps {
  open: boolean;
  initialTab: SettingsTab;
  config: BackendConfig;
  voices: VoiceOption[];
  voiceStyles: VoiceStyle[];
  presets: ModelPreset[];
  defaultSystemPrompt: string;
  backendInfo: BackendInfo | null;
  appVersion: string;
  engineErrors: Record<string, string>;
  theme: Theme;
  onThemeChange: (theme: Theme) => void;
  onClose: () => void;
  onSaved: (resp: ConfigResponse) => void;
  onClearHistory: () => void;
  onOpenDataDir: () => void;
  onOpenLog: () => void;
  onShowToast: (message: string, tone?: 'default' | 'error') => void;
}

const LANGUAGES = ['auto', 'zh', 'en', 'ja', 'ko', 'yue'];

function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`switch ${checked ? 'switch-on' : ''}`}
      onClick={() => onChange(!checked)}
    >
      <span className="switch-knob" />
    </button>
  );
}

export function SettingsModal(props: SettingsModalProps) {
  const {
    open,
    initialTab,
    config,
    voices,
    voiceStyles,
    presets,
    defaultSystemPrompt,
    backendInfo,
    appVersion,
    engineErrors,
    theme,
    onThemeChange,
    onClose,
    onSaved,
    onClearHistory,
    onOpenDataDir,
    onOpenLog,
    onShowToast,
  } = props;

  const [tab, setTab] = useState<SettingsTab>(initialTab);

  // ---- API / model draft
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [apiKeyVisible, setApiKeyVisible] = useState(false);
  const [baseUrl, setBaseUrl] = useState(config.base_url);
  const [model, setModel] = useState(config.model);
  const [thinking, setThinking] = useState(config.thinking);
  const [reasoningEffort, setReasoningEffort] = useState<'high' | 'max'>(config.reasoning_effort);
  const [temperature, setTemperature] = useState(config.temperature);
  const [systemPrompt, setSystemPrompt] = useState(config.system_prompt);

  // ---- voice draft
  const [voiceId, setVoiceId] = useState(config.voice_id);
  const [voiceSpeed, setVoiceSpeed] = useState(config.voice_speed);
  const [voiceInstruction, setVoiceInstruction] = useState(config.voice_instruction || '');
  const [voiceStyle, setVoiceStyle] = useState(config.voice_style || 'natural');
  const [voiceFilter, setVoiceFilter] = useState<'all' | '女声' | '男声'>('all');
  const [callBargeIn, setCallBargeIn] = useState(config.call_barge_in ?? true);
  const [asrLanguage, setAsrLanguage] = useState(config.asr_language);
  const [autoSpeak, setAutoSpeak] = useState(config.auto_speak);
  const [autoSend, setAutoSend] = useState(config.auto_send);
  const [autoStop, setAutoStop] = useState(config.auto_stop);

  // ---- shared state
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [testState, setTestState] = useState<{ status: 'idle' | 'testing' | 'ok' | 'fail'; message?: string }>({ status: 'idle' });
  const [clearingKey, setClearingKey] = useState(false);
  const [confirmClearKey, setConfirmClearKey] = useState(false);
  const [confirmClearHistory, setConfirmClearHistory] = useState(false);

  // ---- voice preview
  const [previewingId, setPreviewingId] = useState<string | null>(null);
  const [loadingPreviewId, setLoadingPreviewId] = useState<string | null>(null);
  const previewSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const previewTokenRef = useRef(0);
  const bodyRef = useRef<HTMLDivElement | null>(null);

  const stopPreview = useCallback(() => {
    previewTokenRef.current += 1;
    const src = previewSourceRef.current;
    if (src) {
      src.onended = null;
      try {
        src.stop();
      } catch {
        /* ignore */
      }
      previewSourceRef.current = null;
    }
    setPreviewingId(null);
    setLoadingPreviewId(null);
  }, []);

  // Reset the draft whenever the modal opens.
  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setApiKeyInput('');
    setApiKeyVisible(false);
    setBaseUrl(config.base_url);
    setModel(config.model);
    setThinking(config.thinking);
    setReasoningEffort(config.reasoning_effort);
    setTemperature(config.temperature);
    setSystemPrompt(config.system_prompt);
    setVoiceId(config.voice_id);
    setVoiceSpeed(config.voice_speed);
    setVoiceInstruction(config.voice_instruction || '');
    setVoiceStyle(config.voice_style || 'natural');
    setVoiceFilter('all');
    setCallBargeIn(config.call_barge_in ?? true);
    setAsrLanguage(config.asr_language);
    setAutoSpeak(config.auto_speak);
    setAutoSend(config.auto_send);
    setAutoStop(config.auto_stop);
    setSaving(false);
    setFormError(null);
    setTestState({ status: 'idle' });
    setConfirmClearKey(false);
    setConfirmClearHistory(false);
    setClearingKey(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialTab]);

  const handleClose = useCallback(() => {
    stopPreview();
    onClose();
  }, [onClose, stopPreview]);

  useEffect(() => {
    if (!open) {
      stopPreview();
      return;
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        handleClose();
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [open, handleClose, stopPreview]);

  useEffect(() => {
    return () => {
      previewTokenRef.current += 1;
      const src = previewSourceRef.current;
      if (src) {
        src.onended = null;
        try {
          src.stop();
        } catch {
          /* ignore */
        }
      }
    };
  }, []);

  if (!open) return null;

  const activePreset = findPreset({ model, thinking, reasoning_effort: reasoningEffort }, presets);
  const styles: VoiceStyle[] = voiceStyles && voiceStyles.length > 0 ? voiceStyles : [{ id: 'natural', name: '自然', desc: '保持音色原本的语气' }];
  const selectedStyle = styles.find((s) => s.id === voiceStyle) || styles[0];
  const visibleVoices = voiceFilter === 'all' ? voices : voices.filter((v) => v.gender === voiceFilter);

  const applyPreset = (p: ModelPreset) => {
    setModel(p.model);
    setThinking(p.thinking);
    setReasoningEffort(p.reasoning_effort);
    setFormError(null);
  };

  const validate = (): string | null => {
    if (!model.trim()) return '模型名称不能为空。';
    if (!/^https?:\/\//i.test(baseUrl.trim())) return 'Base URL 需要以 http:// 或 https:// 开头。';
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) return '温度需要在 0 到 2 之间。';
    if (!Number.isFinite(voiceSpeed) || voiceSpeed < 0.6 || voiceSpeed > 1.8) return '语速需要在 0.6 到 1.8 之间。';
    if (voiceInstruction.length > 600) return '自定义音色描述不能超过 600 个字符。';
    if (systemPrompt.length > 4000) return '系统提示词不能超过 4000 个字符。';
    return null;
  };

  const handleSave = async () => {
    const err = validate();
    if (err) {
      setFormError(err);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const patch: Record<string, unknown> = {
        base_url: baseUrl.trim(),
        model: model.trim(),
        thinking,
        reasoning_effort: reasoningEffort,
        temperature,
        system_prompt: systemPrompt,
        voice_id: voiceId,
        voice_speed: voiceSpeed,
        voice_instruction: voiceInstruction.trim(),
        voice_style: voiceStyle,
        asr_language: asrLanguage,
        auto_speak: autoSpeak,
        auto_send: autoSend,
        auto_stop: autoStop,
        call_barge_in: callBargeIn,
      };
      if (apiKeyInput.trim()) patch.api_key = apiKeyInput.trim();
      const resp = await backend.updateConfig(patch);
      onSaved(resp);
      setApiKeyInput('');
      setApiKeyVisible(false);
      onShowToast('设置已保存');
    } catch (e) {
      setFormError((e as Error)?.message || '保存失败，请稍后重试。');
    } finally {
      setSaving(false);
    }
  };

  const handleClearKey = async () => {
    setClearingKey(true);
    try {
      const resp = await backend.clearApiKey();
      onSaved(resp);
      setApiKeyInput('');
      setConfirmClearKey(false);
      setTestState({ status: 'idle' });
      onShowToast('已清除已保存的 API Key');
    } catch (e) {
      onShowToast((e as Error)?.message || '清除失败', 'error');
    } finally {
      setClearingKey(false);
    }
  };

  const handleTest = async () => {
    setTestState({ status: 'testing' });
    try {
      const payload: Record<string, unknown> = {
        base_url: baseUrl.trim(),
        model: model.trim(),
        thinking,
        reasoning_effort: reasoningEffort,
        temperature,
      };
      if (apiKeyInput.trim()) payload.api_key = apiKeyInput.trim();
      const res = await backend.testDeepSeek(payload);
      setTestState({ status: res.ok ? 'ok' : 'fail', message: res.message || (res.ok ? '连接成功' : '连接失败') });
    } catch (e) {
      setTestState({ status: 'fail', message: (e as Error)?.message || '测试失败，请稍后重试。' });
    }
  };

  const CUSTOM_PREVIEW_ID = '__custom__';

  const handlePreview = async (
    key: string,
    text: string,
    voiceIdForPreview: string,
    instruction?: string,
    styleOverride?: string,
  ) => {
    if (previewingId === key) {
      stopPreview();
      return;
    }
    stopPreview();
    const token = previewTokenRef.current;
    setLoadingPreviewId(key);
    try {
      const wav = await backend.ttsPreview(text, voiceIdForPreview, voiceSpeed, instruction, styleOverride ?? voiceStyle);
      if (token !== previewTokenRef.current) return;
      const ctx = getAudioContext();
      if (ctx.state === 'suspended') await ctx.resume().catch(() => {});
      const buffer = await ctx.decodeAudioData(wav.slice(0));
      if (token !== previewTokenRef.current) return;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.playbackRate.value = Math.max(0.6, Math.min(1.8, voiceSpeed));
      src.connect(ctx.destination);
      previewSourceRef.current = src;
      src.onended = () => {
        if (previewSourceRef.current === src) {
          previewSourceRef.current = null;
          setPreviewingId(null);
        }
      };
      src.start();
      setPreviewingId(key);
    } catch (e) {
      if (token === previewTokenRef.current) {
        onShowToast((e as Error)?.message || '试听失败，请稍后重试。', 'error');
      }
    } finally {
      if (token === previewTokenRef.current) setLoadingPreviewId(null);
    }
  };

  const handlePreviewCustom = () => {
    const draft = voiceInstruction.trim();
    if (!draft) {
      onShowToast('先写下想要的声音描述，再试听自定义音色。');
      return;
    }
    const preset = voices.find((v) => v.id === voiceId) || voices[0];
    void handlePreview(CUSTOM_PREVIEW_ID, preset.preview, preset.id, draft);
  };

  const changeTab = (next: SettingsTab) => {
    stopPreview();
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
    setTab(next);
    setFormError(null);
  };

  const engineErrorList = Object.entries(engineErrors || {});

  return (
    <div className="modal-overlay" onMouseDown={(e) => e.target === e.currentTarget && handleClose()}>
      <div className="modal-card settings-modal" role="dialog" aria-modal="true" aria-label="设置">
        <div className="settings-head">
          <h2>设置</h2>
          <button type="button" className="modal-close modal-close-inline" aria-label="关闭设置" onClick={handleClose}>
            <X size={19} />
          </button>
        </div>

        <div className="settings-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={tab === 'api'} className={`settings-tab ${tab === 'api' ? 'active' : ''}`} onClick={() => changeTab('api')}>
            <Sparkles size={15} strokeWidth={1.8} />
            模型与 API
          </button>
          <button type="button" role="tab" aria-selected={tab === 'voice'} className={`settings-tab ${tab === 'voice' ? 'active' : ''}`} onClick={() => changeTab('voice')}>
            <Volume2 size={15} strokeWidth={1.8} />
            语音
          </button>
          <button type="button" role="tab" aria-selected={tab === 'general'} className={`settings-tab ${tab === 'general' ? 'active' : ''}`} onClick={() => changeTab('general')}>
            <SlidersHorizontal size={15} strokeWidth={1.8} />
            通用
          </button>
        </div>

        <div className="settings-body" ref={bodyRef}>
          {tab === 'api' && (
            <>
              <section className="settings-section">
                <div className="section-title">DeepSeek API Key</div>
                <div className="key-status-row">
                  <span className={`key-status ${config.has_api_key ? 'ok' : 'missing'}`}>
                    {config.has_api_key ? `已保存 ${config.api_key_hint}` : '尚未配置 API Key'}
                  </span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => {
                      const url = 'https://platform.deepseek.com/api_keys';
                      if (window.voiceChat?.openExternal) void window.voiceChat.openExternal(url);
                      else window.open(url, '_blank', 'noopener,noreferrer');
                    }}
                  >
                    获取 API Key
                    <ExternalLink size={13} strokeWidth={1.9} />
                  </button>
                </div>
                <div className="input-wrap">
                  <input
                    type={apiKeyVisible ? 'text' : 'password'}
                    value={apiKeyInput}
                    placeholder={config.has_api_key ? '已保存，如需更换请输入新的 Key（留空保持不变）' : 'sk-...'}
                    autoComplete="off"
                    spellCheck={false}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                  />
                  <button
                    type="button"
                    className="input-icon-btn"
                    title={apiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                    aria-label={apiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                    onClick={() => setApiKeyVisible((v) => !v)}
                  >
                    {apiKeyVisible ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                </div>
                <p className="field-hint">Key 仅保存在本机配置文件中；留空保存不会覆盖已经保存的 Key。</p>
                {config.has_api_key && (
                  <div className="key-clear-row">
                    {!confirmClearKey ? (
                      <button type="button" className="link-btn link-danger" onClick={() => setConfirmClearKey(true)}>
                        <Trash2 size={13} strokeWidth={1.8} />
                        清除已保存的 Key
                      </button>
                    ) : (
                      <span className="inline-confirm">
                        <span>确认清除本机保存的 Key？</span>
                        <button type="button" className="btn btn-small btn-danger" disabled={clearingKey} onClick={() => void handleClearKey()}>
                          {clearingKey && <Loader2 size={12} className="spin" />}
                          确认清除
                        </button>
                        <button type="button" className="btn btn-small btn-ghost" disabled={clearingKey} onClick={() => setConfirmClearKey(false)}>
                          取消
                        </button>
                      </span>
                    )}
                  </div>
                )}
              </section>

              <section className="settings-section">
                <div className="section-title">模型预设</div>
                <div className="preset-list">
                  {presets.map((p) => {
                    const active = activePreset?.id === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        className={`preset-card ${active ? 'active' : ''}`}
                        onClick={() => applyPreset(p)}
                      >
                        <span className="preset-radio">{active && <Check size={12} strokeWidth={2.6} />}</span>
                        <span className="preset-main">
                          <span className="preset-top">
                            <span className="preset-label">{p.label}</span>
                            {p.thinking && (
                              <span className="model-option-badge">
                                <Sparkles size={10} strokeWidth={2} />
                                思考
                              </span>
                            )}
                          </span>
                          <span className="preset-desc">{p.desc}</span>
                          <span className="preset-id">{p.model}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
                {!activePreset && <p className="field-hint">当前为自定义模型配置，可在下方手动调整。</p>}
              </section>

              <section className="settings-section">
                <div className="section-title">模型参数</div>
                <div className="field">
                  <label htmlFor="set-model">模型名称</label>
                  <input
                    id="set-model"
                    type="text"
                    value={model}
                    spellCheck={false}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder="deepseek-v4-flash"
                  />
                  <p className="field-hint">官方当前推荐：deepseek-v4-flash（快速）或 deepseek-v4-pro（更强）。</p>
                </div>

                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>深度思考</strong>
                    <span>让模型先推理再回答，速度更慢，适合复杂问题。关闭时像普通聊天一样即时回复。</span>
                  </div>
                  <Switch checked={thinking} onChange={setThinking} label="深度思考" />
                </div>

                {thinking && (
                  <div className="field">
                    <label>思考强度</label>
                    <div className="segmented">
                      {(['high', 'max'] as const).map((level) => (
                        <button
                          key={level}
                          type="button"
                          className={`segment ${reasoningEffort === level ? 'active' : ''}`}
                          onClick={() => setReasoningEffort(level)}
                        >
                          {level === 'high' ? '高 · 推荐' : '最高 · 更深入'}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-temp">回答温度</label>
                    <span className="field-value">{temperature.toFixed(1)}</span>
                  </div>
                  <input
                    id="set-temp"
                    type="range"
                    min={0}
                    max={2}
                    step={0.1}
                    value={temperature}
                    onChange={(e) => setTemperature(Number(e.target.value))}
                  />
                  <div className="range-marks">
                    <span>0 · 更严谨</span>
                    <span>1 · 均衡</span>
                    <span>2 · 更发散</span>
                  </div>
                </div>

                <div className="field">
                  <label htmlFor="set-baseurl">API Base URL</label>
                  <input
                    id="set-baseurl"
                    type="text"
                    value={baseUrl}
                    spellCheck={false}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder="https://api.deepseek.com"
                  />
                  <p className="field-hint">一般无需修改；使用兼容 OpenAI 协议的代理服务时再填写。</p>
                </div>

                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-prompt">系统提示词</label>
                    <button type="button" className="link-btn" onClick={() => setSystemPrompt(defaultSystemPrompt)}>
                      <RefreshCw size={12} strokeWidth={1.9} />
                      恢复默认
                    </button>
                  </div>
                  <textarea
                    id="set-prompt"
                    rows={4}
                    maxLength={4000}
                    value={systemPrompt}
                    onChange={(e) => setSystemPrompt(e.target.value)}
                    placeholder="描述你希望 AI 如何回答…"
                  />
                  <p className="field-hint">{systemPrompt.length} / 4000 字符 · 语音场景下建议要求回答简洁口语化。</p>
                </div>

                <div className="test-row">
                  <button type="button" className="btn btn-ghost" onClick={() => void handleTest()} disabled={testState.status === 'testing'}>
                    {testState.status === 'testing' ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} strokeWidth={1.8} />}
                    测试连接
                  </button>
                  <span className="field-hint">使用当前填写的配置测试，不会自动保存。</span>
                </div>
                {testState.status === 'ok' && (
                  <div className="test-result test-ok">
                    <CheckCircle2 size={15} strokeWidth={1.9} />
                    <span>{testState.message}</span>
                  </div>
                )}
                {testState.status === 'fail' && (
                  <div className="test-result test-fail">
                    <AlertCircle size={15} strokeWidth={1.9} />
                    <span>{testState.message}</span>
                  </div>
                )}
              </section>
            </>
          )}

          {tab === 'voice' && (
            <>
              <section className="settings-section">
                <div className="section-title">本地语音引擎</div>
                <div className="engine-grid">
                  <div className="engine-card">
                    <div className="engine-card-top">
                      <strong>语音识别 · SenseVoice</strong>
                      <span className="engine-badge">离线</span>
                    </div>
                    <span>中文、英文、日语、韩语、粤语，自动添加标点与数字规整。</span>
                  </div>
                  <div className="engine-card">
                    <div className="engine-card-top">
                      <strong>语音合成 · Breeze TTS 2</strong>
                      <span className="engine-badge">离线</span>
                    </div>
                    <span>BreezeBlue 3B 双语模型，支持自然语言音色设计，边生成边流式播放。</span>
                  </div>
                </div>
                {engineErrorList.length > 0 && (
                  <div className="form-error">
                    {engineErrorList.map(([key, value]) => (
                      <div key={key}>
                        {key === 'asr' ? '语音识别' : key === 'tts' ? '语音合成' : key}：{value}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="settings-section">
                <div className="section-title">识别语言</div>
                <div className="setting-row setting-row-plain">
                  <div className="setting-row-text">
                    <strong>语音识别语言</strong>
                    <span>默认自动识别；指定语言可减少中英混杂时的误判。</span>
                  </div>
                  <select className="select" value={asrLanguage} onChange={(e) => setAsrLanguage(e.target.value)} aria-label="语音识别语言">
                    {LANGUAGES.map((code) => (
                      <option key={code} value={code}>
                        {languageLabel(code)}
                      </option>
                    ))}
                  </select>
                </div>
              </section>

              <section className="settings-section">
                <div className="section-title-row">
                  <div className="section-title">朗读音色</div>
                  <span className="section-count">{voices.length} 种预设</span>
                </div>
                <div className="voice-filter-row" role="tablist" aria-label="按性别筛选音色">
                  {(['all', '女声', '男声'] as const).map((f) => {
                    const count = f === 'all' ? voices.length : voices.filter((v) => v.gender === f).length;
                    return (
                      <button
                        key={f}
                        type="button"
                        role="tab"
                        aria-selected={voiceFilter === f}
                        className={`voice-filter-chip ${voiceFilter === f ? 'active' : ''}`}
                        onClick={() => setVoiceFilter(f)}
                      >
                        {f === 'all' ? '全部' : f}
                        <span>{count}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="voice-grid">
                  {visibleVoices.map((v) => {
                    const selected = voiceId === v.id;
                    const isPreviewing = previewingId === v.id;
                    const isLoading = loadingPreviewId === v.id;
                    return (
                      <div
                        key={v.id}
                        role="radio"
                        aria-checked={selected}
                        tabIndex={0}
                        className={`voice-card ${selected ? 'active' : ''}`}
                        onClick={() => setVoiceId(v.id)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            setVoiceId(v.id);
                          }
                        }}
                      >
                        <div className="voice-card-top">
                          <span className="voice-radio">{selected && <Check size={11} strokeWidth={2.8} />}</span>
                          <span className="voice-name">{v.name}</span>
                          <span className="voice-gender">{v.gender}</span>
                          <button
                            type="button"
                            className={`voice-preview-btn ${isPreviewing ? 'active' : ''}`}
                            title={isPreviewing ? '停止试听' : '按当前语速与声音风格试听这个音色'}
                            onClick={(e) => {
                              e.stopPropagation();
                              void handlePreview(v.id, v.preview, v.id, v.instruction, voiceStyle);
                            }}
                          >
                            {isLoading ? (
                              <Loader2 size={12} className="spin" />
                            ) : isPreviewing ? (
                              <Square size={10} fill="currentColor" strokeWidth={0} />
                            ) : (
                              <Play size={12} fill="currentColor" strokeWidth={0} />
                            )}
                            {isLoading ? '合成中' : isPreviewing ? '停止' : '试听'}
                          </button>
                        </div>
                        <div className="voice-card-meta">
                          <span className="voice-desc">{v.desc}</span>
                          {v.tags && v.tags.length > 0 ? (
                            <span className="voice-tags">
                              {v.tags.slice(0, 3).map((t) => (
                                <span className="voice-tag" key={t}>
                                  {t}
                                </span>
                              ))}
                            </span>
                          ) : null}
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="style-block">
                  <div className="field-label-row">
                    <label>声音风格</label>
                    <span className="field-value">{selectedStyle?.name}</span>
                  </div>
                  <div className="style-chips" role="radiogroup" aria-label="声音风格">
                    {styles.map((s) => (
                      <button
                        key={s.id}
                        type="button"
                        role="radio"
                        aria-checked={voiceStyle === s.id}
                        className={`style-chip ${voiceStyle === s.id ? 'active' : ''}`}
                        title={s.desc}
                        onClick={() => {
                          stopPreview();
                          setVoiceStyle(s.id);
                        }}
                      >
                        {s.name}
                      </button>
                    ))}
                  </div>
                  <p className="field-hint">
                    {selectedStyle?.desc || '保持音色原本的语气'} · 可叠加在任意预设或自定义音色上，试听与保存后生效。
                  </p>
                </div>

                <div className="field voice-custom-field">
                  <div className="field-label-row">
                    <label htmlFor="set-voice-instruction">自定义音色描述（可选）</label>
                    <button
                      type="button"
                      className="link-btn"
                      onClick={handlePreviewCustom}
                      title="用当前选中的预设试听文字，按上方描述合成一段声音"
                    >
                      {loadingPreviewId === CUSTOM_PREVIEW_ID ? (
                        <Loader2 size={12} className="spin" />
                      ) : previewingId === CUSTOM_PREVIEW_ID ? (
                        <Square size={10} fill="currentColor" strokeWidth={0} />
                      ) : (
                        <Play size={12} fill="currentColor" strokeWidth={0} />
                      )}
                      {loadingPreviewId === CUSTOM_PREVIEW_ID
                        ? '合成中'
                        : previewingId === CUSTOM_PREVIEW_ID
                          ? '停止试听'
                          : '试听自定义音色'}
                    </button>
                  </div>
                  <textarea
                    id="set-voice-instruction"
                    rows={3}
                    maxLength={600}
                    value={voiceInstruction}
                    onChange={(e) => setVoiceInstruction(e.target.value)}
                    placeholder="例如：一位成熟知性的女性，声音低沉有磁性，语速从容，语气温柔而笃定。"
                  />
                  <p className="field-hint">
                    {voiceInstruction.length} / 600 字符 · 用自然语言描述想要的声音（音色、年龄、语气、语速、情绪等）。
                    {voiceInstruction.trim()
                      ? ' 保存后将覆盖上方预设音色，留空即可恢复预设。'
                      : ' 留空时使用上方所选预设音色。'}
                  </p>
                </div>
              </section>

              <section className="settings-section">
                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-speed">朗读语速（播放倍速）</label>
                    <span className="field-value">{voiceSpeed.toFixed(2)}x</span>
                  </div>
                  <input
                    id="set-speed"
                    type="range"
                    min={0.6}
                    max={1.8}
                    step={0.05}
                    value={voiceSpeed}
                    onChange={(e) => setVoiceSpeed(Number(e.target.value))}
                  />
                  <div className="range-marks">
                    <span>0.6x · 慢</span>
                    <span>1.0x · 正常</span>
                    <span>1.8x · 快</span>
                  </div>
                  <div className="speed-presets" aria-label="语速快捷预设">
                    {[
                      { v: 0.85, label: '0.85x 舒缓' },
                      { v: 1.0, label: '1.0x 自然' },
                      { v: 1.15, label: '1.15x 轻快' },
                      { v: 1.3, label: '1.3x 快速' },
                      { v: 1.5, label: '1.5x 极速' },
                    ].map((p) => (
                      <button
                        key={p.v}
                        type="button"
                        className={`speed-chip ${Math.abs(voiceSpeed - p.v) < 0.026 ? 'active' : ''}`}
                        onClick={() => setVoiceSpeed(p.v)}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>随时语音打断（免点击）</strong>
                    <span>通话中助手思考或说话时，直接开口说话即可打断并继续提问；关闭后仍可点击光球或「打断」。</span>
                  </div>
                  <Switch checked={callBargeIn} onChange={setCallBargeIn} label="随时语音打断" />
                </div>
                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>自动朗读回复</strong>
                    <span>回复生成完成后，自动用本地语音朗读；也可以在单条回复下方手动点击「朗读」。</span>
                  </div>
                  <Switch checked={autoSpeak} onChange={setAutoSpeak} label="自动朗读回复" />
                </div>
                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>识别后自动发送</strong>
                    <span>关闭后，语音识别出的文字会先填入输入框，方便确认或修改后再发送。</span>
                  </div>
                  <Switch checked={autoSend} onChange={setAutoSend} label="识别后自动发送" />
                </div>
                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>说完自动结束录音</strong>
                    <span>检测到你停顿约 1.5 秒后自动完成录音；关闭后需手动点击完成按钮。</span>
                  </div>
                  <Switch checked={autoStop} onChange={setAutoStop} label="说完自动结束录音" />
                </div>
              </section>
            </>
          )}

          {tab === 'general' && (
            <>
              <section className="settings-section">
                <div className="section-title">外观</div>
                <div className="setting-row setting-row-plain">
                  <div className="setting-row-text">
                    <strong>主题</strong>
                    <span>黑白极简风格，默认使用浅色主题。</span>
                  </div>
                  <div className="segmented segmented-compact">
                    <button type="button" className={`segment ${theme === 'light' ? 'active' : ''}`} onClick={() => onThemeChange('light')}>
                      <Sun size={14} strokeWidth={1.8} />
                      浅色
                    </button>
                    <button type="button" className={`segment ${theme === 'dark' ? 'active' : ''}`} onClick={() => onThemeChange('dark')}>
                      <Moon size={14} strokeWidth={1.8} />
                      深色
                    </button>
                  </div>
                </div>
              </section>

              <section className="settings-section">
                <div className="section-title">数据与日志</div>
                <div className="data-actions">
                  <button type="button" className="btn btn-ghost" onClick={onOpenDataDir}>
                    <FolderOpen size={15} strokeWidth={1.8} />
                    打开数据目录
                  </button>
                  <button type="button" className="btn btn-ghost" onClick={onOpenLog}>
                    <FileText size={15} strokeWidth={1.8} />
                    查看运行日志
                  </button>
                </div>
                <p className="field-hint">
                  对话历史与主题保存在本机应用数据中；API Key 与语音设置保存在数据目录的 config.json 中。
                </p>
                <div className="danger-row">
                  {!confirmClearHistory ? (
                    <button type="button" className="btn btn-ghost btn-danger-text" onClick={() => setConfirmClearHistory(true)}>
                      <Trash2 size={15} strokeWidth={1.8} />
                      清除全部历史会话
                    </button>
                  ) : (
                    <span className="inline-confirm">
                      <span>将永久删除本机所有对话历史，且无法恢复。</span>
                      <button
                        type="button"
                        className="btn btn-small btn-danger"
                        onClick={() => {
                          setConfirmClearHistory(false);
                          onClearHistory();
                        }}
                      >
                        确认清除
                      </button>
                      <button type="button" className="btn btn-small btn-ghost" onClick={() => setConfirmClearHistory(false)}>
                        取消
                      </button>
                    </span>
                  )}
                </div>
              </section>

              <section className="settings-section">
                <div className="section-title">关于</div>
                <div className="about-box">
                  <div className="about-head">
                    <Logo size={36} />
                    <div>
                      <strong>语聊</strong>
                      <span>版本 {appVersion || '1.0.0'}</span>
                    </div>
                  </div>
                  <p>
                    一款简约黑白风格的语音聊天桌面应用：对接 DeepSeek 进行流式对话，语音识别（SenseVoice）与语音合成（Breeze TTS 2）模型随安装包内置，完全在本机离线运行。
                  </p>
                  <p className="about-note">
                    对话功能需要联网并消耗你自己的 DeepSeek API 额度；打开设置或日志目录仅影响本机文件。
                  </p>
                  <div className="about-links">
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => {
                        const url = 'https://api-docs.deepseek.com/zh-cn';
                        if (window.voiceChat?.openExternal) void window.voiceChat.openExternal(url);
                        else window.open(url, '_blank', 'noopener,noreferrer');
                      }}
                    >
                      DeepSeek 官方文档
                      <ExternalLink size={13} strokeWidth={1.9} />
                    </button>
                    <span className="about-env">{backendInfo?.isPackaged ? '安装版' : '开发版'}</span>
                  </div>
                </div>
              </section>
            </>
          )}
        </div>

        <div className="settings-foot">
          <div className="settings-foot-msg">
            {formError ? (
              <span className="form-error form-error-inline">
                <AlertCircle size={14} strokeWidth={1.9} />
                {formError}
              </span>
            ) : (
              <span className="field-hint">修改后点击「保存设置」生效。</span>
            )}
          </div>
          <div className="settings-foot-actions">
            <button type="button" className="btn btn-ghost" onClick={handleClose} disabled={saving}>
              关闭
            </button>
            <button type="button" className="btn btn-primary" onClick={() => void handleSave()} disabled={saving}>
              {saving && <Loader2 size={15} className="spin" />}
              保存设置
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}