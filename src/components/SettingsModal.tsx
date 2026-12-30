import { type ChangeEvent, useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Brain,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  FolderOpen,
  KeyRound,
  Loader2,
  Moon,
  Pencil,
  Pin,
  Play,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Sun,
  Trash2,
  Upload,
  UserRound,
  Volume2,
  X,
} from 'lucide-react';
import type {
  ApiProtocol,
  ApiProvider,
  BackendConfig,
  BackendInfo,
  ConfigResponse,
  FetchedModel,
  MemoryItem,
  MemoryLimits,
  MemoryStats,
  ModelPreset,
  Persona,
  PersonaLimits,
  PersonaPayload,
  PersonaStats,
  Theme,
  VoiceOption,
  VoiceStyle,
} from '../types';
import { backend } from '../lib/backend';
import { decodeReferenceAudioFile, getAudioContext, type DecodedReferenceAudio } from '../lib/audio';
import { findPreset, formatDuration, languageLabel } from '../lib/format';
import { Logo } from './Logo';

export type SettingsTab = 'api' | 'persona' | 'voice' | 'general';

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
    };
    if (apiKeyInput.trim()) payload.api_key = apiKeyInput.trim();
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
      };
      if (apiKeyInput.trim()) patch.api_key = apiKeyInput.trim();
      const resp = await backend.updateConfig(patch);
      onSaved(resp);
      setApiKeyInput('');
      setApiKeyVisible(false);
      setConfirmClearKey(false);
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
          <button type="button" role="tab" aria-selected={tab === 'persona'} className={`settings-tab ${tab === 'persona' ? 'active' : ''}`} onClick={() => changeTab('persona')}>
            <Brain size={15} strokeWidth={1.8} />
            人设与记忆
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
                    一款简约黑白风格的语音聊天桌面应用：支持 DeepSeek、OpenAI、Anthropic Claude、Gemini、OpenRouter、硅基流动等 20+ 服务商及自定义 API，语音识别（SenseVoice）与语音合成（Breeze TTS 2）模型随安装包内置，完全在本机离线运行。
                  </p>
                  <p className="about-note">
                    对话功能需要联网并消耗所选服务商的 API 额度；本地语音识别与朗读不消耗网络或额度。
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