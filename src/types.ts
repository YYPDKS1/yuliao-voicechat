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

export interface BackendConfig {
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
}

export interface ConfigResponse {
  config: BackendConfig;
  voices: VoiceOption[];
  custom_voices?: VoiceOption[];
  voice_styles: VoiceStyle[];
  model_presets: ModelPreset[];
  api_providers: ApiProvider[];
  default_system_prompt: string;
  version: string;
}

export interface EngineHealth {
  asr: 'loading' | 'ready' | 'error';
  tts: 'loading' | 'ready' | 'error';
  ready: boolean;
  errors: Record<string, string>;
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

export type SettingsTabType = 'api' | 'voice' | 'general';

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