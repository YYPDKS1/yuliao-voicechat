import { AlertCircle, ArrowUpRight, KeyRound, Languages, Lightbulb, PenLine, PhoneCall, Volume2 } from 'lucide-react';
import { Logo } from './Logo';

interface EmptyStateProps {
  apiReady: boolean;
  requiresApiKey: boolean;
  providerName?: string;
  engineReady: boolean;
  engineNotice?: string | null;
  onOpenApiSettings: () => void;
  onPickSuggestion: (text: string) => void;
  onStartCall: () => void;
}

const SUGGESTIONS: Array<{
  icon: typeof PenLine;
  title: string;
  desc: string;
  prompt: string;
  isCall?: boolean;
}> = [
  {
    icon: PenLine,
    title: '帮我写一段文字',
    desc: '简短、自然、可以直接发出',
    prompt: '帮我写一段简短的工作日早安问候，语气自然一点。',
  },
  {
    icon: Lightbulb,
    title: '解释一个概念',
    desc: '用最通俗的话讲清楚',
    prompt: '用通俗的话解释一下什么是大语言模型，尽量简短。',
  },
  {
    icon: Languages,
    title: '英语口语陪练',
    desc: '用英语和我聊聊今天',
    prompt: "Let's practice English conversation. Ask me a question about my day.",
  },
  {
    icon: PhoneCall,
    title: '打个语音电话',
    desc: '沉浸式连续对话，随时打断',
    prompt: '你好，请用三句话介绍一下你自己。',
    isCall: true,
  },
];

export function EmptyState({
  apiReady,
  requiresApiKey,
  providerName = 'AI',
  engineReady,
  engineNotice,
  onOpenApiSettings,
  onPickSuggestion,
  onStartCall,
}: EmptyStateProps) {
  return (
    <div className="empty-state">
      <div className="empty-container">
        <div className="empty-hero">
          <Logo size={44} />
          <h1>有什么可以帮你？</h1>
          <p>和 {providerName} 对话；开启电脑模式后，它还能看屏幕并操作电脑。语音识别与朗读全部在本机离线完成。</p>
        </div>

        {requiresApiKey && !apiReady && (
          <div className="notice-card notice-key">
            <div className="notice-icon">
              <KeyRound size={18} strokeWidth={1.8} />
            </div>
            <div className="notice-content">
              <strong>还差一步：配置 {providerName} API Key</strong>
              <span>填写你自己的 API Key 后即可开始对话，Key 只保存在本机。</span>
            </div>
            <button type="button" className="btn btn-primary btn-small" onClick={onOpenApiSettings}>
              去配置
              <ArrowUpRight size={14} strokeWidth={1.9} />
            </button>
          </div>
        )}

        {engineNotice && (
          <div className="notice-card notice-warn">
            <div className="notice-icon">
              <AlertCircle size={18} strokeWidth={1.8} />
            </div>
            <div className="notice-content">
              <strong>本地语音引擎加载异常</strong>
              <span>{engineNotice}</span>
            </div>
          </div>
        )}

        <div className="suggestion-grid">
          {SUGGESTIONS.map((s) => {
            const Icon = s.icon;
            return (
              <button
                key={s.title}
                type="button"
                className="suggestion-card"
                onClick={() => {
                  if (s.isCall && engineReady && apiReady) onStartCall();
                  else onPickSuggestion(s.prompt);
                }}
              >
                <Icon size={18} strokeWidth={1.7} />
                <span className="suggestion-title">{s.title}</span>
                <span className="suggestion-desc">{s.desc}</span>
              </button>
            );
          })}
        </div>

        <div className="empty-features">
          <span><PhoneCall size={13} strokeWidth={1.8} /> 沉浸式语音通话</span>
          <span><Logo size={13} /> SenseVoice 本地识别</span>
          <span><Volume2 size={13} strokeWidth={1.8} /> Breeze TTS 2 本地语音</span>
          <span><Lightbulb size={13} strokeWidth={1.8} /> 看屏幕与电脑操作</span>
        </div>
      </div>
    </div>
  );
}