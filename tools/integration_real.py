"""Manual end-to-end backend test with the real local speech models.

Usage: .venv\\Scripts\\python.exe tools\\integration_real.py
"""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
BACKEND_PORT = 17861
MOCK_PORT = 17999
TOKEN = "integration-token"


def wait_http(url: str, timeout: float = 90.0) -> dict:
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for {url}: {last_err}")


def wait_port(port: int, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"Port {port} did not open")


def http_json(method: str, url: str, payload: dict | None = None, headers: dict | None = None, timeout: float = 120):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        ctype = r.headers.get("content-type", "")
        if "json" in ctype:
            return r.status, json.loads(raw.decode("utf-8"))
        return r.status, raw


async def ws_checks(base_ws: str) -> None:
    async with websockets.connect(base_ws, max_size=32 * 1024 * 1024) as ws:
        t0 = time.perf_counter()
        await ws.send(
            json.dumps(
                {
                    "type": "chat",
                    "request_id": "chat-1",
                    "messages": [{"role": "user", "content": "你好，做个语音链路测试。"}],
                },
                ensure_ascii=False,
            )
        )
        content = ""
        reasoning = ""
        first_delta = None
        while True:
            ev = json.loads(await ws.recv())
            t = ev.get("type")
            if t == "chat_delta":
                if first_delta is None:
                    first_delta = time.perf_counter() - t0
                content += ev.get("content") or ""
                reasoning += ev.get("reasoning") or ""
            elif t == "chat_done":
                final = ev
                break
            elif t in ("chat_error", "error"):
                raise RuntimeError(f"chat failed: {ev}")
        print(
            f"[chat] first_delta={first_delta:.3f}s total={time.perf_counter()-t0:.3f}s "
            f"len={len(content)} reasoning_len={len(reasoning)}"
        )
        print("[chat] content:", content[:80], "...")
        assert content and final["content"] == content

        # Streamed TTS for the reply
        t1 = time.perf_counter()
        await ws.send(json.dumps({"type": "synthesize", "request_id": "tts-1", "text": content}, ensure_ascii=False))
        chunks = []
        first_chunk = None
        while True:
            ev = json.loads(await ws.recv())
            t = ev.get("type")
            if t == "tts_chunk":
                if first_chunk is None:
                    first_chunk = time.perf_counter() - t1
                wav = base64.b64decode(ev["wav"])
                assert wav[:4] == b"RIFF"
                chunks.append((ev["seq"], ev["text"], len(wav), ev["duration_ms"]))
            elif t == "tts_done":
                break
            elif t in ("tts_error", "error"):
                raise RuntimeError(f"tts failed: {ev}")
        print(
            f"[tts] chunks={len(chunks)} first_chunk={first_chunk:.3f}s total={time.perf_counter()-t1:.3f}s"
        )
        for c in chunks:
            print(f"   seq={c[0]} dur={c[3]/1000:.2f}s bytes={c[2]} text={c[1][:40]}")
        assert len(chunks) >= 2
        assert sum(c[3] for c in chunks) > 5000

        await ws.send(json.dumps({"type": "ping"}))
        pong = json.loads(await ws.recv())
        assert pong["type"] == "pong"

        # Cancellation sanity check
        await ws.send(json.dumps({"type": "chat", "request_id": "chat-2", "messages": [{"role": "user", "content": "你好"}]}))
        first = json.loads(await ws.recv())
        assert first["type"] == "chat_start"
        await ws.send(json.dumps({"type": "chat_cancel", "request_id": "chat-2"}))
        deadline = time.time() + 3
        while time.time() < deadline:
            ev = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
            if ev.get("type") == "chat_cancelled":
                print("[chat] cancel ok")
                break
        else:
            raise RuntimeError("no chat_cancelled received")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="voicechat_it_"))
    mock_log = open(tmp / "mock.log", "wb")
    backend_log = open(tmp / "backend.log", "wb")
    mock = subprocess.Popen(
        [str(PY), str(ROOT / "tools" / "mock_deepseek.py"), "--port", str(MOCK_PORT)],
        stdout=mock_log,
        stderr=subprocess.STDOUT,
    )
    backend = subprocess.Popen(
        [
            str(PY),
            str(ROOT / "backend" / "server.py"),
            "--port",
            str(BACKEND_PORT),
            "--token",
            TOKEN,
            "--data-dir",
            str(tmp / "data"),
            "--models-dir",
            str(ROOT / "backend" / "models"),
        ],
        stdout=backend_log,
        stderr=subprocess.STDOUT,
        env={**__import__("os").environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    try:
        wait_port(MOCK_PORT)
        print("[setup] mock DeepSeek up")
        t0 = time.perf_counter()
        health = wait_http(f"http://127.0.0.1:{BACKEND_PORT}/health", timeout=180)
        while not health.get("engine", {}).get("ready"):
            if health["engine"]["asr"] == "error" or health["engine"]["tts"] == "error":
                raise RuntimeError(f"engine error: {health}")
            time.sleep(0.3)
            health = wait_http(f"http://127.0.0.1:{BACKEND_PORT}/health", timeout=10)
        print(f"[setup] engine ready in {time.perf_counter()-t0:.2f}s: {health['engine']}")

        headers = {"X-App-Token": TOKEN}
        base = f"http://127.0.0.1:{BACKEND_PORT}"
        status, cfg = http_json(
            "PUT",
            base + "/api/config",
            {"api_key": "sk-local-test", "base_url": f"http://127.0.0.1:{MOCK_PORT}", "model": "deepseek-v4-flash", "thinking": False},
            headers,
        )
        print("[config] updated:", cfg["config"]["model"], "has_key:", cfg["config"]["has_api_key"])
        status, test = http_json("POST", base + "/api/test/deepseek", {}, headers)
        print("[config] deepseek test:", test)
        assert test["ok"] is True

        wav_path = ROOT / "backend" / "models" / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17" / "test_wavs" / "zh.wav"
        wav_b64 = base64.b64encode(wav_path.read_bytes()).decode("ascii")
        t0 = time.perf_counter()
        status, asr = http_json("POST", base + "/api/asr", {"wav_base64": wav_b64}, headers)
        print(f"[asr] {time.perf_counter()-t0:.2f}s -> {asr}")
        assert "开放时间" in asr["text"] and "9" in asr["text"]

        t0 = time.perf_counter()
        status, wav_bytes = http_json(
            "POST", base + "/api/tts", {"text": "你好，我是语聊。今天想聊点什么呢？", "voice_id": "zf_008", "speed": 1.0}, headers
        )
        print(f"[tts-http] {time.perf_counter()-t0:.2f}s bytes={len(wav_bytes)} riff={wav_bytes[:4]}")
        assert wav_bytes[:4] == b"RIFF"

        asyncio.run(ws_checks(f"ws://127.0.0.1:{BACKEND_PORT}/ws?token={TOKEN}"))
        print("[done] all real integration checks passed")
        return 0
    except Exception:
        print("[FAILED] logs are at", tmp)
        backend_log.flush()
        mock_log.flush()
        print("---- backend.log tail ----")
        print((tmp / "backend.log").read_text(encoding="utf-8", errors="replace")[-4000:])
        raise
    finally:
        for proc in (backend, mock):
            if proc.poll() is None:
                if __import__("os").name == "nt" and proc is backend:
                    subprocess.run(
                        ["taskkill", "/pid", str(proc.pid), "/T", "/F"],
                        capture_output=True,
                        timeout=8,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                proc.terminate()
        try:
            backend.wait(timeout=5)
        except Exception:
            backend.kill()
        try:
            mock.wait(timeout=5)
        except Exception:
            mock.kill()
        mock_log.close()
        backend_log.close()


if __name__ == "__main__":
    raise SystemExit(main())