import asyncio
import json
from pathlib import Path

import httpx
import pytest

from config import ConfigError, ConfigStore, DEFAULT_CONFIG
from llm import (
    DeepSeekClient,
    LLMError,
    anthropic_messages_url,
    build_anthropic_payload,
    chat_completions_url,
    models_url,
)
from providers import API_PROVIDERS, PROVIDER_BY_ID


def make_cfg(**overrides):
    cfg = dict(DEFAULT_CONFIG)
    cfg["api_key"] = "sk-test-key"
    if "provider" in overrides and "base_url" not in overrides:
        prov = PROVIDER_BY_ID.get(overrides["provider"])
        if prov and prov.get("base_url"):
            cfg["base_url"] = prov["base_url"]
            cfg["protocol"] = prov["protocol"]
    cfg.update(overrides)
    return cfg


async def collect(agen):
    return [event async for event in agen]


def test_provider_catalog_is_complete_and_valid():
    ids = [p["id"] for p in API_PROVIDERS]
    assert len(ids) == len(set(ids))
    assert len(ids) >= 20
    for required in (
        "deepseek",
        "openai",
        "anthropic",
        "gemini",
        "openrouter",
        "xai",
        "groq",
        "siliconflow",
        "dashscope",
        "moonshot",
        "zhipu",
        "ark",
        "qianfan",
        "hunyuan",
        "ollama",
        "lmstudio",
        "custom",
    ):
        assert required in PROVIDER_BY_ID
    for p in API_PROVIDERS:
        assert p["name"] and p["desc"]
        assert p["protocol"] in ("openai", "anthropic")
        assert p["id"] == "custom" or p["base_url"].startswith(("http://", "https://"))
        assert isinstance(p["default_models"], list)
        assert isinstance(p["key_required"], bool)
    assert PROVIDER_BY_ID["anthropic"]["protocol"] == "anthropic"
    assert PROVIDER_BY_ID["ollama"]["key_required"] is False


def test_config_provider_switch_clears_foreign_key_and_persists(tmp_path: Path):
    store = ConfigStore(tmp_path)
    store.update({"api_key": "sk-deep"})
    pub = store.update(
        {
            "provider": "openai",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o",
            "thinking": True,
        }
    )
    assert pub["provider"] == "openai"
    assert pub["protocol"] == "openai"
    assert pub["has_api_key"] is False  # old DeepSeek key must not leak to OpenAI
    assert pub["base_url"] == "https://api.openai.com/v1"

    pub = store.update({"api_key": "sk-openai"})
    assert pub["has_api_key"] is True and pub["api_key_hint"].endswith("enai")
    # Switching provider without a base URL adopts that provider's default endpoint.
    pub = store.update({"provider": "anthropic", "model": "claude-sonnet-4-5"})
    assert pub["protocol"] == "anthropic"
    assert pub["base_url"] == "https://api.anthropic.com"
    assert pub["has_api_key"] is False

    store.update({"api_key": "sk-ant-secret"})
    reloaded = ConfigStore(tmp_path)
    cfg = reloaded.get()
    assert cfg["provider"] == "anthropic"
    assert cfg["protocol"] == "anthropic"
    assert cfg["api_key"] == "sk-ant-secret"
    assert cfg["model"] == "claude-sonnet-4-5"


def test_config_custom_provider_and_validation(tmp_path: Path):
    store = ConfigStore(tmp_path)
    pub = store.update(
        {
            "provider": "custom",
            "protocol": "anthropic",
            "base_url": "https://proxy.example.com",
            "model": "my-claude",
            "api_key": "sk-custom",
        }
    )
    assert pub["provider"] == "custom" and pub["protocol"] == "anthropic"
    assert pub["base_url"] == "https://proxy.example.com"

    # Custom provider can switch protocol while keeping the same endpoint/key.
    pub = store.update({"protocol": "openai"})
    assert pub["protocol"] == "openai" and pub["has_api_key"] is True

    for bad in (
        {"provider": "nope"},
        {"protocol": "grpc"},
        {"provider": "custom", "base_url": "not-a-url"},
    ):
        with pytest.raises(ConfigError):
            store.update(bad)
    # Built-in providers always use their own protocol.
    pub = store.update({"provider": "deepseek", "protocol": "anthropic"})
    assert pub["protocol"] == "openai"
    assert pub["base_url"] == "https://api.deepseek.com"


def test_legacy_config_infers_provider(tmp_path: Path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "config.json").write_text(
        json.dumps({"api_key": "sk-old", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3"}),
        encoding="utf-8",
    )
    cfg = ConfigStore(old).get()
    assert cfg["provider"] == "custom" and cfg["protocol"] == "openai"
    assert cfg["api_key"] == "sk-old" and cfg["model"] == "qwen3"

    old2 = tmp_path / "old2"
    old2.mkdir()
    (old2 / "config.json").write_text(
        json.dumps({"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"}),
        encoding="utf-8",
    )
    cfg2 = ConfigStore(old2).get()
    assert cfg2["provider"] == "deepseek" and cfg2["protocol"] == "openai"
    assert cfg2["model"] == "deepseek-flash"

    old3 = tmp_path / "old3"
    old3.mkdir()
    (old3 / "config.json").write_text(
        json.dumps({"base_url": "https://my-anthropic-proxy.example", "model": "claude-x"}),
        encoding="utf-8",
    )
    cfg3 = ConfigStore(old3).get()
    assert cfg3["provider"] == "custom" and cfg3["protocol"] == "anthropic"


def test_url_builders_multi_protocol_and_query():
    assert chat_completions_url("https://api.deepseek.com/chat/completions/") == "https://api.deepseek.com/chat/completions"
    assert anthropic_messages_url("https://api.anthropic.com") == "https://api.anthropic.com/v1/messages"
    assert anthropic_messages_url("https://api.anthropic.com/v1") == "https://api.anthropic.com/v1/messages"
    assert anthropic_messages_url("https://proxy.test/v1/messages") == "https://proxy.test/v1/messages"
    assert models_url("https://api.openai.com/v1", "openai") == "https://api.openai.com/v1/models"
    assert models_url("https://api.anthropic.com", "anthropic") == "https://api.anthropic.com/v1/models"
    assert models_url("https://api.openai.com/v1/models", "openai") == "https://api.openai.com/v1/models"
    azure = "https://res.openai.azure.com/openai/v1?api-version=2025-04-01-preview"
    assert chat_completions_url(azure) == "https://res.openai.azure.com/openai/v1/chat/completions?api-version=2025-04-01-preview"
    assert models_url(azure, "openai") == "https://res.openai.azure.com/openai/v1/models?api-version=2025-04-01-preview"


def test_anthropic_payload_conversion_with_tools_and_image():
    cfg = make_cfg(
        provider="anthropic",
        protocol="anthropic",
        base_url="https://api.anthropic.com",
        model="claude-sonnet-4-5",
        thinking=True,
        reasoning_effort="high",
    )
    tools = [
        {
            "type": "function",
            "function": {
                "name": "launch_app",
                "description": "打开应用",
                "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            },
        }
    ]
    image = "data:image/jpeg;base64,QUJD"
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "打开记事本"}, {"type": "image_url", "image_url": {"url": image}}]},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "launch_app", "arguments": '{"name":"notepad"}'}}
            ],
            "reasoning_content": "需要打开应用",
        },
        {"role": "tool", "tool_call_id": "call_1", "content": '{"ok": true}'},
        {"role": "user", "content": [{"type": "text", "text": "操作后的屏幕"}]},
    ]
    payload = build_anthropic_payload(messages, cfg, stream=True, tools=tools, allow_multimodal=True)
    assert payload["model"] == "claude-sonnet-4-5"
    assert payload["stream"] is True
    assert "电脑" in payload["system"] or "语音助手" in payload["system"]
    assert payload["tools"][0]["name"] == "launch_app"
    assert payload["tools"][0]["input_schema"]["required"] == ["name"]
    # Tool history forces the reliable non-thinking path.
    assert "thinking" not in payload
    assert payload["temperature"] == 0.7
    assert payload["max_tokens"] == 4096

    first_user = payload["messages"][0]
    assert first_user["role"] == "user"
    assert first_user["content"][0] == {"type": "text", "text": "打开记事本"}
    assert first_user["content"][1] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"},
    }
    assistant = payload["messages"][1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == [
        {"type": "tool_use", "id": "call_1", "name": "launch_app", "input": {"name": "notepad"}}
    ]
    # Tool result + following screenshot user message are merged into one user turn.
    merged_user = payload["messages"][2]
    assert merged_user["role"] == "user"
    assert merged_user["content"][0]["type"] == "tool_result"
    assert merged_user["content"][0]["tool_use_id"] == "call_1"
    assert merged_user["content"][1] == {"type": "text", "text": "操作后的屏幕"}


def test_anthropic_payload_plain_thinking():
    cfg = make_cfg(
        provider="anthropic",
        protocol="anthropic",
        base_url="https://api.anthropic.com",
        model="claude-sonnet-4-5",
        thinking=True,
        reasoning_effort="max",
    )
    payload = build_anthropic_payload([{"role": "user", "content": "你好"}], cfg, stream=True)
    assert payload["thinking"] == {"type": "enabled", "budget_tokens": 4096}
    assert payload["max_tokens"] == 8192
    assert "temperature" not in payload
    assert payload["messages"] == [{"role": "user", "content": [{"type": "text", "text": "你好"}]}]


def test_anthropic_stream_headers_text_reasoning_and_tool_calls():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        sse = "\n\n".join(
            [
                'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":12,"output_tokens":1}}}',
                'event: content_block_start\ndata: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}',
                'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"thinking_delta","thinking":"先想"}}',
                'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}',
                'event: content_block_start\ndata: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}',
                'event: content_block_delta\ndata: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"我来帮你"}}',
                'event: content_block_start\ndata: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"toolu_abc","name":"launch_app","input":{}}}',
                'event: content_block_delta\ndata: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"name\\":"}}',
                'event: content_block_delta\ndata: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"\\"notepad\\"}"}}',
                'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":23}}',
                'event: message_stop\ndata: {"type":"message_stop"}',
            ]
        ) + "\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    cfg = make_cfg(provider="anthropic", protocol="anthropic", api_key="sk-ant-1", model="claude-sonnet-4-5")
    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    events = asyncio.run(collect(client.chat_stream([{"role": "user", "content": "打开记事本"}], cfg)))
    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"].get("x-api-key") == "sk-ant-1"
    assert captured["headers"].get("anthropic-version") == "2023-06-01"
    assert "authorization" not in captured["headers"]
    assert "thinking" not in captured["body"]
    assert "".join(e["text"] for e in events if e["type"] == "reasoning") == "先想"
    assert "".join(e["text"] for e in events if e["type"] == "content") == "我来帮你"
    calls = [e for e in events if e["type"] == "tool_calls"]
    assert len(calls) == 1 and calls[0]["tool_calls"][0]["id"] == "toolu_abc"
    assert json.loads(calls[0]["tool_calls"][0]["function"]["arguments"]) == {"name": "notepad"}
    assert events[-1] == {"type": "done", "finish_reason": "tool_calls"}
    assert any(e["type"] == "usage" and e["usage"].get("output_tokens") == 23 for e in events)


def test_anthropic_models_pagination_and_connection_test():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.headers.get("x-api-key") == "sk-ant-1"
        if request.method == "GET" and request.url.path == "/v1/models":
            if request.url.params.get("after_id") == "claude-b":
                return httpx.Response(200, json={"data": [{"id": "claude-c", "display_name": "Claude C"}], "has_more": False})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "claude-b", "display_name": "Claude B"},
                        {"id": "claude-a", "display_name": "Claude A"},
                        {"id": "claude-b", "display_name": "Claude B"},
                    ],
                    "has_more": True,
                    "last_id": "claude-b",
                },
            )
        if request.method == "POST" and request.url.path == "/v1/messages":
            body = json.loads(request.content)
            assert body["max_tokens"] == 16 and body["stream"] is False
            return httpx.Response(200, json={"model": "claude-sonnet-4-5"})
        return httpx.Response(404)

    cfg = make_cfg(provider="anthropic", protocol="anthropic", api_key="sk-ant-1", model="claude-sonnet-4-5")
    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    models = asyncio.run(client.fetch_models(cfg))
    assert [m["id"] for m in models] == ["claude-b", "claude-a", "claude-c"]
    assert models[2]["name"] == "Claude C"
    assert asyncio.run(client.test_connection(cfg)) == "claude-sonnet-4-5"
    assert any(r.method == "POST" for r in calls)


def test_openai_compatible_models_and_max_tokens_retry():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers.get("authorization") == "Bearer sk-openai"
        if request.method == "GET" and request.url.path == "/v1/models":
            return httpx.Response(
                200,
                json={"object": "list", "data": [{"id": "gpt-4o"}, {"id": "o3"}, {"id": "gpt-4o"}]},
            )
        if request.method == "POST" and request.url.path == "/v1/chat/completions":
            body = json.loads(request.content)
            if "max_tokens" in body:
                return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens' is not supported with this model."}})
            assert body.get("max_completion_tokens") == 16
            assert "thinking" not in body
            return httpx.Response(200, json={"model": "o3"})
        return httpx.Response(404)

    cfg = make_cfg(
        provider="openai",
        protocol="openai",
        base_url="https://api.openai.com/v1",
        api_key="sk-openai",
        model="o3",
        thinking=True,
    )
    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    models = asyncio.run(client.fetch_models(cfg))
    assert [m["id"] for m in models] == ["gpt-4o", "o3"]
    assert asyncio.run(client.test_connection(cfg)) == "o3"
    posts = [r for r in seen if r.method == "POST"]
    assert len(posts) == 2


def test_local_provider_allows_empty_key():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        if request.method == "GET":
            return httpx.Response(200, json={"models": [{"name": "llama3:8b"}]})
        return httpx.Response(200, json={"model": "llama3:8b"})

    cfg = make_cfg(
        provider="ollama",
        protocol="openai",
        base_url="http://127.0.0.1:11434/v1",
        api_key="",
        model="llama3:8b",
    )
    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    models = asyncio.run(client.fetch_models(cfg))
    assert models == [{"id": "llama3:8b", "name": "llama3:8b"}]
    assert asyncio.run(client.test_connection(cfg)) == "llama3:8b"


def test_anthropic_auth_error_is_provider_aware():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}})

    cfg = make_cfg(provider="anthropic", protocol="anthropic", api_key="sk-ant-bad", model="claude-sonnet-4-5")
    client = DeepSeekClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(client.test_connection(cfg))
    assert exc_info.value.code == "auth_error"
    assert "Anthropic" in exc_info.value.message
    assert "DeepSeek" not in exc_info.value.message


def test_missing_key_for_required_provider():
    cfg = make_cfg(provider="openai", protocol="openai", api_key="", model="gpt-4o")
    client = DeepSeekClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(LLMError) as exc_info:
        asyncio.run(client.test_connection(cfg))
    assert exc_info.value.code == "no_api_key"
    assert "OpenAI" in exc_info.value.message