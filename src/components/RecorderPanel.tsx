import { Check, Loader2, X } from 'lucide-react';
import type { RefObject } from 'react';
import { formatDuration } from '../lib/format';
import { Waveform } from './Waveform';

export type RecordPanelPhase = 'requesting' | 'recording' | 'transcribing';

interface RecorderPanelProps {
  phase: RecordPanelPhase;
  elapsedMs: number;
  levelsRef: RefObject<number[]>;
  onCancel: () => void;
  onFinish: () => void;
}

export function RecorderPanel({ phase, elapsedMs, levelsRef, onCancel, onFinish }: RecorderPanelProps) {
  return (
    <div className={`recorder-panel recorder-${phase}`}>
      <div className="recorder-left">
        <span className={`rec-dot ${phase === 'recording' ? 'rec-dot-live' : ''}`} />
        <span className="rec-label">
          {phase === 'requesting' ? '正在请求麦克风…' : phase === 'recording' ? '正在聆听' : '正在识别语音…'}
        </span>
      </div>
      <div className="recorder-wave">
        {phase === 'transcribing' ? (
          <div className="recorder-transcribing">
            <Loader2 size={16} className="spin" />
            <span>本地识别中</span>
          </div>
        ) : (
          <Waveform levelsRef={levelsRef} />
        )}
      </div>
      <div className="recorder-right">
        <span className="rec-timer" title="最长可录制 60 秒">
          {formatDuration(elapsedMs)} <em>/ 01:00</em>
        </span>
        {phase !== 'transcribing' && (
          <>
            <button
              type="button"
              className="rec-btn rec-btn-cancel"
              title="取消录音 (Esc)"
              aria-label="取消录音"
              onClick={onCancel}
            >
              <X size={17} strokeWidth={1.9} />
            </button>
            <button
              type="button"
              className="rec-btn rec-btn-finish"
              title="完成录音 (Enter)"
              aria-label="完成录音"
              disabled={phase !== 'recording'}
              onClick={onFinish}
            >
              <Check size={17} strokeWidth={2} />
            </button>
          </>
        )}
      </div>
    </div>
  );
}