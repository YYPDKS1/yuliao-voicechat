import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowDown } from 'lucide-react';
import type { ChatMessage } from '../types';
import { MessageItem } from './MessageItem';

interface MessageListProps {
  conversationId: string;
  messages: ChatMessage[];
  pinSignal: number;
  streamingMsgId: string | null;
  speakingMsgId: string | null;
  speakingPhase: 'idle' | 'synthesizing' | 'playing';
  onSpeak: (message: ChatMessage) => void;
  onStopSpeak: () => void;
  onRegenerate: (message: ChatMessage) => void;
  onCopy: (text: string) => void;
  onRetryError: (message: ChatMessage) => void;
  onOpenSettings: () => void;
}

export function MessageList({
  conversationId,
  messages,
  pinSignal,
  streamingMsgId,
  speakingMsgId,
  speakingPhase,
  onSpeak,
  onStopSpeak,
  onRegenerate,
  onCopy,
  onRetryError,
  onOpenSettings,
}: MessageListProps) {
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const threadRef = useRef<HTMLDivElement | null>(null);
  const stickRef = useRef(true);
  const [atBottom, setAtBottom] = useState(true);
  const lastConvRef = useRef<string>('');

  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'auto') => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior });
    stickRef.current = true;
    setAtBottom(true);
  }, []);

  // Switching conversations always lands at the bottom. Use a layout effect
  // so the list is already scrolled before the frame is painted (and before a
  // view-transition snapshot is taken), avoiding a visible jump.
  useLayoutEffect(() => {
    if (lastConvRef.current !== conversationId) {
      lastConvRef.current = conversationId;
      stickRef.current = true;
      setAtBottom(true);
      const el = scrollRef.current;
      if (el) el.scrollTop = el.scrollHeight;
      requestAnimationFrame(() => {
        const frameEl = scrollRef.current;
        if (frameEl) frameEl.scrollTop = frameEl.scrollHeight;
      });
    }
  }, [conversationId]);

  // Sending or regenerating always pins the thread back to the bottom, even if
  // the user had scrolled up to read earlier messages.
  useEffect(() => {
    if (pinSignal === 0) return;
    stickRef.current = true;
    setAtBottom(true);
    const id = requestAnimationFrame(() => {
      const el = scrollRef.current;
      // Do not re-check stickRef here: scroll anchoring can fire a scroll event
      // between this render and the frame, which would cancel an explicit pin.
      if (el) el.scrollTop = el.scrollHeight;
    });
    return () => cancelAnimationFrame(id);
  }, [pinSignal]);

  // Keep pinned to bottom while new content streams in, unless the user scrolled up.
  useEffect(() => {
    if (!stickRef.current) return;
    const id = requestAnimationFrame(() => {
      const el = scrollRef.current;
      if (el && stickRef.current) el.scrollTop = el.scrollHeight;
    });
    return () => cancelAnimationFrame(id);
  }, [messages, streamingMsgId]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distance < 80;
    stickRef.current = nearBottom;
    setAtBottom(nearBottom);
  };

  const lastAssistantId = (() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'assistant') return messages[i].id;
    }
    return null;
  })();

  return (
    <div className="chat-scroll" ref={scrollRef} onScroll={handleScroll}>
      <div className="chat-thread" ref={threadRef}>
        {messages.map((m) => (
          <MessageItem
            key={m.id}
            message={m}
            streaming={m.id === streamingMsgId}
            isLastAssistant={m.id === lastAssistantId}
            speaking={m.id === speakingMsgId && speakingPhase !== 'idle'}
            speakingPhase={m.id === speakingMsgId ? speakingPhase : 'idle'}
            onSpeak={onSpeak}
            onStopSpeak={onStopSpeak}
            onRegenerate={onRegenerate}
            onCopy={onCopy}
            onRetryError={onRetryError}
            onOpenSettings={onOpenSettings}
          />
        ))}
        <div className="thread-bottom-spacer" />
      </div>
      {!atBottom && (
        <button type="button" className="scroll-bottom-btn" title="回到底部" aria-label="回到底部" onClick={() => scrollToBottom('smooth')}>
          <ArrowDown size={17} strokeWidth={1.9} />
        </button>
      )}
    </div>
  );
}