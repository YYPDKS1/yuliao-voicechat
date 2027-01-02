import { type ChangeEvent, useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Brain,
  Check,
  CheckCircle2,
  Cloud,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  Gauge,
  Image as ImageIcon,
  KeyRound,
  Laptop,
  Loader2,
  Moon,
  Pencil,
  Pin,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Sun,
  Trash2,
  Upload,
  UserRound,
  Volume2,
  Wallet,
  X,
  Zap,
} from 'lucide-react';
import type {
  AgentEngine,
  AppearancePalette,
  AppearanceSettings,
  ApiProtocol,
  ApiProvider,
  BackendConfig,
  BackendInfo,
  BalanceResponse,
  ConfigResponse,
  FetchedModel,
  GlassMode,
  LocalModelsStatus,
  MemoryItem,
  MemoryLimits,
  MemoryStats,
  ModelPreset,
  Persona,
  PersonaLimits,
  PersonaPayload,
  PersonaStats,
  SystemVoice,
  TerminalShell,
  Theme,
  UiStyle,
  VoiceOption,
  VoiceStyle,
} from '../types';
import { backend } from '../lib/backend';
import { decodeReferenceAudioFile, getAudioContext, type DecodedReferenceAudio } from '../lib/audio';
import { findPreset, formatDuration, languageLabel } from '../lib/format';
import {
  ACCENT_PRESETS,
  DEFAULT_APPEARANCE,
  GLASS_PRESETS,
  PALETTE_PRESETS,
  UI_STYLE_PRESETS,
  appearanceFromConfig,
  imageFileToAppearanceDataUrl,
} from '../lib/appearance';
import { Logo } from './Logo';
import { AgentTerminalSettings } from './AgentTerminalSettings';
import { LocalModelsCard } from './LocalModelsCard';

export type SettingsTab = 'api' | 'persona' | 'voice' | 'agent' | 'general';

interface SettingsModalProps {
  open: boolean;
  initialTab: SettingsTab;
  config: BackendConfig;
  personas: Persona[];
  personaLimits?: PersonaLimits;
  personaStats?: PersonaStats;
  memories: MemoryItem[];
  memoryStats?: MemoryStats;
  memoryCategories: string[];
  memoryLimits?: MemoryLimits;
  voices: VoiceOption[];
  customVoices: VoiceOption[];
  voiceStyles: VoiceStyle[];
  presets: ModelPreset[];
  apiProviders: ApiProvider[];
  defaultSystemPrompt: string;
  backendInfo: BackendInfo | null;
  appVersion: string;
  engineErrors: Record<string, string>;
  theme: Theme;
  onThemeChange: (theme: Theme) => void;
  onClose: () => void;
  onSaved: (resp: ConfigResponse) => void;
  onAppearancePreview?: (settings: AppearanceSettings | null) => void;
  onClearHistory: () => void;
  onOpenDataDir: () => void;
  onOpenLog: () => void;
  onShowToast: (message: string, tone?: 'default' | 'error') => void;
}

const LANGUAGES = ['auto', 'zh', 'en', 'ja', 'ko', 'yue'];
const MAX_CUSTOM_VOICES = 50;
const CUSTOM_NAME_MAX = 24;
const CUSTOM_REF_TEXT_MAX = 500;

const DEFAULT_PERSONA_LIMITS: PersonaLimits = {
  max_custom: 50,
  max_name_chars: 24,
  max_tagline_chars: 40,
  max_desc_chars: 120,
  max_prompt_chars: 2000,
  max_style_chars: 300,
  max_boundaries_chars: 300,
  max_greeting_chars: 200,
};
const DEFAULT_MEMORY_LIMITS: MemoryLimits = { max_items: 200, max_chars: 300 };

interface PersonaFormState {
  name: string;
  tagline: string;
  description: string;
  system_prompt: string;
  speaking_style: string;
  boundaries: string;
  greeting: string;
}

const EMPTY_PERSONA_FORM: PersonaFormState = {
  name: '',
  tagline: '',
  description: '',
  system_prompt: '',
  speaking_style: '',
  boundaries: '',
  greeting: '',
};

function memorySourceLabel(source: string): string {
  if (source === 'auto') return '自动提炼';
  if (source === 'explicit') return '对话记住';
  if (source === 'manual') return '手动添加';
  return source || '手动添加';
}

function formatMoney(value: number | null | undefined, currency = 'CNY'): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—';
  const cur = (currency || 'CNY').toUpperCase();
  const symbol = cur === 'CNY' ? '¥' : cur === 'USD' ? '$' : cur === 'EUR' ? '€' : cur === 'GBP' ? '£' : `${cur} `;
  const abs = Math.abs(value);
  return `${value < 0 ? '-' : ''}${symbol}${abs >= 1000 ? abs.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',') : abs.toFixed(2)}`;
}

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
    personas,
    personaLimits,
    personaStats,
    memories,
    memoryStats,
    memoryCategories,
    memoryLimits,
    voices,
    customVoices,
    voiceStyles,
    presets,
    apiProviders,
    defaultSystemPrompt,
    backendInfo,
    appVersion,
    engineErrors,
    theme,
    onThemeChange,
    onClose,
    onSaved,
    onAppearancePreview,
    onClearHistory,
    onOpenDataDir,
    onOpenLog,
    onShowToast,
  } = props;

  const personaList = personas || [];
  const memoryList = memories || [];
  const memoryCategoryList = memoryCategories && memoryCategories.length > 0 ? memoryCategories : ['用户画像', '偏好', '重要事项', '关系', '习惯', '其他'];
  const plimits = personaLimits || DEFAULT_PERSONA_LIMITS;
  const mlimits = memoryLimits || DEFAULT_MEMORY_LIMITS;

  const [tab, setTab] = useState<SettingsTab>(initialTab);
  const [tabMotion, setTabMotion] = useState<'none' | 'forward' | 'back'>('none');

  // ---- appearance draft (2.7.0): live-previewed, persisted on save
  const initialAppearance = appearanceFromConfig(config);
  const [appBgImage, setAppBgImage] = useState(initialAppearance.appearance_bg_image);
  const [appBgBlur, setAppBgBlur] = useState(initialAppearance.appearance_bg_blur);
  const [appBgDim, setAppBgDim] = useState(initialAppearance.appearance_bg_dim);
  const [appGlassMode, setAppGlassMode] = useState<GlassMode>(initialAppearance.appearance_glass_mode);
  const [appGlassStrength, setAppGlassStrength] = useState(initialAppearance.appearance_glass_strength);
  const [appAccent, setAppAccent] = useState(initialAppearance.appearance_accent);
  const [appPalette, setAppPalette] = useState<AppearancePalette>(initialAppearance.appearance_palette);
  const [appTone, setAppTone] = useState(initialAppearance.appearance_tone);
  const [appUiStyle, setAppUiStyle] = useState<UiStyle>(initialAppearance.appearance_ui_style);
  const [appearanceBusy, setAppearanceBusy] = useState(false);
  const [appearanceError, setAppearanceError] = useState<string | null>(null);
  const bgFileInputRef = useRef<HTMLInputElement | null>(null);

  // ---- API / model draft
  const [provider, setProvider] = useState(config.provider || 'deepseek');
  const [protocol, setProtocol] = useState<ApiProtocol>(config.protocol || 'openai');
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [apiKeyVisible, setApiKeyVisible] = useState(false);
  const [baseUrl, setBaseUrl] = useState(config.base_url);
  const [model, setModel] = useState(config.model);
  const [fetchedModels, setFetchedModels] = useState<FetchedModel[]>([]);
  const [modelsState, setModelsState] = useState<{ status: 'idle' | 'loading' | 'ok' | 'warn' | 'fail'; message?: string }>({
    status: 'idle',
  });
  const [thinking, setThinking] = useState(config.thinking);
  const [webSearchEnabled, setWebSearchEnabled] = useState(config.web_search_enabled ?? true);
  const [reasoningEffort, setReasoningEffort] = useState<'high' | 'max'>(config.reasoning_effort);
  const [temperature, setTemperature] = useState(config.temperature);
  const [systemPrompt, setSystemPrompt] = useState(config.system_prompt);

  // ---- voice draft
  const [voiceId, setVoiceId] = useState(config.voice_id);
  const [voiceSpeed, setVoiceSpeed] = useState(config.voice_speed);
  const [voiceInstruction, setVoiceInstruction] = useState(config.voice_instruction || '');
  const [voiceStyle, setVoiceStyle] = useState(config.voice_style || 'natural');
  const [ttsInputChars, setTtsInputChars] = useState(config.tts_input_chars ?? 300);
  const [ttsModelQuality, setTtsModelQuality] = useState<'q8_0' | 'f16'>(config.tts_model_quality || 'q8_0');
  const [voiceFilter, setVoiceFilter] = useState<'all' | '女声' | '男声'>('all');
  const [customName, setCustomName] = useState('');
  const [customRefText, setCustomRefText] = useState('');
  const [refAudio, setRefAudio] = useState<DecodedReferenceAudio | null>(null);
  const [decodingCustom, setDecodingCustom] = useState(false);
  const [creatingCustom, setCreatingCustom] = useState(false);
  const [customVoiceError, setCustomVoiceError] = useState<string | null>(null);
  const [confirmDeleteCustomId, setConfirmDeleteCustomId] = useState<string | null>(null);
  const [deletingCustomId, setDeletingCustomId] = useState<string | null>(null);
  const customFileInputRef = useRef<HTMLInputElement | null>(null);
  const [callBargeIn, setCallBargeIn] = useState(config.call_barge_in ?? true);
  const [asrLanguage, setAsrLanguage] = useState(config.asr_language);
  const [autoSpeak, setAutoSpeak] = useState(config.auto_speak);
  const [autoSend, setAutoSend] = useState(config.auto_send);
  const [autoStop, setAutoStop] = useState(config.auto_stop);

  // ---- external agent & terminal draft (2.8.0)
  const [agentEngine, setAgentEngine] = useState<AgentEngine>(config.agent_engine || '');
  const [agentWorkspace, setAgentWorkspace] = useState(config.agent_workspace || '');
  const [agentCommandCustom, setAgentCommandCustom] = useState(config.agent_command_custom || '');
  const [agentTimeoutSec, setAgentTimeoutSec] = useState(config.agent_timeout_sec ?? 600);
  const [terminalShell, setTerminalShell] = useState<TerminalShell>(config.terminal_shell || 'powershell');
  const [terminalCwd, setTerminalCwd] = useState(config.terminal_cwd || '');
  const [terminalAiEnabled, setTerminalAiEnabled] = useState(config.terminal_ai_enabled ?? true);
  const [terminalTimeoutSec, setTerminalTimeoutSec] = useState(config.terminal_timeout_sec ?? 120);

  // ---- speech routing draft (2.6.0)
  const [ttsEngine, setTtsEngine] = useState<'breeze' | 'system' | 'api'>(config.tts_engine || 'breeze');
  const [ttsSystemVoice, setTtsSystemVoice] = useState(config.tts_system_voice || '');
  const [ttsApiBaseUrl, setTtsApiBaseUrl] = useState(config.tts_api_base_url || '');
  const [ttsApiKeyInput, setTtsApiKeyInput] = useState('');
  const [ttsApiKeyVisible, setTtsApiKeyVisible] = useState(false);
  const [ttsApiModel, setTtsApiModel] = useState(config.tts_api_model || 'tts-1');
  const [ttsApiVoice, setTtsApiVoice] = useState(config.tts_api_voice || 'alloy');
  const [ttsApiFormat, setTtsApiFormat] = useState<'wav' | 'mp3'>(config.tts_api_format || 'wav');
  const [clearTtsKey, setClearTtsKey] = useState(false);
  const [sttEngine, setSttEngine] = useState<'local' | 'api'>(config.stt_engine || 'local');
  const [sttApiBaseUrl, setSttApiBaseUrl] = useState(config.stt_api_base_url || '');
  const [sttApiKeyInput, setSttApiKeyInput] = useState('');
  const [sttApiKeyVisible, setSttApiKeyVisible] = useState(false);
  const [sttApiModel, setSttApiModel] = useState(config.stt_api_model || 'whisper-1');
  const [clearSttKey, setClearSttKey] = useState(false);
  const [systemVoices, setSystemVoices] = useState<SystemVoice[]>([]);
  const [systemVoicesState, setSystemVoicesState] = useState<{ loading: boolean; message?: string }>({ loading: false });
  const [ttsApiTest, setTtsApiTest] = useState<{ status: 'idle' | 'testing' | 'ok' | 'fail'; message?: string }>({ status: 'idle' });
  const [sttApiTest, setSttApiTest] = useState<{ status: 'idle' | 'testing' | 'ok' | 'fail'; message?: string }>({ status: 'idle' });
  const [localModelsStatus, setLocalModelsStatus] = useState<LocalModelsStatus | null>(null);

  // ---- API balance
  const [balanceState, setBalanceState] = useState<{
    status: 'idle' | 'loading' | 'ok' | 'fail';
    data?: BalanceResponse;
    message?: string;
  }>({ status: 'idle' });

  // ---- persona & memory draft
  const [personaId, setPersonaId] = useState(config.persona_id || 'builtin_default');
  const [memoryEnabled, setMemoryEnabled] = useState(config.memory_enabled ?? true);
  const [memoryAutoCapture, setMemoryAutoCapture] = useState(config.memory_auto_capture ?? true);
  const [personaFormMode, setPersonaFormMode] = useState<'closed' | 'create' | 'edit'>('closed');
  const [editingPersonaId, setEditingPersonaId] = useState<string | null>(null);
  const [personaForm, setPersonaForm] = useState<PersonaFormState>({ ...EMPTY_PERSONA_FORM });
  const [personaError, setPersonaError] = useState<string | null>(null);
  const [savingPersona, setSavingPersona] = useState(false);
  const [confirmDeletePersonaId, setConfirmDeletePersonaId] = useState<string | null>(null);
  const [deletingPersonaId, setDeletingPersonaId] = useState<string | null>(null);
  const [memoryInput, setMemoryInput] = useState('');
  const [memoryInputCategory, setMemoryInputCategory] = useState('其他');
  const [memoryInputPinned, setMemoryInputPinned] = useState(false);
  const [memorySearch, setMemorySearch] = useState('');
  const [memoryError, setMemoryError] = useState<string | null>(null);
  const [addingMemory, setAddingMemory] = useState(false);
  const [editingMemoryId, setEditingMemoryId] = useState<string | null>(null);
  const [editMemoryContent, setEditMemoryContent] = useState('');
  const [editMemoryCategory, setEditMemoryCategory] = useState('其他');
  const [editMemoryPinned, setEditMemoryPinned] = useState(false);
  const [busyMemoryId, setBusyMemoryId] = useState<string | null>(null);
  const [confirmDeleteMemoryId, setConfirmDeleteMemoryId] = useState<string | null>(null);
  const [confirmClearMemories, setConfirmClearMemories] = useState(false);
  const [clearingMemories, setClearingMemories] = useState(false);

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

  // Appearance draft: push live preview to the app while settings are open,
  // and restore the saved appearance as soon as the modal is dismissed.
  useEffect(() => {
    onAppearancePreview?.({
      appearance_bg_image: appBgImage,
      appearance_bg_blur: appBgBlur,
      appearance_bg_dim: appBgDim,
      appearance_glass_mode: appGlassMode,
      appearance_glass_strength: appGlassStrength,
      appearance_accent: appAccent,
      appearance_palette: appPalette,
      appearance_tone: appTone,
      appearance_ui_style: appUiStyle,
    });
  }, [
    onAppearancePreview,
    appBgImage,
    appBgBlur,
    appBgDim,
    appGlassMode,
    appGlassStrength,
    appAccent,
    appPalette,
    appTone,
    appUiStyle,
  ]);

  useEffect(() => {
    return () => {
      onAppearancePreview?.(null);
    };
  }, [onAppearancePreview]);

  const handleBgFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.currentTarget.value = '';
    if (!file) return;
    setAppearanceBusy(true);
    setAppearanceError(null);
    try {
      const dataUrl = await imageFileToAppearanceDataUrl(file);
      setAppBgImage(dataUrl);
      onShowToast('背景图片已载入，正在实时预览；点击「保存设置」生效');
    } catch (err) {
      const msg = (err as Error)?.message || '背景图片处理失败，请换一张图片重试。';
      setAppearanceError(msg);
      onShowToast(msg, 'error');
    } finally {
      setAppearanceBusy(false);
    }
  };

  const resetAppearanceDraft = () => {
    setAppBgImage(DEFAULT_APPEARANCE.appearance_bg_image);
    setAppBgBlur(DEFAULT_APPEARANCE.appearance_bg_blur);
    setAppBgDim(DEFAULT_APPEARANCE.appearance_bg_dim);
    setAppGlassMode(DEFAULT_APPEARANCE.appearance_glass_mode);
    setAppGlassStrength(DEFAULT_APPEARANCE.appearance_glass_strength);
    setAppAccent(DEFAULT_APPEARANCE.appearance_accent);
    setAppPalette(DEFAULT_APPEARANCE.appearance_palette);
    setAppTone(DEFAULT_APPEARANCE.appearance_tone);
    setAppUiStyle(DEFAULT_APPEARANCE.appearance_ui_style);
    setAppearanceError(null);
    onShowToast('已恢复默认外观预览，点击「保存设置」生效');
  };

  // Reset the draft whenever the modal opens.
  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setProvider(config.provider || 'deepseek');
    setProtocol(config.protocol || 'openai');
    setApiKeyInput('');
    setApiKeyVisible(false);
    setBaseUrl(config.base_url);
    setModel(config.model);
    setFetchedModels([]);
    setModelsState({ status: 'idle' });
    setThinking(config.thinking);
    setWebSearchEnabled(config.web_search_enabled ?? true);
    setReasoningEffort(config.reasoning_effort);
    setTemperature(config.temperature);
    setSystemPrompt(config.system_prompt);
    setVoiceId(config.voice_id);
    setVoiceSpeed(config.voice_speed);
    setVoiceInstruction(config.voice_instruction || '');
    setVoiceStyle(config.voice_style || 'natural');
    setTtsInputChars(config.tts_input_chars ?? 300);
    setTtsModelQuality(config.tts_model_quality || 'q8_0');
    setVoiceFilter('all');
    setCustomName('');
    setCustomRefText('');
    setRefAudio(null);
    setDecodingCustom(false);
    setCreatingCustom(false);
    setCustomVoiceError(null);
    setConfirmDeleteCustomId(null);
    setDeletingCustomId(null);
    if (customFileInputRef.current) customFileInputRef.current.value = '';
    setCallBargeIn(config.call_barge_in ?? true);
    setAsrLanguage(config.asr_language);
    setAutoSpeak(config.auto_speak);
    setAutoSend(config.auto_send);
    setAutoStop(config.auto_stop);
    setAgentEngine(config.agent_engine || '');
    setAgentWorkspace(config.agent_workspace || '');
    setAgentCommandCustom(config.agent_command_custom || '');
    setAgentTimeoutSec(config.agent_timeout_sec ?? 600);
    setTerminalShell(config.terminal_shell || 'powershell');
    setTerminalCwd(config.terminal_cwd || '');
    setTerminalAiEnabled(config.terminal_ai_enabled ?? true);
    setTerminalTimeoutSec(config.terminal_timeout_sec ?? 120);
    setTtsEngine(config.tts_engine || 'breeze');
    setTtsSystemVoice(config.tts_system_voice || '');
    setTtsApiBaseUrl(config.tts_api_base_url || '');
    setTtsApiKeyInput('');
    setTtsApiKeyVisible(false);
    setTtsApiModel(config.tts_api_model || 'tts-1');
    setTtsApiVoice(config.tts_api_voice || 'alloy');
    setTtsApiFormat(config.tts_api_format || 'wav');
    setClearTtsKey(false);
    setSttEngine(config.stt_engine || 'local');
    setSttApiBaseUrl(config.stt_api_base_url || '');
    setSttApiKeyInput('');
    setSttApiKeyVisible(false);
    setSttApiModel(config.stt_api_model || 'whisper-1');
    setClearSttKey(false);
    setSystemVoices([]);
    setSystemVoicesState({ loading: false });
    setTtsApiTest({ status: 'idle' });
    setSttApiTest({ status: 'idle' });
    setBalanceState({ status: 'idle' });
    setPersonaId(config.persona_id || 'builtin_default');
    setMemoryEnabled(config.memory_enabled ?? true);
    setMemoryAutoCapture(config.memory_auto_capture ?? true);
    setPersonaFormMode('closed');
    setEditingPersonaId(null);
    setPersonaForm({ ...EMPTY_PERSONA_FORM });
    setPersonaError(null);
    setSavingPersona(false);
    setConfirmDeletePersonaId(null);
    setDeletingPersonaId(null);
    setMemoryInput('');
    setMemoryInputCategory('其他');
    setMemoryInputPinned(false);
    setMemorySearch('');
    setMemoryError(null);
    setAddingMemory(false);
    setEditingMemoryId(null);
    setConfirmDeleteMemoryId(null);
    setConfirmClearMemories(false);
    setClearingMemories(false);
    setBusyMemoryId(null);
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

  // Auto-query saved balance once when the API tab opens (if a key is saved).
  useEffect(() => {
    if (!open || tab !== 'api' || !config.has_api_key) return;
    let cancelled = false;
    setBalanceState({ status: 'loading' });
    backend
      .getBalance()
      .then((res) => {
        if (cancelled) return;
        setBalanceState({
          status: res.ok ? 'ok' : 'fail',
          data: res,
          message: res.message || (res.ok ? '余额已更新' : '查询余额失败'),
        });
      })
      .catch((e) => {
        if (cancelled) return;
        setBalanceState({ status: 'fail', message: (e as Error)?.message || '查询余额失败，请稍后重试。' });
      });
    return () => {
      cancelled = true;
    };
  }, [open, tab, config.has_api_key]);

  // Load installed Windows voices lazily when lightweight TTS is selected.
  useEffect(() => {
    if (!open || tab !== 'voice' || ttsEngine !== 'system') return;
    if (systemVoices.length > 0) return;
    let cancelled = false;
    setSystemVoicesState({ loading: true });
    backend
      .systemVoices()
      .then((res) => {
        if (cancelled) return;
        setSystemVoices(Array.isArray(res.voices) ? res.voices : []);
        setSystemVoicesState({ loading: false, message: res.ok ? res.message : res.message || '读取系统语音失败' });
      })
      .catch((e) => {
        if (cancelled) return;
        setSystemVoicesState({ loading: false, message: (e as Error)?.message || '读取系统语音失败' });
      });
    return () => {
      cancelled = true;
    };
  }, [open, tab, ttsEngine, systemVoices.length]);

  if (!open) return null;

  const activePreset = findPreset({ model, thinking, reasoning_effort: reasoningEffort }, presets);
  const styles: VoiceStyle[] = voiceStyles && voiceStyles.length > 0 ? voiceStyles : [{ id: 'natural', name: '自然', desc: '保持音色原本的语气' }];
  const selectedStyle = styles.find((s) => s.id === voiceStyle) || styles[0];
  const visibleVoices = voiceFilter === 'all' ? voices : voices.filter((v) => v.gender === voiceFilter);
  const customVoiceList = customVoices || [];
  const isCustomSelected = customVoiceList.some((v) => v.id === voiceId);
  const selectedCustomVoice = customVoiceList.find((v) => v.id === voiceId) || null;

  const fallbackProvider: ApiProvider = {
    id: config.provider || 'deepseek',
    name: config.provider === 'custom' ? '自定义 API' : 'API 服务',
    group: '',
    protocol: config.protocol || 'openai',
    base_url: config.base_url,
    api_key_url: '',
    key_required: config.provider !== 'custom',
    key_placeholder: 'sk-...',
    desc: '',
    default_models: [],
  };
  const providerList = apiProviders && apiProviders.length > 0 ? apiProviders : [fallbackProvider];
  const currentProvider = providerList.find((p) => p.id === provider) || providerList.find((p) => p.id === 'custom') || providerList[0];
  const isCustomProvider = provider === 'custom' || currentProvider.id === 'custom';
  const effectiveProtocol: ApiProtocol = isCustomProvider ? protocol : currentProvider.protocol || 'openai';
  const requiresKey = currentProvider.key_required !== false;
  const draftWebSearchSupported =
    provider === 'deepseek' && effectiveProtocol === 'openai' && model.trim().toLowerCase() === 'deepseek-flash';
  const normalizeUrl = (value: string) => value.trim().replace(/\/+$/, '');
  const endpointChanged =
    provider !== (config.provider || 'deepseek') ||
    normalizeUrl(baseUrl) !== normalizeUrl(config.base_url) ||
    effectiveProtocol !== (config.protocol || 'openai');
  const savedKeyUsable = config.has_api_key && !endpointChanged;

  const providerGroups: Array<{ group: string; items: ApiProvider[] }> = [];
  for (const p of providerList) {
    const groupName = p.group || '其他';
    const existing = providerGroups.find((g) => g.group === groupName);
    if (existing) existing.items.push(p);
    else providerGroups.push({ group: groupName, items: [p] });
  }
  const suggestionModels: FetchedModel[] =
    fetchedModels.length > 0 ? fetchedModels : (currentProvider.default_models || []).map((id) => ({ id, name: id }));

  const buildDraftPayload = (): Record<string, unknown> => {
    const payload: Record<string, unknown> = {
      provider,
      protocol: effectiveProtocol,
      base_url: baseUrl.trim(),
      model: model.trim(),
      thinking,
      reasoning_effort: reasoningEffort,
      temperature,
      voice_id: voiceId,
      voice_speed: voiceSpeed,
      voice_instruction: voiceInstruction.trim(),
      voice_style: voiceStyle,
      asr_language: asrLanguage,
      tts_engine: ttsEngine,
      tts_system_voice: ttsSystemVoice.trim(),
      tts_api_base_url: ttsApiBaseUrl.trim(),
      tts_api_model: ttsApiModel.trim(),
      tts_api_voice: ttsApiVoice.trim(),
      tts_api_format: ttsApiFormat,
      tts_input_chars: Math.round(ttsInputChars),
      tts_model_quality: ttsModelQuality,
      stt_engine: sttEngine,
      stt_api_base_url: sttApiBaseUrl.trim(),
      stt_api_model: sttApiModel.trim(),
    };
    if (apiKeyInput.trim()) payload.api_key = apiKeyInput.trim();
    if (ttsApiKeyInput.trim()) payload.tts_api_key = ttsApiKeyInput.trim();
    if (sttApiKeyInput.trim()) payload.stt_api_key = sttApiKeyInput.trim();
    return payload;
  };

  const resetProviderDerivedState = () => {
    setFetchedModels([]);
    setModelsState({ status: 'idle' });
    setTestState({ status: 'idle' });
    setFormError(null);
  };

  const handleProviderChange = (nextId: string) => {
    const next = providerList.find((p) => p.id === nextId);
    setProvider(nextId);
    setProtocol(next?.protocol || 'openai');
    setBaseUrl(next?.base_url || '');
    if (next && next.id !== 'custom') {
      setModel((next.default_models && next.default_models[0]) || '');
    }
    setApiKeyInput('');
    setApiKeyVisible(false);
    setConfirmClearKey(false);
    resetProviderDerivedState();
  };

  const handleProtocolChange = (next: ApiProtocol) => {
    setProtocol(next);
    resetProviderDerivedState();
  };

  const applyPreset = (p: ModelPreset) => {
    setModel(p.model);
    setThinking(p.thinking);
    setReasoningEffort(p.reasoning_effort);
    setFormError(null);
    setTestState({ status: 'idle' });
  };

  const validate = (): string | null => {
    if (!baseUrl.trim()) return 'API Base URL 不能为空。';
    if (!/^https?:\/\//i.test(baseUrl.trim())) return 'Base URL 需要以 http:// 或 https:// 开头。';
    if (!model.trim()) return '模型名称不能为空，请填写或点击「获取模型列表」选择。';
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) return '温度需要在 0 到 2 之间。';
    if (!Number.isFinite(voiceSpeed) || voiceSpeed < 0.6 || voiceSpeed > 1.8) return '语速需要在 0.6 到 1.8 之间。';
    if (voiceInstruction.length > 600) return '自定义音色描述不能超过 600 个字符。';
    if (systemPrompt.length > 4000) return '系统提示词不能超过 4000 个字符。';
    if (ttsApiBaseUrl.trim() && !/^https?:\/\//i.test(ttsApiBaseUrl.trim())) {
      return '文本转语音 API 地址需以 http:// 或 https:// 开头，或留空复用对话 API。';
    }
    if (ttsEngine === 'api') {
      if (!ttsApiModel.trim()) return '请填写文本转语音 API 的模型名称（如 tts-1）。';
      if (!ttsApiVoice.trim()) return '请填写文本转语音 API 的音色名称（如 alloy）。';
    }
    if (sttApiBaseUrl.trim() && !/^https?:\/\//i.test(sttApiBaseUrl.trim())) {
      return '语音识别 API 地址需以 http:// 或 https:// 开头，或留空复用对话 API。';
    }
    if (sttEngine === 'api' && !sttApiModel.trim()) return '请填写语音识别 API 的模型名称（如 whisper-1）。';
    if (agentEngine === 'custom' && !agentCommandCustom.trim()) return '请填写自定义 Agent 的命令模板。';
    if (agentCommandCustom.trim().length > 1000) return '自定义 Agent 命令模板不能超过 1000 个字符。';
    if (agentWorkspace.trim().length > 500) return 'Agent 工作目录不能超过 500 个字符。';
    if (!Number.isFinite(agentTimeoutSec) || agentTimeoutSec < 15 || agentTimeoutSec > 7200) {
      return '外部 Agent 超时需要在 15 到 7200 秒之间。';
    }
    if (terminalCwd.trim().length > 500) return '终端启动目录不能超过 500 个字符。';
    if (!Number.isFinite(terminalTimeoutSec) || terminalTimeoutSec < 5 || terminalTimeoutSec > 1800) {
      return '终端命令超时需要在 5 到 1800 秒之间。';
    }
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
        provider,
        protocol: effectiveProtocol,
        base_url: baseUrl.trim(),
        model: model.trim(),
        thinking,
        reasoning_effort: reasoningEffort,
        temperature,
        system_prompt: systemPrompt,
        web_search_enabled: webSearchEnabled,
        voice_id: voiceId,
        voice_speed: voiceSpeed,
        voice_instruction: voiceInstruction.trim(),
        voice_style: voiceStyle,
        asr_language: asrLanguage,
        auto_speak: autoSpeak,
        auto_send: autoSend,
        auto_stop: autoStop,
        call_barge_in: callBargeIn,
        persona_id: personaId,
        memory_enabled: memoryEnabled,
        memory_auto_capture: memoryAutoCapture,
        tts_engine: ttsEngine,
        tts_system_voice: ttsSystemVoice.trim(),
        tts_api_base_url: ttsApiBaseUrl.trim(),
        tts_api_model: ttsApiModel.trim(),
        tts_api_voice: ttsApiVoice.trim(),
        tts_api_format: ttsApiFormat,
        tts_input_chars: Math.round(ttsInputChars),
        tts_model_quality: ttsModelQuality,
        stt_engine: sttEngine,
        stt_api_base_url: sttApiBaseUrl.trim(),
        stt_api_model: sttApiModel.trim(),
        appearance_bg_image: appBgImage,
        appearance_bg_blur: appBgBlur,
        appearance_bg_dim: appBgDim,
        appearance_glass_mode: appGlassMode,
        appearance_glass_strength: appGlassStrength,
        appearance_accent: appAccent,
        appearance_palette: appPalette,
        appearance_tone: appTone,
        appearance_ui_style: appUiStyle,
        agent_engine: agentEngine,
        agent_workspace: agentWorkspace.trim(),
        agent_command_custom: agentCommandCustom.trim(),
        agent_timeout_sec: Math.round(agentTimeoutSec),
        terminal_shell: terminalShell,
        terminal_cwd: terminalCwd.trim(),
        terminal_ai_enabled: terminalAiEnabled,
        terminal_timeout_sec: Math.round(terminalTimeoutSec),
      };
      if (apiKeyInput.trim()) patch.api_key = apiKeyInput.trim();
      if (ttsApiKeyInput.trim()) patch.tts_api_key = ttsApiKeyInput.trim();
      else if (clearTtsKey) patch.clear_tts_api_key = true;
      if (sttApiKeyInput.trim()) patch.stt_api_key = sttApiKeyInput.trim();
      else if (clearSttKey) patch.clear_stt_api_key = true;
      const resp = await backend.updateConfig(patch);
      onSaved(resp);
      setApiKeyInput('');
      setApiKeyVisible(false);
      setConfirmClearKey(false);
      setTtsApiKeyInput('');
      setSttApiKeyInput('');
      setClearTtsKey(false);
      setClearSttKey(false);
      setBalanceState({ status: 'idle' });
      void handleQueryBalance(false);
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

  const handleFetchModels = async () => {
    if (!baseUrl.trim() || !/^https?:\/\//i.test(baseUrl.trim())) {
      setModelsState({ status: 'fail', message: '请先填写正确的 API Base URL。' });
      return;
    }
    setModelsState({ status: 'loading', message: '正在从服务商获取模型列表…' });
    try {
      const res = await backend.listModels(buildDraftPayload());
      const list = Array.isArray(res.models) ? res.models.filter((m) => m && typeof m.id === 'string' && m.id.trim()) : [];
      setFetchedModels(list);
      if (res.ok) {
        const ms = res.elapsed_ms ? ` · ${(res.elapsed_ms / 1000).toFixed(1)}s` : '';
        setModelsState({ status: 'ok', message: `已自动获取 ${list.length} 个模型${ms}` });
        if (!model.trim() && list.length > 0) setModel(list[0].id);
      } else if (res.source === 'fallback' && list.length > 0) {
        setModelsState({ status: 'warn', message: res.message || `自动获取失败，已列出 ${list.length} 个常用模型，可直接选择或手动填写。` });
        if (!model.trim() && list.length > 0) setModel(list[0].id);
      } else {
        setModelsState({ status: 'fail', message: res.message || '获取模型列表失败，请检查 Key、地址或手动填写模型名。' });
      }
    } catch (e) {
      setFetchedModels([]);
      setModelsState({ status: 'fail', message: (e as Error)?.message || '获取模型列表失败，请稍后重试。' });
    }
  };

  const handleTest = async () => {
    if (!baseUrl.trim() || !/^https?:\/\//i.test(baseUrl.trim())) {
      setTestState({ status: 'fail', message: '请先填写正确的 API Base URL。' });
      return;
    }
    if (!model.trim()) {
      setTestState({ status: 'fail', message: '请先填写模型名称，或点击「获取模型列表」选择。' });
      return;
    }
    setTestState({ status: 'testing' });
    try {
      const res = await backend.testConnection(buildDraftPayload());
      setTestState({ status: res.ok ? 'ok' : 'fail', message: res.message || (res.ok ? '连接成功' : '连接失败') });
    } catch (e) {
      setTestState({ status: 'fail', message: (e as Error)?.message || '测试失败，请稍后重试。' });
    }
  };

  const handleQueryBalance = async (useDraft = true) => {
    setBalanceState({ status: 'loading' });
    try {
      const res = useDraft ? await backend.queryBalance(buildDraftPayload()) : await backend.getBalance();
      setBalanceState({
        status: res.ok ? 'ok' : 'fail',
        data: res,
        message: res.message || (res.ok ? '余额已更新' : '查询余额失败'),
      });
    } catch (e) {
      setBalanceState({ status: 'fail', message: (e as Error)?.message || '查询余额失败，请稍后重试。' });
    }
  };

  const handleLoadSystemVoices = async () => {
    setSystemVoicesState({ loading: true });
    try {
      const res = await backend.systemVoices();
      setSystemVoices(Array.isArray(res.voices) ? res.voices : []);
      setSystemVoicesState({ loading: false, message: res.ok ? res.message : res.message || '读取系统语音失败' });
    } catch (e) {
      setSystemVoicesState({ loading: false, message: (e as Error)?.message || '读取系统语音失败' });
    }
  };

  const handleTestTtsApi = async () => {
    setTtsApiTest({ status: 'testing' });
    try {
      const res = await backend.testTtsApi(buildDraftPayload());
      setTtsApiTest({ status: res.ok ? 'ok' : 'fail', message: res.message || (res.ok ? '连接成功' : '连接失败') });
    } catch (e) {
      setTtsApiTest({ status: 'fail', message: (e as Error)?.message || '测试失败，请稍后重试。' });
    }
  };

  const handleTestSttApi = async () => {
    setSttApiTest({ status: 'testing' });
    try {
      const res = await backend.testSttApi(buildDraftPayload());
      setSttApiTest({ status: res.ok ? 'ok' : 'fail', message: res.message || (res.ok ? '连接成功' : '连接失败') });
    } catch (e) {
      setSttApiTest({ status: 'fail', message: (e as Error)?.message || '测试失败，请稍后重试。' });
    }
  };

  const CUSTOM_PREVIEW_ID = '__custom__';
  const ENGINE_PREVIEW_ID = '__speech_engine__';

  const handleEnginePreview = () => {
    const text =
      ttsEngine === 'system'
        ? '你好，我是 Windows 系统语音，这是一段轻量本地朗读测试。'
        : '你好，这是一段 API 语音合成试听。';
    void handlePreview(ENGINE_PREVIEW_ID, text, voiceId, undefined, voiceStyle, true);
  };

  const handlePreview = async (
    key: string,
    text: string,
    voiceIdForPreview: string,
    instruction?: string,
    styleOverride?: string,
    draftMode = false,
  ) => {
    if (previewingId === key) {
      stopPreview();
      return;
    }
    stopPreview();
    const token = previewTokenRef.current;
    setLoadingPreviewId(key);
    try {
      const wav = await backend.ttsPreview(
        text,
        voiceIdForPreview,
        voiceSpeed,
        instruction,
        styleOverride ?? voiceStyle,
        draftMode ? buildDraftPayload() : undefined,
      );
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
    if (isCustomSelected) {
      onShowToast('当前选中的是参考克隆音色，声音由参考音频决定；请点击上方自定义音色卡片里的「试听」。');
      return;
    }
    const draft = voiceInstruction.trim();
    if (!draft) {
      onShowToast('先写下想要的声音描述，再试听自定义音色。');
      return;
    }
    const preset = voices.find((v) => v.id === voiceId) || voices[0];
    void handlePreview(CUSTOM_PREVIEW_ID, preset.preview, preset.id, draft);
  };

  const handleCustomFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    stopPreview();
    setDecodingCustom(true);
    setCustomVoiceError(null);
    setRefAudio(null);
    try {
      const decoded = await decodeReferenceAudioFile(file);
      setRefAudio(decoded);
      if (!customName.trim()) {
        const base = file.name
          .replace(/\.[^.]+$/, '')
          .replace(/[_\-\s]+/g, ' ')
          .trim()
          .slice(0, CUSTOM_NAME_MAX);
        if (base) setCustomName(base);
      }
    } catch (err) {
      setCustomVoiceError((err as Error)?.message || '无法读取参考音频，请更换文件后重试。');
    } finally {
      setDecodingCustom(false);
    }
  };

  const handleCreateCustomVoice = async () => {
    if (!refAudio) {
      setCustomVoiceError('请先选择 2–60 秒的参考音频。');
      return;
    }
    const name = customName.trim();
    if (!name) {
      setCustomVoiceError('请给自定义音色起一个名称。');
      return;
    }
    if (name.length > CUSTOM_NAME_MAX) {
      setCustomVoiceError(`音色名称不能超过 ${CUSTOM_NAME_MAX} 个字符。`);
      return;
    }
    const refText = customRefText.trim();
    if (refText.length > CUSTOM_REF_TEXT_MAX) {
      setCustomVoiceError(`参考文本不能超过 ${CUSTOM_REF_TEXT_MAX} 个字符。`);
      return;
    }
    stopPreview();
    setCreatingCustom(true);
    setCustomVoiceError(null);
    try {
      const created = await backend.createCustomVoice({
        name,
        wav_base64: refAudio.wavBase64,
        ref_text: refText,
        source_filename: refAudio.filename,
      });
      try {
        const nextConfig = await backend.getConfig();
        onSaved(nextConfig);
      } catch {
        // The voice itself is saved; the modal list refreshes next time the config loads.
      }
      setVoiceId(created.voice.id);
      setConfirmDeleteCustomId(null);
      setCustomName('');
      setCustomRefText('');
      setRefAudio(null);
      onShowToast(`已保存自定义音色「${created.voice.name}」，点击底部「保存设置」后生效`);
    } catch (err) {
      setCustomVoiceError((err as Error)?.message || '保存自定义音色失败，请稍后重试。');
    } finally {
      setCreatingCustom(false);
    }
  };

  const handleDeleteCustomVoice = async (voice: VoiceOption) => {
    if (deletingCustomId) return;
    if (previewingId === voice.id || loadingPreviewId === voice.id) stopPreview();
    setDeletingCustomId(voice.id);
    setCustomVoiceError(null);
    try {
      await backend.deleteCustomVoice(voice.id);
      let nextConfig: ConfigResponse | null = null;
      try {
        nextConfig = await backend.getConfig();
        onSaved(nextConfig);
      } catch {
        // Deletion succeeded even if refreshing the full config failed.
      }
      if (voiceId === voice.id) {
        setVoiceId(nextConfig?.config.voice_id || 'zf_008');
      }
      setConfirmDeleteCustomId(null);
      onShowToast(`已删除自定义音色「${voice.name}」`);
    } catch (err) {
      onShowToast((err as Error)?.message || '删除自定义音色失败，请稍后重试。', 'error');
    } finally {
      setDeletingCustomId(null);
    }
  };

  // ------------------------------------------------------ personas & memory
  const refreshConfig = async (): Promise<ConfigResponse> => {
    const resp = await backend.getConfig();
    onSaved(resp);
    return resp;
  };

  const openCreatePersona = (source?: Persona) => {
    setPersonaError(null);
    if (source) {
      const suffix = ' 副本';
      const baseName = source.name.slice(0, Math.max(1, plimits.max_name_chars - suffix.length));
      setPersonaForm({
        name: `${baseName}${suffix}`,
        tagline: source.tagline || '',
        description: source.description || '',
        system_prompt: source.system_prompt || '',
        speaking_style: source.speaking_style || '',
        boundaries: source.boundaries || '',
        greeting: source.greeting || '',
      });
    } else {
      setPersonaForm({ ...EMPTY_PERSONA_FORM });
    }
    setEditingPersonaId(null);
    setPersonaFormMode('create');
  };

  const openEditPersona = (p: Persona) => {
    setPersonaError(null);
    setPersonaForm({
      name: p.name,
      tagline: p.tagline || '',
      description: p.description || '',
      system_prompt: p.system_prompt || '',
      speaking_style: p.speaking_style || '',
      boundaries: p.boundaries || '',
      greeting: p.greeting || '',
    });
    setEditingPersonaId(p.id);
    setPersonaFormMode('edit');
  };

  const closePersonaForm = () => {
    setPersonaFormMode('closed');
    setEditingPersonaId(null);
    setPersonaError(null);
  };

  const handleSavePersona = async () => {
    if (savingPersona) return;
    if (!personaForm.name.trim()) {
      setPersonaError('请填写人设名称。');
      return;
    }
    if (!personaForm.system_prompt.trim()) {
      setPersonaError('请填写人设的性格与设定。');
      return;
    }
    setSavingPersona(true);
    setPersonaError(null);
    try {
      const payload: PersonaPayload = {
        name: personaForm.name.trim(),
        tagline: personaForm.tagline.trim(),
        description: personaForm.description.trim(),
        system_prompt: personaForm.system_prompt.trim(),
        speaking_style: personaForm.speaking_style.trim(),
        boundaries: personaForm.boundaries.trim(),
        greeting: personaForm.greeting.trim(),
      };
      if (personaFormMode === 'edit' && editingPersonaId) {
        const res = await backend.updatePersona(editingPersonaId, payload);
        const saved = res.persona;
        await refreshConfig();
        onShowToast(`已更新人设「${saved?.name || payload.name}」，点击底部「保存设置」后生效`);
      } else {
        const res = await backend.createPersona(payload);
        const saved = res.persona;
        await refreshConfig();
        if (saved?.id) setPersonaId(saved.id);
        onShowToast(`已保存人设「${saved?.name || payload.name}」，点击底部「保存设置」后生效`);
      }
      setPersonaFormMode('closed');
      setEditingPersonaId(null);
    } catch (e) {
      setPersonaError((e as Error)?.message || '保存人设失败，请稍后重试。');
    } finally {
      setSavingPersona(false);
    }
  };

  const handleDeletePersona = async (p: Persona) => {
    if (deletingPersonaId) return;
    setDeletingPersonaId(p.id);
    setPersonaError(null);
    try {
      await backend.deletePersona(p.id);
      const resp = await refreshConfig();
      if (personaId === p.id) setPersonaId(resp.config.persona_id || config.persona_id || 'builtin_default');
      if (editingPersonaId === p.id) {
        setPersonaFormMode('closed');
        setEditingPersonaId(null);
      }
      setConfirmDeletePersonaId(null);
      onShowToast(`已删除人设「${p.name}」`);
    } catch (e) {
      onShowToast((e as Error)?.message || '删除人设失败，请稍后重试。', 'error');
    } finally {
      setDeletingPersonaId(null);
    }
  };

  const handleAddMemory = async () => {
    if (addingMemory) return;
    const content = memoryInput.trim();
    if (!content) {
      setMemoryError('请填写要记住的内容。');
      return;
    }
    setAddingMemory(true);
    setMemoryError(null);
    try {
      await backend.createMemory({ content, category: memoryInputCategory, pinned: memoryInputPinned });
      await refreshConfig();
      setMemoryInput('');
      setMemoryInputPinned(false);
      setMemoryInputCategory('其他');
      onShowToast('已添加到全局记忆');
    } catch (e) {
      setMemoryError((e as Error)?.message || '添加记忆失败，请稍后重试。');
    } finally {
      setAddingMemory(false);
    }
  };

  const handleToggleMemoryPin = async (m: MemoryItem) => {
    if (busyMemoryId) return;
    setBusyMemoryId(m.id);
    try {
      await backend.updateMemory(m.id, { pinned: !m.pinned });
      await refreshConfig();
    } catch (e) {
      onShowToast((e as Error)?.message || '更新记忆失败，请稍后重试。', 'error');
    } finally {
      setBusyMemoryId(null);
    }
  };

  const openEditMemory = (m: MemoryItem) => {
    setEditingMemoryId(m.id);
    setEditMemoryContent(m.content);
    setEditMemoryCategory(memoryCategoryList.includes(m.category) ? m.category : '其他');
    setEditMemoryPinned(m.pinned);
    setConfirmDeleteMemoryId(null);
    setMemoryError(null);
  };

  const handleSaveMemoryEdit = async (memoryId: string) => {
    if (busyMemoryId) return;
    if (!editMemoryContent.trim()) {
      setMemoryError('记忆内容不能为空。');
      return;
    }
    setBusyMemoryId(memoryId);
    setMemoryError(null);
    try {
      await backend.updateMemory(memoryId, {
        content: editMemoryContent.trim(),
        category: editMemoryCategory,
        pinned: editMemoryPinned,
      });
      await refreshConfig();
      setEditingMemoryId(null);
      onShowToast('已更新记忆');
    } catch (e) {
      setMemoryError((e as Error)?.message || '更新记忆失败，请稍后重试。');
    } finally {
      setBusyMemoryId(null);
    }
  };

  const handleDeleteMemory = async (memoryId: string) => {
    if (busyMemoryId) return;
    setBusyMemoryId(memoryId);
    setMemoryError(null);
    try {
      await backend.deleteMemory(memoryId);
      await refreshConfig();
      if (editingMemoryId === memoryId) setEditingMemoryId(null);
      setConfirmDeleteMemoryId(null);
      onShowToast('已删除这条记忆');
    } catch (e) {
      onShowToast((e as Error)?.message || '删除记忆失败，请稍后重试。', 'error');
    } finally {
      setBusyMemoryId(null);
    }
  };

  const handleClearMemories = async () => {
    if (clearingMemories) return;
    setClearingMemories(true);
    setMemoryError(null);
    try {
      await backend.clearMemories();
      await refreshConfig();
      setConfirmClearMemories(false);
      setEditingMemoryId(null);
      setConfirmDeleteMemoryId(null);
      onShowToast('已清空全部长期记忆');
    } catch (e) {
      onShowToast((e as Error)?.message || '清空记忆失败，请稍后重试。', 'error');
    } finally {
      setClearingMemories(false);
    }
  };

  const normalizedSearch = memorySearch.trim().toLowerCase();
  const filteredMemories = normalizedSearch
    ? memoryList.filter(
        (m) =>
          m.content.toLowerCase().includes(normalizedSearch) ||
          m.category.toLowerCase().includes(normalizedSearch),
      )
    : memoryList;
  const selectedPersona = personaList.find((p) => p.id === personaId) || null;
  const memoryCount = memoryStats?.total ?? memoryList.length;
  const memoryPinnedCount = memoryStats?.pinned ?? memoryList.filter((m) => m.pinned).length;
  const customPersonaCount = personaStats?.custom ?? personaList.filter((p) => !p.builtin).length;

  const changeTab = (next: SettingsTab) => {
    if (next === tab) return;
    const order: SettingsTab[] = ['api', 'persona', 'voice', 'agent', 'general'];
    const direction = order.indexOf(next) >= order.indexOf(tab) ? 'forward' : 'back';
    stopPreview();
    if (bodyRef.current) {
      bodyRef.current.scrollTo({ top: 0, behavior: 'auto' });
    }
    setTabMotion(direction);
    setTab(next);
    setFormError(null);
  };

  const engineErrorList = Object.entries(engineErrors || {});

  return (
    <div className="modal-overlay settings-overlay" onMouseDown={(e) => e.target === e.currentTarget && handleClose()}>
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
          <button type="button" role="tab" aria-selected={tab === 'persona'} className={`settings-tab ${tab === 'persona' ? 'active' : ''}`} onClick={() => changeTab('persona')}>
            <Brain size={15} strokeWidth={1.8} />
            人设与记忆
          </button>
          <button type="button" role="tab" aria-selected={tab === 'voice'} className={`settings-tab ${tab === 'voice' ? 'active' : ''}`} onClick={() => changeTab('voice')}>
            <Volume2 size={15} strokeWidth={1.8} />
            语音
          </button>
          <button type="button" role="tab" aria-selected={tab === 'agent'} className={`settings-tab ${tab === 'agent' ? 'active' : ''}`} data-testid="settings-tab-agent" onClick={() => changeTab('agent')}>
            <Bot size={15} strokeWidth={1.8} />
            Agent 与终端
          </button>
          <button type="button" role="tab" aria-selected={tab === 'general'} className={`settings-tab ${tab === 'general' ? 'active' : ''}`} onClick={() => changeTab('general')}>
            <SlidersHorizontal size={15} strokeWidth={1.8} />
            通用
          </button>
        </div>

        <div className="settings-body" ref={bodyRef}>
          <div key={tab} className={`settings-pane settings-pane-${tabMotion}`}>
          {tab === 'api' && (
            <>
              <section className="settings-section">
                <div className="section-title">API 服务商</div>
                <div className="field">
                  <label htmlFor="set-provider">服务商</label>
                  <select
                    id="set-provider"
                    className="settings-select"
                    value={provider}
                    onChange={(e) => handleProviderChange(e.target.value)}
                  >
                    {providerGroups.map((g) => (
                      <optgroup key={g.group} label={g.group}>
                        {g.items.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  {currentProvider.desc && <p className="field-hint provider-desc">{currentProvider.desc}</p>}
                </div>
                {isCustomProvider && (
                  <div className="field">
                    <label>接口协议</label>
                    <div className="segmented">
                      <button
                        type="button"
                        className={`segment ${effectiveProtocol === 'openai' ? 'active' : ''}`}
                        onClick={() => handleProtocolChange('openai')}
                      >
                        OpenAI 兼容
                      </button>
                      <button
                        type="button"
                        className={`segment ${effectiveProtocol === 'anthropic' ? 'active' : ''}`}
                        onClick={() => handleProtocolChange('anthropic')}
                      >
                        Anthropic 原生
                      </button>
                    </div>
                    <p className="field-hint">OpenAI 兼容覆盖绝大多数中转与自建服务；Anthropic 原生使用 /v1/messages 协议。</p>
                  </div>
                )}
                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-baseurl">API Base URL</label>
                    <span className="protocol-badge">{effectiveProtocol === 'anthropic' ? 'Anthropic 原生' : 'OpenAI 兼容'}</span>
                  </div>
                  <input
                    id="set-baseurl"
                    type="text"
                    value={baseUrl}
                    spellCheck={false}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder={currentProvider.base_url || 'https://your-api-host/v1'}
                  />
                  <p className="field-hint">
                    {isCustomProvider
                      ? '填写接口根地址，会自动补全 /chat/completions 或 /v1/messages。'
                      : '已填入官方地址；使用代理或中转服务时可自行修改。'}
                  </p>
                </div>
              </section>

              <section className="settings-section">
                <div className="section-title">
                  {currentProvider.name}
                  {currentProvider.name.endsWith('API') ? '' : ' API'} Key{!requiresKey ? '（可选）' : ''}
                </div>
                <div className="key-status-row">
                  <span className={`key-status ${savedKeyUsable || !requiresKey ? 'ok' : 'missing'}`}>
                    {savedKeyUsable
                      ? `已保存 ${config.api_key_hint}`
                      : !requiresKey
                        ? '该接口可留空 API Key'
                        : endpointChanged && config.has_api_key
                          ? '已切换接口，请填写新的 API Key'
                          : '尚未配置 API Key'}
                  </span>
                  {currentProvider.api_key_url && (
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => {
                        const url = currentProvider.api_key_url;
                        if (window.voiceChat?.openExternal) void window.voiceChat.openExternal(url);
                        else window.open(url, '_blank', 'noopener,noreferrer');
                      }}
                    >
                      {requiresKey
                        ? '获取 API Key'
                        : currentProvider.id === 'ollama' || currentProvider.id === 'lmstudio'
                          ? '下载 / 了解'
                          : '了解更多'}
                      <ExternalLink size={13} strokeWidth={1.9} />
                    </button>
                  )}
                </div>
                <div className="input-wrap">
                  <input
                    type={apiKeyVisible ? 'text' : 'password'}
                    value={apiKeyInput}
                    placeholder={
                      savedKeyUsable
                        ? '已保存，如需更换请输入新的 Key（留空保持不变）'
                        : requiresKey
                          ? currentProvider.key_placeholder || 'sk-...'
                          : currentProvider.key_placeholder || '可留空'
                    }
                    autoComplete="off"
                    spellCheck={false}
                    onChange={(e) => {
                      setApiKeyInput(e.target.value);
                      setConfirmClearKey(false);
                      setTestState({ status: 'idle' });
                    }}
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
                <p className="field-hint">
                  {requiresKey
                    ? 'Key 仅保存在本机配置文件中；同一接口留空保存会保留已保存的 Key，切换服务商或地址后需重新填写。'
                    : '本地或自定义接口可以不填 Key；如果服务端启用了鉴权，再填写对应 Key 即可。'}
                </p>
                {config.has_api_key && endpointChanged && (
                  <p className="field-hint key-switch-note">旧接口保存的 Key 不会发送到新地址；保存时未填写新 Key 会自动清除旧 Key。</p>
                )}
                {config.has_api_key && !endpointChanged && (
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

              <section className="settings-section balance-section" data-testid="balance-section">
                <div className="section-title-row">
                  <div className="section-title">
                    <Wallet size={15} strokeWidth={1.8} />
                    API 余额
                  </div>
                  <button
                    type="button"
                    className="btn btn-small btn-ghost"
                    data-testid="balance-refresh"
                    onClick={() => void handleQueryBalance(true)}
                    disabled={balanceState.status === 'loading'}
                  >
                    {balanceState.status === 'loading' ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <RefreshCw size={13} strokeWidth={1.9} />
                    )}
                    查询余额
                  </button>
                </div>
                {balanceState.status === 'idle' && (
                  <p className="field-hint">
                    查询当前 API 账户还剩多少钱。支持 DeepSeek 官方、OpenRouter、Moonshot、硅基流动及常见 OpenAI 兼容余额接口，其余服务商会给出明确提示。
                  </p>
                )}
                {balanceState.status === 'loading' && !balanceState.data && (
                  <div className="balance-loading">
                    <Loader2 size={14} className="spin" />
                    <span>正在向服务商查询账户余额…</span>
                  </div>
                )}
                {balanceState.data && (
                  <div
                    className={`balance-card ${balanceState.data.ok ? '' : 'is-fail'}`}
                    data-testid="balance-card"
                  >
                    {balanceState.data.ok ? (
                      <>
                        <div className="balance-main">
                          <div className="balance-main-left">
                            <span className="balance-label">可用余额 · {balanceState.data.provider || currentProvider.name}</span>
                            <strong className="balance-amount" data-testid="balance-amount">
                              {formatMoney(balanceState.data.total_balance, balanceState.data.currency || 'CNY')}
                            </strong>
                          </div>
                          <span
                            className={`balance-badge ${
                              balanceState.data.is_available === false ? 'is-low' : 'is-ok'
                            }`}
                          >
                            {balanceState.data.is_available === false
                              ? '余额不足'
                              : balanceState.data.is_available === true
                                ? '账户可用'
                                : '已查询'}
                          </span>
                        </div>
                        <div className="balance-details">
                          {balanceState.data.granted_balance !== null &&
                            balanceState.data.granted_balance !== undefined && (
                              <span>赠送余额 {formatMoney(balanceState.data.granted_balance, balanceState.data.currency || 'CNY')}</span>
                            )}
                          {balanceState.data.topped_up_balance !== null &&
                            balanceState.data.topped_up_balance !== undefined && (
                              <span>充值余额 {formatMoney(balanceState.data.topped_up_balance, balanceState.data.currency || 'CNY')}</span>
                            )}
                          {balanceState.data.detail && <span>{balanceState.data.detail}</span>}
                          {balanceState.data.checked_at && (
                            <span>
                              更新于{' '}
                              {new Date(balanceState.data.checked_at * 1000).toLocaleTimeString('zh-CN', {
                                hour: '2-digit',
                                minute: '2-digit',
                              })}
                            </span>
                          )}
                        </div>
                        {(balanceState.data.balances?.length || 0) > 1 && (
                          <div className="balance-extra">
                            {balanceState.data.balances
                              ?.filter((b) => b.currency !== balanceState.data?.currency)
                              .map((b) => (
                                <span key={b.currency}>
                                  {b.currency} {formatMoney(b.total_balance, b.currency)}
                                </span>
                              ))}
                          </div>
                        )}
                      </>
                    ) : (
                      <div className="balance-error">
                        <AlertCircle size={15} strokeWidth={1.9} />
                        <span>{balanceState.data.message || balanceState.message || '查询余额失败'}</span>
                      </div>
                    )}
                  </div>
                )}
                {balanceState.status === 'fail' && !balanceState.data && (
                  <div className="balance-card is-fail" data-testid="balance-card">
                    <div className="balance-error">
                      <AlertCircle size={15} strokeWidth={1.9} />
                      <span>{balanceState.message || '查询余额失败'}</span>
                    </div>
                  </div>
                )}
                <p className="field-hint">
                  点击「查询余额」会按上方当前填写的服务商、地址与 Key 查询（不会自动保存）；页面打开时也会静默刷新一次已保存配置的余额。
                </p>
              </section>

              <section className="settings-section">
                <div className="section-title">模型</div>
                {provider === 'deepseek' && presets.length > 0 && (
                  <div className="field">
                    <label>DeepSeek 快捷预设</label>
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
                  </div>
                )}

                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-model">模型名称</label>
                    <button
                      type="button"
                      className="btn btn-small btn-ghost model-fetch-btn"
                      onClick={() => void handleFetchModels()}
                      disabled={modelsState.status === 'loading'}
                    >
                      {modelsState.status === 'loading' ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <RefreshCw size={13} strokeWidth={1.9} />
                      )}
                      获取模型列表
                    </button>
                  </div>
                  <input
                    id="set-model"
                    type="text"
                    list="model-suggestion-list"
                    value={model}
                    spellCheck={false}
                    onChange={(e) => {
                      setModel(e.target.value);
                      setTestState({ status: 'idle' });
                    }}
                    placeholder={suggestionModels[0]?.id || '例如 gpt-4o / claude-sonnet-4-5'}
                  />
                  <datalist id="model-suggestion-list">
                    {suggestionModels.map((m) => (
                      <option key={m.id} value={m.id} />
                    ))}
                  </datalist>
                  {fetchedModels.length > 0 && (
                    <select
                      className="settings-select model-picker-select"
                      aria-label="从模型列表中选择"
                      value={fetchedModels.some((m) => m.id === model.trim()) ? model.trim() : ''}
                      onChange={(e) => {
                        if (e.target.value) {
                          setModel(e.target.value);
                          setTestState({ status: 'idle' });
                        }
                      }}
                    >
                      <option value="">从已获取的 {fetchedModels.length} 个模型中选择…</option>
                      {fetchedModels.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name && m.name !== m.id ? `${m.id} · ${m.name}` : m.id}
                        </option>
                      ))}
                    </select>
                  )}
                  {modelsState.status !== 'idle' && (
                    <div
                      className={`test-result ${
                        modelsState.status === 'ok'
                          ? 'test-ok'
                          : modelsState.status === 'warn'
                            ? 'test-warn'
                            : modelsState.status === 'fail'
                              ? 'test-fail'
                              : 'test-info'
                      }`}
                    >
                      {modelsState.status === 'loading' ? (
                        <Loader2 size={15} className="spin" />
                      ) : modelsState.status === 'ok' ? (
                        <CheckCircle2 size={15} strokeWidth={1.9} />
                      ) : (
                        <AlertCircle size={15} strokeWidth={1.9} />
                      )}
                      <span>{modelsState.message}</span>
                    </div>
                  )}
                  <p className="field-hint">
                    {provider === 'deepseek'
                      ? '官方推荐 deepseek-flash（快速、支持看图与电脑模式）或 deepseek-v4-pro（更强推理，不支持看图）。'
                      : isCustomProvider
                        ? '可点击「获取模型列表」自动读取，或手动填写接口支持的模型名称。'
                        : '可点击「获取模型列表」自动读取；也可以手动填写服务商支持的模型名称。'}
                  </p>
                </div>

                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>深度思考</strong>
                    <span>
                      {effectiveProtocol === 'anthropic'
                        ? '开启后 Claude 会先思考再回答，适合复杂问题；电脑模式/工具调用时会自动关闭思考以保证稳定。'
                        : '让模型先推理再回答，速度更慢，适合复杂问题；关闭时像普通聊天一样即时回复。'}
                    </span>
                  </div>
                  <Switch
                    checked={thinking}
                    onChange={(v) => {
                      setThinking(v);
                      setTestState({ status: 'idle' });
                    }}
                    label="深度思考"
                  />
                </div>

                <div className="setting-row" data-testid="web-search-setting">
                  <div className="setting-row-text">
                    <strong>联网搜索</strong>
                    <span>
                      {draftWebSearchSupported
                        ? thinking
                          ? '模型会自动判断是否需要联网：开启深度思考时升级为「深度思考搜索」，可多步搜索、打开网页、页内查找，并在回答中附上引用来源。'
                          : '由模型自动判断是否需要联网搜索：需要时走 DeepSeek 官方服务端联网工具并附上引用来源；开启「深度思考」后自动升级为深度思考搜索。'
                        : '仅 DeepSeek 官方服务的 deepseek-flash 模型支持联网搜索；当前配置不可用，聊天时会自动跳过，不会报错。'}
                    </span>
                  </div>
                  <Switch checked={webSearchEnabled} onChange={setWebSearchEnabled} label="联网搜索" />
                </div>
                <p className="field-hint web-search-setting-hint">
                  搜索由 DeepSeek 官方通道（服务端工具 deepseek_web_search）完成，应用不直接抓取网页；电脑模式开启时不启用（官方联网工具不能与电脑操作同时声明）。
                </p>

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
                    {effectiveProtocol !== 'anthropic' && provider !== 'deepseek' && (
                      <p className="field-hint">部分服务商的推理强度由模型自身控制，这里主要对 DeepSeek 等兼容接口生效。</p>
                    )}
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
                  {effectiveProtocol === 'anthropic' && <p className="field-hint">Anthropic 原生协议的温度上限为 1.0，超出时按 1.0 发送。</p>}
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
                  <span className="field-hint">使用当前填写的服务商、地址、Key 与模型测试对话，不会自动保存。</span>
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

          {tab === 'persona' && (
            <>
              <section className="settings-section persona-section">
                <div className="section-title-row">
                  <div className="section-title">当前人设</div>
                  <span className="section-count">
                    已选：{selectedPersona?.name || '语聊助手'} · {customPersonaCount} / {plimits.max_custom} 个自定义
                  </span>
                </div>
                <p className="field-hint persona-intro">
                  人设会叠加在「模型与 API → 系统提示词」之上，文字聊天、语音通话与电脑模式都会生效；说话声音请到「语音」页另行搭配。选好卡片后点击底部「保存设置」生效。
                </p>
                <div className="persona-grid" role="radiogroup" aria-label="人设">
                  {personaList.map((p) => {
                    const selected = personaId === p.id;
                    const confirming = confirmDeletePersonaId === p.id;
                    const deleting = deletingPersonaId === p.id;
                    return (
                      <div
                        key={p.id}
                        role="radio"
                        aria-checked={selected}
                        tabIndex={0}
                        data-persona-id={p.id}
                        className={`persona-card ${selected ? 'active' : ''}`}
                        onClick={() => {
                          setPersonaId(p.id);
                          setConfirmDeletePersonaId(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' || e.key === ' ') {
                            e.preventDefault();
                            setPersonaId(p.id);
                          }
                        }}
                      >
                        <div className="persona-card-top">
                          <span className="voice-radio">{selected && <Check size={11} strokeWidth={2.8} />}</span>
                          <span className="persona-name">{p.name}</span>
                          <span className="persona-badge">{p.builtin ? '内置' : '自定义'}</span>
                        </div>
                        {p.tagline && <span className="persona-tagline">{p.tagline}</span>}
                        {p.description && <span className="persona-desc">{p.description}</span>}
                        <div className="persona-card-foot" onClick={(e) => e.stopPropagation()}>
                          {confirming ? (
                            <span className="custom-voice-delete-confirm">
                              <span>删除这个人设？</span>
                              <button
                                type="button"
                                className="custom-voice-confirm-btn danger"
                                disabled={deleting}
                                onClick={() => void handleDeletePersona(p)}
                              >
                                {deleting ? <Loader2 size={11} className="spin" /> : <Trash2 size={11} />}
                                {deleting ? '删除中…' : '确认删除'}
                              </button>
                              <button
                                type="button"
                                className="custom-voice-cancel-btn"
                                disabled={deleting}
                                onClick={() => setConfirmDeletePersonaId(null)}
                              >
                                取消
                              </button>
                            </span>
                          ) : (
                            <>
                              {p.id !== 'builtin_default' && (
                                <button
                                  type="button"
                                  className="persona-action-btn"
                                  title="复制为自定义人设"
                                  onClick={() => openCreatePersona(p)}
                                >
                                  <Copy size={12} />
                                  复制
                                </button>
                              )}
                              {!p.builtin && (
                                <>
                                  <button
                                    type="button"
                                    className="persona-action-btn"
                                    title="编辑这个人设"
                                    onClick={() => openEditPersona(p)}
                                  >
                                    <Pencil size={12} />
                                    编辑
                                  </button>
                                  <button
                                    type="button"
                                    className="persona-action-btn danger"
                                    title="删除这个人设"
                                    onClick={() => setConfirmDeletePersonaId(p.id)}
                                  >
                                    <Trash2 size={12} />
                                    删除
                                  </button>
                                </>
                              )}
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {personaFormMode === 'closed' ? (
                  <div className="persona-create-row">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      data-testid="new-persona-btn"
                      onClick={() => openCreatePersona()}
                    >
                      <Plus size={15} strokeWidth={1.8} />
                      新建自定义人设
                    </button>
                    <span className="field-hint">可以像 OpenClaw 一样为助手设定名字、性格、说话方式、边界与开场白；内置人设只读，可复制后修改。</span>
                  </div>
                ) : (
                  <div className="persona-builder" data-testid="persona-builder">
                    <div className="persona-builder-head">
                      <strong>{personaFormMode === 'edit' ? '编辑自定义人设' : '新建自定义人设'}</strong>
                      <button type="button" className="link-btn" onClick={closePersonaForm}>
                        收起
                      </button>
                    </div>
                    <div className="persona-fields">
                      <div className="field">
                        <label htmlFor="persona-name">名称</label>
                        <input
                          id="persona-name"
                          type="text"
                          maxLength={plimits.max_name_chars}
                          value={personaForm.name}
                          disabled={savingPersona}
                          onChange={(e) => {
                            setPersonaForm({ ...personaForm, name: e.target.value });
                            setPersonaError(null);
                          }}
                          placeholder="例如：阿澈"
                        />
                      </div>
                      <div className="field">
                        <label htmlFor="persona-tagline">一句话标签（可选）</label>
                        <input
                          id="persona-tagline"
                          type="text"
                          maxLength={plimits.max_tagline_chars}
                          value={personaForm.tagline}
                          disabled={savingPersona}
                          onChange={(e) => setPersonaForm({ ...personaForm, tagline: e.target.value })}
                          placeholder="例如：外冷内热 · 技术宅"
                        />
                      </div>
                    </div>
                    <div className="field">
                      <label htmlFor="persona-desc">简介（可选）</label>
                      <input
                        id="persona-desc"
                        type="text"
                        maxLength={plimits.max_desc_chars}
                        value={personaForm.description}
                        disabled={savingPersona}
                        onChange={(e) => setPersonaForm({ ...personaForm, description: e.target.value })}
                        placeholder="一句话介绍这个人设的性格和用途"
                      />
                    </div>
                    <div className="field">
                      <div className="field-label-row">
                        <label htmlFor="persona-prompt">性格与设定（必填）</label>
                        <span className="field-value">
                          {personaForm.system_prompt.length} / {plimits.max_prompt_chars}
                        </span>
                      </div>
                      <textarea
                        id="persona-prompt"
                        rows={5}
                        maxLength={plimits.max_prompt_chars}
                        value={personaForm.system_prompt}
                        disabled={savingPersona}
                        onChange={(e) => {
                          setPersonaForm({ ...personaForm, system_prompt: e.target.value });
                          setPersonaError(null);
                        }}
                        placeholder="描述 TA 的身份、性格、经历和价值观。例如：你叫阿澈，是一名冷静幽默的机械师，说话简短直接，喜欢用比喻解释复杂问题……"
                      />
                    </div>
                    <div className="persona-fields">
                      <div className="field">
                        <label htmlFor="persona-style">说话方式（可选）</label>
                        <textarea
                          id="persona-style"
                          rows={2}
                          maxLength={plimits.max_style_chars}
                          value={personaForm.speaking_style}
                          disabled={savingPersona}
                          onChange={(e) => setPersonaForm({ ...personaForm, speaking_style: e.target.value })}
                          placeholder="口头禅、语气、句长、怎么称呼用户……"
                        />
                      </div>
                      <div className="field">
                        <label htmlFor="persona-boundaries">角色边界（可选）</label>
                        <textarea
                          id="persona-boundaries"
                          rows={2}
                          maxLength={plimits.max_boundaries_chars}
                          value={personaForm.boundaries}
                          disabled={savingPersona}
                          onChange={(e) => setPersonaForm({ ...personaForm, boundaries: e.target.value })}
                          placeholder="不会做的事、需要坚持的原则……"
                        />
                      </div>
                    </div>
                    <div className="field">
                      <label htmlFor="persona-greeting">开场白（可选）</label>
                      <input
                        id="persona-greeting"
                        type="text"
                        maxLength={plimits.max_greeting_chars}
                        value={personaForm.greeting}
                        disabled={savingPersona}
                        onChange={(e) => setPersonaForm({ ...personaForm, greeting: e.target.value })}
                        placeholder="例如：来了？今天想聊点什么，慢慢说。"
                      />
                      <p className="field-hint">显示在空状态首屏；不填则默认显示「你好，我是……」。</p>
                    </div>
                    {personaError && (
                      <div className="form-error custom-voice-error" role="alert">
                        <AlertCircle size={14} strokeWidth={1.9} />
                        <span>{personaError}</span>
                      </div>
                    )}
                    <div className="custom-voice-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        data-testid="save-persona-btn"
                        disabled={savingPersona || !personaForm.name.trim() || !personaForm.system_prompt.trim()}
                        onClick={() => void handleSavePersona()}
                      >
                        {savingPersona ? <Loader2 size={15} className="spin" /> : <Check size={15} strokeWidth={1.9} />}
                        {savingPersona ? '正在保存…' : personaFormMode === 'edit' ? '保存人设修改' : '创建并使用这个人设'}
                      </button>
                      <button type="button" className="btn btn-ghost" disabled={savingPersona} onClick={closePersonaForm}>
                        取消
                      </button>
                      <span className="field-hint">人设改动即时保存；创建后在卡片上选中，再点击底部「保存设置」使当前选择生效。</span>
                    </div>
                  </div>
                )}
              </section>

              <section className="settings-section memory-section">
                <div className="section-title-row">
                  <div className="section-title">全局记忆</div>
                  <span className="section-count">
                    共 {memoryCount} 条 · 置顶 {memoryPinnedCount} 条 · 上限 {mlimits.max_items} 条
                  </span>
                </div>
                <p className="field-hint memory-intro">
                  跨会话长期保存你的身份、偏好与重要事项，每轮对话都会自动带入当前人设与记忆。数据只保存在本机，并同步生成可读的 memory/memories.json 与 memory/MEMORY.md。
                </p>
                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>启用全局记忆</strong>
                    <span>把长期记忆注入所有文字对话、语音通话与电脑模式；关闭后不读取也不会新增记忆。</span>
                  </div>
                  <Switch checked={memoryEnabled} onChange={setMemoryEnabled} label="启用全局记忆" />
                </div>
                <div className="setting-row">
                  <div className="setting-row-text">
                    <strong>自动记住对话要点</strong>
                    <span>每轮聊天结束后在后台自动提炼长期信息；也可以直接说「记住：……」。电脑模式不做自动提炼，只响应显式「记住」。</span>
                  </div>
                  <Switch
                    checked={memoryAutoCapture}
                    onChange={setMemoryAutoCapture}
                    label="自动记住对话要点"
                    disabled={!memoryEnabled}
                  />
                </div>

                <div className="memory-add-box">
                  <div className="memory-add-row">
                    <input
                      id="memory-new-content"
                      type="text"
                      maxLength={mlimits.max_chars}
                      value={memoryInput}
                      disabled={addingMemory}
                      onChange={(e) => {
                        setMemoryInput(e.target.value);
                        setMemoryError(null);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          void handleAddMemory();
                        }
                      }}
                      placeholder="添加一条记忆，例如：用户喜欢黑白极简风格"
                    />
                    <button
                      type="button"
                      className="btn btn-primary"
                      data-testid="add-memory-btn"
                      disabled={addingMemory || !memoryInput.trim() || memoryCount >= mlimits.max_items}
                      onClick={() => void handleAddMemory()}
                    >
                      {addingMemory ? <Loader2 size={15} className="spin" /> : <Plus size={15} strokeWidth={1.9} />}
                      添加记忆
                    </button>
                  </div>
                  <div className="memory-add-meta">
                    <select
                      className="select memory-cat-select"
                      value={memoryInputCategory}
                      disabled={addingMemory}
                      onChange={(e) => setMemoryInputCategory(e.target.value)}
                      aria-label="记忆分类"
                    >
                      {memoryCategoryList.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                    <label className="memory-pin-check">
                      <input
                        type="checkbox"
                        checked={memoryInputPinned}
                        disabled={addingMemory}
                        onChange={(e) => setMemoryInputPinned(e.target.checked)}
                      />
                      置顶
                    </label>
                    <span className="field-hint">
                      {memoryInput.length} / {mlimits.max_chars} 字符
                    </span>
                  </div>
                  {memoryError && (
                    <div className="form-error custom-voice-error" role="alert">
                      <AlertCircle size={14} strokeWidth={1.9} />
                      <span>{memoryError}</span>
                    </div>
                  )}
                </div>

                <div className="memory-toolbar">
                  <div className="memory-search">
                    <Search size={14} strokeWidth={1.8} />
                    <input
                      type="search"
                      value={memorySearch}
                      placeholder="搜索记忆内容或分类…"
                      aria-label="搜索记忆"
                      onChange={(e) => setMemorySearch(e.target.value)}
                    />
                  </div>
                  {memoryList.length > 0 &&
                    (confirmClearMemories ? (
                      <span className="inline-confirm">
                        <span>清空全部 {memoryList.length} 条记忆？</span>
                        <button
                          type="button"
                          className="btn btn-small btn-danger"
                          disabled={clearingMemories}
                          onClick={() => void handleClearMemories()}
                        >
                          {clearingMemories ? '清空中…' : '确认清空'}
                        </button>
                        <button
                          type="button"
                          className="btn btn-small btn-ghost"
                          disabled={clearingMemories}
                          onClick={() => setConfirmClearMemories(false)}
                        >
                          取消
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        className="link-btn memory-clear-btn"
                        onClick={() => setConfirmClearMemories(true)}
                      >
                        <Trash2 size={12} strokeWidth={1.9} />
                        清空全部
                      </button>
                    ))}
                </div>

                {filteredMemories.length === 0 ? (
                  <div className="memory-empty" data-testid="memory-empty">
                    {memoryList.length === 0
                      ? '还没有长期记忆。在聊天里说「记住：我喜欢喝乌龙茶」，或在上方手动添加一条。'
                      : '没有匹配的记忆，换个关键词试试。'}
                  </div>
                ) : (
                  <div className="memory-list" data-testid="memory-list">
                    {filteredMemories.map((m) => {
                      const editing = editingMemoryId === m.id;
                      const busy = busyMemoryId === m.id;
                      const confirming = confirmDeleteMemoryId === m.id;
                      if (editing) {
                        return (
                          <div key={m.id} className="memory-item editing" data-memory-id={m.id}>
                            <textarea
                              rows={2}
                              maxLength={mlimits.max_chars}
                              value={editMemoryContent}
                              aria-label="编辑记忆内容"
                              onChange={(e) => {
                                setEditMemoryContent(e.target.value);
                                setMemoryError(null);
                              }}
                            />
                            <div className="memory-edit-row">
                              <select
                                className="select memory-cat-select"
                                value={editMemoryCategory}
                                onChange={(e) => setEditMemoryCategory(e.target.value)}
                                aria-label="编辑记忆分类"
                              >
                                {memoryCategoryList.map((c) => (
                                  <option key={c} value={c}>
                                    {c}
                                  </option>
                                ))}
                              </select>
                              <label className="memory-pin-check">
                                <input
                                  type="checkbox"
                                  checked={editMemoryPinned}
                                  onChange={(e) => setEditMemoryPinned(e.target.checked)}
                                />
                                置顶
                              </label>
                              <span className="memory-item-actions">
                                <button
                                  type="button"
                                  className="btn btn-small btn-primary"
                                  disabled={busy || !editMemoryContent.trim()}
                                  onClick={() => void handleSaveMemoryEdit(m.id)}
                                >
                                  {busy ? '保存中…' : '保存'}
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-small btn-ghost"
                                  disabled={busy}
                                  onClick={() => setEditingMemoryId(null)}
                                >
                                  取消
                                </button>
                              </span>
                            </div>
                          </div>
                        );
                      }
                      return (
                        <div key={m.id} className={`memory-item ${m.pinned ? 'pinned' : ''}`} data-memory-id={m.id}>
                          <div className="memory-item-main">
                            <div className="memory-item-top">
                              <span className="memory-cat-badge">{m.category}</span>
                              <span className="memory-source-badge">{memorySourceLabel(m.source)}</span>
                              {m.pinned && (
                                <span className="memory-pinned-badge">
                                  <Pin size={10} strokeWidth={2} />
                                  置顶
                                </span>
                              )}
                            </div>
                            <div className="memory-content">{m.content}</div>
                          </div>
                          <div className="memory-item-actions">
                            {confirming ? (
                              <span className="custom-voice-delete-confirm">
                                <span>确认删除？</span>
                                <button
                                  type="button"
                                  className="custom-voice-confirm-btn danger"
                                  disabled={busy}
                                  onClick={() => void handleDeleteMemory(m.id)}
                                >
                                  {busy ? '删除中…' : '确认删除'}
                                </button>
                                <button
                                  type="button"
                                  className="custom-voice-cancel-btn"
                                  disabled={busy}
                                  onClick={() => setConfirmDeleteMemoryId(null)}
                                >
                                  取消
                                </button>
                              </span>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  className={`memory-icon-btn ${m.pinned ? 'active' : ''}`}
                                  title={m.pinned ? '取消置顶' : '置顶'}
                                  aria-label={m.pinned ? '取消置顶' : '置顶'}
                                  disabled={busy}
                                  onClick={() => void handleToggleMemoryPin(m)}
                                >
                                  <Pin size={13} strokeWidth={1.9} />
                                </button>
                                <button
                                  type="button"
                                  className="memory-icon-btn"
                                  title="编辑"
                                  aria-label="编辑记忆"
                                  disabled={busy}
                                  onClick={() => openEditMemory(m)}
                                >
                                  <Pencil size={13} strokeWidth={1.9} />
                                </button>
                                <button
                                  type="button"
                                  className="memory-icon-btn danger"
                                  title="删除"
                                  aria-label="删除记忆"
                                  disabled={busy}
                                  onClick={() => setConfirmDeleteMemoryId(m.id)}
                                >
                                  <Trash2 size={13} strokeWidth={1.9} />
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>
            </>
          )}

          {tab === 'voice' && (
            <>
              <LocalModelsCard
                onShowToast={onShowToast}
                onStatus={setLocalModelsStatus}
                onDeployed={async () => {
                  try {
                    const resp = await refreshConfig();
                    setTtsEngine(resp.config.tts_engine || 'breeze');
                    setSttEngine(resp.config.stt_engine || 'local');
                    setTtsModelQuality(resp.config.tts_model_quality || 'q8_0');
                    setTtsInputChars(resp.config.tts_input_chars ?? 300);
                  } catch {
                    // Status polling / health will catch up on the next refresh.
                  }
                }}
              />
              <section className="settings-section speech-routing-section" data-testid="speech-engine-section">
                <div className="section-title-row">
                  <div className="section-title">语音引擎</div>
                  <button
                    type="button"
                    className="btn btn-small btn-ghost"
                    data-testid="lightweight-preset-btn"
                    onClick={() => {
                      stopPreview();
                      const localAsrMissing = localModelsStatus ? !localModelsStatus.installed.asr : !!backendInfo?.liteMode;
                      setTtsEngine('system');
                      setTtsSystemVoice('');
                      setSttEngine(localAsrMissing ? 'api' : 'local');
                      setTtsApiTest({ status: 'idle' });
                      setSttApiTest({ status: 'idle' });
                    }}
                  >
                    <Laptop size={13} strokeWidth={1.9} />
                    轻薄本轻量配置
                  </button>
                </div>
                <p className="field-hint">
                  按设备自由组合：Breeze TTS 2 音质最好但吃配置；轻薄本推荐「Windows 系统语音」，不启动 3.4GB Breeze 模型，内存与显存占用极低；也可以把语音合成、语音识别全部对接外部 API。切换后点击「保存设置」生效。
                </p>
                {backendInfo?.liteMode && localModelsStatus && !localModelsStatus.installed.all && (
                  <p className="field-hint" data-testid="lite-speech-hint">
                    当前为轻量版且本地模型尚未安装：建议先用「Windows 系统语音 + API 语音识别」，或在上方「本地模型」一键下载部署 Breeze TTS 2 / SenseVoice 后再切换到本地引擎。
                  </p>
                )}

                <div className="field">
                  <label>语音合成（TTS）</label>
                  <div className="engine-choice-grid" role="radiogroup" aria-label="语音合成引擎">
                    <button
                      type="button"
                      role="radio"
                      aria-checked={ttsEngine === 'breeze'}
                      data-testid="tts-engine-breeze"
                      className={`engine-choice ${ttsEngine === 'breeze' ? 'active' : ''}`}
                      onClick={() => setTtsEngine('breeze')}
                    >
                      <span className="engine-choice-head">
                        <Sparkles size={15} strokeWidth={1.8} />
                        <strong>Breeze TTS 2</strong>
                        <span className="engine-choice-badge">本地高质</span>
                      </span>
                      <span className="engine-choice-desc">BreezeBlue 3B 双语模型，支持自然语言音色设计、声音风格与参考音频克隆；需要较强显卡/CPU。</span>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={ttsEngine === 'system'}
                      data-testid="tts-engine-system"
                      className={`engine-choice ${ttsEngine === 'system' ? 'active' : ''}`}
                      onClick={() => setTtsEngine('system')}
                    >
                      <span className="engine-choice-head">
                        <Laptop size={15} strokeWidth={1.8} />
                        <strong>Windows 系统语音</strong>
                        <span className="engine-choice-badge engine-choice-badge-light">轻量本地</span>
                      </span>
                      <span className="engine-choice-desc">调用系统内置语音合成，几乎不占资源，轻薄本也能流畅运行；支持选择系统音色与语速。</span>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={ttsEngine === 'api'}
                      data-testid="tts-engine-api"
                      className={`engine-choice ${ttsEngine === 'api' ? 'active' : ''}`}
                      onClick={() => setTtsEngine('api')}
                    >
                      <span className="engine-choice-head">
                        <Cloud size={15} strokeWidth={1.8} />
                        <strong>API 语音合成</strong>
                        <span className="engine-choice-badge">任意设备</span>
                      </span>
                      <span className="engine-choice-desc">对接 OpenAI 兼容的 /audio/speech 接口，可单独配置或复用当前对话 API，不占本机算力。</span>
                    </button>
                  </div>
                </div>

                <div className="field">
                  <label>语音识别（ASR）</label>
                  <div className="engine-choice-grid engine-choice-grid-2" role="radiogroup" aria-label="语音识别引擎">
                    <button
                      type="button"
                      role="radio"
                      aria-checked={sttEngine === 'local'}
                      data-testid="stt-engine-local"
                      className={`engine-choice ${sttEngine === 'local' ? 'active' : ''}`}
                      onClick={() => setSttEngine('local')}
                    >
                      <span className="engine-choice-head">
                        <Laptop size={15} strokeWidth={1.8} />
                        <strong>SenseVoice 本地</strong>
                        <span className="engine-choice-badge">离线</span>
                      </span>
                      <span className="engine-choice-desc">中/英/日/韩/粤，自动标点；仅占用少量内存，不依赖网络和额度。</span>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={sttEngine === 'api'}
                      data-testid="stt-engine-api"
                      className={`engine-choice ${sttEngine === 'api' ? 'active' : ''}`}
                      onClick={() => setSttEngine('api')}
                    >
                      <span className="engine-choice-head">
                        <Cloud size={15} strokeWidth={1.8} />
                        <strong>API 语音识别</strong>
                        <span className="engine-choice-badge">云端</span>
                      </span>
                      <span className="engine-choice-desc">对接 OpenAI 兼容的 /audio/transcriptions 接口，完全跳过本地语音模型，适合极低配置设备。</span>
                    </button>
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
                    <span>
                      {sttEngine === 'api'
                        ? '会作为 language 参数发送给识别 API（自动时由模型自行判断）；指定语言可减少中英混杂时的误判。'
                        : '默认自动识别；指定语言可减少中英混杂时的误判。'}
                    </span>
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

              {sttEngine === 'api' && (
                <section className="settings-section speech-api-section" data-testid="stt-api-config">
                  <div className="section-title-row">
                    <div className="section-title">
                      <Cloud size={15} strokeWidth={1.8} />
                      语音识别 API
                    </div>
                    <span className="engine-badge">OpenAI 兼容 /audio/transcriptions</span>
                  </div>
                  <div className="field">
                    <label htmlFor="set-stt-base">API 地址（Base URL）</label>
                    <input
                      id="set-stt-base"
                      type="text"
                      spellCheck={false}
                      value={sttApiBaseUrl}
                      onChange={(e) => {
                        setSttApiBaseUrl(e.target.value);
                        setSttApiTest({ status: 'idle' });
                      }}
                      placeholder="留空则复用上方对话 API 的地址与 Key，例如 https://api.openai.com/v1"
                    />
                    <p className="field-hint">填写 OpenAI 兼容根地址（通常以 /v1 结尾），会自动补全 /audio/transcriptions；单独填写其他地址时不会沿用对话 API 的 Key。</p>
                  </div>
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="set-stt-key">API Key</label>
                      {config.has_stt_api_key && (
                        <span className="key-status ok">已保存 {config.stt_api_key_hint}</span>
                      )}
                    </div>
                    <div className="input-wrap">
                      <input
                        id="set-stt-key"
                        type={sttApiKeyVisible ? 'text' : 'password'}
                        value={sttApiKeyInput}
                        autoComplete="off"
                        spellCheck={false}
                        onChange={(e) => {
                          setSttApiKeyInput(e.target.value);
                          setClearSttKey(false);
                          setSttApiTest({ status: 'idle' });
                        }}
                        placeholder={
                          clearSttKey
                            ? '保存后将清除已保存的 Key'
                            : config.has_stt_api_key
                              ? '已保存，如需更换请输入新的 Key（留空保持不变）'
                              : '与对话 API 相同时可留空'
                        }
                      />
                      <button
                        type="button"
                        className="input-icon-btn"
                        title={sttApiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                        aria-label={sttApiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                        onClick={() => setSttApiKeyVisible((v) => !v)}
                      >
                        {sttApiKeyVisible ? <EyeOff size={16} /> : <Eye size={16} />}
                      </button>
                    </div>
                    {config.has_stt_api_key && (
                      <div className="key-clear-row">
                        <button
                          type="button"
                          className="link-btn link-danger"
                          onClick={() => {
                            setClearSttKey((v) => !v);
                            setSttApiKeyInput('');
                          }}
                        >
                          <Trash2 size={13} strokeWidth={1.8} />
                          {clearSttKey ? '取消清除' : '清除已保存的识别 API Key'}
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="field">
                    <label htmlFor="set-stt-model">识别模型</label>
                    <input
                      id="set-stt-model"
                      type="text"
                      spellCheck={false}
                      value={sttApiModel}
                      onChange={(e) => {
                        setSttApiModel(e.target.value);
                        setSttApiTest({ status: 'idle' });
                      }}
                      placeholder="whisper-1"
                    />
                    <p className="field-hint">例如 whisper-1、whisper-large-v3、gpt-4o-mini-transcribe 或服务商提供的语音识别模型。</p>
                  </div>
                  <div className="test-row">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      data-testid="test-stt-api-btn"
                      onClick={() => void handleTestSttApi()}
                      disabled={sttApiTest.status === 'testing'}
                    >
                      {sttApiTest.status === 'testing' ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} strokeWidth={1.8} />}
                      测试语音识别 API
                    </button>
                    <span className="field-hint">用一段 0.15 秒静音测试接口地址、Key 与模型是否可用，不消耗对话额度。</span>
                  </div>
                  {sttApiTest.status === 'ok' && (
                    <div className="test-result test-ok" data-testid="stt-api-test-result">
                      <CheckCircle2 size={15} strokeWidth={1.9} />
                      <span>{sttApiTest.message}</span>
                    </div>
                  )}
                  {sttApiTest.status === 'fail' && (
                    <div className="test-result test-fail" data-testid="stt-api-test-result">
                      <AlertCircle size={15} strokeWidth={1.9} />
                      <span>{sttApiTest.message}</span>
                    </div>
                  )}
                </section>
              )}

              {ttsEngine === 'breeze' ? (
                <>
              <section className="settings-section custom-voice-section">
                <div className="section-title-row">
                  <div className="section-title">我的自定义音色</div>
                  <span className="section-count">
                    {customVoiceList.length} / {MAX_CUSTOM_VOICES} 个
                  </span>
                </div>
                <p className="field-hint custom-voice-intro">
                  上传 2–60 秒清晰的单人参考音频（wav / mp3 / m4a / flac / ogg），在本机离线克隆成命名音色并固定保存，可随时试听、选用或删除。
                </p>

                {customVoiceList.length > 0 && (
                  <div className="voice-grid custom-voice-grid" role="radiogroup" aria-label="我的自定义音色">
                    {customVoiceList.map((v) => {
                      const selected = voiceId === v.id;
                      const isPreviewing = previewingId === v.id;
                      const isLoading = loadingPreviewId === v.id;
                      const confirming = confirmDeleteCustomId === v.id;
                      const deleting = deletingCustomId === v.id;
                      return (
                        <div
                          key={v.id}
                          role="radio"
                          aria-checked={selected}
                          tabIndex={0}
                          data-custom-voice-id={v.id}
                          className={`voice-card custom-voice-card ${selected ? 'active' : ''}`}
                          onClick={() => {
                            setVoiceId(v.id);
                            setConfirmDeleteCustomId(null);
                          }}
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
                            <span className="voice-gender">参考克隆</span>
                            <button
                              type="button"
                              className={`voice-preview-btn ${isPreviewing ? 'active' : ''}`}
                              title={isPreviewing ? '停止试听' : '按参考音频克隆的声音试听这个音色'}
                              onClick={(e) => {
                                e.stopPropagation();
                                void handlePreview(v.id, v.preview, v.id, undefined, voiceStyle);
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
                            <span className="voice-desc">
                              {v.desc}
                              {typeof v.duration === 'number' && v.duration > 0 ? ` · ${v.duration.toFixed(1)} 秒` : ''}
                            </span>
                            {v.ref_text ? (
                              <span className="custom-voice-ref" title={v.ref_text}>
                                参考文本：{v.ref_text}
                              </span>
                            ) : null}
                          </div>
                          <div className="custom-voice-card-foot">
                            {confirming ? (
                              <span className="custom-voice-delete-confirm" onClick={(e) => e.stopPropagation()}>
                                <span>删除后需重新上传参考音频</span>
                                <button
                                  type="button"
                                  className="custom-voice-confirm-btn danger"
                                  disabled={deleting}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    void handleDeleteCustomVoice(v);
                                  }}
                                >
                                  {deleting ? <Loader2 size={11} className="spin" /> : <Trash2 size={11} />}
                                  {deleting ? '删除中…' : '确认删除'}
                                </button>
                                <button
                                  type="button"
                                  className="custom-voice-cancel-btn"
                                  disabled={deleting}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setConfirmDeleteCustomId(null);
                                  }}
                                >
                                  取消
                                </button>
                              </span>
                            ) : (
                              <button
                                type="button"
                                className="custom-voice-delete-btn"
                                aria-label={`删除自定义音色 ${v.name}`}
                                title="删除这个自定义音色"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setConfirmDeleteCustomId(v.id);
                                }}
                              >
                                <Trash2 size={12} />
                                删除
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                <div className="custom-voice-builder">
                  <div className="custom-voice-upload-row">
                    <input
                      ref={customFileInputRef}
                      id="custom-voice-file"
                      className="custom-voice-file-input"
                      type="file"
                      accept=".wav,.mp3,.m4a,.flac,.ogg,.webm,audio/*"
                      disabled={decodingCustom || creatingCustom}
                      onChange={(e) => void handleCustomFileChange(e)}
                    />
                    <label
                      htmlFor="custom-voice-file"
                      className={`btn btn-ghost custom-voice-upload-btn ${decodingCustom || creatingCustom ? 'is-disabled' : ''}`}
                    >
                      {decodingCustom ? <Loader2 size={15} className="spin" /> : <Upload size={15} strokeWidth={1.8} />}
                      {decodingCustom ? '正在读取音频…' : refAudio ? '更换参考音频' : '选择参考音频'}
                    </label>
                    <div className="custom-voice-file-meta" data-testid="custom-voice-file-meta">
                      {refAudio ? (
                        <>
                          <strong>{refAudio.filename}</strong>
                          <span>{refAudio.duration.toFixed(1)} 秒 · 已在本机转为 24 kHz 单声道 WAV</span>
                        </>
                      ) : (
                        <span>支持 wav / mp3 / m4a / flac / ogg，2–60 秒；全程本机处理，不会上传网络</span>
                      )}
                    </div>
                  </div>

                  <div className="custom-voice-fields">
                    <div className="field">
                      <label htmlFor="custom-voice-name">音色名称</label>
                      <input
                        id="custom-voice-name"
                        type="text"
                        maxLength={CUSTOM_NAME_MAX}
                        value={customName}
                        disabled={creatingCustom}
                        onChange={(e) => {
                          setCustomName(e.target.value);
                          setCustomVoiceError(null);
                        }}
                        placeholder="例如：我的御姐音"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="custom-voice-ref-text">参考文本（可选）</label>
                      <input
                        id="custom-voice-ref-text"
                        type="text"
                        maxLength={CUSTOM_REF_TEXT_MAX}
                        value={customRefText}
                        disabled={creatingCustom}
                        onChange={(e) => setCustomRefText(e.target.value)}
                        placeholder="参考音频里说的内容；留空将由本地 SenseVoice 自动识别"
                      />
                    </div>
                  </div>

                  {customVoiceError && (
                    <div className="form-error custom-voice-error" role="alert">
                      <AlertCircle size={14} strokeWidth={1.9} />
                      <span>{customVoiceError}</span>
                    </div>
                  )}

                  <div className="custom-voice-actions">
                    <button
                      type="button"
                      className="btn btn-primary custom-voice-create-btn"
                      disabled={!refAudio || !customName.trim() || decodingCustom || creatingCustom}
                      onClick={() => void handleCreateCustomVoice()}
                    >
                      {creatingCustom ? <Loader2 size={15} className="spin" /> : <Sparkles size={15} strokeWidth={1.8} />}
                      {creatingCustom ? '正在克隆音色…' : '保存为自定义音色'}
                    </button>
                    <span className="field-hint">
                      保存后在列表中点选，再点击底部「保存设置」生效；名字最多 {CUSTOM_NAME_MAX} 字，参考文本留空时约多等 1–2 秒用于本地识别。
                    </span>
                  </div>
                </div>
              </section>
                </>
              ) : (
                <div className="settings-section engine-mode-note" data-testid="custom-voice-breeze-only">
                  <Laptop size={15} strokeWidth={1.8} />
                  <span>
                    {ttsEngine === 'system'
                      ? '当前使用 Windows 系统语音（轻量本地）：不加载 Breeze TTS 2，也不支持参考音频克隆与声音风格。'
                      : '当前使用 API 语音合成：音色由 API 模型与 voice 参数决定，参考音频克隆与 Breeze 声音风格暂不适用。'}
                    切换到「Breeze TTS 2」后可使用已保存的自定义克隆音色。
                  </span>
                </div>
              )}

              {ttsEngine === 'breeze' && (
                <>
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
                    {isCustomSelected
                      ? `当前选中的是参考克隆音色「${selectedCustomVoice?.name || ''}」，声音以参考音频为准，这段描述不会覆盖它；如需用描述生成音色，请选择上方预设音色。`
                      : `${voiceInstruction.length} / 600 字符 · 用自然语言描述想要的声音（音色、年龄、语气、语速、情绪等）。${
                          voiceInstruction.trim()
                            ? ' 保存后将覆盖上方预设音色；留空即可恢复预设。'
                            : ' 留空时使用上方所选预设音色。'
                        }`}
                  </p>
                </div>
              </section>
              <section className="settings-section" data-testid="breeze-quality-section">
                <div className="section-title-row">
                  <div className="section-title">模型与朗读长度</div>
                  <span className="engine-badge">Breeze TTS 2</span>
                </div>
                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="set-tts-input-chars">单次朗读长度</label>
                    <span className="field-value" data-testid="tts-input-chars-value">{ttsInputChars} 字</span>
                  </div>
                  <input
                    id="set-tts-input-chars"
                    data-testid="tts-input-chars"
                    type="range"
                    min={80}
                    max={600}
                    step={10}
                    value={ttsInputChars}
                    onChange={(e) => setTtsInputChars(Number(e.target.value))}
                  />
                  <div className="range-marks">
                    <span>80 · 首字更快</span>
                    <span>300 · 均衡</span>
                    <span>600 · 更连贯</span>
                  </div>
                  <div className="speed-presets" aria-label="单次朗读长度预设">
                    {[
                      { v: 120, label: '120 字 · 秒回' },
                      { v: 300, label: '300 字 · 均衡' },
                      { v: 450, label: '450 字 · 自然' },
                      { v: 600, label: '600 字 · 连贯' },
                    ].map((p) => (
                      <button
                        key={p.v}
                        type="button"
                        className={`speed-chip ${Math.abs(ttsInputChars - p.v) < 10 ? 'active' : ''}`}
                        data-testid={`tts-input-chars-preset-${p.v}`}
                        onClick={() => setTtsInputChars(p.v)}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                  <p className="field-hint">
                    每次送入 Breeze 的文本越长，语气、停顿和对话感越连贯，但第一段出声会稍慢；越短则首字响应更快。默认 300 字，范围 80–600 字，保存后对下一次朗读立即生效（无需重启）。
                  </p>
                </div>
                <div className="field">
                  <div className="field-label-row">
                    <label>Breeze 模型档位</label>
                    <span className="field-value">{ttsModelQuality === 'f16' ? 'F16 参考级' : 'Q8_0 标准'}</span>
                  </div>
                  <div className="quality-choices" role="radiogroup" aria-label="Breeze 模型档位">
                    <button
                      type="button"
                      role="radio"
                      aria-checked={ttsModelQuality === 'q8_0'}
                      className={`quality-card ${ttsModelQuality === 'q8_0' ? 'active' : ''}`}
                      data-testid="tts-model-quality-q8"
                      onClick={() => setTtsModelQuality('q8_0')}
                    >
                      <strong>Q8_0 标准版（默认）</strong>
                      <span>3.57 GB · 约 4 GB 显存 · 官方推荐，速度与音质最均衡，8GB 显卡稳定运行</span>
                    </button>
                    <button
                      type="button"
                      role="radio"
                      aria-checked={ttsModelQuality === 'f16'}
                      className={`quality-card ${ttsModelQuality === 'f16' ? 'active' : ''}`}
                      data-testid="tts-model-quality-f16"
                      disabled={!localModelsStatus?.f16_model?.installed}
                      onClick={() => setTtsModelQuality('f16')}
                    >
                      <strong>F16 参考级{localModelsStatus?.f16_model?.installed ? '' : '（未下载）'}</strong>
                      <span>5.85 GB · 约 6–7 GB 显存 · 不做量化，音质最细腻；8GB 显卡自动启用省显存模式，12GB 以上更宽裕</span>
                    </button>
                  </div>
                  {!localModelsStatus?.f16_model?.installed && (
                    <p className="field-hint">
                      {localModelsStatus?.installed?.breeze
                        ? 'F16 模型尚未下载：在上方「本地模型 → F16 参考级音质」点击下载，完成后会自动切换到 F16。'
                        : 'F16 模型尚未下载：先在上方「本地模型」安装 Breeze TTS 2 标准版，再下载 F16 参考级音质。'}
                    </p>
                  )}
                  {localModelsStatus?.f16_model?.installed && ttsModelQuality === 'f16' && (
                    <p className="field-hint" data-testid="tts-model-f16-hint">
                      已选 F16：保存后会自动重启本地语音引擎并加载 F16 权重。8GB 显卡会自动启用省显存模式（文本编码器放 CPU），实测可运行；12GB 以上显卡全速运行更宽裕，如遇异常可切回 Q8_0。
                    </p>
                  )}
                  {localModelsStatus?.f16_model?.installed && ttsModelQuality !== 'f16' && (
                    <p className="field-hint" data-testid="tts-model-q8-hint">
                      F16 权重已安装，可随时切换为参考级音质；日常使用 Q8_0 更省显存、加载更快。
                    </p>
                  )}
                </div>
              </section>
                </>
              )}

              {ttsEngine === 'system' && (
                <section className="settings-section system-tts-section" data-testid="system-tts-config">
                  <div className="section-title-row">
                    <div className="section-title">
                      <Laptop size={15} strokeWidth={1.8} />
                      Windows 系统语音
                    </div>
                    <span className="engine-badge">轻量本地 · 超低占用</span>
                  </div>
                  <p className="field-hint">
                    直接调用 Windows 内置语音合成（SAPI），不启动 Breeze TTS 2 大模型，几乎不占内存和显存，非常适合轻薄本；断网也能用。语速滑块与下方设置同样生效。
                  </p>
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="set-tts-system-voice">系统音色</label>
                      <button
                        type="button"
                        className="link-btn"
                        data-testid="system-voices-refresh"
                        onClick={() => void handleLoadSystemVoices()}
                        disabled={systemVoicesState.loading}
                      >
                        {systemVoicesState.loading ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} strokeWidth={1.9} />}
                        刷新系统音色
                      </button>
                    </div>
                    {systemVoicesState.loading ? (
                      <div className="balance-loading">
                        <Loader2 size={14} className="spin" />
                        <span>正在读取 Windows 已安装的语音包…</span>
                      </div>
                    ) : (
                      <select
                        id="set-tts-system-voice"
                        className="select select-full"
                        data-testid="tts-system-voice"
                        value={ttsSystemVoice}
                        onChange={(e) => setTtsSystemVoice(e.target.value)}
                      >
                        <option value="">
                          自动选择（优先中文语音{config.tts_system_voice ? `，当前保存：${config.tts_system_voice}` : ''}）
                        </option>
                        {systemVoices.map((v) => (
                          <option key={v.name} value={v.name}>
                            {v.name} · {v.culture}
                            {v.gender ? ` · ${v.gender}` : ''}
                          </option>
                        ))}
                      </select>
                    )}
                    {systemVoices.length === 0 && !systemVoicesState.loading && (
                      <p className="field-hint">
                        {systemVoicesState.message || '未读取到系统音色。中文 Windows 通常自带 Microsoft Huihui（zh-CN），可在「设置 → 时间和语言 → 语音」中安装更多语音包。'}
                      </p>
                    )}
                    {systemVoices.length > 0 && (
                      <p className="field-hint">
                        共 {systemVoices.length} 个系统音色，优先选择中文（zh-CN）；英文音色读中文会不自然。
                      </p>
                    )}
                  </div>
                  <div className="test-row">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      data-testid="tts-engine-preview"
                      onClick={() => handleEnginePreview()}
                      disabled={loadingPreviewId === ENGINE_PREVIEW_ID}
                    >
                      {loadingPreviewId === ENGINE_PREVIEW_ID ? (
                        <Loader2 size={15} className="spin" />
                      ) : previewingId === ENGINE_PREVIEW_ID ? (
                        <Square size={14} strokeWidth={1.9} />
                      ) : (
                        <Play size={15} strokeWidth={1.9} />
                      )}
                      {loadingPreviewId === ENGINE_PREVIEW_ID
                        ? '合成中…'
                        : previewingId === ENGINE_PREVIEW_ID
                          ? '停止试听'
                          : '试听当前系统音色'}
                    </button>
                    <span className="field-hint">按当前选择与语速即时试听，无需先保存。</span>
                  </div>
                </section>
              )}

              {ttsEngine === 'api' && (
                <section className="settings-section speech-api-section" data-testid="tts-api-config">
                  <div className="section-title-row">
                    <div className="section-title">
                      <Cloud size={15} strokeWidth={1.8} />
                      API 语音合成
                    </div>
                    <span className="engine-badge">OpenAI 兼容 /audio/speech</span>
                  </div>
                  <div className="field">
                    <label htmlFor="set-tts-base">API 地址（Base URL）</label>
                    <input
                      id="set-tts-base"
                      type="text"
                      spellCheck={false}
                      value={ttsApiBaseUrl}
                      onChange={(e) => {
                        setTtsApiBaseUrl(e.target.value);
                        setTtsApiTest({ status: 'idle' });
                      }}
                      placeholder="留空则复用上方对话 API 的地址与 Key，例如 https://api.openai.com/v1"
                    />
                    <p className="field-hint">
                      填写 OpenAI 兼容根地址（通常以 /v1 结尾），会自动补全 /audio/speech；单独填写其他地址时不会沿用对话 API 的 Key。对话使用 Anthropic 原生协议时需单独配置。
                    </p>
                  </div>
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="set-tts-key">API Key</label>
                      {config.has_tts_api_key && (
                        <span className="key-status ok">已保存 {config.tts_api_key_hint}</span>
                      )}
                    </div>
                    <div className="input-wrap">
                      <input
                        id="set-tts-key"
                        type={ttsApiKeyVisible ? 'text' : 'password'}
                        value={ttsApiKeyInput}
                        autoComplete="off"
                        spellCheck={false}
                        onChange={(e) => {
                          setTtsApiKeyInput(e.target.value);
                          setClearTtsKey(false);
                          setTtsApiTest({ status: 'idle' });
                        }}
                        placeholder={
                          clearTtsKey
                            ? '保存后将清除已保存的 Key'
                            : config.has_tts_api_key
                              ? '已保存，如需更换请输入新的 Key（留空保持不变）'
                              : '与对话 API 相同时可留空'
                        }
                      />
                      <button
                        type="button"
                        className="input-icon-btn"
                        title={ttsApiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                        aria-label={ttsApiKeyVisible ? '隐藏 API Key' : '显示 API Key'}
                        onClick={() => setTtsApiKeyVisible((v) => !v)}
                      >
                        {ttsApiKeyVisible ? <EyeOff size={16} /> : <Eye size={16} />}
                      </button>
                    </div>
                    {config.has_tts_api_key && (
                      <div className="key-clear-row">
                        <button
                          type="button"
                          className="link-btn link-danger"
                          onClick={() => {
                            setClearTtsKey((v) => !v);
                            setTtsApiKeyInput('');
                          }}
                        >
                          <Trash2 size={13} strokeWidth={1.8} />
                          {clearTtsKey ? '取消清除' : '清除已保存的合成 API Key'}
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="field-row">
                    <div className="field">
                      <label htmlFor="set-tts-model">合成模型</label>
                      <input
                        id="set-tts-model"
                        type="text"
                        spellCheck={false}
                        value={ttsApiModel}
                        onChange={(e) => {
                          setTtsApiModel(e.target.value);
                          setTtsApiTest({ status: 'idle' });
                        }}
                        placeholder="tts-1"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="set-tts-voice">音色（voice）</label>
                      <input
                        id="set-tts-voice"
                        type="text"
                        spellCheck={false}
                        value={ttsApiVoice}
                        onChange={(e) => {
                          setTtsApiVoice(e.target.value);
                          setTtsApiTest({ status: 'idle' });
                        }}
                        placeholder="alloy"
                      />
                    </div>
                    <div className="field">
                      <label htmlFor="set-tts-format">返回格式</label>
                      <select
                        id="set-tts-format"
                        className="select select-full"
                        value={ttsApiFormat}
                        onChange={(e) => {
                          setTtsApiFormat(e.target.value === 'mp3' ? 'mp3' : 'wav');
                          setTtsApiTest({ status: 'idle' });
                        }}
                      >
                        <option value="wav">wav（推荐）</option>
                        <option value="mp3">mp3</option>
                      </select>
                    </div>
                  </div>
                  <p className="field-hint">
                    常见模型如 tts-1、tts-1-hd、gpt-4o-mini-tts；常见音色如 alloy、nova、shimmer、echo、onyx、sage。服务商不支持时可在音色框填写其专属音色名。
                  </p>
                  <div className="test-row">
                    <button
                      type="button"
                      className="btn btn-ghost"
                      data-testid="tts-engine-preview"
                      onClick={() => handleEnginePreview()}
                      disabled={loadingPreviewId === ENGINE_PREVIEW_ID}
                    >
                      {loadingPreviewId === ENGINE_PREVIEW_ID ? (
                        <Loader2 size={15} className="spin" />
                      ) : previewingId === ENGINE_PREVIEW_ID ? (
                        <Square size={14} strokeWidth={1.9} />
                      ) : (
                        <Play size={15} strokeWidth={1.9} />
                      )}
                      {loadingPreviewId === ENGINE_PREVIEW_ID
                        ? '合成中…'
                        : previewingId === ENGINE_PREVIEW_ID
                          ? '停止试听'
                          : '试听 API 语音'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      data-testid="test-tts-api-btn"
                      onClick={() => void handleTestTtsApi()}
                      disabled={ttsApiTest.status === 'testing'}
                    >
                      {ttsApiTest.status === 'testing' ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} strokeWidth={1.8} />}
                      测试连接
                    </button>
                    <span className="field-hint">试听与测试均使用当前表单填写内容，不需要先保存。</span>
                  </div>
                  {ttsApiTest.status === 'ok' && (
                    <div className="test-result test-ok" data-testid="tts-api-test-result">
                      <CheckCircle2 size={15} strokeWidth={1.9} />
                      <span>{ttsApiTest.message}</span>
                    </div>
                  )}
                  {ttsApiTest.status === 'fail' && (
                    <div className="test-result test-fail" data-testid="tts-api-test-result">
                      <AlertCircle size={15} strokeWidth={1.9} />
                      <span>{ttsApiTest.message}</span>
                    </div>
                  )}
                </section>
              )}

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
                    <strong>全双工语音（随时开口打断）</strong>
                    <span>通话中麦克风持续聆听：助手思考、说话、操作电脑或识别时，直接开口即可打断并继续说，短促的「停」「等等」也能识别。建议佩戴耳机或使用带回声消除的麦克风；关闭后仍可点击光球或「打断」。</span>
                  </div>
                  <Switch checked={callBargeIn} onChange={setCallBargeIn} label="全双工语音" />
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

          {tab === 'agent' && (
            <AgentTerminalSettings
              config={config}
              engine={agentEngine}
              onEngineChange={setAgentEngine}
              workspace={agentWorkspace}
              onWorkspaceChange={setAgentWorkspace}
              customCommand={agentCommandCustom}
              onCustomCommandChange={setAgentCommandCustom}
              agentTimeout={agentTimeoutSec}
              onAgentTimeoutChange={setAgentTimeoutSec}
              terminalShell={terminalShell}
              onTerminalShellChange={setTerminalShell}
              terminalCwd={terminalCwd}
              onTerminalCwdChange={setTerminalCwd}
              terminalAiEnabled={terminalAiEnabled}
              onTerminalAiEnabledChange={setTerminalAiEnabled}
              terminalTimeout={terminalTimeoutSec}
              onTerminalTimeoutChange={setTerminalTimeoutSec}
              onShowToast={onShowToast}
            />
          )}
          {tab === 'general' && (
            <>
              <section className="settings-section appearance-section">
                <div className="section-title">外观定制</div>

                <div className="appearance-block appearance-block-tight">
                  <div className="appearance-label-row">
                    <div className="appearance-block-head">
                      <strong>主题</strong>
                      <span>浅色通透或深色沉浸，可与下方任意风格、配色叠加。</span>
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
                </div>

                <div className="appearance-block">
                  <div className="appearance-block-head">
                    <strong>整体风格</strong>
                    <span>改变圆角、边框、阴影与字体气质，可与任意配色叠加。</span>
                  </div>
                  <div className="appearance-style-grid" role="group" aria-label="整体风格">
                    {UI_STYLE_PRESETS.map((s) => (
                      <button
                        type="button"
                        key={s.id}
                        aria-pressed={appUiStyle === s.id}
                        className={`appearance-style-card ${appUiStyle === s.id ? 'active' : ''}`}
                        onClick={() => setAppUiStyle(s.id)}
                      >
                        <span className={`style-thumb style-thumb-${s.id}`} aria-hidden="true">
                          <i />
                          <i />
                          <i />
                        </span>
                        <strong>{s.name}</strong>
                        <em>{s.desc}</em>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="appearance-block">
                  <div className="appearance-block-head">
                    <strong>整体配色</strong>
                    <span>为整个界面换一套色调：底色、侧栏、卡片与文字都会同步协调变化。</span>
                  </div>
                  <div className="appearance-palette-grid" role="group" aria-label="整体配色">
                    {PALETTE_PRESETS.map((p) => {
                      const swatchTone = p.id === 'custom' ? appTone || '#5b8def' : p.tone;
                      return (
                        <button
                          type="button"
                          key={p.id}
                          aria-pressed={appPalette === p.id}
                          className={`appearance-palette-card ${appPalette === p.id ? 'active' : ''}`}
                          onClick={() => setAppPalette(p.id)}
                        >
                          {p.id === 'mono' ? (
                            <span className="palette-swatch palette-swatch-mono" aria-hidden="true" />
                          ) : (
                            <span
                              className="palette-swatch"
                              aria-hidden="true"
                              style={{
                                background: `linear-gradient(135deg, color-mix(in srgb, ${swatchTone} 26%, #ffffff), color-mix(in srgb, ${swatchTone} 66%, #ffffff) 52%, color-mix(in srgb, ${swatchTone} 82%, #000000))`,
                              }}
                            />
                          )}
                          <strong>{p.name}</strong>
                          <em>{p.desc}</em>
                        </button>
                      );
                    })}
                  </div>
                  {appPalette === 'custom' && (
                    <div className="appearance-inline-color">
                      <label htmlFor="set-tone-color">自定义整体色调</label>
                      <input id="set-tone-color" type="color" value={appTone} onChange={(e) => setAppTone(e.target.value)} />
                      <span className="appearance-color-code">{appTone.toUpperCase()}</span>
                      <span className="appearance-hint-inline">浅色主题生成柔和同色底，深色主题生成同色系夜幕。</span>
                    </div>
                  )}
                </div>

                <div className="appearance-block">
                  <div className="appearance-block-head">
                    <strong>强调色</strong>
                    <span>用于发送按钮、选中态、开关与关键高亮。</span>
                  </div>
                  <div className="appearance-accent-row" role="group" aria-label="强调色">
                    {ACCENT_PRESETS.map((a) => {
                      const selected = appAccent === a.color;
                      return (
                        <button
                          type="button"
                          key={a.id}
                          title={a.name}
                          aria-label={`强调色：${a.name}`}
                          aria-pressed={selected}
                          className={`accent-dot ${a.id === 'mono' ? 'accent-dot-mono' : ''} ${selected ? 'active' : ''}`}
                          style={a.color ? { background: a.color } : undefined}
                          onClick={() => setAppAccent(a.color)}
                        >
                          {selected && <Check size={13} strokeWidth={2.6} />}
                        </button>
                      );
                    })}
                    <label
                      className={`accent-custom ${appAccent && !ACCENT_PRESETS.some((a) => a.color === appAccent) ? 'active' : ''}`}
                      title="自定义强调色"
                    >
                      <input
                        type="color"
                        aria-label="自定义强调色"
                        value={appAccent || '#4f6ef7'}
                        onChange={(e) => setAppAccent(e.target.value)}
                      />
                      <span
                        className="accent-custom-swatch"
                        style={{
                          background:
                            appAccent ||
                            'conic-gradient(from 40deg, #4f6ef7, #8b5cf6, #e2558a, #d98b12, #0d9488, #4f6ef7)',
                        }}
                      />
                      <span>自定义</span>
                    </label>
                  </div>
                  <div className="appearance-accent-current">
                    <span>当前强调色</span>
                    <strong>{appAccent ? appAccent.toUpperCase() : '经典黑白（随主题自动反色）'}</strong>
                  </div>
                </div>

                <div className="appearance-block">
                  <div className="appearance-block-head">
                    <strong>自定义背景图片</strong>
                    <span>支持 JPG / PNG / WebP，自动压缩到 1920px 内；可叠加模糊、暗化与玻璃材质。</span>
                  </div>
                  <div className="appearance-bg-editor">
                    <div className="appearance-bg-thumb">
                      {appBgImage ? (
                        <>
                          <img
                            src={appBgImage}
                            alt="背景图片预览"
                            style={{ filter: `blur(${Math.min(14, appBgBlur * 0.3).toFixed(1)}px)` }}
                          />
                          <span className="appearance-bg-veil" style={{ opacity: appBgDim / 100 }} />
                        </>
                      ) : (
                        <div className="appearance-bg-empty">
                          <ImageIcon size={22} strokeWidth={1.6} />
                          <span>还没有背景图片</span>
                        </div>
                      )}
                      {appBgImage && <span className="appearance-bg-badge">已载入</span>}
                    </div>
                    <div className="appearance-bg-side">
                      <div className="appearance-bg-buttons">
                        <input
                          ref={bgFileInputRef}
                          type="file"
                          accept="image/png,image/jpeg,image/webp"
                          className="visually-hidden-input"
                          onChange={(e) => void handleBgFileChange(e)}
                        />
                        <button
                          type="button"
                          className="btn btn-ghost btn-small"
                          disabled={appearanceBusy}
                          onClick={() => bgFileInputRef.current?.click()}
                        >
                          {appearanceBusy ? <Loader2 size={14} className="spin" /> : <Upload size={14} />}
                          {appearanceBusy ? '正在处理…' : appBgImage ? '更换图片' : '选择图片'}
                        </button>
                        {appBgImage && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-small"
                            disabled={appearanceBusy}
                            onClick={() => setAppBgImage('')}
                          >
                            <Trash2 size={14} />
                            移除背景
                          </button>
                        )}
                      </div>
                      {appearanceError && (
                        <p className="appearance-error" role="alert">
                          {appearanceError}
                        </p>
                      )}
                      <div className="appearance-slider-row">
                        <div className="appearance-slider-text">
                          <strong>背景模糊</strong>
                          <span>柔化背景细节，让文字更清晰</span>
                        </div>
                        <div className="appearance-slider-control">
                          <input
                            type="range"
                            min={0}
                            max={40}
                            step={1}
                            value={appBgBlur}
                            disabled={!appBgImage}
                            aria-label="背景模糊"
                            onChange={(e) => setAppBgBlur(Number(e.target.value))}
                          />
                          <em>{Math.round(appBgBlur)}px</em>
                        </div>
                      </div>
                      <div className="appearance-slider-row">
                        <div className="appearance-slider-text">
                          <strong>背景暗化</strong>
                          <span>压暗背景，提升前景可读性</span>
                        </div>
                        <div className="appearance-slider-control">
                          <input
                            type="range"
                            min={0}
                            max={80}
                            step={1}
                            value={appBgDim}
                            disabled={!appBgImage}
                            aria-label="背景暗化"
                            onChange={(e) => setAppBgDim(Number(e.target.value))}
                          />
                          <em>{Math.round(appBgDim)}%</em>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                <div className="appearance-block">
                  <div className="appearance-block-head">
                    <strong>界面材质</strong>
                    <span>毛玻璃柔焦透出背景；液态玻璃加入流动高光、折射边缘与通透景深。</span>
                  </div>
                  <div className="appearance-glass-grid" role="group" aria-label="界面材质">
                    {GLASS_PRESETS.map((g) => (
                      <button
                        type="button"
                        key={g.id}
                        aria-pressed={appGlassMode === g.id}
                        className={`appearance-glass-card ${appGlassMode === g.id ? 'active' : ''}`}
                        onClick={() => setAppGlassMode(g.id)}
                      >
                        <span className={`glass-thumb glass-thumb-${g.id}`} aria-hidden="true">
                          <i />
                          <i />
                        </span>
                        <strong>{g.name}</strong>
                        <em>{g.desc}</em>
                      </button>
                    ))}
                  </div>
                  <div className="appearance-slider-row appearance-slider-wide">
                    <div className="appearance-slider-text">
                      <strong>玻璃强度</strong>
                      <span>控制模糊程度与通透层次</span>
                    </div>
                    <div className="appearance-slider-control">
                      <input
                        type="range"
                        min={0}
                        max={100}
                        step={1}
                        value={appGlassStrength}
                        disabled={appGlassMode === 'off'}
                        aria-label="玻璃强度"
                        onChange={(e) => setAppGlassStrength(Number(e.target.value))}
                      />
                      <em>{Math.round(appGlassStrength)}%</em>
                    </div>
                  </div>
                </div>

                <div className="appearance-footer-row">
                  <span className="appearance-preview-note">
                    <Sparkles size={14} />
                    修改会立即预览；点击底部「保存设置」永久生效，关闭设置则自动还原。
                  </span>
                  <button type="button" className="btn btn-ghost btn-small" onClick={resetAppearanceDraft}>
                    <RotateCcw size={14} />
                    恢复默认外观
                  </button>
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
                    一款简约黑白风格的语音聊天桌面应用：支持 DeepSeek、OpenAI、Anthropic Claude、Gemini、OpenRouter、硅基流动等 20+ 服务商及自定义 API。语音合成支持 Breeze TTS 2 本地高质、Windows 系统语音轻量本地、OpenAI 兼容 API 三种模式；语音识别支持 SenseVoice 本地与 OpenAI 兼容 API 两种模式，可按设备自由组合。
                  </p>
                  <p className="about-note">
                    对话功能需要联网并消耗所选服务商的 API 额度；本地语音识别与朗读不消耗网络或额度；使用 API 语音合成/识别时由对应服务商计费。
                  </p>
                  <div className="about-links">
                    {provider === 'deepseek' && (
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
                    )}
                    <span className="about-env">{backendInfo?.isPackaged ? '安装版' : '开发版'}</span>
                  </div>
                </div>
              </section>
            </>
          )}
          </div>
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