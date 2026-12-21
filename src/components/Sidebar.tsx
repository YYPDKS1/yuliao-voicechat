import { useMemo } from 'react';
import { Loader2, Moon, PanelLeftClose, Plus, Settings, Sun, Trash2, Volume2, VolumeX, AlertTriangle } from 'lucide-react';
import type { Conversation, Theme } from '../types';
import { dayGroup, formatClock } from '../lib/format';
import { Logo } from './Logo';

export type EngineStatus = 'loading' | 'ready' | 'error' | 'offline';

interface SidebarProps {
  collapsed: boolean;
  conversations: Conversation[];
  activeId: string | null;
  streamingConvId: string | null;
  engineStatus: EngineStatus;
  engineMessage: string;
  theme: Theme;
  onNew: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onOpenSettings: () => void;
  onToggleTheme: () => void;
  onCollapse: () => void;
}

const GROUPS: Array<'今天' | '昨天' | '更早'> = ['今天', '昨天', '更早'];

export function Sidebar({
  collapsed,
  conversations,
  activeId,
  streamingConvId,
  engineStatus,
  engineMessage,
  theme,
  onNew,
  onSelect,
  onDelete,
  onOpenSettings,
  onToggleTheme,
  onCollapse,
}: SidebarProps) {
  const grouped = useMemo(() => {
    const map: Record<string, Conversation[]> = { 今天: [], 昨天: [], 更早: [] };
    for (const c of conversations) map[dayGroup(c.updatedAt)].push(c);
    return map;
  }, [conversations]);

  const statusText =
    engineStatus === 'ready'
      ? '本地语音引擎就绪'
      : engineStatus === 'loading'
        ? '语音引擎加载中…'
        : engineStatus === 'error'
          ? '语音引擎异常'
          : '本地服务未连接';

  return (
    <aside className={`sidebar ${collapsed ? 'sidebar-collapsed' : ''}`} aria-hidden={collapsed}>
      <div className="sidebar-inner">
        <div className="sidebar-head">
          <div className="brand">
            <Logo size={26} />
            <span className="brand-name">语聊</span>
          </div>
          <button type="button" className="icon-btn" title="收起侧边栏" aria-label="收起侧边栏" onClick={onCollapse}>
            <PanelLeftClose size={18} strokeWidth={1.7} />
          </button>
        </div>

        <button type="button" className="new-chat-btn" onClick={onNew}>
          <Plus size={17} strokeWidth={1.8} />
          <span>新对话</span>
        </button>

        <nav className="history" aria-label="历史对话">
          {conversations.length === 0 && (
            <div className="history-empty">
              <p>还没有对话</p>
              <span>点击「新对话」或用语音开始聊天</span>
            </div>
          )}
          {GROUPS.map((group) => {
            const items = grouped[group];
            if (!items || items.length === 0) return null;
            return (
              <div className="history-group" key={group}>
                <div className="history-group-title">{group}</div>
                {items.map((c) => {
                  const active = c.id === activeId;
                  const streaming = c.id === streamingConvId;
                  return (
                    <div
                      key={c.id}
                      className={`history-item ${active ? 'active' : ''}`}
                      role="button"
                      tabIndex={0}
                      title={c.title}
                      onClick={() => onSelect(c.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault();
                          onSelect(c.id);
                        }
                      }}
                    >
                      <span className="history-item-title">{c.title || '新对话'}</span>
                      {streaming ? (
                        <span className="history-streaming" title="正在回复">
                          <Loader2 size={13} className="spin" />
                        </span>
                      ) : (
                        <span className="history-time">{formatClock(c.updatedAt)}</span>
                      )}
                      <button
                        type="button"
                        className="history-delete"
                        title="删除对话"
                        aria-label={`删除对话 ${c.title}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          onDelete(c.id);
                        }}
                      >
                        <Trash2 size={13} strokeWidth={1.7} />
                      </button>
                    </div>
                  );
                })}
              </div>
            );
          })}
        </nav>

        <div className="sidebar-foot">
          <div className={`engine-pill engine-${engineStatus}`} title={engineMessage || statusText}>
            {engineStatus === 'ready' ? (
              <Volume2 size={14} strokeWidth={1.8} />
            ) : engineStatus === 'loading' ? (
              <Loader2 size={14} className="spin" />
            ) : engineStatus === 'error' ? (
              <AlertTriangle size={14} />
            ) : (
              <VolumeX size={14} />
            )}
            <span className="engine-pill-text">{statusText}</span>
            <span className={`engine-dot engine-dot-${engineStatus}`} />
          </div>
          <div className="sidebar-foot-row">
            <button type="button" className="foot-btn" onClick={onOpenSettings}>
              <Settings size={16} strokeWidth={1.7} />
              <span>设置</span>
            </button>
            <button
              type="button"
              className="icon-btn"
              title={theme === 'light' ? '切换到深色模式' : '切换到浅色模式'}
              aria-label={theme === 'light' ? '切换到深色模式' : '切换到浅色模式'}
              onClick={onToggleTheme}
            >
              {theme === 'light' ? <Moon size={16} strokeWidth={1.7} /> : <Sun size={16} strokeWidth={1.7} />}
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}