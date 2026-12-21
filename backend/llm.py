"""DeepSeek (OpenAI-compatible) streaming chat client with vision + tools."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, AsyncIterator

import httpx

logger = logging.getLogger("voicechat.llm")

DEFAULT_MODEL = "deepseek-flash"
# Models that can take both image blocks and tool calls on the official API.
_VISION_FLASH_MODELS = {
    "deepseek-flash",
    "deepseek-v4-flash",
    "deepseek-v4-flash-vision-exp",
}
# Models on the official API that are known NOT to accept images / computer use.
_NO_VISION_MODELS = {
    "deepseek-v4-pro",
    "deepseek-chat",
    "deepseek-reasoner",
}


class LLMError(RuntimeError):
    def __init__(self, message: str, code: str = "llm_error", status: int | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def is_deepseek_endpoint(cfg: dict[str, Any]) -> bool:
    base = str(cfg.get("base_url", "")).lower()
    model = str(cfg.get("model", "")).lower()
    return "deepseek" in base or model.startswith("deepseek")


def model_supports_vision(cfg: dict[str, Any]) -> bool:
    """Whether the configured model can accept image input for computer mode.

    For non-DeepSeek OpenAI-compatible endpoints we optimistically allow any
    model (the endpoint decides); API errors are mapped to a clear hint later.
    """
    if not is_deepseek_endpoint(cfg):
        return True
    model = str(cfg.get("model") or "").strip().lower()
    if model in _VISION_FLASH_MODELS:
        return True
    if model in _NO_VISION_MODELS:
        return False
    # Unknown DeepSeek aliases: allow those that look like a Flash/VL/Vision model.
    return any(tag in model for tag in ("flash", "vision", "vl", "multimodal"))


def ensure_vision_cfg(cfg: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Return a config whose model can see screenshots for computer mode."""
    if model_supports_vision(cfg):
        return cfg, False
    patched = dict(cfg)
    patched["model"] = DEFAULT_MODEL
    return patched, True


def chat_completions_url(base_url: str) -> str:
    base = (base_url or "https://api.deepseek.com").strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _error_from_body(status: int, body_text: str) -> LLMError:
    detail = ""
    code = "http_error"
    try:
        obj = json.loads(body_text)
        err = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("code") or "").strip()
            code = str(err.get("code") or err.get("type") or "http_error")
        elif isinstance(obj, dict) and obj.get("message"):
            detail = str(obj["message"])
    except Exception:
        detail = (body_text or "").strip()[:240]

    if status == 401:
        return LLMError("API Key 无效或已过期，请在「设置」中检查 DeepSeek API Key。", "auth_error", status)
    if status == 402:
        return LLMError("DeepSeek 账户余额不足，请充值后再试。", "insufficient_balance", status)
    if status == 429:
        return LLMError("请求过于频繁或已触发限流，请稍后再试。", "rate_limited", status)
    if status == 404:
        return LLMError("接口地址或模型不存在，请检查 API 地址与模型名称。", "not_found", status)
    if status == 400:
        low = detail.lower()
        if "model" in low and ("not exist" in low or "not found" in low or "invalid" in low):
            return LLMError("模型名称不可用，请在「设置」中选择或填写正确的模型。", "invalid_model", status)
        if any(tag in low for tag in ("image", "vision", "multimodal", "图片", "多模态", "image_url")):
            return LLMError(
                "当前模型不支持图片输入。请切换到支持视觉的 DeepSeek V4.1 Flash（deepseek-flash）后再使用电脑模式。",
                "vision_unsupported",
                status,
            )
        if any(tag in low for tag in ("tool", "function call", "function_call", "工具")):
            return LLMError(
                "当前模型或接口不支持工具调用；电脑模式需要支持 Tools 的视觉模型（如 DeepSeek V4.1 Flash / deepseek-flash）。",
                "tools_unsupported",
                status,
            )
        msg = f"请求参数有误：{detail}" if detail else "请求参数有误，请检查模型设置。"
        return LLMError(msg, code or "bad_request", status)
    if status >= 500:
        return LLMError(f"DeepSeek 服务暂时不可用（{status}），请稍后再试。", "server_error", status)
    msg = f"DeepSeek 请求失败（{status}）"
    if detail:
        msg += f"：{detail}"
    return LLMError(msg, code or "http_error", status)


def _sanitize_messages(messages: Any) -> list[dict[str, str]]:
    if not isinstance(messages, list):
        raise LLMError("消息格式错误", "bad_request")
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


def _is_image_ok(url: str) -> bool:
    return url.startswith("data:image/") or url.startswith("https://") or url.startswith("http://")


def _sanitize_rich_messages(messages: Any) -> list[dict[str, Any]]:
    """Sanitize a multimodal + tool-calling conversation for the Chat Completions API."""
    if not isinstance(messages, list):
        raise LLMError("消息格式错误", "bad_request")
    cleaned: list[dict[str, Any]] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in ("user", "assistant", "tool"):
            continue
        if role == "tool":
            call_id = item.get("tool_call_id")
            content = item.get("content")
            if not isinstance(call_id, str) or not call_id:
                continue
            if isinstance(content, list):
                parts = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
                        parts.append({"type": "text", "text": block["text"]})
                content = parts if parts else ""
            elif not isinstance(content, str):
                content = str(content or "")
            cleaned.append({"role": "tool", "tool_call_id": call_id, "content": content})
            continue

        msg: dict[str, Any] = {"role": role}
        content = item.get("content")
        if isinstance(content, str):
            if not content.strip():
                content = ""
            msg["content"] = content[:16000]
        elif isinstance(content, list):
            blocks: list[dict[str, Any]] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text" and isinstance(block.get("text"), str) and block["text"].strip():
                    blocks.append({"type": "text", "text": block["text"][:8000]})
                elif btype == "image_url":
                    iu = block.get("image_url")
                    url = iu.get("url") if isinstance(iu, dict) else (iu if isinstance(iu, str) else "")
                    if isinstance(url, str) and _is_image_ok(url):
                        image_obj: dict[str, Any] = {"url": url}
                        detail = iu.get("detail") if isinstance(iu, dict) else None
                        if detail in ("low", "high", "original", "auto"):
                            image_obj["detail"] = detail
                        blocks.append({"type": "image_url", "image_url": image_obj})
            msg["content"] = blocks if blocks else ""
        else:
            msg["content"] = ""

        if role == "assistant":
            if item.get("reasoning_content") is not None:
                msg["reasoning_content"] = str(item.get("reasoning_content") or "")
            calls_in = item.get("tool_calls")
            if isinstance(calls_in, list) and calls_in:
                calls: list[dict[str, Any]] = []
                for tc in calls_in:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    name = str(fn.get("name") or "")
                    if not name:
                        continue
                    args = fn.get("arguments")
                    if not isinstance(args, str):
                        args = json.dumps(args if args is not None else {}, ensure_ascii=False)
                    calls.append(
                        {
                            "id": str(tc.get("id") or f"call_{len(calls)}"),
                            "type": "function",
                            "function": {"name": name, "arguments": args},
                        }
                    )
                if calls:
                    msg["tool_calls"] = calls
                    if msg["content"] == "":
                        msg["content"] = None
        if role == "assistant" and msg["content"] in ("", None) and not msg.get("tool_calls"):
            continue
        cleaned.append(msg)
    return cleaned


def build_payload(
    messages: Any,
    cfg: dict[str, Any],
    stream: bool = True,
    tools: list[dict[str, Any]] | None = None,
    allow_multimodal: bool = False,
) -> dict[str, Any]:
    if allow_multimodal:
        history: list[dict[str, Any]] = _sanitize_rich_messages(messages)
    else:
        history = _sanitize_messages(messages)  # type: ignore[assignment]
    system_prompt = str(cfg.get("system_prompt") or "").strip()
    out_messages: list[dict[str, Any]] = []
    if system_prompt:
        out_messages.append({"role": "system", "content": system_prompt})
    out_messages.extend(history)

    payload: dict[str, Any] = {
        "model": str(cfg.get("model") or DEFAULT_MODEL),
        "messages": out_messages,
        "temperature": float(cfg.get("temperature", 0.7)),
        "stream": bool(stream),
    }
    if tools:
        payload["tools"] = tools
    if is_deepseek_endpoint(cfg):
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if cfg.get("thinking"):
            payload["thinking"] = {"type": "enabled"}
            payload["reasoning_effort"] = cfg.get("reasoning_effort") or "high"
        else:
            # DeepSeek V4 enables thinking by default when omitted, so fast mode
            # must explicitly disable it.
            payload["thinking"] = {"type": "disabled"}
    return payload


def _delta_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts)
    return ""


def _merge_tool_calls(acc: dict[int, dict[str, Any]], tool_calls: Any, full_message: bool = False) -> None:
    if not isinstance(tool_calls, list):
        return
    next_idx = (max(acc.keys()) + 1) if acc else 0
    for pos, tc in enumerate(tool_calls):
        if not isinstance(tc, dict):
            continue
        raw_idx = tc.get("index")
        try:
            idx = int(raw_idx) if raw_idx is not None else (pos if full_message else next_idx)
        except (TypeError, ValueError):
            idx = pos if full_message else next_idx
        if idx not in acc:
            acc[idx] = {"id": "", "type": "function", "function": {"name": "", "arguments": ""}}
            next_idx = max(acc.keys()) + 1
        entry = acc[idx]
        if tc.get("id"):
            entry["id"] = str(tc["id"])
        if tc.get("type"):
            entry["type"] = str(tc["type"])
        fn = tc.get("function")
        if isinstance(fn, dict):
            name = fn.get("name")
            if isinstance(name, str) and name:
                if full_message or not entry["function"]["name"]:
                    entry["function"]["name"] = name
                elif not entry["function"]["name"].endswith(name):
                    entry["function"]["name"] += name
            args = fn.get("arguments")
            if isinstance(args, str):
                if full_message:
                    entry["function"]["arguments"] = args
                else:
                    entry["function"]["arguments"] += args
            elif isinstance(args, dict):
                entry["function"]["arguments"] = json.dumps(args, ensure_ascii=False)


class DeepSeekClient:
    def __init__(
        self,
        connect_timeout: float = 15.0,
        read_timeout: float = 180.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=60.0, pool=15.0)
        self.transport = transport

    def _headers(self, cfg: dict[str, Any], stream: bool = True) -> dict[str, str]:
        key = str(cfg.get("api_key") or "").strip()
        if not key:
            raise LLMError("还没有配置 DeepSeek API Key，请先打开左下角「设置」填写。", "no_api_key")
        return {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if stream else "application/json",
            "User-Agent": "VoiceChat/2.0",
        }

    async def chat_stream(
        self,
        messages: Any,
        cfg: dict[str, Any],
        tools: list[dict[str, Any]] | None = None,
        allow_multimodal: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        headers = self._headers(cfg, stream=True)
        url = chat_completions_url(str(cfg.get("base_url") or ""))
        payload = build_payload(messages, cfg, stream=True, tools=tools, allow_multimodal=allow_multimodal)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        raise _error_from_body(resp.status_code, body.decode("utf-8", errors="replace"))
                    finish_reason: str | None = None
                    tool_acc: dict[int, dict[str, Any]] = {}
                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data:"):
                            data = line[5:].strip()
                        elif line.startswith("{"):
                            data = line
                        else:
                            continue
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                        except json.JSONDecodeError:
                            logger.debug("Ignoring malformed SSE line: %.160s", data)
                            continue
                        if not isinstance(obj, dict):
                            continue
                        if obj.get("error"):
                            err = obj["error"]
                            msg = err.get("message") if isinstance(err, dict) else str(err)
                            raise LLMError(f"DeepSeek 返回错误：{msg or '未知错误'}", "stream_error")
                        usage = obj.get("usage")
                        if usage:
                            yield {"type": "usage", "usage": usage}
                        choices = obj.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0] or {}
                        is_full_message = "message" in choice and "delta" not in choice
                        delta = choice.get("delta") or choice.get("message") or {}
                        reasoning = _delta_text(
                            delta.get("reasoning_content")
                            if delta.get("reasoning_content") is not None
                            else delta.get("reasoning")
                        )
                        content = _delta_text(delta.get("content"))
                        if reasoning:
                            yield {"type": "reasoning", "text": reasoning}
                        if content:
                            yield {"type": "content", "text": content}
                        if delta.get("tool_calls"):
                            _merge_tool_calls(tool_acc, delta.get("tool_calls"), full_message=is_full_message)
                        if choice.get("finish_reason"):
                            finish_reason = str(choice["finish_reason"])
                    if tool_acc:
                        calls: list[dict[str, Any]] = []
                        stamp = int(time.time() * 1000)
                        for idx in sorted(tool_acc.keys()):
                            entry = tool_acc[idx]
                            if not entry["function"]["name"]:
                                continue
                            if not entry["id"]:
                                entry["id"] = f"call_{idx}_{stamp}"
                            if not entry["function"]["arguments"]:
                                entry["function"]["arguments"] = "{}"
                            calls.append(entry)
                        if calls:
                            yield {"type": "tool_calls", "tool_calls": calls}
                    yield {"type": "done", "finish_reason": finish_reason}
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("请求 DeepSeek 超时，请检查网络后重试。", "timeout") from exc
        except httpx.RequestError as exc:
            logger.warning("DeepSeek request error: %s", exc)
            raise LLMError("无法连接到 DeepSeek，请检查网络或 API 地址。", "network_error") from exc

    async def test_connection(self, cfg: dict[str, Any]) -> str:
        headers = self._headers(cfg, stream=False)
        url = chat_completions_url(str(cfg.get("base_url") or ""))
        payload: dict[str, Any] = {
            "model": str(cfg.get("model") or DEFAULT_MODEL),
            "messages": [{"role": "user", "content": "你好"}],
            "max_tokens": 1,
            "stream": False,
        }
        if is_deepseek_endpoint(cfg):
            payload["thinking"] = {"type": "disabled"}
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0),
                transport=self.transport,
            ) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                raise _error_from_body(resp.status_code, resp.text)
            try:
                data = resp.json()
            except Exception:
                data = {}
            return str(data.get("model") or cfg.get("model") or "deepseek")
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError("连接 DeepSeek 超时，请检查网络。", "timeout") from exc
        except httpx.RequestError as exc:
            raise LLMError("无法连接到 DeepSeek，请检查网络或 API 地址。", "network_error") from exc