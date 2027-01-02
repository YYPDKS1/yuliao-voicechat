import { useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import {
  AlertCircle,
  Captions,
  CaptionsOff,
  Globe,
  Loader2,
  Monitor,
  Pause,
  PhoneOff,
  Play,
  RotateCcw,
  Settings2,
  Square,
  Volume2,
} from 'lucide-react';
import type { VoiceCallPhase } from '../types';
import { Logo } from './Logo';
import { VoiceOrb } from './VoiceOrb';
import { WindowControls } from './WindowControls';

interface VoiceCallOverlayProps {
  phase: VoiceCallPhase;
  speechPhase: 'idle' | 'synthesizing' | 'playing';
  modelLabel: string;
  voiceName: string;
  userText: string;
  assistantText: string;
  notice: string;
  searching?: string;
  error: string;
  bargeIn?: boolean;
  computerStep?: string;
  computerShot?: { dataUrl: string; caption?: string } | null;
  levelsRef: RefObject<number[]>;
  onOrbAction: () => void;
  onPrimaryAction: () => void;
  onHangup: () => void;
}

interface PhaseCopy {
  label: string;
  hint: string;
  orbLabel: string;
  primaryLabel: string;
  PrimaryIcon: typeof Pause;
  primaryDisabled: boolean;
  orbDisabled: boolean;
}

function getPhaseCopy(
  phase: VoiceCallPhase,
  speechPhase: 'idle' | 'synthesizing' | 'playing',
  modelLabel: string,
  bargeIn: boolean,
): PhaseCopy {
  const interruptHint = bargeIn ? '全双工监听中 · 直接开口说话即可打断（短促的「停」也可以）' : '点击光球或「打断」可以随时插话';
  switch (phase) {
    case 'connecting':
      return {
        label: '正在接通…',
        hint: '正在准备麦克风与本地语音引擎',
        orbLabel: '正在接通',
        primaryLabel: '接通中',
        PrimaryIcon: Volume2,
        primaryDisabled: true,
        orbDisabled: true,
      };
    case 'listening':
      return {
        label: '正在聆听',
        hint: bargeIn ? '全双工聆听中 · 直接说话，说完稍作停顿会自动发送' : '直接说话，说完稍作停顿会自动发送',
        orbLabel: '说完了，立即发送',
        primaryLabel: '暂停',
        PrimaryIcon: Pause,
        primaryDisabled: false,
        orbDisabled: false,
      };
    case 'transcribing':
      return {
        label: '正在识别…',
        hint: bargeIn ? 'SenseVoice 正在本地转写 · 也可以直接开口重新说' : 'SenseVoice 正在本地转写；点「打断」可以重说',
        orbLabel: '打断并重说',
        primaryLabel: '打断',
        PrimaryIcon: Square,
        primaryDisabled: false,
        orbDisabled: false,
      };
    case 'thinking':
      return {
        label: '正在思考…',
        hint: bargeIn ? `${modelLabel} 正在组织回答 · 直接说话即可打断` : `${modelLabel} 正在组织回答`,
        orbLabel: '打断并开始说话',
        primaryLabel: '打断',
        PrimaryIcon: Square,
        primaryDisabled: false,
        orbDisabled: false,
      };
    case 'working':
      return {
        label: '正在操作电脑…',
        hint: bargeIn
          ? `${modelLabel} 正在看屏幕并操作电脑 · 直接说话即可打断`
          : '点击光球或「打断」可随时停止电脑操作',
        orbLabel: '打断并停止电脑操作',
        primaryLabel: '打断',
        PrimaryIcon: Square,
        primaryDisabled: false,
        orbDisabled: false,
      };
    case 'speaking':
      return speechPhase === 'synthesizing'
        ? {
            label: '正在准备声音…',
            hint: bargeIn ? 'Breeze TTS 2 正在边想边说 · 直接说话即可打断' : 'Breeze TTS 2 正在本地合成语音',
            orbLabel: '打断并开始说话',
            primaryLabel: '打断',
            PrimaryIcon: Square,
            primaryDisabled: false,
            orbDisabled: false,
          }
        : {
            label: '正在说话…',
            hint: interruptHint,
            orbLabel: '打断并开始说话',
            primaryLabel: '打断',
            PrimaryIcon: Square,
            primaryDisabled: false,
            orbDisabled: false,
          };
    case 'paused':
      return {
        label: '已暂停聆听',
        hint: '点击继续，随时接着聊',
        orbLabel: '继续聆听',
        primaryLabel: '继续',
        PrimaryIcon: Play,
        primaryDisabled: false,
        orbDisabled: false,
      };
    case 'error':
      return {
        label: '通话遇到问题',
        hint: '可以重试，或检查麦克风与网络后继续',
        orbLabel: '重试',
        primaryLabel: '重试',
        PrimaryIcon: RotateCcw,
        primaryDisabled: false,
        orbDisabled: false,
      };
    default:
      return {
        label: '准备通话',
        hint: '',
        orbLabel: '准备通话',
        primaryLabel: '',
        PrimaryIcon: Volume2,
        primaryDisabled: true,
        orbDisabled: true,
      };
  }
}

export function VoiceCallOverlay({
  phase,
  speechPhase,
  modelLabel,
  voiceName,
  userText,
  assistantText,
  notice,
  searching = '',
  error,
  bargeIn = true,
  computerStep,
  computerShot,
  levelsRef,
  onOrbAction,
  onPrimaryAction,
  onHangup,
}: VoiceCallOverlayProps) {
  const [showCaptions, setShowCaptions] = useState(true);
  const captionsRef = useRef<HTMLDivElement | null>(null);
  const copy = useMemo(
    () => getPhaseCopy(phase, speechPhase, modelLabel, bargeIn),
    [phase, speechPhase, modelLabel, bargeIn],
  );

  useEffect(() => {
    const el = captionsRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [assistantText, userText, phase, showCaptions]);

  if (phase === 'off') return null;

  const userPlaceholder =
    phase === 'connecting'
      ? '正在连接麦克风…'
      : phase === 'paused'
        ? '通话已暂停'
        : phase === 'error'
          ? '尚未聆听'
          : '试着说点什么…';
  const assistantPlaceholder =
    phase === 'thinking'
      ? searching
        ? '正在联网搜索…'
        : '正在组织语言…'
      : phase === 'working'
        ? '正在操作电脑…'
        : phase === 'speaking' && speechPhase === 'synthesizing'
          ? '正在准备声音…'
          : phase === 'transcribing'
            ? '听清后我会马上回答'
            : phase === 'paused'
              ? '点击「继续」接着聊'
              : '回答会实时显示在这里';
  const showOrbActivity =
    phase === 'listening' || phase === 'speaking' || phase === 'thinking' || phase === 'working';

  return (
    <section
      className="voice-call"
      data-phase={phase}
      data-speech-phase={speechPhase}
      data-barge-in={bargeIn ? 'on' : 'off'}
      data-duplex={bargeIn ? 'on' : 'off'}
      role="dialog"
      aria-modal="true"
      aria-label="沉浸式语音通话"
    >
      <div className="voice-call-backdrop" aria-hidden="true">
        <span className="voice-call-halo" />
        <span className="voice-call-vignette" />
      </div>

      <header className="voice-call-top">
        <button
          type="button"
          className="voice-call-back"
          onClick={onHangup}
          title="结束通话并返回聊天 (Esc)"
          aria-label="结束通话并返回聊天"
        >
          <span className="voice-call-back-dot" aria-hidden="true" />
          <span>返回聊天</span>
        </button>
        <div className="voice-call-title">
          <Logo size={18} />
          <span className="voice-call-title-main">语音通话</span>
          <span className="voice-call-title-sep" aria-hidden="true">
            ·
          </span>
          <span className="voice-call-title-sub">
            {modelLabel} · {voiceName}
          </span>
          {bargeIn ? (
            <span
              className="voice-call-duplex-badge"
              data-testid="call-duplex"
              title="全双工：助手思考、说话、操作电脑或识别时，麦克风都持续聆听，直接开口即可打断"
            >
              全双工
            </span>
          ) : null}
        </div>
        <div className="voice-call-win">
          <WindowControls />
        </div>
      </header>

      <main className="voice-call-stage">
        <div className="voice-call-status" role="status" aria-live="polite">
          <span className={`voice-call-status-dot ${showOrbActivity ? 'is-live' : ''}`} aria-hidden="true" />
          <span className="voice-call-status-text">{copy.label}</span>
        </div>

        <button
          type="button"
          className="voice-call-orb"
          onClick={onOrbAction}
          disabled={copy.orbDisabled}
          aria-label={copy.orbLabel}
          title={copy.orbLabel}
        >
          <VoiceOrb phase={phase} speechPhase={speechPhase} levelsRef={levelsRef} />
        </button>

        <div className="voice-call-hint">{copy.hint}</div>

        <div className="voice-call-notice-slot" aria-live="polite">
          {searching && phase !== 'error' ? (
            <span className="voice-call-notice voice-call-searching" data-testid="call-searching">
              <Globe size={14} strokeWidth={1.8} />
              <Loader2 size={13} className="spin" />
              {searching}
            </span>
          ) : notice && phase !== 'error' ? (
            <span className="voice-call-notice">
              <AlertCircle size={14} strokeWidth={1.8} />
              {notice}
            </span>
          ) : null}
        </div>

        {phase === 'working' ? (
          <div className="vc-computer" role="status" aria-live="polite">
            {computerShot?.dataUrl ? (
              <div className="vc-computer-shot">
                <img src={computerShot.dataUrl} alt="当前屏幕预览" draggable={false} />
              </div>
            ) : null}
            <div className="vc-computer-meta">
              <span className="vc-computer-label">
                <Monitor size={13} strokeWidth={1.8} />
                正在操作电脑
              </span>
              <span className="vc-computer-step">{computerStep || '正在查看屏幕…'}</span>
            </div>
          </div>
        ) : null}

        {phase === 'error' ? (
          <div className="voice-call-error" role="alert">
            <div className="voice-call-error-head">
              <AlertCircle size={17} strokeWidth={1.9} />
              <span>{error || '语音通话遇到问题，请重试。'}</span>
            </div>
            <div className="voice-call-error-actions">
              <button type="button" className="vc-error-btn" onClick={onPrimaryAction}>
                <RotateCcw size={14} strokeWidth={1.9} />
                重试
              </button>
              {window.voiceChat?.openSoundSettings ? (
                <button
                  type="button"
                  className="vc-error-btn"
                  onClick={() => void window.voiceChat?.openSoundSettings()}
                >
                  <Settings2 size={14} strokeWidth={1.9} />
                  打开声音设置
                </button>
              ) : null}
            </div>
          </div>
        ) : null}

        {showCaptions && phase !== 'error' ? (
          <div className="voice-call-captions" ref={captionsRef}>
            <div className="vc-caption-row vc-caption-user">
              <span className="vc-caption-role">你</span>
              <p className={`vc-caption-text voice-call-user ${userText ? '' : 'is-placeholder'}`}>
                {userText || userPlaceholder}
              </p>
            </div>
            <div className="vc-caption-row vc-caption-assistant">
              <span className="vc-caption-role">助手</span>
              <p
                className={`vc-caption-text voice-call-assistant ${assistantText ? '' : 'is-placeholder'} ${
                  phase === 'thinking' && !assistantText ? 'is-typing' : ''
                }`}
                aria-live="polite"
              >
                {assistantText || assistantPlaceholder}
                {(phase === 'thinking' || phase === 'speaking' || phase === 'working') && assistantText ? (
                  <span className="vc-caret" aria-hidden="true" />
                ) : null}
              </p>
            </div>
          </div>
        ) : null}
      </main>

      <footer className="voice-call-controls">
        <button
          type="button"
          className={`vc-pill vc-captions-toggle ${showCaptions ? 'is-on' : ''}`}
          aria-pressed={showCaptions}
          onClick={() => setShowCaptions((v) => !v)}
          title={showCaptions ? '隐藏字幕' : '显示字幕'}
        >
          {showCaptions ? <Captions size={18} strokeWidth={1.8} /> : <CaptionsOff size={18} strokeWidth={1.8} />}
          <span>{showCaptions ? '隐藏字幕' : '显示字幕'}</span>
        </button>

        <button
          type="button"
          className="voice-call-hangup"
          onClick={onHangup}
          aria-label="结束通话"
          title="结束通话 (Esc)"
        >
          <PhoneOff size={25} strokeWidth={1.9} />
        </button>

        <button
          type="button"
          className="vc-pill vc-primary-action voice-call-primary-action"
          onClick={onPrimaryAction}
          disabled={copy.primaryDisabled}
          aria-label={copy.primaryLabel}
          title={copy.primaryLabel}
        >
          <copy.PrimaryIcon size={17} strokeWidth={1.9} />
          <span>{copy.primaryLabel}</span>
        </button>
      </footer>

      <div className="voice-call-footnote">
        {bargeIn ? '全双工 · 随时开口插话打断 · 语音全程在本机识别与合成 · Esc 结束通话' : '连续对话 · 随时打断 · 语音全程在本机识别与合成 · Esc 结束通话'}
      </div>
    </section>
  );
}