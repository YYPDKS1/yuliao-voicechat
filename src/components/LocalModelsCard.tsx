import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Download,
  HardDrive,
  Loader2,
  RefreshCw,
  Sparkles,
  Square,
} from 'lucide-react';
import type { LocalModelJob, LocalModelsStatus } from '../types';
import { backend } from '../lib/backend';

interface LocalModelsCardProps {
  onDeployed: () => void | Promise<void>;
  onStatus?: (status: LocalModelsStatus) => void;
  onShowToast?: (message: string, tone?: 'default' | 'error') => void;
}

const PHASE_LABELS: Record<string, string> = {
  downloading: '下载中',
  verifying: 'SHA-256 校验中',
  extracting: '解压中',
  deploying: '部署中',
  done: '已完成',
  error: '失败',
  cancelled: '已取消',
};

export function formatModelBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${Math.round(bytes)} B`;
}

export function formatModelSpeed(bps: number): string {
  if (!Number.isFinite(bps) || bps <= 0) return '';
  if (bps >= 1024 ** 2) return `${(bps / 1024 ** 2).toFixed(1)} MB/s`;
  if (bps >= 1024) return `${(bps / 1024).toFixed(0)} KB/s`;
  return `${Math.round(bps)} B/s`;
}

function formatEta(sec: number | null | undefined): string {
  if (sec == null || !Number.isFinite(sec) || sec <= 0) return '';
  if (sec >= 3600) {
    const h = Math.floor(sec / 3600);
    const m = Math.round((sec % 3600) / 60);
    return `${h} 小时 ${m} 分`;
  }
  if (sec >= 60) {
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return `${m} 分 ${s} 秒`;
  }
  return `${Math.max(1, Math.round(sec))} 秒`;
}

function jobIsActive(job: LocalModelJob | null): boolean {
  return !!job && (job.state === 'running' || job.state === 'deploying' || job.phase === 'downloading' || job.phase === 'verifying' || job.phase === 'extracting' || job.phase === 'deploying');
}

export function LocalModelsCard({ onDeployed, onStatus, onShowToast }: LocalModelsCardProps) {
  const [status, setStatus] = useState<LocalModelsStatus | null>(null);
  const [fetchError, setFetchError] = useState('');
  const [actionError, setActionError] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const onDeployedRef = useRef(onDeployed);
  const onStatusRef = useRef(onStatus);
  const onShowToastRef = useRef(onShowToast);
  onDeployedRef.current = onDeployed;
  onStatusRef.current = onStatus;
  onShowToastRef.current = onShowToast;

  const prevJobRef = useRef<LocalModelJob | null>(null);
  const syncedDoneRef = useRef(false);

  const applyStatus = useCallback((next: LocalModelsStatus) => {
    setStatus(next);
    setFetchError('');
    onStatusRef.current?.(next);

    const prev = prevJobRef.current;
    const job = next.job;
    if (prev && jobIsActive(prev) && job && !jobIsActive(job)) {
      if (job.state === 'done') {
        syncedDoneRef.current = true;
        onShowToastRef.current?.(
          job.mode === 'breeze_f16'
            ? 'F16 参考级音质已部署完成，已自动切换到 F16 模型'
            : '本地模型已部署完成，已自动切换到本地语音引擎',
        );
        void onDeployedRef.current();
      } else if (job.state === 'error') {
        onShowToastRef.current?.(job.message || '本地模型下载失败', 'error');
      } else if (job.state === 'cancelled') {
        onShowToastRef.current?.('已取消下载，已下载部分已保留，可随时继续');
      }
    }
    if (job && job.state === 'done' && !syncedDoneRef.current) {
      // A deployment may have finished while the settings tab was closed: pick up the new config.
      syncedDoneRef.current = true;
      void onDeployedRef.current();
    }
    prevJobRef.current = job;
  }, []);

  useEffect(() => {
    let disposed = false;
    let timer: number | null = null;

    const tick = async (manual = false) => {
      if (manual) setRefreshing(true);
      try {
        const next = await backend.getLocalModelsStatus();
        if (!disposed) applyStatus(next);
      } catch (err) {
        if (!disposed) setFetchError((err as Error)?.message || '无法读取本地模型状态');
      } finally {
        if (!disposed) {
          if (manual) setRefreshing(false);
          timer = window.setTimeout(() => void tick(false), 1000);
        }
      }
    };

    void tick(false);
    return () => {
      disposed = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [applyStatus]);

  const runDownload = async (mode: 'all' | 'breeze' | 'sensevoice' | 'breeze_f16') => {
    if (actionBusy) return;
    setActionBusy(true);
    setActionError('');
    try {
      const next = await backend.startLocalModelsDownload(mode);
      applyStatus(next);
      if (next.job?.state === 'done') {
        syncedDoneRef.current = true;
        void onDeployedRef.current();
      }
    } catch (err) {
      setActionError((err as Error)?.message || '启动下载失败，请稍后重试');
    } finally {
      setActionBusy(false);
    }
  };

  const runCancel = async () => {
    if (cancelling) return;
    setCancelling(true);
    setActionError('');
    try {
      const next = await backend.cancelLocalModelsDownload();
      applyStatus(next);
    } catch (err) {
      setActionError((err as Error)?.message || '取消下载失败，请稍后重试');
    } finally {
      setCancelling(false);
    }
  };

  const refreshNow = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      const next = await backend.getLocalModelsStatus();
      applyStatus(next);
    } catch (err) {
      setFetchError((err as Error)?.message || '无法读取本地模型状态');
    } finally {
      setRefreshing(false);
    }
  };

  if (!status) {
    return (
      <section className="settings-section local-models-section" data-testid="local-models-section">
        <div className="section-title-row">
          <div className="section-title">
            <HardDrive size={15} strokeWidth={1.8} />
            本地模型
          </div>
        </div>
        {fetchError ? (
          <div className="form-error" data-testid="local-models-load-error">
            <AlertCircle size={14} strokeWidth={2} />
            <span>{fetchError}</span>
          </div>
        ) : (
          <p className="field-hint">
            <Loader2 size={13} className="spin" /> 正在读取本地模型状态…
          </p>
        )}
      </section>
    );
  }

  const job = status.job;
  const active = jobIsActive(job) || status.running;
  const installed = status.installed;
  const breezeReady = installed.breeze;
  const asrReady = installed.asr;
  const overallPercent = Math.max(0, Math.min(100, Number(job?.overall_percent ?? 0)));
  const etaText = formatEta(job?.eta_sec);
  const speedText = formatModelSpeed(Number(job?.speed_bps ?? 0));
  const phaseText = job ? PHASE_LABELS[job.phase] || '' : '';
  const resultJob = !active && job && (job.state === 'done' || job.state === 'error' || job.state === 'cancelled') ? job : null;
  const f16 = status.f16_model || {
    id: 'breeze_model_f16' as const,
    label: 'Breeze TTS 2 权重（F16 参考级）',
    size: 6_279_630_784,
    installed: false,
  };
  const f16Active = active && job?.mode === 'breeze_f16';

  const renderProgress = () =>
    active && job ? (
      <div className="local-models-progress" data-testid="local-models-progress">
        <div className="local-models-progress-head">
          <span>
            {job.message || phaseText || '正在准备下载…'}
            {job.current_label && job.phase !== 'downloading' && job.phase !== 'extracting' ? `（${job.current_label}）` : ''}
          </span>
          <strong data-testid="local-models-percent">{overallPercent.toFixed(0)}%</strong>
        </div>
        <div
          className="local-models-bar"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(overallPercent)}
        >
          <div className="local-models-bar-fill" style={{ width: `${overallPercent}%` }} />
        </div>
        <div className="local-models-meta">
          <span>
            {formatModelBytes(Number(job.downloaded || 0))} / {formatModelBytes(Number(job.total || 0))}
          </span>
          {speedText && (
            <span data-testid="local-models-speed">
              {speedText}
              {etaText ? ` · 约剩 ${etaText}` : ''}
            </span>
          )}
          {phaseText && <span data-testid="local-models-phase">{phaseText}</span>}
        </div>
      </div>
    ) : null;

  const renderResult = () =>
    resultJob ? (
      <div
        className={`local-models-result ${resultJob.state === 'done' ? 'ok' : resultJob.state === 'error' ? 'error' : 'muted'}`}
        data-testid="local-models-result"
        data-state={resultJob.state}
      >
        {resultJob.state === 'done' && <CheckCircle2 size={14} strokeWidth={2} />}
        {resultJob.state === 'error' && <AlertCircle size={14} strokeWidth={2} />}
        <span>{resultJob.message || (resultJob.state === 'done' ? '本地模型已部署完成' : resultJob.error || '下载未完成')}</span>
      </div>
    ) : null;

  const renderF16Panel = (withJobPanels: boolean) => (
    <div className="local-models-f16" data-testid="local-models-f16">
      <div className="local-models-f16-head">
        <div className="local-models-comp-main">
          <Sparkles size={14} strokeWidth={1.8} />
          <span className="local-models-comp-name">F16 参考级音质（可选升级）</span>
          <span className="local-models-comp-size">{formatModelBytes(f16.size)}</span>
        </div>
        <span
          className={`local-models-comp-state ${f16.installed ? 'ok' : f16Active ? 'busy' : ''}`}
          data-testid="local-models-f16-state"
        >
          {f16Active && <Loader2 size={11} strokeWidth={2} className="spin" />}
          {f16.installed && <CheckCircle2 size={11} strokeWidth={2} />}
          {f16.installed ? '已安装' : f16Active ? phaseText || '下载中' : '未安装'}
        </span>
      </div>
      <p className="field-hint">
        完整 F16 权重不做量化，气息、情绪层次和长句稳定性更接近原始模型；下载约 {formatModelBytes(f16.size)}，运行时约 6–7 GB 显存。8GB 显卡会自动启用省显存模式（文本编码器放 CPU，实测 RTX 2070 SUPER 可运行，约 6.1 GB 显存），12GB 以上显卡全速运行更宽裕。
      </p>
      {withJobPanels && renderProgress()}
      {withJobPanels && renderResult()}
      {f16.installed ? (
        <p className="field-hint" data-testid="local-models-f16-ready">
          已就绪：在「Breeze TTS 2 → 模型档位」中选择 F16 并保存即可切换；刚下载完成会自动切换到 F16。
        </p>
      ) : (
        <div className="local-models-f16-actions">
          <button
            type="button"
            className="btn btn-small"
            data-testid="local-models-download-f16"
            onClick={() => void runDownload('breeze_f16')}
            disabled={actionBusy || active || !breezeReady}
          >
            {f16Active ? <Loader2 size={13} className="spin" /> : <Download size={13} strokeWidth={1.9} />}
            {f16Active ? 'F16 下载中…' : `下载 F16 参考级模型（约 ${formatModelBytes(f16.size)}）`}
          </button>
          {!breezeReady && <span className="field-hint">请先安装 Breeze TTS 2 标准版（Q8_0 权重 + 运行库）。</span>}
        </div>
      )}
    </div>
  );

  // Full installer: models are bundled next to the app; keep a compact note instead of download buttons.
  if (status.bundled && status.installed.all) {
    return (
      <section className="settings-section local-models-section" data-testid="local-models-section" data-bundled="true">
        <div className="section-title-row">
          <div className="section-title">
            <HardDrive size={15} strokeWidth={1.8} />
            本地模型
          </div>
          <span className="engine-badge local-models-badge-ok" data-testid="local-models-badge">
            <CheckCircle2 size={12} strokeWidth={2} /> 完整版已内置
          </span>
        </div>
        <p className="field-hint" data-testid="local-models-bundled">
          Breeze TTS 2（{formatModelBytes(status.breeze_size)}）与 SenseVoice（{formatModelBytes(status.asr_size)}）已随完整版安装包内置，无需下载，可在下方直接切换使用。
        </p>
        {fetchError && (
          <div className="form-error" data-testid="local-models-load-error">
            <AlertCircle size={14} strokeWidth={2} />
            <span>{fetchError}</span>
          </div>
        )}
        {actionError && (
          <div className="form-error" data-testid="local-models-action-error">
            <AlertCircle size={14} strokeWidth={2} />
            <span>{actionError}</span>
          </div>
        )}
        {renderF16Panel(true)}
      </section>
    );
  }

  const primaryLabel = installed.all
    ? '重新部署并启用本地引擎'
    : breezeReady && !asrReady
      ? '下载并部署 SenseVoice 语音识别（约 163 MB）'
      : asrReady && !breezeReady
        ? '下载并部署 Breeze TTS 2（约 3.6 GB）'
        : `一键下载并部署 Breeze TTS 2 + SenseVoice（约 ${formatModelBytes(status.total_size)}）`;

  const componentStateLabel = (id: string, isInstalled: boolean): string => {
    if (isInstalled) return '已安装';
    if (active && job && (job.state === 'running' || job.state === 'deploying')) {
      if (job.current === id) return phaseText || '处理中';
      if (job.completed?.includes(id)) return '已下载';
    }
    return '未安装';
  };

  return (
    <section
      className="settings-section local-models-section"
      data-testid="local-models-section"
      data-bundled={status.bundled ? 'true' : 'false'}
      data-installed-all={installed.all ? 'true' : 'false'}
    >
      <div className="section-title-row">
        <div className="section-title">
          <HardDrive size={15} strokeWidth={1.8} />
          本地模型
          <span
            className={`engine-badge ${installed.all ? 'local-models-badge-ok' : active ? 'local-models-badge-busy' : ''}`}
            data-testid="local-models-badge"
          >
            {installed.all ? (
              <>
                <CheckCircle2 size={12} strokeWidth={2} /> 已就绪
              </>
            ) : active ? (
              <>
                <Loader2 size={12} strokeWidth={2} className="spin" /> 部署中
              </>
            ) : breezeReady || asrReady ? (
              '部分安装'
            ) : (
              '未安装'
            )}
          </span>
        </div>
        <button
          type="button"
          className="btn btn-small btn-ghost"
          data-testid="local-models-refresh"
          onClick={() => void refreshNow()}
          disabled={refreshing}
          title="刷新本地模型状态"
        >
          <RefreshCw size={13} strokeWidth={1.9} className={refreshing ? 'spin' : ''} />
          刷新
        </button>
      </div>
      <p className="field-hint">
        {status.bundled
          ? '检测到完整版内置的本地模型文件不完整，可在此一键补齐。'
          : '轻量版不内置模型权重，安装包更小、下载更快。可先用 Windows 系统语音 + API 识别；需要离线高质语音时，点下方按钮一键把 Breeze TTS 2 与 SenseVoice 下载部署到本机（支持断点续传、SHA-256 校验，部署后自动切换引擎）。'}
      </p>
      {fetchError && (
        <div className="form-error" data-testid="local-models-load-error">
          <AlertCircle size={14} strokeWidth={2} />
          <span>{fetchError}</span>
        </div>
      )}

      <div className="local-models-list" data-testid="local-models-components">
        {status.components.map((comp) => {
          const compActive = active && job?.current === comp.id;
          return (
            <div
              key={comp.id}
              className={`local-models-comp ${comp.installed ? 'is-installed' : ''} ${compActive ? 'is-active' : ''}`}
              data-testid={`local-models-component-${comp.id}`}
            >
              <div className="local-models-comp-main">
                {comp.id === 'sensevoice' ? (
                  <Sparkles size={14} strokeWidth={1.8} />
                ) : (
                  <HardDrive size={14} strokeWidth={1.8} />
                )}
                <span className="local-models-comp-name">{comp.label}</span>
                <span className="local-models-comp-size">{formatModelBytes(comp.size)}</span>
              </div>
              <span
                className={`local-models-comp-state ${comp.installed ? 'ok' : compActive ? 'busy' : ''}`}
                data-testid={`local-models-component-state-${comp.id}`}
              >
                {compActive && <Loader2 size={11} strokeWidth={2} className="spin" />}
                {comp.installed && <CheckCircle2 size={11} strokeWidth={2} />}
                {componentStateLabel(comp.id, comp.installed)}
              </span>
            </div>
          );
        })}
      </div>

      {renderF16Panel(false)}

      {renderProgress()}
      {renderResult()}

      {actionError && (
        <div className="form-error" data-testid="local-models-action-error">
          <AlertCircle size={14} strokeWidth={2} />
          <span>{actionError}</span>
        </div>
      )}

      <div className="local-models-actions">
        {active ? (
          <button
            type="button"
            className="btn btn-small local-models-cancel-btn"
            data-testid="local-models-cancel"
            onClick={() => void runCancel()}
            disabled={cancelling || !status.running}
          >
            {cancelling ? <Loader2 size={13} className="spin" /> : <Square size={12} strokeWidth={2} />}
            取消下载（保留断点）
          </button>
        ) : (
          <>
            <button
              type="button"
              className="btn btn-small btn-primary local-models-primary-btn"
              data-testid="local-models-download-all"
              onClick={() => void runDownload('all')}
              disabled={actionBusy}
            >
              {actionBusy ? <Loader2 size={13} className="spin" /> : <Download size={13} strokeWidth={1.9} />}
              {primaryLabel}
            </button>
            <button
              type="button"
              className="btn btn-small"
              data-testid="local-models-download-breeze"
              onClick={() => void runDownload('breeze')}
              disabled={actionBusy || breezeReady}
            >
              <Download size={13} strokeWidth={1.9} />
              {breezeReady ? 'Breeze TTS 2 已安装' : '仅下载并部署 Breeze TTS 2（约 3.6 GB）'}
            </button>
            <button
              type="button"
              className="btn btn-small"
              data-testid="local-models-download-sensevoice"
              onClick={() => void runDownload('sensevoice')}
              disabled={actionBusy || asrReady}
            >
              <Download size={13} strokeWidth={1.9} />
              {asrReady ? 'SenseVoice 已安装' : '仅下载 SenseVoice 语音识别（约 163 MB）'}
            </button>
          </>
        )}
      </div>
      <p className="field-hint local-models-foot">
        {status.bundled
          ? '模型目录为完整版内置目录，缺失文件会补齐到应用资源目录。'
          : `下载目录：${status.paths?.models_dir || '用户数据目录'}（权重）与 ${status.paths?.breeze_dir || '用户数据目录'}（运行库 + 预置音色）。下载中断后再次点击会从断点继续。`}
      </p>
    </section>
  );
}
