"""Local HTTP + WebSocket backend for VoiceChat (语聊)."""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
import codecs
import copy
import json
import logging
import multiprocessing
import os
import secrets
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from computer import (
    COMPUTER_TOOLS,
    COMPUTER_USE_ADDENDUM,
    MAX_MOUSE_CHANNELS,
    WindowsComputer,
    expand_batch_steps,
    format_result_for_model,
    mouse_label,
    normalize_mouse_id,
    parse_tool_arguments,
)
from agents import (
    AgentError,
    CREATE_NO_WINDOW,
    PRESET_BY_ID,
    build_chat_command,
    clean_agent_text,
    detect_agents,
    terminate_process_tree,
    test_agent_connection,
)
from balance import fetch_balance
from config import (
    APP_VERSION,
    ConfigError,
    ConfigStore,
    STT_ENGINES,
    TTS_API_FORMATS,
    TTS_ENGINES,
    resolve_tts_instruction,
    resolve_tts_parts,
)
from custom_voices import (
    MAX_CUSTOM_VOICES,
    CustomVoiceError,
    CustomVoiceStore,
    MAX_DESC_CHARS,
    MAX_NAME_CHARS,
    MAX_REF_SECONDS,
    MIN_REF_SECONDS,
)
from engine import EngineError, SpeechEngine
from llm import DeepSeekClient, LLMError, ensure_vision_cfg, web_search_available
from local_models import LocalModelManager, ModelDownloadError
from terminal import TerminalManager
from memory import (
    DEFAULT_PERSONA_ID,
    MAX_MEMORIES,
    MAX_MEMORY_CHARS,
    MAX_PERSONAS,
    MAX_PERSONA_BOUNDARIES,
    MAX_PERSONA_DESC,
    MAX_PERSONA_GREETING,
    MAX_PERSONA_NAME,
    MAX_PERSONA_PROMPT,
    MAX_PERSONA_STYLE,
    MAX_PERSONA_TAGLINE,
    MEMORY_CATEGORIES,
    MEMORY_EXTRACTION_SYSTEM_PROMPT,
    MemoryError as MemoryStoreError,
    MemoryStore,
    PersonaError,
    PersonaStore,
    build_memory_extraction_prompt,
    compose_system_prompt,
    extract_explicit_memory,
    parse_memory_ops,
)
from providers import CUSTOM_PROVIDER_ID, normalize_protocol, provider_by_id
from speech_apis import (
    list_system_voices,
    stt_api_transcribe,
    synthesize_system_wav,
    system_tts_info,
    test_stt_api,
    tts_api_synthesize,
    wav_duration_seconds,
)
from usage_metrics import StreamMetrics

logger = logging.getLogger("voicechat.server")

MAX_COMPUTER_STEPS = 30

# Added to the system prompt only for live voice calls so the first spoken
# sentence arrives (and starts playing) as early as possible.
VOICE_CALL_ADDENDUM = (
    "当前处于实时语音通话中，请像打电话一样自然口语化地回答：先直接回应用户，"
    "第一句话尽量简短（最好不超过 25 个字），让用户尽快听到你的声音，"
    "然后再用简洁的口语补充要点；不要使用任何 Markdown、列表或标题。"
)


def _clean_plain_history(messages: list[Any]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for item in messages[-30:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        if len(content) > 12000:
            content = content[:12000]
        cleaned.append({"role": role, "content": content})
    if not any(m["role"] == "user" for m in cleaned):
        raise LLMError("没有可发送的用户消息", "bad_request")
    return cleaned


def _latest_user_text(messages: list[Any]) -> str:
    """Plain text of the most recent user turn (screenshots are ignored)."""
    for item in reversed(messages):
        if not isinstance(item, dict) or item.get("role") != "user":
            continue
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    return ""


def _fmt_coord(value: Any) -> str:
    try:
        return str(int(round(float(value))))
    except (TypeError, ValueError):
        return "?"


def _mouse_prefix(args: dict[str, Any]) -> str:
    try:
        mid = normalize_mouse_id(args.get("mouse"))
    except Exception:
        return ""
    return "" if mid == "main" else f"{mouse_label(mid)} "


def _tool_title(name: str, args: dict[str, Any]) -> str:
    if not isinstance(args, dict):
        args = {}
    if name == "screenshot":
        disp = _fmt_coord(args.get("display", 1))
        return f"查看屏幕（显示器 {disp}）" if disp not in ("1", "?") else "查看屏幕"
    if name == "observe":
        window = str(args.get("window") or "").strip()
        query = str(args.get("query") or "").strip()
        title = "观察界面结构"
        if window:
            title += f"「{window[:24]}」"
        if query:
            title += f"（筛选 {query[:16]}）"
        return title
    if name == "computer_batch":
        steps = args.get("steps")
        return f"批量操作（{len(steps)} 步）" if isinstance(steps, list) and steps else "批量操作"
    if name == "multi_mouse":
        actions = args.get("actions")
        count = len(actions) if isinstance(actions, list) else 0
        return f"多鼠标并发（{count} 路）" if count else "多鼠标并发"
    if name == "mouse_channels":
        action = str(args.get("action") or "list").lower()
        if action in ("configure", "config", "set", "create", "enable"):
            raw = args.get("sub_count") if args.get("sub_count") is not None else args.get("count", 0)
            try:
                sub_count = max(0, min(MAX_MOUSE_CHANNELS - 1, int(raw)))
                return f"配置多鼠标（1 主 + {sub_count} 子）"
            except (TypeError, ValueError):
                return "配置多鼠标"
        if action in ("reset", "clear", "close", "release"):
            return "重置鼠标通道"
        return "查看鼠标通道"
    if name == "mouse_click":
        ref = str(args.get("ref") or "").strip()
        if ref:
            return f"{_mouse_prefix(args)}点击元素 {ref}"
        x, y = _fmt_coord(args.get("x")), _fmt_coord(args.get("y"))
        button = str(args.get("button") or "left").lower()
        try:
            clicks = int(args.get("clicks") or 1)
        except (TypeError, ValueError):
            clicks = 1
        if button == "right":
            verb = "右键点击"
        elif button == "middle":
            verb = "中键点击"
        elif clicks == 2:
            verb = "双击"
        elif clicks >= 3:
            verb = "三击"
        else:
            verb = "点击"
        return f"{_mouse_prefix(args)}{verb} ({x},{y})"
    if name == "mouse_drag":
        return (
            f"{_mouse_prefix(args)}拖动 ({_fmt_coord(args.get('from_x'))},{_fmt_coord(args.get('from_y'))}) → "
            f"({_fmt_coord(args.get('to_x'))},{_fmt_coord(args.get('to_y'))})"
        )
    if name == "mouse_scroll":
        direction = "向上" if str(args.get("direction") or "down").lower() == "up" else "向下"
        try:
            amount = int(args.get("amount") or 3)
        except (TypeError, ValueError):
            amount = 3
        return f"{_mouse_prefix(args)}{direction}滚动 {amount} 格"
    if name == "type_text":
        ref = str(args.get("ref") or "").strip()
        text = args.get("text")
        tail = f"（{ref}）" if ref else ""
        if not isinstance(text, str) or not text:
            return f"填写输入框{tail}" if ref else "输入文字"
        preview = text.replace("\n", " ").strip()
        if len(preview) > 30:
            preview = preview[:30] + "…"
        return f"输入文字“{preview}”{tail}"
    if name == "press_key":
        key = str(args.get("key") or "").strip()
        return f"按键 {key}" if key else "按下按键"
    if name == "focus_window":
        title = str(args.get("title") or "").strip()
        return f"切换到窗口「{title[:30]}」" if title else "切换窗口"
    if name == "list_windows":
        return "查看打开的窗口"
    if name == "launch_app":
        target = str(args.get("name") or "").strip()
        return f"打开 {target[:36]}" if target else "打开应用"
    if name == "wait":
        return f"等待 {args.get('seconds', 1)} 秒"
    if name == "terminal_run":
        command = args.get("command")
        if not isinstance(command, str) or not command.strip():
            return "终端执行命令"
        preview = command.replace("\n", " ").strip()
        if len(preview) > 36:
            preview = preview[:35] + "…"
        return f"终端：{preview}"
    return name or "电脑操作"


def _screenshot_user_message(shot: dict[str, Any], caption: str) -> dict[str, Any]:
    w = shot.get("width")
    h = shot.get("height")
    dw = shot.get("display_width") or w
    dh = shot.get("display_height") or h
    display = shot.get("display") or 1
    display_count = shot.get("display_count") or 1
    extra = ""
    cursor = shot.get("cursor")
    if isinstance(cursor, list) and len(cursor) == 2:
        extra = f" 鼠标光标当前位于截图坐标 ({cursor[0]}, {cursor[1]})。"
    text = (
        f"[系统提示] {caption}（显示器 {display}/{display_count}，截图尺寸 {w}×{h}，"
        f"物理分辨率 {dw}×{dh}）。后续所有鼠标坐标都必须以这张截图图片的左上角为原点 (0,0)，"
        f"按截图尺寸 {w}×{h} 的像素来给出。{extra}"
        "请先观察截图内容，再决定下一步；每轮只调用一个操作工具。任务完成后直接用中文简要总结。"
    )
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": shot.get("data_url"), "detail": "high"}},
        ],
    }


def _computer_observation_message(shot: dict[str, Any], obs: dict[str, Any] | None, caption: str) -> dict[str, Any]:
    """Build the per-round user observation message.

    Structure-first: when Windows UI Automation returns a rich actionable tree,
    send compact text refs only (no vision tokens, much faster prefill). When
    the tree is sparse/unavailable, fall back to the screenshot (plus tree).
    """
    if not isinstance(obs, dict) or not obs.get("ok") or not obs.get("tree_text"):
        return _screenshot_user_message(shot, caption)
    w = shot.get("width")
    h = shot.get("height")
    dw = shot.get("display_width") or w
    dh = shot.get("display_height") or h
    display = shot.get("display") or 1
    display_count = shot.get("display_count") or 1
    cursor = shot.get("cursor")
    cursor_note = ""
    if isinstance(cursor, list) and len(cursor) == 2:
        cursor_note = f" 鼠标光标当前位于截图坐标 ({cursor[0]}, {cursor[1]})。"
    meta = (
        f"（显示器 {display}/{display_count}，截图尺寸 {w}×{h}，"
        f"物理分辨率 {dw}×{dh}）。{cursor_note}"
    )
    header = str(obs.get("header") or "当前窗口")
    tree = str(obs.get("tree_text") or "")
    rules = (
        "操作规则：元素引用 ref 只在当前这次观察快照内有效；优先用 mouse_click(ref=\"e3\") 或 "
        "type_text(ref=\"e5\", text=\"…\") 操作匹配的元素；确定性的连续操作（点击→输入→回车等）用 "
        "computer_batch 一次提交以减少往返；需要看真实画面或元素树里没有的内容时调用 screenshot；"
        "每轮操作后系统会自动重新观察并给出新 ref。任务完成后直接用中文简要总结。"
    )
    if obs.get("rich"):
        text = (
            f"[系统提示] {caption}{meta}当前界面已用 Windows UI 自动化识别为结构化元素树"
            f"（结构优先模式，本轮不附截图以降低时延；界面截图仍会显示在应用面板中）：\n\n"
            f"{header}\n{tree}\n\n{rules}"
        )
        return {"role": "user", "content": text}
    text = (
        f"[系统提示] {caption}{meta}以下为 Windows UI 自动化识别的元素树（结构可能不完整，"
        f"同时附上最新截图供你核对布局；元素树里的 @(x,y) 与截图坐标一致）：\n\n"
        f"{header}\n{tree}\n\n{rules}"
    )
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": shot.get("data_url"), "detail": "high"}},
        ],
    }


# Tools that change on-screen state and therefore benefit from waiting for UI settle.
_UI_ACTION_TOOLS = {
    "mouse_click",
    "mouse_drag",
    "mouse_scroll",
    "multi_mouse",
    "type_text",
    "press_key",
    "launch_app",
    "focus_window",
    "wait",
    "computer_batch",
}
_NO_SETTLE_TOOLS = {"screenshot", "observe", "list_windows", "mouse_channels", "terminal_run"}


def _prune_old_screenshots(messages: list[dict[str, Any]], keep: int = 2) -> list[dict[str, Any]]:
    """Keep only the most recent screenshots to bound payload size and latency."""
    image_positions: list[int] = []
    for i, m in enumerate(messages):
        content = m.get("content")
        if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "image_url" for b in content):
            image_positions.append(i)
    drop = set(image_positions[:-keep]) if len(image_positions) > keep else set()
    if not drop:
        return messages
    out: list[dict[str, Any]] = []
    for i, m in enumerate(messages):
        if i in drop:
            out.append(
                {
                    "role": "user",
                    "content": [{"type": "text", "text": "[较早的屏幕截图已省略，请以最新的屏幕截图为准。]"}],
                }
            )
        else:
            out.append(m)
    return out


def _prepare_tts_call(
    engine,
    custom_store: CustomVoiceStore | None,
    voice_id: str,
    instruction_override: str | None,
    cfg: dict[str, Any],
    style_id: str,
) -> dict[str, Any]:
    """Resolve the engine arguments for a preset or reference-clone custom voice."""
    record = custom_store.get(voice_id) if custom_store is not None else None
    if record is not None:
        anchor_id = str(record.get("anchor_id") or voice_id)
        wav = custom_store.read_audio(voice_id)  # type: ignore[union-attr]
        actual = engine.ensure_reference_voice(anchor_id, wav, record.get("ref_text") or "")
        if actual != anchor_id:
            custom_store.set_anchor_id(voice_id, actual)  # type: ignore[union-attr]
        _, style_prompt = resolve_tts_parts("zf_008", None, None, style_id)
        return {
            "voice_id": voice_id,
            "instruction": None,
            "custom_instruction": "",
            "style": style_prompt,
            "saved_voice_id": actual,
        }
    custom_instruction = cfg.get("voice_instruction") or ""
    instruction, custom_arg = resolve_tts_instruction(
        voice_id, instruction_override, custom_instruction, style_id
    )
    _, style_prompt = resolve_tts_parts(voice_id, instruction_override, custom_instruction, style_id)
    return {
        "voice_id": voice_id,
        "instruction": instruction,
        "custom_instruction": custom_arg,
        "style": style_prompt,
        "saved_voice_id": None,
    }


TTS_ENGINE_LABELS = {
    "breeze": "Breeze TTS 2 本地",
    "system": "Windows 系统语音 · 轻量",
    "api": "自定义 TTS API",
}
STT_ENGINE_LABELS = {
    "local": "SenseVoice 本地",
    "api": "自定义语音识别 API",
}


def _speech_status(engine_status: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Overlay the configured speech modes on the local engine's loading state."""
    st = dict(engine_status or {})
    errors = dict(st.get("errors") or {})
    st.setdefault("asr", "loading")
    st.setdefault("tts", "loading")
    tts_mode = str(cfg.get("tts_engine") or "breeze")
    stt_mode = str(cfg.get("stt_engine") or "local")
    if tts_mode not in TTS_ENGINES:
        tts_mode = "breeze"
    if stt_mode not in STT_ENGINES:
        stt_mode = "local"
    if tts_mode != "breeze":
        st["tts"] = "ready"
        errors.pop("tts", None)
    if stt_mode != "local":
        st["asr"] = "ready"
        errors.pop("asr", None)
    st["errors"] = errors
    st["tts_mode"] = tts_mode
    st["asr_mode"] = stt_mode
    st["tts_label"] = TTS_ENGINE_LABELS[tts_mode]
    st["asr_label"] = STT_ENGINE_LABELS[stt_mode]
    st["ready"] = st.get("asr") == "ready" and st.get("tts") == "ready"
    return st


def _configure_engine_modes(engine, cfg: dict[str, Any]) -> None:
    configure = getattr(engine, "configure_local", None)
    if not callable(configure):
        return
    asr_local = str(cfg.get("stt_engine") or "local") == "local"
    tts_local = str(cfg.get("tts_engine") or "breeze") == "breeze"
    set_quality = getattr(engine, "set_tts_quality", None)
    quality = str(cfg.get("tts_model_quality") or "q8_0")
    try:
        # Apply the weight choice while TTS is inactive or about to start so the
        # Breeze server never boots the old weights and then restarts.
        if tts_local and callable(set_quality):
            try:
                set_quality(quality)
            except Exception as exc:
                logger.warning("Could not switch Breeze model quality to %s: %s", quality, exc)
        configure(asr_local=asr_local, tts_local=tts_local)
        if not tts_local and callable(set_quality):
            try:
                set_quality(quality)
            except Exception as exc:
                logger.warning("Could not record Breeze model quality %s: %s", quality, exc)
    except Exception:  # pragma: no cover - never break config saving
        logger.exception("Could not reconfigure local speech engines")


def _transcribe_with_cfg(cfg: dict[str, Any], engine, wav_bytes: bytes, language: str) -> str:
    if str(cfg.get("stt_engine") or "local") == "api":
        return stt_api_transcribe(wav_bytes, cfg, language)
    return engine.transcribe(wav_bytes, language)


def _synthesize_api_or_system(
    text: str,
    cfg: dict[str, Any],
    speed: float,
    cancel_event: threading.Event | None = None,
) -> tuple[bytes, str]:
    """Synthesize one clip with the non-Breeze engines (system SAPI or API TTS)."""
    mode = str(cfg.get("tts_engine") or "breeze")
    if mode == "api":
        return tts_api_synthesize(text, cfg, speed, cancel_event)
    if mode == "system":
        return (
            synthesize_system_wav(text, str(cfg.get("tts_system_voice") or ""), speed),
            "audio/wav",
        )
    raise EngineError("当前不是轻量或 API 语音模式")


class WSConnection:
    """Per-WebSocket task manager for streaming chat and speech synthesis."""

    def __init__(
        self,
        ws: WebSocket,
        engine,
        store: ConfigStore,
        llm: DeepSeekClient,
        computer=None,
        max_computer_steps: int = MAX_COMPUTER_STEPS,
        custom_store: CustomVoiceStore | None = None,
        memory_store: MemoryStore | None = None,
        persona_store: PersonaStore | None = None,
        terminal: TerminalManager | None = None,
    ):
        self.ws = ws
        self.engine = engine
        self.store = store
        self.custom_store = custom_store
        self.memory_store = memory_store
        self.persona_store = persona_store
        self.llm = llm
        self.computer = computer if computer is not None else WindowsComputer()
        if terminal is None:
            base_cfg = store.get()
            terminal = TerminalManager(
                initial_shell=str(base_cfg.get("terminal_shell") or "powershell"),
                initial_cwd=str(base_cfg.get("terminal_cwd") or ""),
            )
        self.terminal = terminal
        self._terminal_loop: asyncio.AbstractEventLoop | None = None
        self.max_computer_steps = max(1, int(max_computer_steps))
        self.send_lock = asyncio.Lock()
        self.tasks: dict[str, asyncio.Task] = {}
        self.closed = False

    def _bind_terminal(self) -> None:
        loop = asyncio.get_running_loop()
        if self._terminal_loop is not loop:
            self.terminal.set_emitter(loop, self.send)
            self._terminal_loop = loop

    async def send(self, payload: dict[str, Any]) -> bool:
        if self.closed:
            return False
        try:
            async with self.send_lock:
                await self.ws.send_json(payload)
            return True
        except Exception:
            self.closed = True
            return False

    def _register(self, key: str, coro) -> None:
        old = self.tasks.pop(key, None)
        if old and not old.done():
            old.cancel()
        task = asyncio.create_task(coro)
        self.tasks[key] = task

        def _cleanup(t: asyncio.Task, k: str = key) -> None:
            if self.tasks.get(k) is t:
                self.tasks.pop(k, None)
            if not t.cancelled():
                # Retrieve the exception to avoid "Task exception was never retrieved".
                try:
                    t.exception()
                except (asyncio.CancelledError, Exception):
                    pass

        task.add_done_callback(_cleanup)

    def cancel(self, key: str) -> None:
        task = self.tasks.pop(key, None)
        if task and not task.done():
            task.cancel()

    async def handle(self, msg: dict[str, Any]) -> None:
        mtype = msg.get("type")
        if mtype == "ping":
            await self.send({"type": "pong", "t": time.time()})
            return
        self._bind_terminal()
        if mtype == "chat":
            rid = str(msg.get("request_id") or "")
            messages = msg.get("messages")
            if not rid or not isinstance(messages, list):
                await self.send({"type": "error", "message": "无效的对话请求"})
                return
            conv_id = str(msg.get("conversation_id") or "")[:80]
            conv_title = str(msg.get("conversation_title") or "")[:80]
            self._register(
                f"chat:{rid}",
                self._run_chat(
                    rid,
                    messages,
                    bool(msg.get("voice_call")),
                    bool(msg.get("computer_use")),
                    conv_id,
                    conv_title,
                ),
            )
            return
        if mtype == "chat_cancel":
            self.cancel(f"chat:{msg.get('request_id') or ''}")
            return
        if mtype == "synthesize":
            rid = str(msg.get("request_id") or "")
            text = msg.get("text")
            if not rid or not isinstance(text, str):
                await self.send({"type": "error", "message": "无效的朗读请求"})
                return
            self._register(f"tts:{rid}", self._run_tts(rid, text, msg))
            return
        if mtype == "tts_cancel":
            self.cancel(f"tts:{msg.get('request_id') or ''}")
            return
        if mtype == "terminal_exec":
            command = msg.get("command")
            if not isinstance(command, str) or not command.strip():
                await self.send({"type": "terminal_error", "message": "命令不能为空。"})
                return
            rid = str(msg.get("request_id") or f"term-{int(time.time() * 1000)}")
            self._register(f"term:{rid}", self._run_terminal_exec(rid, command))
            return
        if mtype == "terminal_cancel":
            try:
                await self.terminal.cancel_current("用户已停止当前终端命令。")
            except Exception as exc:
                await self.send({"type": "terminal_error", "message": f"停止终端失败：{exc}"})
            return
        if mtype == "terminal_set_shell":
            self._register("term-shell", self._terminal_set_shell(msg.get("shell")))
            return
        if mtype == "terminal_clear":
            self._register("term-clear", self._terminal_clear())
            return
        await self.send({"type": "error", "message": f"未知的消息类型：{mtype}"})

    async def _run_terminal_exec(self, rid: str, command: str) -> None:
        cfg = self.store.get()
        try:
            timeout = float(cfg.get("terminal_timeout_sec", 120) or 120)
        except (TypeError, ValueError):
            timeout = 120.0
        try:
            result = await self.terminal.run_command(command, timeout=timeout)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Terminal exec failed")
            await self.send({"type": "terminal_error", "message": f"终端执行异常：{exc}"})
            return
        if result.get("terminal_id"):
            return
        note = str(result.get("error") or result.get("message") or "命令未能执行。")
        await self.send({"type": "terminal_error", "message": note})
        try:
            await self.send({"type": "terminal_state", "state": self.terminal.snapshot(include_output=False)})
        except Exception:
            pass

    async def _terminal_set_shell(self, shell: Any) -> None:
        try:
            result = await self.terminal.set_shell(shell)
        except Exception as exc:
            await self.send({"type": "terminal_error", "message": f"切换终端失败：{exc}"})
            return
        if not result.get("ok"):
            await self.send({"type": "terminal_error", "message": str(result.get("error") or "切换终端失败。")})
            return
        await self.send({"type": "terminal_state", "state": result.get("state") or self.terminal.snapshot(include_output=False)})

    async def _terminal_clear(self) -> None:
        try:
            result = await self.terminal.clear_history()
        except Exception as exc:
            await self.send({"type": "terminal_error", "message": f"清空终端失败：{exc}"})
            return
        if not result.get("ok"):
            await self.send({"type": "terminal_error", "message": str(result.get("error") or "清空终端失败。")})
            return
        await self.send({"type": "terminal_state", "state": result.get("state") or self.terminal.snapshot(include_output=False)})

    async def _run_chat(
        self,
        rid: str,
        messages: list[Any],
        voice_call: bool = False,
        computer_use: bool = False,
        conv_id: str = "",
        conv_title: str = "",
    ) -> None:
        parts: list[str] = []
        reasoning_parts: list[str] = []
        server_tool_calls: list[dict[str, Any]] = []
        annotations: list[dict[str, Any]] = []
        metrics = StreamMetrics()
        last_stats_at = 0.0
        sent_live_stats = False
        await self.send({"type": "chat_start", "request_id": rid})
        initial_cfg = self.store.get()
        if str(initial_cfg.get("agent_engine") or "").strip():
            await self._run_agent_chat(rid, messages, voice_call, conv_id, conv_title, initial_cfg)
            return
        if computer_use:
            await self._run_computer_chat(rid, messages, voice_call, conv_id, conv_title)
            return
        try:
            cfg = self.store.get()
            addenda = [VOICE_CALL_ADDENDUM] if voice_call else []
            cfg = {
                **cfg,
                "system_prompt": compose_system_prompt(cfg, self.memory_store, self.persona_store, addenda),
            }
            # Web search uses DeepSeek's official server-side tool; the model
            # decides whether to search and executes it remotely.  Never mix it
            # with computer-use function tools (not yet supported by DeepSeek).
            use_web_search = bool(cfg.get("web_search_enabled", True)) and web_search_available(cfg)

            async def emit_live_stats() -> None:
                nonlocal last_stats_at, sent_live_stats
                now = time.perf_counter()
                if sent_live_stats and now - last_stats_at < 0.12:
                    return
                last_stats_at = now
                sent_live_stats = True
                await self.send({"type": "chat_stats", "request_id": rid, **metrics.snapshot(now)})

            metrics.start_round()
            try:
                async for event in self.llm.chat_stream(messages, cfg, web_search=use_web_search):
                    etype = event.get("type")
                    if etype == "content":
                        text = str(event.get("text") or "")
                        if text:
                            parts.append(text)
                            metrics.add_output(text)
                            await self.send({"type": "chat_delta", "request_id": rid, "content": text})
                            await emit_live_stats()
                    elif etype == "reasoning":
                        text = str(event.get("text") or "")
                        if text:
                            reasoning_parts.append(text)
                            metrics.add_output(text)
                            await self.send({"type": "chat_delta", "request_id": rid, "reasoning": text})
                            await emit_live_stats()
                    elif etype == "usage":
                        usage = event.get("usage")
                        metrics.update_usage(usage)
                        await self.send(
                            {
                                "type": "chat_usage",
                                "request_id": rid,
                                "usage": usage,
                                "stats": metrics.snapshot(),
                            }
                        )
                        last_stats_at = time.perf_counter()
                        sent_live_stats = True
                    elif etype == "server_tool_event":
                        stage = str(event.get("event") or "")
                        if stage in ("call_started", "call_completed"):
                            payload: dict[str, Any] = {
                                "type": "web_search",
                                "request_id": rid,
                                "stage": stage,
                                "call": event.get("call") or {},
                            }
                            if event.get("step") is not None:
                                payload["step"] = event.get("step")
                            await self.send(payload)
                    elif etype == "server_tool_result":
                        server_tool_calls = event.get("server_tool_calls") or []
                        annotations = event.get("annotations") or []
                    elif etype == "done":
                        break
            finally:
                metrics.end_round()
            final_stats = metrics.snapshot(final=True)
            done_payload: dict[str, Any] = {
                "type": "chat_done",
                "request_id": rid,
                "content": "".join(parts),
                "reasoning": "".join(reasoning_parts),
                "stats": final_stats,
            }
            if server_tool_calls:
                done_payload["server_tool_calls"] = server_tool_calls
            if annotations:
                done_payload["annotations"] = annotations
            await self.send(done_payload)
            self._schedule_memory(
                rid,
                messages,
                "".join(parts),
                conv_id,
                conv_title,
                auto_capture=True,
            )
        except asyncio.CancelledError:
            await self.send(
                {
                    "type": "chat_cancelled",
                    "request_id": rid,
                    "content": "".join(parts),
                    "reasoning": "".join(reasoning_parts),
                }
            )
        except LLMError as exc:
            await self.send({"type": "chat_error", "request_id": rid, "message": exc.message, "code": exc.code})
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected chat error")
            await self.send({"type": "chat_error", "request_id": rid, "message": f"对话出现异常：{exc}", "code": "internal_error"})

    # ------------------------------------------------ external agent chat
    async def _run_agent_chat(
        self,
        rid: str,
        messages: list[Any],
        voice_call: bool = False,
        conv_id: str = "",
        conv_title: str = "",
        cfg: dict[str, Any] | None = None,
    ) -> None:
        cfg = cfg if isinstance(cfg, dict) else self.store.get()
        engine = str(cfg.get("agent_engine") or "").strip()
        preset = PRESET_BY_ID.get(engine)
        label = str(preset["name"]) if preset else (engine or "外部 Agent")
        parts: list[str] = []
        err_parts: list[str] = []
        started = time.perf_counter()
        first_delta_at: float | None = None
        proc: asyncio.subprocess.Process | None = None
        pump_tasks: list[asyncio.Task] = []

        await self.send(
            {
                "type": "chat_model",
                "request_id": rid,
                "model": label,
                "thinking": False,
                "agent_engine": engine,
            }
        )
        prompt = _latest_user_text(messages)
        if not prompt:
            await self.send(
                {
                    "type": "chat_error",
                    "request_id": rid,
                    "message": "没有可发送给外部 Agent 的文本内容。",
                    "code": "bad_request",
                }
            )
            return
        try:
            info = build_chat_command(engine, cfg, prompt)
        except AgentError as exc:
            await self.send({"type": "chat_error", "request_id": rid, "message": str(exc), "code": "agent_unavailable"})
            return

        try:
            proc = await asyncio.create_subprocess_exec(
                *info["argv"],
                cwd=info["cwd"],
                env=info["env"],
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as exc:
            await self.send(
                {
                    "type": "chat_error",
                    "request_id": rid,
                    "message": f"无法启动外部 Agent（{label}）：{exc}",
                    "code": "agent_start_failed",
                }
            )
            return

        async def pump_stream(reader: asyncio.StreamReader, kind: str) -> None:
            nonlocal first_delta_at
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = await reader.read(2048)
                if not chunk:
                    break
                text = clean_agent_text(decoder.decode(chunk))
                if not text:
                    continue
                if kind == "stdout":
                    if first_delta_at is None:
                        first_delta_at = time.perf_counter()
                    parts.append(text)
                    await self.send({"type": "chat_delta", "request_id": rid, "content": text})
                else:
                    err_parts.append(text)
            tail = clean_agent_text(decoder.decode(b"", final=True))
            if tail:
                if kind == "stdout":
                    if first_delta_at is None:
                        first_delta_at = time.perf_counter()
                    parts.append(tail)
                    await self.send({"type": "chat_delta", "request_id": rid, "content": tail})
                else:
                    err_parts.append(tail)

        try:
            pump_tasks = [
                asyncio.create_task(pump_stream(proc.stdout, "stdout")),
                asyncio.create_task(pump_stream(proc.stderr, "stderr")),
            ]
            try:
                returncode = await asyncio.wait_for(proc.wait(), timeout=info["timeout_sec"])
            except asyncio.TimeoutError:
                terminate_process_tree(proc)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except Exception:
                    pass
                for task in pump_tasks:
                    task.cancel()
                await asyncio.gather(*pump_tasks, return_exceptions=True)
                await self.send(
                    {
                        "type": "chat_error",
                        "request_id": rid,
                        "message": f"{label} 执行超时（{int(info['timeout_sec'])} 秒），已终止进程。",
                        "code": "agent_timeout",
                    }
                )
                return
            try:
                await asyncio.wait_for(asyncio.gather(*pump_tasks), timeout=8)
            except asyncio.TimeoutError:
                for task in pump_tasks:
                    task.cancel()

            content = "".join(parts).strip()
            stderr_text = clean_agent_text("".join(err_parts)).strip()
            if returncode != 0:
                excerpt = stderr_text[-800:] if stderr_text else ""
                message = f"{label} 执行失败（退出码 {returncode}）" + (f"：{excerpt}" if excerpt else "。")
                await self.send({"type": "chat_error", "request_id": rid, "message": message, "code": "agent_failed"})
                return
            if not content:
                content = stderr_text or f"{label} 已完成任务，但没有返回文本输出。"
                parts.append(content)
                await self.send({"type": "chat_delta", "request_id": rid, "content": content})
            elapsed_ms = int(round((time.perf_counter() - started) * 1000))
            ttft_ms = int(round(((first_delta_at or time.perf_counter()) - started) * 1000))
            await self.send(
                {
                    "type": "chat_done",
                    "request_id": rid,
                    "content": content,
                    "reasoning": "",
                    "stats": {
                        "elapsed_ms": elapsed_ms,
                        "gen_ms": elapsed_ms,
                        "ttft_ms": ttft_ms,
                        "output_chars": len(content),
                        "output_tokens": 0,
                        "tokens_per_sec": 0,
                        "speed_source": "none",
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "reasoning_tokens": 0,
                        "total_tokens": 0,
                        "cache_hit_tokens": 0,
                        "cache_miss_tokens": 0,
                        "cache_total_tokens": 0,
                        "cache_hit_rate": None,
                        "has_cache_data": False,
                        "rounds": 1,
                        "final": True,
                    },
                }
            )
            self._schedule_memory(rid, messages, content, conv_id, conv_title, auto_capture=False)
        except asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                terminate_process_tree(proc)
            for task in pump_tasks:
                task.cancel()
            if pump_tasks:
                await asyncio.gather(*pump_tasks, return_exceptions=True)
            await self.send(
                {
                    "type": "chat_cancelled",
                    "request_id": rid,
                    "content": "".join(parts).strip(),
                    "reasoning": "",
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("External agent chat failed")
            await self.send(
                {
                    "type": "chat_error",
                    "request_id": rid,
                    "message": f"外部 Agent 出现异常：{exc}",
                    "code": "internal_error",
                }
            )
        finally:
            if proc is not None and proc.returncode is None:
                terminate_process_tree(proc)
            for task in pump_tasks:
                if not task.done():
                    task.cancel()

    # ----------------------------------------------- global memory capture
    def _schedule_memory(
        self,
        rid: str,
        messages: list[Any],
        assistant_text: str,
        conv_id: str,
        conv_title: str,
        auto_capture: bool,
    ) -> None:
        if self.memory_store is None:
            return
        try:
            cfg = self.store.get()
            if not cfg.get("memory_enabled", True):
                return
            user_text = _latest_user_text(messages)
            if not user_text:
                return
            explicit = extract_explicit_memory(user_text)
            if not explicit:
                if not auto_capture or not cfg.get("memory_auto_capture", True):
                    return
                if len(user_text.strip()) < 5 or not assistant_text.strip():
                    return
            self._register(
                f"memory:{rid}",
                self._finalize_memory(rid, user_text, assistant_text, conv_id, conv_title, auto_capture),
            )
        except Exception:
            logger.debug("Could not schedule memory capture", exc_info=True)

    async def _finalize_memory(
        self,
        rid: str,
        user_text: str,
        assistant_text: str,
        conv_id: str,
        conv_title: str,
        auto_capture: bool,
    ) -> None:
        """Persist explicit memories and (optionally) LLM-distilled automatic memories."""
        if self.memory_store is None:
            return
        try:
            live = self.store.get()
            if not live.get("memory_enabled", True):
                return
            added: list[str] = []
            updated: list[str] = []
            removed: list[str] = []
            explicit = extract_explicit_memory(user_text)
            if explicit:
                try:
                    rec = self.memory_store.add(
                        explicit,
                        category="其他",
                        source="explicit",
                        conversation_id=conv_id,
                        conversation_title=conv_title,
                    )
                    added.append(rec["content"])
                except MemoryStoreError:
                    pass
            elif auto_capture and live.get("memory_auto_capture", True) and assistant_text.strip():
                existing = self.memory_store.list()
                prompt = build_memory_extraction_prompt(user_text, assistant_text, existing)
                ex_cfg = {
                    **live,
                    "system_prompt": MEMORY_EXTRACTION_SYSTEM_PROMPT,
                    "temperature": 0.2,
                    "thinking": False,
                }
                chunks: list[str] = []
                try:
                    async for event in self.llm.chat_stream([{"role": "user", "content": prompt}], ex_cfg):
                        etype = event.get("type")
                        if etype == "content":
                            chunks.append(str(event.get("text") or ""))
                        elif etype == "done":
                            break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.debug("Memory extraction skipped: %s", exc)
                    chunks = []
                ops = parse_memory_ops("".join(chunks))
                if ops:
                    res = self.memory_store.apply_ops(ops, conversation_id=conv_id, conversation_title=conv_title)
                    added.extend(res["added"])
                    updated.extend(res["updated"])
                    removed.extend(res["removed"])
            if added or updated or removed:
                await self.send(
                    {
                        "type": "memory_updated",
                        "request_id": rid,
                        "memories": self.memory_store.list(),
                        "stats": self.memory_store.stats(),
                        "added": added,
                        "updated": updated,
                        "removed": removed,
                    }
                )
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - memory must never break chatting
            logger.debug("Memory finalize failed", exc_info=True)

    # ------------------------------------------------------- computer mode
    def _shot_event(self, rid: str, shot: dict[str, Any], caption: str) -> dict[str, Any]:
        return {
            "type": "computer_screenshot",
            "request_id": rid,
            "data_url": shot.get("data_url"),
            "width": shot.get("width"),
            "height": shot.get("height"),
            "display": shot.get("display"),
            "display_count": shot.get("display_count"),
            "display_width": shot.get("display_width"),
            "display_height": shot.get("display_height"),
            "display_left": shot.get("display_left"),
            "display_top": shot.get("display_top"),
            "cursor": shot.get("cursor"),
            "mice": shot.get("mice") or [],
            "caption": caption,
        }

    async def _observe_computer(
        self,
        window: str | None = None,
        query: str | None = None,
        max_elements: Any = 60,
    ) -> dict[str, Any] | None:
        fn = getattr(self.computer, "observe", None)
        if not callable(fn):
            return None
        try:
            try:
                obs = await asyncio.to_thread(fn, window=window, query=query, max_elements=max_elements)
            except TypeError:
                obs = await asyncio.to_thread(fn)
            return obs if isinstance(obs, dict) else None
        except Exception:
            return None

    async def _settle_and_observe(self, prev_sig: str, max_wait: float, window: str | None = None) -> dict[str, Any] | None:
        """Adaptive post-action UI settle: return once the tree changes and stabilizes."""
        obs = await self._observe_computer(window=window)
        if not (isinstance(obs, dict) and obs.get("ok")):
            return obs
        last_sig = str(obs.get("signature") or "")
        seen_change = (not prev_sig) or last_sig != prev_sig
        deadline = time.monotonic() + max(0.08, float(max_wait))
        while time.monotonic() < deadline:
            await asyncio.sleep(0.05)
            nxt = await self._observe_computer(window=window)
            if not (isinstance(nxt, dict) and nxt.get("ok")):
                return nxt or obs
            sig = str(nxt.get("signature") or "")
            if sig != prev_sig:
                seen_change = True
            stable = sig == last_sig
            obs = nxt
            last_sig = sig
            if seen_change and stable:
                return nxt
        return obs

    async def _call_computer_tool(self, name: str, args: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
        if name == "screenshot":
            try:
                return await asyncio.to_thread(self.computer.screenshot, display=args.get("display", 1))
            except Exception as exc:  # pragma: no cover - defensive
                return {"ok": False, "error": str(exc)}
        if name == "observe":
            raw_window = args.get("window")
            raw_query = args.get("query")
            obs = await self._observe_computer(
                window=raw_window.strip() if isinstance(raw_window, str) and raw_window.strip() else None,
                query=raw_query.strip() if isinstance(raw_query, str) and raw_query.strip() else None,
                max_elements=args.get("max_elements", 60),
            )
            return obs if isinstance(obs, dict) else {"ok": False, "error": "当前环境不支持界面结构观察，请使用 screenshot 截图。"}
        if name == "terminal_run":
            if not cfg.get("terminal_ai_enabled", True):
                return {"ok": False, "error": "用户已在设置中关闭了 AI 终端工具。"}
            command = args.get("command")
            if not isinstance(command, str) or not command.strip():
                command = args.get("cmd")
            timeout_raw = args.get("timeout")
            if timeout_raw is None:
                timeout_raw = cfg.get("terminal_timeout_sec", 120)
            try:
                timeout_val = max(5.0, min(1800.0, float(timeout_raw)))
            except (TypeError, ValueError):
                timeout_val = 120.0
            try:
                return await self.terminal.run_command(command, timeout=timeout_val)
            except Exception as exc:  # pragma: no cover - defensive
                return {"ok": False, "error": f"终端执行异常：{exc}"}
        try:
            return await asyncio.to_thread(self.computer.execute, name, args)
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False, "error": str(exc)}

    async def _run_computer_chat(
        self,
        rid: str,
        messages: list[Any],
        voice_call: bool = False,
        conv_id: str = "",
        conv_title: str = "",
    ) -> None:
        parts: list[str] = []
        reasoning_parts: list[str] = []
        metrics = StreamMetrics()
        last_stats_at = 0.0
        sent_live_stats = False
        computer_started = False
        mouse_events_on = {"active": False}

        async def emit_live_stats() -> None:
            nonlocal last_stats_at, sent_live_stats
            now = time.perf_counter()
            if sent_live_stats and now - last_stats_at < 0.12:
                return
            last_stats_at = now
            sent_live_stats = True
            await self.send({"type": "chat_stats", "request_id": rid, **metrics.snapshot(now)})

        def stop_mouse_events() -> None:
            mouse_events_on["active"] = False
            if hasattr(self.computer, "set_mouse_listener"):
                try:
                    self.computer.set_mouse_listener(None)
                except Exception:
                    pass

        try:
            cfg = self.store.get()
            addenda: list[str] = []
            if voice_call:
                addenda.append(VOICE_CALL_ADDENDUM)
            addenda.append(COMPUTER_USE_ADDENDUM)
            cfg = {
                **cfg,
                "system_prompt": compose_system_prompt(cfg, self.memory_store, self.persona_store, addenda),
            }
            cfg, switched = ensure_vision_cfg(cfg)
            if switched:
                await self.send(
                    {
                        "type": "chat_model",
                        "request_id": rid,
                        "model": cfg["model"],
                        "thinking": bool(cfg.get("thinking")),
                        "notice": f"当前模型不支持看图，已自动切换到 DeepSeek V4.1 Flash（{cfg['model']}）。",
                    }
                )
            avail_ok, avail_err = self.computer.availability()
            if not avail_ok:
                await self.send(
                    {
                        "type": "chat_error",
                        "request_id": rid,
                        "message": avail_err or "电脑模式当前不可用。",
                        "code": "computer_unavailable",
                    }
                )
                return

            history = _clean_plain_history(messages)
            max_steps = self.max_computer_steps
            await self.send({"type": "computer_start", "request_id": rid, "max_steps": max_steps})
            computer_started = True
            try:
                if hasattr(self.computer, "begin_mouse_session"):
                    self.computer.begin_mouse_session()
                if hasattr(self.computer, "set_mouse_listener"):
                    loop = asyncio.get_running_loop()

                    def _on_mouse_state(payload: dict[str, Any]) -> None:
                        if not mouse_events_on["active"]:
                            return
                        try:
                            data = payload if isinstance(payload, dict) else {}
                            asyncio.run_coroutine_threadsafe(
                                self.send({"type": "mouse_state", "request_id": rid, **data}),
                                loop,
                            )
                        except Exception:
                            pass

                    self.computer.set_mouse_listener(_on_mouse_state)
                    mouse_events_on["active"] = True
            except Exception:
                pass

            shot = await asyncio.to_thread(self.computer.screenshot)
            if not shot.get("ok"):
                raise LLMError(f"无法截取屏幕：{shot.get('error') or '未知错误'}", "computer_error")
            await self.send(self._shot_event(rid, shot, "当前屏幕"))
            initial_obs = await self._observe_computer()
            history.append(
                _computer_observation_message(shot, initial_obs, "这是用户电脑的当前画面（初始观察）。")
            )
            has_observe = callable(getattr(self.computer, "observe", None))
            last_sig = (
                str(initial_obs.get("signature") or "")
                if isinstance(initial_obs, dict) and initial_obs.get("ok")
                else ""
            )
            observe_target: str | None = None

            step_counter = 0
            rounds = 0
            force_final = False
            while True:
                request_messages = _prune_old_screenshots(history, keep=2)
                if force_final:
                    tools = None
                elif cfg.get("terminal_ai_enabled", True):
                    tools = COMPUTER_TOOLS
                else:
                    tools = [
                        t
                        for t in COMPUTER_TOOLS
                        if str((t.get("function") or {}).get("name") or "") != "terminal_run"
                    ]
                turn_content: list[str] = []
                turn_reasoning: list[str] = []
                turn_tool_calls: list[dict[str, Any]] = []
                metrics.start_round()
                try:
                    async for event in self.llm.chat_stream(
                        request_messages,
                        cfg,
                        tools=tools,
                        allow_multimodal=True,
                    ):
                        etype = event.get("type")
                        if etype == "content":
                            text = str(event.get("text") or "")
                            if text:
                                turn_content.append(text)
                                parts.append(text)
                                metrics.add_output(text)
                                await self.send({"type": "chat_delta", "request_id": rid, "content": text})
                                await emit_live_stats()
                        elif etype == "reasoning":
                            text = str(event.get("text") or "")
                            if text:
                                turn_reasoning.append(text)
                                reasoning_parts.append(text)
                                metrics.add_output(text)
                                await self.send({"type": "chat_delta", "request_id": rid, "reasoning": text})
                                await emit_live_stats()
                        elif etype == "usage":
                            usage = event.get("usage")
                            metrics.update_usage(usage)
                            await self.send(
                                {
                                    "type": "chat_usage",
                                    "request_id": rid,
                                    "usage": usage,
                                    "stats": metrics.snapshot(),
                                }
                            )
                            last_stats_at = time.perf_counter()
                            sent_live_stats = True
                        elif etype == "tool_calls":
                            turn_tool_calls.extend(event.get("tool_calls") or [])
                        elif etype == "done":
                            break
                finally:
                    metrics.end_round()

                if force_final or not turn_tool_calls:
                    break
                valid_calls = [
                    c
                    for c in turn_tool_calls
                    if isinstance(c, dict)
                    and isinstance(c.get("function"), dict)
                    and str(c["function"].get("name") or "").strip()
                ]
                if not valid_calls:
                    break
                stamp = int(time.time() * 1000)
                for idx, call in enumerate(valid_calls):
                    if not call.get("id"):
                        call["id"] = f"call_{step_counter + idx}_{stamp}"
                    call.setdefault("type", "function")

                assistant_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": "".join(turn_content) if turn_content else None,
                    "tool_calls": valid_calls,
                }
                if cfg.get("thinking"):
                    # DeepSeek requires the full reasoning_content passed back for
                    # tool-calling turns while thinking mode is enabled.
                    assistant_msg["reasoning_content"] = "".join(turn_reasoning)
                history.append(assistant_msg)

                last_shot: dict[str, Any] | None = None
                round_tools: list[str] = []
                round_observe: dict[str, Any] | None = None
                for call in valid_calls:
                    fn = call["function"]
                    name = str(fn.get("name") or "").strip()
                    args, parse_err = parse_tool_arguments(fn.get("arguments"))
                    step_counter += 1
                    step_id = f"step-{step_counter}"
                    provisional_title = _tool_title(name, args or {})
                    await self.send(
                        {
                            "type": "computer_step",
                            "request_id": rid,
                            "step": {
                                "id": step_id,
                                "index": step_counter,
                                "tool": name,
                                "title": provisional_title,
                                "status": "running",
                            },
                        }
                    )
                    t0 = time.perf_counter()
                    if parse_err:
                        result: dict[str, Any] = {"ok": False, "error": parse_err}
                    elif name == "computer_batch":
                        batch_steps, batch_err = expand_batch_steps((args or {}).get("steps"))
                        if batch_err or batch_steps is None:
                            result = {"ok": False, "error": batch_err or "批量参数无效"}
                        else:
                            sub_results: list[dict[str, Any]] = []
                            failed_step = 0
                            first_error = ""
                            for si, (sub_name, sub_args) in enumerate(batch_steps, start=1):
                                sub_res = await self._call_computer_tool(sub_name, sub_args, cfg)
                                sub_ok = bool(sub_res.get("ok"))
                                sub_results.append(
                                    {
                                        "step": si,
                                        "tool": sub_name,
                                        "ok": sub_ok,
                                        "summary": str(
                                            sub_res.get("summary") or sub_res.get("error") or ("完成" if sub_ok else "失败")
                                        )[:80],
                                    }
                                )
                                if not sub_ok:
                                    failed_step = si
                                    first_error = str(sub_res.get("error") or "操作失败")
                                    break
                                if sub_name in ("mouse_click", "type_text", "press_key") and si < len(batch_steps):
                                    await asyncio.sleep(0.04)
                            if failed_step:
                                result = {
                                    "ok": False,
                                    "error": f"批量操作第 {failed_step} 步失败：{first_error}",
                                    "results": sub_results,
                                }
                            else:
                                joined = " → ".join(str(r.get("summary") or "") for r in sub_results)
                                result = {
                                    "ok": True,
                                    "summary": f"批量完成 {len(batch_steps)} 步",
                                    "message": f"批量操作已完成（{len(batch_steps)} 步）：{joined}",
                                    "results": sub_results,
                                }
                        round_tools.append("computer_batch")
                    else:
                        result = await self._call_computer_tool(name, args or {}, cfg)
                        if name in ("launch_app", "focus_window") and result.get("ok"):
                            observe_target = None
                        if name == "observe" and result.get("ok"):
                            round_observe = result
                            raw_win = (args or {}).get("window")
                            if isinstance(raw_win, str) and raw_win.strip():
                                observe_target = raw_win.strip()
                            elif raw_win in (None, ""):
                                observe_target = None
                        else:
                            round_tools.append(name)
                    elapsed = int(round((time.perf_counter() - t0) * 1000))
                    ok = bool(result.get("ok"))
                    title = str(result.get("summary") or provisional_title) if ok else provisional_title
                    step_payload: dict[str, Any] = {
                        "id": step_id,
                        "index": step_counter,
                        "tool": name,
                        "title": title,
                        "status": "done" if ok else "error",
                        "elapsedMs": elapsed,
                    }
                    if not ok:
                        step_payload["detail"] = str(result.get("error") or "操作失败")
                    await self.send({"type": "computer_step", "request_id": rid, "step": step_payload})
                    history.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": format_result_for_model(result),
                        }
                    )
                    if name == "screenshot" and ok and result.get("data_url"):
                        last_shot = result

                rounds += 1
                ui_changed = any(t in _UI_ACTION_TOOLS for t in round_tools)
                needs_settle = ui_changed and any(t != "wait" for t in round_tools)
                launch_like = any(t in ("launch_app", "focus_window") for t in round_tools)
                if needs_settle and has_observe and last_sig:
                    obs = await self._settle_and_observe(
                        last_sig,
                        0.95 if launch_like else 0.22,
                        window=observe_target,
                    )
                elif round_observe is not None and not ui_changed:
                    obs = round_observe
                else:
                    obs = await self._observe_computer(window=observe_target) if has_observe else None

                if last_shot is not None and not ui_changed:
                    shot = last_shot
                elif not ui_changed and isinstance(shot, dict) and shot.get("ok"):
                    pass  # screen unchanged; reuse last screenshot to save capture time
                else:
                    shot = await asyncio.to_thread(self.computer.screenshot)
                    if not shot.get("ok"):
                        raise LLMError(f"无法截取屏幕：{shot.get('error') or '未知错误'}", "computer_error")
                await self.send(self._shot_event(rid, shot, "操作后屏幕"))
                if round_observe is not None and not ui_changed:
                    history.append(
                        {
                            "role": "user",
                            "content": (
                                "[系统提示] 界面观察已刷新，请直接使用上面工具结果中的最新元素引用继续操作；"
                                "需要看真实画面时可调用 screenshot。"
                            ),
                        }
                    )
                else:
                    history.append(
                        _computer_observation_message(shot, obs, "以上工具已执行完毕。这是操作后的最新界面观察。")
                    )
                if isinstance(obs, dict) and obs.get("ok"):
                    last_sig = str(obs.get("signature") or "")

                if rounds >= max_steps:
                    history.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "text",
                                    "text": (
                                        f"[系统提示] 已达到最大操作步数（{max_steps}），请不要再调用任何工具，"
                                        "直接用中文简要总结目前完成的操作和当前状态，并告诉用户可以继续提出下一步。"
                                    ),
                                }
                            ],
                        }
                    )
                    force_final = True

            content = "".join(parts).strip()
            reasoning = "".join(reasoning_parts)
            if not content and step_counter > 0:
                content = "已完成操作。"
                parts.append(content)
                await self.send({"type": "chat_delta", "request_id": rid, "content": content})
            stop_mouse_events()
            await self.send({"type": "computer_end", "request_id": rid, "status": "done", "steps": step_counter})
            await self.send(
                {
                    "type": "chat_done",
                    "request_id": rid,
                    "content": content,
                    "reasoning": reasoning,
                    "stats": metrics.snapshot(final=True),
                }
            )
            # Computer transcripts are noisy and screen-sensitive: only explicit
            # "记住：…" commands are persisted, never automatic extraction.
            self._schedule_memory(rid, messages, content, conv_id, conv_title, auto_capture=False)
        except asyncio.CancelledError:
            stop_mouse_events()
            try:
                self.computer.release_all()
            except Exception:
                pass
            if computer_started:
                await self.send({"type": "computer_end", "request_id": rid, "status": "cancelled"})
            await self.send(
                {
                    "type": "chat_cancelled",
                    "request_id": rid,
                    "content": "".join(parts),
                    "reasoning": "".join(reasoning_parts),
                }
            )
        except LLMError as exc:
            stop_mouse_events()
            if computer_started:
                await self.send({"type": "computer_end", "request_id": rid, "status": "error", "error": exc.message})
            await self.send({"type": "chat_error", "request_id": rid, "message": exc.message, "code": exc.code})
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected computer chat error")
            stop_mouse_events()
            try:
                self.computer.release_all()
            except Exception:
                pass
            if computer_started:
                await self.send({"type": "computer_end", "request_id": rid, "status": "error", "error": str(exc)})
            await self.send(
                {
                    "type": "chat_error",
                    "request_id": rid,
                    "message": f"电脑模式出现异常：{exc}",
                    "code": "internal_error",
                }
            )

    async def _run_tts(self, rid: str, text: str, msg: dict[str, Any]) -> None:
        await self.send({"type": "tts_start", "request_id": rid})
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        cancel_event = threading.Event()

        def emit(item: tuple) -> None:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:
                pass

        try:
            cfg = self.store.get()
            voice_id = str(msg.get("voice_id") or cfg["voice_id"])
            try:
                speed = float(msg.get("speed") if msg.get("speed") is not None else cfg["voice_speed"])
            except (TypeError, ValueError):
                speed = float(cfg["voice_speed"])
            instruction_override = msg.get("instruction") if isinstance(msg.get("instruction"), str) else None
            style_id = msg.get("style") if isinstance(msg.get("style"), str) else cfg.get("voice_style", "natural")

            def worker() -> None:
                try:
                    mode = str(cfg.get("tts_engine") or "breeze")
                    if mode in ("api", "system"):
                        audio, _media_type = _synthesize_api_or_system(text, cfg, speed, cancel_event)
                        if cancel_event.is_set():
                            return
                        duration = wav_duration_seconds(audio)
                        if duration is None:
                            duration = max(0.3, len(text.strip()) / max(0.6, 4.0 * speed))
                        emit(("chunk", 0, audio, float(duration)))
                        emit(("done",))
                        return
                    params = _prepare_tts_call(
                        self.engine,
                        self.custom_store,
                        voice_id,
                        instruction_override,
                        cfg,
                        style_id,
                    )
                    for seq, wav, duration in self.engine.stream_wav_chunks(
                        text,
                        params["voice_id"],
                        speed,
                        instruction=params["instruction"],
                        custom_instruction=params["custom_instruction"],
                        style=params["style"],
                        cancel_event=cancel_event,
                        saved_voice_id=params["saved_voice_id"],
                        split_chars=int(cfg.get("tts_input_chars") or 300),
                    ):
                        if cancel_event.is_set():
                            break
                        emit(("chunk", seq, wav, duration))
                    else:
                        if not cancel_event.is_set():
                            emit(("done",))
                            return
                    if not cancel_event.is_set():
                        emit(("done",))
                except (EngineError, CustomVoiceError) as exc:
                    emit(("error", str(exc)))
                except Exception as exc:  # pragma: no cover - defensive
                    logger.exception("Unexpected TTS worker error")
                    emit(("error", f"语音合成出现异常：{exc}"))
                finally:
                    emit(("worker_exit",))

            threading.Thread(target=worker, name="tts-stream", daemon=True).start()
            while True:
                item = await queue.get()
                kind = item[0]
                if kind == "chunk":
                    _, seq, wav, duration = item
                    await self.send(
                        {
                            "type": "tts_chunk",
                            "request_id": rid,
                            "seq": seq,
                            "text": "",
                            "wav": base64.b64encode(wav).decode("ascii"),
                            "duration_ms": int(round(duration * 1000)),
                        }
                    )
                elif kind == "error":
                    await self.send({"type": "tts_error", "request_id": rid, "message": item[1]})
                    return
                elif kind == "done":
                    await self.send({"type": "tts_done", "request_id": rid})
                    return
                elif kind == "worker_exit":
                    # Worker ended without a terminal event (e.g. cancelled); close quietly.
                    await self.send({"type": "tts_done", "request_id": rid})
                    return
        except asyncio.CancelledError:
            cancel_event.set()
            await self.send({"type": "tts_cancelled", "request_id": rid})
        except EngineError as exc:
            cancel_event.set()
            await self.send({"type": "tts_error", "request_id": rid, "message": str(exc)})
        except Exception as exc:  # pragma: no cover - defensive
            cancel_event.set()
            logger.exception("Unexpected TTS error")
            await self.send({"type": "tts_error", "request_id": rid, "message": f"语音合成出现异常：{exc}"})

    async def close(self) -> None:
        self.closed = True
        if self._terminal_loop is not None:
            try:
                self.terminal.set_emitter(None, None)
            except Exception:
                pass
            self._terminal_loop = None
        tasks = list(self.tasks.values())
        self.tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


def create_app(
    store: ConfigStore,
    engine,
    llm: DeepSeekClient | None = None,
    token: str = "",
    start_engine: bool = True,
    computer=None,
    max_computer_steps: int = MAX_COMPUTER_STEPS,
    custom_store: CustomVoiceStore | None = None,
    memory_store: MemoryStore | None = None,
    persona_store: PersonaStore | None = None,
    terminal: TerminalManager | None = None,
    model_manager: LocalModelManager | None = None,
) -> FastAPI:
    llm = llm or DeepSeekClient()
    computer_backend = computer if computer is not None else WindowsComputer()
    if custom_store is None:
        custom_store = CustomVoiceStore(store.data_dir)
    store.set_custom_voice_ids(custom_store.ids())
    custom_store.set_on_change(store.set_custom_voice_ids)
    if memory_store is None:
        memory_store = MemoryStore(store.data_dir)
    if persona_store is None:
        persona_store = PersonaStore(store.data_dir)
    store.set_persona_ids(persona_store.ids())
    if terminal is None:
        base_terminal_cfg = store.get()
        terminal = TerminalManager(
            initial_shell=str(base_terminal_cfg.get("terminal_shell") or "powershell"),
            initial_cwd=str(base_terminal_cfg.get("terminal_cwd") or ""),
        )
        terminal.apply_config(base_terminal_cfg)

    def _configure_modes_for_current_config() -> None:
        _configure_engine_modes(engine, store.get())

    def _on_local_models_deployed(mode: str) -> None:
        """Hot-enable newly downloaded local models and switch speech engines to them."""
        reload_fn = getattr(engine, "reload_local_models", None)
        reloaded = reload_fn() if callable(reload_fn) else None
        if isinstance(reloaded, dict):
            availability = reloaded
        elif hasattr(engine, "local_models_status"):
            availability = engine.local_models_status()
        else:
            availability = {}
        current_cfg = store.get()
        patch: dict[str, Any] = {}
        if mode == "breeze_f16" and availability.get("tts"):
            if current_cfg.get("tts_model_quality") != "f16":
                patch["tts_model_quality"] = "f16"
            if str(current_cfg.get("tts_engine") or "") != "breeze":
                patch["tts_engine"] = "breeze"
        if availability.get("tts") and str(current_cfg.get("tts_engine") or "") != "breeze":
            patch["tts_engine"] = "breeze"
        if availability.get("asr") and mode in ("all", "sensevoice") and str(current_cfg.get("stt_engine") or "") != "local":
            patch["stt_engine"] = "local"
        if patch:
            store.update(patch)
        _configure_modes_for_current_config()

    if model_manager is None:
        model_manager = LocalModelManager(
            Path(engine.raw_models_dir) if hasattr(engine, "raw_models_dir") else Path(store.data_dir) / "local-models" / "models",
            Path(engine.raw_breeze_dir) if hasattr(engine, "raw_breeze_dir") else Path(store.data_dir) / "local-models" / "breeze",
            bundled=not bool(getattr(engine, "models_optional", False)),
            on_deployed=_on_local_models_deployed,
        )
    elif getattr(model_manager, "on_deployed", None) is None and hasattr(model_manager, "on_deployed"):
        model_manager.on_deployed = _on_local_models_deployed

    def _sync_soul() -> None:
        try:
            cfg = store.get()
            persona = persona_store.get(str(cfg.get("persona_id") or DEFAULT_PERSONA_ID))
            persona_store.export_soul(persona, str(cfg.get("system_prompt") or ""))
        except Exception:
            logger.debug("Could not export SOUL.md", exc_info=True)

    def _on_persona_change(ids) -> None:
        store.set_persona_ids(ids)
        _sync_soul()

    persona_store.set_on_change(_on_persona_change)
    _sync_soul()

    def _persona_limits() -> dict[str, Any]:
        return {
            "max_custom": MAX_PERSONAS,
            "max_name_chars": MAX_PERSONA_NAME,
            "max_tagline_chars": MAX_PERSONA_TAGLINE,
            "max_desc_chars": MAX_PERSONA_DESC,
            "max_prompt_chars": MAX_PERSONA_PROMPT,
            "max_style_chars": MAX_PERSONA_STYLE,
            "max_boundaries_chars": MAX_PERSONA_BOUNDARIES,
            "max_greeting_chars": MAX_PERSONA_GREETING,
        }

    def _memory_limits() -> dict[str, Any]:
        return {"max_items": MAX_MEMORIES, "max_chars": MAX_MEMORY_CHARS}

    def _config_response() -> dict[str, Any]:
        resp = store.response()
        resp["custom_voices"] = custom_store.list()
        resp["personas"] = persona_store.list()
        resp["persona_limits"] = _persona_limits()
        resp["persona_stats"] = persona_store.stats()
        resp["memories"] = memory_store.list()
        resp["memory_stats"] = memory_store.stats()
        resp["memory_categories"] = list(MEMORY_CATEGORIES)
        resp["memory_limits"] = _memory_limits()
        return resp

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_engine:
            if hasattr(engine, "configure_local"):
                _configure_engine_modes(engine, store.get())
            else:
                engine.start_loading()
        try:
            yield
        finally:
            close = getattr(engine, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # pragma: no cover - defensive
                    logger.exception("Failed to close speech engine cleanly")
            try:
                terminal.close()
            except Exception:  # pragma: no cover - defensive
                logger.exception("Failed to close terminal cleanly")

    app = FastAPI(title="VoiceChat Backend", version=APP_VERSION, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def token_guard(request: Request, call_next):
        if request.method != "OPTIONS" and token and request.url.path.startswith("/api"):
            supplied = request.headers.get("x-app-token", "")
            if not secrets.compare_digest(supplied, token):
                return JSONResponse({"detail": "未授权的本地请求"}, status_code=401)
        return await call_next(request)

    # -------------------------------------------------------------- health
    @app.get("/health")
    async def health():
        engine_status = _speech_status(engine.status(), store.get())
        if hasattr(engine, "local_models_status"):
            engine_status["local_models"] = engine.local_models_status()
        return {
            "status": "ok",
            "version": APP_VERSION,
            "engine": engine_status,
            "pid": os.getpid(),
            "time": time.time(),
        }

    # -------------------------------------------------------------- config
    @app.get("/api/config")
    async def get_config():
        return _config_response()

    @app.put("/api/config")
    async def put_config(patch: dict[str, Any] = Body(...)):
        try:
            store.update(patch)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _sync_soul()
        current_cfg = store.get()
        _configure_engine_modes(engine, current_cfg)
        try:
            terminal.apply_config(current_cfg)
        except Exception:
            logger.debug("Could not apply terminal config", exc_info=True)
        return _config_response()

    @app.delete("/api/config/api-key")
    async def delete_api_key():
        store.clear_api_key()
        return _config_response()

    # --------------------------------------------------------- custom voices
    def _custom_voice_limits() -> dict[str, Any]:
        return {
            "max_voices": MAX_CUSTOM_VOICES,
            "min_seconds": MIN_REF_SECONDS,
            "max_seconds": MAX_REF_SECONDS,
            "max_name_chars": MAX_NAME_CHARS,
            "max_desc_chars": MAX_DESC_CHARS,
        }

    @app.get("/api/voices/custom")
    async def list_custom_voices():
        return {"voices": custom_store.list(), "limits": _custom_voice_limits()}

    @app.post("/api/voices/custom")
    async def create_custom_voice(payload: dict[str, Any] = Body(...)):
        name = payload.get("name")
        wav_b64 = payload.get("wav_base64")
        if not isinstance(wav_b64, str) or not wav_b64:
            raise HTTPException(status_code=400, detail="缺少参考音频数据。")
        if len(wav_b64) > 24_000_000:
            raise HTTPException(status_code=413, detail="参考音频过大，请控制在 60 秒以内。")
        try:
            wav_bytes = base64.b64decode(wav_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="参考音频编码错误。") from exc
        ref_text = payload.get("ref_text") if isinstance(payload.get("ref_text"), str) else ""
        desc = payload.get("desc") if isinstance(payload.get("desc"), str) else ""
        source_filename = payload.get("source_filename")
        try:
            voice = await asyncio.to_thread(
                custom_store.add,
                name,
                wav_bytes,
                ref_text,
                desc,
                source_filename if isinstance(source_filename, str) else "",
                engine,
            )
        except CustomVoiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except EngineError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "ok": True,
            "voice": voice,
            "voices": custom_store.list(),
            "config": store.public(),
        }

    @app.delete("/api/voices/custom/{voice_id}")
    async def delete_custom_voice(voice_id: str):
        try:
            removed = await asyncio.to_thread(custom_store.remove, voice_id, engine)
        except CustomVoiceError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": removed["id"],
            "voices": custom_store.list(),
            "config": store.public(),
        }

    # ----------------------------------------------------- global memory
    @app.get("/api/memory")
    async def list_memory():
        return {
            "memories": memory_store.list(),
            "stats": memory_store.stats(),
            "categories": list(MEMORY_CATEGORIES),
            "limits": _memory_limits(),
        }

    @app.post("/api/memory")
    async def create_memory(payload: dict[str, Any] = Body(...)):
        try:
            record = memory_store.add(
                payload.get("content"),
                category=payload.get("category"),
                pinned=bool(payload.get("pinned", False)),
                source="manual",
            )
        except MemoryStoreError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "memory": record,
            "memories": memory_store.list(),
            "stats": memory_store.stats(),
        }

    @app.delete("/api/memory")
    async def clear_memory():
        count = memory_store.clear()
        return {
            "ok": True,
            "deleted": count,
            "memories": memory_store.list(),
            "stats": memory_store.stats(),
        }

    @app.put("/api/memory/{memory_id}")
    async def update_memory(memory_id: str, patch: dict[str, Any] = Body(...)):
        try:
            record = memory_store.update(memory_id, patch)
        except MemoryStoreError as exc:
            status = 404 if "找不到" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        return {
            "ok": True,
            "memory": record,
            "memories": memory_store.list(),
            "stats": memory_store.stats(),
        }

    @app.delete("/api/memory/{memory_id}")
    async def delete_memory(memory_id: str):
        try:
            removed = memory_store.remove(memory_id)
        except MemoryStoreError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": removed["id"],
            "memories": memory_store.list(),
            "stats": memory_store.stats(),
        }

    # -------------------------------------------------------- personas
    @app.get("/api/personas")
    async def list_personas():
        return {
            "personas": persona_store.list(),
            "active_id": store.get().get("persona_id", DEFAULT_PERSONA_ID),
            "limits": _persona_limits(),
            "stats": persona_store.stats(),
        }

    @app.post("/api/personas")
    async def create_persona(payload: dict[str, Any] = Body(...)):
        try:
            created = persona_store.add(payload)
        except PersonaError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "persona": created,
            "personas": persona_store.list(),
            "active_id": store.get().get("persona_id", DEFAULT_PERSONA_ID),
        }

    @app.put("/api/personas/{persona_id}")
    async def update_persona(persona_id: str, payload: dict[str, Any] = Body(...)):
        try:
            updated = persona_store.update(persona_id, payload)
        except PersonaError as exc:
            status = 404 if "找不到" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        return {
            "ok": True,
            "persona": updated,
            "personas": persona_store.list(),
            "active_id": store.get().get("persona_id", DEFAULT_PERSONA_ID),
        }

    @app.delete("/api/personas/{persona_id}")
    async def delete_persona(persona_id: str):
        try:
            removed = persona_store.remove(persona_id)
        except PersonaError as exc:
            status = 404 if "找不到" in str(exc) else 400
            raise HTTPException(status_code=status, detail=str(exc)) from exc
        return {
            "ok": True,
            "deleted": removed["id"],
            "personas": persona_store.list(),
            "active_id": store.get().get("persona_id", DEFAULT_PERSONA_ID),
            "config": store.public(),
        }

    @app.get("/api/voices/system")
    async def api_system_voices():
        try:
            return await asyncio.to_thread(system_tts_info)
        except EngineError as exc:
            return {"ok": False, "voices": [], "default_voice": "", "message": str(exc)}

    # ----------------------------------------------------------------- ASR
    @app.post("/api/asr")
    async def api_asr(payload: dict[str, Any] = Body(...)):
        b64 = payload.get("wav_base64")
        if not isinstance(b64, str) or not b64:
            raise HTTPException(status_code=400, detail="缺少录音数据")
        if len(b64) > 24_000_000:
            raise HTTPException(status_code=413, detail="录音数据过大")
        try:
            wav_bytes = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="录音数据编码错误") from exc
        cfg = store.get()
        language = payload.get("language") or cfg["asr_language"]
        t0 = time.perf_counter()
        try:
            text = await asyncio.to_thread(_transcribe_with_cfg, cfg, engine, wav_bytes, language)
        except EngineError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "text": text,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
            "engine": cfg.get("stt_engine", "local"),
        }

    # ----------------------------------------------------------------- TTS
    @app.post("/api/tts")
    async def api_tts(payload: dict[str, Any] = Body(...)):
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail="缺少要朗读的文本")
        if len(text) > 6000:
            raise HTTPException(status_code=400, detail="文本过长")
        draft = payload.get("draft")
        cfg = _build_draft_cfg(draft) if isinstance(draft, dict) else store.get()
        voice_id = str(payload.get("voice_id") or cfg["voice_id"])
        try:
            speed = float(payload.get("speed") if payload.get("speed") is not None else cfg["voice_speed"])
        except (TypeError, ValueError):
            speed = float(cfg.get("voice_speed", 1.0))
        instruction = payload.get("instruction") if isinstance(payload.get("instruction"), str) else None
        style_id = payload.get("style") if isinstance(payload.get("style"), str) else cfg.get("voice_style", "natural")

        def _synthesize() -> tuple[bytes, str]:
            mode = str(cfg.get("tts_engine") or "breeze")
            if mode in ("api", "system"):
                return _synthesize_api_or_system(text, cfg, speed)
            params = _prepare_tts_call(engine, custom_store, voice_id, instruction, cfg, style_id)
            wav = engine.synthesize_wav(
                text,
                params["voice_id"],
                speed,
                params["instruction"],
                params["custom_instruction"],
                params["style"],
                params["saved_voice_id"],
                split_chars=int(cfg.get("tts_input_chars") or 300),
            )
            return wav, "audio/wav"

        try:
            audio, media_type = await asyncio.to_thread(_synthesize)
        except CustomVoiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except EngineError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(content=audio, media_type=media_type, headers={"Cache-Control": "no-store"})

    # ---------------------------------------------------------- connectivity
    def _build_draft_cfg(payload: dict[str, Any] | None) -> dict[str, Any]:
        """Merge an unsaved settings draft with the saved config.

        The saved API key is only reused when the draft points at the exact
        same provider/protocol/base URL, so a changed endpoint can never
        exfiltrate the previously saved key.
        """
        saved = store.get()
        cfg = copy.deepcopy(saved)
        data = payload if isinstance(payload, dict) else {}

        provider_patch = data.get("provider")
        if isinstance(provider_patch, str) and provider_patch.strip():
            prov = provider_by_id(provider_patch)
            if prov is not None:
                cfg["provider"] = prov["id"]
                if "base_url" not in data and prov.get("base_url"):
                    cfg["base_url"] = str(prov["base_url"])
                cfg["protocol"] = str(prov["protocol"])

        protocol_patch = normalize_protocol(data.get("protocol"))
        if protocol_patch:
            cfg["protocol"] = protocol_patch

        prov = provider_by_id(cfg.get("provider"))
        if cfg.get("provider") == CUSTOM_PROVIDER_ID:
            cfg["protocol"] = normalize_protocol(cfg.get("protocol")) or "openai"
        elif prov is not None:
            cfg["protocol"] = str(prov["protocol"])

        if isinstance(data.get("base_url"), str) and data["base_url"].strip():
            cfg["base_url"] = data["base_url"].strip().rstrip("/")
        if isinstance(data.get("model"), str) and data["model"].strip():
            cfg["model"] = data["model"].strip()[:100]
        if isinstance(data.get("reasoning_effort"), str) and data["reasoning_effort"].strip():
            effort = data["reasoning_effort"].strip()
            if effort in ("high", "max"):
                cfg["reasoning_effort"] = effort
        if "thinking" in data:
            cfg["thinking"] = bool(data["thinking"])
        if "temperature" in data:
            try:
                cfg["temperature"] = max(0.0, min(2.0, float(data["temperature"])))
            except (TypeError, ValueError):
                pass

        draft_key = data.get("api_key")
        if isinstance(draft_key, str) and draft_key.strip():
            cfg["api_key"] = draft_key.strip()
        else:
            saved_identity = (
                str(saved.get("provider") or ""),
                str(saved.get("base_url") or "").rstrip("/"),
                str(saved.get("protocol") or ""),
            )
            draft_identity = (
                str(cfg.get("provider") or ""),
                str(cfg.get("base_url") or "").rstrip("/"),
                str(cfg.get("protocol") or ""),
            )
            if draft_identity != saved_identity:
                cfg["api_key"] = ""

        # Speech engine draft fields (2.6.0) so previews/tests work before saving.
        for key in (
            "tts_engine",
            "stt_engine",
            "tts_system_voice",
            "tts_api_model",
            "tts_api_voice",
            "tts_api_format",
            "stt_api_model",
            "voice_id",
            "voice_style",
            "voice_instruction",
            "tts_model_quality",
            "asr_language",
        ):
            if key in data and isinstance(data[key], str):
                cfg[key] = data[key].strip()
        if "tts_input_chars" in data:
            try:
                cfg["tts_input_chars"] = max(80, min(600, int(round(float(data["tts_input_chars"])))))
            except (TypeError, ValueError):
                pass
        if "voice_speed" in data:
            try:
                cfg["voice_speed"] = max(0.6, min(1.8, float(data["voice_speed"])))
            except (TypeError, ValueError):
                pass
        for prefix in ("tts", "stt"):
            url_field = f"{prefix}_api_base_url"
            key_field = f"{prefix}_api_key"
            if url_field in data:
                cfg[url_field] = str(data.get(url_field) or "").strip().rstrip("/")
            draft_speech_key = data.get(key_field)
            if isinstance(draft_speech_key, str) and draft_speech_key.strip():
                cfg[key_field] = draft_speech_key.strip()
            elif str(cfg.get(url_field) or "").rstrip("/") != str(saved.get(url_field) or "").rstrip("/"):
                cfg[key_field] = ""
        return cfg

    def _draft_url_error(cfg: dict[str, Any]) -> str | None:
        parsed = urlparse(str(cfg.get("base_url") or ""))
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "请先填写有效的 API Base URL（需以 http:// 或 https:// 开头）。"
        return None

    @app.get("/api/balance")
    async def api_balance_saved():
        return await fetch_balance(store.get(), transport=getattr(llm, "transport", None))

    @app.post("/api/balance")
    async def api_balance_draft(payload: dict[str, Any] | None = Body(default=None)):
        cfg = _build_draft_cfg(payload)
        url_err = _draft_url_error(cfg)
        if url_err:
            return {
                "ok": False,
                "supported": False,
                "provider": cfg.get("provider"),
                "balances": [],
                "message": url_err,
                "code": "invalid_url",
                "checked_at": time.time(),
            }
        return await fetch_balance(cfg, transport=getattr(llm, "transport", None))

    @app.post("/api/test/tts")
    async def api_test_tts(payload: dict[str, Any] | None = Body(default=None)):
        data = payload if isinstance(payload, dict) else {}
        cfg = _build_draft_cfg(data)
        text = str(data.get("text") or "你好，这是一段语音合成连接测试。").strip()[:120]
        try:
            speed = float(cfg.get("voice_speed", 1.0))
        except (TypeError, ValueError):
            speed = 1.0
        t0 = time.perf_counter()
        try:
            audio, media_type = await asyncio.to_thread(tts_api_synthesize, text, cfg, speed)
            return {
                "ok": True,
                "message": f"文本转语音 API 连接成功 · {media_type} · {len(audio) / 1024:.1f} KB",
                "media_type": media_type,
                "bytes": len(audio),
                "elapsed_ms": int(round((time.perf_counter() - t0) * 1000)),
            }
        except EngineError as exc:
            return {"ok": False, "message": str(exc), "code": "tts_api_error"}

    @app.post("/api/test/stt")
    async def api_test_stt(payload: dict[str, Any] | None = Body(default=None)):
        cfg = _build_draft_cfg(payload if isinstance(payload, dict) else None)
        t0 = time.perf_counter()
        try:
            text = await asyncio.to_thread(test_stt_api, cfg)
            return {
                "ok": True,
                "message": f"语音识别 API 连接成功 · 用时可忽略（{int(round((time.perf_counter() - t0) * 1000))} ms）",
                "sample_text": text,
                "elapsed_ms": int(round((time.perf_counter() - t0) * 1000)),
            }
        except EngineError as exc:
            return {"ok": False, "message": str(exc), "code": "stt_api_error"}

    @app.post("/api/test/deepseek")
    @app.post("/api/test/connection")
    async def api_test_connection(payload: dict[str, Any] | None = Body(default=None)):
        cfg = _build_draft_cfg(payload)
        url_err = _draft_url_error(cfg)
        if url_err:
            return {"ok": False, "message": url_err, "code": "invalid_url"}
        try:
            model = await llm.test_connection(cfg)
            return {
                "ok": True,
                "message": f"连接成功 · {model}",
                "model": model,
                "provider": cfg.get("provider"),
            }
        except LLMError as exc:
            return {"ok": False, "message": exc.message, "code": exc.code}

    async def _list_models(payload: dict[str, Any] | None) -> dict[str, Any]:
        cfg = _build_draft_cfg(payload)
        url_err = _draft_url_error(cfg)
        if url_err:
            return {"ok": False, "models": [], "source": "none", "count": 0, "message": url_err, "code": "invalid_url"}
        prov = provider_by_id(cfg.get("provider"))
        defaults = [
            {"id": str(m), "name": str(m)}
            for m in ((prov or {}).get("default_models") or [])
            if isinstance(m, str) and m.strip()
        ]
        t0 = time.perf_counter()

        def elapsed() -> int:
            return int(round((time.perf_counter() - t0) * 1000))

        try:
            models = await llm.fetch_models(cfg)
            # Put the currently selected model first when it exists so the
            # dropdown opens on a familiar entry.
            current = str(cfg.get("model") or "")
            models.sort(key=lambda m: (0 if m.get("id") == current else 1, m.get("id", "").lower()))
            return {
                "ok": True,
                "models": models,
                "source": "api",
                "count": len(models),
                "elapsed_ms": elapsed(),
            }
        except LLMError as exc:
            if defaults:
                return {
                    "ok": False,
                    "models": defaults,
                    "source": "fallback",
                    "count": len(defaults),
                    "message": f"{exc.message} 已列出常用模型，可直接选择或手动填写。",
                    "code": exc.code,
                    "elapsed_ms": elapsed(),
                }
            return {
                "ok": False,
                "models": [],
                "source": "none",
                "count": 0,
                "message": exc.message,
                "code": exc.code,
                "elapsed_ms": elapsed(),
            }
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Unexpected model list error")
            return {
                "ok": False,
                "models": defaults,
                "source": "fallback" if defaults else "none",
                "count": len(defaults),
                "message": f"获取模型列表失败：{exc}",
                "code": "internal_error",
                "elapsed_ms": elapsed(),
            }

    @app.post("/api/models")
    async def api_models(payload: dict[str, Any] | None = Body(default=None)):
        return await _list_models(payload)

    @app.get("/api/models")
    async def api_models_saved():
        return await _list_models(None)

    # ------------------------------------------------- external agents / terminal
    @app.get("/api/agents")
    async def api_agents():
        agents = await asyncio.to_thread(detect_agents, False)
        return {"ok": True, "agents": agents}

    @app.post("/api/agents/detect")
    async def api_agents_detect():
        agents = await asyncio.to_thread(detect_agents, True)
        return {"ok": True, "agents": agents}

    @app.post("/api/agents/test")
    async def api_agents_test(payload: dict[str, Any] | None = Body(default=None)):
        data = payload if isinstance(payload, dict) else {}
        draft = store.get()
        for key in ("agent_command_custom", "agent_workspace", "agent_engine"):
            if isinstance(data.get(key), str):
                draft[key] = data[key].strip()
        engine = str(data.get("engine") or draft.get("agent_engine") or "").strip()
        result = await asyncio.to_thread(test_agent_connection, engine, draft)
        return result

    @app.get("/api/terminal/state")
    async def api_terminal_state():
        return {"ok": True, "state": terminal.snapshot(include_output=True)}

    # ---------------------------------------------------- local speech models
    @app.get("/api/models/local/status")
    async def api_local_models_status():
        return model_manager.status()

    @app.post("/api/models/local/download")
    async def api_local_models_download(payload: dict[str, Any] | None = Body(default=None)):
        data = payload if isinstance(payload, dict) else {}
        mode = str(data.get("mode") or "all").strip().lower()
        try:
            return await asyncio.to_thread(model_manager.start, mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ModelDownloadError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/models/local/cancel")
    async def api_local_models_cancel():
        return await asyncio.to_thread(model_manager.cancel)

    # ------------------------------------------------------------ WebSocket
    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket):
        if token and not secrets.compare_digest(ws.query_params.get("token", ""), token):
            await ws.close(code=4401)
            return
        await ws.accept()
        conn = WSConnection(
            ws,
            engine,
            store,
            llm,
            computer=computer_backend,
            max_computer_steps=max_computer_steps,
            custom_store=custom_store,
            memory_store=memory_store,
            persona_store=persona_store,
            terminal=terminal,
        )
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await conn.send({"type": "error", "message": "消息不是有效的 JSON"})
                    continue
                if not isinstance(msg, dict):
                    await conn.send({"type": "error", "message": "消息格式错误"})
                    continue
                await conn.handle(msg)
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("WebSocket connection error")
        finally:
            await conn.close()

    return app


def _default_models_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base / "models"
    return Path(__file__).resolve().parent / "models"


def _default_breeze_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent.parent / "breeze"
    return Path(__file__).resolve().parent / "breeze"


def _default_data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "VoiceChat"
    return Path(__file__).resolve().parent / ".data"


def apply_lite_startup_defaults(engine, store: ConfigStore) -> dict[str, Any]:
    """Lite install without downloaded models: switch unavailable local engines to light ones."""
    startup_cfg = store.get()
    if not getattr(engine, "models_optional", False):
        return startup_cfg
    lite_patch: dict[str, Any] = {}
    if not getattr(engine, "tts_available", True) and str(startup_cfg.get("tts_engine") or "breeze") == "breeze":
        lite_patch["tts_engine"] = "system"
    if not getattr(engine, "asr_available", True) and str(startup_cfg.get("stt_engine") or "local") == "local":
        lite_patch["stt_engine"] = "api"
    if lite_patch:
        try:
            store.update(lite_patch)
            startup_cfg = store.get()
            logger.info("Lite mode: switched unavailable local engines -> %s", lite_patch)
        except Exception:
            logger.exception("Could not apply lite speech defaults")
    return startup_cfg


def _configure_stdio_logging() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VoiceChat local backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=17860)
    parser.add_argument("--token", default="")
    parser.add_argument("--data-dir", default=str(_default_data_dir()))
    parser.add_argument("--models-dir", default=str(_default_models_dir()))
    parser.add_argument("--breeze-dir", default=str(_default_breeze_dir()))
    parser.add_argument("--asr-threads", type=int, default=4)
    parser.add_argument("--tts-threads", type=int, default=4)
    parser.add_argument("--tts-cpu", action="store_true", help="Run Breeze TTS 2 on CPU instead of Vulkan")
    parser.add_argument(
        "--local-models-optional",
        action="store_true",
        help="Lite mode: start without bundled local speech models; they can be downloaded later in Settings",
    )
    parser.add_argument("--parent-pid", type=int, default=0)
    return parser.parse_args(argv)


def _watch_parent(parent_pid: int, on_exit=None) -> None:
    """Exit automatically if the Electron main process disappears."""
    if parent_pid <= 0:
        return

    def _shutdown() -> None:
        if on_exit is not None:
            try:
                on_exit()
            except Exception:
                pass
        os._exit(0)

    if os.name == "nt":
        try:
            import ctypes

            SYNCHRONIZE = 0x00100000
            WAIT_OBJECT_0 = 0x00000000
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(parent_pid))
            if not handle:
                logger.warning("Could not open parent process %s for exit watch", parent_pid)
                return
            while True:
                result = kernel32.WaitForSingleObject(handle, 2000)
                if result == WAIT_OBJECT_0:
                    logger.info("Parent process exited; shutting down backend")
                    _shutdown()
                if result == 0xFFFFFFFF:
                    return
        except Exception:
            logger.exception("Parent process watcher failed")
    else:
        while os.getppid() == parent_pid:
            time.sleep(2.0)
        _shutdown()


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    _configure_stdio_logging()
    args = parse_args(argv)
    data_dir = Path(args.data_dir)
    models_dir = Path(args.models_dir)
    breeze_dir = Path(args.breeze_dir)
    try:
        custom_store = CustomVoiceStore(data_dir)
        memory_store = MemoryStore(data_dir)
        persona_store = PersonaStore(data_dir)
        store = ConfigStore(
            data_dir,
            custom_voice_ids=custom_store.ids(),
            persona_ids=persona_store.ids(),
        )
        engine = SpeechEngine(
            models_dir,
            breeze_dir=breeze_dir,
            asr_threads=args.asr_threads,
            tts_threads=args.tts_threads,
            tts_cpu=args.tts_cpu,
            models_optional=bool(args.local_models_optional),
        )
    except Exception as exc:
        logger.error("Backend failed to initialise: %s", exc)
        return 2
    if args.parent_pid:
        threading.Thread(
            target=_watch_parent,
            args=(args.parent_pid, engine.close),
            name="parent-watch",
            daemon=True,
        ).start()
    logger.info("VoiceChat backend %s starting", APP_VERSION)
    logger.info("data_dir=%s", data_dir)
    logger.info("models_dir=%s (runtime=%s)", models_dir, engine.models_dir)
    breeze_runtime = engine.breeze_server_path.parent if engine.breeze_server_path else "未安装（轻量版按需下载）"
    logger.info("breeze_dir=%s (runtime=%s)", breeze_dir, breeze_runtime)
    logger.info("listening=http://%s:%s token=%s", args.host, args.port, "on" if args.token else "off")
    app = create_app(
        store,
        engine,
        DeepSeekClient(),
        token=args.token,
        start_engine=False,
        custom_store=custom_store,
        memory_store=memory_store,
        persona_store=persona_store,
    )
    startup_cfg = apply_lite_startup_defaults(engine, store)
    logger.info(
        "speech_modes tts=%s stt=%s",
        startup_cfg.get("tts_engine", "breeze"),
        startup_cfg.get("stt_engine", "local"),
    )
    _configure_engine_modes(engine, startup_cfg)
    try:
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level="info",
            access_log=False,
            timeout_graceful_shutdown=2,
            ws_ping_interval=25,
            ws_ping_timeout=30,
        )
    except KeyboardInterrupt:
        pass
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())