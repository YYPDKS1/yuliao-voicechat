import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import agents
from config import ConfigError, ConfigStore, DEFAULT_CONFIG
from llm import DeepSeekClient
from server import create_app
from terminal import TerminalManager
from test_computer import FakeComputer, content_sse, tool_call_sse
from test_server import FakeEngine

HEADERS = {"X-App-Token": "secret"}


def _write_mock_agent(tmp_path: Path, *, fail: bool = False, sleep: float = 0.0) -> Path:
    script = tmp_path / "mock_agent.py"
    if fail:
        body = (
            "import sys\n"
            "sys.stderr.write('模拟外部代理失败\\n')\n"
            "sys.exit(3)\n"
        )
    elif sleep:
        body = (
            "import time\n"
            "print('开始慢任务', flush=True)\n"
            "time.sleep(30)\n"
        )
    else:
        body = (
            "import sys, time, os\n"
            "prompt = ' '.join(sys.argv[1:])\n"
            "print(f'[mock-agent] 收到：{prompt}', flush=True)\n"
            "time.sleep(0.05)\n"
            "print('目录：' + os.getcwd(), flush=True)\n"
        )
    script.write_text(body, encoding="utf-8")
    return script


def _make_app(tmp_path: Path, handler=None, computer=None):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    if handler is None:
        def handler(request):
            return httpx.Response(500, json={"error": "should not call LLM"})
    llm = DeepSeekClient(transport=httpx.MockTransport(handler))
    app = create_app(store, engine, llm, token="secret", computer=computer or FakeComputer())
    return app, store


def _collect_ws(ws, stop_types=("chat_done", "chat_error", "chat_cancelled", "terminal_done")):
    events = []
    while True:
        ev = ws.receive_json()
        events.append(ev)
        if ev.get("type") in stop_types:
            break
    return events


# ---------------------------------------------------------------- config
def test_agent_terminal_config_defaults(tmp_path: Path):
    cfg = ConfigStore(tmp_path).public()
    assert cfg["agent_engine"] == ""
    assert cfg["agent_workspace"] == ""
    assert cfg["agent_command_custom"] == ""
    assert cfg["agent_timeout_sec"] == 600
    assert cfg["terminal_shell"] == "powershell"
    assert cfg["terminal_cwd"] == ""
    assert cfg["terminal_ai_enabled"] is True
    assert cfg["terminal_timeout_sec"] == 120


def test_agent_terminal_config_update_and_validation(tmp_path: Path):
    store = ConfigStore(tmp_path)
    store.update(
        {
            "agent_engine": "custom",
            "agent_workspace": "  C:\\Temp\\work  ",
            "agent_command_custom": "my-agent {prompt}",
            "agent_timeout_sec": 3,  # clamped to 15
            "terminal_shell": "cmd",
            "terminal_cwd": "C:\\Windows",
            "terminal_ai_enabled": False,
            "terminal_timeout_sec": 99999,  # clamped to 1800
        }
    )
    cfg = store.get()
    assert cfg["agent_engine"] == "custom"
    assert cfg["agent_workspace"] == "C:\\Temp\\work"
    assert cfg["agent_command_custom"] == "my-agent {prompt}"
    assert cfg["agent_timeout_sec"] == 15
    assert cfg["terminal_shell"] == "cmd"
    assert cfg["terminal_cwd"] == "C:\\Windows"
    assert cfg["terminal_ai_enabled"] is False
    assert cfg["terminal_timeout_sec"] == 1800
    # persisted
    reloaded = ConfigStore(tmp_path).get()
    assert reloaded["agent_engine"] == "custom"
    assert reloaded["terminal_shell"] == "cmd"

    for bad in (
        {"agent_engine": "unknown"},
        {"terminal_shell": "bash"},
        {"terminal_timeout_sec": "abc"},
        {"terminal_timeout_sec": True},
        {"agent_timeout_sec": "abc"},
        {"agent_workspace": 123},
        {"agent_workspace": "C:\\x\x00y"},
        {"agent_command_custom": "x" * 1001},
    ):
        with pytest.raises(ConfigError):
            store.update(bad)


def test_agent_terminal_full_validation_fallbacks(tmp_path: Path):
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(
        {
            "agent_engine": "bogus",
            "agent_workspace": 42,
            "agent_command_custom": None,
            "terminal_shell": "zsh",
            "terminal_cwd": ["x"],
            "agent_timeout_sec": "bad",
            "terminal_timeout_sec": 999999,
        }
    )
    store = ConfigStore(tmp_path)
    out = store._validate_full(cfg)
    assert out["agent_engine"] == ""
    assert out["agent_workspace"] == ""
    assert out["agent_command_custom"] == ""
    assert out["terminal_shell"] == "powershell"
    assert out["terminal_cwd"] == ""
    assert out["agent_timeout_sec"] == 600
    assert out["terminal_timeout_sec"] == 1800


# ---------------------------------------------------------------- agents module
def test_detect_agents_shape():
    items = agents.detect_agents()
    ids = [a["id"] for a in items]
    assert ids == ["dsh", "codex", "claude", "gemini", "opencode", "qwen", "custom"]
    for item in items:
        assert set(("id", "name", "description", "available", "path", "version", "command_preview")) <= set(item)
    assert items[-1]["custom"] is True


def test_split_command_template_keeps_windows_paths():
    tokens = agents.split_command_template('"C:\\Program Files\\Agent\\agent.exe" run --flag "{prompt}"')
    assert tokens == ["C:\\Program Files\\Agent\\agent.exe", "run", "--flag", "{prompt}"]


def test_build_chat_command_custom_placeholder_and_append(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(agents, "resolve_executable", lambda name, extra=None: sys.executable if name == "pybin" else "")
    cfg = {
        "agent_command_custom": 'pybin script.py --prompt "{prompt}"',
        "agent_workspace": str(tmp_path),
        "agent_timeout_sec": 90,
    }
    info = agents.build_chat_command("custom", cfg, "你好 world")
    assert info["argv"] == [sys.executable, "script.py", "--prompt", "你好 world"]
    assert info["cwd"] == str(tmp_path.resolve())
    assert info["timeout_sec"] == 90

    cfg2 = {"agent_command_custom": "pybin script.py", "agent_workspace": ""}
    info2 = agents.build_chat_command("custom", cfg2, "追加到末尾")
    assert info2["argv"][-1] == "追加到末尾"


def test_build_chat_command_errors_and_env_injection(tmp_path: Path, monkeypatch):
    with pytest.raises(agents.AgentError):
        agents.build_chat_command("", {}, "x")
    with pytest.raises(agents.AgentError):
        agents.build_chat_command("custom", {"agent_command_custom": ""}, "x")
    with pytest.raises(agents.AgentError):
        agents.build_chat_command(
            "custom",
            {"agent_command_custom": "no-such-command-xyz {prompt}"},
            "x",
        )
    with pytest.raises(agents.AgentError):
        agents.build_chat_command(
            "custom",
            {"agent_command_custom": f'"{sys.executable}" -V {{prompt}}', "agent_workspace": str(tmp_path / "missing")},
            "x",
        )
    monkeypatch.setattr(agents, "resolve_executable", lambda name, extra=None: "C:\\fake\\dsh.exe")
    info = agents.build_chat_command(
        "dsh",
        {
            "provider": "deepseek",
            "api_key": "sk-test",
            "agent_command_custom": "",
            "agent_workspace": "",
            "agent_timeout_sec": 120,
        },
        "做任务",
    )
    assert info["argv"] == ["C:\\fake\\dsh.exe", "--profile", "headless", "做任务"]
    assert info["env"]["DEEPSEEK_API_KEY"] == "sk-test"


def test_test_agent_connection_custom_and_missing(tmp_path: Path, monkeypatch):
    script = _write_mock_agent(tmp_path)
    cfg = {"agent_command_custom": f'"{sys.executable}" "{script}" {{prompt}}', "agent_workspace": str(tmp_path)}
    res = agents.test_agent_connection("custom", cfg)
    assert res["ok"] is True
    missing = agents.test_agent_connection("custom", {"agent_command_custom": "no-such-cli-xyz {prompt}"})
    assert missing["ok"] is False
    monkeypatch.setattr(agents, "resolve_executable", lambda name, extra=None: "")
    not_found = agents.test_agent_connection("dsh", {})
    assert not_found["ok"] is False
    assert "dsh" in not_found["detail"].lower() or "npm" in not_found["detail"]


# ---------------------------------------------------------------- terminal manager
needs_windows = pytest.mark.skipif(os.name != "nt", reason="persistent PowerShell/CMD terminal requires Windows")


@needs_windows
def test_terminal_manager_events_and_powershell_errors(tmp_path: Path):
    async def scenario():
        events = []
        manager = TerminalManager(initial_shell="powershell", initial_cwd=str(tmp_path))
        loop = asyncio.get_running_loop()

        async def collect(payload):
            events.append(payload)

        manager.set_emitter(loop, collect)
        try:
            res = await manager.run_command("Write-Output '你好 终端'; Get-Location", timeout=20)
            assert res["ok"] is True and res["shell"] == "powershell"
            assert "你好 终端" in res["output"]
            assert str(tmp_path.resolve()).lower() in res["output"].lower()
            assert res["cwd"].lower() == str(tmp_path.resolve()).lower()

            # cd persists
            res2 = await manager.run_command(f"Set-Location '{tmp_path}'; Write-Output moved", timeout=20)
            assert res2["ok"] is True
            res3 = await manager.run_command("(Get-Location).Path", timeout=20)
            assert res3["cwd"].lower() == str(tmp_path.resolve()).lower()

            # terminating error conversion
            err = await manager.run_command("Write-Error 'boom-test'", timeout=20)
            assert err["ok"] is False and err["exit_code"] == 1
            assert "boom-test" in err["output"]
            assert "[error]" in err["output"]

            # native exit code
            code = await manager.run_command("cmd /c exit 7", timeout=20)
            assert code["ok"] is False and code["exit_code"] == 7

            await asyncio.sleep(0.1)
            kinds = [e["type"] for e in events]
            assert "terminal_output" in kinds
            assert "terminal_done" in kinds
            assert "terminal_state" in kinds
        finally:
            manager.close()

    asyncio.run(scenario())


@needs_windows
def test_terminal_manager_streams_output_and_fails_interactive_fast(tmp_path: Path):
    async def scenario():
        events = []
        manager = TerminalManager(initial_shell="powershell", initial_cwd=str(tmp_path))
        loop = asyncio.get_running_loop()

        async def collect(payload):
            events.append(payload)

        manager.set_emitter(loop, collect)
        try:
            started = time.perf_counter()
            task = asyncio.create_task(
                manager.run_command(
                    "1..3 | ForEach-Object { Write-Output \"tick$_\"; Start-Sleep -Milliseconds 280 }",
                    timeout=15,
                )
            )
            first_tick_at = None
            while not task.done():
                if any(e.get("type") == "terminal_output" and "tick1" in str(e.get("text")) for e in events):
                    first_tick_at = time.perf_counter() - started
                    break
                await asyncio.sleep(0.03)
            res = await task
            total = time.perf_counter() - started
            assert res["ok"] and "tick3" in res["output"], res
            # Output must reach the UI before the command completes (live streaming).
            assert first_tick_at is not None and first_tick_at < total - 0.3, (first_tick_at, total)

            # PowerShell prompts fail immediately instead of holding the shell forever.
            t0 = time.perf_counter()
            prompt_res = await manager.run_command("Read-Host '请输入内容'", timeout=8)
            assert time.perf_counter() - t0 < 5.0
            assert prompt_res["status"] != "timeout" and prompt_res["ok"] is False, prompt_res
            assert "非交互模式" in prompt_res["output"] or "[error]" in prompt_res["output"]

            # Native program reading stdin also gets EOF instead of blocking.
            t0 = time.perf_counter()
            py = sys.executable.replace("'", "''")
            native_res = await manager.run_command(f"& '{py}' -c \"input('wait?')\"", timeout=10)
            assert time.perf_counter() - t0 < 5.0
            assert native_res["status"] != "timeout", native_res

            ok = await manager.run_command("Write-Output 'still-alive'", timeout=15)
            assert ok["ok"] and "still-alive" in ok["output"], ok
        finally:
            manager.close()

    asyncio.run(scenario())


@needs_windows
def test_terminal_manager_races_and_caller_cancel_release_busy(tmp_path: Path):
    async def scenario():
        manager = TerminalManager(initial_shell="powershell", initial_cwd=str(tmp_path))
        try:
            # Timeout then immediate new command (stale reader EOF must not poison it).
            for i in range(3):
                slow = await manager.run_command("Start-Sleep -Seconds 5", timeout=1)
                assert slow["status"] == "timeout", slow
                fast = await manager.run_command(f"Write-Output 'after-{i}'", timeout=15)
                assert fast["ok"] and f"after-{i}" in fast["output"], fast

            # A second command returns busy immediately instead of queueing behind the first.
            slow_task = asyncio.create_task(manager.run_command("Start-Sleep -Seconds 4", timeout=10))
            await asyncio.sleep(0.35)
            t0 = time.perf_counter()
            busy = await manager.run_command("Write-Output nope", timeout=5)
            assert time.perf_counter() - t0 < 0.5
            assert busy["ok"] is False and "正在执行" in busy["error"], busy
            await manager.cancel_current("test stop")
            cancelled = await slow_task
            assert cancelled["status"] == "cancelled", cancelled

            # Cancelling the caller (chat interrupt / socket close) must kill the
            # running command and clear busy so the terminal never stays stuck.
            task = asyncio.create_task(manager.run_command("Start-Sleep -Seconds 30", timeout=60))
            await asyncio.sleep(0.45)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0.05)
            snap = manager.snapshot(include_output=False)
            assert snap["busy"] is False, snap
            assert snap["history"][-1]["status"] == "cancelled", snap["history"][-1]
            recovered = await manager.run_command("Write-Output 'recovered-caller-cancel'", timeout=15)
            assert recovered["ok"] and "recovered-caller-cancel" in recovered["output"], recovered
        finally:
            manager.close()

    asyncio.run(scenario())


@needs_windows
def test_terminal_manager_cmd_chinese_timeout_recovery(tmp_path: Path):
    async def scenario():
        manager = TerminalManager(initial_shell="cmd", initial_cwd=str(tmp_path))
        try:
            res = await manager.run_command("echo 你好 CMD", timeout=20)
            assert res["ok"] is True and res["shell"] == "cmd"
            assert "你好 CMD" in res["output"]

            res2 = await manager.run_command("cd /d C:\\Windows", timeout=20)
            assert res2["ok"] is True
            res3 = await manager.run_command("cd", timeout=20)
            assert res3["ok"] is True
            assert "C:\\Windows" in res3["output"]
            assert res3["cwd"].lower() == "c:\\windows"

            switched = await manager.set_shell("powershell")
            assert switched["ok"] is True and switched["state"]["shell"] == "powershell"
            slow = await manager.run_command("Start-Sleep -Seconds 10", timeout=1)
            assert slow["ok"] is False and slow["status"] == "timeout"
            recovered = await manager.run_command("Write-Output recovered", timeout=20)
            assert recovered["ok"] is True and "recovered" in recovered["output"]
            bad_shell = await manager.set_shell("bash")
            assert bad_shell["ok"] is False
        finally:
            manager.close()

    asyncio.run(scenario())


# ---------------------------------------------------------------- server REST + WS
def test_server_agents_and_terminal_rest(tmp_path: Path):
    app, _store = _make_app(tmp_path)
    with TestClient(app) as client:
        r = client.get("/api/agents", headers=HEADERS)
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True and len(data["agents"]) == 7
        r = client.post("/api/agents/detect", headers=HEADERS)
        assert r.status_code == 200 and len(r.json()["agents"]) == 7
        r = client.post("/api/agents/test", headers=HEADERS, json={"engine": "custom", "agent_command_custom": f'"{sys.executable}" -V {{prompt}}'})
        assert r.status_code == 200 and r.json()["ok"] is True
        r = client.get("/api/terminal/state", headers=HEADERS)
        assert r.status_code == 200
        state = r.json()["state"]
        assert state["shell"] == "powershell" and state["history"] == [] and state["busy"] is False


@needs_windows
def test_server_terminal_websocket_flow(tmp_path: Path):
    app, _store = _make_app(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "terminal_exec", "request_id": "t1", "command": "Write-Output 'ws-term-ok'"})
            events = _collect_ws(ws, stop_types=("terminal_done", "terminal_error"))
        kinds = [e["type"] for e in events]
        assert "terminal_output" in kinds
        assert "terminal_done" in kinds
        done = next(e for e in events if e["type"] == "terminal_done")
        assert done["status"] == "success" and done["exit_code"] == 0
        outputs = "".join(e.get("text", "") for e in events if e["type"] == "terminal_output")
        assert "ws-term-ok" in outputs
        state = client.get("/api/terminal/state", headers=HEADERS).json()["state"]
        assert len(state["history"]) == 1
        assert state["history"][0]["status"] == "success"
        assert "ws-term-ok" in "".join(o["text"] for o in state["history"][0]["output"])

        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "terminal_set_shell", "shell": "cmd"})
            events = _collect_ws(ws, stop_types=("terminal_state", "terminal_error"))
            states = [e for e in events if e["type"] == "terminal_state"]
            assert states and states[-1]["state"]["shell"] == "cmd"
            ws.send_json({"type": "terminal_exec", "request_id": "t2", "command": "echo cmd-ws-ok"})
            events2 = _collect_ws(ws, stop_types=("terminal_done", "terminal_error"))
            done2 = next(e for e in events2 if e["type"] == "terminal_done")
            assert done2["status"] == "success"
            out2 = "".join(e.get("text", "") for e in events2 if e["type"] == "terminal_output")
            assert "cmd-ws-ok" in out2


def test_server_external_agent_chat_success_and_failure(tmp_path: Path):
    script = _write_mock_agent(tmp_path)
    template = f'"{sys.executable}" "{script}" {{prompt}}'
    app, store = _make_app(tmp_path)
    # No API key is required in external agent mode.
    store.update(
        {
            "clear_api_key": True,
            "agent_engine": "custom",
            "agent_command_custom": template,
            "agent_workspace": str(tmp_path),
            "memory_auto_capture": False,
        }
    )
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "a1",
                    "messages": [{"role": "user", "content": "帮我检查桌面文件"}],
                }
            )
            events = _collect_ws(ws, stop_types=("chat_done", "chat_error", "chat_cancelled"))
        kinds = [e["type"] for e in events]
        assert kinds[0] == "chat_start"
        assert "chat_model" in kinds
        model_ev = next(e for e in events if e["type"] == "chat_model")
        assert model_ev["model"] == "自定义 Agent"
        assert "chat_delta" in kinds
        assert kinds[-1] == "chat_done"
        done = events[-1]
        assert "帮我检查桌面文件" in done["content"]
        assert "目录：" + str(tmp_path.resolve()) in done["content"]
        deltas = "".join(e.get("content", "") for e in events if e["type"] == "chat_delta")
        assert deltas.strip() == done["content"]

        # failure path
        fail_dir = tmp_path / "fail"
        fail_dir.mkdir()
        fail_script = _write_mock_agent(fail_dir, fail=True)
        store.update({"agent_command_custom": f'"{sys.executable}" "{fail_script}" {{prompt}}'})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "a2",
                    "messages": [{"role": "user", "content": "触发失败"}],
                }
            )
            events2 = _collect_ws(ws, stop_types=("chat_done", "chat_error", "chat_cancelled"))
        assert events2[-1]["type"] == "chat_error"
        assert events2[-1]["code"] == "agent_failed"
        assert "退出码 3" in events2[-1]["message"]
        assert "模拟外部代理失败" in events2[-1]["message"]

        # missing executable
        store.update({"agent_command_custom": "no-such-agent-xyz {prompt}"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "a3",
                    "messages": [{"role": "user", "content": "找不到命令"}],
                }
            )
            events3 = _collect_ws(ws, stop_types=("chat_done", "chat_error", "chat_cancelled"))
        assert events3[-1]["type"] == "chat_error"
        assert events3[-1]["code"] == "agent_unavailable"


@needs_windows
def test_server_computer_terminal_tool(tmp_path: Path):
    requests = []

    def handler(request):
        body = json.loads(request.content.decode("utf-8"))
        requests.append(body)
        n = len(requests)
        if n == 1:
            return httpx.Response(200, text=tool_call_sse("call_t1", "terminal_run", json.dumps({"command": "Write-Output '终端工具成功'"})))
        return httpx.Response(200, text=content_sse("已在终端执行并确认输出。"))

    app, store = _make_app(tmp_path, handler, computer=FakeComputer())
    store.update({"api_key": "sk-test", "memory_auto_capture": False})
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c-term",
                    "computer_use": True,
                    "messages": [{"role": "user", "content": "用终端输出一段文字"}],
                }
            )
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled"):
                    break
    assert events[-1]["type"] == "chat_done"
    assert "已在终端执行" in events[-1]["content"]
    tool_names = [t["function"]["name"] for t in requests[0]["tools"]]
    assert "terminal_run" in tool_names
    steps = [e["step"] for e in events if e["type"] == "computer_step"]
    assert any(s["tool"] == "terminal_run" and s["status"] == "done" and "终端" in s["title"] for s in steps)
    # second LLM request contains the tool result with terminal output
    tool_msg = next(m for m in requests[1]["messages"] if m.get("role") == "tool")
    assert "终端工具成功" in tool_msg["content"]
    assert "exit_code" in tool_msg["content"] and "cwd" in tool_msg["content"]


@needs_windows
def test_server_computer_terminal_tool_can_be_disabled(tmp_path: Path):
    requests = []

    def handler(request):
        body = json.loads(request.content.decode("utf-8"))
        requests.append(body)
        if len(requests) == 1:
            return httpx.Response(200, text=content_sse("好的。"))
        return httpx.Response(200, text=content_sse("完成。"))

    app, store = _make_app(tmp_path, handler, computer=FakeComputer())
    store.update({"api_key": "sk-test", "terminal_ai_enabled": False, "memory_auto_capture": False})
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "c-off",
                    "computer_use": True,
                    "messages": [{"role": "user", "content": "看看"}],
                }
            )
            while True:
                ev = ws.receive_json()
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled"):
                    break
    tool_names = [t["function"]["name"] for t in requests[0]["tools"]]
    assert "terminal_run" not in tool_names
    assert "screenshot" in tool_names
