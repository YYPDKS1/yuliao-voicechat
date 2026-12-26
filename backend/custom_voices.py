"""Local reference-audio custom voice library.

Every custom voice is stored as a named entry under ``<data_dir>/voices``:
``voices.json`` keeps metadata, ``audio/<id>.wav`` keeps the normalized 24 kHz
mono reference clip, and Breeze persists the actual timbre as an anchor under
its ASCII ``voices-dir``.  Everything stays on the local machine.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from engine import EngineError, decode_wav_bytes, encode_wav

logger = logging.getLogger("voicechat.custom_voices")

CUSTOM_VOICE_PREFIX = "custom_"
CUSTOM_VOICE_ID_RE = re.compile(r"^custom_[0-9a-f]{10}$")
MAX_CUSTOM_VOICES = 50
MIN_REF_SECONDS = 2.0
MAX_REF_SECONDS = 60.0
MAX_NAME_CHARS = 24
MAX_DESC_CHARS = 60
MAX_REF_TEXT_CHARS = 500
REFERENCE_SAMPLE_RATE = 24000
MP3_HINT = (
    "参考音频需要是有效的 WAV 文件（可在设置页直接选择 mp3 / m4a / flac / ogg / wav，"
    "由应用本地转换为 WAV）。"
)


class CustomVoiceError(ValueError):
    """Raised when a custom voice request is invalid."""


def resample_linear(samples: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    if src_rate == dst_rate or x.size == 0:
        return x
    out_len = max(1, int(round(x.size * dst_rate / float(src_rate))))
    old_pos = np.linspace(0.0, 1.0, num=x.size, endpoint=False, dtype=np.float64)
    new_pos = np.linspace(0.0, 1.0, num=out_len, endpoint=False, dtype=np.float64)
    return np.interp(new_pos, old_pos, x).astype(np.float32)


def _clean_line(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", " ").split())[:limit].strip()


class CustomVoiceStore:
    """Thread-safe, JSON-backed library of reference-audio custom voices."""

    def __init__(self, data_dir: Path, on_change: Callable[[list[str]], None] | None = None):
        self.root = Path(data_dir) / "voices"
        self.audio_dir = self.root / "audio"
        self.meta_path = self.root / "voices.json"
        self._lock = threading.RLock()
        self._on_change = on_change
        self._voices: list[dict[str, Any]] = []
        self._load()

    # ------------------------------------------------------------------ IO
    def _load(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        if not self.meta_path.exists():
            self._voices = []
            return
        try:
            raw = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            logger.warning("custom voice metadata is unreadable; starting with an empty library")
            self._voices = []
            return
        items = raw.get("voices") if isinstance(raw, dict) else raw
        voices: list[dict[str, Any]] = []
        if isinstance(items, list):
            for item in items:
                clean = self._normalize_record(item)
                if clean is not None:
                    voices.append(clean)
        self._voices = voices

    def _normalize_record(self, item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        vid = str(item.get("id") or "").strip()
        if not CUSTOM_VOICE_ID_RE.match(vid):
            return None
        name = _clean_line(item.get("name"), MAX_NAME_CHARS)
        ref_text = _clean_line(item.get("ref_text"), MAX_REF_TEXT_CHARS)
        audio_name = str(item.get("audio_file") or f"{vid}.wav")
        if not name or not ref_text or Path(audio_name).name != audio_name:
            return None
        if not (self.audio_dir / audio_name).is_file():
            return None
        anchor_id = str(item.get("anchor_id") or vid).strip()
        if Path(anchor_id).name != anchor_id or not anchor_id:
            anchor_id = vid
        try:
            duration = float(item.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        try:
            created_at = float(item.get("created_at") or 0.0)
        except (TypeError, ValueError):
            created_at = 0.0
        desc = _clean_line(item.get("desc"), MAX_DESC_CHARS) or self._default_desc(duration)
        return {
            "id": vid,
            "name": name,
            "desc": desc,
            "source_filename": _clean_line(item.get("source_filename"), 120),
            "duration": round(duration, 2),
            "ref_text": ref_text,
            "audio_file": audio_name,
            "anchor_id": anchor_id,
            "created_at": created_at or time.time(),
        }

    @staticmethod
    def _default_desc(duration: float) -> str:
        # The UI already shows the reference duration next to the description.
        return "本地参考克隆"

    def _save_locked(self) -> None:
        payload = json.dumps({"version": 1, "voices": self._voices}, ensure_ascii=False, indent=2)
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.meta_path)

    def _notify(self) -> None:
        cb = self._on_change
        if cb is not None:
            try:
                cb(self.ids())
            except Exception:  # pragma: no cover - defensive
                logger.exception("custom voice change callback failed")

    def set_on_change(self, cb: Callable[[list[str]], None] | None) -> None:
        self._on_change = cb
        self._notify()

    # --------------------------------------------------------------- public
    @staticmethod
    def public_record(record: dict[str, Any]) -> dict[str, Any]:
        """Return the renderer-facing shape of a custom voice."""
        vid = record["id"]
        name = record["name"]
        return {
            "id": vid,
            "name": name,
            "gender": "自定义",
            "desc": record["desc"],
            "tags": ["参考克隆"],
            "preview": f"你好，我是{name}。这是我的专属声音。",
            "is_custom": True,
            "duration": record.get("duration", 0.0),
            "ref_text": record.get("ref_text", ""),
            "source_filename": record.get("source_filename", ""),
            "created_at": record.get("created_at", 0.0),
        }

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            ordered = sorted(self._voices, key=lambda v: v.get("created_at", 0.0), reverse=True)
            return [self.public_record(copy.deepcopy(v)) for v in ordered]

    def ids(self) -> list[str]:
        with self._lock:
            return [v["id"] for v in self._voices]

    def get(self, voice_id: str) -> dict[str, Any] | None:
        with self._lock:
            for item in self._voices:
                if item["id"] == voice_id:
                    return copy.deepcopy(item)
        return None

    def audio_path(self, voice_id: str) -> Path | None:
        record = self.get(voice_id)
        if not record:
            return None
        candidate = self.audio_dir / record["audio_file"]
        return candidate if candidate.is_file() else None

    def read_audio(self, voice_id: str) -> bytes:
        path = self.audio_path(voice_id)
        if path is None:
            raise CustomVoiceError("该自定义音色的参考音频文件不存在，请删除后重新添加。")
        return path.read_bytes()

    def set_anchor_id(self, voice_id: str, anchor_id: str) -> None:
        if not anchor_id or Path(anchor_id).name != anchor_id:
            return
        with self._lock:
            changed = False
            for item in self._voices:
                if item["id"] == voice_id and item.get("anchor_id") != anchor_id:
                    item["anchor_id"] = anchor_id
                    changed = True
                    break
            if changed:
                self._save_locked()

    # ------------------------------------------------------------ mutations
    def add(
        self,
        name: Any,
        wav_bytes: bytes,
        ref_text: Any = "",
        desc: Any = "",
        source_filename: Any = "",
        engine: Any = None,
    ) -> dict[str, Any]:
        clean_name = _clean_line(name, MAX_NAME_CHARS + 1)
        if not clean_name:
            raise CustomVoiceError("请给自定义音色起一个名称。")
        if len(clean_name) > MAX_NAME_CHARS:
            raise CustomVoiceError(f"音色名称不能超过 {MAX_NAME_CHARS} 个字符。")
        clean_desc = _clean_line(desc, MAX_DESC_CHARS)
        clean_source = Path(str(source_filename or "")).name[:120]
        if not isinstance(wav_bytes, (bytes, bytearray)) or not wav_bytes:
            raise CustomVoiceError("缺少参考音频数据。")
        wav_bytes = bytes(wav_bytes)
        if len(wav_bytes) > 16_000_000:
            raise CustomVoiceError("参考音频文件过大，请控制在 60 秒以内。")
        try:
            src_rate, samples = decode_wav_bytes(wav_bytes)
        except EngineError as exc:
            raise CustomVoiceError(MP3_HINT) from exc
        duration = float(samples.size) / float(src_rate) if src_rate > 0 else 0.0
        if duration < MIN_REF_SECONDS:
            raise CustomVoiceError(f"参考音频太短了，请至少提供 {MIN_REF_SECONDS:g} 秒清晰的单人说话。")
        if duration > MAX_REF_SECONDS:
            raise CustomVoiceError(f"参考音频太长了，请控制在 {MAX_REF_SECONDS:g} 秒以内。")
        if not np.isfinite(samples).all():
            raise CustomVoiceError("参考音频数据异常，请更换文件后重试。")
        peak = float(np.max(np.abs(samples))) if samples.size else 0.0
        if peak < 0.002:
            raise CustomVoiceError("参考音频几乎没有声音，请上传清晰的人声录音。")

        # Normalize to 24 kHz mono 16-bit WAV so Breeze gets a consistent input.
        normalized = resample_linear(samples, src_rate, REFERENCE_SAMPLE_RATE)
        normalized_wav = encode_wav(normalized, REFERENCE_SAMPLE_RATE)
        normalized_duration = normalized.size / float(REFERENCE_SAMPLE_RATE)

        with self._lock:
            if len(self._voices) >= MAX_CUSTOM_VOICES:
                raise CustomVoiceError(f"自定义音色最多保存 {MAX_CUSTOM_VOICES} 个，请先删除不再使用的音色。")
            if any(item["name"].casefold() == clean_name.casefold() for item in self._voices):
                raise CustomVoiceError("已存在同名的自定义音色，请换一个名称。")

        clean_ref = _clean_line(ref_text, MAX_REF_TEXT_CHARS + 1)
        if len(clean_ref) > MAX_REF_TEXT_CHARS:
            raise CustomVoiceError(f"参考文本不能超过 {MAX_REF_TEXT_CHARS} 个字符。")
        if not clean_ref:
            if engine is None:
                raise CustomVoiceError("参考文本不能为空。")
            try:
                clean_ref = _clean_line(engine.transcribe(normalized_wav, "auto"), MAX_REF_TEXT_CHARS)
            except EngineError as exc:
                raise CustomVoiceError(f"自动识别参考文本失败，请手动填写参考音频里说的内容：{exc}") from exc
            if not clean_ref:
                raise CustomVoiceError("没有识别出参考音频中的文字，请手动填写参考文本后重试。")

        if engine is None:
            raise CustomVoiceError("本地语音引擎尚未就绪。")

        with self._lock:
            if len(self._voices) >= MAX_CUSTOM_VOICES:
                raise CustomVoiceError(f"自定义音色最多保存 {MAX_CUSTOM_VOICES} 个，请先删除不再使用的音色。")
            vid = f"{CUSTOM_VOICE_PREFIX}{secrets.token_hex(5)}"
            while self.get(vid) is not None:
                vid = f"{CUSTOM_VOICE_PREFIX}{secrets.token_hex(5)}"
            audio_file = f"{vid}.wav"
            audio_path = self.audio_dir / audio_file
            audio_path.write_bytes(normalized_wav)
            try:
                anchor_id = engine.ensure_reference_voice(vid, normalized_wav, clean_ref)
            except Exception:
                try:
                    audio_path.unlink()
                except OSError:
                    pass
                raise
            record = {
                "id": vid,
                "name": clean_name,
                "desc": clean_desc or self._default_desc(normalized_duration),
                "source_filename": clean_source,
                "duration": round(normalized_duration, 2),
                "ref_text": clean_ref,
                "audio_file": audio_file,
                "anchor_id": anchor_id,
                "created_at": time.time(),
            }
            self._voices.append(record)
            try:
                self._save_locked()
            except Exception:
                self._voices.remove(record)
                try:
                    audio_path.unlink()
                except OSError:
                    pass
                try:
                    engine.delete_reference_voice(anchor_id)
                except Exception:
                    pass
                raise
            public = self.public_record(copy.deepcopy(record))
        self._notify()
        logger.info("Custom voice added: %s (%s, %.2fs)", clean_name, vid, normalized_duration)
        return public

    def remove(self, voice_id: str, engine: Any = None) -> dict[str, Any]:
        with self._lock:
            record = None
            for item in self._voices:
                if item["id"] == voice_id:
                    record = copy.deepcopy(item)
                    break
            if record is None:
                raise CustomVoiceError("找不到这个自定义音色，可能已经被删除。")
            self._voices = [v for v in self._voices if v["id"] != voice_id]
            self._save_locked()
        # Best-effort cleanup of audio + Breeze anchor after metadata is committed.
        try:
            (self.audio_dir / record["audio_file"]).unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not delete custom voice audio %s", record["audio_file"])
        if engine is not None:
            try:
                engine.delete_reference_voice(record.get("anchor_id") or voice_id)
            except Exception:
                logger.warning("Could not delete Breeze anchor for %s", voice_id)
        self._notify()
        logger.info("Custom voice removed: %s (%s)", record["name"], voice_id)
        return self.public_record(record)