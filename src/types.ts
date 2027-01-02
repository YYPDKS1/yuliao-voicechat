export interface VoiceOption {
  id: string;
  name: string;
  gender: string;
  desc: string;
  tags?: string[];
  preview: string;
  instruction?: string;
  is_custom?: boolean;
  duration?: number;
  ref_text?: string;
  source_filename?: string;
  created_at?: number;
}

export interface CustomVoiceCreateResponse {
  ok: boolean;
  voice: VoiceOption;
  voices: VoiceOption[];
}

export interface CustomVoiceDeleteResponse {
  ok: boolean;
  deleted: string;
  voices: VoiceOption[];
  config: BackendConfig;
}

export interface VoiceStyle {
  id: string;
  name: string;
  desc: string;
  prompt?: string;
}

export interface ModelPreset {
  id: string;
  label: string;
  short: string;
  desc: string;
  model: string;
  thinking: boolean;
  reasoning_effort: 'high' | 'max';
  vision?: boolean;
}

export type ApiProtocol = 'openai' | 'anthropic';

export interface ApiProvider {
  id: string;
  name: string;
  group: string;
  protocol: ApiProtocol;
  base_url: string;
  api_key_url: string;
  key_required: boolean;
  key_placeholder: string;
  desc: string;
  default_models: string[];
}

export interface FetchedModel {
  id: string;
  name?: string;
}

export interface ModelListResponse {
  ok: boolean;
  models: FetchedModel[];
  source: 'api' | 'fallback' | 'none';
  count: number;
  message?: string;
  code?: string;
  elapsed_ms?: number;
}

export interface ConnectionTestResponse {
  ok: boolean;
  message: string;
  model?: string;
  code?: string;
  provider?: string;
}

export interface Persona {
  id: string;
  name: string;
  tagline: string;
  description: string;
  system_prompt: string;
  speaking_style: string;
  boundaries: string;
  greeting: string;
  builtin: boolean;
  created_at?: number;
  updated_at?: number;
}

export interface PersonaLimits {
  max_custom: number;
  max_name_chars: number;
  max_tagline_chars: number;
  max_desc_chars: number;
  max_prompt_chars: number;
  max_style_chars: number;
  max_boundaries_chars: number;
  max_greeting_chars: number;
}

export interface PersonaStats {
  total: number;
  builtin: number;
  custom: number;
  max_custom: number;
}

export interface PersonaPayload {
  name: string;
  tagline?: string;
  description?: string;
  system_prompt: string;
  speaking_style?: string;
  boundaries?: string;
  greeting?: string;
}

export interface PersonaMutationResponse {
  ok: boolean;
  persona?: Persona;
  personas: Persona[];
  active_id?: string;
  deleted?: string;
  config?: ConfigResponse;
}

export interface MemoryItem {
  id: string;
  content: string;
  category: string;
  pinned: boolean;
  source: string;
  created_at: number;
  updated_at: number;
  conversation_id?: string;
  conversation_title?: string;
}

export interface MemoryStats {
  total: number;
  pinned: number;
  auto: number;
  explicit: number;
  manual: number;
  max_items: number;
  updated_at: number;
}

export interface MemoryLimits {
  max_items: number;
  max_chars: number;
}

export interface MemoryMutationResponse {
  ok: boolean;
  memory?: MemoryItem;
  memories: MemoryItem[];
  stats: MemoryStats;
  deleted?: string | number;
}

export interface WebSearchSource {
  type?: string;
  url: string;
  title: string;
  snippet?: string;
  site_name?: string;
  site_icon?: string;
  published_at?: string;
}

export interface WebSearchAction {
  type: 'search' | 'open_page' | 'find_in_page' | 'read_link' | string;
  queries?: string[];
  url?: string;
  pattern?: string;
}

export interface WebSearchCall {
  index: number;
  step?: number;
  id: string;
  type: string;
  kind: string;
  action: WebSearchAction;
  status?: string;
  sources?: WebSearchSource[];
  page?: { url: string; title: string; published_at?: string } | null;
  error?: { code: string } | null;
}

export interface CitationAnnotation {
  type?: string;
  url: string;
  title: string;
  start_index: number;
  end_index: number;
}

export interface CitationSource {
  number: number;
  url: string;
  title: string;
  host: string;
  siteName?: string;
  snippet?: string;
}

export type GlassMode = 'off' | 'frosted' | 'liquid';
export type AgentEngine = '' | 'dsh' | 'codex' | 'claude' | 'gemini' | 'opencode' | 'qwen' | 'custom';
export type TerminalShell = 'powershell' | 'cmd';

export interface AgentInfo {
  id: Exclude<AgentEngine, ''>;
  name: string;
  short_name?: string;
  description: string;
  install: string;
  docs: string;
  available: boolean;
  path: string;
  version: string;
  command_preview: string;
  custom?: boolean;
}

export interface AgentListResponse {
  ok: boolean;
  agents: AgentInfo[];
}

export interface AgentTestResponse {
  ok: boolean;
  message: string;
  detail?: string;
  path?: string;
  version?: string;
  elapsed_ms?: number;
}

export interface TerminalOutputLine {
  stream: 'stdout' | 'stderr' | 'system';
  text: string;
}

export interface TerminalEntry {
  id: string;
  command: string;
  shell: TerminalShell;
  cwd: string;
  started_at: number;
  ended_at?: number | null;
  status: 'running' | 'success' | 'error' | 'timeout' | 'cancelled';
  exit_code?: number | null;
  note?: string;
  output?: TerminalOutputLine[];
}

export interface TerminalState {
  shell: TerminalShell;
  cwd: string;
  busy: boolean;
  running_id?: string | null;
  history: TerminalEntry[];
}

export interface TerminalStateResponse {
  ok: boolean;
  state: TerminalState;
}
export type AppearancePalette = 'mono' | 'warm' | 'cool' | 'forest' | 'sakura' | 'violet' | 'custom';
export type UiStyle = 'minimal' | 'soft' | 'sharp' | 'editorial' | 'neon';

/** User-customisable appearance (2.7.0): background image, glass material,
 * accent colour, overall colour tone and overall UI style. */
export interface AppearanceSettings {
  appearance_bg_image: string;
  appearance_bg_blur: number;
  appearance_bg_dim: number;
  appearance_glass_mode: GlassMode;
  appearance_glass_strength: number;
  appearance_accent: string;
  appearance_palette: AppearancePalette;
  appearance_tone: string;
  appearance_ui_style: UiStyle;
}

export interface BackendConfig extends AppearanceSettings {
  has_api_key: boolean;
  api_key_hint: string;
  provider: string;
  protocol: ApiProtocol;
  base_url: string;
  model: string;
  thinking: boolean;
  reasoning_effort: 'high' | 'max';
  temperature: number;
  system_prompt: string;
  voice_id: string;
  voice_speed: number;
  voice_instruction: string;
  voice_style: string;
  auto_speak: boolean;
  auto_send: boolean;
  auto_stop: boolean;
  asr_language: string;
  call_barge_in: boolean;
  persona_id: string;
  memory_enabled: boolean;
  memory_auto_capture: boolean;
  web_search_enabled?: boolean;
  tts_engine?: 'breeze' | 'system' | 'api';
  tts_system_voice?: string;
  tts_api_base_url?: string;
  tts_api_key?: string;
  tts_api_model?: string;
  tts_api_voice?: string;
  tts_api_format?: 'wav' | 'mp3';
  tts_input_chars?: number;
  tts_model_quality?: 'q8_0' | 'f16';
  has_tts_api_key?: boolean;
  tts_api_key_hint?: string;
  stt_engine?: 'local' | 'api';
  stt_api_base_url?: string;
  stt_api_key?: string;
  stt_api_model?: string;
  has_stt_api_key?: boolean;
  stt_api_key_hint?: string;
  agent_engine?: AgentEngine;
  agent_workspace?: string;
  agent_command_custom?: string;
  agent_timeout_sec?: number;
  terminal_shell?: TerminalShell;
  terminal_cwd?: string;
  terminal_ai_enabled?: boolean;
  terminal_timeout_sec?: number;
}

export interface BalanceEntry {
  currency: string;
  total_balance: number | null;
  granted_balance?: number | null;
  topped_up_balance?: number | null;
  total_credits?: number;
  total_usage?: number;
}

export interface BalanceResponse {
  ok: boolean;
  supported?: boolean;
  provider?: string;
  source?: string;
  is_available?: boolean | null;
  balances?: BalanceEntry[];
  currency?: string | null;
  total_balance?: number | null;
  granted_balance?: number | null;
  topped_up_balance?: number | null;
  detail?: string;
  message: string;
  code?: string;
  checked_at?: number;
}

export interface SystemVoice {
  name: string;
  culture: string;
  gender: string;
  enabled?: boolean;
}

export interface SystemVoicesResponse {
  ok: boolean;
  voices: SystemVoice[];
  default_voice?: string;
  count?: number;
  message?: string;
}

export interface SpeechTestResponse {
  ok: boolean;
  message: string;
  code?: string;
  media_type?: string;
  bytes?: number;
  elapsed_ms?: number;
  sample_text?: string;
}

export interface ChatStats {
  elapsed_ms: number;
  gen_ms: number;
  ttft_ms: number | null;
  output_chars: number;
  output_tokens: number;
  tokens_per_sec: number;
  speed_source: 'actual' | 'estimate' | 'none';
  prompt_tokens: number;
  completion_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cache_hit_tokens: number;
  cache_miss_tokens: number;
  cache_total_tokens: number;
  cache_hit_rate: number | null;
  has_cache_data: boolean;
  rounds: number;
  final: boolean;
}

export interface ConfigResponse {
  config: BackendConfig;
  voices: VoiceOption[];
  custom_voices?: VoiceOption[];
  voice_styles: VoiceStyle[];
  model_presets: ModelPreset[];
  api_providers: ApiProvider[];
  default_system_prompt: string;
  personas?: Persona[];
  persona_limits?: PersonaLimits;
  persona_stats?: PersonaStats;
  memories?: MemoryItem[];
  memory_stats?: MemoryStats;
  memory_categories?: string[];
  memory_limits?: MemoryLimits;
  version: string;
}

export interface EngineHealth {
  asr: 'loading' | 'ready' | 'error' | 'unavailable';
  tts: 'loading' | 'ready' | 'error' | 'unavailable';
  ready: boolean;
  errors: Record<string, string>;
  tts_mode?: 'breeze' | 'system' | 'api';
  asr_mode?: 'local' | 'api';
  tts_label?: string;
  asr_label?: string;
  local_models?: { asr: boolean; tts: boolean; all: boolean; optional: boolean };
}

export interface LocalModelComponent {
  id: 'breeze_model' | 'breeze_runtime' | 'sensevoice' | 'breeze_model_f16';
  label: string;
  size: number;
  installed: boolean;
}

export interface LocalModelJob {
  state: 'running' | 'deploying' | 'done' | 'error' | 'cancelled';
  mode: 'breeze' | 'all' | 'sensevoice' | 'breeze_f16' | string;
  include_asr?: boolean;
  current: string | null;
  current_label: string;
  phase: string;
  downloaded: number;
  total: number;
  percent: number;
  overall_percent: number;
  speed_bps: number;
  eta_sec: number | null;
  message: string;
  error: string | null;
  started_at?: number;
  updated_at?: number;
  finished_at?: number | null;
  components?: string[];
  completed?: string[];
}

export interface LocalModelsStatus {
  ok: boolean;
  bundled: boolean;
  installed: { breeze: boolean; asr: boolean; all: boolean };
  components: LocalModelComponent[];
  f16_model?: LocalModelComponent;
  job: LocalModelJob | null;
  running: boolean;
  paths?: { models_dir: string; breeze_dir: string };
  total_size: number;
  breeze_size: number;
  asr_size: number;
}

export interface HealthResponse {
  status: string;
  version: string;
  engine: EngineHealth;
  pid: number;
  time: number;
}

export interface BackendInfo {
  ok: boolean;
  baseUrl?: string;
  wsUrl?: string;
  token?: string;
  logPath?: string;
  dataDir?: string;
  isPackaged?: boolean;
  appVersion?: string;
  liteMode?: boolean;
  error?: string;
}

export type Role = 'user' | 'assistant';

export interface ComputerStep {
  id: string;
  index: number;
  tool: string;
  title: string;
  status: 'running' | 'done' | 'error';
  detail?: string;
  elapsedMs?: number;
}

export interface MouseChannelState {
  id: string;
  index: number;
  role: 'main' | 'sub';
  label: string;
  color: string;
  x: number;
  y: number;
  busy?: boolean;
  pressed?: string[];
  lastAction?: string;
  updatedAt?: number;
}

export interface ComputerPreview {
  requestId: string;
  msgId: string;
  dataUrl: string;
  width: number;
  height: number;
  caption: string;
  lastTitle: string;
  stepCount: number;
  running: boolean;
  display?: number;
  displayLeft?: number;
  displayTop?: number;
  displayWidth?: number;
  displayHeight?: number;
  mice?: MouseChannelState[];
}

export interface ChatMessage {
  id: string;
  role: Role;
  content: string;
  reasoning?: string;
  createdAt: number;
  model?: string;
  thinking?: boolean;
  voice?: boolean;
  computer?: boolean;
  computerSteps?: ComputerStep[];
  webSearchCalls?: WebSearchCall[];
  citations?: CitationAnnotation[];
  stats?: ChatStats;
  error?: { message: string; code?: string };
  stopped?: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: ChatMessage[];
}

export interface StreamState {
  requestId: string;
  convId: string;
  msgId: string;
}

export interface WSMessage {
  type: string;
  request_id?: string;
  content?: string;
  reasoning?: string;
  message?: string;
  code?: string;
  wav?: string;
  seq?: number;
  text?: string;
  duration_ms?: number;
  stage?: string;
  step?: number;
  call?: WebSearchCall;
  server_tool_calls?: WebSearchCall[] | unknown;
  annotations?: CitationAnnotation[] | unknown;
  [key: string]: unknown;
}

export interface ToastItem {
  id: number;
  message: string;
  actionLabel?: string;
  onAction?: () => void;
  tone?: 'default' | 'error';
}

export type Theme = 'light' | 'dark';

export type SettingsTabType = 'api' | 'persona' | 'voice' | 'agent' | 'general';

export type VoiceCallPhase =
  | 'off'
  | 'connecting'
  | 'listening'
  | 'transcribing'
  | 'thinking'
  | 'working'
  | 'speaking'
  | 'paused'
  | 'error';