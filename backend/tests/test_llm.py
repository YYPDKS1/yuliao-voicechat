import asyncio
import json

import httpx
import pytest

from config import DEFAULT_CONFIG
from llm import DeepSeekClient, LLMError, build_payload, chat_completions_url


def make_cfg(**overrides):
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({"api_key": "sk-test-key"})
    cfg.update(overrides)
    return cfg


def test_url_builder():
    assert chat_completions_url("https://api.deepseek.com") == "https://api.deepseek.com/chat/completions"
    assert chat_completions_url("https://api.deepseek.com/") == "https://api.deepseek.com/chat/completions"
    assert chat_completions_url("http://localhost:11434/v1") == "http://localhost:11434/v1/chat/completions"
    assert chat_completions_url("https://x.test/chat/completions") == "https://x.test/chat/completions"


def test_payload_fast_mode_explicitly_disables_thinking():
    cfg = make_cfg(model="deepseek-v4-flash", thinking=False)
    payload = build_payload([{"role": "user", "content": "你好"}], cfg)
    assert payload["model"] == "deepseek-v4-flash"
    assert payload["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in payload
    assert payload["messages"][0]["role"] == "system"
    assert payload["stream"] is True
    assert payload["stream_options"] == {"include_usage": True}


def test_payload_thinking_mode():
    cfg = make_cfg(model="deepseek-v4-pro", thinking=True, reasoning_effort="max")
    payload = build_payload([{"role": "user", "content": "你好"}], cfg)
    assert payload["model"] == "deepseek-v4-pro"
    assert payload["thinking"] == {"type": "enabled"}
    assert payload["reasoning_effort"] == "max"


def test_payload_omits_deepseek_fields_for_other_endpoints():
    cfg = make_cfg(provider="custom", protocol="openai", base_url="http://localhost:1234/v1", model="qwen3", thinking=True)
    payload = build_payload([{"role": "user", "content": "hi"}], cfg)
    assert "thinking" not in payload
    assert "stream_options" not in payload
    assert "reasoning_effort" not in payload


def test_payload_rejects_empty_messages():
    with pytest.raises(LLMError):
        build_payload([], make_cfg())


def test_stream_success_with_reasoning_and_content():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        sse = (
            'data: {"choices":[{"delta":{"reasoning_content":"先想"}}]}\n\n'
            'data: {"choices":[{"delta":{"reasoning_content":"一下"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"你好"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"呀！"},"finish_reason":"stop"}]}\n\n'
            'data: {"choices":[],"usage":{"total_tokens":42}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    cfg = make_cfg(model="deepseek-v4-pro", thinking=True)
    events = asyncio.run(_collect(client.chat_stream([{"role": "user", "content": "你好"}], cfg)))
    assert captured["url"] == "https://api.deepseek.com/chat/completions"
    assert captured["auth"] == "Bearer sk-test-key"
    assert captured["body"]["thinking"] == {"type": "enabled"}
    assert "".join(e["text"] for e in events if e["type"] == "reasoning") == "先想一下"
    assert "".join(e["text"] for e in events if e["type"] == "content") == "你好呀！"
    assert events[-1] == {"type": "done", "finish_reason": "stop"}
    assert any(e["type"] == "usage" and e["usage"]["total_tokens"] == 42 for e in events)


async def _collect(agen):
    return [event async for event in agen]


def test_stream_http_errors_are_friendly():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Authentication Fails", "type": "auth"}})

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(_collect(client.chat_stream([{"role": "user", "content": "你好"}], make_cfg())))
    assert exc_info.value.code == "auth_error"
    assert "API Key" in exc_info.value.message

    def handler_402(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": {"message": "Insufficient Balance"}})

    client = DeepSeekClient(transport=httpx.MockTransport(handler_402))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(_collect(client.chat_stream([{"role": "user", "content": "你好"}], make_cfg())))
    assert exc_info.value.code == "insufficient_balance"

    def handler_400(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Model Not Exist"}})

    client = DeepSeekClient(transport=httpx.MockTransport(handler_400))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(_collect(client.chat_stream([{"role": "user", "content": "你好"}], make_cfg())))
    assert exc_info.value.code == "invalid_model"


def test_missing_key_raises_before_network():
    client = DeepSeekClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    cfg = make_cfg(api_key="")
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(_collect(client.chat_stream([{"role": "user", "content": "你好"}], cfg)))
    assert exc_info.value.code == "no_api_key"


def test_connection_test_success():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["stream"] is False
        assert body["thinking"] == {"type": "disabled"}
        return httpx.Response(200, json={"model": "deepseek-v4-flash"})

    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    model = asyncio.run(client.test_connection(make_cfg()))
    assert model == "deepseek-v4-flash"