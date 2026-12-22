"""Smoke-test the frozen backend EXE with the trimmed models and the mock DeepSeek server."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
BACKEND_EXE = ROOT / "packaging" / "backend" / "voicechat-backend.exe"
MODELS_DIR = ROOT / "packaging" / "models"
BREEZE_DIR = ROOT / "packaging" / "breeze"
MOCK_PORT = 17997


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def process_pids(image_name: str) -> set[int]:
    pids: set[int] = set()
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="ignore",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 2 and parts[0].lower() == image_name.lower():
                try:
                    pids.add(int(parts[1]))
                except ValueError:
                    pass
    except Exception:
        pass
    return pids


def main() -> int:
    for p in (BACKEND_EXE, MODELS_DIR, BREEZE_DIR):
        if not p.exists():
            print(f"missing: {p}")
            return 1
    calc_before = process_pids("CalculatorApp.exe") | process_pids("calc.exe")

    mock = subprocess.Popen(
        [str(PYTHON), "-u", str(ROOT / "tools" / "mock_deepseek.py"), "--port", str(MOCK_PORT)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    tmp = Path(tempfile.mkdtemp(prefix="vc-frozen-"))
    data_dir = tmp / "data"
    data_dir.mkdir()
    log_path = tmp / "backend.log"
    port = free_port()
    token = "frozen-test-token"

    backend = subprocess.Popen(
        [
            str(BACKEND_EXE),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--token",
            token,
            "--data-dir",
            str(data_dir),
            "--models-dir",
            str(MODELS_DIR),
            "--breeze-dir",
            str(BREEZE_DIR),
        ],
        cwd=ROOT,
        stdout=open(log_path, "wb"),
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    base = f"http://127.0.0.1:{port}"
    headers = {"X-App-Token": token}

    try:
        deadline = time.time() + 180
        health = None
        while time.time() < deadline:
            if backend.poll() is not None:
                print("backend exited early", backend.returncode)
                print(log_path.read_text(encoding="utf-8", errors="replace")[-4000:])
                return 1
            try:
                r = httpx.get(f"{base}/health", timeout=2)
                if r.status_code == 200:
                    health = r.json()
                    if health.get("engine", {}).get("asr") == "ready" and health.get("engine", {}).get("tts") == "ready":
                        break
                    if health.get("engine", {}).get("asr") == "error" or health.get("engine", {}).get("tts") == "error":
                        print("engine error:", json.dumps(health, ensure_ascii=False))
                        print(log_path.read_text(encoding="utf-8", errors="replace")[-4000:])
                        return 1
            except Exception:
                pass
            time.sleep(0.5)
        if not health or health.get("engine", {}).get("asr") != "ready" or health.get("engine", {}).get("tts") != "ready":
            print("engine not ready in time:", health)
            print(log_path.read_text(encoding="utf-8", errors="replace")[-4000:])
            return 1
        print("health ready:", json.dumps(health["engine"], ensure_ascii=False))
        print("backend version:", health.get("version"))
        assert health.get("version") == "2.2.0", health

        r = httpx.put(
            f"{base}/api/config",
            headers=headers,
            json={
                "api_key": "sk-frozen-test",
                "provider": "deepseek",
                "protocol": "openai",
                "base_url": f"http://127.0.0.1:{MOCK_PORT}",
                "model": "deepseek-flash",
                "auto_speak": False,
                "auto_send": True,
                "auto_stop": True,
            },
            timeout=10,
        )
        r.raise_for_status()
        cfg_payload = r.json()
        print("config saved; model =", cfg_payload["config"]["model"])
        providers = cfg_payload.get("api_providers") or []
        assert len(providers) >= 20 and any(p.get("id") == "custom" for p in providers), len(providers)

        r = httpx.post(
            f"{base}/api/models",
            headers=headers,
            json={"provider": "custom", "protocol": "openai", "base_url": f"http://127.0.0.1:{MOCK_PORT}"},
            timeout=15,
        )
        r.raise_for_status()
        model_list = r.json()
        model_ids = [m.get("id") for m in model_list.get("models", [])]
        print("frozen /api/models:", model_list.get("source"), model_ids)
        assert model_list.get("ok") and "mock-chat-extra" in model_ids, model_list

        r = httpx.post(
            f"{base}/api/test/connection",
            headers=headers,
            json={"provider": "custom", "protocol": "openai", "base_url": f"http://127.0.0.1:{MOCK_PORT}", "model": "mock-chat-extra"},
            timeout=15,
        )
        r.raise_for_status()
        conn = r.json()
        print("frozen /api/test/connection:", conn)
        assert conn.get("ok") and conn.get("model") == "mock-chat-extra", conn

        wav_bytes = (ROOT / "backend" / "models" / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17" / "test_wavs" / "zh.wav").read_bytes()
        t0 = time.time()
        r = httpx.post(f"{base}/api/asr", headers=headers, json={"wav_base64": base64.b64encode(wav_bytes).decode()}, timeout=60)
        r.raise_for_status()
        asr = r.json()
        print(f"ASR ({time.time() - t0:.2f}s):", json.dumps(asr, ensure_ascii=False))
        assert "开放" in asr.get("text", "") or "早上" in asr.get("text", ""), asr

        t0 = time.time()
        r = httpx.post(f"{base}/api/tts", headers=headers, json={"text": "你好，我是知夏。今天想聊点什么呢？"}, timeout=120)
        r.raise_for_status()
        wav = r.content
        print(f"TTS ({time.time() - t0:.2f}s): {len(wav)} bytes, header={wav[:4]!r}, type={r.headers.get('content-type')}")
        assert wav[:4] == b"RIFF" and len(wav) > 20000, len(wav)
        preset_log = log_path.read_text(encoding="utf-8", errors="replace")
        loaded = re.search(r"loaded (\d+) saved voices", preset_log)
        assert loaded and int(loaded.group(1)) >= 12, preset_log[-3000:]
        assert "gen  design" not in preset_log and not re.search(r"gen\s+design", preset_log), preset_log[-3000:]
        assert re.search(r"gen\s+(clone|direction)", preset_log), preset_log[-3000:]
        print("Breeze preset voice anchors:", loaded.group(0), "| preset TTS used saved voice:", re.search(r"gen\s+(clone|direction)", preset_log).group(0).strip())

        # A brand-new custom description must create one saved anchor (design) and
        # then synthesize with the fixed voice (clone); repeating it must skip design.
        custom_instruction = (
            f"一位成熟知性的女性，声音低沉有磁性，语速从容。编号 {os.getpid()}-{int(time.time() * 1000)}。"
        )
        t0 = time.time()
        r = httpx.post(
            f"{base}/api/tts",
            headers=headers,
            json={"text": "试听自定义音色。", "instruction": custom_instruction},
            timeout=120,
        )
        r.raise_for_status()
        print(f"TTS custom instruction first ({time.time() - t0:.2f}s): {len(r.content)} bytes")
        assert r.content[:4] == b"RIFF" and len(r.content) > 20000
        custom_log = log_path.read_text(encoding="utf-8", errors="replace")
        new_log = custom_log[len(preset_log):]
        assert "Voice anchor ready" in new_log, new_log[-3000:]
        assert re.search(r"gen\s+design", new_log), new_log[-3000:]
        assert re.search(r"gen\s+clone", new_log), new_log[-3000:]

        t0 = time.time()
        r = httpx.post(
            f"{base}/api/tts",
            headers=headers,
            json={"text": "自定义音色第二句。", "instruction": custom_instruction},
            timeout=120,
        )
        r.raise_for_status()
        print(f"TTS custom instruction reused ({time.time() - t0:.2f}s): {len(r.content)} bytes")
        assert r.content[:4] == b"RIFF" and len(r.content) > 20000
        reused_log = log_path.read_text(encoding="utf-8", errors="replace")[len(custom_log):]
        assert "Voice anchor ready" not in reused_log and not re.search(r"gen\s+design", reused_log), reused_log[-3000:]
        assert re.search(r"gen\s+clone", reused_log), reused_log[-3000:]
        print("Breeze voice anchors: preset loaded, custom anchor created once then reused (clone, no redesign)")

        with connect(f"ws://127.0.0.1:{port}/ws?token={token}", open_timeout=10, max_size=16 * 1024 * 1024) as ws:
            ws.send(json.dumps({"type": "chat", "request_id": "frozen-1", "messages": [{"role": "user", "content": "你好"}]}))
            events = []
            while True:
                ev = json.loads(ws.recv(timeout=20))
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "error"):
                    break
            kinds = [e.get("type") for e in events]
            final = events[-1]
            print("WS chat events:", kinds, "final content:", final.get("content"))
            assert final.get("type") == "chat_done" and ("语音链路" in final.get("content", "") or "简短回复" in final.get("content", "")), final

            ws.send(json.dumps({"type": "synthesize", "request_id": "frozen-tts-1", "text": "第一句。第二句。"}))
            kinds = []
            chunks = 0
            while True:
                ev = json.loads(ws.recv(timeout=60))
                kinds.append(ev.get("type"))
                if ev.get("type") == "tts_chunk":
                    chunks += 1
                    assert base64.b64decode(ev["wav"])[:4] == b"RIFF"
                if ev.get("type") in ("tts_done", "tts_error", "error"):
                    break
            print("WS TTS events:", kinds)
            assert kinds[-1] == "tts_done" and chunks >= 1, kinds

            # Computer mode inside the frozen backend: Pillow screenshot +
            # real tool execution (launch calc, type text) via the mock server.
            ws.send(
                json.dumps(
                    {
                        "type": "chat",
                        "request_id": "frozen-computer-1",
                        "computer_use": True,
                        "messages": [{"role": "user", "content": "打开计算器并输入语聊电脑模式测试"}],
                    }
                )
            )
            events = []
            while True:
                ev = json.loads(ws.recv(timeout=90))
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled", "error"):
                    break
            kinds = [e.get("type") for e in events]
            shots = [e for e in events if e.get("type") == "computer_screenshot"]
            steps = [e for e in events if e.get("type") == "computer_step" and e.get("step", {}).get("status") == "done"]
            print(
                "WS computer events:",
                kinds,
                "shots:",
                len(shots),
                "steps:",
                [(s["step"]["tool"], s["step"]["title"]) for s in steps],
            )
            assert kinds[0] == "chat_start" and "computer_start" in kinds, kinds
            assert len(shots) >= 3 and str(shots[0].get("data_url", "")).startswith("data:image/jpeg;base64,"), len(shots)
            assert shots[0].get("width") == 1600 and shots[0].get("height") == 900, (shots[0].get("width"), shots[0].get("height"))
            assert [s["step"]["tool"] for s in steps] == ["launch_app", "type_text"], steps
            assert events[-1].get("type") == "chat_done" and "电脑模式测试完成" in events[-1].get("content", ""), events[-1]

            # Multi-mouse concurrency inside the frozen backend: 4 virtual sub
            # mice move in parallel through multi_mouse, stream mouse_state
            # events, and mouse_channels lists 5/40 lanes.
            ws.send(
                json.dumps(
                    {
                        "type": "chat",
                        "request_id": "frozen-multimouse-1",
                        "computer_use": True,
                        "messages": [{"role": "user", "content": "多鼠标并发测试"}],
                    }
                )
            )
            events = []
            while True:
                ev = json.loads(ws.recv(timeout=90))
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled", "error"):
                    break
            kinds = [e.get("type") for e in events]
            mouse_states = [e for e in events if e.get("type") == "mouse_state"]
            shots = [e for e in events if e.get("type") == "computer_screenshot"]
            steps = [e for e in events if e.get("type") == "computer_step" and e.get("step", {}).get("status") == "done"]
            print(
                "WS multi-mouse events:",
                {k: kinds.count(k) for k in sorted(set(kinds))},
                "steps:",
                [(s["step"]["tool"], s["step"]["title"]) for s in steps],
            )
            assert any(e.get("type") == "computer_start" for e in events), kinds
            assert len(mouse_states) >= 1, kinds
            assert any(len(e.get("mice") or []) >= 5 for e in mouse_states), mouse_states[-1]
            assert all(e.get("max") == 40 for e in mouse_states), mouse_states[-1]
            assert [s["step"]["tool"] for s in steps] == ["multi_mouse", "mouse_channels"], steps
            assert "多鼠标并发 4 路" in steps[0]["step"]["title"], steps[0]
            assert "5/40" in steps[1]["step"]["title"], steps[1]
            final_shot = shots[-1] if shots else {}
            mouse_ids = [m.get("id") for m in (final_shot.get("mice") or [])]
            assert mouse_ids == ["main", "sub-1", "sub-2", "sub-3", "sub-4"], mouse_ids
            assert events[-1].get("type") == "chat_done" and "多鼠标并发完成" in events[-1].get("content", ""), events[-1]
            stats = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
            mm_req = next(
                r
                for r in reversed(stats["requests"])
                if r.get("computer_prompt") and r.get("tool_count") == 0 and "multi_mouse" in (r.get("tool_names") or [])
            )
            assert len(mm_req.get("tool_names") or []) == 12, mm_req.get("tool_names")
            assert "mouse_channels" in mm_req["tool_names"] and "multi_mouse" in mm_req["tool_names"]

        print("FROZEN BACKEND TEST PASSED")
        return 0
    finally:
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/pid", str(backend.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            backend.terminate()
            backend.wait(timeout=5)
        except Exception:
            backend.kill()
        mock.terminate()
        try:
            mock.wait(timeout=5)
        except Exception:
            mock.kill()
        calc_after = process_pids("CalculatorApp.exe") | process_pids("calc.exe")
        for pid in calc_after - calc_before:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=8,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())