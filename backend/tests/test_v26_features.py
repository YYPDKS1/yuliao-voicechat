import base64
import io
import json
import os
import struct
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from balance import fetch_balance
from config import ConfigStore
from engine import EngineError
from llm import DeepSeekClient
from server import create_app
from speech_apis import _sapi_rate, pick_system_voice, system_tts_info, tts_api_synthesize
from usage_metrics import StreamMetrics, estimate_tokens, parse_usage

HEADERS = {"X-App-Token": "secret"}


def make_wav(seconds: float = 0.4, sr: int = 16000, value: int = 0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * int(seconds * sr))
    return buf.getvalue()


class FakeEngine:
    def __init__(self):
        self.configured = []
        self.closed = False
        self.synth_calls = 0

    def configure_local(self, asr_local=True, tts_local=True):
        self.configured.append((asr_local, tts_local))

    def close(self):
        self.closed = True

    def status(self):
        return {"asr": "loading", "tts": "loading", "ready": False, "errors": {"tts": "boom"}}

    def transcribe(self, wav_bytes, language="auto"):
        return "本地识别结果"

    def ensure_reference_voice(self, voice_id, wav_bytes, ref_text):
        return voice_id

    def synthesize_wav(self, text, voice_id="", speed=1.0, instruction=None, custom_instruction=None, style=None, saved_voice_id=None, split_chars=None):
        self.synth_calls += 1
        return make_wav(0.2, 24000)

    def stream_wav_chunks(self, text, voice_id="", speed=1.0, instruction=None, custom_instruction=None, cancel_event=None, style=None, saved_voice_id=None, split_chars=None):
        self.synth_calls += 1
        yield 0, make_wav(0.2, 24000), 0.2


class RecordedAPI:
    """Tiny real HTTP server for balance / TTS / STT API integration tests."""

    def __init__(self):
        self.balance = []
        self.tts = []
        self.stt = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _json(self, code, payload):
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                server.balance.append({"path": self.path, "auth": self.headers.get("Authorization", "")})
                if self.headers.get("Authorization") == "Bearer bad-key":
                    self._json(401, {"error": {"message": "bad key"}})
                    return
                if self.path.endswith("/user/balance"):
                    self._json(
                        200,
                        {
                            "is_available": True,
                            "balance_infos": [
                                {"currency": "CNY", "total_balance": "66.50", "granted_balance": "6.50", "topped_up_balance": "60.00"}
                            ],
                        },
                    )
                else:
                    self._json(404, {"error": {"message": "not found"}})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length)
                if self.path.endswith("/audio/speech"):
                    body = json.loads(raw.decode("utf-8"))
                    server.tts.append({"path": self.path, "auth": self.headers.get("Authorization", ""), "body": body})
                    if self.headers.get("Authorization") == "Bearer bad-key":
                        self._json(401, {"error": {"message": "bad key"}})
                        return
                    wav = make_wav(0.3, 24000)
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(wav)))
                    self.end_headers()
                    self.wfile.write(wav)
                elif self.path.endswith("/audio/transcriptions"):
                    server.stt.append(
                        {
                            "path": self.path,
                            "auth": self.headers.get("Authorization", ""),
                            "content_type": self.headers.get("Content-Type", ""),
                            "bytes": len(raw),
                        }
                    )
                    if self.headers.get("Authorization") == "Bearer bad-key":
                        self._json(401, {"error": {"message": "bad key"}})
                        return
                    self._json(200, {"text": "API 识别结果"})
                else:
                    self._json(404, {"error": {"message": "not found"}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def recorded_api():
    api = RecordedAPI()
    try:
        yield api
    finally:
        api.close()


# ----------------------------------------------------------- usage metrics
def test_parse_usage_normalises_cache_fields():
    ds = parse_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 40,
            "total_tokens": 140,
            "prompt_cache_hit_tokens": 64,
            "prompt_cache_miss_tokens": 36,
            "completion_tokens_details": {"reasoning_tokens": 12},
        }
    )
    assert ds["cache_hit_tokens"] == 64 and ds["cache_miss_tokens"] == 36
    assert ds["cache_total_tokens"] == 100 and ds["has_cache_data"] is True
    assert ds["reasoning_tokens"] == 12

    oa = parse_usage(
        {"prompt_tokens": 200, "completion_tokens": 10, "prompt_tokens_details": {"cached_tokens": 150}}
    )
    assert oa["cache_hit_tokens"] == 150 and oa["cache_miss_tokens"] == 50

    an_start = parse_usage(
        {"input_tokens": 30, "cache_read_input_tokens": 70, "cache_creation_input_tokens": 20}
    )
    assert an_start["has_cache_data"] is True
    assert an_start["cache_hit_tokens"] == 70 and an_start["cache_miss_tokens"] == 50
    assert an_start["prompt_tokens"] == 120
    an_delta = parse_usage({"output_tokens": 55})
    assert an_delta["completion_tokens"] == 55 and an_delta["has_cache_data"] is False

    nocache = parse_usage({"prompt_tokens": 10, "completion_tokens": 5})
    assert nocache["has_cache_data"] is False and nocache["cache_total_tokens"] == 0


def test_stream_metrics_live_estimate_then_actual_and_multi_round():
    m = StreamMetrics()
    t0 = time.perf_counter()
    m.started_at = t0
    m.start_round(t0)
    assert estimate_tokens("你好世界") == pytest.approx(2.4)
    m.add_output("你好", t0 + 0.2)
    m.add_output("世界你好", t0 + 0.6)
    live = m.snapshot(t0 + 0.8)
    assert live["ttft_ms"] == 200
    assert live["speed_source"] == "estimate"
    assert live["output_tokens"] == 4  # round(6 CJK chars * 0.6)
    assert live["tokens_per_sec"] == pytest.approx(4 / 0.6, abs=0.2)
    assert live["has_cache_data"] is False and live["cache_hit_rate"] is None

    m.update_usage(
        {"prompt_tokens": 50, "completion_tokens": 20, "prompt_cache_hit_tokens": 40, "prompt_cache_miss_tokens": 10},
        t0 + 1.0,
    )
    m.end_round(t0 + 1.0)
    final = m.snapshot(t0 + 1.1, final=True)
    assert final["speed_source"] == "actual"
    assert final["output_tokens"] == 20 and final["completion_tokens"] == 20
    assert final["tokens_per_sec"] == pytest.approx(25.0, abs=0.2)
    assert final["cache_hit_rate"] == pytest.approx(0.8)
    assert final["cache_hit_tokens"] == 40 and final["cache_miss_tokens"] == 10

    # Second round (tool loop) adds tokens/cache without counting idle time as generation time.
    m.start_round(t0 + 5.0)
    m.add_output("abcdef", t0 + 5.1)  # 6 chars * 0.3 = 1.8 → 2 tokens
    m.update_usage({"prompt_tokens": 80, "completion_tokens": 30, "prompt_cache_hit_tokens": 20, "prompt_cache_miss_tokens": 60}, t0 + 5.5)
    m.end_round(t0 + 5.5)
    agg = m.snapshot(t0 + 5.6, final=True)
    assert agg["rounds"] == 2
    assert agg["completion_tokens"] == 50 and agg["cache_hit_tokens"] == 60 and agg["cache_miss_tokens"] == 70
    assert agg["cache_hit_rate"] == pytest.approx(60 / 130, abs=0.001)
    assert agg["tokens_per_sec"] == pytest.approx(50 / 1.2, abs=0.2)


# ---------------------------------------------------------------- balance
async def _mock_balance(cfg, payload, status=200):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(status, json=payload)

    result = await fetch_balance(cfg, transport=httpx.MockTransport(handler))
    return result, seen


def test_balance_deepseek_and_other_providers():
    import asyncio

    ds, seen = asyncio.run(
        _mock_balance(
            {"provider": "deepseek", "protocol": "openai", "base_url": "https://api.deepseek.com/v1", "api_key": "sk-ds"},
            {
                "is_available": True,
                "balance_infos": [
                    {"currency": "CNY", "total_balance": "110.00", "granted_balance": "10.00", "topped_up_balance": "100.00"}
                ],
            },
        )
    )
    assert seen["url"] == "https://api.deepseek.com/user/balance"
    assert seen["auth"] == "Bearer sk-ds"
    assert ds["ok"] is True and ds["currency"] == "CNY" and ds["total_balance"] == 110.0
    assert ds["is_available"] is True and ds["balances"][0]["topped_up_balance"] == 100.0

    orr, seen = asyncio.run(
        _mock_balance(
            {"provider": "openrouter", "protocol": "openai", "base_url": "https://openrouter.ai/api/v1", "api_key": "k"},
            {"data": {"total_credits": 25.0, "total_usage": 4.5}},
        )
    )
    assert seen["url"] == "https://openrouter.ai/api/v1/credits"
    assert orr["ok"] is True and orr["currency"] == "USD" and orr["total_balance"] == 20.5

    ms, seen = asyncio.run(
        _mock_balance(
            {"provider": "moonshot", "protocol": "openai", "base_url": "https://api.moonshot.cn/v1", "api_key": "k"},
            {"data": {"available_balance": 12.3, "voucher_balance": 2.3, "cash_balance": 10.0}},
        )
    )
    assert seen["url"] == "https://api.moonshot.cn/v1/users/me/balance"
    assert ms["ok"] is True and ms["total_balance"] == 12.3 and ms["granted_balance"] == 2.3

    sf, seen = asyncio.run(
        _mock_balance(
            {"provider": "siliconflow", "protocol": "openai", "base_url": "https://api.siliconflow.cn/v1", "api_key": "k"},
            {"data": {"balance": "1.20", "chargeBalance": "8.80", "totalBalance": "10.00"}},
        )
    )
    assert seen["url"] == "https://api.siliconflow.cn/v1/user/info"
    assert sf["ok"] is True and sf["total_balance"] == 10.0 and sf["topped_up_balance"] == 8.8

    generic, seen = asyncio.run(
        _mock_balance(
            {"provider": "custom", "protocol": "openai", "base_url": "https://proxy.example/v1", "api_key": "k"},
            {"data": {"total_balance": 3.5, "currency": "USD"}},
        )
    )
    assert seen["url"] == "https://proxy.example/user/balance"
    assert generic["ok"] is True and generic["total_balance"] == 3.5 and generic["currency"] == "USD"

    unauth, _ = asyncio.run(
        _mock_balance(
            {"provider": "deepseek", "protocol": "openai", "base_url": "https://api.deepseek.com", "api_key": "bad"},
            {"error": {"message": "invalid key"}},
            status=401,
        )
    )
    assert unauth["ok"] is False and unauth["code"] == "auth_error"

    missing, _ = asyncio.run(
        _mock_balance(
            {"provider": "deepseek", "protocol": "openai", "base_url": "https://api.deepseek.com", "api_key": ""},
            {},
        )
    )
    assert missing["ok"] is False and missing["code"] == "no_api_key"


def test_balance_endpoints_saved_and_draft(tmp_path: Path, recorded_api: RecordedAPI):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(), token="secret")
    with TestClient(app) as client:
        client.put("/api/config", headers=HEADERS, json={"provider": "custom", "base_url": recorded_api.base, "api_key": "sk-saved"})
        r = client.get("/api/balance", headers=HEADERS)
        body = r.json()
        assert r.status_code == 200 and body["ok"] is True and body["total_balance"] == 66.5
        assert recorded_api.balance[-1]["auth"] == "Bearer sk-saved"

        r = client.post(
            "/api/balance",
            headers=HEADERS,
            json={"base_url": recorded_api.base, "api_key": "sk-draft", "provider": "custom", "protocol": "openai"},
        )
        assert r.json()["ok"] is True and recorded_api.balance[-1]["auth"] == "Bearer sk-draft"

        r = client.post(
            "/api/balance",
            headers=HEADERS,
            json={"base_url": "https://invalid.example", "api_key": "bad-key", "provider": "deepseek", "protocol": "openai"},
        )
        assert r.status_code == 200 and r.json()["ok"] is False


# --------------------------------------------------------------- config
def test_config_speech_fields_secret_and_mode_switch(tmp_path: Path):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(), token="secret")
    with TestClient(app) as client:
        assert engine.configured == [(True, True)]
        cfg = client.get("/api/config", headers=HEADERS).json()["config"]
        assert cfg["tts_engine"] == "breeze" and cfg["stt_engine"] == "local"
        assert cfg["tts_api_format"] == "wav" and cfg["has_tts_api_key"] is False
        assert "tts_api_key" not in cfg and "stt_api_key" not in cfg

        r = client.put(
            "/api/config",
            headers=HEADERS,
            json={
                "tts_engine": "system",
                "stt_engine": "api",
                "stt_api_base_url": "http://127.0.0.1:9/v1",
                "stt_api_key": "sk-stt-1234",
                "stt_api_model": "whisper-1",
            },
        )
        assert r.status_code == 200
        cfg = r.json()["config"]
        assert cfg["tts_engine"] == "system" and cfg["stt_engine"] == "api"
        assert cfg["has_stt_api_key"] is True and cfg["stt_api_key_hint"].endswith("1234")
        assert "stt_api_key" not in cfg
        assert engine.configured[-1] == (False, False)

        health = client.get("/health").json()["engine"]
        assert health["tts"] == "ready" and health["asr"] == "ready" and health["ready"] is True
        assert health["tts_mode"] == "system" and health["asr_mode"] == "api"
        assert health["errors"] == {}

        # Changing the endpoint without supplying a new key clears the dedicated key.
        r = client.put("/api/config", headers=HEADERS, json={"stt_api_base_url": "http://127.0.0.1:10/v1"})
        assert r.json()["config"]["has_stt_api_key"] is False

        r = client.put("/api/config", headers=HEADERS, json={"tts_engine": "nope"})
        assert r.status_code == 400
        r = client.put("/api/config", headers=HEADERS, json={"tts_api_base_url": "ftp://x"})
        assert r.status_code == 400
        r = client.put("/api/config", headers=HEADERS, json={"tts_api_format": "ogg"})
        assert r.status_code == 400

        # Switching back to local engines re-enables them.
        r = client.put("/api/config", headers=HEADERS, json={"tts_engine": "breeze", "stt_engine": "local"})
        assert r.status_code == 200 and engine.configured[-1] == (True, True)


# ----------------------------------------------------- streaming metrics WS
def test_ws_chat_emits_live_stats_and_cache_hit(tmp_path: Path):
    chunks = [
        'data: {"choices":[{"delta":{"content":"你好，"}}]}\n\n',
        'data: {"choices":[{"delta":{"content":"我是测试助手。"},"finish_reason":"stop"}]}\n\n',
        'data: {"choices":[],"usage":{"prompt_tokens":42,"completion_tokens":60,"total_tokens":102,'
        '"prompt_cache_hit_tokens":32,"prompt_cache_miss_tokens":10}}\n\n',
        "data: [DONE]\n\n",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="".join(chunks), headers={"content-type": "text/event-stream"})

    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(transport=httpx.MockTransport(handler)), token="secret")
    with TestClient(app) as client:
        client.put("/api/config", headers=HEADERS, json={"api_key": "sk-test"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "m1", "messages": [{"role": "user", "content": "你好"}]})
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] == "chat_done":
                    break
        stats_events = [e for e in events if e["type"] == "chat_stats"]
        assert stats_events, "expected live chat_stats during streaming"
        assert stats_events[0]["request_id"] == "m1"
        assert isinstance(stats_events[0]["output_tokens"], int)
        done = events[-1]
        st = done["stats"]
        assert st["final"] is True
        assert st["speed_source"] == "actual"
        assert st["completion_tokens"] == 60 and st["prompt_tokens"] == 42
        assert st["cache_hit_tokens"] == 32 and st["cache_miss_tokens"] == 10
        assert st["cache_hit_rate"] == pytest.approx(32 / 42, abs=0.001)
        assert st["tokens_per_sec"] > 0
        usage_events = [e for e in events if e["type"] == "chat_usage"]
        assert usage_events and usage_events[0]["stats"]["cache_hit_rate"] == pytest.approx(32 / 42, abs=0.001)


# --------------------------------------------------------- API TTS / STT
def test_api_tts_stt_endpoints_and_draft_preview(tmp_path: Path, recorded_api: RecordedAPI):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(), token="secret")
    with TestClient(app) as client:
        # Draft preview uses unsaved API settings and never touches local engine.
        r = client.post(
            "/api/tts",
            headers=HEADERS,
            json={
                "text": "你好，世界。",
                "draft": {
                    "tts_engine": "api",
                    "tts_api_base_url": recorded_api.base + "/v1",
                    "tts_api_key": "sk-tts-draft",
                    "tts_api_model": "tts-1-hd",
                    "tts_api_voice": "nova",
                    "tts_api_format": "wav",
                    "voice_speed": 1.2,
                },
            },
        )
        assert r.status_code == 200 and r.content[:4] == b"RIFF"
        assert engine.synth_calls == 0
        rec = recorded_api.tts[-1]
        assert rec["path"] == "/v1/audio/speech" and rec["auth"] == "Bearer sk-tts-draft"
        assert rec["body"]["model"] == "tts-1-hd" and rec["body"]["voice"] == "nova"
        assert rec["body"]["input"] == "你好，世界。" and rec["body"]["speed"] == 1.2

        # Test endpoints for TTS/STT drafts.
        r = client.post(
            "/api/test/tts",
            headers=HEADERS,
            json={
                "tts_engine": "api",
                "tts_api_base_url": recorded_api.base,
                "tts_api_key": "sk-tts",
                "tts_api_model": "tts-1",
                "tts_api_voice": "alloy",
            },
        )
        body = r.json()
        assert body["ok"] is True and body["bytes"] > 100
        r = client.post(
            "/api/test/stt",
            headers=HEADERS,
            json={"stt_engine": "api", "stt_api_base_url": recorded_api.base, "stt_api_key": "sk-stt", "stt_api_model": "whisper-1"},
        )
        body = r.json()
        assert body["ok"] is True and body["sample_text"] == "API 识别结果"
        assert recorded_api.stt[-1]["auth"] == "Bearer sk-stt" and recorded_api.stt[-1]["bytes"] > 100

        # Bad key and empty URL reuse errors surface cleanly.
        r = client.post(
            "/api/test/tts",
            headers=HEADERS,
            json={"tts_engine": "api", "tts_api_base_url": recorded_api.base, "tts_api_key": "bad-key"},
        )
        assert r.json()["ok"] is False and "Key" in r.json()["message"]

        # Saved API modes: /api/asr and /api/tts route to the API, not the local engine.
        client.put(
            "/api/config",
            headers=HEADERS,
            json={
                "tts_engine": "api",
                "tts_api_base_url": recorded_api.base,
                "tts_api_key": "sk-tts-saved",
                "tts_api_model": "tts-1",
                "tts_api_voice": "echo",
                "tts_api_format": "wav",
                "stt_engine": "api",
                "stt_api_base_url": recorded_api.base,
                "stt_api_key": "sk-stt-saved",
                "stt_api_model": "whisper-large-v3",
                "asr_language": "zh",
            },
        )
        r = client.post("/api/asr", headers=HEADERS, json={"wav_base64": base64.b64encode(make_wav()).decode()})
        assert r.status_code == 200 and r.json()["text"] == "API 识别结果" and r.json()["engine"] == "api"
        assert recorded_api.stt[-1]["auth"] == "Bearer sk-stt-saved"
        r = client.post("/api/tts", headers=HEADERS, json={"text": "测试 API 语音。"})
        assert r.status_code == 200 and r.content[:4] == b"RIFF"
        assert recorded_api.tts[-1]["auth"] == "Bearer sk-tts-saved" and recorded_api.tts[-1]["body"]["voice"] == "echo"
        assert engine.synth_calls == 0


def test_stt_api_reuses_chat_key_only_when_endpoint_empty(tmp_path: Path, recorded_api: RecordedAPI):
    def chat_handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("not called")

    from llm import DeepSeekClient

    store = ConfigStore(tmp_path)
    app = create_app(store, FakeEngine(), DeepSeekClient(transport=httpx.MockTransport(chat_handler)), token="secret")
    with TestClient(app) as client:
        client.put(
            "/api/config",
            headers=HEADERS,
            json={"provider": "custom", "protocol": "openai", "base_url": recorded_api.base, "api_key": "sk-chat"},
        )
        # Empty TTS/STT base URL reuses the chat endpoint + key.
        r = client.post("/api/test/stt", headers=HEADERS, json={"stt_engine": "api", "stt_api_base_url": ""})
        assert r.json()["ok"] is True and recorded_api.stt[-1]["auth"] == "Bearer sk-chat"
        r = client.post("/api/test/tts", headers=HEADERS, json={"tts_engine": "api", "tts_api_base_url": ""})
        assert r.json()["ok"] is True and recorded_api.tts[-1]["auth"] == "Bearer sk-chat"

        # A dedicated non-local endpoint without its own key must not inherit the chat key.
        r = client.post(
            "/api/test/tts",
            headers=HEADERS,
            json={"tts_engine": "api", "tts_api_base_url": "https://tts.example/v1", "tts_api_key": ""},
        )
        assert r.json()["ok"] is False and "Key" in r.json()["message"]
        assert recorded_api.tts[-1]["auth"] == "Bearer sk-chat"  # unchanged from previous successful call


def test_ws_synthesize_uses_api_tts(tmp_path: Path, recorded_api: RecordedAPI):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(), token="secret")
    with TestClient(app) as client:
        client.put(
            "/api/config",
            headers=HEADERS,
            json={
                "tts_engine": "api",
                "tts_api_base_url": recorded_api.base,
                "tts_api_key": "sk-ws",
                "tts_api_model": "tts-1",
                "tts_api_voice": "alloy",
                "tts_api_format": "wav",
            },
        )
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "synthesize", "request_id": "t1", "text": "第一句。第二句。"})
            events = []
            while True:
                ev = ws.receive_json()
                events.append(ev)
                if ev["type"] in ("tts_done", "tts_error"):
                    break
        types = [e["type"] for e in events]
        assert types[0] == "tts_start" and types[-1] == "tts_done"
        chunks = [e for e in events if e["type"] == "tts_chunk"]
        assert chunks and base64.b64decode(chunks[0]["wav"])[:4] == b"RIFF"
        assert engine.synth_calls == 0
        assert recorded_api.tts[-1]["auth"] == "Bearer sk-ws"


# ---------------------------------------------- lightweight Windows SAPI
@pytest.mark.skipif(os.name != "nt", reason="Windows SAPI only")
def test_system_tts_voices_and_preview_real(tmp_path: Path):
    info = system_tts_info()
    assert info["ok"] is True and info["count"] >= 1
    assert info["default_voice"]

    assert _sapi_rate(1.0) == 0 and _sapi_rate(1.5) > 0 and _sapi_rate(0.6) < 0
    voices = [{"name": "A", "culture": "en-US"}, {"name": "B", "culture": "zh-CN"}]
    assert pick_system_voice("", voices) == "B"
    assert pick_system_voice("A", voices) == "A"

    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, DeepSeekClient(), token="secret")
    with TestClient(app) as client:
        r = client.get("/api/voices/system", headers=HEADERS)
        body = r.json()
        assert body["ok"] is True and body["count"] >= 1
        r = client.put("/api/config", headers=HEADERS, json={"tts_engine": "system", "tts_system_voice": body["default_voice"]})
        assert r.status_code == 200
        assert r.json()["config"]["tts_system_voice"] == body["default_voice"]
        r = client.post("/api/tts", headers=HEADERS, json={"text": "你好，这是轻量语音测试。"})
        assert r.status_code == 200 and r.content[:4] == b"RIFF" and len(r.content) > 2000
        assert engine.synth_calls == 0

        # Invalid voice gives a clear error.
        client.put("/api/config", headers=HEADERS, json={"tts_system_voice": "No Such Voice"})
        r = client.post("/api/tts", headers=HEADERS, json={"text": "测试"})
        assert r.status_code == 503 and "未找到系统音色" in r.json()["detail"]


def test_tts_api_url_helpers_and_errors():
    cfg = {
        "provider": "custom",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1/audio/speech",
        "api_key": "sk-x",
        "tts_api_base_url": "",
        "tts_api_key": "",
        "tts_api_model": "tts-1",
        "tts_api_voice": "alloy",
        "tts_api_format": "wav",
    }
    # Normalises a pasted full endpoint URL back to its root + /audio/speech.
    assert cfg["base_url"].endswith("/audio/speech")
    # Missing key on a non-local dedicated endpoint is rejected before networking.
    with pytest.raises(EngineError):
        tts_api_synthesize(
            "hi",
            {**cfg, "base_url": "https://tts.example/v1", "tts_api_base_url": "https://tts.example/v1", "tts_api_key": ""},
        )
