import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CornerDownLeft,
  Loader2,
  RefreshCw,
  Square,
  SquareTerminal,
  Trash2,
  X,
} from 'lucide-react';
import { backend } from '../lib/backend';
import type {
  TerminalEntry,
  TerminalOutputLine,
  TerminalShell,
  TerminalState,
  WSMessage,
} from '../types';

interface TerminalPanelProps {
  visible: boolean;
  onClose: () => void;
  onBusyChange?: (busy: boolean) => void;
}

const EMPTY_STATE: TerminalState = {
  shell: 'powershell',
  cwd: '',
  busy: false,
  running_id: null,
  history: [],
};

function statusLabel(entry: TerminalEntry): string {
  switch (entry.status) {
    case 'running':
      return '运行中';
    case 'success':
      return '完成';
    case 'timeout':
      return '超时';
    case 'cancelled':
      return '已取消';
    default:
      return typeof entry.exit_code === 'number' && entry.exit_code !== 0 ? `退出码 ${entry.exit_code}` : '失败';
  }
}

export function TerminalPanel({ visible, onClose, onBusyChange }: TerminalPanelProps) {
  const [meta, setMeta] = useState<TerminalState>(EMPTY_STATE);
  const [outputs, setOutputs] = useState<Record<string, TerminalOutputLine[]>>({});
  const [command, setCommand] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [cmdHistory, setCmdHistory] = useState<string[]>([]);
  const historyIndexRef = useRef(-1);
  const metaRef = useRef(meta);
  const visibleRef = useRef(visible);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  metaRef.current = meta;
  visibleRef.current = visible;

  const mergeSnapshot = useCallback((snapshot: TerminalState) => {
    setMeta({ ...EMPTY_STATE, ...snapshot, history: Array.isArray(snapshot.history) ? snapshot.history : [] });
    setOutputs((prev) => {
      const next: Record<string, TerminalOutputLine[]> = {};
      for (const entry of snapshot.history || []) {
        const lines = Array.isArray(entry.output) ? entry.output : [];
        if (lines.length > 0) next[entry.id] = lines;
        else if (prev[entry.id]) next[entry.id] = prev[entry.id];
        else next[entry.id] = [];
      }
      return next;
    });
  }, []);

  const refreshState = useCallback(async () => {
    setLoading(true);
    try {
      const res = await backend.getTerminalState();
      if (res?.state) mergeSnapshot(res.state);
      setError('');
    } catch (err) {
      setError((err as Error)?.message || '无法获取终端状态，请稍后重试。');
    } finally {
      setLoading(false);
    }
  }, [mergeSnapshot]);

  useEffect(() => {
    const off = backend.addEventListener((msg: WSMessage) => {
      if (msg.type === 'terminal_state' && msg.state && typeof msg.state === 'object') {
        const incoming = msg.state as TerminalState;
        setMeta((prev) => ({
          ...prev,
          ...incoming,
          history: Array.isArray(incoming.history) ? incoming.history : prev.history,
        }));
        if (!incoming.busy && Array.isArray(incoming.history) && incoming.history.length === 0) {
          setOutputs({});
        }
        setError('');
      } else if (msg.type === 'terminal_output') {
        const id = typeof msg.id === 'string' ? msg.id : '';
        if (!id) return;
        const stream = msg.stream === 'stderr' || msg.stream === 'system' ? msg.stream : 'stdout';
        const text = typeof msg.text === 'string' ? msg.text : '';
        setOutputs((prev) => {
          const cur = prev[id] || [];
          const last = cur[cur.length - 1];
          // Coalesce consecutive fragments from the same stream to keep rendering fast.
          if (last && last.stream === stream && last.text.length + text.length < 4000) {
            return { ...prev, [id]: [...cur.slice(0, -1), { ...last, text: last.text + text }] };
          }
          return { ...prev, [id]: [...cur, { stream, text }] };
        });
      } else if (msg.type === 'terminal_done') {
        const id = typeof msg.id === 'string' ? msg.id : '';
        if (!id) return;
        setMeta((prev) => ({
          ...prev,
          busy: false,
          running_id: prev.running_id === id ? null : prev.running_id,
          cwd: typeof msg.cwd === 'string' && msg.cwd ? msg.cwd : prev.cwd,
          history: prev.history.map((entry) =>
            entry.id === id
              ? {
                  ...entry,
                  status: (msg.status as TerminalEntry['status']) || entry.status,
                  exit_code: typeof msg.exit_code === 'number' ? msg.exit_code : entry.exit_code,
                  cwd: typeof msg.cwd === 'string' && msg.cwd ? msg.cwd : entry.cwd,
                  ended_at: Date.now() / 1000,
                  note: typeof msg.note === 'string' ? msg.note : entry.note,
                }
              : entry,
          ),
        }));
      } else if (msg.type === 'terminal_error') {
        setError(typeof msg.message === 'string' && msg.message ? msg.message : '终端操作失败');
      }
    });
    return off;
  }, []);

  useEffect(() => {
    if (!visible) return;
    void refreshState();
    const timer = window.setTimeout(() => inputRef.current?.focus(), 80);
    return () => window.clearTimeout(timer);
  }, [visible, refreshState]);

  // Self-heal if a terminal_done / terminal_state WS frame was missed or the
  // socket reconnected: while the panel believes a command is running, confirm
  // against the backend and release the busy state once it has finished.
  useEffect(() => {
    if (!visible || !meta.busy) return;
    const timer = window.setInterval(() => {
      void backend
        .getTerminalState()
        .then((res) => {
          const state = res?.state;
          if (state && !state.busy) mergeSnapshot(state);
        })
        .catch(() => {});
    }, 1500);
    return () => window.clearInterval(timer);
  }, [visible, meta.busy, mergeSnapshot]);

  useEffect(() => {
    if (!visible) return;
    const el = bodyRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [visible, outputs, meta.history, meta.busy]);

  useEffect(() => {
    onBusyChange?.(meta.busy);
  }, [meta.busy, onBusyChange]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(96, Math.max(30, el.scrollHeight))}px`;
  }, [command]);

  function pushHistory(cmd: string) {
    setCmdHistory((prev) => [cmd, ...prev.filter((item) => item !== cmd)].slice(0, 50));
    historyIndexRef.current = -1;
  }

  function runCommand() {
    const text = command;
    if (!text.trim()) return;
    if (metaRef.current.busy) {
      setError('终端正在执行上一条命令，请等待结束或先点击「停止」。');
      return;
    }
    if (!backend.connected) {
      setError('本地服务连接已断开，请稍候再试。');
      return;
    }
    const ok = backend.sendTerminalExec(text);
    if (!ok) {
      setError('无法发送命令：本地服务未连接。');
      return;
    }
    pushHistory(text);
    setCommand('');
    setError('');
    setMeta((prev) => ({ ...prev, busy: true }));
  }

  function switchShell(shell: TerminalShell) {
    if (shell === metaRef.current.shell) return;
    if (metaRef.current.busy) {
      setError('请先等待或停止当前命令，再切换终端类型。');
      return;
    }
    if (!backend.setTerminalShell(shell)) {
      setError('本地服务连接已断开，无法切换终端类型。');
      return;
    }
    setError('');
  }

  function clearTerminal() {
    if (metaRef.current.busy) {
      setError('命令运行中，暂时不能清空记录。');
      return;
    }
    if (!backend.clearTerminal()) {
      setError('本地服务连接已断开，无法清空终端。');
      return;
    }
    setError('');
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      if (e.nativeEvent.isComposing) return;
      e.preventDefault();
      runCommand();
      return;
    }
    if (e.key === 'ArrowUp' && !e.shiftKey && !command.includes('\n')) {
      if (cmdHistory.length === 0) return;
      e.preventDefault();
      const next = Math.min(cmdHistory.length - 1, historyIndexRef.current + 1);
      historyIndexRef.current = next;
      setCommand(cmdHistory[next]);
      return;
    }
    if (e.key === 'ArrowDown' && !e.shiftKey && !command.includes('\n')) {
      if (historyIndexRef.current < 0) return;
      e.preventDefault();
      const next = historyIndexRef.current - 1;
      historyIndexRef.current = next;
      setCommand(next >= 0 ? cmdHistory[next] : '');
    }
  }

  const entries = meta.history;
  const running = meta.busy;

  return (
    <section
      className={`terminal-panel ${visible ? 'terminal-panel-open' : ''}`}
      data-testid="terminal-panel"
      data-open={visible ? 'true' : 'false'}
      aria-hidden={!visible}
    >
      <div className="terminal-head">
        <div className="terminal-head-title">
          <SquareTerminal size={15} strokeWidth={1.8} />
          <span className="terminal-title-text">终端</span>
          <span className="terminal-shell-pill">{meta.shell === 'cmd' ? 'CMD' : 'PowerShell'}</span>
          <span className="terminal-cwd" title={meta.cwd || ''}>
            {meta.cwd || '用户主目录'}
          </span>
        </div>
        <div className="terminal-head-actions">
          <div className="terminal-shell-switch" role="group" aria-label="终端类型">
            <button
              type="button"
              className={meta.shell === 'powershell' ? 'active' : ''}
              disabled={running}
              data-testid="terminal-switch-powershell"
              onClick={() => switchShell('powershell')}
            >
              PowerShell
            </button>
            <button
              type="button"
              className={meta.shell === 'cmd' ? 'active' : ''}
              disabled={running}
              data-testid="terminal-switch-cmd"
              onClick={() => switchShell('cmd')}
            >
              CMD
            </button>
          </div>
          <button
            type="button"
            className="terminal-icon-btn"
            title="清空终端记录"
            aria-label="清空终端记录"
            disabled={running || entries.length === 0}
            data-testid="terminal-clear"
            onClick={clearTerminal}
          >
            <Trash2 size={14} strokeWidth={1.8} />
          </button>
          <button
            type="button"
            className="terminal-icon-btn"
            title="刷新终端状态"
            aria-label="刷新终端状态"
            disabled={loading}
            onClick={() => void refreshState()}
          >
            {loading ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} strokeWidth={1.8} />}
          </button>
          <button
            type="button"
            className="terminal-icon-btn terminal-close-btn"
            title="收起终端面板"
            aria-label="收起终端面板"
            data-testid="terminal-close"
            onClick={onClose}
          >
            <X size={15} strokeWidth={1.9} />
          </button>
        </div>
      </div>

      <div className="terminal-body" ref={bodyRef} data-testid="terminal-body">
        {entries.length === 0 && !loading && (
          <div className="terminal-empty">
            <p>这是语聊 App 的持久终端，命令会在同一个 {meta.shell === 'cmd' ? 'CMD' : 'PowerShell'} 进程里连续执行。</p>
            <p className="terminal-empty-hint">
              试试输入 <code>Get-Location</code>、<code>dir</code> 或 <code>echo 你好</code>；电脑模式下 AI 也可以调用它执行命令。
            </p>
          </div>
        )}
        {entries.map((entry) => {
          const lines = outputs[entry.id] || entry.output || [];
          const isRunning = entry.status === 'running';
          return (
            <div
              key={entry.id}
              className={`terminal-entry terminal-entry-${entry.status}`}
              data-testid="terminal-entry"
              data-status={entry.status}
            >
              <div className="terminal-entry-head">
                <span className="terminal-prompt-tag">{entry.shell === 'cmd' ? 'CMD' : 'PS'}</span>
                <span className="terminal-entry-cwd" title={entry.cwd}>
                  {entry.cwd}
                </span>
                <span className="terminal-entry-status">
                  {isRunning && <Loader2 size={11} className="spin" />}
                  {statusLabel(entry)}
                </span>
              </div>
              <div className="terminal-entry-command">{entry.command}</div>
              {lines.length > 0 && (
                <div className="terminal-entry-output" data-testid="terminal-output">
                  {lines.map((line, idx) => (
                    <div key={idx} className={`terminal-line terminal-line-${line.stream}`}>
                      {line.text || '\u00a0'}
                    </div>
                  ))}
                </div>
              )}
              {isRunning && <span className="terminal-cursor" aria-hidden="true" />}
              {entry.note && entry.status !== 'running' && !lines.some((l) => l.text === entry.note) && (
                <div className="terminal-line terminal-line-system">{entry.note}</div>
              )}
            </div>
          );
        })}
      </div>

      {error && (
        <div className="terminal-error" role="alert" data-testid="terminal-error">
          <AlertCircle size={13} strokeWidth={2} />
          <span>{error}</span>
          <button type="button" aria-label="关闭错误提示" onClick={() => setError('')}>
            <X size={12} />
          </button>
        </div>
      )}

      <div className="terminal-input-row">
        <span className="terminal-input-prompt">{meta.shell === 'cmd' ? '>' : 'PS>'}</span>
        <textarea
          ref={inputRef}
          className="terminal-input"
          rows={1}
          value={command}
          placeholder={running ? '命令执行中，可点击右侧「停止」中断…' : '输入命令，Enter 运行 · Shift+Enter 换行 · ↑↓ 历史命令'}
          spellCheck={false}
          autoComplete="off"
          data-testid="terminal-input"
          onChange={(e) => setCommand(e.target.value)}
          onKeyDown={handleKeyDown}
        />
        {running ? (
          <button
            type="button"
            className="terminal-run-btn terminal-stop-btn"
            data-testid="terminal-stop-input"
            onClick={() => backend.cancelTerminal()}
          >
            <Square size={11} fill="currentColor" strokeWidth={0} />
            停止
          </button>
        ) : (
          <button
            type="button"
            className="terminal-run-btn"
            disabled={!command.trim()}
            data-testid="terminal-run"
            onClick={runCommand}
          >
            <CornerDownLeft size={13} strokeWidth={2} />
            运行
          </button>
        )}
      </div>
    </section>
  );
}
