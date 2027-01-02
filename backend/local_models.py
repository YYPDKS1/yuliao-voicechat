"""One-click local speech model downloader for the Lite installer.

The full installer bundles Breeze TTS 2 (runtime + Q8_0 GGUF) and SenseVoice.
The Lite installer ships without them; this module downloads, verifies and
extracts the same assets into the user's model folders so local engines can be
enabled without reinstalling the app.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tarfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

import httpx

logger = logging.getLogger("voicechat.local_models")

ASYNC_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
BREEZE_MODEL_FILE = "breeze-tts-2-q8_0.gguf"
BREEZE_MODEL_SIZE = 3_568_844_480
BREEZE_MODEL_SHA256 = "a02bcc4b69b0601032727f8040c4942149b1b73aa0f69022fe5aaa6a8f0ef879"
BREEZE_MODEL_URLS = (
    "https://modelscope.cn/api/v1/models/tardigrade4ai/Breeze-TTS-2.cpp/repo?Revision=master&FilePath=breeze-tts-2-q8_0.gguf",
)

# Optional reference-quality upgrade: full F16 weights (no quantization).
BREEZE_F16_FILE = "breeze-tts-2-f16.gguf"
BREEZE_F16_SIZE = 6_279_630_784
BREEZE_F16_SHA256 = "db740cd464d75f2635a891586f083c5b466fd63542bebd957fe7890324b04c35"
BREEZE_F16_URLS = (
    "https://modelscope.cn/api/v1/models/tardigrade4ai/Breeze-TTS-2.cpp/repo?Revision=master&FilePath=breeze-tts-2-f16.gguf",
)

BREEZE_RUNTIME_SIZE = 72_930_161
BREEZE_RUNTIME_SHA256 = "63fb117e5c6b04e33ac513d6ca80c621d01bdbdebcf7a8486f872d181ae3c88f"
BREEZE_RUNTIME_URLS = (
    "https://github.com/HoppouAI/Breeze-TTS-2.cpp/releases/download/v0.1.7/breeze-tts-2-v0.1.7-windows-x64-vulkan.zip",
)
BREEZE_RUNTIME_FILES = ("breeze-server.exe", "libbreeze.dll", "LICENSE", "THIRD_PARTY_NOTICES.txt")

SENSEVOICE_SIZE = 163_002_883
SENSEVOICE_SHA256 = "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e"
SENSEVOICE_URLS = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2",
)
SENSEVOICE_FILES = ("model.int8.onnx", "tokens.txt", "LICENSE")

COMPONENT_LABELS = {
    "breeze_model": "Breeze TTS 2 权重（Q8_0 GGUF）",
    "breeze_runtime": "Breeze TTS 2 运行库（Vulkan）",
    "sensevoice": "SenseVoice 语音识别模型",
    "breeze_model_f16": "Breeze TTS 2 权重（F16 参考级）",
}
COMPONENT_SIZES = {
    "breeze_model": BREEZE_MODEL_SIZE,
    "breeze_runtime": BREEZE_RUNTIME_SIZE,
    "sensevoice": SENSEVOICE_SIZE,
    "breeze_model_f16": BREEZE_F16_SIZE,
}
MODE_COMPONENTS = {
    "breeze": ("breeze_model", "breeze_runtime"),
    "all": ("breeze_model", "breeze_runtime", "sensevoice"),
    "sensevoice": ("sensevoice",),
    "breeze_f16": ("breeze_model_f16",),
}


class ModelDownloadCancelled(Exception):
    pass


class ModelDownloadError(RuntimeError):
    pass


def _sha256_file(path: Path, cancel: threading.Event | None = None) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            if cancel is not None and cancel.is_set():
                raise ModelDownloadCancelled()
            chunk = fh.read(16 * 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _safe_remove(path: Path) -> None:
    try:
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


class LocalModelManager:
    """Downloads and installs optional local speech models with progress reporting."""

    def __init__(
        self,
        models_dir: Path,
        breeze_dir: Path,
        bundled: bool = False,
        on_deployed: Callable[[str], None] | None = None,
        urls: dict[str, tuple[str, ...]] | None = None,
        sizes: dict[str, int] | None = None,
        sha256: dict[str, str] | None = None,
    ):
        self.models_dir = Path(models_dir)
        self.breeze_dir = Path(breeze_dir)
        self.bundled = bool(bundled)
        self.on_deployed = on_deployed
        self._urls = {
            "breeze_model": BREEZE_MODEL_URLS,
            "breeze_runtime": BREEZE_RUNTIME_URLS,
            "sensevoice": SENSEVOICE_URLS,
            "breeze_model_f16": BREEZE_F16_URLS,
        }
        if urls:
            self._urls.update(urls)
        self._sizes = dict(COMPONENT_SIZES)
        if sizes:
            self._sizes.update(sizes)
        self._sha = {
            "breeze_model": BREEZE_MODEL_SHA256,
            "breeze_runtime": BREEZE_RUNTIME_SHA256,
            "sensevoice": SENSEVOICE_SHA256,
            "breeze_model_f16": BREEZE_F16_SHA256,
        }
        if sha256:
            self._sha.update(sha256)
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None
        self._job: dict[str, Any] | None = None
        self._last_sample_time = 0.0
        self._last_sample_bytes = 0
        self._speed_bps = 0.0

    # ------------------------------------------------------------ install checks
    def _breeze_model_installed(self) -> bool:
        path = self.models_dir / BREEZE_MODEL_FILE
        try:
            return path.is_file() and path.stat().st_size == self._sizes["breeze_model"]
        except OSError:
            return False

    def _breeze_runtime_installed(self) -> bool:
        try:
            exe = self.breeze_dir / "breeze-server.exe"
            dll = self.breeze_dir / "libbreeze.dll"
            return exe.is_file() and exe.stat().st_size > 0 and dll.is_file() and dll.stat().st_size > 0
        except OSError:
            return False

    def _breeze_f16_installed(self) -> bool:
        path = self.models_dir / BREEZE_F16_FILE
        try:
            return path.is_file() and path.stat().st_size == self._sizes["breeze_model_f16"]
        except OSError:
            return False

    def _sensevoice_installed(self) -> bool:
        try:
            folder = self.models_dir / ASYNC_DIR_NAME
            model = folder / "model.int8.onnx"
            tokens = folder / "tokens.txt"
            min_model = max(1, int(self._sizes["sensevoice"] * 1.2))
            return model.is_file() and model.stat().st_size >= min_model and tokens.is_file() and tokens.stat().st_size > 0
        except OSError:
            return False

    def is_installed(self, component: str) -> bool:
        if component == "breeze_model":
            return self._breeze_model_installed()
        if component == "breeze_runtime":
            return self._breeze_runtime_installed()
        if component == "sensevoice":
            return self._sensevoice_installed()
        if component == "breeze_model_f16":
            return self._breeze_f16_installed()
        return False

    def installed_map(self) -> dict[str, bool]:
        breeze = self._breeze_model_installed() and self._breeze_runtime_installed()
        asr = self._sensevoice_installed()
        return {"breeze": breeze, "asr": asr, "all": breeze and asr}

    def status(self) -> dict[str, Any]:
        with self._lock:
            installed = self.installed_map()
            components = []
            for cid in ("breeze_model", "breeze_runtime", "sensevoice"):
                components.append(
                    {
                        "id": cid,
                        "label": COMPONENT_LABELS[cid],
                        "size": self._sizes[cid],
                        "installed": self.is_installed(cid),
                    }
                )
            job = dict(self._job) if self._job else None
            running = bool(self._thread is not None and self._thread.is_alive())
            f16_id = "breeze_model_f16"
            f16_model = {
                "id": f16_id,
                "label": COMPONENT_LABELS[f16_id],
                "size": self._sizes[f16_id],
                "installed": self.is_installed(f16_id),
            }
            base_total = sum(self._sizes[cid] for cid in ("breeze_model", "breeze_runtime", "sensevoice"))
            return {
                "ok": True,
                "bundled": self.bundled,
                "installed": installed,
                "components": components,
                "f16_model": f16_model,
                "job": job,
                "running": running,
                "paths": {"models_dir": str(self.models_dir), "breeze_dir": str(self.breeze_dir)},
                "total_size": base_total,
                "breeze_size": self._sizes["breeze_model"] + self._sizes["breeze_runtime"],
                "asr_size": self._sizes["sensevoice"],
            }

    # ------------------------------------------------------------ job lifecycle
    def start(self, mode: str = "all") -> dict[str, Any]:
        mode = str(mode or "all").strip().lower()
        if mode not in MODE_COMPONENTS:
            raise ValueError("不支持的下载模式")
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ModelDownloadError("本地模型正在下载中，请稍候")
            if mode == "breeze_f16" and not self.installed_map()["breeze"]:
                raise ModelDownloadError("请先下载并部署 Breeze TTS 2 标准版，再升级 F16 参考级音质")
            pending = [cid for cid in MODE_COMPONENTS[mode] if not self.is_installed(cid)]
            total = sum(self._sizes[cid] for cid in pending)
            now = time.time()
            if not pending:
                job = {
                    "state": "done",
                    "mode": mode,
                    "include_asr": mode in ("all", "sensevoice"),
                    "current": None,
                    "current_label": "",
                    "phase": "done",
                    "downloaded": 0,
                    "total": 0,
                    "percent": 100.0,
                    "overall_percent": 100.0,
                    "speed_bps": 0.0,
                    "eta_sec": None,
                    "message": "本地模型已就绪，无需下载",
                    "error": None,
                    "started_at": now,
                    "updated_at": now,
                    "finished_at": now,
                    "components": [],
                    "completed": [],
                }
                self._job = job
                try:
                    self._deploy(mode)
                except Exception as exc:  # pragma: no cover - defensive
                    job["state"] = "error"
                    job["error"] = str(exc)
                    job["message"] = f"启用本地模型失败：{exc}"
                return self.status()
            self.models_dir.mkdir(parents=True, exist_ok=True)
            self.breeze_dir.mkdir(parents=True, exist_ok=True)
            self._cancel.clear()
            self._speed_bps = 0.0
            self._last_sample_time = 0.0
            self._last_sample_bytes = 0
            self._job = {
                "state": "running",
                "mode": mode,
                "include_asr": mode in ("all", "sensevoice"),
                "current": pending[0],
                "current_label": COMPONENT_LABELS[pending[0]],
                "phase": "downloading",
                "downloaded": 0,
                "total": total,
                "percent": 0.0,
                "overall_percent": 0.0,
                "speed_bps": 0.0,
                "eta_sec": None,
                "message": "准备下载本地模型…",
                "error": None,
                "started_at": now,
                "updated_at": now,
                "finished_at": None,
                "components": pending,
                "completed": [],
            }
            self._thread = threading.Thread(target=self._run_job, args=(mode, pending, total), name="model-downloader", daemon=True)
            self._thread.start()
            return self.status()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._cancel.set()
                if self._job:
                    self._job["message"] = "正在取消下载…"
                    self._job["updated_at"] = time.time()
        return self.status()

    def wait_for_job(self, timeout: float = 30.0) -> dict[str, Any] | None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return self.status().get("job")

    def _deploy(self, mode: str) -> None:
        if self.on_deployed is not None:
            self.on_deployed(mode)

    # ------------------------------------------------------------ progress helpers
    def _update_job(self, **fields: Any) -> None:
        with self._lock:
            if self._job is None:
                return
            self._job.update(fields)
            self._job["updated_at"] = time.time()

    def _set_progress(
        self,
        *,
        current_id: str,
        phase: str,
        overall_downloaded: int,
        overall_total: int,
        file_downloaded: int | None = None,
        message: str | None = None,
    ) -> None:
        now = time.time()
        if self._last_sample_time <= 0:
            self._last_sample_time = now
            self._last_sample_bytes = overall_downloaded
        dt = now - self._last_sample_time
        if dt >= 0.5:
            delta = max(0, overall_downloaded - self._last_sample_bytes)
            inst = delta / dt
            self._speed_bps = inst if self._speed_bps <= 0 else self._speed_bps * 0.65 + inst * 0.35
            self._last_sample_time = now
            self._last_sample_bytes = overall_downloaded
        overall_pct = (overall_downloaded / overall_total * 100.0) if overall_total > 0 else 0.0
        file_pct = overall_pct
        if file_downloaded is not None:
            comp_size = max(1, self._sizes[current_id])
            file_pct = min(100.0, max(0.0, file_downloaded / comp_size * 100.0))
        speed = self._speed_bps if phase == "downloading" else 0.0
        remaining = max(0, overall_total - overall_downloaded)
        eta = remaining / speed if speed > 1024 else None
        with self._lock:
            if self._job is None:
                return
            self._job.update(
                {
                    "current": current_id,
                    "current_label": COMPONENT_LABELS[current_id],
                    "phase": phase,
                    "downloaded": int(overall_downloaded),
                    "total": int(overall_total),
                    "percent": round(file_pct, 1),
                    "overall_percent": round(overall_pct, 1),
                    "speed_bps": speed,
                    "eta_sec": eta,
                    "updated_at": now,
                }
            )
            if message is not None:
                self._job["message"] = message

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise ModelDownloadCancelled()

    # ------------------------------------------------------------ runner
    def _run_job(self, mode: str, pending: list[str], total: int) -> None:
        completed: list[str] = []
        done_bytes = 0
        try:
            for cid in pending:
                self._check_cancel()
                comp_size = self._sizes[cid]
                if cid == "breeze_model":
                    self._install_breeze_model(cid, comp_size, done_bytes, total)
                elif cid == "breeze_runtime":
                    self._install_breeze_runtime(cid, comp_size, done_bytes, total)
                elif cid == "sensevoice":
                    self._install_sensevoice(cid, comp_size, done_bytes, total)
                elif cid == "breeze_model_f16":
                    self._install_breeze_f16(cid, comp_size, done_bytes, total)
                completed.append(cid)
                done_bytes += comp_size
            self._update_job(
                state="deploying",
                phase="deploying",
                current=None,
                current_label="",
                downloaded=total,
                total=total,
                percent=100.0,
                overall_percent=100.0,
                speed_bps=0.0,
                eta_sec=0,
                message="下载完成，正在启用本地语音引擎…",
                completed=completed,
            )
            self._deploy(mode)
            now = time.time()
            include_asr = mode in ("all", "sensevoice")
            if mode == "breeze_f16":
                done_msg = "Breeze TTS 2 F16 参考级音质已部署完成，正在切换到 F16 模型"
            elif include_asr:
                done_msg = "Breeze TTS 2 与 SenseVoice 已部署完成，本地语音引擎正在加载"
            else:
                done_msg = "Breeze TTS 2 已部署完成，本地语音引擎正在加载"
            self._update_job(
                state="done",
                phase="done",
                current=None,
                current_label="",
                downloaded=total,
                total=total,
                percent=100.0,
                overall_percent=100.0,
                speed_bps=0.0,
                eta_sec=0,
                message=done_msg,
                error=None,
                completed=completed,
                finished_at=now,
            )
        except ModelDownloadCancelled:
            now = time.time()
            self._update_job(
                state="cancelled",
                phase="cancelled",
                speed_bps=0.0,
                eta_sec=None,
                message="已取消下载；已下载的部分会保留，再次下载将从断点继续",
                completed=completed,
                finished_at=now,
            )
        except Exception as exc:
            logger.exception("Local model download failed")
            now = time.time()
            self._update_job(
                state="error",
                phase="error",
                speed_bps=0.0,
                eta_sec=None,
                message=f"下载失败：{exc}",
                error=str(exc) or exc.__class__.__name__,
                completed=completed,
                finished_at=now,
            )

    # ------------------------------------------------------------ download core
    def _download_resumable(
        self,
        cid: str,
        urls: tuple[str, ...],
        part: Path,
        expected_size: int,
        done_bytes: int,
        total: int,
    ) -> None:
        part.parent.mkdir(parents=True, exist_ok=True)
        last_error: Exception | None = None
        for url in urls:
            for attempt in range(2):
                self._check_cancel()
                resume = 0
                try:
                    if part.is_file():
                        resume = part.stat().st_size
                        if resume > expected_size:
                            part.unlink(missing_ok=True)
                            resume = 0
                        elif resume == expected_size and expected_size > 0:
                            return
                    headers: dict[str, str] = {}
                    if resume > 0:
                        headers["Range"] = f"bytes={resume}-"
                    timeout = httpx.Timeout(connect=20.0, read=90.0, write=30.0, pool=20.0)
                    with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                        with client.stream("GET", url, headers=headers) as resp:
                            if resume > 0 and resp.status_code == 416:
                                # Server thinks the part is already complete.
                                part.unlink(missing_ok=True)
                                raise ModelDownloadError("断点续传位置无效，重新开始下载")
                            if resume > 0 and resp.status_code == 200:
                                resume = 0  # server ignored Range: restart
                            elif resp.status_code not in (200, 206):
                                raise ModelDownloadError(f"下载地址返回 HTTP {resp.status_code}")
                            if resume == 0:
                                mode = "wb"
                            else:
                                mode = "ab"
                            content_len = int(resp.headers.get("content-length") or 0)
                            if content_len <= 0 and expected_size > 0:
                                content_len = max(0, expected_size - resume)
                            received = resume
                            self._set_progress(
                                current_id=cid,
                                phase="downloading",
                                overall_downloaded=done_bytes + received,
                                overall_total=total,
                                file_downloaded=received,
                                message=f"正在下载 {COMPONENT_LABELS[cid]}…",
                            )
                            with open(part, mode) as fh:
                                last_update = time.time()
                                for chunk in resp.iter_bytes(1024 * 64):
                                    self._check_cancel()
                                    if not chunk:
                                        continue
                                    fh.write(chunk)
                                    received += len(chunk)
                                    now = time.time()
                                    if now - last_update >= 0.15:
                                        last_update = now
                                        self._set_progress(
                                            current_id=cid,
                                            phase="downloading",
                                            overall_downloaded=done_bytes + received,
                                            overall_total=total,
                                            file_downloaded=received,
                                            message=f"正在下载 {COMPONENT_LABELS[cid]}…",
                                        )
                    if expected_size > 0 and received != expected_size:
                        raise ModelDownloadError(f"文件大小不完整：已收到 {received} 字节，预期 {expected_size} 字节")
                    self._set_progress(
                        current_id=cid,
                        phase="downloading",
                        overall_downloaded=done_bytes + received,
                        overall_total=total,
                        file_downloaded=received,
                        message=f"正在下载 {COMPONENT_LABELS[cid]}…",
                    )
                    return
                except ModelDownloadCancelled:
                    raise
                except Exception as exc:
                    last_error = exc
                    logger.warning("Download attempt failed (%s, try %s): %s", cid, attempt + 1, exc)
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
        raise ModelDownloadError(f"下载 {COMPONENT_LABELS[cid]} 失败：{last_error}")

    def _verify(self, cid: str, path: Path, done_bytes: int, total: int) -> None:
        expected = self._sha.get(cid)
        if not expected:
            return
        self._set_progress(
            current_id=cid,
            phase="verifying",
            overall_downloaded=done_bytes,
            overall_total=total,
            message=f"正在校验 {COMPONENT_LABELS[cid]} 的 SHA-256…",
        )
        actual = _sha256_file(path, self._cancel)
        if actual.lower() != expected.lower():
            _safe_remove(path)
            raise ModelDownloadError(f"SHA-256 校验失败（{COMPONENT_LABELS[cid]}），请重试下载")

    # ------------------------------------------------------------ components
    def _install_breeze_model(self, cid: str, comp_size: int, done_bytes: int, total: int) -> None:
        dest = self.models_dir / BREEZE_MODEL_FILE
        if self._breeze_model_installed():
            return
        part = self.models_dir / f"{BREEZE_MODEL_FILE}.part"
        if part.is_file() and part.stat().st_size > comp_size:
            part.unlink(missing_ok=True)
        self._download_resumable(cid, self._urls["breeze_model"], part, comp_size, done_bytes, total)
        self._check_cancel()
        self._verify(cid, part, done_bytes, total)
        self._check_cancel()
        os.replace(part, dest)
        logger.info("Breeze model installed to %s", dest)

    def _install_breeze_f16(self, cid: str, comp_size: int, done_bytes: int, total: int) -> None:
        dest = self.models_dir / BREEZE_F16_FILE
        if self._breeze_f16_installed():
            return
        part = self.models_dir / f"{BREEZE_F16_FILE}.part"
        if part.is_file() and part.stat().st_size > comp_size:
            part.unlink(missing_ok=True)
        self._download_resumable(cid, self._urls["breeze_model_f16"], part, comp_size, done_bytes, total)
        self._check_cancel()
        self._verify(cid, part, done_bytes, total)
        self._check_cancel()
        os.replace(part, dest)
        logger.info("Breeze F16 model installed to %s", dest)

    def _install_breeze_runtime(self, cid: str, comp_size: int, done_bytes: int, total: int) -> None:
        if self._breeze_runtime_installed():
            return
        downloads = self.breeze_dir / ".downloads"
        archive = downloads / "breeze-runtime-v0.1.7.zip"
        part = downloads / "breeze-runtime-v0.1.7.zip.part"
        if not (archive.is_file() and archive.stat().st_size == comp_size):
            self._download_resumable(cid, self._urls["breeze_runtime"], part, max(comp_size, 0), done_bytes, total)
            self._check_cancel()
            self._verify(cid, part, done_bytes, total)
            self._check_cancel()
            if archive.exists():
                archive.unlink(missing_ok=True)
            os.replace(part, archive)
        else:
            logger.info("Reusing verified Breeze runtime archive %s", archive)
        self._set_progress(
            current_id=cid,
            phase="extracting",
            overall_downloaded=done_bytes + comp_size,
            overall_total=total,
            file_downloaded=comp_size,
            message="正在解压 Breeze TTS 2 运行库…",
        )
        try:
            with zipfile.ZipFile(archive) as zf:
                wanted: dict[str, zipfile.ZipInfo] = {}
                for info in zf.infolist():
                    name = info.filename.rsplit("/", 1)[-1]
                    if name in BREEZE_RUNTIME_FILES and not info.is_dir():
                        wanted[name] = info
                missing = [name for name in BREEZE_RUNTIME_FILES if name not in wanted]
                if missing:
                    raise ModelDownloadError(f"Breeze 运行库压缩包缺少文件：{', '.join(missing)}")
                for name, info in wanted.items():
                    self._check_cancel()
                    target = self.breeze_dir / name
                    tmp_target = self.breeze_dir / f"{name}.tmp"
                    with zf.open(info) as src, open(tmp_target, "wb") as out:
                        shutil.copyfileobj(src, out, length=1024 * 1024)
                    os.replace(tmp_target, target)
        except zipfile.BadZipFile as exc:
            _safe_remove(archive)
            raise ModelDownloadError("Breeze 运行库压缩包损坏，请重新下载") from exc
        _safe_remove(archive)
        try:
            downloads.rmdir()
        except OSError:
            pass
        logger.info("Breeze runtime installed to %s", self.breeze_dir)

    def _install_sensevoice(self, cid: str, comp_size: int, done_bytes: int, total: int) -> None:
        if self._sensevoice_installed():
            return
        downloads = self.models_dir / ".downloads"
        archive = downloads / "sensevoice-int8.tar.bz2"
        part = downloads / "sensevoice-int8.tar.bz2.part"
        if not (archive.is_file() and archive.stat().st_size == comp_size):
            self._download_resumable(cid, self._urls["sensevoice"], part, max(comp_size, 0), done_bytes, total)
            self._check_cancel()
            self._verify(cid, part, done_bytes, total)
            self._check_cancel()
            if archive.exists():
                archive.unlink(missing_ok=True)
            os.replace(part, archive)
        else:
            logger.info("Reusing verified SenseVoice archive %s", archive)
        self._set_progress(
            current_id=cid,
            phase="extracting",
            overall_downloaded=done_bytes + comp_size,
            overall_total=total,
            file_downloaded=comp_size,
            message="正在解压 SenseVoice 语音识别模型…",
        )
        dest_dir = self.models_dir / ASYNC_DIR_NAME
        dest_dir.mkdir(parents=True, exist_ok=True)
        found: dict[str, tarfile.TarInfo] = {}
        try:
            with tarfile.open(archive, "r:bz2") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    base = member.name.rsplit("/", 1)[-1]
                    if base in SENSEVOICE_FILES:
                        found[base] = member
                required = ("model.int8.onnx", "tokens.txt")
                missing = [name for name in required if name not in found]
                if missing:
                    raise ModelDownloadError(f"SenseVoice 压缩包缺少文件：{', '.join(missing)}")
                for name, member in found.items():
                    self._check_cancel()
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    target = dest_dir / name
                    tmp_target = dest_dir / f"{name}.tmp"
                    with src, open(tmp_target, "wb") as out:
                        shutil.copyfileobj(src, out, length=1024 * 1024)
                    os.replace(tmp_target, target)
        except tarfile.TarError as exc:
            _safe_remove(archive)
            raise ModelDownloadError("SenseVoice 压缩包损坏，请重新下载") from exc
        _safe_remove(archive)
        try:
            downloads.rmdir()
        except OSError:
            pass
        logger.info("SenseVoice model installed to %s", dest_dir)
