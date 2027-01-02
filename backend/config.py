"""Persistent configuration for the local VoiceChat backend."""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

from memory import BUILTIN_PERSONA_IDS, DEFAULT_PERSONA_ID, is_builtin_persona_id, is_custom_persona_id
from providers import (
    CUSTOM_PROVIDER_ID,
    DEFAULT_PROVIDER_ID,
    PROVIDER_BY_ID,
    normalize_protocol,
    provider_by_id,
    public_providers,
)

APP_VERSION = "2.10.0"

TTS_ENGINES = ("breeze", "system", "api")
ALLOWED_TTS_MODEL_QUALITIES = ("q8_0", "f16")
TTS_INPUT_CHARS_MIN = 80
TTS_INPUT_CHARS_MAX = 600
STT_ENGINES = ("local", "api")
TTS_API_FORMATS = ("wav", "mp3")
SECRET_CONFIG_KEYS = ("api_key", "tts_api_key", "stt_api_key")

CUSTOM_VOICE_ID_PATTERN = r"^custom_[0-9a-f]{10}$"


def is_custom_voice_id(value: Any) -> bool:
    return isinstance(value, str) and re.match(CUSTOM_VOICE_ID_PATTERN, value) is not None

DEFAULT_SYSTEM_PROMPT = (
    "你是一个温暖、自然、简洁的语音助手。请优先用口语化的方式直接回答，"
    "句子不要太长，适合被朗读出来；除非用户明确要求，不要使用 Markdown 标题、"
    "表格或复杂排版。回答保持准确，不知道的事情直接说明。"
)

# Breeze TTS 2 is a voice-design model: every preset below is a natural-language
# voice description (instruction) instead of a fixed speaker id.
VOICES = [
    {
        "id": "zf_002",
        "name": "晓晴",
        "gender": "女声",
        "desc": "温柔自然",
        "tags": ["温柔", "治愈", "日常"],
        "preview": "你好，我是晓晴。很高兴用声音陪你聊天。",
        "instruction": "一位温柔自然的年轻女性，声音柔和清晰，语气亲切，语速适中，富有耐心和治愈感。",
    },
    {
        "id": "zf_008",
        "name": "知夏",
        "gender": "女声",
        "desc": "清亮知性",
        "tags": ["知性", "清亮", "从容"],
        "preview": "你好，我是知夏。今天想聊点什么呢？",
        "instruction": "一位清亮知性的年轻女性，声音干净明亮，吐字清晰，语气从容亲切，像一位睿智的知心朋友。",
    },
    {
        "id": "zf_003",
        "name": "晚晚",
        "gender": "女声",
        "desc": "成熟御姐",
        "tags": ["御姐", "磁性", "陪伴"],
        "preview": "晚上好，我是晚晚。今天也辛苦了，来，跟我说说话吧。",
        "instruction": "一位成熟优雅的年轻女性，御姐气质，声音低沉微哑而有磁性，语速从容不迫，语气温柔笃定，带着一点宠溺和游刃有余的从容感。",
    },
    {
        "id": "zf_005",
        "name": "小满",
        "gender": "女声",
        "desc": "元气甜妹",
        "tags": ["元气", "甜美", "活泼"],
        "preview": "嗨，我是小满！今天有什么新鲜事，快跟我说说呀。",
        "instruction": "一位二十岁出头的元气少女，声音清甜明亮，语调轻快俏皮，带着自然的笑意，像和很熟的朋友聊天一样活泼有亲和力。",
    },
    {
        "id": "zf_010",
        "name": "南栀",
        "gender": "女声",
        "desc": "治愈电台",
        "tags": ["治愈", "安静", "陪伴"],
        "preview": "晚上好，我是南栀。把灯调暗一点，我们慢慢聊。",
        "instruction": "一位深夜电台女主持人，声音温润柔和，略带一点气声，语速偏慢，安静治愈，像在安静的夜里陪着听众说心里话。",
    },
    {
        "id": "zf_016",
        "name": "晴川",
        "gender": "女声",
        "desc": "知性主播",
        "tags": ["知性", "干练", "清晰"],
        "preview": "你好，我是晴川。这里是最新的消息，我慢慢说给你听。",
        "instruction": "一位专业知性的女性新闻主播，声音端庄大气，吐字清晰利落，语速明快，自信从容，有可信赖的播报感。",
    },
    {
        "id": "zm_009",
        "name": "沉舟",
        "gender": "男声",
        "desc": "沉稳低沉",
        "tags": ["沉稳", "磁性", "可靠"],
        "preview": "你好，我是沉舟。有什么我可以帮你的吗？",
        "instruction": "一位沉稳低沉的成年男性，声音浑厚有磁性，语速从容，吐字清晰，给人可靠安定的感觉。",
    },
    {
        "id": "zm_011",
        "name": "临风",
        "gender": "男声",
        "desc": "清朗温和",
        "tags": ["清朗", "温和", "阳光"],
        "preview": "你好，我是临风。放轻松，我们慢慢聊。",
        "instruction": "一位清朗温和的年轻男性，声音明亮干净，语气自然放松，温和友善，富有亲和力。",
    },
    {
        "id": "zm_003",
        "name": "北辰",
        "gender": "男声",
        "desc": "深夜磁性",
        "tags": ["磁性", "沉稳", "深夜"],
        "preview": "你好，我是北辰。夜深了，有什么心事都可以说给我听。",
        "instruction": "一位三十多岁的成熟男性，声音低沉浑厚，富有磁性和胸腔共鸣，语速不疾不徐，沉稳可靠，像深夜电台男主播一样温柔克制。",
    },
    {
        "id": "zm_005",
        "name": "阿野",
        "gender": "男声",
        "desc": "阳光少年",
        "tags": ["少年", "阳光", "活力"],
        "preview": "嘿，我是阿野！今天天气不错，一起出去走走吧。",
        "instruction": "一位二十出头的阳光少年，声音干净清朗，充满朝气和笑意，语速轻快自然，像校园里爱笑的大男孩一样坦率有活力。",
    },
    {
        "id": "zm_007",
        "name": "书言",
        "gender": "男声",
        "desc": "儒雅学者",
        "tags": ["儒雅", "温和", "知性"],
        "preview": "你好，我是书言。别着急，我们一步一步把这个问题讲清楚。",
        "instruction": "一位温文尔雅的青年学者，声音温润斯文，吐字清晰，语调平和有耐心，像在书房里娓娓道来一样有书卷气。",
    },
    {
        "id": "zm_013",
        "name": "老周",
        "gender": "男声",
        "desc": "豪爽大叔",
        "tags": ["大叔", "爽朗", "厚实"],
        "preview": "哈哈，我是老周。有什么事尽管说，别跟我客气。",
        "instruction": "一位五十多岁的北方大叔，声音宽厚洪亮，中气十足，语气爽朗实在，带着一点阅历感和爽快的笑意。",
    },
]

# Extra delivery styles layered on top of any voice (preset or custom).
VOICE_STYLES = [
    {
        "id": "natural",
        "name": "自然",
        "desc": "保持音色原本的语气，不额外修饰",
        "prompt": "",
    },
    {
        "id": "gentle",
        "name": "温柔",
        "desc": "语气更轻柔耐心，带一点自然的笑意",
        "prompt": "整体语气更加温柔耐心，轻声细语，带一点自然的笑意。",
    },
    {
        "id": "lively",
        "name": "活泼",
        "desc": "语调轻快有起伏，像聊天一样有精神",
        "prompt": "整体语气更加活泼轻快，语调富有起伏和笑意，显得精神饱满、亲和自然。",
    },
    {
        "id": "calm",
        "name": "沉稳",
        "desc": "语速放缓，低沉笃定，让人安心",
        "prompt": "整体语气更加沉稳笃定，语速略微放缓，声音厚实可靠，让人感到安心。",
    },
    {
        "id": "healing",
        "name": "治愈",
        "desc": "柔和松弛，像睡前轻声陪伴",
        "prompt": "整体语气更加柔和松弛，带有治愈感和陪伴感，像在安静地陪对方聊天。",
    },
    {
        "id": "latenight",
        "name": "深夜电台",
        "desc": "压低声音，靠近耳边，克制有氛围",
        "prompt": "整体语气像深夜电台或耳语，声音压低而靠近，克制、温柔、有氛围感。",
    },
    {
        "id": "energetic",
        "name": "元气",
        "desc": "明快有冲劲，积极向上",
        "prompt": "整体语气精神饱满、明快有冲劲，语调积极向上，带一点兴奋感。",
    },
]

MODEL_PRESETS = [
    {
        "id": "flash",
        "label": "DeepSeek V4.1 Flash",
        "short": "V4.1 Flash · 快速",
        "desc": "支持看图与电脑操作，适合日常对话和电脑任务",
        "model": "deepseek-flash",
        "thinking": False,
        "reasoning_effort": "high",
        "vision": True,
    },
    {
        "id": "flash-think",
        "label": "DeepSeek V4.1 Flash · 思考",
        "short": "V4.1 Flash · 思考",
        "desc": "先思考再行动，支持看图与电脑操作",
        "model": "deepseek-flash",
        "thinking": True,
        "reasoning_effort": "high",
        "vision": True,
    },
    {
        "id": "pro",
        "label": "DeepSeek V4 Pro · 思考",
        "short": "V4 Pro · 深思",
        "desc": "更强推理能力，适合复杂问题（不支持看图与电脑模式）",
        "model": "deepseek-v4-pro",
        "thinking": True,
        "reasoning_effort": "high",
        "vision": False,
    },
]

DEFAULT_CONFIG: dict[str, Any] = {
    "api_key": "",
    "provider": DEFAULT_PROVIDER_ID,
    "protocol": "openai",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-flash",
    "thinking": False,
    "reasoning_effort": "high",
    "temperature": 0.7,
    "system_prompt": DEFAULT_SYSTEM_PROMPT,
    "voice_id": "zf_008",
    "voice_speed": 1.0,
    "voice_instruction": "",
    "voice_style": "natural",
    "auto_speak": True,
    "auto_send": True,
    "auto_stop": True,
    "asr_language": "auto",
    "call_barge_in": True,
    "persona_id": DEFAULT_PERSONA_ID,
    "memory_enabled": True,
    "memory_auto_capture": True,
    "web_search_enabled": True,
    # Speech engine routing (2.6.0): local high-quality Breeze / lightweight
    # Windows SAPI / OpenAI-compatible API for TTS; local SenseVoice / API for STT.
    "tts_engine": "breeze",
    "tts_system_voice": "",
    "tts_api_base_url": "",
    "tts_api_key": "",
    "tts_api_model": "tts-1",
    "tts_api_voice": "alloy",
    "tts_api_format": "wav",
    # Breeze TTS 2 quality controls: single-pass text length (split_chars) and
    # optional F16 reference-weight upgrade (q8_0 default, f16 on 12GB+ GPUs).
    "tts_input_chars": 300,
    "tts_model_quality": "q8_0",
    "stt_engine": "local",
    "stt_api_base_url": "",
    "stt_api_key": "",
    "stt_api_model": "whisper-1",
    # Appearance customization (2.7.0): custom background image, blur / dim,
    # frosted or liquid glass materials, accent + overall tone + UI style.
    "appearance_bg_image": "",
    "appearance_bg_blur": 10.0,
    "appearance_bg_dim": 20.0,
    "appearance_glass_mode": "off",
    "appearance_glass_strength": 60.0,
    "appearance_accent": "",
    "appearance_palette": "mono",
    "appearance_tone": "#5b8def",
    "appearance_ui_style": "minimal",
    # External agent CLI + built-in terminal (2.8.0).
    "agent_engine": "",
    "agent_workspace": "",
    "agent_command_custom": "",
    "agent_timeout_sec": 600,
    "terminal_shell": "powershell",
    "terminal_cwd": "",
    "terminal_ai_enabled": True,
    "terminal_timeout_sec": 120,
}

ALLOWED_AGENT_ENGINES = ("", "codex", "dsh", "claude", "gemini", "opencode", "qwen", "custom")
ALLOWED_TERMINAL_SHELLS = ("powershell", "cmd")

ALLOWED_LANGUAGES = ("auto", "zh", "en", "ja", "ko", "yue")
ALLOWED_GLASS_MODES = ("off", "frosted", "liquid")
ALLOWED_APPEARANCE_PALETTES = ("mono", "warm", "cool", "forest", "sakura", "violet", "custom")
ALLOWED_UI_STYLES = ("minimal", "soft", "sharp", "editorial", "neon")
APPEARANCE_BG_MAX_CHARS = 4_000_000
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_APPEARANCE_BG_RE = re.compile(r"^data:image/(?:png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=\r\n]+$")


def _valid_hex_color(value: Any) -> str:
    if isinstance(value, str) and _HEX_COLOR_RE.match(value.strip()):
        return value.strip().lower()
    return ""


def _valid_bg_image(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > APPEARANCE_BG_MAX_CHARS:
        return ""
    if not _APPEARANCE_BG_RE.match(text):
        return ""
    return text
VOICE_BY_ID = {v["id"]: v for v in VOICES}
VOICE_STYLE_BY_ID = {s["id"]: s for s in VOICE_STYLES}


def resolve_tts_parts(
    voice_id: str,
    override: str | None = None,
    custom_instruction: str | None = None,
    style_id: str | None = "natural",
) -> tuple[str, str]:
    """Return (base voice instruction, delivery style prompt) separately.

    The base instruction defines the speaker's identity/timbre (and is used to
    build a stable saved voice anchor); the style prompt only steers delivery.
    """
    override_s = override.strip()[:600] if isinstance(override, str) else ""
    custom_s = custom_instruction.strip()[:600] if isinstance(custom_instruction, str) else ""
    style = VOICE_STYLE_BY_ID.get(str(style_id or "natural")) or VOICE_STYLE_BY_ID["natural"]
    base = override_s or custom_s or str((VOICE_BY_ID.get(str(voice_id)) or VOICE_BY_ID["zf_008"])["instruction"])
    style_prompt = str(style.get("prompt") or "").strip()
    return base[:600], style_prompt


def resolve_tts_instruction(
    voice_id: str,
    override: str | None = None,
    custom_instruction: str | None = None,
    style_id: str | None = "natural",
) -> tuple[str | None, str]:
    """Combine a voice preset/custom prompt with the selected delivery style.

    Returns (instruction, custom_instruction).  For the untouched legacy path
    (no override, natural style) instruction is None so the engine resolves the
    preset/custom instruction itself.
    """
    override_s = override.strip()[:600] if isinstance(override, str) else ""
    custom_s = custom_instruction.strip()[:600] if isinstance(custom_instruction, str) else ""
    style = VOICE_STYLE_BY_ID.get(str(style_id or "natural")) or VOICE_STYLE_BY_ID["natural"]
    suffix = str(style.get("prompt") or "").strip()
    if not suffix and not override_s:
        return None, custom_s
    base = override_s or custom_s or str((VOICE_BY_ID.get(str(voice_id)) or VOICE_BY_ID["zf_008"])["instruction"])
    combined = f"{base} {suffix}".strip() if suffix else base
    return combined[:900], ""


class ConfigError(ValueError):
    """Raised when a configuration update is invalid."""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class ConfigStore:
    def __init__(
        self,
        data_dir: Path,
        custom_voice_ids: Iterable[str] | None = None,
        persona_ids: Iterable[str] | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "config.json"
        self._lock = threading.RLock()
        self._custom_voice_ids: set[str] = {
            str(v) for v in (custom_voice_ids or []) if is_custom_voice_id(v)
        }
        self._persona_ids: set[str] = {str(p) for p in BUILTIN_PERSONA_IDS}
        if persona_ids is not None:
            self._persona_ids.update(str(p) for p in persona_ids if is_builtin_persona_id(p) or is_custom_persona_id(p))
        self._config = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def _voice_allowed(self, voice_id: Any) -> bool:
        if not isinstance(voice_id, str):
            return False
        if voice_id in VOICE_BY_ID:
            return True
        return is_custom_voice_id(voice_id) and voice_id in self._custom_voice_ids

    def _persona_allowed(self, persona_id: Any) -> bool:
        if not isinstance(persona_id, str):
            return False
        return persona_id in self._persona_ids or is_builtin_persona_id(persona_id)

    def set_custom_voice_ids(self, ids: Iterable[str]) -> None:
        """Sync the set of saved custom voice ids; fall back if the active one vanished."""
        with self._lock:
            self._custom_voice_ids = {str(v) for v in ids if is_custom_voice_id(v)}
            if not self._voice_allowed(self._config.get("voice_id")):
                self._config["voice_id"] = str(DEFAULT_CONFIG["voice_id"])
                try:
                    self._save_locked()
                except OSError:
                    pass

    def set_persona_ids(self, ids: Iterable[str]) -> None:
        """Sync known persona ids; fall back to the default persona if the active one vanished."""
        with self._lock:
            self._persona_ids = {str(p) for p in BUILTIN_PERSONA_IDS}
            self._persona_ids.update(
                str(p) for p in ids if is_builtin_persona_id(p) or is_custom_persona_id(p)
            )
            if not self._persona_allowed(self._config.get("persona_id")):
                self._config["persona_id"] = DEFAULT_PERSONA_ID
                try:
                    self._save_locked()
                except OSError:
                    pass

    # ------------------------------------------------------------------ IO
    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self._save_locked()
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception:
                # Keep the corrupt file for debugging and fall back to defaults.
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass
                self._config = copy.deepcopy(DEFAULT_CONFIG)
                self._save_locked()
                return
            if isinstance(raw, dict):
                merged = copy.deepcopy(DEFAULT_CONFIG)
                for key in DEFAULT_CONFIG:
                    if key in raw:
                        merged[key] = raw[key]
                # Legacy configs (before multi-provider support) had no provider
                # field.  Infer it from the saved endpoint so custom proxies keep
                # working as custom OpenAI-compatible endpoints.
                if "provider" not in raw:
                    base = str(merged.get("base_url") or "").lower()
                    if base and "deepseek" not in base:
                        merged["provider"] = CUSTOM_PROVIDER_ID
                        if "protocol" not in raw:
                            merged["protocol"] = "anthropic" if "anthropic" in base else "openai"
                    else:
                        merged["provider"] = DEFAULT_PROVIDER_ID
                        merged["protocol"] = "openai"
                self._config = self._validate_full(merged)
            else:
                self._config = copy.deepcopy(DEFAULT_CONFIG)

    def _save_locked(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        payload = json.dumps(self._config, ensure_ascii=False, indent=2)
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.path)

    # ----------------------------------------------------------- validation
    def _validate_full(self, cfg: dict[str, Any]) -> dict[str, Any]:
        out = copy.deepcopy(DEFAULT_CONFIG)
        key = cfg.get("api_key", "")
        out["api_key"] = key.strip() if isinstance(key, str) else ""
        provider_raw = cfg.get("provider")
        provider = provider_by_id(provider_raw)
        if provider is None:
            provider = PROVIDER_BY_ID[DEFAULT_PROVIDER_ID]
        out["provider"] = provider["id"]
        if provider["id"] == CUSTOM_PROVIDER_ID:
            out["protocol"] = normalize_protocol(cfg.get("protocol")) or "openai"
        else:
            out["protocol"] = str(provider["protocol"])
        base_url = cfg.get("base_url", out["base_url"])
        if isinstance(base_url, str) and base_url.strip():
            out["base_url"] = base_url.strip().rstrip("/")
        elif provider["id"] != CUSTOM_PROVIDER_ID:
            out["base_url"] = str(provider["base_url"])
        else:
            out["base_url"] = ""
        model = cfg.get("model", out["model"])
        if isinstance(model, str) and model.strip():
            model_s = model.strip()[:100]
            # Seamless migration: the old DeepSeek Flash alias now maps to the
            # official vision-capable `deepseek-flash` id.
            if out["provider"] == DEFAULT_PROVIDER_ID and model_s == "deepseek-v4-flash":
                model_s = "deepseek-flash"
            out["model"] = model_s
        out["thinking"] = bool(cfg.get("thinking", out["thinking"]))
        effort = cfg.get("reasoning_effort", out["reasoning_effort"])
        out["reasoning_effort"] = effort if effort in ("high", "max") else "high"
        try:
            out["temperature"] = _clamp(float(cfg.get("temperature", out["temperature"])), 0.0, 2.0)
        except (TypeError, ValueError):
            pass
        prompt = cfg.get("system_prompt", out["system_prompt"])
        if isinstance(prompt, str):
            out["system_prompt"] = prompt.strip()[:4000]
        if self._voice_allowed(cfg.get("voice_id")):
            out["voice_id"] = cfg["voice_id"]
        try:
            out["voice_speed"] = _clamp(float(cfg.get("voice_speed", out["voice_speed"])), 0.6, 1.8)
        except (TypeError, ValueError):
            pass
        instruction = cfg.get("voice_instruction", out["voice_instruction"])
        out["voice_instruction"] = instruction.strip()[:600] if isinstance(instruction, str) else ""
        style = cfg.get("voice_style", out["voice_style"])
        out["voice_style"] = style if style in VOICE_STYLE_BY_ID else "natural"
        for flag in ("auto_speak", "auto_send", "auto_stop", "call_barge_in", "memory_enabled", "memory_auto_capture", "web_search_enabled"):
            out[flag] = bool(cfg.get(flag, out[flag]))
        lang = cfg.get("asr_language", out["asr_language"])
        out["asr_language"] = lang if lang in ALLOWED_LANGUAGES else "auto"
        if self._persona_allowed(cfg.get("persona_id")):
            out["persona_id"] = cfg["persona_id"]
        for secret in SECRET_CONFIG_KEYS:
            raw_secret = cfg.get(secret, "")
            out[secret] = raw_secret.strip() if isinstance(raw_secret, str) else ""
        tts_engine = cfg.get("tts_engine", out["tts_engine"])
        out["tts_engine"] = tts_engine if tts_engine in TTS_ENGINES else "breeze"
        quality = cfg.get("tts_model_quality", out["tts_model_quality"])
        out["tts_model_quality"] = quality if quality in ALLOWED_TTS_MODEL_QUALITIES else "q8_0"
        try:
            out["tts_input_chars"] = int(
                _clamp(float(cfg.get("tts_input_chars", out["tts_input_chars"])), float(TTS_INPUT_CHARS_MIN), float(TTS_INPUT_CHARS_MAX))
            )
        except (TypeError, ValueError):
            pass
        stt_engine = cfg.get("stt_engine", out["stt_engine"])
        out["stt_engine"] = stt_engine if stt_engine in STT_ENGINES else "local"
        for key in ("tts_system_voice", "tts_api_base_url", "tts_api_model", "tts_api_voice", "stt_api_base_url", "stt_api_model"):
            raw_val = cfg.get(key, out[key])
            if isinstance(raw_val, str):
                text = raw_val.strip()
                if key.endswith("_base_url"):
                    text = text.rstrip("/")
                    parsed = urlparse(text)
                    out[key] = text[:300] if (not text or (parsed.scheme in ("http", "https") and parsed.netloc)) else ""
                elif key == "tts_system_voice":
                    out[key] = text[:120]
                else:
                    out[key] = text[:100]
        fmt = cfg.get("tts_api_format", out["tts_api_format"])
        out["tts_api_format"] = fmt if fmt in TTS_API_FORMATS else "wav"
        out["appearance_bg_image"] = _valid_bg_image(cfg.get("appearance_bg_image"))
        for key, low, high in (
            ("appearance_bg_blur", 0.0, 40.0),
            ("appearance_bg_dim", 0.0, 80.0),
            ("appearance_glass_strength", 0.0, 100.0),
        ):
            try:
                out[key] = _clamp(float(cfg.get(key, out[key])), low, high)
            except (TypeError, ValueError):
                pass
        glass_mode = cfg.get("appearance_glass_mode", out["appearance_glass_mode"])
        out["appearance_glass_mode"] = glass_mode if glass_mode in ALLOWED_GLASS_MODES else "off"
        out["appearance_accent"] = _valid_hex_color(cfg.get("appearance_accent"))
        palette = cfg.get("appearance_palette", out["appearance_palette"])
        out["appearance_palette"] = palette if palette in ALLOWED_APPEARANCE_PALETTES else "mono"
        out["appearance_tone"] = _valid_hex_color(cfg.get("appearance_tone")) or str(DEFAULT_CONFIG["appearance_tone"])
        ui_style = cfg.get("appearance_ui_style", out["appearance_ui_style"])
        out["appearance_ui_style"] = ui_style if ui_style in ALLOWED_UI_STYLES else "minimal"
        agent_engine = cfg.get("agent_engine", out["agent_engine"])
        out["agent_engine"] = agent_engine if agent_engine in ALLOWED_AGENT_ENGINES else ""
        for key, limit in (
            ("agent_workspace", 500),
            ("agent_command_custom", 1000),
            ("terminal_cwd", 500),
        ):
            raw_val = cfg.get(key, out[key])
            out[key] = raw_val.strip()[:limit] if isinstance(raw_val, str) else out[key]
        terminal_shell = cfg.get("terminal_shell", out["terminal_shell"])
        out["terminal_shell"] = terminal_shell if terminal_shell in ALLOWED_TERMINAL_SHELLS else "powershell"
        out["terminal_ai_enabled"] = bool(cfg.get("terminal_ai_enabled", out["terminal_ai_enabled"]))
        for key, low, high in (("agent_timeout_sec", 15, 7200), ("terminal_timeout_sec", 5, 1800)):
            try:
                out[key] = int(_clamp(float(cfg.get(key, out[key])), float(low), float(high)))
            except (TypeError, ValueError):
                pass
        return out

    def _validate_patch(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(patch, dict):
            raise ConfigError("配置格式错误")
        clean: dict[str, Any] = {}
        if patch.get("clear_api_key") is True:
            clean["api_key"] = ""
        if "api_key" in patch:
            key = patch["api_key"]
            if not isinstance(key, str):
                raise ConfigError("API Key 必须是字符串")
            key = key.strip()
            if key:
                clean["api_key"] = key
        if "provider" in patch:
            if not isinstance(patch["provider"], str):
                raise ConfigError("API 服务商格式错误")
            prov = provider_by_id(patch["provider"])
            if prov is None:
                raise ConfigError("不支持的 API 服务商")
            clean["provider"] = str(prov["id"])
        if "protocol" in patch:
            proto = normalize_protocol(patch["protocol"])
            if proto is None:
                raise ConfigError("接口协议只支持 openai 或 anthropic")
            clean["protocol"] = proto
        if "base_url" in patch:
            url = str(patch["base_url"]).strip().rstrip("/")
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ConfigError("API 地址需以 http:// 或 https:// 开头")
            clean["base_url"] = url
        if "model" in patch:
            model = str(patch["model"]).strip()
            if not model:
                raise ConfigError("模型名称不能为空")
            clean["model"] = model[:100]
        if "thinking" in patch:
            clean["thinking"] = bool(patch["thinking"])
        if "reasoning_effort" in patch:
            if patch["reasoning_effort"] not in ("high", "max"):
                raise ConfigError("思考强度只能是 high 或 max")
            clean["reasoning_effort"] = patch["reasoning_effort"]
        if "temperature" in patch:
            try:
                clean["temperature"] = _clamp(float(patch["temperature"]), 0.0, 2.0)
            except (TypeError, ValueError) as exc:
                raise ConfigError("温度必须是数字") from exc
        if "system_prompt" in patch:
            if not isinstance(patch["system_prompt"], str):
                raise ConfigError("系统提示词必须是字符串")
            clean["system_prompt"] = patch["system_prompt"].strip()[:4000]
        if "voice_id" in patch:
            if not self._voice_allowed(patch["voice_id"]):
                raise ConfigError("未知的语音音色")
            clean["voice_id"] = patch["voice_id"]
        if "voice_speed" in patch:
            try:
                clean["voice_speed"] = _clamp(float(patch["voice_speed"]), 0.6, 1.8)
            except (TypeError, ValueError) as exc:
                raise ConfigError("语速必须是数字") from exc
        if "voice_instruction" in patch:
            if not isinstance(patch["voice_instruction"], str):
                raise ConfigError("自定义音色描述必须是字符串")
            clean["voice_instruction"] = patch["voice_instruction"].strip()[:600]
        if "voice_style" in patch:
            if patch["voice_style"] not in VOICE_STYLE_BY_ID:
                raise ConfigError("未知的声音风格")
            clean["voice_style"] = patch["voice_style"]
        for flag in ("auto_speak", "auto_send", "auto_stop", "call_barge_in", "memory_enabled", "memory_auto_capture", "web_search_enabled"):
            if flag in patch:
                clean[flag] = bool(patch[flag])
        if "asr_language" in patch:
            if patch["asr_language"] not in ALLOWED_LANGUAGES:
                raise ConfigError("不支持的识别语言")
            clean["asr_language"] = patch["asr_language"]
        if "persona_id" in patch:
            if not self._persona_allowed(patch["persona_id"]):
                raise ConfigError("未知的人设")
            clean["persona_id"] = patch["persona_id"]
        if "tts_engine" in patch:
            if patch["tts_engine"] not in TTS_ENGINES:
                raise ConfigError("语音合成引擎只支持 breeze、system 或 api")
            clean["tts_engine"] = patch["tts_engine"]
        if "tts_model_quality" in patch:
            if patch["tts_model_quality"] not in ALLOWED_TTS_MODEL_QUALITIES:
                raise ConfigError("Breeze 模型档位只支持 q8_0 或 f16")
            clean["tts_model_quality"] = patch["tts_model_quality"]
        if "tts_input_chars" in patch:
            try:
                chars = int(round(float(patch["tts_input_chars"])))
            except (TypeError, ValueError) as exc:
                raise ConfigError("单次朗读长度必须是数字") from exc
            clean["tts_input_chars"] = int(_clamp(float(chars), float(TTS_INPUT_CHARS_MIN), float(TTS_INPUT_CHARS_MAX)))
        if "stt_engine" in patch:
            if patch["stt_engine"] not in STT_ENGINES:
                raise ConfigError("语音识别引擎只支持 local 或 api")
            clean["stt_engine"] = patch["stt_engine"]
        if "tts_api_format" in patch:
            if patch["tts_api_format"] not in TTS_API_FORMATS:
                raise ConfigError("语音合成 API 格式只支持 wav 或 mp3")
            clean["tts_api_format"] = patch["tts_api_format"]
        for prefix in ("tts", "stt"):
            key_field = f"{prefix}_api_key"
            if patch.get(f"clear_{key_field}") is True:
                clean[key_field] = ""
            if key_field in patch:
                key_val = patch[key_field]
                if not isinstance(key_val, str):
                    raise ConfigError("语音 API Key 必须是字符串")
                key_val = key_val.strip()
                if key_val:
                    clean[key_field] = key_val
            url_field = f"{prefix}_api_base_url"
            if url_field in patch:
                url = str(patch[url_field] or "").strip().rstrip("/")
                if url:
                    parsed = urlparse(url)
                    if parsed.scheme not in ("http", "https") or not parsed.netloc:
                        raise ConfigError("语音 API 地址需以 http:// 或 https:// 开头，或留空复用对话 API")
                clean[url_field] = url[:300]
        if "tts_system_voice" in patch:
            if not isinstance(patch["tts_system_voice"], str):
                raise ConfigError("系统音色名称必须是字符串")
            clean["tts_system_voice"] = patch["tts_system_voice"].strip()[:120]
        if "tts_api_model" in patch:
            if not isinstance(patch["tts_api_model"], str):
                raise ConfigError("TTS 模型名称必须是字符串")
            clean["tts_api_model"] = patch["tts_api_model"].strip()[:100]
        if "tts_api_voice" in patch:
            if not isinstance(patch["tts_api_voice"], str):
                raise ConfigError("TTS 音色名称必须是字符串")
            clean["tts_api_voice"] = patch["tts_api_voice"].strip()[:100]
        if "stt_api_model" in patch:
            if not isinstance(patch["stt_api_model"], str):
                raise ConfigError("语音识别模型名称必须是字符串")
            clean["stt_api_model"] = patch["stt_api_model"].strip()[:100]
        if "appearance_bg_image" in patch:
            raw_img = patch["appearance_bg_image"]
            if not isinstance(raw_img, str):
                raise ConfigError("背景图片格式不正确")
            if raw_img.strip():
                img = _valid_bg_image(raw_img)
                if not img:
                    raise ConfigError("背景图片格式不支持或文件过大（请使用 JPG / PNG / WebP，最大约 3MB）")
                clean["appearance_bg_image"] = img
            else:
                clean["appearance_bg_image"] = ""
        for key, label in (("appearance_bg_blur", "背景模糊"), ("appearance_bg_dim", "背景暗化"), ("appearance_glass_strength", "玻璃强度")):
            if key in patch:
                try:
                    value = float(patch[key])
                except (TypeError, ValueError) as exc:
                    raise ConfigError(f"{label}必须是数字") from exc
                limits = {"appearance_bg_blur": (0.0, 40.0), "appearance_bg_dim": (0.0, 80.0), "appearance_glass_strength": (0.0, 100.0)}[key]
                clean[key] = _clamp(value, limits[0], limits[1])
        if "appearance_glass_mode" in patch:
            if patch["appearance_glass_mode"] not in ALLOWED_GLASS_MODES:
                raise ConfigError("界面材质只支持 off、frosted 或 liquid")
            clean["appearance_glass_mode"] = patch["appearance_glass_mode"]
        if "appearance_accent" in patch:
            raw_accent = patch["appearance_accent"]
            if raw_accent in (None, ""):
                clean["appearance_accent"] = ""
            elif isinstance(raw_accent, str) and _valid_hex_color(raw_accent):
                clean["appearance_accent"] = _valid_hex_color(raw_accent)
            else:
                raise ConfigError("强调色需为 #RRGGBB 格式")
        if "appearance_palette" in patch:
            if patch["appearance_palette"] not in ALLOWED_APPEARANCE_PALETTES:
                raise ConfigError("不支持的配色方案")
            clean["appearance_palette"] = patch["appearance_palette"]
        if "appearance_tone" in patch:
            if not isinstance(patch["appearance_tone"], str) or not _valid_hex_color(patch["appearance_tone"]):
                raise ConfigError("整体色调需为 #RRGGBB 格式")
            clean["appearance_tone"] = _valid_hex_color(patch["appearance_tone"])
        if "appearance_ui_style" in patch:
            if patch["appearance_ui_style"] not in ALLOWED_UI_STYLES:
                raise ConfigError("不支持的界面风格")
            clean["appearance_ui_style"] = patch["appearance_ui_style"]
        if "agent_engine" in patch:
            engine = patch["agent_engine"]
            if not isinstance(engine, str) or engine not in ALLOWED_AGENT_ENGINES:
                raise ConfigError("不支持的 Agent 引擎")
            clean["agent_engine"] = engine
        for key, label, limit in (
            ("agent_workspace", "Agent 工作目录", 500),
            ("agent_command_custom", "自定义 Agent 命令", 1000),
            ("terminal_cwd", "终端启动目录", 500),
        ):
            if key in patch:
                val = patch[key]
                if val is None:
                    val = ""
                if not isinstance(val, str):
                    raise ConfigError(f"{label}必须是字符串")
                if "\x00" in val:
                    raise ConfigError(f"{label}包含非法字符")
                stripped = val.strip()
                if len(stripped) > limit:
                    raise ConfigError(f"{label}过长（最多 {limit} 个字符）")
                clean[key] = stripped
        if "terminal_shell" in patch:
            if patch["terminal_shell"] not in ALLOWED_TERMINAL_SHELLS:
                raise ConfigError("终端类型只支持 powershell 或 cmd")
            clean["terminal_shell"] = patch["terminal_shell"]
        if "terminal_ai_enabled" in patch:
            clean["terminal_ai_enabled"] = bool(patch["terminal_ai_enabled"])
        for key, label, low, high in (
            ("terminal_timeout_sec", "终端命令超时", 5, 1800),
            ("agent_timeout_sec", "外部 Agent 超时", 15, 7200),
        ):
            if key in patch:
                if isinstance(patch[key], bool):
                    raise ConfigError(f"{label}必须是数字")
                try:
                    value = int(float(patch[key]))
                except (TypeError, ValueError) as exc:
                    raise ConfigError(f"{label}必须是数字") from exc
                clean[key] = max(low, min(high, value))
        return clean

    # --------------------------------------------------------------- public
    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._config)

    def public(self) -> dict[str, Any]:
        with self._lock:
            cfg = {k: copy.deepcopy(v) for k, v in self._config.items() if k not in SECRET_CONFIG_KEYS}
            for secret in SECRET_CONFIG_KEYS:
                value = self._config.get(secret, "")
                cfg[f"has_{secret}"] = bool(value)
                cfg[f"{secret}_hint"] = ("••••" + value[-4:]) if len(value) >= 4 else ("已保存" if value else "")
            return cfg

    def response(self) -> dict[str, Any]:
        return {
            "config": self.public(),
            "voices": VOICES,
            "voice_styles": VOICE_STYLES,
            "model_presets": MODEL_PRESETS,
            "api_providers": public_providers(),
            "default_system_prompt": DEFAULT_SYSTEM_PROMPT,
            "version": APP_VERSION,
        }

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        clean = self._validate_patch(patch)
        with self._lock:
            old = self._config
            old_provider = str(old.get("provider") or DEFAULT_PROVIDER_ID)
            old_base = str(old.get("base_url") or "").rstrip("/")
            new_provider = str(clean.get("provider") or old_provider)
            if "provider" in clean and new_provider != old_provider and "base_url" not in clean:
                prov = provider_by_id(new_provider)
                if prov and prov.get("base_url"):
                    clean["base_url"] = str(prov["base_url"])
            prov_meta = provider_by_id(new_provider)
            if new_provider != CUSTOM_PROVIDER_ID and prov_meta is not None:
                clean["protocol"] = str(prov_meta["protocol"])
            elif "protocol" not in clean:
                protocol = normalize_protocol(old.get("protocol")) or "openai"
                clean["protocol"] = protocol
            new_base = str(clean.get("base_url", old_base)).rstrip("/")
            endpoint_changed = new_provider != old_provider or new_base != old_base
            if endpoint_changed and "api_key" not in clean and patch.get("clear_api_key") is not True:
                # Never silently reuse an API key belonging to another endpoint.
                clean["api_key"] = ""
            for prefix in ("tts", "stt"):
                key_field = f"{prefix}_api_key"
                url_field = f"{prefix}_api_base_url"
                if url_field in clean:
                    old_url = str(old.get(url_field) or "").rstrip("/")
                    new_url = str(clean.get(url_field) or "").rstrip("/")
                    if new_url != old_url and key_field not in clean and patch.get(f"clear_{key_field}") is not True:
                        # Endpoint changed (including reset to reuse chat API): drop the old dedicated key.
                        clean[key_field] = ""
            self._config.update(clean)
            self._config = self._validate_full(self._config)
            self._save_locked()
            return self.public()

    def clear_api_key(self) -> dict[str, Any]:
        with self._lock:
            self._config["api_key"] = ""
            self._save_locked()
            return self.public()

    @staticmethod
    def now() -> float:
        return time.time()