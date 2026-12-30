"""Tests for DeepSeek official server-side web search (2.5.0)."""

from __future__ import annotations

import asyncio
import json
import queue
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from config import ConfigStore, DEFAULT_CONFIG
from llm import DeepSeekClient, LLMError, build_payload, web_search_available
from server import create_app
from test_server import FakeEngine

HEADERS = {"X-App-Token": "secret"}
SECRET_TOKEN = "secret"


def make_cfg(**overrides: Any) -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({"api_key": "sk-test-key"})
    cfg.update(overrides)
    return cfg


def sse(obj: dict[str, Any]) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def chunk(delta: dict[str, Any] | None = None, finish: str | None = None, *, server_tool_event: dict[str, Any] | None = None) -> str:
    choice: dict[str, Any] = {"index": 0, "delta": delta or {}, "finish_reason": finish}
    if server_tool_event is not None:
        choice["server_tool_event"] = server_tool_event
    return sse({"id": "cmpl-search", "object": "chat.completion.chunk", "choices": [choice]})


SEARCH_CALL_STARTED = {
    "index": 0,
    "id": "srvtoolu_s_01",
    "type": "deepseek_web_search",
    "kind": "search",
    "action": {"type": "search", "queries": ["宁波 今天 天气", "宁波 气温"]},
}

SEARCH_CALL_COMPLETED = {
    "index": 0,
    "id": "srvtoolu_s_01",
    "type": "deepseek_web_search",
    "kind": "search",
    "status": "completed",
    "sources": [
        {
            "type": "url",
            "url": "https://weather.example/nb",
            "title": "宁波天气预报",
            "snippet": "今天晴，最高气温 12℃。",
            "site_name": "示例天气",
            "site_icon": "https://cdn.example/icon.png",
            "published_at": "2026-12-30T01:00:00+00:00",
        }
    ],
}


def search_sse() -> str:
    steps = [{"index": 0, "reasoning_content": "", "calls": [SEARCH_CALL_COMPLETED]}]
    annotations = [
        {
            "type": "url_citation",
            "url_citation": {
                "url": "https://weather.example/nb",
                "title": "宁波天气预报",
                "start_index": 0,
                "end_index": 8,
            },
        }
    ]
    return "".join(
        [
            chunk({"reasoning_content": "用户问天气，需要联网搜索。"}),
            chunk({}, server_tool_event={"type": "step_reasoning_done", "step": 0}),
            chunk({}, server_tool_event={"type": "call_started", "step": 0, "call": SEARCH_CALL_STARTED}),
            chunk({}, server_tool_event={"type": "call_completed", "step": 0, "call": SEARCH_CALL_COMPLETED}),
            chunk({"content": "宁波今天晴，"}),
            chunk({"content": "气温约 12℃。"}),
            chunk({"content": "", "server_tool_calls": steps, "annotations": annotations}, finish="stop"),
            sse(
                {
                    "id": "cmpl-search",
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 80,
                        "total_tokens": 180,
                        "server_tool_use": {"tool_search": 1, "tool_fetch": 0, "tool_image_search": 0},
                    },
                }
            ),
            "data: [DONE]\n\n",
        ]
    )


def plain_sse(text: str) -> str:
    return "".join(
        [
            chunk({"content": text}),
            chunk({"content": ""}, finish="stop"),
            "data: [DONE]\n\n",
        ]
    )


async def collect(agen) -> list[dict[str, Any]]:
    return [event async for event in agen]


# ---------------------------------------------------------------------------
# Payload gating
# ---------------------------------------------------------------------------


def test_payload_enables_official_web_search_only_when_requested():
    messages = [{"role": "user", "content": "今天宁波天气怎么样？"}]
    cfg_off = make_cfg(thinking=False)
    assert "tools" not in build_payload(messages, cfg_off)
    assert "tools" not in build_payload(messages, cfg_off, web_search=False)

    payload = build_payload(messages, cfg_off, web_search=True)
    assert payload["tools"] == [{"type": "deepseek_web_search"}]
    assert "tool_choice" not in payload  # model decides whether to search
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["stream_options"] == {"include_usage": True}

    # Thinking on + official web search => DeepSeek's deep thinking search.
    payload_think = build_payload(messages, make_cfg(thinking=True, reasoning_effort="high"), web_search=True)
    assert payload_think["tools"] == [{"type": "deepseek_web_search"}]
    assert payload_think["thinking"] == {"type": "enabled"}
    assert payload_think["reasoning_effort"] == "high"


def test_payload_skips_web_search_for_unsupported_configs_or_function_tools():
    messages = [{"role": "user", "content": "hi"}]
    unsupported = [
        make_cfg(provider="custom", protocol="openai", base_url="https://api.deepseek.com", model="deepseek-flash"),
        make_cfg(provider="openai", base_url="https://api.openai.com/v1", model="deepseek-flash"),
        make_cfg(provider="deepseek", model="deepseek-v4-pro", thinking=True),
        make_cfg(provider="deepseek", protocol="anthropic", base_url="https://api.deepseek.com/anthropic", model="deepseek-flash"),
    ]
    for cfg in unsupported:
        assert web_search_available(cfg) is False, cfg
        assert "tools" not in build_payload(messages, cfg, web_search=True), cfg

    assert web_search_available(make_cfg(provider="deepseek", model="deepseek-flash")) is True
    fn_tools = [{"type": "function", "function": {"name": "screenshot", "parameters": {"type": "object"}}}]
    payload = build_payload(messages, make_cfg(), tools=fn_tools, web_search=True)
    assert payload["tools"] == fn_tools  # never mix server search with computer tools


# ---------------------------------------------------------------------------
# Streaming parser
# ---------------------------------------------------------------------------


def test_stream_parses_server_tool_events_and_final_annotations():
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, text=search_sse(), headers={"content-type": "text/event-stream"})

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    events = asyncio.run(
        collect(client.chat_stream([{"role": "user", "content": "宁波今天天气怎么样？"}], make_cfg(), web_search=True))
    )
    assert captured["body"]["tools"] == [{"type": "deepseek_web_search"}]
    assert captured["body"]["model"] == "deepseek-flash"
    assert captured["body"]["thinking"] == {"type": "disabled"}
    assert captured["body"]["stream"] is True
    assert captured["body"]["stream_options"] == {"include_usage": True}

    tool_events = [e for e in events if e["type"] == "server_tool_event"]
    assert [e["event"] for e in tool_events] == ["step_reasoning_done", "call_started", "call_completed"]
    started = tool_events[1]
    assert started["step"] == 0
    assert started["call"]["type"] == "deepseek_web_search"
    assert started["call"]["kind"] == "search"
    assert started["call"]["action"] == {"type": "search", "queries": ["宁波 今天 天气", "宁波 气温"]}
    completed = tool_events[2]
    assert completed["call"]["status"] == "completed"
    assert completed["call"]["sources"][0]["url"] == "https://weather.example/nb"
    assert completed["call"]["sources"][0]["site_name"] == "示例天气"

    assert "".join(e["text"] for e in events if e["type"] == "reasoning") == "用户问天气，需要联网搜索。"
    assert "".join(e["text"] for e in events if e["type"] == "content") == "宁波今天晴，气温约 12℃。"

    result = next(e for e in events if e["type"] == "server_tool_result")
    assert len(result["server_tool_calls"]) == 1 and result["server_tool_calls"][0]["index"] == 0
    call = result["server_tool_calls"][0]["calls"][0]
    assert call["id"] == "srvtoolu_s_01" and call["kind"] == "search"
    assert call["sources"][0]["title"] == "宁波天气预报"
    assert result["annotations"] == [
        {
            "type": "url_citation",
            "url": "https://weather.example/nb",
            "title": "宁波天气预报",
            "start_index": 0,
            "end_index": 8,
        }
    ]
    assert events[-1] == {"type": "done", "finish_reason": "stop"}


def test_stream_deep_search_open_page_and_find_in_page_events():
    call_open = {
        "index": 0,
        "id": "srvtoolu_ds_01",
        "type": "deepseek_web_search",
        "kind": "deep_search",
        "action": {"type": "open_page", "url": "https://tower.example/height"},
    }
    completed_open = {
        "index": 0,
        "id": "srvtoolu_ds_01",
        "type": "deepseek_web_search",
        "kind": "deep_search",
        "status": "completed",
        "page": {"url": "https://tower.example/height", "title": "Tokyo Tower", "published_at": None},
    }
    call_find = {
        "index": 1,
        "id": "srvtoolu_ds_02",
        "type": "deepseek_web_search",
        "kind": "deep_search",
        "action": {"type": "find_in_page", "url": "https://tower.example/height", "pattern": "333"},
    }
    completed_find = {
        "index": 1,
        "id": "srvtoolu_ds_02",
        "type": "deepseek_web_search",
        "kind": "deep_search",
        "status": "failed",
        "error": {"code": "unavailable"},
    }
    body = "".join(
        [
            chunk({}, server_tool_event={"type": "step_reasoning_done", "step": 0}),
            chunk({"reasoning_content": "先打开官网。"}),
            chunk({}, server_tool_event={"type": "call_started", "step": 1, "call": call_open}),
            chunk({}, server_tool_event={"type": "call_completed", "step": 1, "call": completed_open}),
            chunk({}, server_tool_event={"type": "call_started", "step": 1, "call": call_find}),
            chunk({}, server_tool_event={"type": "call_completed", "step": 1, "call": completed_find}),
            chunk({"content": "东京塔更高。"}, finish="stop"),
            "data: [DONE]\n\n",
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    events = asyncio.run(
        collect(client.chat_stream([{"role": "user", "content": "哪个塔更高？"}], make_cfg(thinking=True), web_search=True))
    )
    completed_events = [e for e in events if e["type"] == "server_tool_event" and e["event"] == "call_completed"]
    assert len(completed_events) == 2
    assert completed_events[0]["step"] == 1
    assert completed_events[0]["call"]["page"] == {
        "url": "https://tower.example/height",
        "title": "Tokyo Tower",
        "published_at": "",
    }
    assert completed_events[1]["call"]["action"] == {
        "type": "find_in_page",
        "url": "https://tower.example/height",
        "pattern": "333",
    }
    assert completed_events[1]["call"]["error"] == {"code": "unavailable"}
    # Final full steps were absent: the parser builds them from live events.
    result = next(e for e in events if e["type"] == "server_tool_result")
    calls = result["server_tool_calls"][0]["calls"]
    assert [c["id"] for c in calls] == ["srvtoolu_ds_01", "srvtoolu_ds_02"]
    assert calls[0]["action"]["type"] == "open_page" and calls[1]["action"]["pattern"] == "333"
    assert result["annotations"] == []


def test_web_search_api_errors_are_friendly():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"message": "tools: other tools cannot be used together with `deepseek_web_search`, `deepseek_read_url` yet"}},
        )

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(collect(client.chat_stream([{"role": "user", "content": "hi"}], make_cfg(), web_search=True)))
    assert exc_info.value.code == "web_search_unsupported"
    assert "DeepSeek 官方" in exc_info.value.message and "deepseek-flash" in exc_info.value.message
    assert exc_info.value.status == 400


# ---------------------------------------------------------------------------
# WebSocket integration
# ---------------------------------------------------------------------------


def recv_until(ws, types: set[str], timeout: float = 6.0) -> list[dict[str, Any]]:
    q: queue.Queue = queue.Queue()

    def reader():
        while True:
            try:
                msg = ws.receive_json()
            except Exception as exc:  # pragma: no cover
                q.put({"_error": repr(exc)})
                return
            q.put(msg)
            if msg.get("type") in types:
                return

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    events: list[dict[str, Any]] = []
    while True:
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            raise AssertionError(f"timed out waiting for {types}, got {[e.get('type') for e in events]}")
        assert "_error" not in msg, msg
        events.append(msg)
        if msg.get("type") in types:
            return events


def test_ws_forwards_web_search_events_and_only_uses_search_for_answer(tmp_path: Path):
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        system_text = "\n".join(
            m.get("content", "") for m in body.get("messages", []) if isinstance(m, dict) and m.get("role") == "system"
        )
        if "【长期记忆整理】" in system_text:
            return httpx.Response(
                200,
                text=plain_sse(json.dumps({"add": [{"content": "用户关注宁波天气", "category": "其他"}], "update": [], "remove": []})),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(200, text=search_sse(), headers={"content-type": "text/event-stream"})

    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    llm = DeepSeekClient(transport=httpx.MockTransport(handler))
    app = create_app(store, engine, llm, token=SECRET_TOKEN)

    with TestClient(app) as client:
        put = client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "model": "deepseek-flash", "thinking": False})
        assert put.status_code == 200 and put.json()["config"]["web_search_enabled"] is True
        with client.websocket_connect(f"/ws?token={SECRET_TOKEN}") as ws:
            ws.send_json({"type": "chat", "request_id": "s1", "messages": [{"role": "user", "content": "宁波今天天气怎么样？"}]})
            events = recv_until(ws, {"memory_updated"})

    assert bodies[0]["tools"] == [{"type": "deepseek_web_search"}]
    assert bodies[0]["model"] == "deepseek-flash"
    # Background memory extraction never declares web search.
    assert len(bodies) == 2 and "tools" not in bodies[1]

    types = [e["type"] for e in events]
    assert types[0] == "chat_start" and types[-2] == "chat_done" and types[-1] == "memory_updated"
    ws_search = [e for e in events if e["type"] == "web_search"]
    assert [e["stage"] for e in ws_search] == ["call_started", "call_completed"]
    assert ws_search[0]["request_id"] == "s1" and ws_search[0]["step"] == 0
    assert ws_search[0]["call"]["action"]["queries"] == ["宁波 今天 天气", "宁波 气温"]
    assert ws_search[1]["call"]["sources"][0]["url"] == "https://weather.example/nb"
    assert "".join(e.get("content", "") for e in events if e["type"] == "chat_delta") == "宁波今天晴，气温约 12℃。"
    done = events[-2]
    assert done["content"] == "宁波今天晴，气温约 12℃。"
    assert done["server_tool_calls"][0]["calls"][0]["id"] == "srvtoolu_s_01"
    assert done["annotations"][0]["url"] == "https://weather.example/nb" and done["annotations"][0]["end_index"] == 8


def test_ws_web_search_toggle_model_and_provider_gating(tmp_path: Path):
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        return httpx.Response(200, text=plain_sse("好的。"), headers={"content-type": "text/event-stream"})

    store = ConfigStore(tmp_path)
    app = create_app(store, FakeEngine(), DeepSeekClient(transport=httpx.MockTransport(handler)), token=SECRET_TOKEN)

    with TestClient(app) as client:
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test", "memory_enabled": False, "web_search_enabled": False})
        with client.websocket_connect(f"/ws?token={SECRET_TOKEN}") as ws:
            ws.send_json({"type": "chat", "request_id": "off", "messages": [{"role": "user", "content": "今天有什么新闻？"}]})
            recv_until(ws, {"chat_done"})
        assert "tools" not in bodies[-1]

        # Enabled globally but Pro model cannot use the official web tools.
        client.put("/api/config", headers=HEADERS, json={"web_search_enabled": True, "model": "deepseek-v4-pro", "thinking": True})
        with client.websocket_connect(f"/ws?token={SECRET_TOKEN}") as ws:
            ws.send_json({"type": "chat", "request_id": "pro", "messages": [{"role": "user", "content": "今天有什么新闻？"}]})
            recv_until(ws, {"chat_done"})
        assert "tools" not in bodies[-1]

        # Custom (non-official) provider never uses the DeepSeek official channel.
        client.put(
            "/api/config",
            headers=HEADERS,
            json={"provider": "custom", "protocol": "openai", "base_url": "https://api.deepseek.com", "model": "deepseek-flash"},
        )
        with client.websocket_connect(f"/ws?token={SECRET_TOKEN}") as ws:
            ws.send_json({"type": "chat", "request_id": "custom", "messages": [{"role": "user", "content": "今天有什么新闻？"}]})
            recv_until(ws, {"chat_done"})
        assert "tools" not in bodies[-1]

        # Back to official deepseek-flash: the server tool is declared again.
        client.put(
            "/api/config",
            headers=HEADERS,
            json={"provider": "deepseek", "api_key": "sk-test", "base_url": "https://api.deepseek.com", "model": "deepseek-flash", "thinking": False},
        )
        with client.websocket_connect(f"/ws?token={SECRET_TOKEN}") as ws:
            ws.send_json({"type": "chat", "request_id": "flash", "messages": [{"role": "user", "content": "今天有什么新闻？"}]})
            events = recv_until(ws, {"chat_done", "chat_error"})
            assert events[-1]["type"] == "chat_done", events[-1]
            assert bodies[-1]["tools"] == [{"type": "deepseek_web_search"}]