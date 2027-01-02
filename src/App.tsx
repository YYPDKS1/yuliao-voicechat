import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Bot, Brain, FileText, Loader2, PanelLeftOpen, RefreshCw, UserRound } from 'lucide-react';
import { ApiError, backend } from './lib/backend';
import { unlockAudio } from './lib/audio';
import {
  clearConversationStorage,
  loadActiveId,
  loadConversations,
  loadTheme,
  saveActiveId,
  saveConversations,
  saveTheme,
} from './lib/storage';
import { titleFromText, uid } from './lib/format';
import { startMotion } from './lib/motion';
import { applyAppearance, appearanceFromConfig } from './lib/appearance';
import { agentDisplayName } from './lib/agents';
import { flattenServerSteps, mergeLiveSearchCall, normalizeAnnotations, webSearchSupported } from './lib/search';
import { useRecorder } from './hooks/useRecorder';
import { useCallAudio } from './hooks/useCallAudio';
import { useSpeech } from './hooks/useSpeech';
import type {
  AppearanceSettings,
  ApiProvider,
  BackendConfig,
  ChatMessage,
  ChatStats,
  ComputerPreview,
  ComputerStep,
  ConfigResponse,
  Conversation,
  HealthResponse,
  MemoryItem,
  MemoryStats,
  MouseChannelState,
  ModelPreset,
  SettingsTabType,
  ToastItem,
  Theme,
  VoiceCallPhase,
  WSMessage,
} from './types';
import { Sidebar, type EngineStatus } from './components/Sidebar';
import { WindowControls } from './components/WindowControls';
import { ModelMenu } from './components/ModelMenu';
import { MessageList } from './components/MessageList';
import { EmptyState } from './components/EmptyState';
import { Composer } from './components/Composer';
import { KeyDialog } from './components/KeyDialog';
import { SettingsModal } from './components/SettingsModal';
import { Toasts } from './components/Toasts';
import { VoiceCallOverlay } from './components/VoiceCallOverlay';
import { ComputerModeDialog } from './components/ComputerModeDialog';
import { ComputerDock } from './components/ComputerDock';
import { TerminalPanel } from './components/TerminalPanel';
import { Logo } from './components/Logo';

function normalizeChatStats(raw: unknown): ChatStats | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const r = raw as Record<string, unknown>;
  const num = (key: string): number => (typeof r[key] === 'number' && Number.isFinite(r[key] as number) ? (r[key] as number) : 0);
  const nullableNum = (key: string): number | null =>
    typeof r[key] === 'number' && Number.isFinite(r[key] as number) ? (r[key] as number) : null;
  const rate = nullableNum('cache_hit_rate');
  return {
    elapsed_ms: num('elapsed_ms'),
    gen_ms: num('gen_ms'),
    ttft_ms: nullableNum('ttft_ms'),
    output_chars: num('output_chars'),
    output_tokens: num('output_tokens'),
    tokens_per_sec: num('tokens_per_sec'),
    speed_source: r.speed_source === 'actual' || r.speed_source === 'estimate' ? r.speed_source : 'none',
    prompt_tokens: num('prompt_tokens'),
    completion_tokens: num('completion_tokens'),
    reasoning_tokens: num('reasoning_tokens'),
    total_tokens: num('total_tokens'),
    cache_hit_tokens: num('cache_hit_tokens'),
    cache_miss_tokens: num('cache_miss_tokens'),
    cache_total_tokens: num('cache_total_tokens'),
    cache_hit_rate: rate,
    has_cache_data: Boolean(r.has_cache_data),
    rounds: num('rounds'),
    final: Boolean(r.final),
  };
}

function providerForConfig(cfg: BackendConfig | null | undefined, providers?: ApiProvider[]): ApiProvider | undefined {
  if (!cfg) return undefined;
  return providers?.find((p) => p.id === (cfg.provider || 'deepseek'));
}

function providerShortName(cfg: BackendConfig | null | undefined, providers?: ApiProvider[]): string {
  const provider = providerForConfig(cfg, providers);
  if (provider) {
    if (provider.id === 'custom') return '自定义 API';
    return provider.name.split('（')[0].trim();
  }
  if (!cfg || cfg.provider === 'deepseek') return 'DeepSeek';
  if (cfg.provider === 'custom') return '自定义 API';
  return 'AI 服务';
}

function isApiReady(cfg: BackendConfig | null | undefined, providers?: ApiProvider[]): boolean {
  if (!cfg) return false;
  if (cfg.has_api_key) return true;
  const provider = providerForConfig(cfg, providers);
  if (provider) return !provider.key_required;
  return false;
}

function modelSupportsVision(
  model: string,
  thinking: boolean,
  presets?: ModelPreset[],
  provider = 'deepseek',
  protocol = 'openai',
): boolean {
  if (protocol === 'anthropic') return true;
  if (provider !== 'deepseek') return true;
  const preset = presets?.find((p) => p.model === model && p.thinking === thinking);
  if (preset?.vision !== undefined) return preset.vision;
  if (/deepseek/i.test(model)) return /flash|vision|vl/i.test(model);
  return true;
}

interface InternalStream {
  requestId: string;
  convId: string;
  msgId: string;
  accumulatedContent: string;
  accumulatedReasoning: string;
}

interface ToastOptions {
  tone?: 'default' | 'error';
  actionLabel?: string;
  onAction?: () => void;
  duration?: number;
}

type SettingsTab = SettingsTabType;

function sortConversations(list: Conversation[]): Conversation[] {
  return [...list].sort((a, b) => b.updatedAt - a.updatedAt);
}

function parseMouseStates(raw: unknown): MouseChannelState[] {
  if (!Array.isArray(raw)) return [];
  const out: MouseChannelState[] = [];
  for (const item of raw.slice(0, 40)) {
    if (!item || typeof item !== 'object') continue;
    const m = item as Record<string, unknown>;
    const id = typeof m.id === 'string' ? m.id : '';
    if (!id) continue;
    const role = m.role === 'main' ? 'main' : 'sub';
    out.push({
      id,
      index: Number(m.index) || 0,
      role,
      label: typeof m.label === 'string' && m.label ? m.label : role === 'main' ? '主鼠标' : id,
      color: typeof m.color === 'string' && /^#[0-9a-fA-F]{3,8}$/.test(m.color) ? m.color : role === 'main' ? '#111111' : '#2563eb',
      x: Number.isFinite(Number(m.x)) ? Number(m.x) : 0,
      y: Number.isFinite(Number(m.y)) ? Number(m.y) : 0,
      busy: !!m.busy,
      pressed: Array.isArray(m.pressed) ? m.pressed.map(String) : [],
      lastAction: typeof m.lastAction === 'string' ? m.lastAction : undefined,
      updatedAt: Number(m.updatedAt) || undefined,
    });
  }
  return out;
}

export default function App() {
  // ------------------------------------------------------------ modal / boot state
  const [phase, setPhase] = useState<'booting' | 'ready' | 'error'>('booting');
  const [bootError, setBootError] = useState('');
  const [configResp, setConfigResp] = useState<ConfigResponse | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [backendExited, setBackendExited] = useState<{ code: number | null } | null>(null);

  // ------------------------------------------------------------ app state
  const [conversations, setConversations] = useState<Conversation[]>(() => loadConversations());
  const [activeId, setActiveId] = useState<string | null>(() => loadActiveId());
  const [theme, setTheme] = useState<Theme>(() => loadTheme());
  const [appearancePreview, setAppearancePreview] = useState<AppearanceSettings | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [input, setInput] = useState('');
  const [stream, setStream] = useState<InternalStream | null>(null);
  const [pinSignal, setPinSignal] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  // ------------------------------------------------------------ computer mode (see screen + control PC)
  const [computerMode, setComputerMode] = useState(false);
  const [computerDialogOpen, setComputerDialogOpen] = useState(false);
  const [computerPreview, setComputerPreview] = useState<ComputerPreview | null>(null);

  // ------------------------------------------------------------ integrated terminal panel (2.8.0)
  const [terminalOpen, setTerminalOpen] = useState(false);

  // ------------------------------------------------------------ immersive voice call
  const [callPhase, setCallPhase] = useState<VoiceCallPhase>('off');
  const [callUserText, setCallUserText] = useState('');
  const [callAssistantText, setCallAssistantText] = useState('');
  const [callNotice, setCallNotice] = useState('');
  const [callSearching, setCallSearching] = useState('');
  const [callError, setCallError] = useState('');

  // ------------------------------------------------------------ dialogs
  const [keyDialogOpen, setKeyDialogOpen] = useState(false);
  const [keySaving, setKeySaving] = useState(false);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>('api');

  // ------------------------------------------------------------ refs (synchronous mirrors)
  const conversationsRef = useRef<Conversation[]>(conversations);
  const activeIdRef = useRef<string | null>(activeId);
  const configRef = useRef<BackendConfig | null>(null);
  const healthRef = useRef<HealthResponse | null>(null);
  const streamRef = useRef<InternalStream | null>(null);
  const settingsOpenRef = useRef(false);
  const keyDialogOpenRef = useRef(false);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const transcriptTokenRef = useRef(0);
  const chatSeqRef = useRef(0);
  const toastSeqRef = useRef(0);
  const keyPromptShownRef = useRef(false);
  const eventRef = useRef<(msg: WSMessage) => void>(() => {});
  const connectionRef = useRef<(connected: boolean) => void>(() => {});
  const sendRef = useRef<(text: string, opts?: { fromVoice?: boolean; fromCall?: boolean }) => boolean>(() => false);
  const speakRef = useRef<(text: string, msgId: string, rate?: number) => void>(() => {});
  const speechStopRef = useRef<() => void>(() => {});
  const showToastRef = useRef<(message: string, options?: ToastOptions) => void>(() => {});
  const stopGeneratingRef = useRef<() => void>(() => {});

  // Synchronous mirrors for the call state machine.
  const callPhaseRef = useRef<VoiceCallPhase>('off');
  const callTargetMsgRef = useRef<string | null>(null);
  const callNoticeTimerRef = useRef<number | null>(null);
  const callRelistenTimerRef = useRef<number | null>(null);
  const startCallListeningRef = useRef<(keepNotice?: boolean) => void>(() => {});
  const handleCallAudioRef = useRef<(wavBase64: string) => void>(() => {});
  const callRelistenRef = useRef<(notice: string, delayMs: number) => void>(() => {});
  const endCallRef = useRef<() => void>(() => {});
  const callAudioStopRef = useRef<() => void>(() => {});
  const callSpeechStartedRef = useRef(false);
  const handleCallBargeInRef = useRef<() => void>(() => {});
  const computerModeRef = useRef(false);
  const computerBusyRef = useRef(false);
  const abortComputerRef = useRef<() => void>(() => {});

  // Mirror the computer-mode virtual mouse channels onto a transparent desktop overlay.
  useEffect(() => {
    const bridge = window.voiceChat;
    if (!bridge?.updateMouseOverlay) return;
    if (!computerPreview || !computerPreview.running) {
      void bridge.updateMouseOverlay({ visible: false, mice: [] });
      return;
    }
    const subs = (computerPreview.mice ?? []).filter((m) => m.role === 'sub');
    if (!subs.length || !computerPreview.width || !computerPreview.height) {
      void bridge.updateMouseOverlay({ visible: false, mice: [] });
      return;
    }
    void bridge.updateMouseOverlay({
      visible: true,
      shotWidth: computerPreview.width,
      shotHeight: computerPreview.height,
      displayLeft: computerPreview.displayLeft ?? 0,
      displayTop: computerPreview.displayTop ?? 0,
      displayWidth: computerPreview.displayWidth ?? computerPreview.width,
      displayHeight: computerPreview.displayHeight ?? computerPreview.height,
      mice: subs.map((m) => ({
        id: m.id,
        role: m.role,
        label: m.label.replace('子鼠标 ', '子'),
        color: m.color,
        x: m.x,
        y: m.y,
        busy: !!m.busy,
        pressed: m.pressed ?? [],
      })),
    });
  }, [computerPreview]);

  useEffect(
    () => () => {
      void window.voiceChat?.updateMouseOverlay?.({ visible: false, mice: [] });
    },
    [],
  );

  const config = configResp?.config ?? null;
  const activeConversation = activeId ? conversations.find((c) => c.id === activeId) ?? null : null;
  const messages = activeConversation?.messages ?? [];

  // Keep mirrors in sync with the latest committed render values.
  conversationsRef.current = conversations;
  activeIdRef.current = activeId;
  configRef.current = config;
  healthRef.current = health;
  settingsOpenRef.current = settingsOpen;
  keyDialogOpenRef.current = keyDialogOpen;
  computerModeRef.current = computerMode;

  // ------------------------------------------------------------ helpers
  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const showToast = useCallback(
    (message: string, options: ToastOptions = {}) => {
      const id = ++toastSeqRef.current;
      const item: ToastItem = {
        id,
        message,
        tone: options.tone,
        actionLabel: options.actionLabel,
        onAction:
          options.actionLabel && options.onAction
            ? () => {
                dismissToast(id);
                options.onAction?.();
              }
            : undefined,
      };
      setToasts((prev) => [...prev.slice(-2), item]);
      const ttl = options.duration ?? (options.actionLabel ? 6000 : options.tone === 'error' ? 4800 : 3200);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, ttl);
    },
    [dismissToast],
  );
  showToastRef.current = showToast;

  const commitConversations = useCallback((updater: (prev: Conversation[]) => Conversation[]) => {
    const next = sortConversations(updater(conversationsRef.current));
    conversationsRef.current = next;
    setConversations(next);
  }, []);

  const commitActiveId = useCallback((id: string | null) => {
    activeIdRef.current = id;
    setActiveId(id);
  }, []);

  const applyConfigResponse = useCallback((resp: ConfigResponse) => {
    configRef.current = resp.config;
    setConfigResp(resp);
  }, []);

  const setStreamState = useCallback((next: InternalStream | null) => {
    streamRef.current = next;
    setStream(next);
  }, []);

  const updateMessage = useCallback(
    (convId: string, msgId: string, updater: (m: ChatMessage) => ChatMessage) => {
      commitConversations((prev) =>
        prev.map((c) => {
          if (c.id !== convId) return c;
          let changed = false;
          const nextMessages = c.messages.map((m) => {
            if (m.id !== msgId) return m;
            changed = true;
            return updater(m);
          });
          if (!changed) return c;
          return { ...c, messages: nextMessages, updatedAt: Date.now() };
        }),
      );
    },
    [commitConversations],
  );

  const removeMessage = useCallback(
    (convId: string, msgId: string) => {
      commitConversations((prev) =>
        prev.map((c) =>
          c.id === convId ? { ...c, messages: c.messages.filter((m) => m.id !== msgId), updatedAt: Date.now() } : c,
        ),
      );
    },
    [commitConversations],
  );

  // ------------------------------------------------------------ call helpers
  const clearCallTimers = useCallback(() => {
    if (callNoticeTimerRef.current !== null) {
      window.clearTimeout(callNoticeTimerRef.current);
      callNoticeTimerRef.current = null;
    }
    if (callRelistenTimerRef.current !== null) {
      window.clearTimeout(callRelistenTimerRef.current);
      callRelistenTimerRef.current = null;
    }
  }, []);

  const readCallPhase = useCallback((): VoiceCallPhase => callPhaseRef.current, []);

  const enterCallError = useCallback(
    (message: string) => {
      if (callPhaseRef.current === 'off') return;
      clearCallTimers();
      speechStopRef.current();
      callAudioStopRef.current();
      callSpeechStartedRef.current = false;
      callTargetMsgRef.current = null;
      callPhaseRef.current = 'error';
      setCallPhase('error');
      setCallError(message);
      setCallNotice('');
      setCallSearching('');
      setTranscribing(false);
    },
    [clearCallTimers],
  );

  // ------------------------------------------------------------ speech synthesis
  const speech = useSpeech(
    backend,
    (message) => {
      showToast(message, { tone: 'error' });
      if (callPhaseRef.current !== 'off') {
        const target = callTargetMsgRef.current;
        const s = streamRef.current;
        if (s && target && s.msgId === target) stopGeneratingRef.current();
        enterCallError(message);
      }
    },
    (messageId) => {
      if (callTargetMsgRef.current !== messageId) return;
      if (callPhaseRef.current === 'off') return;
      if (computerBusyRef.current) {
        // The computer-use agent is still working between narrations; wait for chat_done.
        if (callPhaseRef.current === 'speaking') {
          callPhaseRef.current = 'working';
          setCallPhase('working');
        }
        return;
      }
      if (callPhaseRef.current !== 'speaking') return;
      startCallListeningRef.current();
    },
  );
  speakRef.current = speech.speak;
  speechStopRef.current = speech.stop;

  // ------------------------------------------------------------ recording + ASR
  const handleRecordedAudio = useCallback(async (wavBase64: string) => {
    const token = ++transcriptTokenRef.current;
    setTranscribing(true);
    try {
      const res = await backend.transcribe(wavBase64);
      if (token !== transcriptTokenRef.current) return;
      const text = (res.text || '').trim();
      if (!text) {
        showToastRef.current('没有识别到说话内容，请靠近麦克风再试一次。', { tone: 'error' });
        return;
      }
      const cfg = configRef.current;
      if (!cfg) return;
      if (cfg.auto_send) {
        sendRef.current(text, { fromVoice: true });
      } else {
        setInput((prev) => (prev.trim() ? `${prev.trim()} ${text}` : text));
        window.setTimeout(() => inputRef.current?.focus(), 60);
        showToastRef.current('语音已转为文字，确认后可发送。');
      }
    } catch (err) {
      if (token === transcriptTokenRef.current) {
        const message = err instanceof ApiError ? err.message : (err as Error)?.message || '未知错误';
        showToastRef.current(`语音识别失败：${message}`, { tone: 'error' });
      }
    } finally {
      if (token === transcriptTokenRef.current) setTranscribing(false);
    }
  }, []);

  const recorder = useRecorder({
    autoStop: config?.auto_stop ?? true,
    onAudio: (wavBase64) => {
      if (callPhaseRef.current !== 'off') {
        handleCallAudioRef.current(wavBase64);
      } else {
        void handleRecordedAudio(wavBase64);
      }
    },
    onError: (message) => {
      if (callPhaseRef.current !== 'off') {
        enterCallError(message);
        showToast(message, { tone: 'error' });
        return;
      }
      const canOpenSound = !!window.voiceChat?.openSoundSettings;
      showToast(message, {
        tone: 'error',
        actionLabel: canOpenSound ? '打开声音设置' : undefined,
        onAction: canOpenSound ? () => void window.voiceChat?.openSoundSettings() : undefined,
      });
    },
    onTooShort: () => {
      if (callPhaseRef.current !== 'off') {
        callRelistenRef.current('说话时间太短，请再说一次。', 520);
      } else {
        showToastRef.current('录音时间太短，请再试一次。');
      }
    },
    maxDurationSec: 60,
    silenceMs: 1500,
  });

  // Persistent microphone + barge-in pipeline used only by the immersive call.
  const callAudio = useCallAudio({
    onUtterance: (wavBase64) => {
      if (callPhaseRef.current !== 'off' && callPhaseRef.current !== 'error') {
        handleCallAudioRef.current(wavBase64);
      }
    },
    onBargeIn: () => handleCallBargeInRef.current(),
    onTooShort: () => {
      const p = callPhaseRef.current;
      if (p !== 'off' && p !== 'error' && p !== 'paused') {
        callRelistenRef.current('说话时间太短，请再说一次。', 260);
      }
    },
    onError: (message) => {
      if (callPhaseRef.current === 'off') return;
      enterCallError(message);
      showToast(message, { tone: 'error' });
    },
  });
  callAudioStopRef.current = callAudio.stop;

  function abortVoiceInput() {
    if (recorder.phase !== 'idle') recorder.cancel();
    transcriptTokenRef.current += 1;
    setTranscribing(false);
  }

  async function startRecording() {
    if (recorder.phase !== 'idle' || transcribing) return;
    if (streamRef.current) {
      showToast('请等待回复完成，或先点击停止生成。', { tone: 'error' });
      return;
    }
    const h = healthRef.current;
    if (!h) {
      showToast('本地语音服务未连接，暂时无法录音。', { tone: 'error' });
      return;
    }
    const asrState = h.engine?.asr;
    if (asrState === 'error') {
      showToast(`语音识别引擎异常：${h.engine.errors?.asr || '未知错误'}`, { tone: 'error' });
      return;
    }
    if (asrState !== 'ready') {
      showToast('语音识别引擎还在加载中，请稍候几秒再试。');
      return;
    }
    speech.stop();
    await unlockAudio();
    void recorder.start();
  }

  function handleFinishRecording() {
    recorder.finish();
  }

  function handleCancelRecording() {
    if (transcribing) {
      transcriptTokenRef.current += 1;
      setTranscribing(false);
      recorder.cancel();
      return;
    }
    recorder.cancel();
  }

  // ------------------------------------------------------------ immersive voice call
  function showCallNotice(message: string) {
    if (callNoticeTimerRef.current !== null) {
      window.clearTimeout(callNoticeTimerRef.current);
      callNoticeTimerRef.current = null;
    }
    setCallNotice(message);
    callNoticeTimerRef.current = window.setTimeout(() => {
      callNoticeTimerRef.current = null;
      setCallNotice('');
    }, 2800);
  }

  function scheduleCallRelisten(notice: string, delayMs: number) {
    const p = callPhaseRef.current;
    if (p === 'off' || p === 'error' || p === 'paused') return;
    clearCallTimers();
    if (notice) showCallNotice(notice);
    callPhaseRef.current = 'connecting';
    setCallPhase('connecting');
    callRelistenTimerRef.current = window.setTimeout(() => {
      callRelistenTimerRef.current = null;
      if (callPhaseRef.current === 'connecting') startCallListeningRef.current(true);
    }, delayMs);
  }
  callRelistenRef.current = scheduleCallRelisten;

  async function startCallListening(keepNotice = false) {
    if (callPhaseRef.current === 'off') return;
    clearCallTimers();
    if (!keepNotice) {
      setCallNotice('');
      setCallError('');
    }
    if (!backend.connected) {
      enterCallError('本地服务连接已断开，正在重连，请稍后重试。');
      return;
    }
    callPhaseRef.current = 'connecting';
    setCallPhase('connecting');
    await unlockAudio();
    if (readCallPhase() === 'off') return;
    const ok = await callAudio.listen({ silenceMs: 700, maxDurationSec: 45 });
    if (readCallPhase() === 'off') return;
    if (!ok) {
      if (readCallPhase() === 'connecting') enterCallError('无法启动麦克风，请检查系统声音设置后重试。');
      return;
    }
    if (readCallPhase() === 'connecting') {
      callPhaseRef.current = 'listening';
      setCallPhase('listening');
    }
  }
  startCallListeningRef.current = (keepNotice?: boolean) => {
    void startCallListening(keepNotice);
  };

  async function handleCallAudio(wavBase64: string) {
    if (callPhaseRef.current === 'off') return;
    const token = ++transcriptTokenRef.current;
    clearCallTimers();
    setCallNotice('');
    setCallError('');
    callPhaseRef.current = 'transcribing';
    setCallPhase('transcribing');
    setTranscribing(true);
    // Full-duplex: keep watching the microphone while ASR is running so a
    // correction ("不是，我是说…") can interrupt the pending transcription.
    if (configRef.current?.call_barge_in) callAudio.arm();
    else callAudio.disarm();
    try {
      const res = await backend.transcribe(wavBase64);
      if (token !== transcriptTokenRef.current || readCallPhase() === 'off') return;
      const text = (res.text || '').trim();
      if (!text) {
        scheduleCallRelisten('没有听清，请再说一次。', 420);
        return;
      }
      setCallUserText(text);
      setCallAssistantText('');
      const started = sendRef.current(text, { fromVoice: true, fromCall: true });
      if (!started && readCallPhase() !== 'off') {
        enterCallError('消息发送失败，请检查网络或 API Key 后重试。');
      }
    } catch (err) {
      if (token !== transcriptTokenRef.current || readCallPhase() === 'off') return;
      const message = err instanceof ApiError ? err.message : (err as Error)?.message || '未知错误';
      enterCallError(`语音识别失败：${message}`);
    } finally {
      if (token === transcriptTokenRef.current) setTranscribing(false);
    }
  }
  handleCallAudioRef.current = (wav: string) => {
    void handleCallAudio(wav);
  };

  async function startCall() {
    if (callPhaseRef.current !== 'off') return;
    const cfg = configRef.current;
    if (!cfg) return;
    if (!cfg.agent_engine && !isApiReady(cfg, configResp?.api_providers)) {
      setKeyError(null);
      setKeyDialogOpen(true);
      return;
    }
    if (!backend.connected) {
      showToast('本地服务连接已断开，正在重连，请稍后再试。', { tone: 'error' });
      return;
    }
    const h = healthRef.current;
    if (!h) {
      showToast('本地语音服务未连接，暂时无法通话。', { tone: 'error' });
      return;
    }
    const asrState = h.engine?.asr;
    const ttsState = h.engine?.tts;
    if (asrState === 'error' || ttsState === 'error') {
      const detail = asrState === 'error' ? h.engine.errors?.asr : h.engine.errors?.tts;
      showToast(`本地语音引擎异常：${detail || '未知错误'}`, { tone: 'error' });
      return;
    }
    if (asrState !== 'ready' || ttsState !== 'ready') {
      showToast('本地语音引擎还在加载中，请稍候几秒再发起通话。');
      return;
    }
    setKeyDialogOpen(false);
    setSettingsOpen(false);
    speech.stop();
    abortVoiceInput();
    if (streamRef.current) stopGeneratingRef.current();
    clearCallTimers();
    callTargetMsgRef.current = null;
    callSpeechStartedRef.current = false;
    computerBusyRef.current = false;
    setComputerPreview(null);
    setCallUserText('');
    setCallAssistantText('');
    setCallNotice('');
    setCallSearching('');
    setCallError('');
    callPhaseRef.current = 'connecting';
    setCallPhase('connecting');
    await unlockAudio();
    if (readCallPhase() === 'off') return;
    await startCallListening();
  }

  function handleCallBargeIn() {
    const p = callPhaseRef.current;
    // Full-duplex barge-in works during thinking, speaking, computer work and
    // even while the previous utterance is still being transcribed.
    if (p !== 'thinking' && p !== 'speaking' && p !== 'working' && p !== 'transcribing') return;
    clearCallTimers();
    const target = callTargetMsgRef.current;
    const s = streamRef.current;
    if (p === 'transcribing') {
      setTranscribing(false);
    }
    if (s && target && s.msgId === target) stopGeneratingRef.current();
    computerBusyRef.current = false;
    setComputerPreview((prev) => (prev && prev.running ? { ...prev, running: false } : prev));
    speechStopRef.current();
    transcriptTokenRef.current += 1;
    callSpeechStartedRef.current = false;
    callTargetMsgRef.current = null;
    setTranscribing(false);
    setCallError('');
    setCallUserText('');
    setCallSearching('');
    callPhaseRef.current = 'listening';
    setCallPhase('listening');
    showCallNotice('已打断，请继续说…');
  }
  handleCallBargeInRef.current = handleCallBargeIn;

  function interruptCall() {
    const p = callPhaseRef.current;
    if (p !== 'thinking' && p !== 'speaking' && p !== 'working' && p !== 'transcribing') return;
    clearCallTimers();
    if (p === 'transcribing') {
      transcriptTokenRef.current += 1;
      setTranscribing(false);
    } else {
      const target = callTargetMsgRef.current;
      const s = streamRef.current;
      if (s && target && s.msgId === target) stopGeneratingRef.current();
      speechStopRef.current();
    }
    callSpeechStartedRef.current = false;
    callTargetMsgRef.current = null;
    setCallNotice('');
    setCallSearching('');
    setCallError('');
    callAudio.disarm();
    void startCallListening();
  }

  function pauseCall() {
    if (callPhaseRef.current !== 'listening') return;
    clearCallTimers();
    transcriptTokenRef.current += 1;
    setTranscribing(false);
    callAudio.pause();
    callPhaseRef.current = 'paused';
    setCallPhase('paused');
    setCallNotice('');
  }

  function endCall() {
    if (callPhaseRef.current === 'off') return;
    clearCallTimers();
    callPhaseRef.current = 'off';
    setCallPhase('off');
    transcriptTokenRef.current += 1;
    setTranscribing(false);
    const target = callTargetMsgRef.current;
    const s = streamRef.current;
    if (s && target && s.msgId === target) stopGeneratingRef.current();
    callTargetMsgRef.current = null;
    callSpeechStartedRef.current = false;
    computerBusyRef.current = false;
    setComputerPreview(null);
    speechStopRef.current();
    callAudio.stop();
    setCallUserText('');
    setCallAssistantText('');
    setCallNotice('');
    setCallSearching('');
    setCallError('');
    window.setTimeout(() => inputRef.current?.focus(), 60);
  }
  endCallRef.current = endCall;

  function handleCallOrbAction() {
    const p = callPhaseRef.current;
    if (p === 'listening') {
      callAudio.finishNow();
      return;
    }
    if (p === 'thinking' || p === 'speaking' || p === 'working' || p === 'transcribing') {
      interruptCall();
      return;
    }
    if (p === 'paused' || p === 'error') {
      void startCallListening();
    }
  }

  function handleCallPrimaryAction() {
    const p = callPhaseRef.current;
    if (p === 'listening') {
      pauseCall();
      return;
    }
    if (p === 'thinking' || p === 'speaking' || p === 'working' || p === 'transcribing') {
      interruptCall();
      return;
    }
    if (p === 'paused' || p === 'error') {
      void startCallListening();
    }
  }

  // ------------------------------------------------------------ chat streaming
  function startGeneration(
    convId: string,
    history: Array<{ role: 'user' | 'assistant'; content: string }>,
    assistantMsg: ChatMessage,
    voiceCall = false,
    computerUse = false,
    convTitle = '',
  ) {
    const requestId = `chat-${Date.now().toString(36)}-${++chatSeqRef.current}`;
    computerBusyRef.current = false;
    setComputerPreview(null);
    setStreamState({
      requestId,
      convId,
      msgId: assistantMsg.id,
      accumulatedContent: '',
      accumulatedReasoning: '',
    });
    const ok = backend.sendChat(requestId, history, voiceCall, computerUse, {
      conversationId: convId,
      conversationTitle: convTitle,
    });
    if (!ok) {
      updateMessage(convId, assistantMsg.id, (m) => ({
        ...m,
        error: { message: '本地服务连接已断开，请稍后重试。', code: 'network_error' },
      }));
      setStreamState(null);
      if (callTargetMsgRef.current === assistantMsg.id && callPhaseRef.current !== 'off') {
        enterCallError('本地服务连接已断开，消息发送失败，请稍后重试。');
      }
    }
  }

  function sendMessage(rawText: string, opts?: { fromVoice?: boolean; fromCall?: boolean }): boolean {
    const fromCall = !!opts?.fromCall;
    const text = rawText.trim();
    if (!text) return false;
    if (streamRef.current) {
      if (!fromCall) showToast('请等待当前回复完成，或先停止生成。', { tone: 'error' });
      return false;
    }
    const cfg = configRef.current;
    if (!cfg) return false;
    if (!cfg.agent_engine && !isApiReady(cfg, configResp?.api_providers)) {
      if (fromCall) return false;
      showToast(`请先配置 ${providerShortName(cfg, configResp?.api_providers)} API Key。`, { tone: 'error' });
      setKeyError(null);
      setKeyDialogOpen(true);
      return false;
    }
    if (!backend.connected) {
      if (!fromCall) showToast('本地服务连接已断开，正在重连，请稍后再试。', { tone: 'error' });
      return false;
    }
    speech.stop();
    if (recorder.phase !== 'idle') recorder.cancel();

    const now = Date.now();
    const computerUse = computerModeRef.current && !cfg.agent_engine;
    const userMsg: ChatMessage = {
      id: uid('u_'),
      role: 'user',
      content: text,
      createdAt: now,
      voice: opts?.fromVoice ? true : undefined,
    };
    const assistantMsg: ChatMessage = {
      id: uid('a_'),
      role: 'assistant',
      content: '',
      reasoning: '',
      createdAt: now + 1,
      model: cfg.agent_engine ? agentDisplayName(cfg.agent_engine) : cfg.model,
      thinking: cfg.agent_engine ? false : cfg.thinking,
      voice: opts?.fromVoice ? true : undefined,
      computer: computerUse ? true : undefined,
      computerSteps: computerUse ? [] : undefined,
    };

    let convId = activeIdRef.current;
    const existing = convId ? conversationsRef.current.find((c) => c.id === convId) : undefined;
    const isNew = !existing;
    if (isNew) convId = uid('c_');
    const convIdFinal = convId as string;
    const convTitle = existing ? (existing.messages.length === 0 ? titleFromText(text) : existing.title) : titleFromText(text);

    const priorMessages = existing ? existing.messages : [];
    const history = [...priorMessages, userMsg]
      .filter((m) => m.content && !m.error && (m.role === 'user' || m.role === 'assistant'))
      .slice(-20)
      .map((m) => ({ role: m.role, content: m.content }));
    if (history.length === 0 || history[history.length - 1].role !== 'user') return false;
    if (fromCall) {
      callTargetMsgRef.current = assistantMsg.id;
      callSpeechStartedRef.current = false;
      clearCallTimers();
      setCallAssistantText('');
      setCallNotice('');
      setCallSearching('');
      setCallError('');
      callPhaseRef.current = 'thinking';
      setCallPhase('thinking');
      if (cfg.call_barge_in) callAudio.arm();
      else callAudio.disarm();
    }

    commitConversations((prev) => {
      if (!existing) {
        const conv: Conversation = {
          id: convIdFinal,
          title: titleFromText(text),
          createdAt: now,
          updatedAt: now,
          messages: [userMsg, assistantMsg],
        };
        return [conv, ...prev];
      }
      return prev.map((c) =>
        c.id !== convIdFinal
          ? c
          : {
              ...c,
              title: c.messages.length === 0 ? titleFromText(text) : c.title,
              updatedAt: now,
              messages: [...c.messages, userMsg, assistantMsg],
            },
      );
    });
    if (isNew) commitActiveId(convIdFinal);
    setInput('');
    setPinSignal((n) => n + 1);
    startGeneration(convIdFinal, history, assistantMsg, fromCall, computerUse, convTitle);
    return true;
  }
  sendRef.current = sendMessage;

  function regenerateMessage(message: ChatMessage) {
    if (streamRef.current) {
      showToast('请等待当前回复完成，或先停止生成。', { tone: 'error' });
      return;
    }
    const cfg = configRef.current;
    if (!cfg) return;
    if (!cfg.agent_engine && !isApiReady(cfg, configResp?.api_providers)) {
      showToast(`请先配置 ${providerShortName(cfg, configResp?.api_providers)} API Key。`, { tone: 'error' });
      setKeyError(null);
      setKeyDialogOpen(true);
      return;
    }
    if (!backend.connected) {
      showToast('本地服务连接已断开，正在重连，请稍后再试。', { tone: 'error' });
      return;
    }
    const convId = activeIdRef.current;
    if (!convId) return;
    const conv = conversationsRef.current.find((c) => c.id === convId);
    if (!conv) return;
    const idx = conv.messages.findIndex((m) => m.id === message.id);
    if (idx < 0) return;
    const before = conv.messages.slice(0, idx);
    const history = before
      .filter((m) => m.content && !m.error && (m.role === 'user' || m.role === 'assistant'))
      .slice(-20)
      .map((m) => ({ role: m.role, content: m.content }));
    if (history.length === 0 || history[history.length - 1].role !== 'user') {
      showToast('没有找到可以重新生成的提问。', { tone: 'error' });
      return;
    }
    speech.stop();
    if (recorder.phase !== 'idle') recorder.cancel();
    const now = Date.now();
    const computerUse = computerModeRef.current && !cfg.agent_engine;
    const assistantMsg: ChatMessage = {
      id: uid('a_'),
      role: 'assistant',
      content: '',
      reasoning: '',
      createdAt: now,
      model: cfg.agent_engine ? agentDisplayName(cfg.agent_engine) : cfg.model,
      thinking: cfg.agent_engine ? false : cfg.thinking,
      computer: computerUse ? true : undefined,
      computerSteps: computerUse ? [] : undefined,
    };
    commitConversations((prev) =>
      prev.map((c) => (c.id === convId ? { ...c, updatedAt: now, messages: [...before, assistantMsg] } : c)),
    );
    setPinSignal((n) => n + 1);
    startGeneration(convId, history, assistantMsg, false, computerUse, conv.title);
  }

  function stopGenerating() {
    const s = streamRef.current;
    if (!s) return;
    backend.cancelChat(s.requestId);
    computerBusyRef.current = false;
    setCallSearching('');
    setComputerPreview((prev) => (prev && prev.requestId === s.requestId ? { ...prev, running: false } : prev));
    const currentMsg = conversationsRef.current
      .find((c) => c.id === s.convId)
      ?.messages.find((m) => m.id === s.msgId);
    const hasContent = !!(s.accumulatedContent || s.accumulatedReasoning || currentMsg?.webSearchCalls?.length);
    if (hasContent) {
      updateMessage(s.convId, s.msgId, (m) => ({ ...m, stopped: true, error: undefined }));
    } else {
      removeMessage(s.convId, s.msgId);
    }
    setStreamState(null);
  }
  stopGeneratingRef.current = stopGenerating;

  /** Used when navigating away: saves partial output as a stopped message. */
  function finalizeStreamSilently() {
    const s = streamRef.current;
    if (!s) return;
    backend.cancelChat(s.requestId);
    computerBusyRef.current = false;
    setCallSearching('');
    setComputerPreview((prev) => (prev && prev.requestId === s.requestId ? { ...prev, running: false } : prev));
    const currentMsg = conversationsRef.current
      .find((c) => c.id === s.convId)
      ?.messages.find((m) => m.id === s.msgId);
    if (s.accumulatedContent || s.accumulatedReasoning || currentMsg?.webSearchCalls?.length) {
      updateMessage(s.convId, s.msgId, (m) => ({ ...m, stopped: true, error: undefined }));
    } else {
      removeMessage(s.convId, s.msgId);
    }
    setStreamState(null);
  }

  function handleServerMessage(msg: WSMessage) {
    speech.handleEvent(msg);
    if (msg.type === 'memory_updated') {
      const memories = Array.isArray(msg.memories) ? (msg.memories as MemoryItem[]) : null;
      const stats = msg.stats && typeof msg.stats === 'object' ? (msg.stats as MemoryStats) : null;
      if (memories) {
        setConfigResp((prev) =>
          prev
            ? {
                ...prev,
                memories,
                memory_stats: stats ?? prev.memory_stats,
              }
            : prev,
        );
      }
      const added = Array.isArray(msg.added) ? (msg.added as unknown[]).filter((x): x is string => typeof x === 'string' && !!x) : [];
      const updated = Array.isArray(msg.updated) ? (msg.updated as unknown[]).filter((x): x is string => typeof x === 'string' && !!x) : [];
      if (added.length > 0) {
        showToastRef.current(
          added.length === 1 ? `已记入长期记忆：${added[0]}` : `已记入 ${added.length} 条长期记忆：${added.join('；')}`,
          { duration: 5200 },
        );
      } else if (updated.length > 0) {
        showToastRef.current('已更新长期记忆', { duration: 3600 });
      }
      return;
    }
    const s = streamRef.current;
    if (!s || msg.request_id !== s.requestId) return;

    switch (msg.type) {
      case 'chat_start':
        break;
      case 'chat_model': {
        const nextModel = typeof msg.model === 'string' ? msg.model : undefined;
        const nextThinking = typeof msg.thinking === 'boolean' ? msg.thinking : undefined;
        if (nextModel) {
          updateMessage(s.convId, s.msgId, (m) => ({
            ...m,
            model: nextModel,
            thinking: nextThinking ?? m.thinking,
          }));
        }
        if (typeof msg.notice === 'string' && msg.notice) showToastRef.current(msg.notice, { duration: 5200 });
        break;
      }
      case 'computer_start': {
        computerBusyRef.current = true;
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          computer: true,
          computerSteps: m.computerSteps ?? [],
        }));
        if (callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off') {
          callPhaseRef.current = 'working';
          setCallPhase('working');
        }
        break;
      }
      case 'computer_screenshot': {
        if (typeof msg.data_url !== 'string' || !msg.data_url) break;
        const caption = typeof msg.caption === 'string' ? msg.caption : '';
        const shotW = Number(msg.width) || 0;
        const shotH = Number(msg.height) || 0;
        setComputerPreview((prev) => ({
          requestId: s.requestId,
          msgId: s.msgId,
          dataUrl: msg.data_url as string,
          width: shotW,
          height: shotH,
          caption,
          lastTitle: prev && prev.requestId === s.requestId ? prev.lastTitle : '正在查看屏幕…',
          stepCount: prev && prev.requestId === s.requestId ? prev.stepCount : 0,
          running: true,
          display: Number(msg.display) || 1,
          displayLeft: Number(msg.display_left) || 0,
          displayTop: Number(msg.display_top) || 0,
          displayWidth: Number(msg.display_width) || shotW,
          displayHeight: Number(msg.display_height) || shotH,
          mice: Array.isArray(msg.mice) ? parseMouseStates(msg.mice) : prev && prev.requestId === s.requestId ? prev.mice : [],
        }));
        break;
      }
      case 'mouse_state': {
        const mice = parseMouseStates(msg.mice);
        setComputerPreview((prev) =>
          prev && prev.requestId === s.requestId && prev.running ? { ...prev, mice } : prev,
        );
        break;
      }
      case 'computer_step': {
        const rawStep = msg.step;
        if (!rawStep || typeof rawStep !== 'object') break;
        const incoming = rawStep as unknown as ComputerStep;
        if (!incoming.id || !incoming.status) break;
        const step: ComputerStep = {
          id: String(incoming.id),
          index: Number(incoming.index) || 0,
          tool: String(incoming.tool || ''),
          title: String(incoming.title || '电脑操作'),
          status: incoming.status,
          detail: incoming.detail ? String(incoming.detail) : undefined,
          elapsedMs: typeof incoming.elapsedMs === 'number' ? incoming.elapsedMs : undefined,
        };
        updateMessage(s.convId, s.msgId, (m) => {
          const list = [...(m.computerSteps ?? [])];
          const pos = list.findIndex((x) => x.id === step.id);
          if (pos >= 0) list[pos] = { ...list[pos], ...step };
          else list.push(step);
          return { ...m, computer: true, computerSteps: list };
        });
        setComputerPreview((prev) =>
          prev && prev.requestId === s.requestId
            ? {
                ...prev,
                lastTitle: step.status === 'error' ? `${step.title}（未成功）` : step.title,
                stepCount: Math.max(prev.stepCount, step.index),
                running: true,
              }
            : prev,
        );
        if (
          callTargetMsgRef.current === s.msgId &&
          (callPhaseRef.current === 'thinking' || callPhaseRef.current === 'speaking' || callPhaseRef.current === 'working')
        ) {
          callPhaseRef.current = 'working';
          setCallPhase('working');
        }
        break;
      }
      case 'computer_end': {
        setComputerPreview((prev) => (prev && prev.requestId === s.requestId ? { ...prev, running: false } : prev));
        break;
      }
      case 'web_search': {
        const stage = typeof msg.stage === 'string' ? msg.stage : '';
        if (stage !== 'call_started' && stage !== 'call_completed') break;
        const stepNo = Number(msg.step) || 0;
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          webSearchCalls: mergeLiveSearchCall(m.webSearchCalls ?? [], stepNo, stage, msg.call),
        }));
        if (callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off') {
          const action = msg.call?.action;
          if (stage === 'call_completed') {
            setCallSearching('已完成联网搜索，正在整理答案…');
          } else if (action?.type === 'search' && action.queries?.length) {
            setCallSearching(`正在联网搜索：${action.queries.join('、')}`);
          } else if (action?.type === 'open_page') {
            setCallSearching('正在打开网页…');
          } else if (action?.type === 'find_in_page') {
            setCallSearching('正在页内查找…');
          } else {
            setCallSearching('正在联网搜索…');
          }
        }
        break;
      }
      case 'chat_stats':
      case 'chat_usage': {
        const stats = normalizeChatStats(msg.stats);
        if (stats) {
          updateMessage(s.convId, s.msgId, (m) => ({ ...m, stats }));
        }
        break;
      }
      case 'chat_delta': {
        const contentDelta = typeof msg.content === 'string' ? msg.content : '';
        const reasoningDelta = typeof msg.reasoning === 'string' ? msg.reasoning : '';
        if (!contentDelta && !reasoningDelta) break;
        s.accumulatedContent += contentDelta;
        s.accumulatedReasoning += reasoningDelta;
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          content: m.content + contentDelta,
          reasoning: reasoningDelta ? (m.reasoning || '') + reasoningDelta : m.reasoning,
        }));
        if (callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off' && contentDelta) {
          setCallSearching('');
        }
        if (
          callTargetMsgRef.current === s.msgId &&
          (callPhaseRef.current === 'thinking' ||
            callPhaseRef.current === 'speaking' ||
            callPhaseRef.current === 'working')
        ) {
          setCallAssistantText(s.accumulatedContent);
          // Stream sentence-by-sentence into local TTS while DeepSeek is still replying.
          if (contentDelta) {
            const ttsReady = healthRef.current?.engine?.tts === 'ready';
            if (!ttsReady) {
              if (streamRef.current === s) stopGeneratingRef.current();
              const detail = healthRef.current?.engine?.errors?.tts;
              enterCallError(detail ? `语音合成引擎异常：${detail}` : '语音合成引擎尚未就绪，请稍后重试。');
              break;
            }
            const cfg = configRef.current;
            if (!callSpeechStartedRef.current) {
              callSpeechStartedRef.current = true;
              speech.beginStream(s.msgId, cfg?.voice_speed ?? 1);
            }
            const launched = speech.pushStreamDelta(contentDelta);
            if (launched && (callPhaseRef.current === 'thinking' || callPhaseRef.current === 'working')) {
              callPhaseRef.current = 'speaking';
              setCallPhase('speaking');
            }
          }
        }
        break;
      }
      case 'chat_done': {
        const finalContent =
          typeof msg.content === 'string' && msg.content.length > 0 ? msg.content : s.accumulatedContent;
        const finalReasoning =
          typeof msg.reasoning === 'string' && msg.reasoning.length > 0 ? msg.reasoning : s.accumulatedReasoning;
        const finalServerCalls = flattenServerSteps(msg.server_tool_calls);
        const finalAnnotations = normalizeAnnotations(msg.annotations);
        const finalStats = normalizeChatStats(msg.stats);
        computerBusyRef.current = false;
        setCallSearching('');
        setComputerPreview((prev) => (prev && prev.requestId === s.requestId ? { ...prev, running: false } : prev));
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          content: finalContent,
          reasoning: finalReasoning || undefined,
          webSearchCalls: finalServerCalls.length > 0 ? finalServerCalls : m.webSearchCalls,
          citations: finalAnnotations.length > 0 ? finalAnnotations : finalServerCalls.length > 0 ? [] : m.citations,
          stats: finalStats ?? m.stats,
          stopped: false,
          error: finalContent.trim()
            ? undefined
            : finalServerCalls.length > 0 || (m.webSearchCalls?.length ?? 0) > 0
              ? undefined
              : { message: '模型没有返回内容，请重试。', code: 'empty_response' },
        }));
        setStreamState(null);
        const cfg = configRef.current;
        const ttsReady = healthRef.current?.engine?.tts === 'ready';
        const inCallTurn = callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off';
        if (inCallTurn) {
          if (!finalContent.trim()) {
            enterCallError('模型没有返回内容，请重试。');
            break;
          }
          if (!ttsReady) {
            const detail = healthRef.current?.engine?.errors?.tts;
            enterCallError(detail ? `语音合成引擎异常：${detail}` : '语音合成引擎尚未就绪，请稍后重试。');
            break;
          }
          if (callPhaseRef.current === 'off') break;
          setCallAssistantText(finalContent);
          if (callSpeechStartedRef.current) {
            if (callPhaseRef.current === 'thinking' || callPhaseRef.current === 'working') {
              callPhaseRef.current = 'speaking';
              setCallPhase('speaking');
            }
            speech.finishStream(finalContent);
          } else {
            callSpeechStartedRef.current = true;
            callPhaseRef.current = 'speaking';
            setCallPhase('speaking');
            speech.speak(finalContent, s.msgId, cfg?.voice_speed ?? 1);
          }
          break;
        }
        if (
          callPhaseRef.current === 'off' &&
          finalContent.trim() &&
          cfg?.auto_speak &&
          ttsReady &&
          activeIdRef.current === s.convId &&
          !settingsOpenRef.current &&
          !keyDialogOpenRef.current
        ) {
          speech.speak(finalContent, s.msgId, cfg?.voice_speed ?? 1);
        }
        break;
      }
      case 'chat_cancelled': {
        computerBusyRef.current = false;
        setCallSearching('');
        setComputerPreview((prev) => (prev && prev.requestId === s.requestId ? { ...prev, running: false } : prev));
        const content =
          typeof msg.content === 'string' && msg.content.length > 0 ? msg.content : s.accumulatedContent;
        const reasoning =
          typeof msg.reasoning === 'string' && msg.reasoning.length > 0 ? msg.reasoning : s.accumulatedReasoning;
        if (content || reasoning) {
          updateMessage(s.convId, s.msgId, (m) => ({
            ...m,
            content,
            reasoning: reasoning || undefined,
            stopped: true,
          }));
        } else {
          removeMessage(s.convId, s.msgId);
        }
        setStreamState(null);
        break;
      }
      case 'chat_error': {
        computerBusyRef.current = false;
        setCallSearching('');
        setComputerPreview(null);
        const errMessage = typeof msg.message === 'string' && msg.message ? msg.message : '对话请求失败，请稍后重试。';
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          error: {
            message: errMessage,
            code: typeof msg.code === 'string' ? msg.code : undefined,
          },
        }));
        setStreamState(null);
        if (callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off') {
          enterCallError(`对话失败：${errMessage}`);
        }
        break;
      }
      case 'error': {
        setCallSearching('');
        const errMessage = typeof msg.message === 'string' && msg.message ? msg.message : '请求出错，请重试。';
        updateMessage(s.convId, s.msgId, (m) => ({
          ...m,
          error: {
            message: errMessage,
            code: typeof msg.code === 'string' ? msg.code : 'request_error',
          },
        }));
        setStreamState(null);
        if (callTargetMsgRef.current === s.msgId && callPhaseRef.current !== 'off') {
          enterCallError(`请求失败：${errMessage}`);
        }
        break;
      }
      default:
        break;
    }
  }
  eventRef.current = handleServerMessage;

  function handleConnection(connected: boolean) {
    setWsConnected(connected);
    if (connected) return;
    setCallSearching('');
    const s = streamRef.current;
    if (s) {
      computerBusyRef.current = false;
      setComputerPreview(null);
      updateMessage(s.convId, s.msgId, (m) => ({
        ...m,
        error: { message: '本地服务连接已断开，回复已中断，请重试。', code: 'network_error' },
      }));
      setStreamState(null);
    }
    speechStopRef.current();
    if (callPhaseRef.current !== 'off') {
      enterCallError('本地服务连接已断开，正在重连，请稍后重试。');
    }
  }
  connectionRef.current = handleConnection;

  // ------------------------------------------------------------ conversation navigation
  function handleNewChat() {
    if (callPhaseRef.current !== 'off') endCallRef.current();
    abortVoiceInput();
    speech.stop();
    finalizeStreamSilently();
    // Reset non-visual state synchronously: the view-transition callback runs
    // one frame later and must never clobber text typed in that gap.
    setInput('');
    if (activeIdRef.current === null) {
      // Already on a fresh conversation — nothing to animate.
      commitActiveId(null);
    } else {
      startMotion('chat-zoom', () => commitActiveId(null));
    }
    window.setTimeout(() => inputRef.current?.focus(), 80);
  }

  function handleSelectConversation(id: string) {
    if (id === activeIdRef.current) return;
    if (callPhaseRef.current !== 'off') endCallRef.current();
    abortVoiceInput();
    speech.stop();
    finalizeStreamSilently();
    setInput('');
    const list = conversationsRef.current;
    const fromIndex = list.findIndex((c) => c.id === activeIdRef.current);
    const toIndex = list.findIndex((c) => c.id === id);
    // The history list is ordered newest → oldest: moving down (to an older
    // chat) pans the content one way, moving back up pans it the other way.
    const kind = fromIndex === -1 || toIndex === -1 ? 'chat-zoom' : toIndex > fromIndex ? 'chat-next' : 'chat-prev';
    startMotion(kind, () => commitActiveId(id));
    window.setTimeout(() => inputRef.current?.focus(), 80);
  }

  function handleDeleteConversation(id: string) {
    if (callPhaseRef.current !== 'off') endCallRef.current();
    const list = conversationsRef.current;
    const index = list.findIndex((c) => c.id === id);
    if (index < 0) return;
    const removed = list[index];
    const wasActive = activeIdRef.current === id;
    const s = streamRef.current;
    if (s && s.convId === id) {
      backend.cancelChat(s.requestId);
      setStreamState(null);
    }
    if (speech.state.messageId && removed.messages.some((m) => m.id === speech.state.messageId)) {
      speech.stop();
    }
    if (wasActive) abortVoiceInput();

    const remaining = list.filter((c) => c.id !== id);
    const fallbackActive = remaining[0]?.id ?? null;
    if (wasActive) {
      setInput('');
      startMotion('chat-zoom', () => {
        commitConversations(() => remaining);
        commitActiveId(fallbackActive);
      });
    } else {
      commitConversations(() => remaining);
    }

    showToast(`已删除对话「${removed.title || '新对话'}」`, {
      actionLabel: '撤销',
      duration: 6000,
      onAction: () => {
        if (conversationsRef.current.some((c) => c.id === removed.id)) return;
        if (wasActive && activeIdRef.current === fallbackActive) {
          startMotion('chat-zoom', () => {
            commitConversations((prev) => [...prev, removed]);
            commitActiveId(removed.id);
          });
        } else {
          commitConversations((prev) => [...prev, removed]);
        }
      },
    });
  }

  function handleClearHistory() {
    if (callPhaseRef.current !== 'off') endCallRef.current();
    abortVoiceInput();
    speech.stop();
    finalizeStreamSilently();
    setInput('');
    startMotion('chat-zoom', () => {
      commitConversations(() => []);
      commitActiveId(null);
    });
    clearConversationStorage();
    showToast('已清除全部历史会话');
  }

  // ------------------------------------------------------------ misc actions
  async function handleCopy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        showToast('复制失败，请手动选择文本复制。', { tone: 'error' });
      }
    }
  }

  function handleSpeakMessage(message: ChatMessage) {
    if (!message.content.trim()) return;
    if (speech.state.messageId === message.id) {
      speech.stop();
      return;
    }
    const h = healthRef.current;
    if (!h) {
      showToast('本地语音服务未连接，暂时无法朗读。', { tone: 'error' });
      return;
    }
    const ttsState = h.engine?.tts;
    if (ttsState === 'error') {
      showToast(`语音合成引擎异常：${h.engine.errors?.tts || '未知错误'}`, { tone: 'error' });
      return;
    }
    if (ttsState !== 'ready') {
      showToast('语音合成引擎还在加载中，请稍候几秒再试。');
      return;
    }
    if (streamRef.current) {
      showToast('回复生成完成后再朗读吧。');
      return;
    }
    speech.speak(message.content, message.id, configRef.current?.voice_speed ?? 1);
  }

  function disableComputerMode(silent = false) {
    setComputerMode(false);
    computerModeRef.current = false;
    setComputerDialogOpen(false);
    if (!silent) showToast('电脑模式已关闭');
  }

  async function enableComputerMode() {
    setComputerDialogOpen(false);
    const cfg = configRef.current;
    if (!cfg) return;
    let switched = false;
    const presets = configResp?.model_presets;
    if (!modelSupportsVision(cfg.model, cfg.thinking, presets, cfg.provider || 'deepseek', cfg.protocol || 'openai')) {
      const flashPreset =
        presets?.find((p) => p.id === 'flash') || presets?.find((p) => p.vision === true);
      if (flashPreset) {
        try {
          const resp = await backend.updateConfig({
            model: flashPreset.model,
            thinking: flashPreset.thinking,
            reasoning_effort: flashPreset.reasoning_effort,
          });
          applyConfigResponse(resp);
          switched = true;
        } catch (err) {
          showToast((err as Error)?.message || '切换视觉模型失败，请稍后重试。', { tone: 'error' });
          return;
        }
      }
    }
    setComputerMode(true);
    computerModeRef.current = true;
    showToast(
      switched
        ? '已切换到支持视觉的 DeepSeek V4.1 Flash，并开启电脑模式'
        : '电脑模式已开启：会截屏并操作鼠标键盘',
      { duration: 4200 },
    );
    window.setTimeout(() => inputRef.current?.focus(), 60);
  }

  function handleToggleComputerModeClick() {
    const cfg = configRef.current;
    if (cfg?.agent_engine) {
      showToast(`已启用 ${agentDisplayName(cfg.agent_engine)}：电脑模式仅在「内置模型」下可用，请先在设置中切回内置模型。`, {
        tone: 'error',
        duration: 5000,
      });
      return;
    }
    if (computerModeRef.current) {
      disableComputerMode();
    } else {
      setComputerDialogOpen(true);
    }
  }

  function abortComputerRun() {
    if (callPhaseRef.current !== 'off') {
      const p = callPhaseRef.current;
      if (p === 'thinking' || p === 'speaking' || p === 'working' || p === 'transcribing') {
        interruptCall();
        showToast('已停止电脑操作');
      }
      return;
    }
    if (streamRef.current) {
      stopGeneratingRef.current();
      setComputerPreview(null);
      showToast('已停止当前任务');
    }
  }
  abortComputerRef.current = abortComputerRun;

  async function handleSelectPreset(preset: ConfigResponse['model_presets'][number]) {
    const willDisableComputer =
      computerModeRef.current &&
      !(preset.vision !== undefined ? preset.vision : modelSupportsVision(preset.model, preset.thinking, configResp?.model_presets));
    try {
      const resp = await backend.updateConfig({
        model: preset.model,
        thinking: preset.thinking,
        reasoning_effort: preset.reasoning_effort,
      });
      applyConfigResponse(resp);
      if (willDisableComputer) {
        disableComputerMode(true);
        showToast(`已切换到 ${preset.label}，并关闭电脑模式（该模型不支持看图）`, { duration: 4800 });
      } else {
        showToast(`已切换到 ${preset.label}`);
      }
    } catch (err) {
      showToast((err as Error)?.message || '切换模型失败，请稍后重试。', { tone: 'error' });
    }
  }

  async function handleToggleAutoSpeak() {
    const cfg = configRef.current;
    if (!cfg) return;
    const next = !cfg.auto_speak;
    configRef.current = { ...cfg, auto_speak: next };
    setConfigResp((prev) => (prev ? { ...prev, config: { ...prev.config, auto_speak: next } } : prev));
    try {
      const resp = await backend.updateConfig({ auto_speak: next });
      applyConfigResponse(resp);
      showToast(next ? '已开启自动朗读' : '已关闭自动朗读');
    } catch (err) {
      const revert = { ...(configRef.current || cfg), auto_speak: !next };
      configRef.current = revert;
      setConfigResp((prev) => (prev ? { ...prev, config: { ...prev.config, auto_speak: !next } } : prev));
      showToast((err as Error)?.message || '设置更新失败，请稍后重试。', { tone: 'error' });
    }
  }

  async function handleToggleWebSearch() {
    const cfg = configRef.current;
    if (!cfg) return;
    if (cfg.agent_engine) {
      showToast('外部 Agent 模式下不使用内置联网搜索，如需联网搜索请切回「内置模型」。', {
        tone: 'error',
        duration: 4800,
      });
      return;
    }
    if (!webSearchSupported(cfg)) {
      showToast('联网搜索走 DeepSeek 官方通道，仅支持 DeepSeek 官方服务的 deepseek-flash 模型。请在「设置 → 模型与 API」中切换。', {
        tone: 'error',
        duration: 5600,
      });
      return;
    }
    if (computerModeRef.current) {
      showToast('电脑模式暂不支持同时联网搜索（官方联网工具不能与电脑操作同时调用），请先退出电脑模式。', {
        tone: 'error',
        duration: 5200,
      });
      return;
    }
    const next = !(cfg.web_search_enabled ?? true);
    configRef.current = { ...cfg, web_search_enabled: next };
    setConfigResp((prev) => (prev ? { ...prev, config: { ...prev.config, web_search_enabled: next } } : prev));
    try {
      const resp = await backend.updateConfig({ web_search_enabled: next });
      applyConfigResponse(resp);
      showToast(next ? '已开启联网搜索：由模型判断是否需要搜索（DeepSeek 官方通道）' : '已关闭联网搜索', {
        duration: next ? 4200 : 3200,
      });
    } catch (err) {
      const cur = configRef.current || cfg;
      configRef.current = { ...cur, web_search_enabled: !next };
      setConfigResp((prev) => (prev ? { ...prev, config: { ...prev.config, web_search_enabled: !next } } : prev));
      showToast((err as Error)?.message || '设置更新失败，请稍后重试。', { tone: 'error' });
    }
  }

  function openSettings(tab: SettingsTab) {
    if (callPhaseRef.current !== 'off') endCallRef.current();
    if (recorder.phase !== 'idle' || transcribing) abortVoiceInput();
    speech.stop();
    setKeyDialogOpen(false);
    setSettingsTab(tab);
    startMotion('settings-open', () => setSettingsOpen(true));
  }

  function closeSettings() {
    if (!settingsOpenRef.current) return;
    startMotion('settings-close', () => setSettingsOpen(false));
  }

  function handlePickSuggestion(text: string) {
    const cfg = configRef.current;
    if (!cfg) return;
    if (!cfg.agent_engine && !isApiReady(cfg, configResp?.api_providers)) {
      setKeyError(null);
      setKeyDialogOpen(true);
      return;
    }
    sendMessage(text);
  }

  async function handleSaveKey(apiKey: string) {
    setKeySaving(true);
    setKeyError(null);
    try {
      const resp = await backend.updateConfig({ api_key: apiKey });
      applyConfigResponse(resp);
      setKeyDialogOpen(false);
      showToast(`${providerShortName(resp.config, resp.api_providers)} API Key 已保存`);
      window.setTimeout(() => inputRef.current?.focus(), 80);
    } catch (err) {
      setKeyError((err as Error)?.message || '保存失败，请检查 Key 后重试。');
    } finally {
      setKeySaving(false);
    }
  }

  // ------------------------------------------------------------ effects
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    saveTheme(theme);
    window.voiceChat?.setTheme(theme);
    applyAppearance(document.documentElement, appearancePreview ?? appearanceFromConfig(configResp?.config), theme);
  }, [theme, appearancePreview, configResp]);

  useEffect(() => {
    saveConversations(conversations);
  }, [conversations]);

  useEffect(() => {
    saveActiveId(activeId);
  }, [activeId]);

  // Validate a previously saved active conversation id.
  useEffect(() => {
    const saved = activeIdRef.current;
    if (saved && !conversationsRef.current.some((c) => c.id === saved)) {
      commitActiveId(conversationsRef.current[0]?.id ?? null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        await backend.init();
        if (cancelled) return;
        backend.setEventHandler((msg) => eventRef.current(msg));
        backend.setConnectionHandler((connected) => connectionRef.current(connected));
        setWsConnected(backend.connected);
        const cfg = await backend.getConfig();
        if (cancelled) return;
        applyConfigResponse(cfg);
        setPhase('ready');
        backend.startHealthPolling((h) => {
          if (cancelled) return;
          healthRef.current = h;
          setHealth(h);
        });
        const providerMeta = providerForConfig(cfg.config, cfg.api_providers);
        const needsKey = providerMeta ? providerMeta.key_required : true;
        if (needsKey && !cfg.config.has_api_key && !cfg.config.agent_engine && !keyPromptShownRef.current) {
          keyPromptShownRef.current = true;
          setKeyError(null);
          setKeyDialogOpen(true);
        }
        window.setTimeout(() => inputRef.current?.focus(), 120);
      } catch (err) {
        if (cancelled) return;
        setBootError((err as Error)?.message || '本地服务启动失败');
        setPhase('error');
      }
    })();
    return () => {
      cancelled = true;
      backend.stopHealthPolling();
      backend.setEventHandler(null);
      backend.setConnectionHandler(null);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const bridge = window.voiceChat;
    if (!bridge?.onBackendExit) return;
    const off = bridge.onBackendExit((code) => setBackendExited({ code }));
    return off;
  }, []);

  // Global emergency shortcut (Ctrl+Alt+Esc) forwarded from Electron main.
  useEffect(() => {
    const bridge = window.voiceChat;
    if (!bridge?.onAbortShortcut) return;
    return bridge.onAbortShortcut(() => abortComputerRef.current());
  }, []);

  // External agent mode (DeepSeek Harness / Codex / Claude ...) replaces the built-in
  // computer-use & web-search pipeline, so turn computer mode off when it becomes active.
  useEffect(() => {
    if (!config?.agent_engine) return;
    setComputerDialogOpen(false);
    if (computerMode) {
      setComputerMode(false);
      computerModeRef.current = false;
      showToast(`已启用 ${agentDisplayName(config.agent_engine)}，电脑模式已自动关闭`, { duration: 4200 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config?.agent_engine]);

  // Switching to a non-vision model automatically turns computer mode off.
  useEffect(() => {
    if (!computerMode || !config) return;
    if (!modelSupportsVision(config.model, config.thinking, configResp?.model_presets, config.provider || 'deepseek', config.protocol || 'openai')) {
      setComputerMode(false);
      computerModeRef.current = false;
      showToast('当前模型不支持看图，已自动关闭电脑模式', { tone: 'error', duration: 4200 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [computerMode, config?.model, config?.thinking, configResp?.model_presets]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (callPhaseRef.current !== 'off') {
        e.preventDefault();
        endCallRef.current();
        return;
      }
      if (keyDialogOpenRef.current || settingsOpenRef.current) return;
      if (recorder.phase !== 'idle') {
        e.preventDefault();
        recorder.cancel();
        return;
      }
      if (streamRef.current) {
        e.preventDefault();
        stopGeneratingRef.current();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [recorder.phase, recorder.cancel]);

  // ------------------------------------------------------------ derived status
  let engineStatus: EngineStatus = 'offline';
  let engineMessage = '本地语音服务未连接';
  if (health) {
    const errs = health.engine?.errors || {};
    const errText = Object.entries(errs)
      .map(([k, v]) => `${k === 'asr' ? '语音识别' : k === 'tts' ? '语音合成' : k}：${v}`)
      .join('；');
    const ttsMode = health.engine.tts_mode || 'breeze';
    const asrMode = health.engine.asr_mode || 'local';
    const ttsLabel = health.engine.tts_label || (ttsMode === 'breeze' ? 'Breeze TTS 2 本地' : ttsMode === 'system' ? 'Windows 系统语音 · 轻量' : '自定义 TTS API');
    const asrLabel = health.engine.asr_label || (asrMode === 'local' ? 'SenseVoice 本地' : '自定义语音识别 API');
    if (health.engine.ready) {
      engineStatus = 'ready';
      engineMessage =
        ttsMode === 'breeze' && asrMode === 'local'
          ? `${asrLabel} 语音识别与 ${ttsLabel} 语音合成已就绪，可完全离线使用。`
          : `${asrLabel} 与 ${ttsLabel} 已就绪。`;
    } else if (health.engine.asr === 'error' || health.engine.tts === 'error' || Object.keys(errs).length > 0) {
      engineStatus = 'error';
      engineMessage = errText || '语音引擎加载失败，请查看日志。';
    } else {
      engineStatus = 'loading';
      engineMessage =
        ttsMode === 'breeze' && asrMode === 'local'
          ? '正在加载本地语音模型，首次启动约需 1 分钟，之后约 10 秒。'
          : `正在加载本地语音组件（${asrLabel} / ${ttsLabel}）…`;
    }
  }
  const engineNotice = engineStatus === 'error' ? engineMessage : null;
  const engineErrors = health?.engine?.errors || {};
  const activeTtsMode = health?.engine?.tts_mode || config?.tts_engine || 'breeze';
  const activeAsrMode = health?.engine?.asr_mode || config?.stt_engine || 'local';
  const voiceModeHint =
    activeTtsMode === 'breeze' && activeAsrMode === 'local'
      ? '语音本地离线'
      : `${activeAsrMode === 'local' ? 'SenseVoice 本地识别' : 'API 语音识别'} + ${
          activeTtsMode === 'system' ? 'Windows 系统语音' : activeTtsMode === 'api' ? 'API 语音合成' : 'Breeze TTS 2'
        }`;
  const currentApiProvider = providerForConfig(config, configResp?.api_providers);
  const aiName = providerShortName(config, configResp?.api_providers);
  const externalAgentActive = !!config?.agent_engine;
  const externalAgentName = externalAgentActive ? agentDisplayName(config?.agent_engine) : '';
  const apiReady = externalAgentActive || isApiReady(config, configResp?.api_providers);
  const apiRequiresKey = currentApiProvider ? currentApiProvider.key_required : true;
  const callModelLabel = externalAgentActive
    ? externalAgentName
    : configResp?.model_presets.find((p) => p.model === config?.model && p.thinking === config?.thinking)?.label ||
      (config?.provider && config.provider !== 'deepseek'
        ? `${aiName}${config.thinking ? ' · ' + config.model : ''}`
        : config?.thinking
          ? 'DeepSeek · 思考'
          : 'DeepSeek');
  const callTtsMode = config?.tts_engine || 'breeze';
  const callStyleName =
    callTtsMode === 'breeze' && config?.voice_style && config.voice_style !== 'natural'
      ? configResp?.voice_styles?.find((s) => s.id === config.voice_style)?.name || ''
      : '';
  const callVoiceName =
    callTtsMode === 'system'
      ? config?.tts_system_voice || 'Windows 系统语音'
      : callTtsMode === 'api'
        ? `API 音色 · ${config?.tts_api_voice || 'alloy'}`
        : (configResp?.custom_voices?.find((v) => v.id === config?.voice_id)?.name ||
            (config?.voice_instruction?.trim()
              ? '自定义音色'
              : configResp?.voices.find((v) => v.id === config?.voice_id)?.name || '默认音色')) +
          (callStyleName ? ` · ${callStyleName}` : '');
  const activeCallComputer =
    callPhase !== 'off' &&
    computerPreview &&
    computerPreview.running &&
    callTargetMsgRef.current === computerPreview.msgId
      ? computerPreview
      : null;
  const activePersona =
    (configResp?.personas || []).find((p) => p.id === (config?.persona_id || 'builtin_default')) || null;
  const customPersonaActive = !!activePersona && activePersona.id !== 'builtin_default';
  const memoryCount = configResp?.memories?.length || 0;
  const showMemoryBadge = !!config?.memory_enabled && memoryCount > 0;

  // ------------------------------------------------------------ boot screens
  if (phase === 'booting') {
    return (
      <div className="boot-screen">
        <div className="boot-win-controls">
          <WindowControls />
        </div>
        <div className="boot-card">
          <Logo size={52} />
          <h1>语聊</h1>
          <p className="boot-sub">正在启动本地语音服务…</p>
          <div className="boot-loading">
            <Loader2 size={16} className="spin" />
            <span>首次启动加载语音模型需要几秒钟</span>
          </div>
        </div>
      </div>
    );
  }

  if (phase === 'error') {
    return (
      <div className="boot-screen">
        <div className="boot-win-controls">
          <WindowControls />
        </div>
        <div className="boot-card boot-card-error">
          <div className="boot-error-icon">
            <AlertTriangle size={28} strokeWidth={1.7} />
          </div>
          <h1>语聊未能启动</h1>
          <p className="boot-error-text">{bootError || '本地语音服务启动失败，请重试。'}</p>
          <div className="boot-actions">
            <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
              <RefreshCw size={15} strokeWidth={1.9} />
              重试
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => void window.voiceChat?.openLog()}>
              <FileText size={15} strokeWidth={1.9} />
              查看日志
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => void window.voiceChat?.quitApp()}>
              退出应用
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ------------------------------------------------------------ main render
  return (
    <div className="app">
      <div className="app-backdrop" aria-hidden="true">
        <div className="app-backdrop-image" />
        <div className="app-backdrop-ambient">
          <i className="app-blob app-blob-a" />
          <i className="app-blob app-blob-b" />
          <i className="app-blob app-blob-c" />
        </div>
        <div className="app-backdrop-veil" />
      </div>
      <Sidebar
        collapsed={sidebarCollapsed}
        conversations={conversations}
        activeId={activeId}
        streamingConvId={stream?.convId ?? null}
        engineStatus={engineStatus}
        engineMessage={engineMessage}
        theme={theme}
        onNew={handleNewChat}
        onSelect={handleSelectConversation}
        onDelete={handleDeleteConversation}
        onOpenSettings={() => openSettings('api')}
        onToggleTheme={() => startMotion('theme', () => setTheme((t) => (t === 'light' ? 'dark' : 'light')))}
        onCollapse={() => setSidebarCollapsed(true)}
      />

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            {sidebarCollapsed && (
              <button
                type="button"
                className="icon-btn topbar-sidebar-btn"
                title="展开侧边栏"
                aria-label="展开侧边栏"
                onClick={() => setSidebarCollapsed(false)}
              >
                <PanelLeftOpen size={18} strokeWidth={1.7} />
              </button>
            )}
            {configResp && (
              <ModelMenu
                config={configResp.config}
                presets={configResp.model_presets}
                providerName={aiName}
                onSelectPreset={(p) => void handleSelectPreset(p)}
                onOpenModelSettings={() => openSettings('api')}
              />
            )}
            {(externalAgentActive || (!externalAgentActive && (customPersonaActive || showMemoryBadge))) && (
              <div className="topbar-badges">
                {externalAgentActive && (
                  <button
                    type="button"
                    className="topbar-pill topbar-agent-pill"
                    data-testid="active-agent-pill"
                    title={`外部 Agent 模式：${externalAgentName} 接管对话（点击切换）`}
                    onClick={() => openSettings('agent')}
                  >
                    <Bot size={13} strokeWidth={1.8} />
                    <span>{externalAgentName}</span>
                  </button>
                )}
                {!externalAgentActive && customPersonaActive && activePersona && (
                  <button
                    type="button"
                    className="topbar-pill topbar-persona-pill"
                    data-testid="active-persona-pill"
                    title={`当前人设：${activePersona.name}${activePersona.tagline ? ' · ' + activePersona.tagline : ''}（点击切换）`}
                    onClick={() => openSettings('persona')}
                  >
                    <UserRound size={13} strokeWidth={1.8} />
                    <span>{activePersona.name}</span>
                  </button>
                )}
                {!externalAgentActive && showMemoryBadge && (
                  <button
                    type="button"
                    className="topbar-pill topbar-memory-pill"
                    data-testid="memory-pill"
                    title={`已启用全局记忆，共 ${memoryCount} 条（点击管理）`}
                    onClick={() => openSettings('persona')}
                  >
                    <Brain size={13} strokeWidth={1.8} />
                    <span>记忆 {memoryCount}</span>
                  </button>
                )}
              </div>
            )}
          </div>
          <div className="topbar-title" key={activeId || 'new'} title={activeConversation?.title || '新对话'}>
            {activeConversation?.title || '新对话'}
          </div>
          <div className="topbar-right">
            {sidebarCollapsed && (
              <span
                className={`topbar-status engine-dot-${engineStatus} ${wsConnected ? '' : 'engine-dot-stale'}`}
                title={`${engineMessage}${wsConnected ? '' : '（实时连接断开，正在重连）'}`}
              />
            )}
            <WindowControls />
          </div>
        </header>

        <div className="chat-area">
          {messages.length === 0 ? (
            <div className="chat-scroll chat-scroll-empty">
              <EmptyState
                apiReady={apiReady}
                requiresApiKey={!externalAgentActive && apiRequiresKey}
                providerName={aiName}
                externalAgentName={externalAgentName || undefined}
                engineReady={health?.engine?.asr === 'ready'}
                engineNotice={engineNotice}
                ttsMode={activeTtsMode as 'breeze' | 'system' | 'api'}
                asrMode={activeAsrMode as 'local' | 'api'}
                persona={activePersona}
                memoryCount={showMemoryBadge ? memoryCount : 0}
                onOpenApiSettings={() => openSettings('api')}
                onOpenPersonaSettings={() => openSettings('persona')}
                onPickSuggestion={handlePickSuggestion}
                onStartCall={() => void startCall()}
              />
            </div>
          ) : (
            <MessageList
              conversationId={activeId || 'empty'}
              messages={messages}
              pinSignal={pinSignal}
              streamingMsgId={stream?.convId === activeId ? stream.msgId : null}
              speakingMsgId={speech.state.messageId}
              speakingPhase={speech.state.phase}
              onSpeak={handleSpeakMessage}
              onStopSpeak={speech.stop}
              onRegenerate={regenerateMessage}
              onCopy={(text) => void handleCopy(text)}
              onRetryError={regenerateMessage}
              onOpenSettings={() => openSettings('api')}
            />
          )}
        </div>

        <TerminalPanel visible={terminalOpen} onClose={() => setTerminalOpen(false)} />

        <Composer
          value={input}
          onChange={setInput}
          onSend={() => sendMessage(input)}
          onStop={stopGenerating}
          streaming={!!stream}
          busy={transcribing}
          autoSpeak={config?.auto_speak ?? true}
          onToggleAutoSpeak={() => void handleToggleAutoSpeak()}
          webSearchEnabled={config?.web_search_enabled ?? true}
          webSearchAvailable={webSearchSupported(config)}
          webSearchBlockedByComputer={computerMode}
          onToggleWebSearch={() => void handleToggleWebSearch()}
          computerMode={computerMode}
          onToggleComputerMode={handleToggleComputerModeClick}
          onStartCall={() => void startCall()}
          onStartRecording={() => void startRecording()}
          recordPhase={transcribing ? 'transcribing' : recorder.phase}
          elapsedMs={recorder.elapsedMs}
          levelsRef={recorder.levelsRef}
          onFinishRecording={handleFinishRecording}
          onCancelRecording={handleCancelRecording}
          inputRef={inputRef}
          aiName={aiName}
          terminalOpen={terminalOpen}
          onToggleTerminal={() => setTerminalOpen((open) => !open)}
          externalAgentActive={externalAgentActive}
          externalAgentName={externalAgentName}
          voiceHint={voiceModeHint}
        />
      </div>

      {callPhase === 'off' && computerPreview?.running && stream?.msgId === computerPreview.msgId && (
        <ComputerDock preview={computerPreview} aiName={aiName} onStop={stopGenerating} />
      )}

      <ComputerModeDialog
        open={computerDialogOpen}
        aiName={aiName}
        onCancel={() => setComputerDialogOpen(false)}
        onConfirm={() => void enableComputerMode()}
      />

      <KeyDialog
        open={keyDialogOpen}
        saving={keySaving}
        hint={config?.has_api_key ? config.api_key_hint : undefined}
        error={keyError}
        providerName={aiName}
        keyUrl={currentApiProvider?.api_key_url || ''}
        placeholder={currentApiProvider?.key_placeholder || 'sk-...'}
        onSave={(key) => void handleSaveKey(key)}
        onClose={() => {
          if (!keySaving) setKeyDialogOpen(false);
        }}
        onOpenSettings={() => openSettings('api')}
      />

      {configResp && settingsOpen && (
        <SettingsModal
          open={settingsOpen}
          initialTab={settingsTab}
          config={configResp.config}
          personas={configResp.personas || []}
          personaLimits={configResp.persona_limits}
          personaStats={configResp.persona_stats}
          memories={configResp.memories || []}
          memoryStats={configResp.memory_stats}
          memoryCategories={configResp.memory_categories || ['用户画像', '偏好', '重要事项', '关系', '习惯', '其他']}
          memoryLimits={configResp.memory_limits}
          voices={configResp.voices}
          customVoices={configResp.custom_voices || []}
          voiceStyles={configResp.voice_styles || []}
          presets={configResp.model_presets}
          apiProviders={configResp.api_providers || []}
          defaultSystemPrompt={configResp.default_system_prompt}
          backendInfo={backend.info}
          appVersion={configResp.version || backend.info?.appVersion || '1.0.0'}
          engineErrors={engineErrors}
          theme={theme}
          onThemeChange={setTheme}
          onClose={closeSettings}
          onSaved={applyConfigResponse}
          onAppearancePreview={setAppearancePreview}
          onClearHistory={handleClearHistory}
          onOpenDataDir={() => void window.voiceChat?.openDataDir()}
          onOpenLog={() => void window.voiceChat?.openLog()}
          onShowToast={(message, tone) => showToast(message, { tone })}
        />
      )}

      {callPhase !== 'off' && (
        <VoiceCallOverlay
          phase={callPhase}
          speechPhase={speech.state.phase}
          modelLabel={callModelLabel}
          voiceName={callVoiceName}
          userText={callUserText}
          assistantText={callAssistantText}
          notice={callNotice}
          searching={callSearching}
          error={callError}
          bargeIn={config?.call_barge_in ?? true}
          computerStep={activeCallComputer?.lastTitle || ''}
          computerShot={
            activeCallComputer?.dataUrl
              ? { dataUrl: activeCallComputer.dataUrl, caption: activeCallComputer.lastTitle }
              : null
          }
          levelsRef={callAudio.levelsRef}
          onOrbAction={handleCallOrbAction}
          onPrimaryAction={handleCallPrimaryAction}
          onHangup={endCall}
        />
      )}

      <Toasts toasts={toasts} onDismiss={dismissToast} />

      {backendExited && (
        <div className="crashed-overlay">
          <div className="crashed-card">
            <AlertTriangle size={30} strokeWidth={1.7} />
            <h2>本地语音服务已意外退出</h2>
            <p>后台服务进程已停止，语音识别、朗读与对话暂时不可用。你可以重新启动应用或先查看日志。</p>
            <div className="boot-actions">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void (window.voiceChat?.relaunchApp ? window.voiceChat.relaunchApp() : window.location.reload())}
              >
                <RefreshCw size={15} strokeWidth={1.9} />
                重新启动应用
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => void window.voiceChat?.openLog()}>
                <FileText size={15} strokeWidth={1.9} />
                查看日志
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}