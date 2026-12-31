import type { AgentEngine } from '../types';

export const AGENT_NAMES: Record<string, string> = {
  dsh: 'DeepSeek Harness',
  codex: 'Codex CLI',
  claude: 'Claude Code',
  gemini: 'Gemini CLI',
  opencode: 'OpenCode',
  qwen: 'Qwen Code',
  custom: '自定义 Agent',
};

export function agentDisplayName(engine?: AgentEngine | string | null): string {
  const key = String(engine || '').trim();
  return AGENT_NAMES[key] || (key ? key : '内置模型');
}

export function isExternalAgentMode(engine?: AgentEngine | string | null): boolean {
  return !!String(engine || '').trim();
}
