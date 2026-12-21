import type { BackendConfig, ModelPreset } from '../types';

export function uid(prefix = ''): string {
  const raw =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return prefix ? `${prefix}${raw}` : raw;
}

export function modelDisplayName(cfg: Pick<BackendConfig, 'model' | 'thinking'> | { model?: string; thinking?: boolean }): string {
  const model = cfg.model || '';
  let name = model;
  if (model === 'deepseek-flash' || model === 'deepseek-v4-flash') name = 'DeepSeek V4.1 Flash';
  else if (model === 'deepseek-v4-pro') name = 'DeepSeek V4 Pro';
  else if (model === 'deepseek-chat') name = 'DeepSeek Chat';
  else if (model === 'deepseek-reasoner') name = 'DeepSeek Reasoner';
  return cfg.thinking ? `${name} · 思考` : name;
}

export function findPreset(cfg: Pick<BackendConfig, 'model' | 'thinking' | 'reasoning_effort'>, presets: ModelPreset[]): ModelPreset | undefined {
  return presets.find(
    (p) => p.model === cfg.model && p.thinking === cfg.thinking && p.reasoning_effort === cfg.reasoning_effort,
  );
}

export function titleFromText(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return '新对话';
  return clean.length > 24 ? `${clean.slice(0, 24)}…` : clean;
}

export function formatClock(ts: number): string {
  const d = new Date(ts);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

export function formatDuration(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function dayGroup(ts: number): '今天' | '昨天' | '更早' {
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 24 * 60 * 60 * 1000;
  if (ts >= startToday) return '今天';
  if (ts >= startYesterday) return '昨天';
  return '更早';
}

export function cnTimeLabel(ts: number): string {
  const d = new Date(ts);
  const now = new Date();
  if (dayGroup(ts) === '今天') return `今天 ${formatClock(ts)}`;
  if (dayGroup(ts) === '昨天') return `昨天 ${formatClock(ts)}`;
  return `${d.getMonth() + 1}月${d.getDate()}日 ${formatClock(ts)}`;
}

export function languageLabel(value: string): string {
  switch (value) {
    case 'zh':
      return '中文';
    case 'en':
      return 'English';
    case 'ja':
      return '日本語';
    case 'ko':
      return '한국어';
    case 'yue':
      return '粤语';
    default:
      return '自动识别';
  }
}