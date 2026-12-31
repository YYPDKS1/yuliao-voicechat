"""Lightweight local TTS (Windows SAPI) and OpenAI-compatible TTS/STT API clients."""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from engine import EngineError
from llm import normalize_base_url
from providers import ANTHROPIC_NATIVE, provider_protocol
from text_utils import clean_transcript

logger = logging.getLogger("voicechat.speech_apis")

USER_AGENT = "VoiceChat/2.6"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}
LANGUAGE_CODES = {"auto": "", "zh": "zh", "en": "en", "ja": "ja", "ko": "ko", "yue": "zh"}

_VOICES_LOCK = threading.Lock()
_VOICES_CACHE: list[dict[str, str]] | None = None
_DEFAULT_VOICE_CACHE: str | None = None


# --------------------------------------------------------------- base URLs
def _speech_url(base_url: str, suffix: str) -> str:
    root = normalize_base_url(base_url or "", default="").rstrip("/")
    if not root:
        raise EngineError("缺少语音 API 地址")
    if urlsplit(root).path.rstrip("/") == "":
        # OpenAI-style roots need /v1 when the user only entered the origin.
        host = (urlsplit(root).hostname or "").lower()
        if host.endswith("openai.com") or host.endswith("siliconflow.cn"):
            root = f"{root}/v1"
    return f"{root}{suffix}"


def _service_config(cfg: dict[str, Any], prefix: str) -> tuple[str, str, str, str]:
    """Resolve (base_url, api_key, model, voice) for TTS/STT API calls.

    Empty base URL reuses the current chat API endpoint and key (OpenAI
    compatible only).  A dedicated base URL never silently inherits the chat
    key unless it points at the same normalized endpoint.
    """
    label = "文本转语音" if prefix == "tts" else "语音识别"
    own_base = str(cfg.get(f"{prefix}_api_base_url") or "").strip().rstrip("/")
    own_key = str(cfg.get(f"{prefix}_api_key") or "").strip()
    chat_base = str(cfg.get("base_url") or "").strip().rstrip("/")
    chat_key = str(cfg.get("api_key") or "").strip()
    if own_base:
        base = own_base
        if own_key:
            key = own_key
        elif chat_base and normalize_base_url(own_base) == normalize_base_url(chat_base):
            key = chat_key
        else:
            key = ""
    else:
        if provider_protocol(cfg) == ANTHROPIC_NATIVE:
            raise EngineError(
                f"当前对话接口为 Anthropic 协议，不支持 OpenAI 兼容的{label}接口；请单独填写{label} API 地址与 Key。"
            )
        base = chat_base
        key = own_key or chat_key
    if not base:
        raise EngineError(f"请先填写{label} API 地址，或在设置中配置对话 API。")
    parsed = urlsplit(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise EngineError(f"{label} API 地址需以 http:// 或 https:// 开头。")
    host = (parsed.hostname or "").lower()
    if not key and host not in LOCAL_HOSTS:
        raise EngineError(f"请填写{label} API Key（或清空地址以复用当前对话 API）。")
    model = str(cfg.get(f"{prefix}_api_model") or ("tts-1" if prefix == "tts" else "whisper-1")).strip()
    if prefix == "tts":
        voice = str(cfg.get("tts_api_voice") or "alloy").strip() or "alloy"
    else:
        voice = ""
    return base, key, model, voice


def _auth_headers(key: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, audio/*;q=0.9, */*;q=0.8"}
    if extra:
        headers.update(extra)
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _error_detail(resp: httpx.Response) -> str:
    text = ""
    try:
        text = resp.text
    except Exception:
        text = ""
    detail = ""
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            err = obj.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(obj.get("message") or obj.get("detail") or "")
    except Exception:
        pass
    if not detail:
        detail = " ".join((text or "").split())
    return detail[:240]


def _map_http_error(status: int, label: str, detail: str) -> EngineError:
    if status in (401, 403):
        return EngineError(f"{label} API Key 无效或没有权限，请检查设置后重试。")
    if status == 404:
        return EngineError(f"{label} 接口地址或模型不存在，请检查 API 地址与模型名称。")
    if status == 429:
        return EngineError(f"{label} API 请求过于频繁或额度不足，请稍后再试。")
    msg = f"{label} API 请求失败（HTTP {status}）"
    if detail:
        msg += f"：{detail}"
    return EngineError(msg)


def _audio_media_type(body: bytes, content_type: str, fmt: str) -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct.startswith("audio/"):
        return ct
    if body[:4] == b"RIFF":
        return "audio/wav"
    if body[:3] == b"ID3" or (len(body) >= 2 and body[0] == 0xFF and body[1] in (0xFB, 0xF3, 0xF2, 0xF1)):
        return "audio/mpeg"
    return "audio/mpeg" if fmt == "mp3" else "audio/wav"


# --------------------------------------------------------------- API TTS
def tts_api_synthesize(
    text: str,
    cfg: dict[str, Any],
    speed: float = 1.0,
    cancel_event: threading.Event | None = None,
) -> tuple[bytes, str]:
    """Synthesize speech using an OpenAI-compatible ``/audio/speech`` endpoint."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise EngineError("没有可以朗读的文本内容")
    base, key, model, voice = _service_config(cfg, "tts")
    url = _speech_url(base, "/audio/speech")
    fmt = str(cfg.get("tts_api_format") or "wav").lower()
    if fmt not in ("wav", "mp3"):
        fmt = "wav"
    payload: dict[str, Any] = {
        "model": model or "tts-1",
        "input": cleaned[:4000],
        "voice": voice or "alloy",
        "response_format": fmt,
    }
    try:
        payload["speed"] = round(max(0.25, min(4.0, float(speed))), 2)
    except (TypeError, ValueError):
        payload["speed"] = 1.0
    if cancel_event is not None and cancel_event.is_set():
        raise EngineError("已取消")
    timeout = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = None
            for _attempt in range(3):
                if cancel_event is not None and cancel_event.is_set():
                    raise EngineError("已取消")
                resp = client.post(url, headers=_auth_headers(key, {"Content-Type": "application/json"}), json=payload)
                if resp.status_code != 400:
                    break
                low = _error_detail(resp).lower()
                changed = False
                if "speed" in low and "speed" in payload:
                    payload.pop("speed", None)
                    changed = True
                if ("response_format" in low or "format" in low) and "response_format" in payload:
                    payload.pop("response_format", None)
                    changed = True
                if not changed:
                    break
    except EngineError:
        raise
    except httpx.TimeoutException as exc:
        raise EngineError("文本转语音 API 请求超时，请检查网络后重试。") from exc
    except httpx.RequestError as exc:
        raise EngineError(f"无法连接文本转语音 API：{exc}") from exc
    assert resp is not None
    if resp.status_code != 200:
        raise _map_http_error(resp.status_code, "文本转语音", _error_detail(resp))
    body = resp.content or b""
    if not body:
        raise EngineError("文本转语音 API 返回了空音频。")
    if len(body) > 24 * 1024 * 1024:
        raise EngineError("文本转语音 API 返回的音频过大。")
    ctype = resp.headers.get("content-type", "")
    if "json" in ctype.lower() or body[:1] == b"{":
        raise EngineError("文本转语音 API 返回了 JSON 而不是音频，请检查模型与接口格式。")
    if cancel_event is not None and cancel_event.is_set():
        raise EngineError("已取消")
    return body, _audio_media_type(body, ctype, fmt)


# --------------------------------------------------------------- API STT
def stt_api_transcribe(
    wav_bytes: bytes,
    cfg: dict[str, Any],
    language: str = "auto",
) -> str:
    """Transcribe WAV audio using an OpenAI-compatible ``/audio/transcriptions`` endpoint."""
    if not wav_bytes:
        raise EngineError("录音数据为空")
    base, key, model, _voice = _service_config(cfg, "stt")
    url = _speech_url(base, "/audio/transcriptions")
    lang = LANGUAGE_CODES.get(str(language or "auto"), "")
    data: dict[str, str] = {"model": model or "whisper-1", "response_format": "json"}
    if lang:
        data["language"] = lang
    files = {"file": ("speech.wav", wav_bytes, "audio/wav")}
    timeout = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                url,
                headers=_auth_headers(key, {"Accept": "application/json"}),
                data=data,
                files=files,
            )
    except httpx.TimeoutException as exc:
        raise EngineError("语音识别 API 请求超时，请检查网络后重试。") from exc
    except httpx.RequestError as exc:
        raise EngineError(f"无法连接语音识别 API：{exc}") from exc
    if resp.status_code != 200:
        raise _map_http_error(resp.status_code, "语音识别", _error_detail(resp))
    try:
        payload = resp.json()
    except Exception:
        text = (resp.text or "").strip()
        if text:
            return clean_transcript(text)
        raise EngineError("语音识别 API 返回了空内容。")
    if isinstance(payload, dict):
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            text = data_obj.get("text") if isinstance(data_obj, dict) else ""
        if not isinstance(text, str):
            text = str(payload.get("transcript") or payload.get("result") or "")
        return clean_transcript(text)
    raise EngineError("语音识别 API 返回格式无法解析。")


def test_stt_api(cfg: dict[str, Any]) -> str:
    """Send a tiny silent WAV to verify STT endpoint/key/model."""
    import io
    import wave

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 2400)  # 0.15s silence
    return stt_api_transcribe(buf.getvalue(), cfg, "auto")


# --------------------------------------------------------- Windows SAPI TTS
_LIST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$items = @()
foreach ($v in $s.GetInstalledVoices()) {
  $info = $v.VoiceInfo
  $items += [pscustomobject]@{
    name = [string]$info.Name
    culture = [string]$info.Culture.Name
    gender = [string]$info.Gender
    enabled = [bool]$v.Enabled
  }
}
$s.Dispose()
$items | ConvertTo-Json -Compress
"""

_SYNTH_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Speech
  $text = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($env:VC_TEXT_B64))
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  if ($env:VC_VOICE) { $s.SelectVoice($env:VC_VOICE) }
  $s.Rate = [int]$env:VC_RATE
  $s.Volume = 100
  $s.SetOutputToWaveFile($env:VC_OUT)
  $s.Speak($text)
  $s.SetOutputToNull()
  $s.Dispose()
  exit 0
} catch {
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 1
}
"""


def _powershell_exe() -> str:
    if os.name != "nt":
        raise EngineError("Windows 系统语音仅支持在 Windows 上使用，请改用 Breeze TTS 2 或 API 语音。")
    return shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"


def _run_ps(script: str, env_extra: dict[str, str] | None = None, timeout: float = 45.0) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(
            [_powershell_exe(), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            timeout=timeout,
            env=env,
            creationflags=creationflags,
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineError("Windows 系统语音响应超时，请重试。") from exc
    except OSError as exc:
        raise EngineError(f"无法启动 Windows 系统语音组件：{exc}") from exc


def _decode_ps_output(raw: bytes | None) -> str:
    if not raw:
        return ""
    return raw.decode("utf-8", errors="replace").strip()


def list_system_voices(refresh: bool = False) -> list[dict[str, Any]]:
    """Return installed Windows SAPI voices (cached after the first call)."""
    global _VOICES_CACHE
    if os.name != "nt":
        return []
    with _VOICES_LOCK:
        if _VOICES_CACHE is not None and not refresh:
            return [dict(v) for v in _VOICES_CACHE]
        proc = _run_ps(_LIST_SCRIPT, timeout=25.0)
        if proc.returncode != 0:
            err = _decode_ps_output(proc.stderr) or "无法读取 Windows 系统语音列表"
            raise EngineError(f"读取 Windows 系统语音失败：{err}")
        text = _decode_ps_output(proc.stdout)
        parsed: Any = []
        if text:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = []
        if isinstance(parsed, dict):
            parsed = [parsed]
        voices: list[dict[str, Any]] = []
        for item in parsed if isinstance(parsed, list) else []:
            if not isinstance(item, dict):
                continue
            if item.get("enabled") is False:
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            voices.append(
                {
                    "name": name,
                    "culture": str(item.get("culture") or ""),
                    "gender": str(item.get("gender") or ""),
                    "enabled": True,
                }
            )
        _VOICES_CACHE = voices
        return [dict(v) for v in voices]


def pick_system_voice(preferred: str = "", voices: list[dict[str, Any]] | None = None) -> str:
    """Choose an installed voice: preferred name → Chinese voice → first available."""
    installed = voices if voices is not None else list_system_voices()
    names = [str(v.get("name") or "") for v in installed]
    pref = (preferred or "").strip()
    if pref and pref in names:
        return pref
    # Prefer Mainland Chinese voices, then other Chinese voices.
    for predicate in (
        lambda v: str(v.get("culture", "")).lower().startswith("zh-cn"),
        lambda v: str(v.get("culture", "")).lower().startswith("zh"),
        lambda v: "chinese" in str(v.get("name", "")).lower(),
    ):
        for v in installed:
            if predicate(v) and str(v.get("name") or ""):
                return str(v["name"])
    if names:
        return names[0]
    # Fall back to the OS default voice (empty name lets SAPI pick).
    return ""


def _sapi_rate(speed: float) -> int:
    try:
        value = float(speed)
    except (TypeError, ValueError):
        value = 1.0
    return int(round(max(-10.0, min(10.0, (value - 1.0) * 12.0))))


def synthesize_system_wav(text: str, voice_name: str = "", speed: float = 1.0) -> bytes:
    """Synthesize speech with the built-in Windows SAPI voice (very low resource use)."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise EngineError("没有可以朗读的文本内容")
    if len(cleaned) > 4000:
        cleaned = cleaned[:4000]
    voices = list_system_voices()
    selected = pick_system_voice(voice_name, voices)
    if voice_name and voices and voice_name not in {str(v.get("name")) for v in voices}:
        raise EngineError(f"未找到系统音色「{voice_name}」，请在「设置 → 语音」重新选择。")
    out_path = Path(tempfile.gettempdir()) / f"voicechat-sapi-{uuid.uuid4().hex}.wav"
    env = {
        "VC_TEXT_B64": base64.b64encode(cleaned.encode("utf-8")).decode("ascii"),
        "VC_VOICE": selected,
        "VC_RATE": str(_sapi_rate(speed)),
        "VC_OUT": str(out_path),
    }
    try:
        proc = _run_ps(_SYNTH_SCRIPT, env_extra=env, timeout=45.0)
        if proc.returncode != 0:
            err = _decode_ps_output(proc.stderr) or "Windows 系统语音合成失败"
            raise EngineError(f"Windows 系统语音合成失败：{err}")
        if not out_path.is_file():
            raise EngineError("Windows 系统语音没有生成音频，请检查系统语音组件是否完整。")
        data = out_path.read_bytes()
        if len(data) <= 44:
            raise EngineError("Windows 系统语音返回了空音频。")
        return data
    finally:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass


def system_tts_info() -> dict[str, Any]:
    """Return system voice metadata and the default selected voice."""
    if os.name != "nt":
        return {"ok": False, "voices": [], "default_voice": "", "message": "Windows 系统语音仅支持 Windows。"}
    try:
        voices = list_system_voices()
    except EngineError as exc:
        return {"ok": False, "voices": [], "default_voice": "", "message": str(exc)}
    default_voice = pick_system_voice("", voices)
    return {
        "ok": True,
        "voices": voices,
        "default_voice": default_voice,
        "count": len(voices),
        "message": "" if voices else "未检测到可用的系统语音，请在 Windows 设置中安装语音包。",
    }


def wav_duration_seconds(data: bytes) -> float | None:
    """Best-effort duration for WAV bytes; returns None for non-WAV formats."""
    import io
    import wave

    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            rate = wf.getframerate()
            frames = wf.getnframes()
            if rate > 0:
                return frames / float(rate)
    except Exception:
        return None
    return None
