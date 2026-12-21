import type { ChatMessage, Conversation, Theme } from '../types';

const CONV_KEY = 'yuliao.conversations.v1';
const ACTIVE_KEY = 'yuliao.activeId.v1';
const THEME_KEY = 'yuliao.theme.v1';

function safeGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Storage may be full or unavailable; chat still works for this session.
  }
}

export function loadConversations(): Conversation[] {
  const raw = safeGet(CONV_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: Conversation[] = [];
    for (const item of parsed.slice(0, 150)) {
      if (!item || typeof item !== 'object') continue;
      if (typeof item.id !== 'string' || !Array.isArray(item.messages)) continue;
      const messages: ChatMessage[] = (item.messages as unknown[])
        .filter(
          (m: unknown): m is Record<string, unknown> =>
            !!m &&
            typeof m === 'object' &&
            (m as { role?: unknown }).role !== undefined &&
            typeof (m as { content?: unknown }).content === 'string',
        )
        .map((m: Record<string, unknown>): ChatMessage => ({
          id: typeof m.id === 'string' ? m.id : `${Date.now()}-${Math.random()}`,
          role: m.role === 'assistant' ? ('assistant' as const) : ('user' as const),
          content: String(m.content ?? ''),
          reasoning: typeof m.reasoning === 'string' ? m.reasoning : undefined,
          createdAt: typeof m.createdAt === 'number' ? m.createdAt : Date.now(),
          model: typeof m.model === 'string' ? m.model : undefined,
          thinking: typeof m.thinking === 'boolean' ? m.thinking : undefined,
          voice: typeof m.voice === 'boolean' ? m.voice : undefined,
          stopped: typeof m.stopped === 'boolean' ? m.stopped : undefined,
          error:
            m.error && typeof m.error === 'object'
              ? {
                  message: String((m.error as { message?: unknown }).message ?? '出错了'),
                  code: typeof (m.error as { code?: unknown }).code === 'string' ? String((m.error as { code?: unknown }).code) : undefined,
                }
              : undefined,
        }))
        .filter((m: ChatMessage) => !(m.role === 'assistant' && !m.content && !m.error));
      out.push({
        id: item.id,
        title: typeof item.title === 'string' && item.title.trim() ? item.title : '新对话',
        createdAt: typeof item.createdAt === 'number' ? item.createdAt : Date.now(),
        updatedAt: typeof item.updatedAt === 'number' ? item.updatedAt : Date.now(),
        messages,
      });
    }
    return out.sort((a, b) => b.updatedAt - a.updatedAt);
  } catch {
    return [];
  }
}

export function saveConversations(list: Conversation[]): void {
  try {
    safeSet(CONV_KEY, JSON.stringify(list.slice(0, 150)));
  } catch {
    // ignore
  }
}

export function loadActiveId(): string | null {
  return safeGet(ACTIVE_KEY);
}

export function saveActiveId(id: string | null): void {
  if (id) safeSet(ACTIVE_KEY, id);
  else {
    try {
      window.localStorage.removeItem(ACTIVE_KEY);
    } catch {
      // ignore
    }
  }
}

export function loadTheme(): Theme {
  return safeGet(THEME_KEY) === 'dark' ? 'dark' : 'light';
}

export function saveTheme(theme: Theme): void {
  safeSet(THEME_KEY, theme);
}

export function clearConversationStorage(): void {
  try {
    window.localStorage.removeItem(CONV_KEY);
    window.localStorage.removeItem(ACTIVE_KEY);
  } catch {
    // ignore
  }
}