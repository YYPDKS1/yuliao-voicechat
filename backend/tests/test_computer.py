import asyncio
import base64
import json
import threading
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from computer import (
    COMPUTER_TOOLS,
    MAX_MOUSE_CHANNELS,
    WindowsComputer,
    format_result_for_model,
    normalize_mouse_id,
    parse_tool_arguments,
)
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
    assert len(first["tools"]) == len(COMPUTER_TOOLS) == 12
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


# ---------------------------------------------------------------------------
# Multi-mouse (1 main + up to 39 sub-mice, 40 channels total)
# ---------------------------------------------------------------------------
class FakeWinComputer(WindowsComputer):
    """WindowsComputer with faked Win32 mouse primitives for deterministic tests."""

    def __init__(self):
        super().__init__()
        self._last_frame = {
            "index": 1,
            "left": 100,
            "top": 50,
            "phys_w": 2000,
            "phys_h": 1000,
            "shot_w": 1000,
            "shot_h": 500,
        }
        self.os_cursor = (600, 300)
        self.events = []
        self._ev_lock = threading.Lock()

    def _mouse_os_available(self):
        return True

    def _os_cursor_pos(self):
        return self.os_cursor

    def _os_set_cursor(self, px, py):
        with self._ev_lock:
            self.os_cursor = (int(px), int(py))
            self.events.append(("move", int(px), int(py), time.perf_counter()))

    def _os_mouse_event(self, flag, data=0):
        with self._ev_lock:
            self.events.append(("mouse", int(flag), int(data), time.perf_counter()))

    def _frame_for_primary(self):
        return dict(self._last_frame)

    def _key_event(self, vk, up=False, extended=None):
        return None


def test_mouse_channel_ids_and_limit():
    assert normalize_mouse_id(None) == "main"
    assert normalize_mouse_id("main") == "main"
    assert normalize_mouse_id("primary") == "main"
    assert normalize_mouse_id(0) == "main"
    assert normalize_mouse_id("sub-1") == "sub-1"
    assert normalize_mouse_id("子鼠标 39") == "sub-39"
    assert normalize_mouse_id(39) == "sub-39"
    for bad in ("sub-40", "sub-0", 40, -1, "mouse-99", "foo"):
        try:
            normalize_mouse_id(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {bad!r}")


def test_mouse_channels_configure_and_tools():
    pc = FakeWinComputer()
    initial = pc.execute("mouse_channels", {"action": "list"})
    assert initial["ok"] and initial["total"] == 1 and initial["max"] == MAX_MOUSE_CHANNELS
    assert initial["mice"][0]["id"] == "main" and initial["mice"][0]["role"] == "main"

    configured = pc.execute("mouse_channels", {"action": "configure", "sub_count": 39})
    assert configured["ok"] and configured["total"] == 40 and configured["subs"] == 39
    assert len(configured["mice"]) == 40
    assert configured["mice"][-1]["id"] == "sub-39" and configured["mice"][-1]["role"] == "sub"
    assert configured["mice"][-1]["index"] == 39

    too_many = pc.execute("mouse_channels", {"action": "configure", "sub_count": 40})
    assert not too_many["ok"] and "0 到 39" in too_many["error"]

    # 40 actions are allowed (main + 39 subs); a 41st is rejected before running.
    actions_40 = [{"mouse": "main" if i == 0 else f"sub-{i}", "action": "move", "x": 100 + i, "y": 100, "duration_ms": 0} for i in range(40)]
    res40 = pc.execute("multi_mouse", {"actions": actions_40})
    assert res40["ok"] and len(res40["results"]) == 40, res40
    res41 = pc.execute("multi_mouse", {"actions": actions_40 + [{"mouse": "sub-1", "action": "move", "x": 1, "y": 2}]})
    assert not res41["ok"] and "最多并发 40 路" in res41["error"]

    dup = pc.execute("multi_mouse", {"actions": [{"mouse": "sub-1", "action": "move", "x": 1, "y": 2}, {"mouse": "sub-1", "action": "move", "x": 3, "y": 4}]})
    assert not dup["ok"] and "重复" in dup["error"]
    assert not pc.execute("multi_mouse", {"actions": []})["ok"]
    assert not pc.execute("multi_mouse", {"actions": [{"mouse": "sub-2", "action": "click", "y": 5}]})["ok"]

    cleared = pc.execute("mouse_channels", {"action": "reset"})
    assert cleared["ok"] and cleared["total"] == 1
    assert len(pc.mouse_snapshot()) == 1
    assert not pc.execute("mouse_channels", {"action": "bogus"})["ok"]


def test_single_mouse_tool_sub_channel_restores_main_cursor():
    pc = FakeWinComputer()
    pc._sync_main_locked()
    assert pc.mouse_snapshot()[0]["x"] == 250.0 and pc.mouse_snapshot()[0]["y"] == 125.0

    clicked = pc.mouse_click(100, 200, mouse="sub-1")
    assert clicked["ok"] and clicked["summary"].startswith("子鼠标 1 左键 (100,200)")
    assert clicked["mouse"] == "sub-1"
    assert pc.os_cursor == (600, 300), "sub-mouse must restore the physical cursor for the main mouse"
    moves = [e for e in pc.events if e[0] == "move"]
    assert any((e[1], e[2]) == (300, 450) for e in moves), "click should target physical (300,450)"
    assert pc.mouse_snapshot()[0]["x"] == 250.0
    sub = [m for m in pc.mouse_snapshot() if m["id"] == "sub-1"][0]
    assert (sub["x"], sub["y"]) == (100.0, 200.0) and sub["label"] == "子鼠标 1" and sub["color"].startswith("#")

    scrolled = pc.mouse_scroll("down", 2, x=50, y=80, mouse="sub-2")
    assert scrolled["ok"] and scrolled["summary"].startswith("子鼠标 2 向下滚动 2 格")
    assert pc.os_cursor == (600, 300)
    dragged = pc.mouse_drag(10, 10, 30, 20, duration_ms=120, mouse="main")
    assert dragged["ok"] and dragged["summary"].startswith("拖动")
    assert pc.os_cursor == (160, 90), "main drag leaves the real cursor at the destination"

    # Primary-only errors and legacy behaviour stay compatible.
    assert not pc.mouse_click(10, 10, button="side")["ok"]
    main_click = pc.mouse_click(20, 30)
    assert main_click["ok"] and main_click["summary"] == "左键 (20,30)" and main_click["mouse"] == "main"


def test_multi_mouse_40_lanes_run_concurrently_and_emit_state():
    pc = FakeWinComputer()
    payloads = []
    pc.set_mouse_listener(payloads.append)
    actions = []
    targets = {}
    for i in range(40):
        mouse = "main" if i == 0 else f"sub-{i}"
        x = 50 + (i % 10) * 80
        y = 40 + (i // 10) * 100
        targets[mouse] = (x, y)
        actions.append({"mouse": mouse, "action": "move", "x": x, "y": y, "duration_ms": 260})
    started = time.perf_counter()
    res = pc.multi_mouse(actions)
    elapsed = time.perf_counter() - started
    assert res["ok"], res
    assert res["channels_used"] == 40 and res["max_concurrency"] == 40, res
    assert res["elapsed_ms"] < 1500 and elapsed < 2.0, f"40 lanes should overlap, took {elapsed:.2f}s"
    assert len(res["results"]) == 40 and all(r["ok"] for r in res["results"])
    mice = {m["id"]: m for m in res["mice"]}
    assert len(mice) == 40 and mice["main"]["role"] == "main"
    assert sum(1 for m in mice.values() if m["role"] == "sub") == 39
    for mouse, (tx, ty) in targets.items():
        assert (mice[mouse]["x"], mice[mouse]["y"]) == (float(tx), float(ty)), mouse
    # Main lane move used the real cursor; sub-lane moves stayed virtual.
    assert pc.os_cursor == (100 + targets["main"][0] * 2, 50 + targets["main"][1] * 2)
    assert payloads, "mouse state listener should receive updates"
    assert max(p["active"] for p in payloads) >= 2
    assert payloads[-1]["configured"] == 40 and payloads[-1]["max"] == MAX_MOUSE_CHANNELS
    # Tool result fed back to the model stays compact and includes channel results.
    model_out = format_result_for_model(res)
    parsed = json.loads(model_out)
    assert parsed["ok"] and parsed["channels_used"] == 40 and len(parsed["results"]) == 40


def test_multi_mouse_serializes_clicks_and_cancels_cleanly():
    pc = FakeWinComputer()
    pc._sync_main_locked()
    res = pc.multi_mouse(
        [
            {"mouse": "sub-1", "action": "click", "x": 100, "y": 100, "duration_ms": 30},
            {"mouse": "sub-2", "action": "click", "x": 200, "y": 100, "duration_ms": 30},
        ]
    )
    assert res["ok"] and len(res["results"]) == 2, res
    flags = [e[1] for e in pc.events if e[0] == "mouse"]
    # Win32 mouse events must be serialized: each LEFTDOWN is followed by LEFTUP before the next down.
    down_positions = [i for i, f in enumerate(flags) if f == 0x0002]
    up_positions = [i for i, f in enumerate(flags) if f == 0x0004]
    assert len(down_positions) == 2 and len(up_positions) == 2
    assert down_positions[0] < up_positions[0] < down_positions[1] < up_positions[1]
    assert pc.os_cursor == (600, 300)
    assert pc.mouse_snapshot()[0]["x"] == 250.0

    # Simulate an interrupt while 40 lanes are moving.
    pc2 = FakeWinComputer()
    actions = [{"mouse": "main" if i == 0 else f"sub-{i}", "action": "move", "x": 100 + i, "y": 100, "duration_ms": 1200} for i in range(10)]
    box = {}

    def run():
        box["res"] = pc2.multi_mouse(actions)

    th = threading.Thread(target=run)
    th.start()
    time.sleep(0.18)
    pc2.release_all()
    th.join(timeout=3.0)
    assert not th.is_alive()
    assert not box["res"]["ok"] and "results" in box["res"]
    assert all(not r["ok"] for r in box["res"]["results"])
    assert all(not m["busy"] and not m["pressed"] for m in pc2.mouse_snapshot())


class MouseAwareFakeComputer(FakeComputer):
    def __init__(self):
        super().__init__()
        self.listener = None
        self.begun = 0

    def begin_mouse_session(self):
        self.begun += 1

    def set_mouse_listener(self, cb):
        self.listener = cb

    def execute(self, name, args):
        self.execute_calls.append((name, dict(args)))
        if name == "multi_mouse":
            if self.listener:
                self.listener(
                    {
                        "mice": [
                            {"id": "main", "index": 0, "role": "main", "label": "主鼠标", "color": "#111111", "x": 10, "y": 10},
                            {"id": "sub-1", "index": 1, "role": "sub", "label": "子鼠标 1", "color": "#2563eb", "x": 20, "y": 30},
                        ],
                        "configured": 2,
                        "max": 40,
                        "active": 1,
                    }
                )
            return {
                "ok": True,
                "summary": "多鼠标并发 2 路（成功 2 路，耗时 120ms）",
                "message": "多鼠标并发完成",
                "results": [{"ok": True, "mouse": "sub-1", "label": "子鼠标 1", "action": "move", "summary": "子鼠标 1移动到 (20,30)"}],
                "channels_used": 2,
                "max_concurrency": 2,
                "elapsed_ms": 120,
            }
        if name == "type_text":
            return {"ok": True, "summary": f"输入了 {len(args.get('text', ''))} 个字", "message": "ok"}
        return {"ok": False, "error": f"unknown tool {name}"}


def test_server_streams_mouse_state_for_multi_mouse(tmp_path: Path):
    store = ConfigStore(tmp_path)
    store.update({"api_key": "sk-test"})
    fake = MouseAwareFakeComputer()
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if not body.get("stream"):
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]})
        if body.get("tools"):
            calls["n"] += 1
            if calls["n"] == 1:
                args = json.dumps(
                    {
                        "actions": [
                            {"mouse": "main", "action": "move", "x": 10, "y": 10, "duration_ms": 10},
                            {"mouse": "sub-1", "action": "move", "x": 20, "y": 30, "duration_ms": 10},
                        ]
                    }
                )
                return httpx.Response(200, text=tool_call_sse("call_multi", "multi_mouse", args), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, text=content_sse("多鼠标完成"), headers={"content-type": "text/event-stream"})

    app, _, _ = make_computer_app(tmp_path, handler, computer=fake)
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "mm1", "computer_use": True, "messages": [{"role": "user", "content": "多鼠标并发测试"}]})
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] in ("chat_done", "chat_error"):
                    break
    assert fake.begun == 1
    assert fake.listener is None, "listener must be detached after computer task ends"
    mouse_states = [e for e in events if e["type"] == "mouse_state"]
    assert mouse_states and mouse_states[0]["configured"] == 2 and mouse_states[0]["request_id"] == "mm1"
    shot_events = [e for e in events if e["type"] == "computer_screenshot"]
    assert shot_events and "mice" in shot_events[0] and shot_events[0]["mice"] == []
    steps = [e["step"] for e in events if e["type"] == "computer_step"]
    done_steps = [s for s in steps if s["status"] == "done"]
    assert len(done_steps) == 1 and done_steps[0]["title"].startswith("多鼠标并发 2 路")
    assert any(s["status"] == "running" and s["title"] == "多鼠标并发（2 路）" for s in steps)
    assert any(e["type"] == "computer_end" and e["status"] == "done" for e in events)
    assert any(e["type"] == "chat_done" for e in events)