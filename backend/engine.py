"""Local speech engine: SenseVoice (ASR) via sherpa-onnx + Breeze TTS 2 via breeze-server.

Breeze TTS 2 runs in a community C++/GGUF server (HoppouAI/Breeze-TTS-2.cpp) that is
bundled with the app.  The backend starts `breeze-server.exe` as a child process on a
loopback port and streams headerless 24 kHz PCM from `POST /v1/audio/speech`.

Important Windows detail: native engines cannot reliably open model or runtime files
whose path contains non-ASCII characters (for example a Chinese desktop folder).  All
model/runtime files are therefore reached through an ASCII-only directory junction.
"""

from __future__ import annotations

import atexit
import hashlib
import io
import logging
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Iterator

import httpx
import numpy as np

from config import VOICE_BY_ID
from text_utils import clean_transcript, limit_text, split_sentences

logger = logging.getLogger("voicechat.engine")

ASR_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
BREEZE_SERVER_NAME = "breeze-server.exe"
BREEZE_MODEL_NAME = "breeze-tts-2-q8_0.gguf"
BREEZE_F16_MODEL_NAME = "breeze-tts-2-f16.gguf"
BREEZE_MODEL_FILES = {"q8_0": BREEZE_MODEL_NAME, "f16": BREEZE_F16_MODEL_NAME}
BREEZE_CFG_SCALE = 3.0
BREEZE_SEED = 42
BREEZE_SPLIT_CHARS = 300
BREEZE_SPLIT_CHARS_MIN = 80
BREEZE_SPLIT_CHARS_MAX = 600
BREEZE_SAMPLE_RATE = 24000
BREEZE_READY_TIMEOUT = 180.0
TTS_TEXT_LIMIT = 2400


def normalize_tts_split_chars(value: int | float | str | None, default: int = BREEZE_SPLIT_CHARS) -> int:
    """Clamp the per-request Breeze split length (number of characters per pass)."""
    if value is None or value == "":
        return default
    try:
        chars = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(BREEZE_SPLIT_CHARS_MIN, min(BREEZE_SPLIT_CHARS_MAX, chars))


def _detect_nvidia_vram_mb() -> int | None:
    """Best-effort total VRAM of the largest NVIDIA GPU (used to pick te-cpu mode)."""
    try:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            timeout=3,
            creationflags=flags,
            stderr=subprocess.DEVNULL,
        )
        values = [int(line.strip()) for line in out.decode("utf-8", errors="ignore").splitlines() if line.strip().isdigit()]
        return max(values) if values else None
    except Exception:
        return None

# Lite installer: the app ships without local speech models so it stays small.
# Components can be downloaded later (one click in Settings -> Voice), and local
# engines report `unavailable` with an actionable message until then.
LITE_ASR_MISSING_MSG = "未下载本地 SenseVoice 模型：可在「设置 → 语音 → 本地模型」一键下载，或改用 API 语音识别"
LITE_TTS_MISSING_MSG = "未下载本地 Breeze TTS 2 模型：可在「设置 → 语音 → 本地模型」一键下载，或继续使用 Windows 系统语音 / API 语音合成"

# A voice-design model drifts in timbre from request to request, especially when a
# streamed reply is split into several TTS requests.  Each distinct base voice
# instruction is therefore rendered once into a saved Breeze voice (an "anchor")
# and every later request reuses that saved voice id; only the delivery style is
# passed as an instruction.  Presets ship with pre-baked anchors.
ANCHOR_TEXT = "你好，我是你的语音助手。今天想聊点什么呢？我们慢慢聊吧。"
ANCHOR_VOICE_PREFIX = "vc_"
ANCHOR_DESCRIPTION = "VoiceChat 固定音色锚点"
LANGUAGE_MAP = {"auto": "", "zh": "zh", "en": "en", "ja": "ja", "ko": "ko", "yue": "yue"}


def normalize_voice_instruction(text: str) -> str:
    """Collapse whitespace so logically identical descriptions share one anchor."""
    return " ".join(str(text or "").split())[:600]


def anchor_voice_id(base_instruction: str) -> str:
    """Deterministic saved-voice id for a base voice instruction."""
    normalized = normalize_voice_instruction(base_instruction)
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]
    return f"{ANCHOR_VOICE_PREFIX}{digest}"


class EngineError(RuntimeError):
    """User-facing speech engine failure."""


def _is_ascii(path: Path) -> bool:
    return str(path).isascii()


def _prepare_ascii_base() -> Path:
    """Pick an ASCII-only, writable directory for model/runtime junctions."""
    candidates: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "VoiceChat" / "engine")
    public = os.environ.get("PUBLIC")
    if public:
        candidates.append(Path(public) / "VoiceChat" / "engine")
    program_data = os.environ.get("ProgramData")
    if program_data:
        candidates.append(Path(program_data) / "VoiceChat" / "engine")
    candidates.append(Path(tempfile.gettempdir()) / "VoiceChat" / "engine")
    for cand in candidates:
        if not _is_ascii(cand):
            continue
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write_test"
            probe.write_text("ok", encoding="ascii")
            probe.unlink(missing_ok=True)
            return cand
        except OSError:
            continue
    raise EngineError("无法创建仅含英文路径的本地模型缓存目录")


def _ascii_mirror(src: Path, prefix: str) -> Path:
    """Return an ASCII-only path that exposes `src` (junction, or copy as fallback)."""
    src = Path(src).resolve()
    if _is_ascii(src):
        return src

    base = _prepare_ascii_base()
    digest = hashlib.sha1(str(src).encode("utf-8")).hexdigest()[:10]
    link = base / f"{prefix}-{digest}"

    # Reuse an existing healthy junction.
    try:
        if link.exists() and any(link.iterdir()):
            return link
    except OSError:
        pass

    # A stale junction/symlink is removed with rmdir (never rmtree on a link!).
    if os.path.lexists(link):
        try:
            os.rmdir(link)
        except OSError:
            try:
                link.unlink()
            except OSError:
                pass

    if os.name == "nt" and not os.path.lexists(link):
        try:
            import _winapi

            _winapi.CreateJunction(str(src), str(link))
            if link.exists():
                logger.info("ASCII %s junction created: %s -> %s", prefix, link, src)
                return link
        except Exception as exc:  # pragma: no cover - fallback is OS specific
            logger.warning("Could not create %s junction (%s); copying instead", prefix, exc)

    # Last-resort fallback: copy files into the ASCII cache directory.
    copy_dir = base / f"{prefix}-copy-{digest}"
    marker = copy_dir / ".copy_source"
    marker_value = hashlib.sha1(str(src).encode("utf-8")).hexdigest()
    need_copy = True
    try:
        if marker.exists() and marker.read_text(encoding="utf-8") == marker_value:
            need_copy = False
    except OSError:
        pass
    if need_copy:
        logger.info("Copying %s into ASCII cache %s", prefix, copy_dir)
        shutil.copytree(src, copy_dir, dirs_exist_ok=True)
        marker.write_text(marker_value, encoding="utf-8")
    return copy_dir


def ensure_ascii_models_dir(models_dir: Path) -> Path:
    """Return a path to the models directory that contains only ASCII chars."""
    src = Path(models_dir).resolve()
    if not src.exists():
        raise EngineError(f"找不到本地语音模型目录：{src}")
    return _ascii_mirror(src, "models")


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def encode_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    """Encode float32 mono samples into a 16-bit PCM WAV byte string."""
    x = np.asarray(samples, dtype=np.float32)
    if x.ndim > 1:
        x = x.reshape(-1)
    pcm = np.clip(x, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def encode_pcm16_wav(pcm: bytes, sample_rate: int) -> bytes:
    """Wrap headerless s16le mono PCM bytes into a WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm)
    return buf.getvalue()


def decode_wav_bytes(data: bytes) -> tuple[int, np.ndarray]:
    """Decode 8/16/24/32-bit PCM WAV bytes to (sample_rate, float32 mono)."""
    if not data:
        raise EngineError("录音数据为空")
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            ch = wf.getnchannels()
            width = wf.getsampwidth()
            sr = wf.getframerate()
            frames = wf.getnframes()
            raw = wf.readframes(frames)
    except Exception as exc:
        raise EngineError("无法解析录音文件，请重新录制") from exc
    if sr < 8000 or sr > 192000:
        raise EngineError("不支持的录音采样率")
    if ch < 1 or ch > 2:
        raise EngineError("不支持的录音声道数")
    if width == 2:
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        x = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        vals = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        vals = np.where(vals & 0x800000, vals | ~0xFFFFFF, vals)
        x = vals.astype(np.float32) / 8388608.0
    else:
        raise EngineError("不支持的录音位深")
    if ch == 2:
        x = x.reshape(-1, 2).mean(axis=1)
    if x.size == 0:
        raise EngineError("录音内容为空")
    duration = x.size / float(sr)
    if duration > 180.0:
        raise EngineError("录音过长，请控制在 3 分钟以内")
    return sr, x.astype(np.float32)


class SpeechEngine:
    def __init__(
        self,
        models_dir: Path,
        breeze_dir: Path | None = None,
        asr_threads: int = 4,
        tts_threads: int = 4,
        tts_cpu: bool = False,
        models_optional: bool = False,
    ):
        self.models_optional = bool(models_optional)
        self.raw_models_dir = Path(models_dir)
        self.raw_breeze_dir = Path(breeze_dir) if breeze_dir else Path(__file__).resolve().parent / "breeze"
        self.lite = False
        self.tts_quality = "q8_0"
        self.asr_dir: Path | None = None
        self.tts_model_path: Path | None = None
        self.breeze_server_path: Path | None = None
        self.asr_available = False
        self.tts_available = False
        self._local_missing: dict[str, str] = {}
        if self.models_optional:
            # A lite install has no bundled assets: create empty target folders so
            # the ASCII junction exists and downloads can land there later.
            try:
                self.raw_models_dir.mkdir(parents=True, exist_ok=True)
                self.raw_breeze_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                logger.warning("Could not create local model dirs: %s", exc)
            self.models_dir = ensure_ascii_models_dir(self.raw_models_dir)
            self._refresh_local_paths(raise_on_error=False)
        else:
            self.models_dir = ensure_ascii_models_dir(self.raw_models_dir)
            self.asr_dir = self._locate_asr_dir()
            self.tts_model_path = self._locate_tts_model()
            self.breeze_server_path = self._locate_breeze_server()
            self.asr_available = True
            self.tts_available = True
        self.breeze_voices_dir = _prepare_ascii_base() / "breeze-voices"
        self.breeze_voices_dir.mkdir(parents=True, exist_ok=True)
        self.asr_threads = max(1, int(asr_threads))
        self.tts_threads = max(1, int(tts_threads))
        self.tts_cpu = bool(tts_cpu) or os.environ.get("VOICECHAT_BREEZE_CPU") == "1"

        self.asr_state = "loading" if self.asr_available else "unavailable"
        self.tts_state = "loading" if self.tts_available else "unavailable"
        self.errors: dict[str, str] = {}
        if not self.asr_available:
            self.errors["asr"] = self._local_missing.get("asr") or LITE_ASR_MISSING_MSG
        if not self.tts_available:
            self.errors["tts"] = self._local_missing.get("tts") or LITE_TTS_MISSING_MSG
        self._asr_event = threading.Event()
        self._tts_event = threading.Event()
        if not self.asr_available:
            self._asr_event.set()
        if not self.tts_available:
            self._tts_event.set()
        self._asr_lock = threading.Lock()
        self._tts_lock = threading.Lock()
        self._proc_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._recognizer = None
        self._recognizer_lang: str | None = None
        self._breeze_proc: subprocess.Popen | None = None
        self._breeze_url: str | None = None
        self._known_anchors: set[str] = set()
        self._closed = False
        self._started = False
        self._start_lock = threading.Lock()
        self._asr_loading = False
        self._tts_loading = False
        self._asr_gen = 0
        self._tts_gen = 0
        self._tts_enabled = True
        atexit.register(self.close)

    # ------------------------------------------------------------ locating
    def _locate_asr_dir(self) -> Path:
        preferred = self.models_dir / ASR_DIR_NAME
        if preferred.is_dir():
            return preferred
        for cand in sorted(self.models_dir.glob("*sense-voice*")):
            if cand.is_dir() and (cand / "tokens.txt").exists():
                return cand
        raise EngineError("未找到 SenseVoice 语音识别模型，请确认 models 目录完整")

    def _locate_tts_model(self) -> Path:
        # Preferred quality (f16) first when requested; otherwise Q8_0 is the
        # safe default and F16 is only used when Q8_0 is absent.
        candidates: list[Path] = []
        if self.tts_quality == "f16":
            candidates.append(self.models_dir / BREEZE_F16_MODEL_NAME)
        candidates.append(self.models_dir / BREEZE_MODEL_NAME)
        if self.tts_quality != "f16":
            candidates.append(self.models_dir / BREEZE_F16_MODEL_NAME)
        for cand in candidates:
            if cand.is_file():
                return cand
        for cand in sorted(self.models_dir.glob("breeze-tts-2-*.gguf")):
            if cand.is_file():
                return cand
        raise EngineError(
            "未找到 Breeze TTS 2 语音合成模型（breeze-tts-2-q8_0.gguf 或 breeze-tts-2-f16.gguf），请确认 models 目录完整"
        )

    def _locate_breeze_server(self) -> Path:
        raw = self.raw_breeze_dir
        if not raw.is_dir():
            raise EngineError(f"未找到 Breeze TTS 2 本地运行时目录：{raw}")
        runtime_dir = _ascii_mirror(raw, "breeze")
        server = runtime_dir / BREEZE_SERVER_NAME
        dll = runtime_dir / "libbreeze.dll"
        for required in (server, dll):
            if not required.is_file():
                raise EngineError(f"Breeze TTS 2 本地运行时文件不完整：缺少 {required.name}")
        return server

    def _refresh_local_paths(self, raise_on_error: bool = True) -> bool:
        """(Re)locate optional local model assets. Returns True when both ASR and TTS are present."""
        missing: dict[str, str] = {}
        asr_dir: Path | None = None
        tts_model: Path | None = None
        breeze_server: Path | None = None
        try:
            asr_dir = self._locate_asr_dir()
        except EngineError as exc:
            if raise_on_error:
                raise
            missing["asr"] = LITE_ASR_MISSING_MSG
            logger.debug("Local ASR assets missing: %s", exc)
        try:
            tts_model = self._locate_tts_model()
        except EngineError as exc:
            if raise_on_error:
                raise
            missing["tts"] = LITE_TTS_MISSING_MSG
            logger.debug("Breeze model missing: %s", exc)
        try:
            breeze_server = self._locate_breeze_server()
        except EngineError as exc:
            if raise_on_error:
                raise
            missing["tts"] = LITE_TTS_MISSING_MSG
            logger.debug("Breeze runtime missing: %s", exc)
        self.asr_dir = asr_dir
        self.tts_model_path = tts_model
        self.breeze_server_path = breeze_server
        self.asr_available = asr_dir is not None
        self.tts_available = tts_model is not None and breeze_server is not None
        self._local_missing = missing
        self.lite = not (self.asr_available and self.tts_available)
        return not self.lite

    def local_models_status(self) -> dict:
        return {
            "asr": self.asr_available,
            "tts": self.tts_available,
            "all": self.asr_available and self.tts_available,
            "optional": self.models_optional,
        }

    def reload_local_models(self) -> dict:
        """Re-scan model folders after a download; marks new components ready to load."""
        with self._start_lock:
            if self._closed or not self.models_optional:
                return self.local_models_status()
            prev_asr = self.asr_available
            prev_tts = self.tts_available
            self._refresh_local_paths(raise_on_error=False)
            if self.asr_available and not prev_asr:
                self.asr_state = "loading"
                self.errors.pop("asr", None)
                self._asr_event = threading.Event()
            elif not self.asr_available:
                self.asr_state = "unavailable"
                self.errors["asr"] = self._local_missing.get("asr") or LITE_ASR_MISSING_MSG
                self._asr_event.set()
            if self.tts_available and not prev_tts:
                self.tts_state = "loading"
                self.errors.pop("tts", None)
                self._tts_event = threading.Event()
            elif not self.tts_available:
                self.tts_state = "unavailable"
                self.errors["tts"] = self._local_missing.get("tts") or LITE_TTS_MISSING_MSG
                self._tts_event.set()
            return self.local_models_status()

    # ------------------------------------------------------------ lifecycle
    def _sync_preset_voices(self) -> None:
        """Copy bundled preset voice anchors into the Breeze voices directory."""
        src_dir = self.raw_breeze_dir / "preset-voices"
        if not src_dir.is_dir():
            return
        copied = 0
        try:
            for src in sorted(src_dir.glob("*.breeze")):
                if not src.is_file():
                    continue
                dst = self.breeze_voices_dir / src.name
                try:
                    if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
                        shutil.copy2(src, dst)
                        copied += 1
                except OSError as exc:
                    logger.warning("Could not install preset voice %s: %s", src.name, exc)
        except OSError as exc:
            logger.warning("Could not read bundled preset voices: %s", exc)
        if copied:
            logger.info("Installed %d bundled preset voice anchors", copied)

    def start_loading(self, asr: bool = True, tts: bool = True) -> None:
        """Start loading the requested local engines (both by default)."""
        self.configure_local(asr_local=asr, tts_local=tts)

    def configure_local(self, asr_local: bool = True, tts_local: bool = True) -> None:
        """Enable or release local engines according to the active speech modes.

        Lightweight / API modes must not start the multi-GB Breeze server or
        load SenseVoice, so startup only loads the engines actually in use.
        Switching modes at runtime lazily starts the local engine again (or
        terminates Breeze to free memory when switching away).
        """
        with self._start_lock:
            if self._closed:
                return
            self._started = True
            if asr_local:
                if not self.asr_available:
                    self._asr_gen += 1
                    self._asr_loading = False
                    with self._asr_lock:
                        self._recognizer = None
                        self._recognizer_lang = None
                    self.asr_state = "unavailable"
                    self.errors["asr"] = self._local_missing.get("asr") or LITE_ASR_MISSING_MSG
                    self._asr_event = threading.Event()
                    self._asr_event.set()
                elif self.asr_state != "ready" or self._recognizer is None:
                    if not self._asr_loading:
                        self._begin_asr_load_locked()
            else:
                self._asr_gen += 1
                self._asr_loading = False
                with self._asr_lock:
                    self._recognizer = None
                    self._recognizer_lang = None
                self.asr_state = "loading"
                self.errors.pop("asr", None)
                self._asr_event = threading.Event()
                self._asr_event.set()

            if tts_local:
                if not self.tts_available:
                    self._tts_gen += 1
                    self._tts_enabled = False
                    self._tts_loading = False
                    self.tts_state = "unavailable"
                    self.errors["tts"] = self._local_missing.get("tts") or LITE_TTS_MISSING_MSG
                    self._tts_event = threading.Event()
                    self._tts_event.set()
                elif self.tts_state != "ready" and not self._tts_loading:
                    self._begin_tts_load_locked()
            else:
                self._tts_gen += 1
                self._tts_enabled = False
                self._tts_loading = False
                self.tts_state = "loading"
                self.errors.pop("tts", None)
                self._tts_event = threading.Event()
                self._tts_event.set()
                self._breeze_url = None
                with self._proc_lock:
                    proc, self._breeze_proc = self._breeze_proc, None
                self._terminate_proc(proc)

    def set_tts_quality(self, quality: str) -> None:
        """Select Breeze weights (q8_0 / f16) and hot-restart the server if running.

        Called before configure_local() at startup (path swap only), and again
        when the user switches quality or finishes downloading F16.
        """
        quality = str(quality or "q8_0").strip().lower()
        if quality not in BREEZE_MODEL_FILES:
            quality = "q8_0"
        with self._start_lock:
            if self._closed or quality == self.tts_quality:
                return
            if quality == "f16" and not (self.models_dir / BREEZE_F16_MODEL_NAME).is_file():
                raise EngineError("F16 参考级模型尚未下载，请先在「本地模型」中下载")
            prev_path = self.tts_model_path
            self.tts_quality = quality
            self._refresh_local_paths(raise_on_error=False)
            if self.tts_model_path == prev_path:
                return
            if not self.tts_available:
                self.tts_state = "unavailable"
                self.errors["tts"] = self._local_missing.get("tts") or LITE_TTS_MISSING_MSG
                self._tts_event = threading.Event()
                self._tts_event.set()
                return
            active = self._breeze_proc is not None or self._tts_loading or self.tts_state == "ready"
            if not active:
                return
            self._tts_gen += 1
            self._tts_loading = False
            self._breeze_url = None
            with self._proc_lock:
                proc, self._breeze_proc = self._breeze_proc, None
            self._terminate_proc(proc)
            self.tts_state = "loading"
            self.errors.pop("tts", None)
            self._tts_event = threading.Event()
            logger.info("Switching Breeze TTS 2 weights to %s (%s)", quality, self.tts_model_path)
            self._begin_tts_load_locked()

    def _begin_asr_load_locked(self) -> None:
        self._asr_gen += 1
        gen = self._asr_gen
        self._asr_loading = True
        self.asr_state = "loading"
        self.errors.pop("asr", None)
        self._asr_event = threading.Event()
        threading.Thread(target=self._load_asr, args=(gen,), name=f"load-asr-{gen}", daemon=True).start()

    def _begin_tts_load_locked(self) -> None:
        self._tts_gen += 1
        gen = self._tts_gen
        self._tts_enabled = True
        self._tts_loading = True
        self.tts_state = "loading"
        self.errors.pop("tts", None)
        self._breeze_url = None
        self._tts_event = threading.Event()
        threading.Thread(target=self._load_tts, args=(gen,), name=f"load-tts-{gen}", daemon=True).start()

    def _asr_stale(self, gen: int) -> bool:
        return self._closed or gen != self._asr_gen

    def _tts_stale(self, gen: int) -> bool:
        return self._closed or gen != self._tts_gen or not self._tts_enabled

    def _load_asr(self, gen: int) -> None:
        try:
            t0 = time.time()
            rec = self._build_recognizer("")
            if self._asr_stale(gen):
                return
            with self._asr_lock:
                if self._asr_stale(gen):
                    return
                self._recognizer = rec
                self._recognizer_lang = ""
            self.asr_state = "ready"
            logger.info("SenseVoice ASR ready in %.2fs (threads=%s)", time.time() - t0, self.asr_threads)
        except Exception as exc:  # pragma: no cover - depends on local files
            if not self._asr_stale(gen):
                self.asr_state = "error"
                self.errors["asr"] = str(exc)
                logger.exception("Failed to load ASR model")
        finally:
            if gen == self._asr_gen:
                self._asr_loading = False
                self._asr_event.set()

    def _build_recognizer(self, lang_code: str):
        import sherpa_onnx

        d = self.asr_dir
        if d is None:
            raise EngineError(self._local_missing.get("asr") or LITE_ASR_MISSING_MSG)
        model = d / "model.int8.onnx"
        if not model.exists():
            model = d / "model.onnx"
        tokens = d / "tokens.txt"
        if not model.exists() or not tokens.exists():
            raise EngineError(f"SenseVoice 模型文件不完整：{d}")
        return sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model),
            tokens=str(tokens),
            num_threads=self.asr_threads,
            use_itn=True,
            language=lang_code,
            provider="cpu",
            debug=False,
        )

    def _load_tts(self, gen: int) -> None:
        proc: subprocess.Popen | None = None
        try:
            t0 = time.time()
            if self._tts_stale(gen) or self._closed:
                return
            if self.breeze_server_path is None or self.tts_model_path is None:
                raise EngineError(self._local_missing.get("tts") or LITE_TTS_MISSING_MSG)
            self._sync_preset_voices()
            port = _find_free_port()
            cmd = [
                str(self.breeze_server_path),
                str(self.tts_model_path),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--ws-port",
                "-1",
                "--voices-dir",
                str(self.breeze_voices_dir),
                "--split-chars",
                str(BREEZE_SPLIT_CHARS),
                "--verbose",
            ]
            if self.tts_cpu:
                cmd.append("--cpu")
            te_cpu = False
            if not self.tts_cpu and self.tts_model_path.name == BREEZE_F16_MODEL_NAME:
                env_te = os.environ.get("VOICECHAT_BREEZE_TE_CPU", "").strip()
                if env_te == "1":
                    te_cpu = True
                elif env_te != "0":
                    vram_mb = _detect_nvidia_vram_mb()
                    # F16 weights use ~6.5 GB VRAM; on 8/10 GB cards keep ~1 GB
                    # headroom by running the text encoder on CPU (+~0.7s/chunk).
                    te_cpu = vram_mb is not None and vram_mb <= 10240
            if te_cpu:
                cmd.append("--te-cpu")
            logger.info(
                "Starting Breeze TTS 2 server on 127.0.0.1:%s (model=%s, cpu=%s, te_cpu=%s)",
                port,
                self.tts_model_path,
                self.tts_cpu,
                te_cpu,
            )
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.breeze_server_path.parent),
                stdin=subprocess.DEVNULL,
                stdout=None,
                stderr=None,
                creationflags=creationflags,
            )
            with self._proc_lock:
                if self._tts_stale(gen):
                    self._terminate_proc(proc)
                    return
                self._breeze_proc = proc

            health: dict | None = None
            deadline = time.time() + BREEZE_READY_TIMEOUT
            base_url = f"http://127.0.0.1:{port}"
            with httpx.Client(timeout=1.5) as client:
                while time.time() < deadline:
                    if self._tts_stale(gen):
                        self._terminate_proc(proc)
                        return
                    code = proc.poll()
                    if code is not None:
                        raise EngineError(f"Breeze TTS 2 引擎进程启动失败（退出码 {code}），请查看日志了解详情")
                    try:
                        response = client.get(f"{base_url}/health")
                        if response.status_code == 200:
                            health = response.json()
                            break
                    except Exception:
                        pass
                    time.sleep(0.25)
            if health is None:
                self._terminate_proc(proc)
                raise EngineError("Breeze TTS 2 引擎启动超时（首次启动需编译显卡着色器，可能需要约 1 分钟），请重启应用重试")
            if self._tts_stale(gen):
                self._terminate_proc(proc)
                return
            with self._state_lock:
                if self._tts_stale(gen):
                    self._terminate_proc(proc)
                    return
                self._breeze_url = base_url
                self.tts_state = "ready"
                try:
                    self._known_anchors = {
                        p.stem for p in self.breeze_voices_dir.glob("*.breeze") if p.is_file()
                    }
                except OSError:
                    self._known_anchors = set()
            logger.info(
                "Breeze TTS 2 ready in %.2fs (sample_rate=%s, health=%s)",
                time.time() - t0,
                health.get("sample_rate", BREEZE_SAMPLE_RATE),
                health,
            )
            threading.Thread(target=self._watch_breeze, args=(proc, gen), name="breeze-watch", daemon=True).start()
        except Exception as exc:  # pragma: no cover - depends on local files/hardware
            message = str(exc) if isinstance(exc, EngineError) else f"Breeze TTS 2 引擎启动失败：{exc}"
            if not self._tts_stale(gen):
                self.tts_state = "error"
                self.errors["tts"] = message
            if isinstance(exc, EngineError):
                logger.error("Failed to load Breeze TTS 2: %s", message)
            else:
                logger.exception("Failed to load Breeze TTS 2")
        finally:
            if gen == self._tts_gen:
                self._tts_loading = False
                self._tts_event.set()

    def _watch_breeze(self, proc: subprocess.Popen, gen: int = 0) -> None:
        try:
            code = proc.wait()
        except Exception:
            return
        if self._tts_stale(gen):
            return
        with self._state_lock:
            if self._tts_stale(gen):
                return
            if self.tts_state == "ready":
                self.tts_state = "error"
                self.errors["tts"] = f"Breeze TTS 2 引擎进程意外退出（退出码 {code}），请重启应用"
                logger.error("Breeze TTS 2 server exited unexpectedly (code=%s)", code)

    @staticmethod
    def _terminate_proc(proc: subprocess.Popen | None) -> None:
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def close(self) -> None:
        with self._proc_lock:
            self._closed = True
            self._tts_enabled = False
            self._tts_gen += 1
            self._asr_gen += 1
            proc, self._breeze_proc = self._breeze_proc, None
        self._terminate_proc(proc)

    def wait_asr(self, timeout: float = 90.0) -> None:
        if self.asr_state == "unavailable" and not self._asr_loading:
            raise EngineError(self.errors.get("asr") or LITE_ASR_MISSING_MSG)
        if not self._asr_event.wait(timeout):
            raise EngineError("本地语音识别引擎仍在启动，请稍后再试")
        if self.asr_state != "ready":
            raise EngineError(f"本地语音识别引擎启动失败：{self.errors.get('asr', '未知错误')}")

    def wait_tts(self, timeout: float = BREEZE_READY_TIMEOUT) -> None:
        if self.tts_state == "unavailable" and not self._tts_loading:
            raise EngineError(self.errors.get("tts") or LITE_TTS_MISSING_MSG)
        if not self._tts_event.wait(timeout):
            raise EngineError("本地语音合成引擎仍在启动，请稍后再试")
        if self.tts_state != "ready":
            raise EngineError(f"本地语音合成引擎启动失败：{self.errors.get('tts', '未知错误')}")

    def status(self) -> dict:
        return {
            "asr": self.asr_state,
            "tts": self.tts_state,
            "ready": self.asr_state == "ready" and self.tts_state == "ready",
            "errors": dict(self.errors),
            "tts_quality": self.tts_quality,
            "tts_model": self.tts_model_path.name if self.tts_model_path is not None else None,
        }

    # ------------------------------------------------------------------ ASR
    def transcribe(self, wav_bytes: bytes, language: str = "auto") -> str:
        self.wait_asr()
        sr, samples = decode_wav_bytes(wav_bytes)
        lang_code = LANGUAGE_MAP.get(language, "")
        with self._asr_lock:
            if self._recognizer is None or self._recognizer_lang != lang_code:
                logger.info("Loading SenseVoice recognizer (language=%r)", lang_code or "auto")
                self._recognizer = self._build_recognizer(lang_code)
                self._recognizer_lang = lang_code
            stream = self._recognizer.create_stream()
            stream.accept_waveform(sr, samples)
            self._recognizer.decode_stream(stream)
            text = stream.result.text or ""
        return clean_transcript(text)

    # ------------------------------------------------------------------ TTS
    def _resolve_voice_parts(
        self,
        voice_id: str,
        instruction: str | None = None,
        custom_instruction: str | None = None,
        style: str | None = None,
    ) -> tuple[str, str]:
        """Return (base voice instruction, delivery style instruction).

        The server usually passes a combined instruction plus the style prompt;
        strip the trailing style prompt so the base instruction alone identifies
        the saved voice anchor.
        """
        base = instruction.strip() if isinstance(instruction, str) else ""
        if not base:
            base = custom_instruction.strip() if isinstance(custom_instruction, str) else ""
        if not base:
            voice = VOICE_BY_ID.get(str(voice_id)) or VOICE_BY_ID["zf_008"]
            base = str(voice["instruction"])
        direction = " ".join(style.split()) if isinstance(style, str) else ""
        if direction and base.endswith(direction):
            stripped = base[: -len(direction)].strip()
            if stripped:
                base = stripped
        return normalize_voice_instruction(base), direction[:600]

    def _acquire_tts_slot(self, cancel_event: threading.Event | None, timeout: float = 180.0) -> bool:
        deadline = time.time() + timeout
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return False
            if self._tts_lock.acquire(timeout=0.1):
                return True
            if time.time() > deadline:
                raise EngineError("语音合成引擎正忙，请稍后再试")

    def _stream_breeze(
        self,
        base_url: str,
        form: dict[str, str],
        cancel_event: threading.Event | None = None,
    ) -> Iterator[tuple[bytes, int]]:
        timeout = httpx.Timeout(connect=10.0, read=180.0, write=60.0, pool=10.0)
        try:
            with httpx.Client(timeout=timeout) as client:
                with client.stream("POST", f"{base_url}/v1/audio/speech", data=form) as resp:
                    if resp.status_code != 200:
                        body = b""
                        try:
                            body = resp.read()[:400]
                        except Exception:
                            pass
                        detail = body.decode("utf-8", errors="replace").strip()
                        if resp.status_code == 409:
                            raise EngineError("语音合成引擎正忙，请稍后再试")
                        suffix = f"：{detail}" if detail else ""
                        raise EngineError(f"Breeze TTS 2 语音合成失败（HTTP {resp.status_code}）{suffix}")
                    try:
                        sample_rate = int(resp.headers.get("x-sample-rate") or BREEZE_SAMPLE_RATE)
                    except (TypeError, ValueError):
                        sample_rate = BREEZE_SAMPLE_RATE
                    odd = b""
                    for raw in resp.iter_raw():
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        if not raw:
                            continue
                        combined = odd + raw
                        even = (len(combined) // 2) * 2
                        odd = combined[even:]
                        if even > 0:
                            yield combined[:even], sample_rate
        except httpx.HTTPError as exc:
            if cancel_event is not None and cancel_event.is_set():
                return
            raise EngineError(f"无法连接本地 Breeze TTS 2 引擎：{exc}") from exc
        except EngineError:
            raise
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                return
            raise EngineError(f"语音合成出现异常：{exc}") from exc

    def _ensure_voice_anchor(
        self,
        base_url: str,
        base_instruction: str,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """Create (once) and return the saved Breeze voice for this base instruction.

        The anchor is persisted as `<id>.breeze` under the ASCII `voices-dir`, so
        every chunk, reply, preview and call reuses the exact same timbre.
        """
        anchor_id = anchor_voice_id(base_instruction)
        if anchor_id in self._known_anchors:
            return anchor_id
        anchor_file = self.breeze_voices_dir / f"{anchor_id}.breeze"
        if anchor_file.is_file():
            self._known_anchors.add(anchor_id)
            return anchor_id

        normalized = normalize_voice_instruction(base_instruction)
        logger.info("Creating saved voice anchor %s", anchor_id)
        fields = {
            "text": ANCHOR_TEXT,
            "instruction": normalized,
            "cfg_scale": f"{BREEZE_CFG_SCALE:g}",
            "seed": str(BREEZE_SEED),
            "split_chars": str(BREEZE_SPLIT_CHARS),
        }
        parts: list[bytes] = []
        sample_rate = BREEZE_SAMPLE_RATE
        for pcm, sr in self._stream_breeze(base_url, fields, cancel_event):
            parts.append(pcm)
            sample_rate = sr
        if cancel_event is not None and cancel_event.is_set():
            raise EngineError("已取消")
        if not parts:
            raise EngineError("生成音色参考音频失败：结果为空")
        wav = encode_pcm16_wav(b"".join(parts), sample_rate)
        timeout = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                f"{base_url}/v1/voices",
                files={"ref_audio": (f"{anchor_id}.wav", wav, "audio/wav")},
                data={
                    "ref_text": ANCHOR_TEXT,
                    "name": anchor_id,
                    "description": ANCHOR_DESCRIPTION,
                },
            )
        if resp.status_code not in (200, 201):
            detail = resp.text[:300].strip()
            suffix = f"：{detail}" if detail else ""
            raise EngineError(f"保存固定音色失败（HTTP {resp.status_code}）{suffix}")
        try:
            payload = resp.json()
        except Exception:
            payload = {}
        saved_id = str(payload.get("id") or anchor_id)
        if payload.get("saved") is False:
            raise EngineError("保存固定音色失败：服务端未持久化")
        self._known_anchors.add(anchor_id)
        self._known_anchors.add(saved_id)
        logger.info(
            "Voice anchor ready: %s (%.2fs reference, %s ms encode)",
            saved_id,
            float(payload.get("seconds") or 0.0),
            payload.get("encode_ms", "?"),
        )
        return saved_id

    def ensure_reference_voice(self, voice_id: str, wav_bytes: bytes, ref_text: str) -> str:
        """Save a user-supplied reference clip as a persistent Breeze voice.

        Unlike preset anchors (synthesized from a text description), this fixes a
        real uploaded timbre.  The `.breeze` file is written into the same ASCII
        ``voices-dir`` so later replies, previews, calls and app restarts all reuse
        it.  Returns the voice id Breeze actually saved.
        """
        if not voice_id or Path(voice_id).name != voice_id:
            raise EngineError("自定义音色 ID 无效")
        anchor_file = self.breeze_voices_dir / f"{voice_id}.breeze"
        if voice_id in self._known_anchors or anchor_file.is_file():
            self._known_anchors.add(voice_id)
            return voice_id
        ref_text_s = " ".join(str(ref_text or "").split())[:500]
        if not ref_text_s:
            raise EngineError("参考音频缺少参考文本")
        if not wav_bytes:
            raise EngineError("参考音频为空")
        self.wait_tts()
        if not self._acquire_tts_slot(None):
            raise EngineError("语音合成引擎正忙，请稍后再试")
        try:
            base_url = self._breeze_url
            if not base_url:
                raise EngineError("本地语音合成引擎尚未就绪")
            if anchor_file.is_file():
                self._known_anchors.add(voice_id)
                return voice_id
            logger.info("Creating reference voice anchor %s", voice_id)
            timeout = httpx.Timeout(connect=10.0, read=180.0, write=60.0, pool=10.0)
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(
                    f"{base_url}/v1/voices",
                    files={"ref_audio": (f"{voice_id}.wav", wav_bytes, "audio/wav")},
                    data={
                        "ref_text": ref_text_s,
                        "name": voice_id,
                        "description": "VoiceChat 本地参考音频克隆音色",
                    },
                )
            if resp.status_code not in (200, 201):
                detail = ""
                try:
                    payload = resp.json()
                    if isinstance(payload, dict):
                        detail = str(payload.get("error") or payload.get("detail") or "")
                except Exception:
                    detail = resp.text[:300].strip()
                suffix = f"：{detail}" if detail else ""
                raise EngineError(f"保存参考音色失败（HTTP {resp.status_code}）{suffix}")
            try:
                payload = resp.json()
            except Exception:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            saved_id = str(payload.get("id") or voice_id)
            if payload.get("saved") is False:
                raise EngineError("保存参考音色失败：服务端未持久化")
            self._known_anchors.add(voice_id)
            self._known_anchors.add(saved_id)
            logger.info(
                "Reference voice anchor ready: %s (%.2fs reference, %s ms encode)",
                saved_id,
                float(payload.get("seconds") or 0.0),
                payload.get("encode_ms", "?"),
            )
            return saved_id
        except httpx.HTTPError as exc:
            raise EngineError(f"无法连接本地 Breeze TTS 2 引擎：{exc}") from exc
        finally:
            self._tts_lock.release()

    def delete_reference_voice(self, anchor_id: str) -> None:
        """Best-effort removal of a saved custom voice anchor from disk + Breeze."""
        anchor = str(anchor_id or "").strip()
        if not anchor or Path(anchor).name != anchor:
            return
        self._known_anchors.discard(anchor)
        anchor_file = self.breeze_voices_dir / f"{anchor}.breeze"
        try:
            anchor_file.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not delete anchor file %s: %s", anchor_file, exc)
        base_url = self._breeze_url
        if base_url:
            try:
                with httpx.Client(timeout=httpx.Timeout(connect=3.0, read=8.0, write=5.0, pool=3.0)) as client:
                    client.delete(f"{base_url}/v1/voices/{anchor}")
            except Exception:
                pass

    def _synthesize_stream(
        self,
        cleaned_text: str,
        base_instruction: str,
        direction: str,
        cancel_event: threading.Event | None = None,
        anchor_override: str | None = None,
        split_chars: int | None = None,
    ) -> Iterator[tuple[bytes, int]]:
        self.wait_tts()
        if not self._acquire_tts_slot(cancel_event):
            return
        try:
            base_url = self._breeze_url
            if not base_url:
                raise EngineError("本地语音合成引擎尚未就绪")
            if cancel_event is not None and cancel_event.is_set():
                return

            anchor_id: str | None = None
            if anchor_override:
                anchor_id = anchor_override
                if anchor_id not in self._known_anchors and not (
                    self.breeze_voices_dir / f"{anchor_id}.breeze"
                ).is_file():
                    raise EngineError("自定义音色的本地音色文件不存在，请重新添加或重新选择该音色")
                self._known_anchors.add(anchor_id)
            else:
                try:
                    anchor_id = self._ensure_voice_anchor(base_url, base_instruction, cancel_event)
                except Exception as exc:
                    if cancel_event is not None and cancel_event.is_set():
                        return
                    logger.warning("Voice anchor unavailable, falling back to voice design: %s", exc)
                    anchor_id = None
            if cancel_event is not None and cancel_event.is_set():
                return

            form: dict[str, str] = {
                "text": cleaned_text,
                "cfg_scale": f"{BREEZE_CFG_SCALE:g}",
                "seed": str(BREEZE_SEED),
                "split_chars": str(normalize_tts_split_chars(split_chars)),
            }
            if anchor_id:
                # Saved voice = fixed timbre; instruction = delivery style only.
                form["voice_id"] = anchor_id
                if direction:
                    form["instruction"] = direction
            else:
                form["instruction"] = f"{base_instruction} {direction}".strip()[:900]
            yield from self._stream_breeze(base_url, form, cancel_event)
        finally:
            self._tts_lock.release()

    def _parts_for_synthesis(
        self,
        voice_id: str,
        instruction: str | None,
        custom_instruction: str | None,
        style: str | None,
        saved_voice_id: str | None = None,
    ) -> tuple[str, str]:
        if saved_voice_id:
            # Custom reference-clone voice: its timbre comes from the saved anchor;
            # only the optional delivery style is passed through.
            direction = " ".join(style.split())[:600] if isinstance(style, str) else ""
            return "", direction
        return self._resolve_voice_parts(voice_id, instruction, custom_instruction, style)

    def stream_wav_chunks(
        self,
        text: str,
        voice_id: str = "",
        speed: float = 1.0,
        instruction: str | None = None,
        custom_instruction: str | None = None,
        cancel_event: threading.Event | None = None,
        style: str | None = None,
        saved_voice_id: str | None = None,
        split_chars: int | None = None,
    ) -> Iterator[tuple[int, bytes, float]]:
        """Stream WAV chunks for a reply while keeping one stable timbre.

        Every base voice uses a saved Breeze anchor; the server splits long text
        inside one request and conditions each piece on the first, so timbre no
        longer drifts between streamed segments or separate replies.  When
        ``saved_voice_id`` is supplied (reference-audio custom voice), the timbre
        comes directly from that persistent anchor.
        """
        cleaned = limit_text(text or "", TTS_TEXT_LIMIT)
        if not cleaned:
            raise EngineError("没有可以朗读的文本内容")
        base_instruction, direction = self._parts_for_synthesis(
            voice_id, instruction, custom_instruction, style, saved_voice_id
        )
        seq = 0
        yielded = False
        for pcm, sample_rate in self._synthesize_stream(
            cleaned,
            base_instruction,
            direction,
            cancel_event,
            anchor_override=saved_voice_id,
            split_chars=split_chars,
        ):
            yielded = True
            duration = (len(pcm) // 2) / float(sample_rate)
            yield seq, encode_pcm16_wav(pcm, sample_rate), duration
            seq += 1
        if not yielded and not (cancel_event is not None and cancel_event.is_set()):
            raise EngineError("语音合成结果为空，请稍后重试")

    def prepare_chunks(self, text: str) -> list[str]:
        return split_sentences(limit_text(text, TTS_TEXT_LIMIT))

    def synthesize_wav(
        self,
        text: str,
        voice_id: str = "",
        speed: float = 1.0,
        instruction: str | None = None,
        custom_instruction: str | None = None,
        style: str | None = None,
        saved_voice_id: str | None = None,
        split_chars: int | None = None,
    ) -> bytes:
        cleaned = limit_text(text or "", TTS_TEXT_LIMIT)
        if not cleaned:
            raise EngineError("没有可以朗读的文本内容")
        base_instruction, direction = self._parts_for_synthesis(
            voice_id, instruction, custom_instruction, style, saved_voice_id
        )
        parts: list[bytes] = []
        sample_rate = BREEZE_SAMPLE_RATE
        for pcm, sample_rate in self._synthesize_stream(
            cleaned,
            base_instruction,
            direction,
            None,
            anchor_override=saved_voice_id,
            split_chars=split_chars,
        ):
            parts.append(pcm)
        if not parts:
            raise EngineError("语音合成结果为空，请稍后重试")
        return encode_pcm16_wav(b"".join(parts), sample_rate)

    def synthesize_chunk(
        self,
        text: str,
        voice_id: str = "",
        speed: float = 1.0,
        instruction: str | None = None,
        custom_instruction: str | None = None,
        style: str | None = None,
        saved_voice_id: str | None = None,
    ) -> tuple[bytes, float]:
        cleaned = limit_text(text or "", TTS_TEXT_LIMIT)
        if not cleaned:
            raise EngineError("没有可以朗读的文本内容")
        base_instruction, direction = self._parts_for_synthesis(
            voice_id, instruction, custom_instruction, style, saved_voice_id
        )
        parts: list[bytes] = []
        sample_rate = BREEZE_SAMPLE_RATE
        for pcm, sample_rate in self._synthesize_stream(
            cleaned, base_instruction, direction, None, anchor_override=saved_voice_id
        ):
            parts.append(pcm)
        if not parts:
            raise EngineError("语音合成结果为空，请稍后重试")
        total_pcm = b"".join(parts)
        duration = (len(total_pcm) // 2) / float(sample_rate)
        return encode_pcm16_wav(total_pcm, sample_rate), duration

    def iter_chunks(
        self,
        chunks: list[str],
        voice_id: str,
        speed: float,
        cancel_event: threading.Event,
        custom_instruction: str | None = None,
        style: str | None = None,
        saved_voice_id: str | None = None,
    ) -> Iterator[tuple[int, str, bytes, float]]:
        """Synchronous generator kept for scripts/tests: yields one clip per sentence chunk."""
        for index, chunk in enumerate(chunks):
            if cancel_event.is_set():
                break
            wav, duration = self.synthesize_chunk(
                chunk,
                voice_id,
                speed,
                custom_instruction=custom_instruction,
                style=style,
                saved_voice_id=saved_voice_id,
            )
            yield index, chunk, wav, duration