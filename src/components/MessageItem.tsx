import { useEffect, useRef, useState } from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertCircle,
  Check,
  Copy,
  Loader2,
  Monitor,
  RotateCcw,
  Settings,
  Sparkles,
  Square,
  Volume2,
} from 'lucide-react';
import type { ChatMessage } from '../types';
import { modelDisplayName, formatClock } from '../lib/format';
import { Logo } from './Logo';

const markdownComponents: Components = {
  a: ({ node: _node, ...props }) => <a {...props} target="_blank" rel="noreferrer" />,
};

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
    ].includes(code)
  );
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

  useEffect(() => {
    if (streaming && steps.length > 0) setStepsOpen(true);
  }, [streaming, steps.length]);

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
  const showTyping = streaming && !message.content && !stepRunning;
  const showReasoning = !!message.reasoning || (streaming && !!message.thinking && !message.content);
  const modelLabel = message.model ? modelDisplayName({ model: message.model, thinking: message.thinking }) : '';
  const showActions = !streaming && !!message.content;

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

        {message.content && (
          <div className={`markdown-body${streaming ? ' streaming' : ''}`}>
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
              {message.content}
            </ReactMarkdown>
          </div>
        )}

        {showTyping && !showReasoning && (
          <div className="typing-line">
            <span>{steps.length > 0 ? '正在整理结果' : message.thinking ? '正在思考' : '正在生成回复'}</span>
            <span className="typing-dots"><i /><i /><i /></span>
          </div>
        )}
        {showTyping && showReasoning && !message.reasoning && (
          <div className="typing-line typing-line-quiet">
            <span>正在生成回复</span>
            <span className="typing-dots"><i /><i /><i /></span>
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