import type {
  BackendConfig,
  CitationAnnotation,
  CitationSource,
  WebSearchCall,
  WebSearchSource,
} from '../types';

/** Web search is provided exclusively by DeepSeek's official server-side tools. */
export function webSearchSupported(
  cfg?: Pick<BackendConfig, 'provider' | 'protocol' | 'model'> | { provider?: string; protocol?: string; model?: string } | null,
): boolean {
  if (!cfg) return false;
  const provider = (cfg.provider || 'deepseek').trim().toLowerCase();
  const protocol = (cfg.protocol || 'openai').trim().toLowerCase();
  const model = (cfg.model || '').trim().toLowerCase();
  return provider === 'deepseek' && protocol === 'openai' && model === 'deepseek-flash';
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : value === null || value === undefined ? fallback : String(value);
}

function asInt(value: unknown, fallback = 0): number {
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

function normalizeSource(raw: unknown): WebSearchSource | null {
  const m = asRecord(raw);
  if (!m) return null;
  const url = asString(m.url).trim();
  if (!url) return null;
  return {
    type: asString(m.type, 'url') || 'url',
    url,
    title: asString(m.title) || url,
    snippet: asString(m.snippet),
    site_name: asString(m.site_name),
    site_icon: asString(m.site_icon),
    published_at: asString(m.published_at ?? m.page_age),
  };
}

export function normalizeWebSearchCall(raw: unknown, stepIndex = 0): WebSearchCall | null {
  const m = asRecord(raw);
  if (!m) return null;
  const rawAction = asRecord(m.action) || {};
  const actionType = asString(rawAction.type, 'search') || 'search';
  const rawQueries = Array.isArray(rawAction.queries) ? rawAction.queries : [];
  const action: WebSearchCall['action'] = { type: actionType };
  if (actionType === 'search') {
    action.queries = rawQueries.map((q) => asString(q).trim()).filter(Boolean);
  } else {
    action.url = asString(rawAction.url);
    if (actionType === 'find_in_page') action.pattern = asString(rawAction.pattern);
  }
  const sources: WebSearchSource[] = [];
  if (Array.isArray(m.sources)) {
    for (const item of m.sources) {
      const src = normalizeSource(item);
      if (src) sources.push(src);
    }
  }
  const rawPage = asRecord(m.page);
  const pageUrl = rawPage ? asString(rawPage.url) : '';
  const page = rawPage && pageUrl
    ? {
        url: pageUrl,
        title: asString(rawPage.title) || pageUrl,
        published_at: asString(rawPage.published_at),
      }
    : null;
  const rawError = asRecord(m.error);
  const errorCode = rawError ? asString(rawError.code) : typeof m.error === 'string' ? m.error : '';
  return {
    index: asInt(m.index, 0),
    step: asInt(m.step, stepIndex),
    id: asString(m.id),
    type: asString(m.type, 'deepseek_web_search') || 'deepseek_web_search',
    kind: asString(m.kind, 'search') || 'search',
    action,
    status: asString(m.status),
    sources,
    page,
    error: errorCode ? { code: errorCode } : null,
  };
}

/** Convert the final `server_tool_calls` steps from `chat_done` into a flat call list. */
export function flattenServerSteps(raw: unknown, existingStep: number = 0): WebSearchCall[] {
  const out: WebSearchCall[] = [];
  if (!Array.isArray(raw)) return out;
  raw.forEach((rawStep, pos) => {
    const step = asRecord(rawStep);
    if (!step) return;
    const stepNo = asInt(step.index, pos);
    const calls = Array.isArray(step.calls) ? step.calls : [];
    calls.forEach((rawCall, callPos) => {
      const call = normalizeWebSearchCall(rawCall, stepNo);
      if (!call) return;
      call.index = callPos;
      call.step = stepNo;
      out.push(call);
    });
  });
  void existingStep;
  return out;
}

/** Merge a live `web_search` WebSocket event into the current message's calls. */
export function mergeLiveSearchCall(
  existing: WebSearchCall[],
  step: number,
  stage: string,
  rawCall: unknown,
): WebSearchCall[] {
  const incoming = normalizeWebSearchCall(rawCall, step);
  if (!incoming) return existing;
  incoming.step = step;
  const idx = existing.findIndex((c) =>
    incoming.id && c.id ? c.id === incoming.id : c.step === step && c.index === incoming.index,
  );
  if (idx < 0) {
    if (stage === 'call_completed' && !incoming.status) incoming.status = 'completed';
    return [...existing, incoming];
  }
  const prev = existing[idx];
  const keepPrevAction =
    incoming.action.type === 'search' &&
    (incoming.action.queries?.length ?? 0) === 0 &&
    prev.action.type === 'search' &&
    (prev.action.queries?.length ?? 0) > 0;
  const merged: WebSearchCall = {
    ...prev,
    ...incoming,
    type: incoming.type || prev.type,
    kind: prev.kind && prev.kind !== 'search' ? prev.kind : incoming.kind || prev.kind,
    action: keepPrevAction ? prev.action : incoming.action,
    sources: incoming.sources && incoming.sources.length > 0 ? incoming.sources : prev.sources ?? [],
    page: incoming.page ?? prev.page ?? null,
    error: incoming.error ?? prev.error ?? null,
    status: stage === 'call_completed' ? incoming.status || 'completed' : incoming.status || prev.status,
  };
  const next = [...existing];
  next[idx] = merged;
  return next;
}

export function normalizeAnnotations(raw: unknown): CitationAnnotation[] {
  const out: CitationAnnotation[] = [];
  if (!Array.isArray(raw)) return out;
  for (const item of raw) {
    const m = asRecord(item);
    if (!m) continue;
    const source = asRecord(m.url_citation) || m;
    const url = asString(source.url).trim();
    if (!url) continue;
    const start = Math.max(0, asInt(source.start_index, 0));
    const end = Math.max(start, asInt(source.end_index, start));
    out.push({
      type: 'url_citation',
      url,
      title: asString(source.title) || url,
      start_index: start,
      end_index: end,
    });
  }
  return out;
}

export function prettyHost(url: string): string {
  try {
    const host = new URL(url).hostname.replace(/^www\./i, '');
    return host || url;
  } catch {
    return url;
  }
}

export function searchCallSummary(calls: WebSearchCall[]): { searches: number; pages: number } {
  let searches = 0;
  let pages = 0;
  for (const c of calls) {
    if (c.action.type === 'search') searches += 1;
    else if (c.action.type === 'open_page' || c.action.type === 'find_in_page' || c.action.type === 'read_link') pages += 1;
  }
  return { searches, pages };
}

export function isSearchCallPending(call: WebSearchCall): boolean {
  return !call.status || call.status === 'running' || call.status === 'in_progress';
}

function hostOf(url: string): string {
  return prettyHost(url);
}

/**
 * Assign stable reference numbers (annotations first, then any uncited results),
 * collect display metadata, and inject numbered inline citation links into the
 * final answer using Unicode code-point offsets from DeepSeek's annotations.
 */
export function buildCitationView(
  content: string,
  calls: WebSearchCall[],
  rawAnnotations: CitationAnnotation[] | undefined,
  streaming: boolean,
): { content: string; sources: CitationSource[] } {
  const annotations = normalizeAnnotations(rawAnnotations);
  const meta = new Map<string, WebSearchSource>();
  const order: string[] = [];
  const addUrl = (url: string, info?: Partial<WebSearchSource>) => {
    if (!url) return;
    if (!meta.has(url)) {
      meta.set(url, {
        type: 'url',
        url,
        title: info?.title || url,
        snippet: info?.snippet || '',
        site_name: info?.site_name || '',
        site_icon: info?.site_icon || '',
        published_at: info?.published_at || '',
      });
      order.push(url);
    } else if (info) {
      const prev = meta.get(url)!;
      meta.set(url, {
        ...prev,
        title: prev.title && prev.title !== url ? prev.title : info.title || prev.title,
        snippet: prev.snippet || info.snippet || '',
        site_name: prev.site_name || info.site_name || '',
        site_icon: prev.site_icon || info.site_icon || '',
        published_at: prev.published_at || info.published_at || '',
      });
    }
  };
  for (const call of calls) {
    for (const src of call.sources ?? []) addUrl(src.url, src);
    if (call.page?.url) addUrl(call.page.url, { title: call.page.title, published_at: call.page.published_at });
  }

  const numbered = new Map<string, number>();
  const ordered: string[] = [];
  for (const a of annotations) {
    if (!numbered.has(a.url)) {
      ordered.push(a.url);
      numbered.set(a.url, ordered.length);
      const info = meta.get(a.url);
      const title = a.title && a.title !== a.url ? a.title : info?.title && info.title !== a.url ? info.title : a.title || a.url;
      addUrl(a.url, { ...(info || {}), title });
    }
  }
  for (const url of order) {
    if (!numbered.has(url)) {
      ordered.push(url);
      numbered.set(url, ordered.length);
    }
  }

  const sources: CitationSource[] = ordered.map((url) => {
    const info = meta.get(url);
    return {
      number: numbered.get(url) || 0,
      url,
      title: info?.title && info.title !== url ? info.title : info?.site_name || url,
      host: hostOf(url),
      siteName: info?.site_name || undefined,
      snippet: info?.snippet || undefined,
    };
  });

  if (streaming || !content || annotations.length === 0) {
    return { content, sources };
  }

  const chars = Array.from(content);
  const markers = new Map<number, string[]>();
  const seenAt = new Set<string>();
  for (const a of annotations) {
    const n = numbered.get(a.url);
    if (!n) continue;
    const pos = Math.min(chars.length, Math.max(0, a.end_index));
    const dedupe = `${pos}|${a.url}`;
    if (seenAt.has(dedupe)) continue;
    seenAt.add(dedupe);
    const safeUrl = a.url.replace(/\s+/g, '').replace(/>/g, '%3E');
    const marker = `[${n}](<${safeUrl}>)`;
    const list = markers.get(pos) || [];
    list.push(marker);
    markers.set(pos, list);
  }
  if (markers.size === 0) return { content, sources };

  let out = '';
  for (let i = 0; i <= chars.length; i += 1) {
    const list = markers.get(i);
    if (list) out += list.join('');
    if (i < chars.length) out += chars[i];
  }
  return { content: out, sources };
}