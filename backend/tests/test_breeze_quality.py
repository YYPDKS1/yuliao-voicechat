"""Breeze TTS 2 quality tiers (Q8_0 / F16) and adjustable split length."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import ConfigError, ConfigStore
from engine import (
    BREEZE_F16_MODEL_NAME,
    BREEZE_MODEL_NAME,
    EngineError,
    SpeechEngine,
    normalize_tts_split_chars,
)
from llm import DeepSeekClient
from local_models import BREEZE_F16_FILE, LocalModelManager, ModelDownloadError
from server import create_app
from test_lite_models import _ModelServer, _sha

HEADERS = {"X-App-Token": "secret"}


def test_config_accepts_and_clamps_tts_quality_and_input_chars(tmp_path: Path):
    store = ConfigStore(tmp_path / "data")
    assert store.get()["tts_input_chars"] == 300
    assert store.get()["tts_model_quality"] == "q8_0"

    store.update({"tts_input_chars": 480, "tts_model_quality": "f16"})
    cfg = store.get()
    assert cfg["tts_input_chars"] == 480 and cfg["tts_model_quality"] == "f16"

    store.update({"tts_input_chars": 10})
    assert store.get()["tts_input_chars"] == 80
    store.update({"tts_input_chars": 9999})
    assert store.get()["tts_input_chars"] == 600
    store.update({"tts_input_chars": 333.6})
    assert store.get()["tts_input_chars"] == 334

    with pytest.raises(ConfigError, match="q8_0 或 f16"):
        store.update({"tts_model_quality": "q4_k"})
    with pytest.raises(ConfigError, match="单次朗读长度"):
        store.update({"tts_input_chars": "abc"})


def test_normalize_split_chars_clamps_and_falls_back():
    assert normalize_tts_split_chars(None) == 300
    assert normalize_tts_split_chars("") == 300
    assert normalize_tts_split_chars("bad") == 300
    assert normalize_tts_split_chars(480) == 480
    assert normalize_tts_split_chars(1) == 80
    assert normalize_tts_split_chars(5000) == 600


def test_detect_nvidia_vram_mb_parses_and_handles_missing(monkeypatch):
    import engine as engine_mod

    monkeypatch.setattr(engine_mod.subprocess, "check_output", lambda *a, **k: b"8192\n16376\n")
    assert engine_mod._detect_nvidia_vram_mb() == 16376

    def boom(*a, **k):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(engine_mod.subprocess, "check_output", boom)
    assert engine_mod._detect_nvidia_vram_mb() is None


def test_api_tts_passes_configured_input_chars(tmp_path: Path):
    store = ConfigStore(tmp_path / "data")
    # Use the scripted FakeEngine from test_server for synthesis recording.
    from test_server import FakeEngine

    fake = FakeEngine()
    app = create_app(store, fake, llm=DeepSeekClient(), token="secret", start_engine=False)
    with TestClient(app) as client:
        r = client.post("/api/tts", headers=HEADERS, json={"text": "你好世界"})
        assert r.status_code == 200
        assert fake.last_synth["split_chars"] == 300
        r = client.put("/api/config", headers=HEADERS, json={"tts_input_chars": 520})
        assert r.status_code == 200 and r.json()["config"]["tts_input_chars"] == 520
        r = client.post("/api/tts", headers=HEADERS, json={"text": "你好世界，这是一次测试。"})
        assert r.status_code == 200
        assert fake.last_synth["split_chars"] == 520


def test_engine_prefers_requested_f16_and_falls_back_to_q8(tmp_path: Path):
    models = tmp_path / "models"
    breeze = tmp_path / "breeze"
    engine = SpeechEngine(models, breeze_dir=breeze, models_optional=True)
    with pytest.raises(EngineError, match="F16"):
        engine.set_tts_quality("f16")
    assert engine.tts_quality == "q8_0"

    (models / BREEZE_MODEL_NAME).write_bytes(b"q8")
    (models / BREEZE_F16_MODEL_NAME).write_bytes(b"f16")
    engine.reload_local_models()
    assert engine.tts_model_path is not None and engine.tts_model_path.name == BREEZE_MODEL_NAME

    engine.set_tts_quality("f16")
    assert engine.tts_quality == "f16"
    assert engine.tts_model_path is not None and engine.tts_model_path.name == BREEZE_F16_MODEL_NAME
    assert engine.status()["tts_quality"] == "f16"
    assert engine.status()["tts_model"] == BREEZE_F16_MODEL_NAME

    engine.set_tts_quality("q8_0")
    assert engine.tts_model_path is not None and engine.tts_model_path.name == BREEZE_MODEL_NAME

    # Explicit switch to a missing F16 fails cleanly and keeps Q8_0 selected.
    (models / BREEZE_F16_MODEL_NAME).unlink()
    with pytest.raises(EngineError, match="F16"):
        engine.set_tts_quality("f16")
    assert engine.tts_quality == "q8_0"
    assert engine.tts_model_path is not None and engine.tts_model_path.name == BREEZE_MODEL_NAME
    engine.close()


def _preinstall_base(models: Path, breeze: Path, model_bytes: bytes) -> None:
    models.mkdir(parents=True, exist_ok=True)
    breeze.mkdir(parents=True, exist_ok=True)
    (models / BREEZE_MODEL_NAME).write_bytes(model_bytes)
    (breeze / "breeze-server.exe").write_bytes(b"MZ")
    (breeze / "libbreeze.dll").write_bytes(b"MZ")


def test_f16_download_requires_base_and_installs_as_optional_upgrade(tmp_path: Path):
    srv = _ModelServer()
    base_bytes = b"Q8DATA" * 1000
    f16_bytes = bytes((i * 13 + 7) % 251 for i in range(300_000))
    try:
        f16_url = srv.add("/breeze-tts-2-f16.gguf", f16_bytes)
        sizes = {
            "breeze_model": len(base_bytes),
            "breeze_runtime": 2,
            "sensevoice": 10,
            "breeze_model_f16": len(f16_bytes),
        }
        sha = {"breeze_model_f16": _sha(f16_bytes)}
        urls = {"breeze_model_f16": (f16_url,)}
        models = tmp_path / "models"
        breeze = tmp_path / "breeze"

        # Without the base install, F16 upgrade is rejected with an actionable message.
        bare = LocalModelManager(models, breeze, bundled=False, urls=urls, sizes=sizes, sha256=sha)
        with pytest.raises(ModelDownloadError, match="标准版"):
            bare.start("breeze_f16")

        _preinstall_base(models, breeze, base_bytes)
        deployed: list[str] = []
        mgr = LocalModelManager(models, breeze, bundled=False, on_deployed=deployed.append, urls=urls, sizes=sizes, sha256=sha)
        st = mgr.status()
        assert len(st["components"]) == 3
        assert st["installed"] == {"breeze": True, "asr": False, "all": False}
        assert st["f16_model"]["installed"] is False
        assert st["f16_model"]["size"] == len(f16_bytes)
        assert st["total_size"] == len(base_bytes) + 2 + 10

        started = mgr.start("breeze_f16")
        assert started["job"]["mode"] == "breeze_f16"
        job = mgr.wait_for_job(30)
        assert job and job["state"] == "done", job
        assert "F16" in job["message"]
        assert deployed == ["breeze_f16"]
        assert (models / BREEZE_F16_FILE).read_bytes() == f16_bytes
        st2 = mgr.status()
        assert st2["f16_model"]["installed"] is True
        assert st2["installed"] == {"breeze": True, "asr": False, "all": False}

        # Already installed -> no-op done job, still triggers deploy/switch.
        again = mgr.start("breeze_f16")
        assert again["job"]["state"] == "done" and "无需下载" in again["job"]["message"]
        assert deployed == ["breeze_f16", "breeze_f16"]
    finally:
        srv.close()


def test_f16_deploy_switches_config_and_engine_quality(tmp_path: Path):
    srv = _ModelServer()
    base_bytes = b"Q8BASE" * 100
    f16_bytes = bytes((i * 7 + 3) % 251 for i in range(150_000))
    try:
        f16_url = srv.add("/f16.gguf", f16_bytes)
        sizes = {
            "breeze_model": len(base_bytes),
            "breeze_runtime": 2,
            "sensevoice": 10,
            "breeze_model_f16": len(f16_bytes),
        }
        sha = {"breeze_model_f16": _sha(f16_bytes)}
        urls = {"breeze_model_f16": (f16_url,)}
        models = tmp_path / "models"
        breeze = tmp_path / "breeze"
        _preinstall_base(models, breeze, base_bytes)

        store = ConfigStore(tmp_path / "data")
        store.update({"tts_engine": "breeze", "stt_engine": "api"})
        engine = SpeechEngine(models, breeze_dir=breeze, models_optional=True)
        engine.reload_local_models = lambda: {"asr": False, "tts": True, "all": False, "optional": True}  # type: ignore[method-assign]
        engine.configure_local = lambda asr_local=True, tts_local=True: None  # type: ignore[method-assign]
        mgr = LocalModelManager(models, breeze, bundled=False, urls=urls, sizes=sizes, sha256=sha)
        app = create_app(store, engine, llm=DeepSeekClient(), token="secret", start_engine=False, model_manager=mgr)
        with TestClient(app) as client:
            r = client.post("/api/models/local/download", headers=HEADERS, json={"mode": "breeze_f16"})
            assert r.status_code == 200, r.text
            deadline = time.time() + 30
            final = None
            while time.time() < deadline:
                final = client.get("/api/models/local/status", headers=HEADERS).json()
                if final["job"] and final["job"]["state"] in ("done", "error", "cancelled"):
                    break
                time.sleep(0.05)
            assert final and final["job"]["state"] == "done", final
            assert final["f16_model"]["installed"] is True
            cfg = store.get()
            assert cfg["tts_model_quality"] == "f16" and cfg["tts_engine"] == "breeze"
            assert engine.tts_quality == "f16"
            assert engine.tts_model_path is not None and engine.tts_model_path.name == BREEZE_F16_MODEL_NAME
        engine.close()
    finally:
        srv.close()
