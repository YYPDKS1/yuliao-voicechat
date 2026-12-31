"""Lite installer support: optional local models, one-click downloader and hot deploy."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from config import ConfigStore
from engine import EngineError, SpeechEngine
from local_models import (
    ASYNC_DIR_NAME,
    BREEZE_MODEL_FILE,
    BREEZE_MODEL_SIZE,
    LocalModelManager,
    ModelDownloadError,
)
from llm import DeepSeekClient
from server import _speech_status, apply_lite_startup_defaults, create_app

HEADERS = {"X-App-Token": "secret"}


# ------------------------------------------------------------------ tiny HTTP server
class _ModelServer:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.range_seen = False
        self.chunk_delay = 0.0
        self.request_count = 0
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # noqa: A002
                return

            def do_GET(self):  # noqa: N802
                server_ref.request_count += 1
                path = self.path.split("?", 1)[0]
                slow = "slow=1" in self.path
                data = server_ref.files.get(path)
                if data is None:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start = 0
                range_header = self.headers.get("Range")
                if range_header and range_header.startswith("bytes="):
                    server_ref.range_seen = True
                    try:
                        start = int(range_header.split("=", 1)[1].split("-", 1)[0])
                    except ValueError:
                        start = 0
                if start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                payload = data[start:]
                if start > 0:
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
                else:
                    self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                try:
                    if slow and server_ref.chunk_delay > 0:
                        for i in range(0, len(payload), 8192):
                            self.wfile.write(payload[i : i + 8192])
                            self.wfile.flush()
                            time.sleep(server_ref.chunk_delay)
                    else:
                        self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def add(self, path: str, data: bytes) -> str:
        self.files[path.split("?", 1)[0]] = data
        return f"{self.base_url}{path}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_tar_bz2(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fixture_assets() -> dict[str, object]:
    model = bytes((i * 37 + 11) % 251 for i in range(420_000))
    runtime_zip = _make_zip(
        {
            "breeze-tts-2-v0.1.7-windows-x64-vulkan/breeze-server.exe": b"MZ" + b"s" * 4096,
            "breeze-tts-2-v0.1.7-windows-x64-vulkan/libbreeze.dll": b"MZ" + b"d" * 4096,
            "breeze-tts-2-v0.1.7-windows-x64-vulkan/LICENSE": b"MIT license",
            "breeze-tts-2-v0.1.7-windows-x64-vulkan/THIRD_PARTY_NOTICES.txt": b"notices",
            "breeze-tts-2-v0.1.7-windows-x64-vulkan/README.md": b"readme",
        }
    )
    asr_model = b"ONNX" + b"a" * 250_000
    asr_tar = _make_tar_bz2(
        {
            f"{ASYNC_DIR_NAME}/model.int8.onnx": asr_model,
            f"{ASYNC_DIR_NAME}/tokens.txt": b"<blk> 0\n",
            f"{ASYNC_DIR_NAME}/LICENSE": b"license",
            f"{ASYNC_DIR_NAME}/README.md": b"readme",
        }
    )
    return {
        "model": model,
        "runtime_zip": runtime_zip,
        "asr_tar": asr_tar,
        "asr_model": asr_model,
        "sizes": {
            "breeze_model": len(model),
            "breeze_runtime": len(runtime_zip),
            "sensevoice": len(asr_tar),
        },
    }


# ------------------------------------------------------------------ engine tests
def test_lite_engine_starts_without_models_and_reports_friendly_errors(tmp_path: Path):
    engine = SpeechEngine(tmp_path / "models", breeze_dir=tmp_path / "breeze", models_optional=True)
    assert engine.models_optional is True
    assert engine.asr_available is False and engine.tts_available is False
    st = engine.status()
    assert st["asr"] == "unavailable" and st["tts"] == "unavailable"
    assert "未下载本地" in st["errors"]["asr"] and "Breeze TTS 2" in st["errors"]["tts"]

    engine.configure_local(asr_local=True, tts_local=True)
    with pytest.raises(EngineError, match="未下载本地"):
        engine.wait_asr(timeout=0.5)
    with pytest.raises(EngineError, match="未下载本地"):
        engine.wait_tts(timeout=0.5)
    engine.close()

    # Speech status overlay: light engines are ready; unavailable local engines stay errors.
    engine2 = SpeechEngine(tmp_path / "models2", breeze_dir=tmp_path / "breeze2", models_optional=True)
    engine2.configure_local(True, True)
    raw = engine2.status()
    lite_ok = _speech_status(raw, {"tts_engine": "system", "stt_engine": "api"})
    assert lite_ok["ready"] is True
    assert lite_ok["tts_label"].startswith("Windows") and lite_ok["asr_label"] == "自定义语音识别 API"
    assert lite_ok["errors"] == {}
    lite_bad = _speech_status(raw, {"tts_engine": "breeze", "stt_engine": "local"})
    assert lite_bad["ready"] is False
    assert "Breeze" in lite_bad["errors"]["tts"] and "SenseVoice" in lite_bad["errors"]["asr"]
    engine2.close()


def test_lite_startup_defaults_switch_unavailable_local_engines(tmp_path: Path):
    store = ConfigStore(tmp_path / "data")
    assert store.get()["tts_engine"] == "breeze" and store.get()["stt_engine"] == "local"
    engine = SpeechEngine(tmp_path / "models", breeze_dir=tmp_path / "breeze", models_optional=True)
    cfg = apply_lite_startup_defaults(engine, store)
    assert cfg["tts_engine"] == "system" and cfg["stt_engine"] == "api"
    assert store.get()["tts_engine"] == "system" and store.get()["stt_engine"] == "api"
    # Explicit light choices are preserved.
    store.update({"tts_engine": "api", "stt_engine": "api"})
    cfg2 = apply_lite_startup_defaults(engine, store)
    assert cfg2["tts_engine"] == "api"
    engine.close()


def test_reload_local_models_detects_newly_downloaded_assets(tmp_path: Path):
    models_dir = tmp_path / "models"
    breeze_dir = tmp_path / "breeze"
    engine = SpeechEngine(models_dir, breeze_dir=breeze_dir, models_optional=True)
    assert engine.local_models_status() == {"asr": False, "tts": False, "all": False, "optional": True}
    # Breeze assets only.
    (models_dir / BREEZE_MODEL_FILE).write_bytes(b"gguf")
    (breeze_dir / "breeze-server.exe").write_bytes(b"MZ")
    (breeze_dir / "libbreeze.dll").write_bytes(b"MZ")
    st = engine.reload_local_models()
    assert st["tts"] is True and st["asr"] is False and st["all"] is False
    assert engine.lite is True
    # Add SenseVoice.
    asr_dir = models_dir / ASYNC_DIR_NAME
    asr_dir.mkdir(parents=True)
    (asr_dir / "tokens.txt").write_text("<blk> 0\n", encoding="utf-8")
    (asr_dir / "model.int8.onnx").write_bytes(b"onnx")
    st = engine.reload_local_models()
    assert st == {"asr": True, "tts": True, "all": True, "optional": True}
    assert engine.lite is False
    engine.close()


# ------------------------------------------------------------------ downloader tests
def test_downloader_all_components_resume_verify_extract_and_deploy(tmp_path: Path):
    srv = _ModelServer()
    assets = _fixture_assets()
    try:
        sizes = assets["sizes"]
        urls = {
            "breeze_model": (srv.add("/model.gguf", assets["model"]),),
            "breeze_runtime": (srv.add("/runtime.zip", assets["runtime_zip"]),),
            "sensevoice": (srv.add("/asr.tar.bz2", assets["asr_tar"]),),
        }
        sha = {
            "breeze_model": _sha(assets["model"]),
            "breeze_runtime": _sha(assets["runtime_zip"]),
            "sensevoice": _sha(assets["asr_tar"]),
        }
        models_dir = tmp_path / "models"
        breeze_dir = tmp_path / "breeze"
        models_dir.mkdir()
        breeze_dir.mkdir()
        # Pre-existing partial download exercises HTTP Range resume.
        partial = models_dir / f"{BREEZE_MODEL_FILE}.part"
        partial.write_bytes(assets["model"][:50_000])
        deployed: list[str] = []
        mgr = LocalModelManager(
            models_dir,
            breeze_dir,
            bundled=False,
            on_deployed=deployed.append,
            urls=urls,
            sizes=sizes,
            sha256=sha,
        )
        st = mgr.status()
        assert st["bundled"] is False and st["installed"] == {"breeze": False, "asr": False, "all": False}
        assert len(st["components"]) == 3 and st["total_size"] == sum(sizes.values())

        started = mgr.start("all")
        assert started["running"] is True and started["job"]["state"] == "running"
        job = mgr.wait_for_job(30)
        assert job is not None and job["state"] == "done", job
        assert job["overall_percent"] == 100.0 and job["phase"] == "done"
        assert job["completed"] == ["breeze_model", "breeze_runtime", "sensevoice"]
        assert deployed == ["all"]
        assert srv.range_seen is True, "downloader did not resume the partial file with Range"
        st = mgr.status()
        assert st["installed"] == {"breeze": True, "asr": True, "all": True}
        assert all(c["installed"] for c in st["components"])
        assert (models_dir / BREEZE_MODEL_FILE).read_bytes() == assets["model"]
        assert (breeze_dir / "breeze-server.exe").read_bytes().startswith(b"MZ")
        assert (breeze_dir / "libbreeze.dll").is_file()
        assert (models_dir / ASYNC_DIR_NAME / "model.int8.onnx").read_bytes() == assets["asr_model"]
        assert (models_dir / ASYNC_DIR_NAME / "tokens.txt").is_file()
        assert not (models_dir / f"{BREEZE_MODEL_FILE}.part").exists()
        assert not (breeze_dir / ".downloads").exists()
        assert not (models_dir / ".downloads").exists()

        # Starting again when everything is installed is a no-op done job.
        again = mgr.start("all")
        assert again["job"]["state"] == "done" and "无需下载" in again["job"]["message"]
        assert deployed == ["all", "all"]
    finally:
        srv.close()


def test_downloader_sha_mismatch_fails_and_removes_corrupt_part(tmp_path: Path):
    srv = _ModelServer()
    assets = _fixture_assets()
    try:
        url = srv.add("/bad.gguf", assets["model"])
        mgr = LocalModelManager(
            tmp_path / "models",
            tmp_path / "breeze",
            urls={"breeze_model": (url,)},
            sizes={"breeze_model": len(assets["model"])},
            sha256={"breeze_model": "0" * 64},
        )
        mgr.start("breeze")
        job = mgr.wait_for_job(20)
        assert job["state"] == "error", job
        assert "SHA-256" in job["error"]
        assert not (tmp_path / "models" / f"{BREEZE_MODEL_FILE}.part").exists()
        assert not (tmp_path / "models" / BREEZE_MODEL_FILE).exists()
    finally:
        srv.close()


def test_downloader_cancel_keeps_partial_and_resumes(tmp_path: Path):
    srv = _ModelServer()
    assets = _fixture_assets()
    srv.chunk_delay = 0.02
    try:
        url = srv.add("/slow.gguf?slow=1", assets["model"])
        mgr = LocalModelManager(
            tmp_path / "models",
            tmp_path / "breeze",
            urls={
                "breeze_model": (url,),
                "breeze_runtime": (srv.add("/runtime.zip", assets["runtime_zip"]),),
            },
            sizes={
                "breeze_model": len(assets["model"]),
                "breeze_runtime": len(assets["runtime_zip"]),
            },
            sha256={
                "breeze_model": _sha(assets["model"]),
                "breeze_runtime": _sha(assets["runtime_zip"]),
            },
        )
        mgr.start("breeze")
        # Wait for some bytes to arrive, then cancel mid-download.
        deadline = time.time() + 10
        part = tmp_path / "models" / f"{BREEZE_MODEL_FILE}.part"
        while time.time() < deadline:
            st = mgr.status()
            if st["job"] and st["job"]["downloaded"] > 16_000:
                break
            time.sleep(0.05)
        with pytest.raises(ModelDownloadError):
            mgr.start("breeze")  # concurrent jobs are rejected
        cancelled = mgr.cancel()
        assert cancelled["job"]["state"] in ("running", "cancelled")
        job = mgr.wait_for_job(10)
        assert job["state"] == "cancelled", job
        assert part.is_file() and 0 < part.stat().st_size < len(assets["model"])
        saved = part.stat().st_size

        srv.chunk_delay = 0.0
        mgr.start("breeze")
        job = mgr.wait_for_job(30)
        assert job["state"] == "done", job
        assert (tmp_path / "models" / BREEZE_MODEL_FILE).read_bytes() == assets["model"]
        assert (tmp_path / "breeze" / "breeze-server.exe").is_file()
        assert saved > 0
    finally:
        srv.close()


# ------------------------------------------------------------------ API tests
def test_local_model_api_status_download_and_hot_deploy(tmp_path: Path):
    srv = _ModelServer()
    assets = _fixture_assets()
    try:
        sizes = assets["sizes"]
        urls = {
            "breeze_model": (srv.add("/model.gguf", assets["model"]),),
            "breeze_runtime": (srv.add("/runtime.zip", assets["runtime_zip"]),),
            "sensevoice": (srv.add("/asr.tar.bz2", assets["asr_tar"]),),
        }
        sha = {
            "breeze_model": _sha(assets["model"]),
            "breeze_runtime": _sha(assets["runtime_zip"]),
            "sensevoice": _sha(assets["asr_tar"]),
        }
        models_dir = tmp_path / "models"
        breeze_dir = tmp_path / "breeze"
        store = ConfigStore(tmp_path / "data")
        engine = SpeechEngine(models_dir, breeze_dir=breeze_dir, models_optional=True)
        store.update({"tts_engine": "system", "stt_engine": "api", "api_key": "sk-test", "model": "deepseek-flash"})
        cfg = apply_lite_startup_defaults(engine, store)
        assert cfg["tts_engine"] == "system" and cfg["stt_engine"] == "api"

        # Keep the hot-deploy test free of real model loading: just report assets as available.
        engine.reload_local_models = lambda: {"asr": True, "tts": True, "all": True, "optional": True}  # type: ignore[method-assign]
        engine.configure_local = lambda asr_local=True, tts_local=True: None  # type: ignore[method-assign]

        mgr = LocalModelManager(models_dir, breeze_dir, bundled=False, urls=urls, sizes=sizes, sha256=sha)
        app = create_app(store, engine, llm=DeepSeekClient(), token="secret", start_engine=False, model_manager=mgr)

        client = TestClient(app)
        with client:
            r = client.get("/api/models/local/status", headers=HEADERS)
            assert r.status_code == 200
            status = r.json()
            assert status["bundled"] is False and status["installed"]["all"] is False
            assert status["breeze_size"] == sizes["breeze_model"] + sizes["breeze_runtime"]

            r = client.post("/api/models/local/download", headers=HEADERS, json={"mode": "bogus"})
            assert r.status_code == 400

            r = client.post("/api/models/local/download", headers=HEADERS, json={"mode": "all"})
            assert r.status_code == 200, r.text
            deadline = time.time() + 30
            final = None
            while time.time() < deadline:
                final = client.get("/api/models/local/status", headers=HEADERS).json()
                if final["job"] and final["job"]["state"] in ("done", "error", "cancelled"):
                    break
                time.sleep(0.05)
            assert final and final["job"]["state"] == "done", final
            assert final["installed"] == {"breeze": True, "asr": True, "all": True}
            # Hot deploy switches both engines to the freshly installed local models.
            saved = store.get()
            assert saved["tts_engine"] == "breeze" and saved["stt_engine"] == "local"
        client.close()
    finally:
        srv.close()
