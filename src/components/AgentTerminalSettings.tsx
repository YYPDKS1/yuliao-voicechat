import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  FolderOpen,
  Loader2,
  RefreshCw,
  SquareTerminal,
  Terminal,
} from 'lucide-react';
import type { AgentEngine, AgentInfo, BackendConfig, TerminalShell } from '../types';
import { backend } from '../lib/backend';

interface AgentTerminalSettingsProps {
  config: BackendConfig;
  engine: AgentEngine;
  onEngineChange: (next: AgentEngine) => void;
  workspace: string;
  onWorkspaceChange: (next: string) => void;
  customCommand: string;
  onCustomCommandChange: (next: string) => void;
  agentTimeout: number;
  onAgentTimeoutChange: (next: number) => void;
  terminalShell: TerminalShell;
  onTerminalShellChange: (next: TerminalShell) => void;
  terminalCwd: string;
  onTerminalCwdChange: (next: string) => void;
  terminalAiEnabled: boolean;
  onTerminalAiEnabledChange: (next: boolean) => void;
  terminalTimeout: number;
  onTerminalTimeoutChange: (next: number) => void;
  onShowToast: (message: string, tone?: 'default' | 'error') => void;
}

function MiniSwitch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`switch ${checked ? 'switch-on' : ''}`}
      onClick={() => onChange(!checked)}
    >
      <span className="switch-knob" />
    </button>
  );
}

export function AgentTerminalSettings({
  config,
  engine,
  onEngineChange,
  workspace,
  onWorkspaceChange,
  customCommand,
  onCustomCommandChange,
  agentTimeout,
  onAgentTimeoutChange,
  terminalShell,
  onTerminalShellChange,
  terminalCwd,
  onTerminalCwdChange,
  terminalAiEnabled,
  onTerminalAiEnabledChange,
  terminalTimeout,
  onTerminalTimeoutChange,
  onShowToast,
}: AgentTerminalSettingsProps) {
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [detecting, setDetecting] = useState(false);
  const [detectError, setDetectError] = useState('');
  const [copiedId, setCopiedId] = useState('');
  const [testState, setTestState] = useState<{
    status: 'idle' | 'testing' | 'ok' | 'fail';
    message?: string;
    detail?: string;
  }>({ status: 'idle' });

  async function loadAgents(refresh: boolean) {
    setDetecting(true);
    setDetectError('');
    try {
      const res = refresh ? await backend.detectAgents() : await backend.listAgents();
      setAgents(Array.isArray(res.agents) ? res.agents : []);
    } catch (err) {
      setDetectError((err as Error)?.message || '检测本地 Agent 失败，请稍后重试。');
    } finally {
      setDetecting(false);
    }
  }

  useEffect(() => {
    void loadAgents(false);
  }, []);

  const presetAgents = agents.filter((a) => !a.custom);
  const customAgent = agents.find((a) => a.custom) || null;
  const selectedAgent = engine && engine !== 'custom' ? agents.find((a) => a.id === engine) : null;

  function selectEngine(next: AgentEngine) {
    onEngineChange(next);
    setTestState({ status: 'idle' });
  }

  async function copyText(text: string, key: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(key);
      window.setTimeout(() => setCopiedId((cur) => (cur === key ? '' : cur)), 1600);
      onShowToast('安装命令已复制');
    } catch {
      onShowToast('复制失败，请手动选中复制。', 'error');
    }
  }

  async function pickFolder(target: 'agent' | 'terminal') {
    const bridge = window.voiceChat;
    if (!bridge?.chooseFolder) {
      onShowToast('仅桌面版支持文件夹选择，请直接输入路径。', 'error');
      return;
    }
    try {
      const chosen = await bridge.chooseFolder(target === 'agent' ? workspace : terminalCwd);
      if (!chosen) return;
      if (target === 'agent') onWorkspaceChange(chosen);
      else onTerminalCwdChange(chosen);
    } catch {
      onShowToast('无法打开文件夹选择窗口，请直接输入路径。', 'error');
    }
  }

  async function handleTest() {
    if (!engine) {
      onShowToast('当前使用内置模型；选择外部 Agent 后才能测试连接。');
      return;
    }
    setTestState({ status: 'testing', message: '正在检测…' });
    try {
      const res = await backend.testAgent({
        engine,
        agent_command_custom: customCommand,
        agent_workspace: workspace,
      });
      setTestState({
        status: res.ok ? 'ok' : 'fail',
        message: res.message || (res.ok ? '连接成功' : '连接失败'),
        detail: res.detail || '',
      });
    } catch (err) {
      setTestState({ status: 'fail', message: (err as Error)?.message || '测试连接失败' });
    }
  }

  return (
    <>
      <section className="settings-section" data-testid="agent-settings-section">
        <div className="section-title-row">
          <div className="section-title">
            <Bot size={15} strokeWidth={1.8} />
            外部 Agent 接入
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-small"
            onClick={() => void loadAgents(true)}
            disabled={detecting}
            data-testid="agent-refresh-btn"
          >
            {detecting ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}
            重新检测
          </button>
        </div>
        <p className="field-hint agent-section-desc">
          选择对话由哪个引擎执行：内置模型保留全部功能；也可以把对话交给 DeepSeek Harness、Codex 等本机安装的
          Agent CLI，由它直接读写文件、执行命令完成任务。
        </p>
        {detectError && (
          <div className="test-result test-result-error" role="alert">
            <AlertCircle size={15} />
            <span>{detectError}</span>
          </div>
        )}

        <button
          type="button"
          className={`agent-card agent-card-builtin ${engine === '' ? 'active' : ''}`}
          data-testid="agent-card-builtin"
          onClick={() => selectEngine('')}
        >
          <span className="agent-card-radio" aria-hidden="true">
            {engine === '' && <Check size={12} strokeWidth={2.6} />}
          </span>
          <span className="agent-card-body">
            <span className="agent-card-head">
              <span className="agent-card-name">内置模型（默认）</span>
              <span className="agent-badge agent-badge-ok">当前可用</span>
            </span>
            <span className="agent-card-desc">
              使用「模型与 API」里配置的 {config.model || '模型'}，支持电脑模式、联网搜索、人设与全局记忆。
            </span>
          </span>
        </button>

        <div className="agent-grid">
          {presetAgents.map((agent) => {
            const active = engine === agent.id;
            return (
              <div
                key={agent.id}
                role="button"
                tabIndex={0}
                className={`agent-card ${active ? 'active' : ''} ${agent.available ? '' : 'agent-card-missing'}`}
                data-testid={`agent-card-${agent.id}`}
                onClick={() => selectEngine(agent.id as AgentEngine)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    selectEngine(agent.id as AgentEngine);
                  }
                }}
              >
                <span className="agent-card-radio" aria-hidden="true">
                  {active && <Check size={12} strokeWidth={2.6} />}
                </span>
                <span className="agent-card-body">
                  <span className="agent-card-head">
                    <span className="agent-card-name">{agent.name}</span>
                    <span className={`agent-badge ${agent.available ? 'agent-badge-ok' : 'agent-badge-missing'}`}>
                      {agent.available ? '已检测到' : '未安装'}
                    </span>
                  </span>
                  <span className="agent-card-desc">{agent.description}</span>
                  {agent.available ? (
                    <span className="agent-card-meta" title={agent.path}>
                      {agent.version || agent.path}
                    </span>
                  ) : agent.install ? (
                    <span className="agent-install-row">
                      <code className="agent-install-cmd">{agent.install}</code>
                      <button
                        type="button"
                        className="link-btn agent-copy-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          void copyText(agent.install, agent.id);
                        }}
                      >
                        {copiedId === agent.id ? <Check size={12} /> : <Copy size={12} />}
                        {copiedId === agent.id ? '已复制' : '复制安装命令'}
                      </button>
                    </span>
                  ) : null}
                  {agent.docs && (
                    <button
                      type="button"
                      className="link-btn agent-docs-link"
                      onClick={(e) => {
                        e.stopPropagation();
                        if (window.voiceChat?.openExternal) void window.voiceChat.openExternal(agent.docs);
                        else window.open(agent.docs, '_blank', 'noopener,noreferrer');
                      }}
                    >
                      查看文档
                      <ExternalLink size={12} />
                    </button>
                  )}
                </span>
              </div>
            );
          })}
          {customAgent && (
            <div
              role="button"
              tabIndex={0}
              className={`agent-card ${engine === 'custom' ? 'active' : ''}`}
              data-testid="agent-card-custom"
              onClick={() => selectEngine('custom')}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  selectEngine('custom');
                }
              }}
            >
              <span className="agent-card-radio" aria-hidden="true">
                {engine === 'custom' && <Check size={12} strokeWidth={2.6} />}
              </span>
              <span className="agent-card-body">
                <span className="agent-card-head">
                  <span className="agent-card-name">自定义 Agent / CLI</span>
                  <span className="agent-badge agent-badge-custom">任意命令</span>
                </span>
                <span className="agent-card-desc">
                  填入任意支持无头执行的命令行工具（如本地脚本、内部 Agent），用 {'{prompt}'} 占位符传入用户消息。
                </span>
              </span>
            </div>
          )}
        </div>

        {detecting && agents.length === 0 && (
          <div className="agent-detecting">
            <Loader2 size={14} className="spin" />
            正在扫描本机已安装的 Agent CLI…
          </div>
        )}

        {engine && (
          <div className="agent-selected-box">
            {selectedAgent && !selectedAgent.available && (
              <div className="test-result test-result-error" role="alert">
                <AlertCircle size={15} />
                <span>
                  未检测到 {selectedAgent.name}。请先安装
                  {selectedAgent.install ? `（${selectedAgent.install}）` : ''}，安装后点击「重新检测」。
                </span>
              </div>
            )}
            {engine === 'custom' && (
              <div className="field">
                <label htmlFor="agent-custom-command">自定义命令模板</label>
                <input
                  id="agent-custom-command"
                  type="text"
                  value={customCommand}
                  placeholder='例如：node "C:\\tools\\my-agent.mjs" {prompt}'
                  spellCheck={false}
                  data-testid="agent-custom-command"
                  onChange={(e) => {
                    onCustomCommandChange(e.target.value);
                    setTestState({ status: 'idle' });
                  }}
                />
                <p className="field-hint">
                  用 {'{prompt}'} 指定用户消息插入位置；不写占位符时会自动把消息追加到命令末尾。输出会实时显示在对话里。
                </p>
              </div>
            )}
            <div className="field">
              <label htmlFor="agent-workspace">Agent 工作目录</label>
              <div className="path-input-row">
                <input
                  id="agent-workspace"
                  type="text"
                  value={workspace}
                  placeholder="留空则使用用户主目录"
                  spellCheck={false}
                  data-testid="agent-workspace-input"
                  onChange={(e) => {
                    onWorkspaceChange(e.target.value);
                    setTestState({ status: 'idle' });
                  }}
                />
                <button
                  type="button"
                  className="btn btn-ghost btn-small path-browse-btn"
                  onClick={() => void pickFolder('agent')}
                >
                  <FolderOpen size={14} />
                  浏览
                </button>
              </div>
              <p className="field-hint">外部 Agent 会在这个文件夹里执行任务，可设为你的项目目录；请确认它访问该目录是安全的。</p>
            </div>
            <div className="field agent-timeout-field">
              <label htmlFor="agent-timeout">单次任务超时（秒）</label>
              <input
                id="agent-timeout"
                type="number"
                min={15}
                max={7200}
                step={15}
                value={Number.isFinite(agentTimeout) ? agentTimeout : ''}
                data-testid="agent-timeout-input"
                onChange={(e) => onAgentTimeoutChange(e.target.value === '' ? 0 : Number(e.target.value))}
              />
              <p className="field-hint">范围 15–7200 秒，默认 600 秒。超时会终止本次 Agent 子进程。</p>
            </div>
            <div className="agent-test-row">
              <button
                type="button"
                className="btn btn-ghost btn-small"
                onClick={() => void handleTest()}
                disabled={testState.status === 'testing'}
                data-testid="agent-test-btn"
              >
                {testState.status === 'testing' ? <Loader2 size={14} className="spin" /> : <CheckCircle2 size={14} />}
                测试连接
              </button>
              {testState.status !== 'idle' && testState.status !== 'testing' && (
                <div
                  className={`test-result ${testState.status === 'ok' ? 'test-result-ok' : 'test-result-error'} agent-test-result`}
                  role="status"
                  data-testid="agent-test-result"
                >
                  {testState.status === 'ok' ? <CheckCircle2 size={14} /> : <AlertCircle size={14} />}
                  <span>
                    {testState.message}
                    {testState.detail ? ` · ${testState.detail}` : ''}
                  </span>
                </div>
              )}
            </div>
            <div className="agent-mode-note">
              外部 Agent 模式下，每条消息都会作为新任务交给它，由它自行维护上下文与记忆；电脑模式、联网搜索以及内置人设/全局记忆
              不会注入给它。语音输入与朗读仍然可用。需要内置电脑操作或联网搜索时，请切回「内置模型」。
            </div>
          </div>
        )}
      </section>

      <section className="settings-section" data-testid="terminal-settings-section">
        <div className="section-title">
          <SquareTerminal size={15} strokeWidth={1.8} />
          内置终端（AI 与手动共用）
        </div>
        <p className="field-hint agent-section-desc">
          语聊 App 自带一个持久终端，输入栏下方的「终端」按钮可以随时打开手动使用；在电脑模式下，AI 也可以通过
          terminal_run 工具执行命令，cd 与环境变量会在多次调用之间保留。
        </p>
        <div className="field">
          <label>终端类型</label>
          <div className="segmented">
            <button
              type="button"
              className={`segment ${terminalShell === 'powershell' ? 'active' : ''}`}
              data-testid="terminal-shell-powershell"
              onClick={() => onTerminalShellChange('powershell')}
            >
              <Terminal size={13} />
              PowerShell
            </button>
            <button
              type="button"
              className={`segment ${terminalShell === 'cmd' ? 'active' : ''}`}
              data-testid="terminal-shell-cmd"
              onClick={() => onTerminalShellChange('cmd')}
            >
              CMD
            </button>
          </div>
          <p className="field-hint">推荐 PowerShell（UTF-8 中文与对象输出更稳定）；CMD 适合运行批处理命令。</p>
        </div>
        <div className="field">
          <label htmlFor="terminal-cwd">终端启动目录</label>
          <div className="path-input-row">
            <input
              id="terminal-cwd"
              type="text"
              value={terminalCwd}
              placeholder="留空则使用用户主目录"
              spellCheck={false}
              data-testid="terminal-cwd-input"
              onChange={(e) => onTerminalCwdChange(e.target.value)}
            />
            <button
              type="button"
              className="btn btn-ghost btn-small path-browse-btn"
              onClick={() => void pickFolder('terminal')}
            >
              <FolderOpen size={14} />
              浏览
            </button>
          </div>
          <p className="field-hint">保存设置后生效；切换终端类型或目录会重启终端进程（历史记录保留）。</p>
        </div>
        <div className="setting-row">
          <div className="setting-row-main">
            <div className="setting-label">允许 AI 在电脑模式下使用终端</div>
            <p className="field-hint">关闭后 AI 无法调用 terminal_run；手动终端面板仍然可以正常使用。</p>
          </div>
          <MiniSwitch
            checked={terminalAiEnabled}
            onChange={onTerminalAiEnabledChange}
            label="允许 AI 使用终端"
          />
        </div>
        <div className="field agent-timeout-field">
          <label htmlFor="terminal-timeout">AI 终端命令默认超时（秒）</label>
          <input
            id="terminal-timeout"
            type="number"
            min={5}
            max={1800}
            step={5}
            value={Number.isFinite(terminalTimeout) ? terminalTimeout : ''}
            data-testid="terminal-timeout-input"
            onChange={(e) => onTerminalTimeoutChange(e.target.value === '' ? 0 : Number(e.target.value))}
          />
          <p className="field-hint">范围 5–1800 秒，默认 120 秒；手动终端里的命令也使用这个超时。</p>
        </div>
      </section>
    </>
  );
}
