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
        assert health.get("version") == "2.10.0", health
        assert health["engine"].get("tts_mode") == "breeze", health["engine"]
        assert health["engine"].get("asr_mode") == "local", health["engine"]
        r = httpx.get(f"{base}/api/models/local/status", headers=headers, timeout=15)
        r.raise_for_status()
        local_models = r.json()
        print("frozen /api/models/local/status:", json.dumps(local_models.get("installed"), ensure_ascii=False), "bundled=", local_models.get("bundled"))
        assert local_models.get("bundled") is True and local_models.get("installed", {}).get("all") is True, local_models
        assert [c.get("id") for c in local_models.get("components", [])] == ["breeze_model", "breeze_runtime", "sensevoice"], local_models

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
        assert len(cfg_payload.get("personas") or []) >= 5 and cfg_payload.get("persona_limits"), cfg_payload.get("persona_stats")
        assert cfg_payload.get("memories") == [] and cfg_payload.get("memory_limits"), cfg_payload.get("memory_stats")
        assert cfg_payload["config"].get("web_search_enabled") is True
        assert cfg_payload["config"].get("tts_engine") == "breeze"
        assert cfg_payload["config"].get("stt_engine") == "local"
        assert cfg_payload["config"].get("tts_api_model") == "tts-1"
        assert cfg_payload["config"].get("stt_api_model") == "whisper-1"

        # 2.8.0: external agent catalog and terminal state are bundled in the frozen backend.
        r = httpx.get(f"{base}/api/agents", headers=headers, timeout=15)
        r.raise_for_status()
        agents_payload = r.json()
        agent_ids = [a.get("id") for a in agents_payload.get("agents", [])]
        print("frozen /api/agents:", [(a.get("id"), a.get("available")) for a in agents_payload.get("agents", [])])
        assert agent_ids == ["dsh", "codex", "claude", "gemini", "opencode", "qwen", "custom"], agent_ids
        r = httpx.get(f"{base}/api/terminal/state", headers=headers, timeout=10)
        r.raise_for_status()
        term_state = r.json()
        assert term_state.get("ok") is True and term_state["state"].get("shell") == "powershell", term_state

        # 2.6.0: balance lookup, Windows SAPI system voices, and API TTS/STT drafts.
        r = httpx.get(f"{base}/api/balance", headers=headers, timeout=15)
        r.raise_for_status()
        balance = r.json()
        print("frozen /api/balance:", json.dumps(balance, ensure_ascii=False))
        assert balance.get("ok") is True and balance.get("provider") == "DeepSeek", balance
        assert balance.get("total_balance") == 88.6 and balance.get("currency") == "CNY", balance
        assert len(balance.get("balances") or []) == 1, balance

        r = httpx.get(f"{base}/api/voices/system", headers=headers, timeout=20)
        r.raise_for_status()
        sys_voices = r.json()
        print("frozen /api/voices/system:", sys_voices.get("count"), sys_voices.get("default_voice"))
        assert sys_voices.get("ok") is True and sys_voices.get("count", 0) >= 1, sys_voices
        assert any("Huihui" in v.get("name", "") for v in sys_voices["voices"]), sys_voices["voices"]

        speech_draft = {
            "api_key": "sk-frozen-test",
            "provider": "deepseek",
            "protocol": "openai",
            "base_url": f"http://127.0.0.1:{MOCK_PORT}",
            "tts_engine": "api",
            "tts_api_model": "tts-1",
            "tts_api_voice": "alloy",
            "stt_engine": "api",
            "stt_api_model": "whisper-1",
        }
        mock_before = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
        r = httpx.post(f"{base}/api/test/tts", headers=headers, json=speech_draft, timeout=20)
        r.raise_for_status()
        tts_api_test = r.json()
        print("frozen /api/test/tts:", tts_api_test)
        assert tts_api_test.get("ok") is True and tts_api_test.get("bytes", 0) > 1000, tts_api_test
        r = httpx.post(f"{base}/api/test/stt", headers=headers, json=speech_draft, timeout=20)
        r.raise_for_status()
        stt_api_test = r.json()
        print("frozen /api/test/stt:", stt_api_test)
        assert stt_api_test.get("ok") is True, stt_api_test
        mock_after = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
        assert len(mock_after["tts_requests"]) > len(mock_before["tts_requests"]), mock_after["tts_requests"]
        assert len(mock_after["stt_requests"]) > len(mock_before["stt_requests"]), mock_after["stt_requests"]

        # Global memory + custom persona lifecycle in the frozen backend.
        r = httpx.post(
            f"{base}/api/memory",
            headers=headers,
            json={"content": "用户喜欢黑色极简风格", "category": "偏好", "pinned": True},
            timeout=10,
        )
        r.raise_for_status()
        assert r.json()["stats"]["total"] == 1 and r.json()["memory"]["pinned"] is True
        r = httpx.post(
            f"{base}/api/personas",
            headers=headers,
            json={"name": "冻结人设", "tagline": "冻结测试专用", "system_prompt": "你是冻结测试人设，说话简短直接。"},
            timeout=10,
        )
        r.raise_for_status()
        frozen_persona = r.json()["persona"]
        frozen_persona_id = frozen_persona["id"]
        assert re.match(r"^persona_[0-9a-f]{10}$", frozen_persona_id) and frozen_persona["builtin"] is False
        r = httpx.put(
            f"{base}/api/config",
            headers=headers,
            json={"persona_id": frozen_persona_id, "memory_enabled": True, "memory_auto_capture": True},
            timeout=10,
        )
        r.raise_for_status()
        assert r.json()["config"]["persona_id"] == frozen_persona_id
        soul_path = data_dir / "personas" / "SOUL.md"
        memory_md_path = data_dir / "memory" / "MEMORY.md"
        assert soul_path.is_file() and memory_md_path.is_file(), (soul_path, memory_md_path)
        assert "冻结人设" in soul_path.read_text(encoding="utf-8") and "冻结测试人设" in soul_path.read_text(encoding="utf-8")
        assert "用户喜欢黑色极简风格" in memory_md_path.read_text(encoding="utf-8")
        print("memory + persona persisted: SOUL.md / MEMORY.md written")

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

        # Reference-audio custom voice lifecycle: upload WAV, auto-transcribe
        # reference text, persist audio + Breeze anchor, preview TTS with pure
        # cloning, then delete and verify fallback + local cleanup.
        before_custom_log = log_path.read_text(encoding="utf-8", errors="replace")
        t0 = time.time()
        r = httpx.post(
            f"{base}/api/voices/custom",
            headers=headers,
            json={
                "name": "冻结测试音色",
                "wav_base64": base64.b64encode(wav_bytes).decode(),
                "ref_text": "",
                "source_filename": "zh.wav",
            },
            timeout=180,
        )
        r.raise_for_status()
        created = r.json()
        custom_voice = created["voice"]
        custom_voice_id = custom_voice["id"]
        print(f"custom voice created ({time.time() - t0:.2f}s):", json.dumps(custom_voice, ensure_ascii=False))
        assert re.match(r"^custom_[0-9a-f]{10}$", custom_voice_id), custom_voice
        assert custom_voice["name"] == "冻结测试音色" and custom_voice["is_custom"] is True
        assert "开放" in custom_voice["ref_text"] or "早上" in custom_voice["ref_text"], custom_voice
        assert 5.0 <= custom_voice["duration"] <= 6.0, custom_voice
        audio_path = data_dir / "voices" / "audio" / f"{custom_voice_id}.wav"
        anchor_path = Path(os.environ.get("LOCALAPPDATA", "")) / "VoiceChat" / "engine" / "breeze-voices" / f"{custom_voice_id}.breeze"
        assert audio_path.is_file() and audio_path.read_bytes()[:4] == b"RIFF", audio_path
        assert anchor_path.is_file(), anchor_path
        custom_log = log_path.read_text(encoding="utf-8", errors="replace")
        assert "Creating reference voice anchor" in custom_log[len(before_custom_log):], custom_log[-2000:]

        r = httpx.put(f"{base}/api/config", headers=headers, json={"voice_id": custom_voice_id, "voice_style": "natural"}, timeout=10)
        r.raise_for_status()
        assert r.json()["config"]["voice_id"] == custom_voice_id
        assert r.json()["custom_voices"][0]["id"] == custom_voice_id

        t0 = time.time()
        r = httpx.post(f"{base}/api/tts", headers=headers, json={"text": "这是克隆音色测试。"}, timeout=120)
        r.raise_for_status()
        print(f"custom voice TTS ({time.time() - t0:.2f}s): {len(r.content)} bytes")
        assert r.content[:4] == b"RIFF" and len(r.content) > 20000, len(r.content)
        custom_ws_log = log_path.read_text(encoding="utf-8", errors="replace")
        assert re.search(r"gen\s+clone", custom_ws_log[len(custom_log):]), custom_ws_log[-3000:]
        assert not re.search(r"gen\s+design", custom_ws_log[len(custom_log):]), custom_ws_log[-3000:]

        r = httpx.put(f"{base}/api/config", headers=headers, json={"voice_id": "zf_008"}, timeout=10)
        r.raise_for_status()
        assert r.json()["config"]["voice_id"] == "zf_008"
        print("reference voice anchor ready; pure-clone TTS OK; config restored for design tests")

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

        # Select the reference-clone custom voice for the websocket stream test.
        r = httpx.put(f"{base}/api/config", headers=headers, json={"voice_id": custom_voice_id, "voice_style": "natural"}, timeout=10)
        r.raise_for_status()
        assert r.json()["config"]["voice_id"] == custom_voice_id
        ws_log_before = log_path.read_text(encoding="utf-8", errors="replace")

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
            stats_events = [e for e in events if e.get("type") == "chat_stats"]
            assert stats_events, kinds
            final_stats = final.get("stats") or {}
            print("frozen chat stats:", json.dumps({k: final_stats.get(k) for k in ("tokens_per_sec", "ttft_ms", "completion_tokens", "cache_hit_rate", "has_cache_data", "final")}, ensure_ascii=False))
            assert final_stats.get("final") is True, final_stats
            assert final_stats.get("completion_tokens") == 60, final_stats
            assert final_stats.get("tokens_per_sec", 0) > 0, final_stats
            assert final_stats.get("has_cache_data") is True, final_stats
            assert abs(final_stats.get("cache_hit_rate", 0) - 32 / 42) < 0.001, final_stats
            assert final_stats.get("cache_hit_tokens") == 32 and final_stats.get("cache_total_tokens") == 42, final_stats
            assert all(e.get("type") != "chat_stats" or e.get("request_id") == "frozen-1" for e in events), stats_events
            mock_stats = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
            injected = [
                r
                for r in mock_stats["requests"]
                if r.get("stream") and not r.get("has_tools") and not r.get("memory_extract") and r.get("last_user") == "你好"
            ]
            assert injected, "frozen WS chat request missing from mock stats"
            latest_injected = injected[-1]
            assert latest_injected.get("persona_prompt") is True, latest_injected.get("system_text", "")[-1200:]
            assert latest_injected.get("memory_prompt") is True, latest_injected.get("system_text", "")[-1200:]
            assert "## 当前人设：冻结人设" in latest_injected["system_text"] and "你是冻结测试人设" in latest_injected["system_text"]
            assert "## 全局记忆" in latest_injected["system_text"] and "用户喜欢黑色极简风格" in latest_injected["system_text"]
            assert latest_injected.get("web_search_declared") is True, latest_injected
            assert latest_injected.get("server_tools") == ["deepseek_web_search"], latest_injected.get("server_tools")
            print("frozen WS chat injected persona + global memory into system prompt")

            # DeepSeek official server-side web search through the frozen backend.
            ws.send(json.dumps({"type": "chat", "request_id": "frozen-search-1", "messages": [{"role": "user", "content": "帮我联网搜索一下宁波今天的天气"}]}))
            events = []
            while True:
                ev = json.loads(ws.recv(timeout=30))
                events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "error"):
                    break
            kinds = [e.get("type") for e in events]
            search_events = [e for e in events if e.get("type") == "web_search"]
            final = events[-1]
            print("WS web search events:", kinds, "stages:", [e.get("stage") for e in search_events])
            assert final.get("type") == "chat_done", final
            assert any(e.get("stage") == "call_started" for e in search_events), search_events
            assert any(e.get("stage") == "call_completed" for e in search_events), search_events
            completed = next(e for e in search_events if e.get("stage") == "call_completed")
            assert completed["call"]["status"] == "completed" and len(completed["call"]["sources"]) == 2, completed
            assert final.get("content") == "宁波今天晴，气温约 12℃到 18℃。", final.get("content")
            assert final.get("server_tool_calls", [{}])[0]["calls"][0]["id"] == "srvtoolu_mock_search_1", final.get("server_tool_calls")
            assert [a["url"] for a in final.get("annotations", [])] == ["https://weather.example/nb", "https://forecast.example/nb"], final.get("annotations")
            mock_stats = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
            search_req = next(
                r for r in reversed(mock_stats["requests"]) if r.get("stream") and r.get("last_user") == "帮我联网搜索一下宁波今天的天气"
            )
            assert search_req.get("web_search_declared") is True and search_req.get("has_tools") is False, search_req
            print("frozen WS web search OK: server_tool_event + server_tool_calls + annotations")

            # Toggle off: config accepts the flag and chat no longer declares the server tool.
            r = httpx.put(f"{base}/api/config", headers=headers, json={"web_search_enabled": False}, timeout=10)
            r.raise_for_status()
            assert r.json()["config"]["web_search_enabled"] is False
            ws.send(json.dumps({"type": "chat", "request_id": "frozen-search-off", "messages": [{"role": "user", "content": "帮我联网搜索一下宁波明天的天气"}]}))
            off_events = []
            while True:
                ev = json.loads(ws.recv(timeout=30))
                off_events.append(ev)
                if ev.get("type") in ("chat_done", "chat_error", "error"):
                    break
            assert off_events[-1].get("type") == "chat_done", off_events[-1]
            assert not any(e.get("type") == "web_search" for e in off_events), [e.get("type") for e in off_events]
            mock_stats = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
            off_req = next(
                r for r in reversed(mock_stats["requests"]) if r.get("stream") and r.get("last_user") == "帮我联网搜索一下宁波明天的天气"
            )
            assert off_req.get("web_search_declared") is False and off_req.get("tools_declared") is False, off_req
            print("frozen WS web search toggle-off OK: no server tool declared")
            r = httpx.put(f"{base}/api/config", headers=headers, json={"web_search_enabled": True}, timeout=10)
            r.raise_for_status()
            assert r.json()["config"]["web_search_enabled"] is True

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
            ws_custom_log = log_path.read_text(encoding="utf-8", errors="replace")[len(ws_log_before):]
            assert re.search(r"gen\s+clone", ws_custom_log), ws_custom_log[-3000:]
            assert not re.search(r"gen\s+design", ws_custom_log), ws_custom_log[-3000:]
            print("WS TTS used selected custom reference voice (clone)")

            # Delete the active custom voice: config falls back and local files vanish.
            r = httpx.delete(f"{base}/api/voices/custom/{custom_voice_id}", headers=headers, timeout=30)
            r.raise_for_status()
            deleted = r.json()
            assert deleted["deleted"] == custom_voice_id and deleted["voices"] == [], deleted
            assert deleted["config"]["voice_id"] == "zf_008", deleted["config"]["voice_id"]
            assert not audio_path.exists(), audio_path
            assert not anchor_path.exists(), anchor_path
            r = httpx.get(f"{base}/api/config", headers=headers, timeout=10)
            r.raise_for_status()
            cfg_after = r.json()
            assert cfg_after["config"]["voice_id"] == "zf_008" and cfg_after["custom_voices"] == []
            print("custom voice deleted: fallback zf_008, audio + Breeze anchor cleaned up")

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
            assert len(mm_req.get("tool_names") or []) == 15, mm_req.get("tool_names")
            assert "mouse_channels" in mm_req["tool_names"] and "multi_mouse" in mm_req["tool_names"]
            assert "terminal_run" in mm_req["tool_names"]
            assert "observe" in mm_req["tool_names"] and "computer_batch" in mm_req["tool_names"]

            # Structure-first UIA inside the frozen backend: observe a real WinForms
            # fixture, receive refs in a text-only tree, then value-write + invoke in one batch.
            fixture = subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-STA",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(ROOT / "build" / "uia_fixture.ps1"),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                time.sleep(2.5)
                ws.send(
                    json.dumps(
                        {
                            "type": "chat",
                            "request_id": "frozen-uia-1",
                            "computer_use": True,
                            "messages": [{"role": "user", "content": "UIA结构测试"}],
                        }
                    )
                )
                events = []
                while True:
                    ev = json.loads(ws.recv(timeout=60))
                    events.append(ev)
                    if ev.get("type") in ("chat_done", "chat_error", "chat_cancelled", "error"):
                        break
                kinds = [e.get("type") for e in events]
                done_steps = [e["step"] for e in events if e.get("type") == "computer_step" and e.get("step", {}).get("status") == "done"]
                print(
                    "frozen UIA steps:",
                    [(s["tool"], s["title"]) for s in done_steps],
                    "final:",
                    events[-1].get("content"),
                )
                assert [s["tool"] for s in done_steps] == ["observe", "computer_batch"], done_steps
                assert "5 个元素" in done_steps[0]["title"], done_steps[0]
                assert done_steps[1]["title"] == "批量完成 2 步", done_steps[1]
                assert events[-1].get("type") == "chat_done" and "UIA 结构测试完成" in events[-1].get("content", ""), events[-1]
                mock_stats = httpx.get(f"http://127.0.0.1:{MOCK_PORT}/stats", timeout=10).json()
                uia_req = next(
                    r
                    for r in reversed(mock_stats["requests"])
                    if r.get("stream")
                    and "UIA结构测试" in (r.get("all_user_text") or "")
                    and r.get("tool_count") == 0
                )
                assert len(uia_req.get("tool_names") or []) == 15, uia_req.get("tool_names")
                print("frozen UIA structure-first batch OK (observe -> refs -> Value+Invoke in one batch)")
            finally:
                if fixture.poll() is None:
                    fixture.kill()

            # 2.8.0: integrated PowerShell terminal through the frozen backend.
            ws.send(json.dumps({"type": "terminal_exec", "request_id": "frozen-term-1", "command": "echo 冻结终端中文"}))
            term_events = []
            deadline_term = time.time() + 20
            while time.time() < deadline_term:
                ev = json.loads(ws.recv(timeout=15))
                term_events.append(ev)
                if ev.get("type") in ("terminal_done", "terminal_error"):
                    break
            out_text = "".join(e.get("text", "") for e in term_events if e.get("type") == "terminal_output")
            done_ev = next((e for e in term_events if e.get("type") in ("terminal_done", "terminal_error")), None)
            print("frozen terminal events:", [e.get("type") for e in term_events], "done:", done_ev)
            assert done_ev and done_ev.get("type") == "terminal_done" and done_ev.get("status") == "success", done_ev
            assert "冻结终端中文" in out_text, out_text

        # 2.6.0 lightweight mode: switch to Windows SAPI TTS + API STT without
        # loading Breeze; /health updates modes and both speech paths work.
        r = httpx.put(f"{base}/api/config", headers=headers, json={"tts_engine": "system", "stt_engine": "api"}, timeout=15)
        r.raise_for_status()
        light_cfg = r.json()["config"]
        assert light_cfg["tts_engine"] == "system" and light_cfg["stt_engine"] == "api", light_cfg
        health_light = httpx.get(f"{base}/health", timeout=10).json()
        print("lightweight health:", json.dumps(health_light["engine"], ensure_ascii=False))
        assert health_light["engine"].get("ready") is True, health_light["engine"]
        assert health_light["engine"].get("tts_mode") == "system" and health_light["engine"].get("asr_mode") == "api", health_light["engine"]
        assert "Windows" in health_light["engine"].get("tts_label", ""), health_light["engine"]

        t0 = time.time()
        r = httpx.post(f"{base}/api/tts", headers=headers, json={"text": "你好，这是 Windows 轻量系统语音测试。"}, timeout=30)
        r.raise_for_status()
        print(f"system TTS ({time.time() - t0:.2f}s): {len(r.content)} bytes, type={r.headers.get('content-type')}")
        assert r.content[:4] == b"RIFF" and len(r.content) > 10000, len(r.content)
        assert "audio/wav" in r.headers.get("content-type", ""), r.headers.get("content-type")

        r = httpx.post(f"{base}/api/asr", headers=headers, json={"wav_base64": base64.b64encode(wav_bytes).decode()}, timeout=30)
        r.raise_for_status()
        asr_api = r.json()
        print("API STT:", json.dumps(asr_api, ensure_ascii=False))
        assert asr_api.get("engine") == "api" and "API 语音识别测试" in asr_api.get("text", ""), asr_api

        # Draft previews: API TTS and system TTS do not require saving config.
        r = httpx.post(
            f"{base}/api/tts",
            headers=headers,
            json={"text": "API 语音草稿试听。", "draft": {"tts_engine": "api"}},
            timeout=20,
        )
        r.raise_for_status()
        assert r.content[:4] == b"RIFF" and "audio/wav" in r.headers.get("content-type", ""), r.headers.get("content-type")
        r = httpx.post(
            f"{base}/api/tts",
            headers=headers,
            json={"text": "系统语音草稿试听。", "draft": {"tts_engine": "system"}},
            timeout=30,
        )
        r.raise_for_status()
        assert r.content[:4] == b"RIFF" and len(r.content) > 10000, len(r.content)
        assert "audio/wav" in r.headers.get("content-type", ""), r.headers.get("content-type")
        print("lightweight mode OK: system TTS + API STT + draft previews")

        # Deleting the active persona falls back to default; memories clear cleanly.
        r = httpx.delete(f"{base}/api/personas/{frozen_persona_id}", headers=headers, timeout=10)
        r.raise_for_status()
        deleted_persona = r.json()
        assert deleted_persona["active_id"] == "builtin_default" and deleted_persona["config"]["persona_id"] == "builtin_default"
        assert len(deleted_persona["personas"]) == 5
        soul_after = soul_path.read_text(encoding="utf-8")
        assert "当前人设：冻结人设" not in soul_after
        r = httpx.delete(f"{base}/api/memory", headers=headers, timeout=10)
        r.raise_for_status()
        assert r.json()["deleted"] == 1 and r.json()["memories"] == []
        assert "用户喜欢黑色极简风格" not in memory_md_path.read_text(encoding="utf-8")
        print("persona deleted -> fallback builtin_default; memory cleared; mirrors updated")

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