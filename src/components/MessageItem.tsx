import { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertCircle,
  Check,
  Copy,
  Database,
  Gauge,
  Globe,
  Loader2,
  Monitor,
  RotateCcw,
  Search,
  Settings,
  Sparkles,
  Square,
  Volume2,
  Zap,
} from 'lucide-react';
import type { ChatMessage, ChatStats, WebSearchCall } from '../types';
import { modelDisplayName, formatClock } from '../lib/format';
import {
  buildCitationView,
  isSearchCallPending,
  searchCallSummary,
} from '../lib/search';
import { Logo } from './Logo';

const markdownComponents: Components = {
  a: ({ node: _node, children, ...props }) => {
    const text = Array.isArray(children) ? children.map((c) => String(c ?? '')).join('') : String(children ?? '');
    const isCitation = /^\d+$/.test(text.trim());
    return (
      <a
        {...props}
        className={isCitation ? 'citation-link' : undefined}
        title={isCitation ? `查看来源 ${text.trim()}` : undefined}
        target="_blank"
        rel="noreferrer"
      >
        {children}
      </a>
    );
  },
};

function describeSearchCall(call: WebSearchCall): { label: string; detail: string } {
  const action = call.action || { type: 'search' };
  const queries = action.queries ?? [];
  if (action.type === 'search') {
    const deep = /deep/i.test(call.kind || '');
    return {
      label: deep ? '深度搜索' : queries.length > 1 ? `搜索 ${queries.length} 组关键词` : '搜索',
      detail: queries.join(' · ') || (deep ? '正在深度检索资料' : '正在搜索网页'),
    };
  }
  if (action.type === 'open_page') {
    return { label: '打开网页', detail: call.page?.title || action.url || '' };
  }
  if (action.type === 'find_in_page') {
    return { label: '页内查找', detail: action.pattern ? `“${action.pattern}” · ${action.url || ''}` : action.url || '' };
  }
  if (action.type === 'read_link') {
    return { label: '读取链接', detail: action.url || '' };
  }
  return { label: '联网检索', detail: action.url || queries.join(' · ') };
}

interface MessageItemProps {
  message: ChatMessage;
  streaming: boolean;
  isLastAssistant: boolean;
  speaking: boolean;
  speakingPhase: 'idle' | 'synthesizing' | 'playing';
  onSpeak: (message: ChatMessage) => void;
  onStopSpeak: () => void;
  onRegenerate: (message: ChatMessage) => void;
  onCopy: (text: string) => void;
  onRetryError: (message: ChatMessage) => void;
  onOpenSettings: () => void;
}

function settingsHelpful(code?: string): boolean {
  return (
    !!code &&
    [
      'no_api_key',
      'auth_error',
      'invalid_model',
      'not_found',
      'bad_request',
      'insufficient_balance',
      'vision_unsupported',
      'tools_unsupported',
      'web_search_unsupported',
    ].includes(code)
  );
}

function formatSpeed(stats: ChatStats): string {
  if (stats.tokens_per_sec <= 0) return '—';
  const value = stats.tokens_per_sec >= 100 ? Math.round(stats.tokens_per_sec).toString() : stats.tokens_per_sec.toFixed(1);
  return `${stats.speed_source === 'estimate' && !stats.final ? '≈ ' : ''}${value} tok/s`;
}

function formatCacheRate(stats: ChatStats): string {
  if (!stats.has_cache_data || stats.cache_hit_rate === null) return '—';
  const pct = stats.cache_hit_rate * 100;
  return `${pct >= 99.95 ? '100' : pct >= 10 ? pct.toFixed(0) : pct.toFixed(1)}%`;
}

function formatTtft(ms: number | null): string {
  if (ms === null) return '—';
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`;
}

export function MessageItem({
  message,
  streaming,
  isLastAssistant,
  speaking,
  speakingPhase,
  onSpeak,
  onStopSpeak,
  onRegenerate,
  onCopy,
  onRetryError,
  onOpenSettings,
}: MessageItemProps) {
  const [copied, setCopied] = useState(false);
  const [reasoningOpen, setReasoningOpen] = useState<boolean>(() => !message.content && !!message.reasoning);
  const hadReasoningRef = useRef(!!message.reasoning);
  const hadContentRef = useRef(!!message.content);
  const steps = message.computerSteps ?? [];
  const [stepsOpen, setStepsOpen] = useState(false);
  const webCalls = useMemo(() => message.webSearchCalls ?? [], [message.webSearchCalls]);
  const [searchOpen, setSearchOpen] = useState(false);
  const hadSearchRef = useRef(webCalls.length > 0);
  const hadContentForSearchRef = useRef(!!message.content);

  useEffect(() => {
    if (streaming && steps.length > 0) setStepsOpen(true);
  }, [streaming, steps.length]);

  // Live UX: open search activity while the model is searching, fold it once the answer starts.
  useEffect(() => {
    const hasContent = !!message.content;
    if (streaming) {
      if (webCalls.length > 0 && !hadSearchRef.current && !hasContent) setSearchOpen(true);
      if (hasContent && !hadContentForSearchRef.current) setSearchOpen(false);
    }
    hadSearchRef.current = webCalls.length > 0;
    hadContentForSearchRef.current = hasContent;
  }, [streaming, webCalls.length, message.content]);

  const citationView = useMemo(
    () => buildCitationView(message.content || '', webCalls, message.citations, streaming),
    [message.content, webCalls, message.citations, streaming],
  );

  // Live UX: expand reasoning as soon as it starts streaming, collapse it when the answer begins.
  useEffect(() => {
    const hasReasoning = !!message.reasoning;
    const hasContent = !!message.content;
    if (streaming) {
      if (hasReasoning && !hadReasoningRef.current && !hasContent) setReasoningOpen(true);
      if (hasContent && !hadContentRef.current && hadReasoningRef.current) setReasoningOpen(false);
    }
    hadReasoningRef.current = hasReasoning;
    hadContentRef.current = hasContent;
  }, [message.reasoning, message.content, streaming]);

  if (message.role === 'user') {
    return (
      <div className="msg msg-user">
        <div className="msg-user-bubble">{message.content}</div>
      </div>
    );
  }

  const handleCopy = () => {
    onCopy(message.content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  const stepRunning = steps.some((st) => st.status === 'running');
  const searchPending = webCalls.some(isSearchCallPending);
  const searchRunning = streaming && webCalls.length > 0 && searchPending;
  const searchCounts = searchCallSummary(webCalls);
  const showTyping = streaming && !message.content && !stepRunning;
  const showReasoning = !!message.reasoning || (streaming && !!message.thinking && !message.content);
  const modelLabel = message.model ? modelDisplayName({ model: message.model, thinking: message.thinking }) : '';
  const showActions = !streaming && !!message.content;
  const sources = citationView.sources;
  const hasAnswerCitations = (message.citations?.length ?? 0) > 0;
  const searchMeta = [
    searchCounts.searches > 0 ? `${searchCounts.searches} 次搜索` : '',
    searchCounts.pages > 0 ? `${searchCounts.pages} 次查阅` : '',
  ]
    .filter(Boolean)
    .join(' · ');
  const searchTitle = searchRunning
    ? message.thinking
      ? '正在深度思考搜索'
      : '正在联网搜索'
    : webCalls.length > 0 && streaming && !message.content
      ? '已完成联网搜索，正在整理答案'
      : '已联网搜索';
  const typingText = searchRunning
    ? message.thinking
      ? '正在深度思考搜索'
      : '正在联网搜索'
    : webCalls.length > 0
      ? '正在整理搜索结果'
      : steps.length > 0
        ? '正在整理结果'
        : message.thinking
          ? '正在思考'
          : '正在生成回复';

  return (
    <div className="msg msg-assistant">
      <div className="msg-avatar" aria-hidden="true">
        <Logo size={26} />
      </div>
      <div className="msg-body">
        {modelLabel && (
          <div className="msg-meta">
            <span>{modelLabel}</span>
            {message.voice && <span className="msg-tag">语音提问</span>}
            {message.computer && <span className="msg-tag">电脑模式</span>}
            {webCalls.length > 0 && <span className="msg-tag">联网搜索</span>}
            <span className="msg-time">{formatClock(message.createdAt)}</span>
          </div>
        )}

        {steps.length > 0 && (
          <details
            className="computer-steps"
            open={stepsOpen}
            onToggle={(e) => setStepsOpen((e.currentTarget as HTMLDetailsElement).open)}
          >
            <summary className="computer-steps-summary">
              <Monitor size={14} strokeWidth={1.8} />
              <span>电脑操作</span>
              <span className="computer-steps-count">{steps.length} 步</span>
              {stepRunning ? (
                <span className="computer-steps-live">进行中</span>
              ) : streaming ? (
                <span className="computer-steps-live">等待结果</span>
              ) : null}
            </summary>
            <ol className="computer-steps-list">
              {steps.map((st) => (
                <li key={st.id} className={`computer-step is-${st.status}`}>
                  <span className="computer-step-icon" aria-hidden="true">
                    {st.status === 'running' ? (
                      <Loader2 size={13} className="spin" />
                    ) : st.status === 'error' ? (
                      <AlertCircle size={13} strokeWidth={1.9} />
                    ) : (
                      <Check size={13} strokeWidth={2} />
                    )}
                  </span>
                  <div className="computer-step-main">
                    <span className="computer-step-title">{st.title}</span>
                    {st.detail && <span className="computer-step-detail">{st.detail}</span>}
                  </div>
                  {typeof st.elapsedMs === 'number' && (
                    <span className="computer-step-time">
                      {st.elapsedMs >= 1000 ? `${(st.elapsedMs / 1000).toFixed(1)}s` : `${st.elapsedMs}ms`}
                    </span>
                  )}
                </li>
              ))}
            </ol>
          </details>
        )}

        {showReasoning && (
          <details
            className="reasoning"
            open={reasoningOpen}
            onToggle={(e) => setReasoningOpen((e.currentTarget as HTMLDetailsElement).open)}
          >
            <summary className="reasoning-summary">
              <Sparkles size={14} strokeWidth={1.8} />
              <span>{message.reasoning ? '思考过程' : '正在思考'}</span>
              {streaming && !message.content && <span className="reasoning-live">进行中</span>}
            </summary>
            <div className="reasoning-body">
              {message.reasoning ? (
                message.reasoning
              ) : (
                <span className="reasoning-placeholder">
                  正在深度思考<span className="typing-dots"><i /><i /><i /></span>
                </span>
              )}
            </div>
          </details>
        )}

        {webCalls.length > 0 && (
          <details
            className="web-search"
            data-testid="web-search-panel"
            open={searchOpen}
            onToggle={(e) => setSearchOpen((e.currentTarget as HTMLDetailsElement).open)}
          >
            <summary className="web-search-summary">
              <Globe size={14} strokeWidth={1.8} />
              <span className="web-search-title">{searchTitle}</span>
              {searchMeta && <span className="web-search-meta">{searchMeta}</span>}
              {searchRunning && <Loader2 size={13} className="spin web-search-spinner" />}
              {!searchRunning && sources.length > 0 && (
                <span className="web-search-meta">{sources.length} 个来源</span>
              )}
            </summary>
            <div className="web-search-body">
              {webCalls.map((call) => {
                const pending = isSearchCallPending(call);
                const failed = call.status === 'failed' || !!call.error;
                const info = describeSearchCall(call);
                return (
                  <div
                    key={call.id || `${call.step ?? 0}-${call.index}`}
                    className={`web-search-call ${failed ? 'is-failed' : pending ? 'is-pending' : 'is-done'}`}
                  >
                    <span className="web-search-call-icon" aria-hidden="true">
                      {pending ? (
                        <Loader2 size={13} className="spin" />
                      ) : failed ? (
                        <AlertCircle size={13} strokeWidth={1.9} />
                      ) : (
                        <Search size={13} strokeWidth={1.9} />
                      )}
                    </span>
                    <div className="web-search-call-main">
                      <span className="web-search-call-label">{info.label}</span>
                      {info.detail && <span className="web-search-call-detail">{info.detail}</span>}
                      {failed && call.error?.code && (
                        <span className="web-search-call-error">搜索未成功（{call.error.code}）</span>
                      )}
                    </div>
                    {call.sources && call.sources.length > 0 && (
                      <span className="web-search-call-count">{call.sources.length} 个结果</span>
                    )}
                  </div>
                );
              })}
            </div>
          </details>
        )}

        {message.content && (
          <div className={`markdown-body${streaming ? ' streaming' : ''}`}>
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {citationView.content}
            </ReactMarkdown>
          </div>
        )}

        {!streaming && sources.length > 0 && (
          <div className="web-sources" data-testid="web-sources">
            <div className="web-sources-head">
              <Globe size={13} strokeWidth={1.8} />
              <span>{hasAnswerCitations ? '参考来源' : '搜索来源'}</span>
              <span className="web-sources-count">{sources.length}</span>
            </div>
            <ol className="web-sources-list">
              {sources.map((src) => (
                <li key={src.url} className="web-source-item">
                  <a
                    className="web-source-link"
                    href={src.url}
                    target="_blank"
                    rel="noreferrer"
                    title={src.title}
                  >
                    <span className="web-source-num">{src.number}</span>
                    <span className="web-source-body">
                      <span className="web-source-title">{src.title}</span>
                      <span className="web-source-meta">
                        {src.siteName || src.host}
                        {src.snippet ? ` · ${src.snippet}` : ''}
                      </span>
                    </span>
                  </a>
                </li>
              ))}
            </ol>
          </div>
        )}

        {showTyping && !showReasoning && (
          <div className="typing-line" data-testid={searchRunning ? 'web-search-typing' : undefined}>
            <span>{typingText}</span>
            <span className="typing-dots"><i /><i /><i /></span>
          </div>
        )}
        {showTyping && showReasoning && !message.reasoning && (
          <div className="typing-line typing-line-quiet">
            <span>{searchRunning ? '正在联网搜索' : '正在生成回复'}</span>
            <span className="typing-dots"><i /><i /><i /></span>
          </div>
        )}

        {message.stats &&
          (streaming
            ? message.stats.output_tokens > 0 || message.stats.output_chars > 0 || message.stats.elapsed_ms > 0
            : true) && (
            <div
              className={`msg-stats${streaming ? ' is-live' : ''}`}
              data-testid={streaming ? 'msg-stats-live' : 'msg-stats'}
              title={
                message.stats.prompt_tokens > 0 || message.stats.completion_tokens > 0
                  ? `输入 ${message.stats.prompt_tokens} tokens · 输出 ${message.stats.completion_tokens} tokens · 推理 ${message.stats.reasoning_tokens} tokens`
                  : '实时统计当前 API 的输出速度与提示词缓存命中情况'
              }
            >
              <span className="msg-stat">
                <Zap size={13} strokeWidth={1.8} />
                <span>输出速度</span>
                <strong>{formatSpeed(message.stats)}</strong>
              </span>
              {streaming ? (
                <span className="msg-stat">
                  <Gauge size={13} strokeWidth={1.8} />
                  <span>首字</span>
                  <strong>{formatTtft(message.stats.ttft_ms)}</strong>
                </span>
              ) : (
                <span className="msg-stat">
                  <span>输出</span>
                  <strong>{message.stats.output_tokens} tokens</strong>
                </span>
              )}
              <span className="msg-stat msg-stat-cache">
                <Database size={13} strokeWidth={1.8} />
                <span>缓存命中</span>
                <strong>
                  {message.stats.has_cache_data
                    ? formatCacheRate(message.stats)
                    : streaming
                      ? '检测中'
                      : '—'}
                </strong>
                {message.stats.has_cache_data && message.stats.cache_total_tokens > 0 && (
                  <em>
                    {message.stats.cache_hit_tokens}/{message.stats.cache_total_tokens}
                  </em>
                )}
              </span>
              {streaming && message.stats.speed_source === 'estimate' && (
                <span className="msg-stat-note">流式估算中</span>
              )}
            </div>
          )}

        {message.stopped && !message.error && (
          <div className="msg-stopped">已停止生成{message.content ? '，以上为已输出的内容' : ''}</div>
        )}

        {message.error && (
          <div className="msg-error" role="alert">
            <div className="msg-error-head">
              <AlertCircle size={16} strokeWidth={1.9} />
              <span>{message.error.message}</span>
            </div>
            <div className="msg-error-actions">
              <button type="button" className="btn btn-small btn-ghost" onClick={() => onRetryError(message)}>
                <RotateCcw size={13} strokeWidth={1.9} />
                重试
              </button>
              {settingsHelpful(message.error.code) && (
                <button type="button" className="btn btn-small btn-ghost" onClick={onOpenSettings}>
                  <Settings size={13} strokeWidth={1.9} />
                  打开设置
                </button>
              )}
            </div>
          </div>
        )}

        {showActions && (
          <div className="msg-actions">
            <button type="button" className="msg-action-btn" title="复制回复" aria-label="复制回复" onClick={handleCopy}>
              {copied ? <Check size={14} strokeWidth={2} /> : <Copy size={14} strokeWidth={1.8} />}
              <span>{copied ? '已复制' : '复制'}</span>
            </button>
            <button
              type="button"
              className={`msg-action-btn ${speaking ? 'active' : ''}`}
              title={speaking ? (speakingPhase === 'synthesizing' ? '正在合成语音，点击取消' : '停止朗读') : '朗读这条回复'}
              onClick={() => (speaking ? onStopSpeak() : onSpeak(message))}
            >
              {speaking ? (
                speakingPhase === 'synthesizing' ? (
                  <Loader2 size={14} className="spin" />
                ) : (
                  <Square size={12} fill="currentColor" strokeWidth={0} />
                )
              ) : (
                <Volume2 size={14} strokeWidth={1.8} />
              )}
              <span>{speaking ? (speakingPhase === 'synthesizing' ? '合成中…' : '停止朗读') : '朗读'}</span>
            </button>
            {isLastAssistant && !message.error && (
              <button
                type="button"
                className="msg-action-btn"
                title="重新生成回复"
                onClick={() => onRegenerate(message)}
              >
                <RotateCcw size={14} strokeWidth={1.8} />
                <span>重新生成</span>
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}