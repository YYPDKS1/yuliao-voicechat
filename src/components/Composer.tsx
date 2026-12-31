import { useEffect, useRef, type RefObject } from 'react';
import { ArrowUp, Globe, Mic, Monitor, PhoneCall, Square, SquareTerminal, Volume2, VolumeX } from 'lucide-react';
import { RecorderPanel, type RecordPanelPhase } from './RecorderPanel';

interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  onStop: () => void;
  streaming: boolean;
  busy: boolean;
  autoSpeak: boolean;
  onToggleAutoSpeak: () => void;
  webSearchEnabled: boolean;
  webSearchAvailable: boolean;
  webSearchBlockedByComputer?: boolean;
  onToggleWebSearch: () => void;
  computerMode: boolean;
  onToggleComputerMode: () => void;
  onStartCall: () => void;
  onStartRecording: () => void;
  recordPhase: 'idle' | RecordPanelPhase;
  elapsedMs: number;
  levelsRef: RefObject<number[]>;
  onFinishRecording: () => void;
  onCancelRecording: () => void;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  placeholder?: string;
  aiName?: string;
  terminalOpen?: boolean;
  onToggleTerminal?: () => void;
  externalAgentActive?: boolean;
  externalAgentName?: string;
  voiceHint?: string;
}

export function Composer({
  aiName = 'AI',
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  busy,
  autoSpeak,
  onToggleAutoSpeak,
  webSearchEnabled,
  webSearchAvailable,
  webSearchBlockedByComputer = false,
  onToggleWebSearch,
  computerMode,
  onToggleComputerMode,
  onStartCall,
  onStartRecording,
  recordPhase,
  elapsedMs,
  levelsRef,
  onFinishRecording,
  onCancelRecording,
  inputRef,
  placeholder,
  terminalOpen = false,
  onToggleTerminal,
  externalAgentActive = false,
  externalAgentName = '外部 Agent',
  voiceHint = '语音本地离线',
}: ComposerProps) {
  const localRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    const el = inputRef.current || localRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(180, el.scrollHeight)}px`;
  }, [value, inputRef, recordPhase]);

  const setRef = (el: HTMLTextAreaElement | null) => {
    localRef.current = el;
    inputRef.current = el;
  };

  const canSend = value.trim().length > 0 && !streaming && !busy;
  const isRecording = recordPhase !== 'idle';
  const webSearchBlocked = webSearchBlockedByComputer || externalAgentActive;
  const webSearchActive = webSearchAvailable && webSearchEnabled && !webSearchBlocked;
  const webSearchTitle = !webSearchAvailable
    ? '联网搜索走 DeepSeek 官方通道，仅支持 DeepSeek 官方服务的 deepseek-flash 模型（点击查看说明）'
    : webSearchBlockedByComputer
      ? '电脑模式运行时不启用联网搜索（官方联网工具不能与电脑操作同时调用），点击查看说明'
      : externalAgentActive
        ? '外部 Agent 模式下不使用内置联网搜索，切回内置模型后可用'
        : webSearchActive
          ? '联网搜索已开启：由模型自动判断是否需要搜索（DeepSeek 官方通道），点击关闭'
          : '联网搜索已关闭，点击开启（由模型自动判断是否需要搜索，DeepSeek 官方通道）';
  const computerTitle = externalAgentActive
    ? `外部 Agent 模式下由 ${externalAgentName} 接管对话，内置电脑模式不可用`
    : computerMode
      ? `电脑模式已开启：${aiName} 可以查看屏幕并操作鼠标键盘，点击关闭`
      : `开启电脑模式：让 ${aiName} 看屏幕并操作电脑完成任务`;

  return (
    <div className="composer">
      <div className={`composer-box ${isRecording ? 'composer-box-recording' : ''}`}>
        {isRecording ? (
          <RecorderPanel
            phase={recordPhase}
            elapsedMs={elapsedMs}
            levelsRef={levelsRef}
            onCancel={onCancelRecording}
            onFinish={onFinishRecording}
          />
        ) : (
          <>
            {computerMode && (
              <div className="computer-banner" role="status">
                <span className="computer-banner-dot" aria-hidden="true" />
                <span className="computer-banner-text">电脑模式已开启：{aiName} 会查看屏幕并操作鼠标键盘</span>
                <span className="computer-banner-kbd">Ctrl+Alt+Esc 紧急停止</span>
              </div>
            )}
            {externalAgentActive && (
              <div className="computer-banner agent-banner" role="status">
                <span className="computer-banner-dot" aria-hidden="true" />
                <span className="computer-banner-text">外部 Agent 模式：{externalAgentName} 正在接管对话</span>
                <span className="computer-banner-kbd">电脑模式 / 联网搜索已暂停</span>
              </div>
            )}
            <textarea
              ref={setRef}
              className="composer-input"
              rows={1}
              value={value}
              placeholder={
                placeholder ||
                (externalAgentActive
                  ? `给 ${externalAgentName} 下达任务，它会直接在你的电脑上执行…`
                  : computerMode
                    ? '让它看屏幕并操作电脑，例如：打开记事本，帮我写一段会议记录…'
                    : '输入消息，或点击麦克风说话…')
              }
              spellCheck={false}
              onChange={(e) => onChange(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  if (e.nativeEvent.isComposing) return;
                  e.preventDefault();
                  if (canSend) onSend();
                }
              }}
            />
            <div className="composer-toolbar">
              <div className="composer-tools-left">
                <button
                  type="button"
                  className="tool-btn call-btn"
                  title="沉浸式语音通话：像打电话一样连续对话"
                  aria-label="开始沉浸式语音通话"
                  disabled={busy}
                  onClick={onStartCall}
                >
                  <PhoneCall size={16} strokeWidth={1.8} />
                  <span>语音通话</span>
                </button>
                <button
                  type="button"
                  className={`tool-btn computer-btn ${computerMode ? 'tool-toggle-on computer-on' : ''} ${externalAgentActive ? 'tool-unavailable' : ''}`}
                  title={computerTitle}
                  aria-label="切换电脑模式"
                  aria-pressed={computerMode}
                  disabled={busy}
                  onClick={onToggleComputerMode}
                >
                  <Monitor size={16} strokeWidth={1.8} />
                  <span>电脑模式</span>
                </button>
                <button
                  type="button"
                  className={`tool-btn terminal-btn ${terminalOpen ? 'tool-toggle-on terminal-on' : ''}`}
                  title={terminalOpen ? '收起内置终端面板' : '打开内置终端（PowerShell / CMD）'}
                  aria-label="切换终端面板"
                  aria-pressed={terminalOpen}
                  data-testid="terminal-toggle"
                  onClick={onToggleTerminal}
                >
                  <SquareTerminal size={16} strokeWidth={1.8} />
                  <span>终端</span>
                </button>
                <button
                  type="button"
                  className="tool-btn mic-btn"
                  title="语音输入（本地离线识别）"
                  aria-label="开始语音输入"
                  disabled={streaming || busy}
                  onClick={onStartRecording}
                >
                  <Mic size={18} strokeWidth={1.8} />
                </button>
                <button
                  type="button"
                  className={`tool-btn tool-toggle ${autoSpeak ? 'tool-toggle-on' : ''}`}
                  title={autoSpeak ? '自动朗读已开启，点击关闭' : '自动朗读已关闭，点击开启'}
                  aria-pressed={autoSpeak}
                  onClick={onToggleAutoSpeak}
                >
                  {autoSpeak ? <Volume2 size={16} strokeWidth={1.8} /> : <VolumeX size={16} strokeWidth={1.8} />}
                  <span>自动朗读</span>
                </button>
                <button
                  type="button"
                  className={`tool-btn web-search-btn ${webSearchActive ? 'tool-toggle-on web-search-on' : ''} ${!webSearchAvailable || webSearchBlocked ? 'tool-unavailable' : ''}`}
                  title={webSearchTitle}
                  aria-label="联网搜索"
                  aria-pressed={webSearchActive}
                  data-testid="web-search-toggle"
                  onClick={onToggleWebSearch}
                >
                  <Globe size={16} strokeWidth={1.8} />
                  <span>联网搜索</span>
                </button>
              </div>
              <div className="composer-tools-right">
                {streaming ? (
                  <button type="button" className="send-btn stop-btn" title="停止生成 (Esc)" aria-label="停止生成" onClick={onStop}>
                    <Square size={13} fill="currentColor" strokeWidth={0} />
                  </button>
                ) : (
                  <button
                    type="button"
                    className="send-btn"
                    title="发送 (Enter)"
                    aria-label="发送消息"
                    disabled={!canSend}
                    onClick={onSend}
                  >
                    <ArrowUp size={18} strokeWidth={2.1} />
                  </button>
                )}
              </div>
            </div>
          </>
        )}
      </div>
      <div className="composer-hint">
        <span>Enter 发送 · Shift + Enter 换行</span>
        <span className="hint-sep">·</span>
        {computerMode ? (
          <span className="composer-hint-computer">屏幕截图会发送给 {aiName} · Ctrl+Alt+Esc 紧急停止</span>
        ) : externalAgentActive ? (
          <span>外部 Agent 模式 · {externalAgentName} 接管对话 · 语音识别与朗读仍在本机完成</span>
        ) : webSearchActive ? (
          <span>联网搜索已开启 · 模型按需搜索（DeepSeek 官方通道） · {voiceHint}</span>
        ) : (
          <span>语音模式：{voiceHint}</span>
        )}
      </div>
    </div>
  );
}