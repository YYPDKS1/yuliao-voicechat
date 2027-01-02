import base64
import io
import json
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from config import ConfigStore
from engine import EngineError
from llm import DeepSeekClient
from server import create_app


def make_wav(seconds: float = 0.5, sr: int = 16000, value: int = 0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * int(seconds * sr))
    return buf.getvalue()


class FakeEngine:
    def __init__(self):
        self.started = False
        self.last_language = None
        self.last_synth = None
        self.anchors = {}

    def ensure_reference_voice(self, voice_id, wav_bytes, ref_text):
        if not wav_bytes or not str(ref_text or "").strip():
            raise EngineError("bad reference")
        self.anchors[voice_id] = {"wav": wav_bytes, "ref_text": ref_text}
        return voice_id

    def delete_reference_voice(self, anchor_id):
        self.anchors.pop(anchor_id, None)

    def start_loading(self):
        self.started = True

    def close(self):
        pass

    def status(self):
        return {"asr": "ready", "tts": "ready", "ready": True, "errors": {}}

    def transcribe(self, wav_bytes, language="auto"):
        sr = wav_bytes[24] | (wav_bytes[25] << 8)
        if sr not in (16000, 24000):
            raise EngineError("bad wav")
        self.last_language = language
        return "你好，世界"

    def prepare_chunks(self, text):
        return [p for p in text.replace("。", "。|").split("|") if p]

    def synthesize_chunk(self, text, voice_id, speed):
        return make_wav(0.2, 24000), 0.2

    def synthesize_wav(
        self,
        text,
        voice_id="",
        speed=1.0,
        instruction=None,
        custom_instruction=None,
        style=None,
        saved_voice_id=None,
        split_chars=None,
    ):
        self.last_synth = {
            "text": text,
            "voice_id": voice_id,
            "speed": speed,
            "instruction": instruction,
            "custom_instruction": custom_instruction,
            "style": style,
            "saved_voice_id": saved_voice_id,
            "split_chars": split_chars,
        }
        return make_wav(0.2, 24000)

    def stream_wav_chunks(
        self,
        text,
        voice_id="",
        speed=1.0,
        instruction=None,
        custom_instruction=None,
        cancel_event=None,
        style=None,
        saved_voice_id=None,
        split_chars=None,
    ):
        self.last_synth = {
            "text": text,
            "voice_id": voice_id,
            "speed": speed,
            "instruction": instruction,
            "custom_instruction": custom_instruction,
            "style": style,
            "saved_voice_id": saved_voice_id,
            "split_chars": split_chars,
        }
        for seq, _chunk in enumerate(self.prepare_chunks(text)):
            if cancel_event is not None and cancel_event.is_set():
                break
            yield seq, make_wav(0.2, 24000), 0.2


def make_app(tmp_path: Path, token: str = "secret", handler=None):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    transport = httpx.MockTransport(handler) if handler else None
    llm = DeepSeekClient(transport=transport)
    app = create_app(store, engine, llm, token=token)
    return app, store, engine


def sse_handler(request: httpx.Request) -> httpx.Response:
    sse = (
        'data: {"choices":[{"delta":{"content":"你好，"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"我是测试助手。"},"finish_reason":"stop"}]}\n\n'
        "data: [DONE]\n\n"
    )
    return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})


def test_health_and_auth(tmp_path: Path):
    app, store, engine = make_app(tmp_path)
    with TestClient(app) as client:
        assert engine.started is True
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["engine"]["ready"] is True
        assert r.status_code == 200 and "detail" not in r.json()

        r = client.get("/api/config")
        assert r.status_code == 401
        r = client.get("/api/config", headers={"X-App-Token": "secret"})
        assert r.status_code == 200
        body = r.json()
        assert body["config"]["model"] == "deepseek-flash"
        assert len(body["voices"]) == 12
        assert len(body["voice_styles"]) == 7
        assert {v["gender"] for v in body["voices"]} == {"女声", "男声"}
        assert all(v.get("tags") and v.get("preview") for v in body["voices"])
        assert len(body["model_presets"]) == 3
        assert "api_key" not in body["config"]


def test_config_endpoints(tmp_path: Path):
    app, store, _ = make_app(tmp_path)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        r = client.put("/api/config", headers=headers, json={"api_key": "sk-abcdefgh", "voice_id": "zm_011", "thinking": True})
        assert r.status_code == 200
        cfg = r.json()["config"]
        assert cfg["has_api_key"] is True and cfg["api_key_hint"].endswith("gh")
        assert cfg["voice_id"] == "zm_011" and cfg["thinking"] is True

        r = client.put("/api/config", headers=headers, json={"voice_id": "bad"})
        assert r.status_code == 400

        r = client.delete("/api/config/api-key", headers=headers)
        assert r.status_code == 200
        assert r.json()["config"]["has_api_key"] is False


def test_asr_and_tts_endpoints(tmp_path: Path):
    app, store, engine = make_app(tmp_path)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        wav = make_wav(0.5, 16000)
        r = client.post("/api/asr", headers=headers, json={"wav_base64": base64.b64encode(wav).decode()})
        assert r.status_code == 200
        assert r.json()["text"] == "你好，世界"
        assert engine.last_language == "auto"

        r = client.post("/api/asr", headers=headers, json={"wav_base64": "not-base64!!"})
        assert r.status_code == 400

        r = client.post("/api/tts", headers=headers, json={"text": "你好。世界。"})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/wav")
        assert r.content[:4] == b"RIFF"
        assert engine.last_synth["voice_id"] == "zf_008"
        assert engine.last_synth["instruction"] is None
        assert engine.last_synth["custom_instruction"] == ""
        assert engine.last_synth["style"] == ""

        # Delivery styles are layered onto the base preset and may be overridden per preview.
        r = client.put("/api/config", headers=headers, json={"voice_style": "gentle"})
        assert r.status_code == 200 and r.json()["config"]["voice_style"] == "gentle"
        r = client.post("/api/tts", headers=headers, json={"text": "试听。"})
        assert r.status_code == 200
        assert "知性" in engine.last_synth["instruction"] and "温柔耐心" in engine.last_synth["instruction"]
        assert "温柔耐心" in engine.last_synth["style"]
        assert "知性" not in engine.last_synth["style"]
        r = client.post("/api/tts", headers=headers, json={"text": "试听。", "style": "calm"})
        assert r.status_code == 200
        assert "沉稳笃定" in engine.last_synth["instruction"]
        assert "沉稳笃定" in engine.last_synth["style"]

        r = client.put(
            "/api/config",
            headers=headers,
            json={"voice_instruction": "一位成熟知性的御姐，声音低沉有磁性。", "voice_style": "natural"},
        )
        assert r.status_code == 200
        assert r.json()["config"]["voice_instruction"] == "一位成熟知性的御姐，声音低沉有磁性。"
        r = client.post("/api/tts", headers=headers, json={"text": "试听。", "voice_id": "zm_009"})
        assert r.status_code == 200
        assert engine.last_synth["voice_id"] == "zm_009"
        assert engine.last_synth["custom_instruction"].startswith("一位成熟知性的御姐")

        # Preview requests may override the instruction explicitly (e.g. a preset card preview).
        r = client.post(
            "/api/tts",
            headers=headers,
            json={"text": "试听。", "voice_id": "zm_009", "instruction": "清亮知性的年轻女性。"},
        )
        assert r.status_code == 200
        assert engine.last_synth["instruction"] == "清亮知性的年轻女性。"

        # ASR has no built-in sample-rate check on arbitrary bytes, but engine errors surface as 503.
        class BadEngine(FakeEngine):
            def transcribe(self, wav_bytes, language="auto"):
                raise EngineError("模型未就绪")

        app2 = create_app(ConfigStore(tmp_path / "b"), BadEngine(), DeepSeekClient(), token="secret")
        with TestClient(app2) as c2:
            r = c2.post("/api/asr", headers=headers, json={"wav_base64": base64.b64encode(wav).decode()})
            assert r.status_code == 503
            assert "模型未就绪" in r.json()["detail"]


def test_test_deepseek_endpoint(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "deepseek-v4-flash"})

    app, store, _ = make_app(tmp_path, handler=handler)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        r = client.post("/api/test/deepseek", headers=headers)
        assert r.status_code == 200
        assert r.json()["ok"] is False and r.json()["code"] == "no_api_key"
        client.put("/api/config", headers=headers, json={"api_key": "sk-test"})
        r = client.post("/api/test/deepseek", headers=headers)
        assert r.status_code == 200
        assert r.json()["ok"] is True

        seen = {}

        def handler2(request: httpx.Request) -> httpx.Response:
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"model": "deepseek-v4-pro"})

        app2, _, _ = make_app(tmp_path / "draft", handler=handler2)
        with TestClient(app2) as c2:
            r = c2.post(
                "/api/test/deepseek",
                headers=headers,
                json={"api_key": "sk-draft", "base_url": "https://api.deepseek.com/", "model": "deepseek-v4-pro", "thinking": False},
            )
            assert r.status_code == 200 and r.json()["ok"] is True
            assert seen["body"]["model"] == "deepseek-v4-pro"
            assert seen["body"]["thinking"] == {"type": "disabled"}


def test_ws_requires_token(tmp_path: Path):
    app, _, _ = make_app(tmp_path)
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect("/ws?token=wrong"):
                pass
        assert exc_info.value.code == 4401


def recv_chat_until_done(ws):
    events = []
    while True:
        ev = ws.receive_json()
        events.append(ev)
        if ev["type"] in ("chat_done", "chat_error", "chat_cancelled"):
            return events


def test_ws_chat_stream_and_tts(tmp_path: Path):
    app, store, engine = make_app(tmp_path, handler=sse_handler)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        client.put("/api/config", headers=headers, json={"api_key": "sk-test"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "r1", "messages": [{"role": "user", "content": "你好"}]})
            events = recv_chat_until_done(ws)
            assert events[0]["type"] == "chat_start"
            deltas = [e for e in events if e["type"] == "chat_delta"]
            assert [d["content"] for d in deltas] == ["你好，", "我是测试助手。"]
            assert events[-1]["type"] == "chat_done"
            assert events[-1]["content"] == "你好，我是测试助手。"
            assert "stats" in events[-1]

            ws.send_json({"type": "synthesize", "request_id": "t1", "text": "第一句。第二句。"})
            tts_events = [ws.receive_json() for _ in range(4)]
            assert [e["type"] for e in tts_events] == ["tts_start", "tts_chunk", "tts_chunk", "tts_done"]
            wav = base64.b64decode(tts_events[1]["wav"])
            assert wav[:4] == b"RIFF"
            assert tts_events[1]["seq"] == 0 and tts_events[2]["seq"] == 1
            assert tts_events[1]["duration_ms"] == 200

            ws.send_json({"type": "synthesize", "request_id": "t2", "text": "第三句。", "instruction": "自定义指令"})
            inst_events = [ws.receive_json() for _ in range(3)]
            assert [e["type"] for e in inst_events] == ["tts_start", "tts_chunk", "tts_done"]
            assert inst_events[1]["seq"] == 0 and inst_events[1]["duration_ms"] == 200
            assert engine.last_synth["instruction"] == "自定义指令"
            assert engine.last_synth["style"] == ""

            ws.send_json({"type": "synthesize", "request_id": "t3", "text": "第四句。", "style": "healing"})
            style_events = [ws.receive_json() for _ in range(3)]
            assert [e["type"] for e in style_events] == ["tts_start", "tts_chunk", "tts_done"]
            assert "治愈感" in engine.last_synth["instruction"]
            assert engine.last_synth["instruction"].startswith("一位清亮知性的年轻女性")
            assert "治愈感" in engine.last_synth["style"]
            assert "清亮" not in engine.last_synth["style"]

            ws.send_json({"type": "ping"})
            assert ws.receive_json()["type"] == "pong"


def test_ws_voice_call_prompt_addendum(tmp_path: Path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return sse_handler(request)

    app, store, _ = make_app(tmp_path, handler=handler)
    with TestClient(app) as client:
        client.put("/api/config", headers={"X-App-Token": "secret"}, json={"api_key": "sk-test"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json(
                {
                    "type": "chat",
                    "request_id": "vc1",
                    "voice_call": True,
                    "messages": [{"role": "user", "content": "你好"}],
                }
            )
            events = recv_chat_until_done(ws)
            assert events[-1]["type"] == "chat_done"
            system_msgs = [m for m in seen["body"]["messages"] if m.get("role") == "system"]
            assert system_msgs and "实时语音通话" in system_msgs[0]["content"]
            assert "25 个字" in system_msgs[0]["content"]

            ws.send_json({"type": "chat", "request_id": "txt1", "messages": [{"role": "user", "content": "你好"}]})
            events = recv_chat_until_done(ws)
            assert events[-1]["type"] == "chat_done"
            system_msgs = [m for m in seen["body"]["messages"] if m.get("role") == "system"]
            assert system_msgs and "实时语音通话" not in system_msgs[0]["content"]


def test_ws_chat_error_event(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    app, store, _ = make_app(tmp_path, handler=handler)
    with TestClient(app) as client:
        client.put("/api/config", headers={"X-App-Token": "secret"}, json={"api_key": "sk-bad"})
        with client.websocket_connect("/ws?token=secret") as ws:
            ws.send_json({"type": "chat", "request_id": "r2", "messages": [{"role": "user", "content": "你好"}]})
            e1 = ws.receive_json()
            e2 = ws.receive_json()
            assert e1["type"] == "chat_start"
            assert e2["type"] == "chat_error" and e2["code"] == "auth_error"


def test_config_exposes_api_provider_catalog(tmp_path: Path):
    app, store, _ = make_app(tmp_path)
    with TestClient(app) as client:
        body = client.get("/api/config", headers={"X-App-Token": "secret"}).json()
    assert body["config"]["provider"] == "deepseek"
    assert body["config"]["protocol"] == "openai"
    providers = body["api_providers"]
    ids = {p["id"] for p in providers}
    assert {"deepseek", "openai", "anthropic", "gemini", "openrouter", "siliconflow", "ollama", "custom"} <= ids
    anthropic = next(p for p in providers if p["id"] == "anthropic")
    assert anthropic["protocol"] == "anthropic" and anthropic["base_url"] == "https://api.anthropic.com"
    assert all("api_key" not in p for p in providers)


def test_models_endpoint_fetch_and_key_safety(tmp_path: Path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-v4-mini"}, {"id": "deepseek-flash"}]})
        return httpx.Response(404)

    app, store, _ = make_app(tmp_path, handler=handler)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        client.put("/api/config", headers=headers, json={"api_key": "sk-saved-key"})
        r = client.post(
            "/api/models",
            headers=headers,
            json={"provider": "deepseek", "protocol": "openai", "base_url": "https://api.deepseek.com", "model": "deepseek-flash"},
        )
        data = r.json()
        assert data["ok"] is True and data["source"] == "api"
        assert [m["id"] for m in data["models"]] == ["deepseek-flash", "deepseek-v4-mini"]
        assert str(requests[0].url) == "https://api.deepseek.com/models"
        assert requests[0].headers.get("authorization") == "Bearer sk-saved-key"

        # A draft pointing at another host must not receive the saved DeepSeek key.
        before = len(requests)
        r = client.post(
            "/api/models",
            headers=headers,
            json={"provider": "custom", "protocol": "openai", "base_url": "https://evil.example/v1", "model": "x"},
        )
        assert r.json()["ok"] is True  # custom endpoints may be keyless (local servers)
        assert len(requests) == before + 1
        assert str(requests[-1].url) == "https://evil.example/v1/models"
        assert "authorization" not in requests[-1].headers

        # A provider that requires a key fails locally instead of borrowing the saved one.
        before = len(requests)
        r = client.post(
            "/api/models",
            headers=headers,
            json={"provider": "groq", "protocol": "openai", "base_url": "https://evil.example/v1", "model": "llama3-70b"},
        )
        data = r.json()
        assert data["ok"] is False and data["code"] == "no_api_key" and data["source"] == "none"
        assert len(requests) == before

        # An explicitly typed draft key is used for the draft endpoint.
        r = client.post(
            "/api/models",
            headers=headers,
            json={
                "provider": "custom",
                "protocol": "openai",
                "base_url": "https://proxy.example/v1",
                "model": "x",
                "api_key": "sk-draft-key",
            },
        )
        assert r.json()["ok"] is True
        assert len(requests) == before + 1
        assert str(requests[-1].url) == "https://proxy.example/v1/models"
        assert requests[-1].headers.get("authorization") == "Bearer sk-draft-key"


def test_models_endpoint_falls_back_to_known_models(tmp_path: Path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "not found"}})

    app, store, _ = make_app(tmp_path, handler=handler)
    with TestClient(app) as client:
        r = client.post(
            "/api/models",
            headers={"X-App-Token": "secret"},
            json={
                "provider": "perplexity",
                "protocol": "openai",
                "base_url": "https://api.perplexity.ai",
                "model": "sonar",
                "api_key": "pplx-draft",
            },
        )
        data = r.json()
        assert data["ok"] is False and data["source"] == "fallback"
        assert [m["id"] for m in data["models"]] == ["sonar", "sonar-pro"]
        assert "常用模型" in data["message"]


def test_connection_endpoint_multi_protocol_and_saved_models(tmp_path: Path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET" and request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}]})
        body = json.loads(request.content)
        return httpx.Response(200, json={"model": body.get("model")})

    app, store, _ = make_app(tmp_path, handler=handler)
    headers = {"X-App-Token": "secret"}
    with TestClient(app) as client:
        r = client.post(
            "/api/test/connection",
            headers=headers,
            json={
                "provider": "openai",
                "protocol": "openai",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o",
                "api_key": "sk-openai-draft",
            },
        )
        assert r.json()["ok"] is True and r.json()["model"] == "gpt-4o"
        openai_req = seen[-1]
        assert str(openai_req.url) == "https://api.openai.com/v1/chat/completions"
        assert openai_req.headers.get("authorization") == "Bearer sk-openai-draft"
        openai_body = json.loads(openai_req.content)
        assert "thinking" not in openai_body

        r = client.post(
            "/api/test/connection",
            headers=headers,
            json={
                "provider": "anthropic",
                "protocol": "anthropic",
                "base_url": "https://api.anthropic.com",
                "model": "claude-sonnet-4-5",
                "api_key": "sk-ant-draft",
            },
        )
        assert r.json()["ok"] is True and r.json()["model"] == "claude-sonnet-4-5"
        ant_req = seen[-1]
        assert str(ant_req.url) == "https://api.anthropic.com/v1/messages"
        assert ant_req.headers.get("x-api-key") == "sk-ant-draft"
        assert ant_req.headers.get("anthropic-version") == "2023-06-01"
        assert "authorization" not in ant_req.headers

        # GET /api/models uses the saved provider/key for the saved endpoint.
        client.put(
            "/api/config",
            headers=headers,
            json={
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o",
                "api_key": "sk-saved-openai",
            },
        )
        r = client.get("/api/models", headers=headers)
        data = r.json()
        assert data["ok"] is True and [m["id"] for m in data["models"]] == ["gpt-4o", "gpt-4o-mini"]
        assert str(seen[-1].url) == "https://api.openai.com/v1/models"
        assert seen[-1].headers.get("authorization") == "Bearer sk-saved-openai"