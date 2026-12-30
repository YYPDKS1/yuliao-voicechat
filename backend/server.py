"""Local HTTP + WebSocket backend for VoiceChat (语聊)."""

from __future__ import annotations

import argparse
import asyncio
import base64
import binascii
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
    format_result_for_model,
    mouse_label,
    normalize_mouse_id,
    parse_tool_arguments,
)
from config import (
    APP_VERSION,
    ConfigError,
    ConfigStore,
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
        text = args.get("text")
        if not isinstance(text, str) or not text:
            return "输入文字"
        preview = text.replace("\n", " ").strip()
        if len(preview) > 30:
            preview = preview[:30] + "…"
        return f"输入文字“{preview}”"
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
    ):
        self.ws = ws
        self.engine = engine
        self.store = store
        self.custom_store = custom_store
        self.memory_store = memory_store
        self.persona_store = persona_store
        self.llm = llm
        self.computer = computer if computer is not None else WindowsComputer()
        self.max_computer_steps = max(1, int(max_computer_steps))
        self.send_lock = asyncio.Lock()
        self.tasks: dict[str, asyncio.Task] = {}
        self.closed = False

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
        await self.send({"type": "error", "message": f"未知的消息类型：{mtype}"})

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
        await self.send({"type": "chat_start", "request_id": rid})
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
            async for event in self.llm.chat_stream(messages, cfg, web_search=use_web_search):
                etype = event.get("type")
                if etype == "content":
                    text = str(event.get("text") or "")
                    if text:
                        parts.append(text)
                        await self.send({"type": "chat_delta", "request_id": rid, "content": text})
                elif etype == "reasoning":
                    text = str(event.get("text") or "")
                    if text:
                        reasoning_parts.append(text)
                        await self.send({"type": "chat_delta", "request_id": rid, "reasoning": text})
                elif etype == "usage":
                    await self.send({"type": "chat_usage", "request_id": rid, "usage": event.get("usage")})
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
            done_payload: dict[str, Any] = {
                "type": "chat_done",
                "request_id": rid,
                "content": "".join(parts),
                "reasoning": "".join(reasoning_parts),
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
        computer_started = False
        mouse_events_on = {"active": False}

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
            history.append(_screenshot_user_message(shot, "这是用户电脑的当前屏幕截图（初始画面）。"))

            step_counter = 0
            rounds = 0
            force_final = False
            while True:
                request_messages = _prune_old_screenshots(history, keep=2)
                tools = None if force_final else COMPUTER_TOOLS
                turn_content: list[str] = []
                turn_reasoning: list[str] = []
                turn_tool_calls: list[dict[str, Any]] = []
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
                            await self.send({"type": "chat_delta", "request_id": rid, "content": text})
                    elif etype == "reasoning":
                        text = str(event.get("text") or "")
                        if text:
                            turn_reasoning.append(text)
                            reasoning_parts.append(text)
                            await self.send({"type": "chat_delta", "request_id": rid, "reasoning": text})
                    elif etype == "usage":
                        await self.send({"type": "chat_usage", "request_id": rid, "usage": event.get("usage")})
                    elif etype == "tool_calls":
                        turn_tool_calls.extend(event.get("tool_calls") or [])
                    elif etype == "done":
                        break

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
                    elif name == "screenshot":
                        try:
                            result = await asyncio.to_thread(
                                self.computer.screenshot,
                                display=(args or {}).get("display", 1),
                            )
                        except Exception as exc:  # pragma: no cover - defensive
                            result = {"ok": False, "error": str(exc)}
                    else:
                        try:
                            result = await asyncio.to_thread(self.computer.execute, name, args or {})
                        except Exception as exc:  # pragma: no cover - defensive
                            result = {"ok": False, "error": str(exc)}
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
                if last_shot is not None:
                    shot = last_shot
                else:
                    shot = await asyncio.to_thread(self.computer.screenshot)
                if not shot.get("ok"):
                    raise LLMError(f"无法截取屏幕：{shot.get('error') or '未知错误'}", "computer_error")
                await self.send(self._shot_event(rid, shot, "操作后屏幕"))
                history.append(_screenshot_user_message(shot, "以上工具已执行完毕。这是操作后的最新屏幕截图。"))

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
        return {
            "status": "ok",
            "version": APP_VERSION,
            "engine": engine.status(),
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
            text = await asyncio.to_thread(engine.transcribe, wav_bytes, language)
        except EngineError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"text": text, "elapsed_ms": int((time.perf_counter() - t0) * 1000)}

    # ----------------------------------------------------------------- TTS
    @app.post("/api/tts")
    async def api_tts(payload: dict[str, Any] = Body(...)):
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail="缺少要朗读的文本")
        if len(text) > 6000:
            raise HTTPException(status_code=400, detail="文本过长")
        cfg = store.get()
        voice_id = str(payload.get("voice_id") or cfg["voice_id"])
        try:
            speed = float(payload.get("speed") if payload.get("speed") is not None else cfg["voice_speed"])
        except (TypeError, ValueError):
            speed = float(cfg["voice_speed"])
        instruction = payload.get("instruction") if isinstance(payload.get("instruction"), str) else None
        style_id = payload.get("style") if isinstance(payload.get("style"), str) else cfg.get("voice_style", "natural")

        def _synthesize() -> bytes:
            params = _prepare_tts_call(engine, custom_store, voice_id, instruction, cfg, style_id)
            return engine.synthesize_wav(
                text,
                params["voice_id"],
                speed,
                params["instruction"],
                params["custom_instruction"],
                params["style"],
                params["saved_voice_id"],
            )

        try:
            wav = await asyncio.to_thread(_synthesize)
        except CustomVoiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except EngineError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})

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
        return cfg

    def _draft_url_error(cfg: dict[str, Any]) -> str | None:
        parsed = urlparse(str(cfg.get("base_url") or ""))
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "请先填写有效的 API Base URL（需以 http:// 或 https:// 开头）。"
        return None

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
    logger.info("breeze_dir=%s (runtime=%s)", breeze_dir, engine.breeze_server_path.parent)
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
    engine.start_loading()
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