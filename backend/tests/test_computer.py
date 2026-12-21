import asyncio
import base64
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from computer import COMPUTER_TOOLS, format_result_for_model, parse_tool_arguments
from config import ConfigStore
from llm import (
    DeepSeekClient,
    _error_from_body,
    _merge_tool_calls,
    build_payload,
    ensure_vision_cfg,
    model_supports_vision,
)
from server import _prune_old_screenshots as server_prune, create_app
from test_server import FakeEngine, sse_handler

SMALL_IMG = "data:image/jpeg;base64," + base64.b64encode(b"fakejpeg").decode()


class FakeComputer:
    def __init__(self, available=True, avail_err="", shot_ok=True):
        self.available = available
        self.avail_err = avail_err
        self.shot_ok = shot_ok
        self.shot_calls = 0
        self.execute_calls = []
        self.release_calls = 0

    def availability(self):
        return self.available, self.avail_err

    def screenshot(self, display=1, max_width=1600, quality=78):
        self.shot_calls += 1
        if not self.shot_ok:
            return {"ok": False, "error": "截图失败"}
        return {
            "ok": True,
            "data_url": SMALL_IMG,
            "width": 800,
            "height": 450,
            "display": 1,
            "display_count": 1,
            "display_width": 1920,
            "display_height": 1080,
            "cursor": [100, 120],
        }

    def execute(self, name, args):
        self.execute_calls.append((name, dict(args)))
        if name == "launch_app":
            return {"ok": True, "summary": f"已打开 {args.get('name', '')}", "message": "ok"}
        if name == "type_text":
            return {"ok": True, "summary": f"输入了 {len(args.get('text', ''))} 个字", "message": "ok"}
        if name == "wait":
            return {"ok": True, "summary": f"等待了 {args.get('seconds', 1)} 秒", "message": "ok"}
        return {"ok": False, "error": f"unknown tool {name}"}

    def release_all(self):
        self.release_calls += 1


def tool_call_sse(call_id: str, name: str, arguments: str) -> str:
    """Simulate fragmented OpenAI-style streaming tool_calls."""
    parts = [
        {"choices": [{"delta": {"role": "assistant", "tool_calls": [
            {"index": 0, "id": call_id, "type": "function", "function": {"name": name, "arguments": ""}}
        ]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments[: len(arguments) // 2]}}]}}]},
        {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": arguments[len(arguments) // 2 :]}}]}}]},
        {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
    ]
    return "".join(f"data: {json.dumps(p, ensure_ascii=False)}\n\n" for p in parts) + "data: [DONE]\n\n"


def content_sse(text: str) -> str:
    chunks = [text[i : i + 4] for i in range(0, len(text), 4)]
    lines = [f'data: {json.dumps({"choices": [{"delta": {"content": c}}]}, ensure_ascii=False)}\n\n' for c in chunks]
    lines.append('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n')
    lines.append("data: [DONE]\n\n")
    return "".join(lines)


def make_computer_app(tmp_path: Path, handler, computer=None, max_steps=30):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    llm = DeepSeekClient(transport=httpx.MockTransport(handler))
    app = create_app(store, engine, llm, token="secret", computer=computer or FakeComputer(), max_computer_steps=max_steps)
    return app, store, engine


def test_llm_build_payload_multimodal_tools():
    cfg = {
        "model": "deepseek-flash",
        "base_url": "https://api.deepseek.com",
        "system_prompt": "你是助手",
        "temperature": 0.5,
        "thinking": True,
        "reasoning_effort": "high",
    }
    messages = [
        {"role": "user", "content": "打开记事本"},
        {
            "role": "assistant",
            "content": None,
            "reasoning_content": "先打开应用",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "launch_app", "arguments": '{"name":"notepad"}'}}
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true}'},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "最新截图"},
                {"type": "image_url", "image_url": {"url": SMALL_IMG, "detail": "high"}},
            ],
        },
    ]
    payload = build_payload(messages, cfg, stream=True, tools=COMPUTER_TOOLS, allow_multimodal=True)
    assert payload["model"] == "deepseek-flash"
    assert payload["tools"] == COMPUTER_TOOLS
    assert payload["thinking"] == {"type": "enabled"}
    assert payload["reasoning_effort"] == "high"
    out = payload["messages"]
    assert out[0] == {"role": "system", "content": "你是助手"}
    assert out[1]["role"] == "user" and out[1]["content"] == "打开记事本"
    assistant = out[2]
    assert assistant["reasoning_content"] == "先打开应用"
    assert assistant["content"] is None
    assert assistant["tool_calls"][0]["function"]["name"] == "launch_app"
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true}'}
    blocks = out[4]["content"]
    assert blocks[0] == {"type": "text", "text": "最新截图"}
    assert blocks[1]["image_url"]["detail"] == "high"
    assert blocks[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    # Plain mode still strips tool / multimodal complexity for ordinary chat.
    plain = build_payload([{"role": "user", "content": "你好"}], cfg, stream=True)
    assert "tools" not in plain and plain["thinking"] == {"type": "enabled"}


def test_llm_fragment_tool_calls_and_errors():
    acc = {}
    _merge_tool_calls(acc, [{"index": 0, "id": "c1", "type": "function", "function": {"name": "launch_app", "arguments": '{"na'}}])
    _merge_tool_calls(acc, [{"index": 0, "function": {"arguments": 'me":"notepad"}'}}])
    assert acc[0]["function"]["name"] == "launch_app"
    assert json.loads(acc[0]["function"]["arguments"]) == {"name": "notepad"}

    assert _error_from_body(400, '{"error":{"message":"model does not support image_url input"}}').code == "vision_unsupported"
    assert _error_from_body(400, '{"error":{"message":"tools are not supported for this model"}}').code == "tools_unsupported"

    cfg = {"model": "deepseek-v4-pro", "base_url": "https://api.deepseek.com", "thinking": True}
    assert model_supports_vision(cfg) is False
    patched, switched = ensure_vision_cfg(cfg)
    assert switched is True and patched["model"] == "deepseek-flash"
    same, switched2 = ensure_vision_cfg(patched)
    assert switched2 is False and same is patched
    assert model_supports_vision({"model": "my-local-vl", "base_url": "http://127.0.0.1:8000/v1"}) is True


def test_llm_chat_stream_tool_calls_sse():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=tool_call_sse("call_x", "launch_app", '{"name": "notepad"}'))

    async def run():
        llm = DeepSeekClient(transport=httpx.MockTransport(handler))
        events = []
        async for ev in llm.chat_stream(
            [{"role": "user", "content": "打开记事本"}],
            {"model": "deepseek-flash", "base_url": "http://mock", "api_key": "sk-x", "thinking": False},
            tools=COMPUTER_TOOLS,
            allow_multimodal=True,
        ):
            events.append(ev)
        return events

    events = asyncio.run(run())
    calls = [e for e in events if e["type"] == "tool_calls"]
    assert len(calls) == 1 and calls[0]["tool_calls"][0]["id"] == "call_x"
    assert calls[0]["tool_calls"][0]["function"]["name"] == "launch_app"
    assert json.loads(calls[0]["tool_calls"][0]["function"]["arguments"]) == {"name": "notepad"}
    assert events[-1] == {"type": "done", "finish_reason": "tool_calls"}
    usage = [e for e in events if e["type"] == "usage"]
    assert usage and usage[0]["usage"]["total_tokens"] == 15


def test_prune_old_screenshots():
    img_msg = lambda tag: {
        "role": "user",
        "content": [
            {"type": "text", "text": tag},
            {"type": "image_url", "image_url": {"url": SMALL_IMG}},
        ],
    }
    msgs = [
        {"role": "user", "content": "hi"},
        img_msg("s1"),
        {"role": "assistant", "content": "ok"},
        img_msg("s2"),
        img_msg("s3"),
    ]
    pruned = server_prune(msgs, keep=2)
    assert pruned[1]["role"] == "user" and "较早的屏幕截图已省略" in pruned[1]["content"][0]["text"]
    assert any(b.get("type") == "image_url" for b in pruned[3]["content"])
    assert any(b.get("type") == "image_url" for b in pruned[4]["content"])
    # Inputs are not mutated.
    assert any(b.get("type") == "image_url" for b in msgs[1]["content"])


def test_computer_agent_loop_end_to_end(tmp_path: Path):
    requests = []
    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        rounds["n"] += 1
        n = rounds["n"]
        if n == 1:
            return httpx.Response(200, text=tool_call_sse("call_1", "launch_app", '{"name":"notepad"}'))
        if n == 2:
            return httpx.Response(200, text=tool_call_sse("call_2", "type_text", '{"text":"你好电脑"}'))
        return httpx.Response(200, text=content_sse("已经帮你打开记事本并输入文字。"))

    fake = FakeComputer()
    app, store, _ = make_computer_app(tmp_path, handler, computer=fake)
    with TestClient(app) as client:
        client.put("/api/config", headers={"X-App-Token": "secret"}, json={"api_key": "sk-test", "thinking": True})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c1",
                    "computer_use": True,
                    "messages": [{"role": "user", "content": "打开记事本并输入你好电脑"}],
                }
            )
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled"):
                    break

    types = [e["type"] for e in events]
    assert types[0] == "chat_start"
    assert types.count("computer_start") == 1
    shots = [e for e in events if e["type"] == "computer_screenshot"]
    assert len(shots) == 3
    assert shots[0]["caption"] == "当前屏幕" and shots[1]["caption"] == "操作后屏幕"
    assert shots[0]["data_url"].startswith("data:image/jpeg;base64,")
    steps = [e["step"] for e in events if e["type"] == "computer_step"]
    assert [(s["index"], s["tool"], s["status"]) for s in steps] == [
        (1, "launch_app", "running"),
        (1, "launch_app", "done"),
        (2, "type_text", "running"),
        (2, "type_text", "done"),
    ]
    assert steps[1]["title"] == "已打开 notepad"
    assert "elapsedMs" in steps[1]
    end_idx = types.index("computer_end")
    assert events[end_idx]["status"] == "done" and events[end_idx]["steps"] == 2
    done = events[-1]
    assert done["type"] == "chat_done" and "已经帮你打开记事本" in done["content"]

    assert [c[0] for c in fake.execute_calls] == ["launch_app", "type_text"]
    assert fake.execute_calls[0][1] == {"name": "notepad"}
    assert fake.execute_calls[1][1] == {"text": "你好电脑"}
    assert fake.shot_calls == 3

    # Verify what the model saw across the three rounds.
    assert len(requests) == 3
    first = requests[0]
    assert first["model"] == "deepseek-flash"
    assert len(first["tools"]) == len(COMPUTER_TOOLS) == 10
    sys_prompt = first["messages"][0]["content"]
    assert "电脑模式" in sys_prompt
    assert "实时语音通话" not in sys_prompt
    # initial screenshot attached to the user's latest message in round 1
    user_imgs = [b for m in first["messages"] if m["role"] == "user" and isinstance(m["content"], list)
                 for b in m["content"] if b.get("type") == "image_url"]
    assert len(user_imgs) == 1

    second = requests[1]["messages"]
    assistant_tc = [m for m in second if m.get("role") == "assistant" and m.get("tool_calls")]
    assert assistant_tc and assistant_tc[-1]["reasoning_content"] == ""
    assert assistant_tc[-1]["tool_calls"][0]["function"]["name"] == "launch_app"
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "call_1" for m in second)
    imgs2 = [b for m in second if m["role"] == "user" and isinstance(m["content"], list)
             for b in m["content"] if b.get("type") == "image_url"]
    assert len(imgs2) == 2

    # Round 3 request is pruned to the two newest screenshots.
    third = requests[2]["messages"]
    imgs3 = [b for m in third if m["role"] == "user" and isinstance(m["content"], list)
             for b in m["content"] if b.get("type") == "image_url"]
    assert len(imgs3) == 2
    assert any(m.get("role") == "tool" and m.get("tool_call_id") == "call_2" for m in third)


def test_computer_agent_auto_switch_and_max_steps(tmp_path: Path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        if "tools" in body:
            return httpx.Response(200, text=tool_call_sse(f"c{len(requests)}", "wait", '{"seconds": 1}'))
        return httpx.Response(200, text=content_sse("已达到最大步数，已停止操作。"))

    fake = FakeComputer()
    app, store, _ = make_computer_app(tmp_path, handler, computer=fake, max_steps=2)
    with TestClient(app) as client:
        client.put(
            "/api/config",
            headers={"X-App-Token": "secret"},
            json={"api_key": "sk-test", "model": "deepseek-v4-pro", "thinking": True},
        )
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c2",
                    "computer_use": True,
                    "voice_call": True,
                    "messages": [{"role": "user", "content": "一直等"}],
                }
            )
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled"):
                    break

    types = [e["type"] for e in events]
    model_ev = next(e for e in events if e["type"] == "chat_model")
    assert model_ev["model"] == "deepseek-flash" and "自动切换" in model_ev["notice"]
    assert types.count("computer_start") == 1
    assert len([e for e in events if e["type"] == "computer_step" and e["step"]["status"] == "done"]) == 2
    assert len(requests) == 3
    assert all(r["model"] == "deepseek-flash" for r in requests)
    assert "tools" in requests[0] and "tools" in requests[1] and "tools" not in requests[2]
    assert "实时语音通话" in requests[0]["messages"][0]["content"]
    assert "电脑模式" in requests[0]["messages"][0]["content"]
    assert events[-1]["type"] == "chat_done" and "最大步数" in events[-1]["content"]
    assert [c[0] for c in fake.execute_calls] == ["wait", "wait"]


def test_computer_unavailable(tmp_path: Path):
    fake = FakeComputer(available=False, avail_err="电脑模式仅支持 Windows 桌面。")
    app, store, _ = make_computer_app(tmp_path, sse_handler, computer=fake)
    with TestClient(app) as client:
        client.put("/api/config", headers={"X-App-Token": "secret"}, json={"api_key": "sk-test"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c3",
                    "computer_use": True,
                    "messages": [{"role": "user", "content": "看看屏幕"}],
                }
            )
            events = [ws.receive_json(), ws.receive_json()]
    assert events[0]["type"] == "chat_start"
    assert events[1]["type"] == "chat_error" and events[1]["code"] == "computer_unavailable"
    assert "Windows" in events[1]["message"]
    assert fake.shot_calls == 0


class HangingLLM:
    def __init__(self):
        self.started = asyncio.Event()

    async def chat_stream(self, *args, **kwargs):
        self.started.set()
        await asyncio.sleep(60)
        yield {"type": "done"}


def test_computer_cancel_releases_input(tmp_path: Path):
    store = ConfigStore(tmp_path)
    store.update({"api_key": "sk-test"})
    fake = FakeComputer()
    llm = HangingLLM()
    app = create_app(store, FakeEngine(), llm, token="secret", computer=fake)
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c4",
                    "computer_use": True,
                    "messages": [{"role": "user", "content": "打开计算器"}],
                }
            )
            first = ws.receive_json()
            assert first["type"] == "chat_start"
            assert ws.receive_json()["type"] == "computer_start"
            assert ws.receive_json()["type"] == "computer_screenshot"
            ws.send_json({"type": "chat_cancel", "request_id": "c4"})
            e1 = ws.receive_json()
            e2 = ws.receive_json()
    assert e1["type"] == "computer_end" and e1["status"] == "cancelled"
    assert e2["type"] == "chat_cancelled"
    assert fake.release_calls == 1


def test_computer_helpers():
    args, err = parse_tool_arguments('{"x": 1}')
    assert args == {"x": 1} and not err
    args, err = parse_tool_arguments("not-json")
    assert args is None and err
    out = format_result_for_model({"ok": True, "summary": "已点击", "message": ""})
    assert out.startswith("{") and "已点击" in out