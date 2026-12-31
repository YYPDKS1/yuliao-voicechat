"""Multi-provider streaming LLM client (OpenAI-compatible + Anthropic Messages)."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import httpx

from providers import (
    ANTHROPIC_NATIVE,
    OPENAI_COMPATIBLE,
    provider_key_required,
    provider_label,
    provider_protocol,
)

logger = logging.getLogger("voicechat.llm")

DEFAULT_MODEL = "deepseek-flash"
USER_AGENT = "VoiceChat/2.6"
ANTHROPIC_VERSION = "2023-06-01"
WEB_SEARCH_TOOL_TYPE = "deepseek_web_search"

# Models that can take both image blocks and tool calls on the official DeepSeek API.
_VISION_FLASH_MODELS = {
    "deepseek-flash",
    "deepseek-v4-flash",
    "deepseek-v4-flash-vision-exp",
}
# Models on the official DeepSeek API that are known NOT to accept images / computer use.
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


def _short_label(cfg: dict[str, Any]) -> str:
    label = provider_label(cfg)
    if label == "自定义 API":
        return "自定义接口"
    return label.split("（")[0].strip() or "API"


def is_deepseek_endpoint(cfg: dict[str, Any]) -> bool:
    """Whether DeepSeek-specific request fields should be used."""
    if provider_protocol(cfg) != OPENAI_COMPATIBLE:
        return False
    provider = str(cfg.get("provider") or "").strip().lower()
    base = str(cfg.get("base_url", "")).lower()
    model = str(cfg.get("model", "")).lower()
    if provider:
        if provider == "deepseek":
            return True
        if provider == "custom":
            return "deepseek" in base
        return False
    # Legacy configs/tests without an explicit provider keep the old heuristic.
    return "deepseek" in base or model.startswith("deepseek")


def model_supports_vision(cfg: dict[str, Any]) -> bool:
    """Whether the configured model can accept image input for computer mode.

    For non-DeepSeek endpoints we optimistically allow any model (the endpoint
    decides); API errors are mapped to a clear hint later.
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


def web_search_available(cfg: dict[str, Any]) -> bool:
    """Whether DeepSeek's official server-side web search can be used.

    Web search goes through DeepSeek's official Chat Completions channel
    (`deepseek_web_search`: search/deep-search is decided and executed by the
    model on DeepSeek's servers).  Per the official docs it requires the
    official DeepSeek provider and the `deepseek-flash` model.
    """
    if provider_protocol(cfg) != OPENAI_COMPATIBLE:
        return False
    if str(cfg.get("protocol") or "openai").strip().lower() not in ("openai", ""):
        return False
    provider = str(cfg.get("provider") or "").strip().lower()
    model = str(cfg.get("model") or "").strip().lower()
    return provider == "deepseek" and model == "deepseek-flash"


# --------------------------------------------------------------------- URLs
_OP_SUFFIXES = ("/chat/completions", "/messages", "/models", "/audio/speech", "/audio/transcriptions")


def normalize_base_url(base_url: str, default: str = "https://api.deepseek.com") -> str:
    """Return the API root without a trailing operation suffix.

    Query strings are preserved so Azure-style `?api-version=...` endpoints and
    custom gateways keep working.
    """
    base = (base_url or default).strip()
    parsed = urlsplit(base)
    path = parsed.path.rstrip("/")
    for suffix in _OP_SUFFIXES:
        if path.endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def _join_endpoint(base_url: str, suffix: str, protocol: str = OPENAI_COMPATIBLE) -> str:
    base = normalize_base_url(base_url)
    parsed = urlsplit(base)
    path = parsed.path.rstrip("/")
    if protocol == ANTHROPIC_NATIVE and not path.endswith("/v1"):
        path += "/v1"
    path += suffix
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def chat_completions_url(base_url: str) -> str:
    return _join_endpoint(base_url, "/chat/completions", OPENAI_COMPATIBLE)


def anthropic_messages_url(base_url: str) -> str:
    return _join_endpoint(base_url, "/messages", ANTHROPIC_NATIVE)


def models_url(base_url: str, protocol: str = OPENAI_COMPATIBLE) -> str:
    proto = ANTHROPIC_NATIVE if protocol == ANTHROPIC_NATIVE else OPENAI_COMPATIBLE
    return _join_endpoint(base_url, "/models", proto)


# ------------------------------------------------------------------- errors
def _error_from_body(status: int, body_text: str, provider_name: str = "DeepSeek") -> LLMError:
    detail = ""
    code = "http_error"
    try:
        obj = json.loads(body_text)
        err = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(err, dict):
            detail = str(err.get("message") or err.get("code") or "").strip()
            code = str(err.get("code") or err.get("type") or "http_error")
        elif isinstance(err, str):
            detail = err.strip()
            code = str(obj.get("code") or obj.get("type") or "http_error") if isinstance(obj, dict) else "http_error"
        elif isinstance(obj, dict) and obj.get("message"):
            detail = str(obj["message"])
        if isinstance(obj, dict) and obj.get("type") == "error" and not detail:
            detail = str(obj.get("message") or "").strip()
    except Exception:
        detail = (body_text or "").strip()[:240]

    if status == 401:
        return LLMError(f"API Key 无效或已过期，请在「设置」中检查 {provider_name} API Key。", "auth_error", status)
    if status == 402:
        return LLMError(f"{provider_name} 账户余额不足或额度已用完，请检查账户额度后再试。", "insufficient_balance", status)
    if status == 429:
        return LLMError("请求过于频繁或已触发限流，请稍后再试。", "rate_limited", status)
    if status == 404:
        return LLMError("接口地址或模型不存在，请检查 API 地址与模型名称。", "not_found", status)
    if status == 400:
        low = detail.lower()
        if "model" in low and ("not exist" in low or "not found" in low or "not exist" in low or "invalid" in low or "does not exist" in low):
            return LLMError("模型名称不可用，请在「设置」中选择或填写正确的模型。", "invalid_model", status)
        if any(tag in low for tag in ("image", "vision", "multimodal", "图片", "多模态", "image_url")):
            if provider_name == "DeepSeek":
                msg = "当前模型不支持图片输入。请切换到支持视觉的 DeepSeek V4.1 Flash（deepseek-flash）后再使用电脑模式。"
            else:
                msg = "当前模型不支持图片输入。请切换到支持视觉的模型后再使用电脑模式。"
            return LLMError(msg, "vision_unsupported", status)
        if "deepseek_web_search" in low or "deepseek_read_url" in low or "web_search" in low or "联网" in low:
            return LLMError(
                "当前服务商或模型暂不支持 DeepSeek 官方联网搜索。请在「设置」中使用 DeepSeek 官方服务的 deepseek-flash 模型，或关闭联网搜索后重试。",
                "web_search_unsupported",
                status,
            )
        if any(tag in low for tag in ("tool", "function call", "function_call", "工具")):
            if provider_name == "DeepSeek":
                msg = "当前模型或接口不支持工具调用；电脑模式需要支持 Tools 的视觉模型（如 DeepSeek V4.1 Flash / deepseek-flash）。"
            else:
                msg = "当前模型或接口不支持工具调用；电脑模式需要支持 Tools 的视觉模型。"
            return LLMError(msg, "tools_unsupported", status)
        msg = f"请求参数有误：{detail}" if detail else "请求参数有误，请检查模型设置。"
        return LLMError(msg, code or "bad_request", status)
    if status >= 500:
        return LLMError(f"{provider_name} 服务暂时不可用（{status}），请稍后再试。", "server_error", status)
    msg = f"{provider_name} 请求失败（{status}）"
    if detail:
        msg += f"：{detail}"
    return LLMError(msg, code or "http_error", status)


# ----------------------------------------------------------- sanitize helpers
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


# -------------------------------------------------------- OpenAI payload/build
def build_payload(
    messages: Any,
    cfg: dict[str, Any],
    stream: bool = True,
    tools: list[dict[str, Any]] | None = None,
    allow_multimodal: bool = False,
    web_search: bool = False,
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
    elif web_search and web_search_available(cfg):
        # Official DeepSeek server-side web search.  Do not set tool_choice:
        # the model itself decides whether to search / deep-search.
        payload["tools"] = [{"type": WEB_SEARCH_TOOL_TYPE}]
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


# ------------------------------------------------------- Anthropic conversion
_DATA_IMAGE_RE = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", re.S)


def _anthropic_image_block(url: str) -> dict[str, Any] | None:
    match = _DATA_IMAGE_RE.match(url.strip())
    if match:
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": match.group(1), "data": match.group(2)},
        }
    if url.startswith("https://") or url.startswith("http://"):
        return {"type": "image", "source": {"type": "url", "url": url}}
    return None


def _json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def _anthropic_tool_result_content(content: Any) -> Any:
    if isinstance(content, list):
        blocks = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str):
                blocks.append({"type": "text", "text": b["text"]})
        return blocks or ""
    return str(content or "")


def _sanitize_anthropic_messages(rich: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert sanitized OpenAI-style history into Anthropic message blocks."""
    out: list[dict[str, Any]] = []

    def append_blocks(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": blocks})

    for msg in rich:
        role = msg.get("role")
        if role == "tool":
            call_id = str(msg.get("tool_call_id") or "").strip()
            if not call_id:
                continue
            block = {
                "type": "tool_result",
                "tool_use_id": call_id,
                "content": _anthropic_tool_result_content(msg.get("content")),
            }
            # Tool results are always user-role messages; consecutive tool
            # results get merged into one user turn.
            append_blocks("user", [block])
            continue

        if role == "user":
            content = msg.get("content")
            blocks: list[dict[str, Any]] = []
            if isinstance(content, str):
                if content.strip():
                    blocks.append({"type": "text", "text": content})
            elif isinstance(content, list):
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                        blocks.append({"type": "text", "text": b["text"]})
                    elif b.get("type") == "image_url":
                        iu = b.get("image_url")
                        url = iu.get("url") if isinstance(iu, dict) else (iu if isinstance(iu, str) else "")
                        img = _anthropic_image_block(url) if isinstance(url, str) else None
                        if img:
                            blocks.append(img)
            append_blocks("user", blocks)
            continue

        if role == "assistant":
            blocks = []
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                blocks.append({"type": "text", "text": content})
            elif isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip():
                        blocks.append({"type": "text", "text": b["text"]})
            for tc in msg.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or f"toolu_{len(blocks)}"),
                        "name": name,
                        "input": _json_object(fn.get("arguments")),
                    }
                )
            append_blocks("assistant", blocks)

    return out


def _anthropic_tools(tools: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") if isinstance(tool.get("function"), dict) else None
        if fn is None:
            # Already in Anthropic shape.
            if tool.get("name") and isinstance(tool.get("input_schema"), dict):
                out.append(tool)
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        out.append(
            {
                "name": name,
                "description": str(fn.get("description") or ""),
                "input_schema": fn.get("parameters") if isinstance(fn.get("parameters"), dict) else {"type": "object", "properties": {}},
            }
        )
    return out


def build_anthropic_payload(
    messages: Any,
    cfg: dict[str, Any],
    stream: bool = True,
    tools: list[dict[str, Any]] | None = None,
    allow_multimodal: bool = False,
) -> dict[str, Any]:
    if allow_multimodal:
        rich = _sanitize_rich_messages(messages)
    else:
        rich = _sanitize_messages(messages)  # type: ignore[assignment]
    converted = _sanitize_anthropic_messages(rich)  # type: ignore[arg-type]
    if not any(m["role"] == "user" for m in converted):
        raise LLMError("没有可发送的用户消息", "bad_request")

    payload: dict[str, Any] = {
        "model": str(cfg.get("model") or "claude-sonnet-4-5"),
        "messages": converted,
        "stream": bool(stream),
    }
    system_prompt = str(cfg.get("system_prompt") or "").strip()
    if system_prompt:
        payload["system"] = system_prompt

    anthropic_tools = _anthropic_tools(tools)
    if anthropic_tools:
        payload["tools"] = anthropic_tools

    # Extended thinking requires preserving signed thinking blocks across tool
    # turns; enable it for plain conversation only and keep any tool history on
    # the reliable non-thinking path.
    history_has_tools = any(
        isinstance(m.get("content"), list)
        and any(isinstance(b, dict) and b.get("type") in ("tool_use", "tool_result") for b in m["content"])
        for m in converted
    )
    thinking_on = bool(cfg.get("thinking")) and not anthropic_tools and not history_has_tools
    if thinking_on:
        effort = str(cfg.get("reasoning_effort") or "high")
        budget = 4096 if effort == "max" else 2048
        payload["thinking"] = {"type": "enabled", "budget_tokens": budget}
        payload["max_tokens"] = 8192
    else:
        payload["max_tokens"] = 4096
        try:
            temp = float(cfg.get("temperature", 0.7))
        except (TypeError, ValueError):
            temp = 0.7
        payload["temperature"] = max(0.0, min(1.0, temp))
    return payload


# ---------------------------------------------------------- OpenAI parsing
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


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _clean_source(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    url = str(raw.get("url") or "").strip()
    if not url:
        return None
    published = raw.get("published_at") if raw.get("published_at") is not None else raw.get("page_age")
    return {
        "type": str(raw.get("type") or "url"),
        "url": url[:2000],
        "title": str(raw.get("title") or "")[:500],
        "snippet": str(raw.get("snippet") or "")[:1200],
        "site_name": str(raw.get("site_name") or "")[:200],
        "site_icon": str(raw.get("site_icon") or "")[:500],
        "published_at": str(published or "")[:80],
    }


def _clean_page(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    url = str(raw.get("url") or "").strip()
    if not url:
        return None
    published = raw.get("published_at") if raw.get("published_at") is not None else raw.get("page_age")
    return {
        "url": url[:2000],
        "title": str(raw.get("title") or "")[:500],
        "published_at": str(published or "")[:80],
    }


def _clean_search_action(raw: Any) -> dict[str, Any]:
    action = raw if isinstance(raw, dict) else {}
    atype = str(action.get("type") or "search")
    out: dict[str, Any] = {"type": atype}
    if atype == "search":
        queries = action.get("queries")
        if isinstance(queries, list):
            out["queries"] = [str(q).strip()[:300] for q in queries if str(q).strip()][:10]
        else:
            out["queries"] = []
    elif atype in ("open_page", "read_link", "find_in_page"):
        out["url"] = str(action.get("url") or "")[:2000]
        if atype == "find_in_page":
            out["pattern"] = str(action.get("pattern") or "")[:200]
    return out


def _clean_server_call(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    call_type = str(raw.get("type") or "")
    kind = str(raw.get("kind") or "")
    if not call_type and not kind:
        return None
    call: dict[str, Any] = {
        "index": _as_int(raw.get("index"), 0),
        "id": str(raw.get("id") or ""),
        "type": call_type or WEB_SEARCH_TOOL_TYPE,
        "kind": kind or "search",
        "action": _clean_search_action(raw.get("action")),
        "status": str(raw.get("status") or ""),
        "sources": [],
        "page": None,
        "error": None,
    }
    raw_sources = raw.get("sources")
    if isinstance(raw_sources, list):
        for item in raw_sources:
            cleaned = _clean_source(item)
            if cleaned:
                call["sources"].append(cleaned)
    page = _clean_page(raw.get("page"))
    if page:
        call["page"] = page
    err = raw.get("error")
    if isinstance(err, dict) and err.get("code"):
        call["error"] = {"code": str(err.get("code"))[:120]}
    elif isinstance(err, str) and err:
        call["error"] = {"code": err[:120]}
    return call


def _clean_server_steps(raw_steps: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(raw_steps, list):
        return out
    for pos, raw_step in enumerate(raw_steps):
        if not isinstance(raw_step, dict):
            continue
        raw_calls = raw_step.get("calls")
        if not isinstance(raw_calls, list):
            continue
        calls: list[dict[str, Any]] = []
        for raw_call in raw_calls:
            cleaned = _clean_server_call(raw_call)
            if cleaned:
                cleaned["index"] = len(calls)
                calls.append(cleaned)
        if not calls:
            continue
        out.append({"index": _as_int(raw_step.get("index"), pos), "calls": calls})
    return out


def _clean_annotations(raw_annotations: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(raw_annotations, list):
        return out
    for item in raw_annotations:
        if not isinstance(item, dict):
            continue
        source = item.get("url_citation") if isinstance(item.get("url_citation"), dict) else item
        url = str(source.get("url") or "").strip()
        if not url:
            continue
        start = max(0, _as_int(source.get("start_index"), 0))
        end = max(start, _as_int(source.get("end_index"), start))
        out.append(
            {
                "type": "url_citation",
                "url": url[:2000],
                "title": str(source.get("title") or url)[:500],
                "start_index": start,
                "end_index": end,
            }
        )
    return out


def _normalize_server_tool_event(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    etype = str(raw.get("type") or "")
    if etype not in ("step_reasoning_done", "call_started", "call_completed"):
        return None
    out: dict[str, Any] = {"type": "server_tool_event", "event": etype}
    if raw.get("step") is not None:
        out["step"] = _as_int(raw.get("step"), 0)
    call = _clean_server_call(raw.get("call"))
    if call:
        out["call"] = call
    return out


def _live_steps_from_calls(live: dict[tuple[int, int], dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[int, list[dict[str, Any]]] = {}
    for (step, _idx), call in live.items():
        groups.setdefault(step, []).append(call)
    return [{"index": step, "calls": sorted(calls, key=lambda c: c["index"])} for step, calls in sorted(groups.items())]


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


# ---------------------------------------------------------------- client
class DeepSeekClient:
    """Streaming client for OpenAI-compatible and Anthropic-compatible APIs.

    The historical class name is kept so existing imports keep working.
    """

    def __init__(
        self,
        connect_timeout: float = 15.0,
        read_timeout: float = 180.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=60.0, pool=15.0)
        self.transport = transport

    def _headers(self, cfg: dict[str, Any], stream: bool = True) -> dict[str, str]:
        protocol = provider_protocol(cfg)
        key = str(cfg.get("api_key") or "").strip()
        label = _short_label(cfg)
        if not key and provider_key_required(cfg):
            raise LLMError(f"还没有配置 {label} API Key，请先打开左下角「设置」填写。", "no_api_key")
        accept = "text/event-stream" if stream else "application/json"
        if protocol == ANTHROPIC_NATIVE:
            headers = {
                "Content-Type": "application/json",
                "Accept": accept,
                "anthropic-version": ANTHROPIC_VERSION,
                "User-Agent": USER_AGENT,
            }
            if key:
                headers["x-api-key"] = key
            return headers
        headers = {
            "Content-Type": "application/json",
            "Accept": accept,
            "User-Agent": USER_AGENT,
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def chat_stream(
        self,
        messages: Any,
        cfg: dict[str, Any],
        tools: list[dict[str, Any]] | None = None,
        allow_multimodal: bool = False,
        web_search: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        if provider_protocol(cfg) == ANTHROPIC_NATIVE:
            async for event in self._chat_stream_anthropic(messages, cfg, tools=tools, allow_multimodal=allow_multimodal):
                yield event
            return
        async for event in self._chat_stream_openai(
            messages,
            cfg,
            tools=tools,
            allow_multimodal=allow_multimodal,
            web_search=web_search,
        ):
            yield event

    async def _chat_stream_openai(
        self,
        messages: Any,
        cfg: dict[str, Any],
        tools: list[dict[str, Any]] | None = None,
        allow_multimodal: bool = False,
        web_search: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        label = _short_label(cfg)
        headers = self._headers(cfg, stream=True)
        url = chat_completions_url(str(cfg.get("base_url") or ""))
        payload = build_payload(
            messages,
            cfg,
            stream=True,
            tools=tools,
            allow_multimodal=allow_multimodal,
            web_search=web_search,
        )
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        raise _error_from_body(resp.status_code, body.decode("utf-8", errors="replace"), label)
                    finish_reason: str | None = None
                    tool_acc: dict[int, dict[str, Any]] = {}
                    live_server_calls: dict[tuple[int, int], dict[str, Any]] = {}
                    final_server_calls: list[Any] | None = None
                    final_annotations: list[Any] | None = None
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
                            raise LLMError(f"{label} 返回错误：{msg or '未知错误'}", "stream_error")
                        usage = obj.get("usage")
                        if usage:
                            yield {"type": "usage", "usage": usage}
                        choices = obj.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0] or {}
                        is_full_message = "message" in choice and "delta" not in choice
                        delta = choice.get("delta") or choice.get("message") or {}
                        if not isinstance(delta, dict):
                            delta = {}
                        raw_server_event = choice.get("server_tool_event")
                        if raw_server_event is None:
                            raw_server_event = delta.get("server_tool_event")
                        server_event = _normalize_server_tool_event(raw_server_event)
                        if server_event:
                            call = server_event.get("call")
                            if isinstance(call, dict):
                                step = _as_int(server_event.get("step"), 0)
                                key = (step, _as_int(call.get("index"), 0))
                                if server_event.get("event") == "call_started":
                                    live_server_calls[key] = call
                                elif server_event.get("event") == "call_completed":
                                    base = live_server_calls.get(key)
                                    if base is not None:
                                        merged = dict(base)
                                        for field in ("status", "sources", "page", "error"):
                                            if field in call:
                                                merged[field] = call[field]
                                        live_server_calls[key] = merged
                                        server_event["call"] = merged
                                    else:
                                        live_server_calls[key] = call
                            yield server_event
                        if isinstance(delta.get("server_tool_calls"), list):
                            final_server_calls = delta.get("server_tool_calls")
                        if isinstance(delta.get("annotations"), list):
                            final_annotations = delta.get("annotations")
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
                    if final_server_calls is not None or final_annotations is not None or live_server_calls:
                        steps_raw = final_server_calls
                        if steps_raw is None:
                            steps_raw = _live_steps_from_calls(live_server_calls)
                        steps = _clean_server_steps(steps_raw)
                        annotations_clean = _clean_annotations(final_annotations)
                        if steps or annotations_clean:
                            yield {
                                "type": "server_tool_result",
                                "server_tool_calls": steps,
                                "annotations": annotations_clean,
                            }
                    yield {"type": "done", "finish_reason": finish_reason}
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"请求 {label} 超时，请检查网络后重试。", "timeout") from exc
        except httpx.RequestError as exc:
            logger.warning("%s request error: %s", label, exc)
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc

    @staticmethod
    def _map_anthropic_stop(reason: Any) -> str | None:
        if not isinstance(reason, str) or not reason:
            return None
        return {
            "end_turn": "stop",
            "tool_use": "tool_calls",
            "max_tokens": "length",
            "stop_sequence": "stop",
            "refusal": "content_filter",
        }.get(reason, reason)

    async def _chat_stream_anthropic(
        self,
        messages: Any,
        cfg: dict[str, Any],
        tools: list[dict[str, Any]] | None = None,
        allow_multimodal: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        label = _short_label(cfg)
        headers = self._headers(cfg, stream=True)
        url = anthropic_messages_url(str(cfg.get("base_url") or "https://api.anthropic.com"))
        payload = build_anthropic_payload(messages, cfg, stream=True, tools=tools, allow_multimodal=allow_multimodal)
        try:
            async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as resp:
                    if resp.status_code != 200:
                        body = await resp.aread()
                        raise _error_from_body(resp.status_code, body.decode("utf-8", errors="replace"), label)
                    finish_reason: str | None = None
                    tool_acc: dict[int, dict[str, Any]] = {}
                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line or line.startswith(":") or line.startswith("event:"):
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
                            logger.debug("Ignoring malformed Anthropic SSE line: %.160s", data)
                            continue
                        if not isinstance(obj, dict):
                            continue
                        etype = obj.get("type")
                        if etype == "error":
                            err = obj.get("error") if isinstance(obj.get("error"), dict) else {}
                            msg = str(err.get("message") or obj.get("message") or "未知错误")
                            raise LLMError(f"{label} 返回错误：{msg}", "stream_error")
                        if etype == "message_start":
                            message_obj = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                            usage = message_obj.get("usage")
                            if isinstance(usage, dict):
                                yield {"type": "usage", "usage": usage}
                            continue
                        if etype == "content_block_start":
                            try:
                                idx = int(obj.get("index", 0))
                            except (TypeError, ValueError):
                                idx = 0
                            cb = obj.get("content_block") if isinstance(obj.get("content_block"), dict) else {}
                            ctype = cb.get("type")
                            if ctype == "tool_use":
                                tool_acc[idx] = {
                                    "id": str(cb.get("id") or ""),
                                    "name": str(cb.get("name") or ""),
                                    "arguments": "",
                                }
                            elif ctype == "text" and isinstance(cb.get("text"), str) and cb["text"]:
                                yield {"type": "content", "text": cb["text"]}
                            elif ctype == "thinking" and isinstance(cb.get("thinking"), str) and cb["thinking"]:
                                yield {"type": "reasoning", "text": cb["thinking"]}
                            continue
                        if etype == "content_block_delta":
                            try:
                                idx = int(obj.get("index", 0))
                            except (TypeError, ValueError):
                                idx = 0
                            delta = obj.get("delta") if isinstance(obj.get("delta"), dict) else {}
                            dtype = delta.get("type")
                            if dtype == "text_delta":
                                text = delta.get("text")
                                if isinstance(text, str) and text:
                                    yield {"type": "content", "text": text}
                            elif dtype == "thinking_delta":
                                text = delta.get("thinking")
                                if isinstance(text, str) and text:
                                    yield {"type": "reasoning", "text": text}
                            elif dtype == "input_json_delta":
                                if idx in tool_acc:
                                    piece = delta.get("partial_json")
                                    if isinstance(piece, str):
                                        tool_acc[idx]["arguments"] += piece
                            continue
                        if etype == "message_delta":
                            delta = obj.get("delta") if isinstance(obj.get("delta"), dict) else {}
                            if delta.get("stop_reason"):
                                finish_reason = self._map_anthropic_stop(delta.get("stop_reason"))
                            usage = obj.get("usage")
                            if isinstance(usage, dict):
                                yield {"type": "usage", "usage": usage}
                            continue
                        if etype == "message_stop":
                            break
                    if tool_acc:
                        calls: list[dict[str, Any]] = []
                        stamp = int(time.time() * 1000)
                        for idx in sorted(tool_acc.keys()):
                            entry = tool_acc[idx]
                            if not entry["name"]:
                                continue
                            if not entry["id"]:
                                entry["id"] = f"toolu_{idx}_{stamp}"
                            calls.append(
                                {
                                    "id": entry["id"],
                                    "type": "function",
                                    "function": {
                                        "name": entry["name"],
                                        "arguments": entry["arguments"] or "{}",
                                    },
                                }
                            )
                        if calls:
                            yield {"type": "tool_calls", "tool_calls": calls}
                    yield {"type": "done", "finish_reason": finish_reason}
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"请求 {label} 超时，请检查网络后重试。", "timeout") from exc
        except httpx.RequestError as exc:
            logger.warning("%s request error: %s", label, exc)
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc

    async def test_connection(self, cfg: dict[str, Any]) -> str:
        if provider_protocol(cfg) == ANTHROPIC_NATIVE:
            return await self._test_connection_anthropic(cfg)
        return await self._test_connection_openai(cfg)

    async def _test_connection_openai(self, cfg: dict[str, Any]) -> str:
        label = _short_label(cfg)
        headers = self._headers(cfg, stream=False)
        url = chat_completions_url(str(cfg.get("base_url") or ""))
        model_id = str(cfg.get("model") or DEFAULT_MODEL)
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": "user", "content": "你好"}],
            "max_tokens": 16,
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
                # OpenAI reasoning models reject `max_tokens` and require
                # `max_completion_tokens`; retry once when that is the only issue.
                if resp.status_code == 400 and "max_tokens" in resp.text.lower():
                    retry_payload = dict(payload)
                    retry_payload.pop("max_tokens", None)
                    retry_payload["max_completion_tokens"] = 16
                    resp = await client.post(url, headers=headers, json=retry_payload)
            if resp.status_code != 200:
                raise _error_from_body(resp.status_code, resp.text, label)
            try:
                data = resp.json()
            except Exception:
                data = {}
            return str(data.get("model") or model_id or "deepseek")
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"连接 {label} 超时，请检查网络。", "timeout") from exc
        except httpx.RequestError as exc:
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc

    async def _test_connection_anthropic(self, cfg: dict[str, Any]) -> str:
        label = _short_label(cfg)
        headers = self._headers(cfg, stream=False)
        url = anthropic_messages_url(str(cfg.get("base_url") or "https://api.anthropic.com"))
        model_id = str(cfg.get("model") or "claude-sonnet-4-5")
        payload: dict[str, Any] = {
            "model": model_id,
            "max_tokens": 16,
            "messages": [{"role": "user", "content": "你好"}],
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0),
                transport=self.transport,
            ) as client:
                resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                raise _error_from_body(resp.status_code, resp.text, label)
            try:
                data = resp.json()
            except Exception:
                data = {}
            return str(data.get("model") or model_id)
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"连接 {label} 超时，请检查网络。", "timeout") from exc
        except httpx.RequestError as exc:
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc

    # ------------------------------------------------------------ models API
    async def fetch_models(self, cfg: dict[str, Any]) -> list[dict[str, str]]:
        """Fetch the provider's model list, normalized to [{id, name}]."""
        protocol = provider_protocol(cfg)
        label = _short_label(cfg)
        headers = self._headers(cfg, stream=False)
        base = str(cfg.get("base_url") or "")
        if protocol == ANTHROPIC_NATIVE:
            return await self._fetch_models_anthropic(base, headers, label)
        return await self._fetch_models_openai(base, headers, label)

    @staticmethod
    def _parse_model_items(data: Any) -> list[dict[str, str]]:
        items: Any = None
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ("data", "models", "result", "items"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in items or []:
            mid: Any = None
            name: Any = None
            if isinstance(item, str):
                mid = item
            elif isinstance(item, dict):
                mid = (
                    item.get("id")
                    or item.get("model")
                    or item.get("model_name")
                    or item.get("modelName")
                    or item.get("name")
                )
                name = item.get("display_name") or item.get("displayName") or item.get("name")
            if not isinstance(mid, str):
                continue
            mid = mid.strip()
            if not mid or mid in seen:
                continue
            seen.add(mid)
            display = name.strip() if isinstance(name, str) and name.strip() else mid
            out.append({"id": mid, "name": display})
        return out

    async def _fetch_models_openai(self, base: str, headers: dict[str, str], label: str) -> list[dict[str, str]]:
        url = models_url(base, OPENAI_COMPATIBLE)
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0),
                transport=self.transport,
            ) as client:
                resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                raise _error_from_body(resp.status_code, resp.text, label)
            try:
                data = resp.json()
            except Exception as exc:
                raise LLMError("模型列表返回格式无法解析。", "bad_response") from exc
            models = self._parse_model_items(data)
            if not models:
                raise LLMError("接口返回了空的模型列表。", "empty_models")
            return models
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"获取 {label} 模型列表超时，请检查网络。", "timeout") from exc
        except httpx.RequestError as exc:
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc

    async def _fetch_models_anthropic(self, base: str, headers: dict[str, str], label: str) -> list[dict[str, str]]:
        url = models_url(base or "https://api.anthropic.com", ANTHROPIC_NATIVE)
        all_items: list[dict[str, str]] = []
        seen: set[str] = set()
        after_id: str | None = None
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=10.0),
                transport=self.transport,
            ) as client:
                for _page in range(5):
                    params: dict[str, Any] = {"limit": 1000}
                    if after_id:
                        params["after_id"] = after_id
                    resp = await client.get(url, headers=headers, params=params)
                    if resp.status_code != 200:
                        raise _error_from_body(resp.status_code, resp.text, label)
                    try:
                        data = resp.json()
                    except Exception as exc:
                        raise LLMError("模型列表返回格式无法解析。", "bad_response") from exc
                    page_items = self._parse_model_items(data)
                    for item in page_items:
                        if item["id"] not in seen:
                            seen.add(item["id"])
                            all_items.append(item)
                    has_more = bool(data.get("has_more")) if isinstance(data, dict) else False
                    last_id = data.get("last_id") if isinstance(data, dict) else None
                    if not has_more or not isinstance(last_id, str) or not last_id or last_id == after_id:
                        break
                    after_id = last_id
            if not all_items:
                raise LLMError("接口返回了空的模型列表。", "empty_models")
            return all_items
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMError(f"获取 {label} 模型列表超时，请检查网络。", "timeout") from exc
        except httpx.RequestError as exc:
            raise LLMError(f"无法连接到 {label}，请检查网络或 API 地址。", "network_error") from exc