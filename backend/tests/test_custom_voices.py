import base64
import io
import math
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import ConfigStore, resolve_tts_parts
from custom_voices import CustomVoiceError, CustomVoiceStore, MAX_CUSTOM_VOICES
from engine import EngineError
from server import create_app
from test_server import FakeEngine


def tone_wav(seconds: float = 3.0, sr: int = 16000, freq: float = 220.0, amp: int = 9000) -> bytes:
    buf = io.BytesIO()
    frames = int(seconds * sr)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        samples = [int(amp * math.sin(2 * math.pi * freq * i / sr)) for i in range(frames)]
        wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return buf.getvalue()


def silent_wav(seconds: float = 3.0, sr: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x00\x00" * int(seconds * sr))
    return buf.getvalue()


def make_client(tmp_path: Path):
    store = ConfigStore(tmp_path)
    engine = FakeEngine()
    app = create_app(store, engine, token="secret")
    return TestClient(app), store, engine


def test_custom_store_persists_and_normalizes(tmp_path: Path):
    engine = FakeEngine()
    store = CustomVoiceStore(tmp_path)
    voice = store.add("我的御姐音", tone_wav(3.0, 22050), ref_text="", engine=engine)
    assert voice["id"].startswith("custom_") and len(voice["id"]) == 17
    assert voice["name"] == "我的御姐音"
    assert voice["is_custom"] is True
    assert voice["ref_text"] == "你好，世界"
    assert 2.9 <= voice["duration"] <= 3.1
    assert "本地参考克隆" in voice["desc"]
    audio = store.read_audio(voice["id"])
    with wave.open(io.BytesIO(audio), "rb") as wf:
        assert wf.getframerate() == 24000
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getnframes() == int(3.0 * 24000)
    anchored = engine.anchors[voice["id"]]
    assert anchored["ref_text"] == "你好，世界"
    assert anchored["wav"] == audio

    # Reloading from disk keeps the named voice, metadata and reference clip.
    reloaded = CustomVoiceStore(tmp_path)
    items = reloaded.list()
    assert [v["id"] for v in items] == [voice["id"]]
    assert items[0]["name"] == "我的御姐音"
    assert items[0]["ref_text"] == "你好，世界"
    assert reloaded.read_audio(voice["id"]) == audio


def test_custom_store_uses_explicit_ref_text(tmp_path: Path):
    engine = FakeEngine()
    store = CustomVoiceStore(tmp_path)
    voice = store.add("旁白", tone_wav(2.5), ref_text="这是参考音频里说的话。", desc="电台旁白", engine=engine)
    assert voice["ref_text"] == "这是参考音频里说的话。"
    assert voice["desc"] == "电台旁白"
    assert engine.anchors[voice["id"]]["ref_text"] == "这是参考音频里说的话。"


def test_custom_store_validation_errors(tmp_path: Path):
    engine = FakeEngine()
    store = CustomVoiceStore(tmp_path)
    wav = tone_wav(3.0)
    with pytest.raises(CustomVoiceError, match="名称"):
        store.add("  ", wav, engine=engine)
    with pytest.raises(CustomVoiceError, match="24"):
        store.add("名" * 25, wav, engine=engine)
    with pytest.raises(CustomVoiceError, match="太短"):
        store.add("太短", tone_wav(1.0), engine=engine)
    with pytest.raises(CustomVoiceError, match="太长"):
        store.add("太长", tone_wav(61.0, sr=8000), engine=engine)
    with pytest.raises(CustomVoiceError, match="几乎没有声音"):
        store.add("静音", silent_wav(3.0), engine=engine)
    with pytest.raises(CustomVoiceError, match="WAV"):
        store.add("坏文件", b"ID3not-a-wav", engine=engine)
    first = store.add("重名", wav, engine=engine)
    with pytest.raises(CustomVoiceError, match="同名"):
        store.add("重名", wav, engine=engine)
    assert store.ids() == [first["id"]]


def test_custom_store_limit_and_delete(tmp_path: Path):
    engine = FakeEngine()
    store = CustomVoiceStore(tmp_path)
    wav = tone_wav(2.2)
    created = [store.add(f"音色{i}", wav, ref_text="测试文本", engine=engine) for i in range(3)]
    removed = store.remove(created[1]["id"], engine=engine)
    assert removed["id"] == created[1]["id"]
    assert created[1]["id"] not in store.ids()
    assert created[1]["id"] not in engine.anchors
    assert not (tmp_path / "voices" / "audio" / f"{created[1]['id']}.wav").exists()
    assert len(store.list()) == 2
    with pytest.raises(CustomVoiceError, match="找不到"):
        store.remove(created[1]["id"], engine=engine)

    # The cap is enforced before ASR / anchor work.
    store2 = CustomVoiceStore(tmp_path / "limit")
    for i in range(MAX_CUSTOM_VOICES):
        store2._voices.append({
            "id": f"custom_{i:010x}",
            "name": f"占位{i}",
            "ref_text": "占位",
            "audio_file": f"custom_{i:010x}.wav",
        })
    with pytest.raises(CustomVoiceError, match="最多"):
        store2.add("超额", wav, engine=engine)


def test_custom_voice_api_lifecycle(tmp_path: Path):
    client, store, engine = make_client(tmp_path)
    headers = {"x-app-token": "secret"}

    cfg0 = client.get("/api/config", headers=headers).json()
    assert cfg0["version"] == "2.10.0"
    assert cfg0["custom_voices"] == []
    assert client.get("/api/voices/custom", headers=headers).json()["voices"] == []

    raw = tone_wav(3.2, sr=16000)
    resp = client.post(
        "/api/voices/custom",
        headers=headers,
        json={
            "name": "我的专属音色",
            "wav_base64": base64.b64encode(raw).decode("ascii"),
            "ref_text": "",
            "desc": "",
            "source_filename": "demo.wav",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    voice = body["voice"]
    vid = voice["id"]
    assert body["ok"] is True and voice["name"] == "我的专属音色"
    assert voice["ref_text"] == "你好，世界"
    assert [v["id"] for v in body["voices"]] == [vid]
    assert vid in engine.anchors

    # The new id appears in config and can be selected and persisted.
    cfg = client.get("/api/config", headers=headers).json()
    assert [v["id"] for v in cfg["custom_voices"]] == [vid]
    put = client.put("/api/config", headers=headers, json={"voice_id": vid, "voice_style": "natural"})
    assert put.status_code == 200, put.text
    assert put.json()["config"]["voice_id"] == vid
    assert ConfigStore(tmp_path, custom_voice_ids=[vid]).get()["voice_id"] == vid

    # TTS with no explicit voice uses the saved custom voice anchor (pure clone + style).
    tts = client.post("/api/tts", headers=headers, json={"text": "你好呀。", "voice_id": vid})
    assert tts.status_code == 200, tts.text
    last = engine.last_synth
    assert last["voice_id"] == vid
    assert last["saved_voice_id"] == vid
    assert last["instruction"] is None
    assert last["custom_instruction"] == ""
    assert last["style"] == resolve_tts_parts("zf_008", None, None, "natural")[1]

    # Deleting the active custom voice falls back to the default preset and cleans up.
    delete = client.delete(f"/api/voices/custom/{vid}", headers=headers)
    assert delete.status_code == 200, delete.text
    db = delete.json()
    assert db["deleted"] == vid and db["voices"] == []
    assert db["config"]["voice_id"] == "zf_008"
    assert store.get()["voice_id"] == "zf_008"
    assert vid not in engine.anchors
    assert not (tmp_path / "voices" / "audio" / f"{vid}.wav").exists()
    assert client.get("/api/config", headers=headers).json()["custom_voices"] == []
    bad = client.put("/api/config", headers=headers, json={"voice_id": vid})
    assert bad.status_code == 400
    assert client.delete(f"/api/voices/custom/{vid}", headers=headers).status_code == 404
    assert client.post("/api/voices/custom", headers=headers, json={"name": "无音频", "wav_base64": ""}).status_code == 400


def test_custom_voice_api_errors(tmp_path: Path):
    client, _, _ = make_client(tmp_path)
    headers = {"x-app-token": "secret"}
    b64 = base64.b64encode(tone_wav(1.0)).decode("ascii")
    short = client.post("/api/voices/custom", headers=headers, json={"name": "短", "wav_base64": b64})
    assert short.status_code == 400 and "太短" in short.json()["detail"]
    bad_b64 = client.post("/api/voices/custom", headers=headers, json={"name": "坏", "wav_base64": "@@@"})
    assert bad_b64.status_code == 400 and "编码" in bad_b64.json()["detail"]
    long_b64 = "A" * 24_000_001
    too_big = client.post("/api/voices/custom", headers=headers, json={"name": "大", "wav_base64": long_b64})
    assert too_big.status_code == 413
    # Token guard protects custom voice endpoints too.
    assert client.get("/api/voices/custom").status_code == 401


def test_custom_voice_ws_stream_uses_saved_anchor(tmp_path: Path):
    client, store, engine = make_client(tmp_path)
    headers = {"x-app-token": "secret"}
    resp = client.post(
        "/api/voices/custom",
        headers=headers,
        json={"name": "通话音色", "wav_base64": base64.b64encode(tone_wav(2.6)).decode("ascii")},
    )
    vid = resp.json()["voice"]["id"]
    client.put("/api/config", headers=headers, json={"voice_id": vid, "voice_style": "gentle", "voice_instruction": "不应生效的描述"})
    with client.websocket_connect("/ws?token=secret") as ws:
        ws.send_json({"type": "synthesize", "request_id": "c1", "text": "第一句。第二句。"})
        events = [ws.receive_json() for _ in range(4)]
    assert [e["type"] for e in events] == ["tts_start", "tts_chunk", "tts_chunk", "tts_done"]
    last = engine.last_synth
    assert last["voice_id"] == vid
    assert last["saved_voice_id"] == vid
    assert last["instruction"] is None
    assert last["custom_instruction"] == ""
    assert last["style"] == resolve_tts_parts("zf_008", None, None, "gentle")[1]


def test_custom_voice_missing_audio_reports_clear_error(tmp_path: Path):
    client, store, engine = make_client(tmp_path)
    headers = {"x-app-token": "secret"}
    resp = client.post(
        "/api/voices/custom",
        headers=headers,
        json={"name": "临时", "wav_base64": base64.b64encode(tone_wav(2.5)).decode("ascii")},
    )
    vid = resp.json()["voice"]["id"]
    (tmp_path / "voices" / "audio" / f"{vid}.wav").unlink()
    tts = client.post("/api/tts", headers=headers, json={"text": "测试", "voice_id": vid})
    assert tts.status_code == 400
    assert "参考音频" in tts.json()["detail"]
    assert engine.last_synth is None