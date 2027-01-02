import type {
  BackendConfig,
  BackendInfo,
  BalanceResponse,
  AgentListResponse,
  AgentTestResponse,
  ConfigResponse,
  ConnectionTestResponse,
  CustomVoiceCreateResponse,
  CustomVoiceDeleteResponse,
  HealthResponse,
  LocalModelsStatus,
  MemoryMutationResponse,
  ModelListResponse,
  PersonaMutationResponse,
  PersonaPayload,
  SpeechTestResponse,
  SystemVoicesResponse,
  TerminalStateResponse,
  WSMessage,
} from '../types';

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status = 0, code?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

type EventHandler = (msg: WSMessage) => void;
type ConnectionHandler = (connected: boolean) => void;
type ConfigDraft = Partial<BackendConfig> & {
  api_key?: string;
  clear_api_key?: boolean;
  clear_tts_api_key?: boolean;
  clear_stt_api_key?: boolean;
};

async function parseError(res: Response): Promise<ApiError> {
  let message = `请求失败（${res.status}）`;
  let code: string | undefined;
  try {
    const text = await res.text();
    if (text) {
      try {
        const data = JSON.parse(text);
        const detail = data?.detail ?? data?.message ?? data?.error;
        if (typeof detail === 'string') message = detail;
        else if (Array.isArray(detail)) message = detail.map((d) => String(d?.msg ?? d)).join('；');
        if (typeof data?.code === 'string') code = data.code;
      } catch {
        message = text.slice(0, 240);
      }
    }
  } catch {
    // ignore body parsing failure
  }
  return new ApiError(message, res.status, code);
}

export class BackendClient {
  info: BackendInfo | null = null;
  baseUrl = '';
  token = '';
  wsUrl = '';
  private ws: WebSocket | null = null;
  private closed = false;
  private eventHandler: EventHandler | null = null;
  private eventListeners = new Set<EventHandler>();
  private connectionHandler: ConnectionHandler | null = null;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private healthTimer: number | null = null;
  private healthInFlight = false;
  private reconnectAttempt = 0;
  private _connected = false;

  get connected(): boolean {
    return this._connected;
  }

  setEventHandler(handler: EventHandler | null): void {
    this.eventHandler = handler;
  }

  /** Additional WS event subscribers (used by the terminal panel). */
  addEventListener(handler: EventHandler): () => void {
    this.eventListeners.add(handler);
    return () => {
      this.eventListeners.delete(handler);
    };
  }

  setConnectionHandler(handler: ConnectionHandler | null): void {
    this.connectionHandler = handler;
  }

  async init(): Promise<void> {
    let info: BackendInfo;
    if (window.voiceChat?.getBackendInfo) {
      try {
        info = await window.voiceChat.getBackendInfo();
      } catch (err) {
        throw new ApiError(`无法连接本地语音服务：${(err as Error)?.message || '未知错误'}`);
      }
    } else {
      // Plain browser fallback for UI development: assumes a manually started backend.
      info = {
        ok: true,
        baseUrl: 'http://127.0.0.1:17860',
        wsUrl: 'ws://127.0.0.1:17860/ws?token=',
        token: '',
      };
    }
    if (!info?.ok || !info.baseUrl) {
      throw new ApiError(info?.error || '本地语音服务启动失败');
    }
    this.info = info;
    this.baseUrl = info.baseUrl.replace(/\/$/, '');
    this.token = info.token || '';
    this.wsUrl = info.wsUrl || `${this.baseUrl.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(this.token)}`;
    this.closed = false;
    this.connectWS();
  }

  private headers(extra?: Record<string, string>): Record<string, string> {
    const h: Record<string, string> = { ...(extra || {}) };
    if (this.token) h['X-App-Token'] = this.token;
    return h;
  }

  async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    let res: Response;
    try {
      res = await fetch(`${this.baseUrl}${path}`, {
        ...options,
        headers: this.headers({
          ...(options.body ? { 'Content-Type': 'application/json' } : {}),
          ...((options.headers as Record<string, string>) || {}),
        }),
      });
    } catch {
      throw new ApiError('无法连接本地语音服务，请确认应用仍在运行。', 0, 'network_error');
    }
    if (!res.ok) throw await parseError(res);
    return (await res.json()) as T;
  }

  async requestWav(path: string, body: Record<string, unknown>): Promise<ArrayBuffer> {
    let res: Response;
    try {
      res = await fetch(`${this.baseUrl}${path}`, {
        method: 'POST',
        headers: this.headers({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(body),
      });
    } catch {
      throw new ApiError('无法连接本地语音服务，请确认应用仍在运行。', 0, 'network_error');
    }
    if (!res.ok) throw await parseError(res);
    return await res.arrayBuffer();
  }

  // ------------------------------------------------------------- REST APIs
  // ------------------------------------------------------- optional local models
  async getLocalModelsStatus(): Promise<LocalModelsStatus> {
    return this.request<LocalModelsStatus>('/api/models/local/status');
  }

  async startLocalModelsDownload(mode: 'all' | 'breeze' | 'sensevoice' | 'breeze_f16'): Promise<LocalModelsStatus> {
    return this.request<LocalModelsStatus>('/api/models/local/download', {
      method: 'POST',
      body: JSON.stringify({ mode }),
    });
  }

  async cancelLocalModelsDownload(): Promise<LocalModelsStatus> {
    return this.request<LocalModelsStatus>('/api/models/local/cancel', { method: 'POST', body: JSON.stringify({}) });
  }

  async health(): Promise<HealthResponse> {
    return this.request<HealthResponse>('/health');
  }

  async getConfig(): Promise<ConfigResponse> {
    return this.request<ConfigResponse>('/api/config');
  }

  async updateConfig(patch: Record<string, unknown>): Promise<ConfigResponse> {
    return this.request<ConfigResponse>('/api/config', { method: 'PUT', body: JSON.stringify(patch) });
  }

  async clearApiKey(): Promise<ConfigResponse> {
    return this.request<ConfigResponse>('/api/config/api-key', { method: 'DELETE' });
  }

  async createCustomVoice(payload: {
    name: string;
    wav_base64: string;
    ref_text?: string;
    desc?: string;
    source_filename?: string;
  }): Promise<CustomVoiceCreateResponse> {
    return this.request<CustomVoiceCreateResponse>('/api/voices/custom', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async deleteCustomVoice(voiceId: string): Promise<CustomVoiceDeleteResponse> {
    return this.request<CustomVoiceDeleteResponse>(`/api/voices/custom/${encodeURIComponent(voiceId)}`, {
      method: 'DELETE',
    });
  }

  // ------------------------------------------------ long-term memory & personas
  async createMemory(payload: { content: string; category?: string; pinned?: boolean }): Promise<MemoryMutationResponse> {
    return this.request<MemoryMutationResponse>('/api/memory', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async updateMemory(
    memoryId: string,
    patch: { content?: string; category?: string; pinned?: boolean },
  ): Promise<MemoryMutationResponse> {
    return this.request<MemoryMutationResponse>(`/api/memory/${encodeURIComponent(memoryId)}`, {
      method: 'PUT',
      body: JSON.stringify(patch),
    });
  }

  async deleteMemory(memoryId: string): Promise<MemoryMutationResponse> {
    return this.request<MemoryMutationResponse>(`/api/memory/${encodeURIComponent(memoryId)}`, {
      method: 'DELETE',
    });
  }

  async clearMemories(): Promise<MemoryMutationResponse> {
    return this.request<MemoryMutationResponse>('/api/memory', { method: 'DELETE' });
  }

  async createPersona(payload: PersonaPayload): Promise<PersonaMutationResponse> {
    return this.request<PersonaMutationResponse>('/api/personas', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async updatePersona(personaId: string, payload: PersonaPayload): Promise<PersonaMutationResponse> {
    return this.request<PersonaMutationResponse>(`/api/personas/${encodeURIComponent(personaId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  async deletePersona(personaId: string): Promise<PersonaMutationResponse> {
    return this.request<PersonaMutationResponse>(`/api/personas/${encodeURIComponent(personaId)}`, {
      method: 'DELETE',
    });
  }

  async transcribe(wavBase64: string): Promise<{ text: string; elapsed_ms: number }> {
    return this.request<{ text: string; elapsed_ms: number }>('/api/asr', {
      method: 'POST',
      body: JSON.stringify({ wav_base64: wavBase64 }),
    });
  }

  async ttsPreview(
    text: string,
    voiceId: string,
    speed: number,
    instruction?: string,
    style?: string,
    draft?: ConfigDraft,
  ): Promise<ArrayBuffer> {
    const body: Record<string, unknown> = { text, voice_id: voiceId, speed };
    if (instruction) body.instruction = instruction;
    if (style) body.style = style;
    if (draft) body.draft = draft;
    return this.requestWav('/api/tts', body);
  }

  // ------------------------------------------------- balance & speech APIs
  async getBalance(): Promise<BalanceResponse> {
    return this.request<BalanceResponse>('/api/balance');
  }

  async queryBalance(draft: ConfigDraft): Promise<BalanceResponse> {
    return this.request<BalanceResponse>('/api/balance', {
      method: 'POST',
      body: JSON.stringify(draft),
    });
  }

  async systemVoices(): Promise<SystemVoicesResponse> {
    return this.request<SystemVoicesResponse>('/api/voices/system');
  }

  async testTtsApi(draft: ConfigDraft): Promise<SpeechTestResponse> {
    return this.request<SpeechTestResponse>('/api/test/tts', {
      method: 'POST',
      body: JSON.stringify(draft),
    });
  }

  async testSttApi(draft: ConfigDraft): Promise<SpeechTestResponse> {
    return this.request<SpeechTestResponse>('/api/test/stt', {
      method: 'POST',
      body: JSON.stringify(draft),
    });
  }

  async testConnection(draft: ConfigDraft): Promise<ConnectionTestResponse> {
    return this.request('/api/test/connection', {
      method: 'POST',
      body: JSON.stringify(draft),
    });
  }

  async testDeepSeek(draft: ConfigDraft): Promise<ConnectionTestResponse> {
    return this.testConnection(draft);
  }

  async listModels(draft: ConfigDraft): Promise<ModelListResponse> {
    return this.request('/api/models', {
      method: 'POST',
      body: JSON.stringify(draft),
    });
  }

  // ---------------------------------------------------------------- WebSocket
  private connectWS(): void {
    if (this.closed) return;
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) return;
    let ws: WebSocket;
    try {
      ws = new WebSocket(this.wsUrl);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      if (this.ws !== ws) return;
      this._connected = true;
      this.reconnectAttempt = 0;
      this.connectionHandler?.(true);
      if (this.pingTimer) window.clearInterval(this.pingTimer);
      this.pingTimer = window.setInterval(() => {
        if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: 'ping' }));
      }, 20000);
    };
    ws.onmessage = (ev) => {
      if (this.ws !== ws) return;
      try {
        const data = JSON.parse(String(ev.data)) as WSMessage;
        if (data && typeof data.type === 'string' && data.type !== 'pong') {
          this.eventHandler?.(data);
          if (this.eventListeners.size > 0) {
            for (const listener of Array.from(this.eventListeners)) {
              try {
                listener(data);
              } catch {
                // keep other subscribers alive
              }
            }
          }
        }
      } catch {
        // ignore malformed frames
      }
    };
    ws.onerror = () => {
      // onclose handles reconnect
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      const wasConnected = this._connected;
      this.ws = null;
      this._connected = false;
      if (this.pingTimer) {
        window.clearInterval(this.pingTimer);
        this.pingTimer = null;
      }
      if (wasConnected) this.connectionHandler?.(false);
      if (!this.closed) this.scheduleReconnect();
    };
  }

  private scheduleReconnect(): void {
    if (this.closed || this.reconnectTimer) return;
    const delay = Math.min(5000, 600 * Math.pow(1.5, this.reconnectAttempt++));
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connectWS();
    }, delay);
  }

  send(msg: Record<string, unknown>): boolean {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(msg));
      return true;
    }
    return false;
  }

  sendChat(
    requestId: string,
    messages: Array<{ role: string; content: string }>,
    voiceCall = false,
    computerUse = false,
    meta?: { conversationId?: string; conversationTitle?: string },
  ): boolean {
    const payload: Record<string, unknown> = { type: 'chat', request_id: requestId, messages };
    if (voiceCall) payload.voice_call = true;
    if (computerUse) payload.computer_use = true;
    if (meta?.conversationId) payload.conversation_id = meta.conversationId;
    if (meta?.conversationTitle) payload.conversation_title = meta.conversationTitle;
    return this.send(payload);
  }

  cancelChat(requestId: string): boolean {
    return this.send({ type: 'chat_cancel', request_id: requestId });
  }

  synthesize(requestId: string, text: string): boolean {
    return this.send({ type: 'synthesize', request_id: requestId, text });
  }

  cancelTts(requestId: string): boolean {
    return this.send({ type: 'tts_cancel', request_id: requestId });
  }

  // ------------------------------------------------------ external agents / terminal
  async listAgents(): Promise<AgentListResponse> {
    return this.request<AgentListResponse>('/api/agents');
  }

  async detectAgents(): Promise<AgentListResponse> {
    return this.request<AgentListResponse>('/api/agents/detect', { method: 'POST' });
  }

  async testAgent(payload: { engine: string; agent_command_custom?: string; agent_workspace?: string }): Promise<AgentTestResponse> {
    return this.request<AgentTestResponse>('/api/agents/test', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getTerminalState(): Promise<TerminalStateResponse> {
    return this.request<TerminalStateResponse>('/api/terminal/state');
  }

  sendTerminalExec(command: string, requestId?: string): boolean {
    return this.send({
      type: 'terminal_exec',
      request_id: requestId || `term-${Date.now().toString(36)}-${Math.floor(Math.random() * 1e6)}`,
      command,
    });
  }

  cancelTerminal(): boolean {
    return this.send({ type: 'terminal_cancel' });
  }

  setTerminalShell(shell: 'powershell' | 'cmd'): boolean {
    return this.send({ type: 'terminal_set_shell', shell });
  }

  clearTerminal(): boolean {
    return this.send({ type: 'terminal_clear' });
  }

  // ---------------------------------------------------------------- health polling
  startHealthPolling(callback: (health: HealthResponse | null) => void, intervalMs = 1500): void {
    this.stopHealthPolling();
    const tick = async () => {
      if (this.healthInFlight) return;
      this.healthInFlight = true;
      try {
        const health = await this.health();
        callback(health);
      } catch {
        callback(null);
      } finally {
        this.healthInFlight = false;
      }
    };
    void tick();
    this.healthTimer = window.setInterval(() => void tick(), intervalMs);
  }

  stopHealthPolling(): void {
    if (this.healthTimer) {
      window.clearInterval(this.healthTimer);
      this.healthTimer = null;
    }
  }

  close(): void {
    this.closed = true;
    this.stopHealthPolling();
    if (this.pingTimer) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.reconnectTimer) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        // ignore
      }
      this.ws = null;
    }
    this._connected = false;
  }
}

export const backend = new BackendClient();