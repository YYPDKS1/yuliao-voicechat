"""Structure-first computer-use optimizations: UIA refs, batch steps, adaptive settle."""
import base64
import json
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from computer import (
    COMPUTER_TOOLS,
    WindowsComputer,
    expand_batch_steps,
    format_result_for_model,
)
from config import ConfigStore
from llm import DeepSeekClient
from server import create_app
from test_computer import FakeComputer, content_sse, tool_call_sse
from test_server import FakeEngine

SMALL_IMG = "data:image/jpeg;base64," + base64.b64encode(b"fakejpeg").decode()


class ObserveFakeComputer(FakeComputer):
    """FakeComputer that also exposes a deterministic UIA observation stream."""

    def __init__(self, rich=True, fail_tools=None):
        super().__init__()
        self.rich = rich
        self.fail_tools = set(fail_tools or [])
        self.observe_calls = []
        self.screenshot_calls = 0

    def screenshot(self, display=1, max_width=1600, quality=78):
        self.screenshot_calls += 1
        return super().screenshot(display=display, max_width=max_width, quality=quality)

    def observe(self, window=None, query=None, max_elements=60):
        self.observe_calls.append({"window": window, "query": query, "max_elements": max_elements})
        idx = len(self.observe_calls)
        return {
            "ok": True,
            "summary": "观察界面",
            "header": f"窗口「Fixture」（fixture.exe，前台，800×600）",
            "tree_text": (
                'e1 Button "确定" @(100,100)\n'
                'e2 Edit "输入框" @(200,100)\n'
                'e3 Button "取消" @(300,100)'
            ),
            "rich": self.rich,
            "signature": f"sig-{len(self.execute_calls)}-{window}",
            "snapshot_id": f"s{idx}",
            "element_count": 3,
            "window": {"title": "Fixture", "hwnd": 123, "pid": 456},
            "elapsed_ms": 5,
        }

    def execute(self, name, args):
        self.execute_calls.append((name, dict(args)))
        if name in self.fail_tools:
            return {"ok": False, "error": f"模拟失败：{name}"}
        if name == "mouse_click" and args.get("ref"):
            return {
                "ok": True,
                "summary": f"Button「确定」",
                "message": f"已通过 invoke 操作元素 {args['ref']}。",
                "method": "invoke",
                "ref": args["ref"],
            }
        if name == "mouse_click":
            return {"ok": True, "summary": f"左键 ({args.get('x')},{args.get('y')})", "message": "ok"}
        if name == "press_key":
            return {"ok": True, "summary": f"按键 {args.get('key')}", "message": "ok"}
        if name == "type_text":
            return {"ok": True, "summary": f"输入了 {len(args.get('text', ''))} 个字", "message": "ok"}
        if name == "launch_app":
            return {"ok": True, "summary": f"已打开 {args.get('name', '')}", "message": "ok"}
        if name == "wait":
            return {"ok": True, "summary": f"等待了 {args.get('seconds', 1)} 秒", "message": "ok"}
        return {"ok": False, "error": f"unknown tool {name}"}


def make_app(tmp_path: Path, handler, computer, max_steps=20):
    store = ConfigStore(tmp_path)
    llm = DeepSeekClient(transport=httpx.MockTransport(handler))
    app = create_app(store, FakeEngine(), llm, token="secret", computer=computer, max_computer_steps=max_steps)
    return app, store


def run_chat(app, store, text="操作测试", rid="uia1"):
    with TestClient(app) as client:
        client.put("/api/config", headers={"X-App-Token": "secret"}, json={"api_key": "sk-test", "thinking": False})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": rid,
                    "computer_use": True,
                    "messages": [{"role": "user", "content": text}],
                }
            )
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled"):
                    break
    return events


def has_image(msg):
    content = msg.get("content")
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "image_url" for b in content)


def test_expand_batch_steps_mapping_and_validation():
    steps, err = expand_batch_steps(
        [
            {"action": "click", "ref": "e1"},
            {"action": "type", "text": "你好"},
            {"action": "key", "key": "enter"},
            {"action": "scroll", "direction": "down", "amount": 4},
            {"action": "wait", "seconds": 0.5},
            {"action": "focus", "title": "记事本"},
            {"action": "launch", "name": "calc"},
            {"action": "drag", "from_x": 1, "from_y": 2, "to_x": 3, "to_y": 4},
        ]
    )
    assert err == "" and [t for t, _ in steps] == [
        "mouse_click",
        "type_text",
        "press_key",
        "mouse_scroll",
        "wait",
        "focus_window",
        "launch_app",
        "mouse_drag",
    ]
    assert steps[0][1] == {"button": "left", "clicks": 1, "ref": "e1"}
    assert steps[1][1] == {"text": "你好"}
    assert steps[2][1]["key"] == "enter"
    assert steps[5][1] == {"title": "记事本"}
    assert steps[7][1]["duration_ms"] == 350

    assert expand_batch_steps([])[1]
    assert expand_batch_steps("x")[1]
    assert expand_batch_steps([{"action": "fly"}])[1]
    assert expand_batch_steps([{"action": "click"}])[1]  # needs ref or x/y
    assert expand_batch_steps([{"action": "drag", "from_x": 1}])[1]
    assert "最多 12 步" in expand_batch_steps([{"action": "wait"}] * 13)[1]


def test_structure_first_loop_sends_text_only_and_accepts_refs(tmp_path: Path):
    requests = []
    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests.append(body)
        rounds["n"] += 1
        if rounds["n"] == 1:
            return httpx.Response(200, text=tool_call_sse("c1", "mouse_click", '{"ref":"e1"}'))
        return httpx.Response(200, text=content_sse("已完成。"))

    fake = ObserveFakeComputer(rich=True)
    app, store = make_app(tmp_path, handler, fake)
    events = run_chat(app, store)

    assert len(requests) == 2
    # Initial observation is rich => no screenshot image sent to the model.
    first_user = [m for m in requests[0]["messages"] if m["role"] == "user"][-1]
    assert not has_image(first_user)
    assert "结构化元素树" in first_user["content"] and "e1 Button" in first_user["content"]
    assert "每轮只调用一个操作工具" not in requests[0]["messages"][0]["content"]
    assert "computer_batch" in requests[0]["messages"][0]["content"]

    second = requests[1]["messages"]
    assert all(not has_image(m) for m in second if m["role"] == "user")
    last_user = [m for m in second if m["role"] == "user"][-1]
    assert "结构化元素树" in last_user["content"]
    assert any(m.get("role") == "tool" and "invoke" in str(m.get("content")) for m in second)

    assert fake.execute_calls == [("mouse_click", {"ref": "e1"})]
    # Animation screenshots are still emitted for the app panel: initial + after action.
    assert fake.screenshot_calls == 2
    shots = [e for e in events if e["type"] == "computer_screenshot"]
    assert len(shots) == 2 and shots[1]["caption"] == "操作后屏幕"
    # Initial observe + 2 settle observes (change detected, then stable).
    assert len(fake.observe_calls) == 3
    assert all(c["window"] is None for c in fake.observe_calls)
    done_steps = [e["step"] for e in events if e["type"] == "computer_step" and e["step"]["status"] == "done"]
    assert done_steps[0]["title"] == "Button「确定」"


def test_sparse_observation_sends_tree_plus_screenshot(tmp_path: Path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, text=content_sse("看清楚了。"))

    fake = ObserveFakeComputer(rich=False)
    app, store = make_app(tmp_path, handler, fake)
    events = run_chat(app, store)

    assert len(requests) == 1
    last_user = [m for m in requests[0]["messages"] if m["role"] == "user"][-1]
    assert has_image(last_user)
    text = last_user["content"][0]["text"]
    assert "结构可能不完整" in text and "e1 Button" in text
    assert [e for e in events if e["type"] == "computer_screenshot"][0]["caption"] == "当前屏幕"


def test_computer_batch_runs_sequence_in_one_roundtrip(tmp_path: Path):
    requests = []
    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        rounds["n"] += 1
        if rounds["n"] == 1:
            args = json.dumps(
                {
                    "steps": [
                        {"action": "click", "ref": "e1"},
                        {"action": "type", "ref": "e2", "text": "你好"},
                        {"action": "key", "key": "enter"},
                    ]
                },
                ensure_ascii=False,
            )
            return httpx.Response(200, text=tool_call_sse("b1", "computer_batch", args))
        return httpx.Response(200, text=content_sse("批量完成。"))

    fake = ObserveFakeComputer(rich=True)
    app, store = make_app(tmp_path, handler, fake)
    events = run_chat(app, store)

    assert len(requests) == 2, "batch must collapse three actions into one model roundtrip"
    assert [c[0] for c in fake.execute_calls] == ["mouse_click", "type_text", "press_key"]
    assert fake.execute_calls[0][1] == {"button": "left", "clicks": 1, "ref": "e1"}
    assert fake.execute_calls[1][1] == {"text": "你好", "ref": "e2"}
    assert fake.execute_calls[2][1] == {"key": "enter", "times": 1}

    step_events = [e["step"] for e in events if e["type"] == "computer_step"]
    assert [(s["tool"], s["status"]) for s in step_events] == [("computer_batch", "running"), ("computer_batch", "done")]
    assert step_events[0]["title"] == "批量操作（3 步）"
    assert step_events[1]["title"] == "批量完成 3 步"
    assert events[-2]["type"] == "computer_end" and events[-2]["steps"] == 1

    tool_msg = [m for m in requests[1]["messages"] if m.get("role") == "tool"][-1]
    payload = json.loads(tool_msg["content"])
    assert payload["ok"] and len(payload["results"]) == 3 and all(r["ok"] for r in payload["results"])
    assert "批量操作已完成（3 步）" in payload["message"]


def test_computer_batch_stops_on_failure_and_reports_step(tmp_path: Path):
    requests = []
    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        rounds["n"] += 1
        if rounds["n"] == 1:
            args = json.dumps(
                {
                    "steps": [
                        {"action": "click", "ref": "e1"},
                        {"action": "type", "text": "不会输入"},
                        {"action": "key", "key": "enter"},
                    ]
                },
                ensure_ascii=False,
            )
            return httpx.Response(200, text=tool_call_sse("b2", "computer_batch", args))
        return httpx.Response(200, text=content_sse("第 2 步失败，已停止。"))

    fake = ObserveFakeComputer(rich=True, fail_tools={"type_text"})
    app, store = make_app(tmp_path, handler, fake)
    events = run_chat(app, store)

    assert [c[0] for c in fake.execute_calls] == ["mouse_click", "type_text"]
    step_events = [e["step"] for e in events if e["type"] == "computer_step"]
    assert step_events[-1]["status"] == "error" and "批量操作（3 步）" == step_events[-1]["title"]
    tool_msg = [m for m in requests[1]["messages"] if m.get("role") == "tool"][-1]
    payload = json.loads(tool_msg["content"])
    assert payload["ok"] is False and "第 2 步失败" in payload["error"]
    assert [r["ok"] for r in payload["results"]] == [True, False]


def test_explicit_observe_target_persists_and_tool_result_carries_tree(tmp_path: Path):
    requests = []
    rounds = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        rounds["n"] += 1
        if rounds["n"] == 1:
            return httpx.Response(200, text=tool_call_sse("o1", "observe", '{"window":"Fixture","query":"确定"}'))
        return httpx.Response(200, text=content_sse("看到了。"))

    fake = ObserveFakeComputer(rich=True)
    app, store = make_app(tmp_path, handler, fake)
    events = run_chat(app, store)

    # Initial auto observe + explicit observe; no duplicate auto observe after pure observe round.
    assert [c["window"] for c in fake.observe_calls] == [None, "Fixture"]
    assert fake.observe_calls[1]["query"] == "确定"
    assert fake.screenshot_calls == 1, "pure observe round must reuse the existing screenshot"
    assert len([e for e in events if e["type"] == "computer_screenshot"]) == 2

    tool_msg = [m for m in requests[1]["messages"] if m.get("role") == "tool"][-1]
    payload = json.loads(tool_msg["content"])
    assert payload["ok"] and "e1 Button" in payload["tree"]
    assert payload["message"].startswith("窗口「Fixture」") and "e1 Button" not in payload["message"]
    last_user = [m for m in requests[1]["messages"] if m["role"] == "user"][-1]
    assert isinstance(last_user["content"], str) and "观察已刷新" in last_user["content"]


def test_ref_error_code_is_forwarded_to_model():
    out = format_result_for_model({"ok": False, "code": "STALE_REF", "error": "元素引用已过期"})
    assert json.loads(out) == {"ok": False, "error": "元素引用已过期", "code": "STALE_REF"}


class _FakeUIAEngine:
    def __init__(self, click=None, value=None):
        self.click = click or {}
        self.value = value or {}
        self.calls = []

    def click_ref(self, ref, button="left", clicks=1, semantic=True):
        self.calls.append(("click", ref, button, clicks, semantic))
        return dict(self.click)

    def set_value_ref(self, ref, text):
        self.calls.append(("value", ref, text))
        return dict(self.value)


class _MouseStub(WindowsComputer):
    def __init__(self):
        super().__init__()
        self._last_frame = {"index": 1, "left": 0, "top": 0, "phys_w": 1920, "phys_h": 1080, "shot_w": 1600, "shot_h": 900}
        self.clicked = []
        self.typed = []
        self.keys = []

    def _mouse_os_available(self):
        return True

    def _click_channel(self, channel, x, y, button, count, flags):
        self.clicked.append((x, y, button, count))
        return {"ok": True, "summary": f"左键 ({x},{y})", "message": "clicked"}

    def type_text(self, text, ref=None):
        if ref is not None:
            return super().type_text(text, ref=ref)
        self.typed.append(text)
        return {"ok": True, "summary": f"输入了 {len(text)} 个字", "message": "typed"}

    def press_key(self, key, times=1):
        self.keys.append((key, times))
        return {"ok": True, "summary": f"按键 {key}", "message": "pressed"}


def test_windows_computer_ref_click_semantic_and_coordinate_fallback():
    pc = _MouseStub()
    pc._uia_engine = _FakeUIAEngine(
        click={
            "ok": True,
            "method": "invoke",
            "element": {"ref": "e7", "role": "Button", "name": "保存", "x": 100, "y": 50, "on_screen": True},
            "message": "已通过 invoke 操作元素 e7。",
        }
    )
    res = pc.mouse_click(ref="e7")
    assert res["ok"] and res["method"] == "invoke" and res["summary"] == "Button「保存」"
    assert pc.clicked == [] and pc._uia_engine.calls[-1] == ("click", "e7", "left", 1, True)

    # Sub-mouse never uses semantic invoke (keeps visual multi-cursor semantics).
    pc2 = _MouseStub()
    pc2._uia_engine = _FakeUIAEngine(
        click={"ok": False, "fallback": True, "element": {"ref": "e7", "role": "Button", "name": "保存", "x": 120, "y": 60, "on_screen": True, "window_hwnd": 0}}
    )
    res2 = pc2.mouse_click(ref="e7", mouse="sub-1")
    assert res2["ok"] and res2["method"] == "mouse" and res2["summary"] == "Button「保存」"
    assert pc2.clicked == [(120, 60, "left", 1)]
    assert pc2._uia_engine.calls[-1][4] is False

    # Semantic failure for an otherwise clickable element falls back to clicking its center.
    pc_fb = _MouseStub()
    pc_fb._uia_engine = _FakeUIAEngine(
        click={"ok": False, "fallback": True, "element": {"ref": "e7", "role": "Button", "name": "保存", "x": 120, "y": 60, "on_screen": True, "window_hwnd": 0}}
    )
    res3 = pc_fb.mouse_click(ref="e7")
    assert res3["ok"] and res3["method"] == "mouse"
    assert pc_fb.clicked == [(120, 60, "left", 1)]

    # Disabled/offscreen/stale errors are returned without synthetic click.
    pc3 = _MouseStub()
    pc3._uia_engine = _FakeUIAEngine(click={"ok": False, "code": "STALE_REF", "error": "元素引用已过期"})
    res4 = pc3.mouse_click(ref="e1")
    assert not res4["ok"] and res4["code"] == "STALE_REF" and pc3.clicked == []

    pc4 = _MouseStub()
    pc4._uia_engine = _FakeUIAEngine(click={"ok": False, "fallback": True, "element": {"ref": "e1", "name": "隐藏", "on_screen": False}})
    res5 = pc4.mouse_click(ref="e1")
    assert not res5["ok"] and res5.get("code") == "ELEMENT_OFFSCREEN" and pc4.clicked == []


def test_windows_computer_ref_type_semantic_fallback_and_missing_args():
    pc = _MouseStub()
    pc._uia_engine = _FakeUIAEngine(
        value={"ok": True, "method": "value", "element": {"ref": "e2", "role": "Edit", "name": "输入框", "x": 10, "y": 20, "on_screen": True}}
    )
    res = pc.type_text("你好世界", ref="e2")
    assert res["ok"] and res["method"] == "value" and res["summary"] == "填写「输入框」"
    assert pc.typed == [] and pc.clicked == []
    assert pc._uia_engine.calls[-1] == ("value", "e2", "你好世界")

    # Value pattern unsupported -> coordinate click + ctrl+a (had value) + keyboard typing.
    pc2 = _MouseStub()
    pc2._uia_engine = _FakeUIAEngine(
        value={"ok": False, "fallback": True, "element": {"ref": "e2", "name": "输入框", "x": 30, "y": 40, "on_screen": True, "window_hwnd": 0}, "had_value": True}
    )
    res2 = pc2.type_text("新内容", ref="e2")
    assert res2["ok"] and res2["method"] == "keyboard" and res2["summary"] == "填写「输入框」"
    assert pc2.clicked == [(30, 40, "left", 1)]
    assert pc2.keys == [("ctrl+a", 1)] and pc2.typed == ["新内容"]

    pc3 = _MouseStub()
    pc3._uia_engine = _FakeUIAEngine(value={"ok": False, "code": "STALE_REF", "error": "过期"})
    res3 = pc3.type_text("x", ref="e0")
    assert not res3["ok"] and res3["code"] == "STALE_REF"

    pc4 = _MouseStub()
    res4 = pc4.mouse_click()
    assert not res4["ok"] and "ref" in res4["error"]
