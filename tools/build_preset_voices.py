"""Pre-bake the 12 preset voice anchors with Breeze TTS 2.

Run with the project venv:  .venv\\Scripts\\python.exe tools\\build_preset_voices.py

Each preset's base instruction is rendered once into a reference clip, then saved
through Breeze's /v1/voices API as a `<anchor_id>.breeze` voice.  The resulting
files live in backend/breeze/preset-voices and are shipped with the app so the
first synthesis is instant and every request reuses one fixed timbre.
"""

from __future__ import annotations

import io
import os
import shutil
import socket
import subprocess
import sys
import time
import wave
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from config import VOICES  # noqa: E402
from engine import (  # noqa: E402
    ANCHOR_DESCRIPTION,
    ANCHOR_TEXT,
    BREEZE_CFG_SCALE,
    BREEZE_SAMPLE_RATE,
    BREEZE_SEED,
    BREEZE_SPLIT_CHARS,
    anchor_voice_id,
    normalize_voice_instruction,
)

BREEZE = ROOT / "backend" / "breeze" / "breeze-server.exe"
MODEL = ROOT / "backend" / "models" / "breeze-tts-2-q8_0.gguf"
GEN_DIR = ROOT / "build" / "preset-voices-gen"
OUT_DIR = ROOT / "backend" / "breeze" / "preset-voices"
LOG = ROOT / "build" / "build-preset-voices.log"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def main() -> int:
    for path in (BREEZE, MODEL):
        if not path.is_file():
            print(f"missing {path}", file=sys.stderr)
            return 1
    if GEN_DIR.exists():
        shutil.rmtree(GEN_DIR)
    GEN_DIR.mkdir(parents=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    port = free_port()
    logf = open(LOG, "wb")
    proc = subprocess.Popen(
        [
            str(BREEZE),
            str(MODEL),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ws-port",
            "-1",
            "--voices-dir",
            str(GEN_DIR),
            "--split-chars",
            str(BREEZE_SPLIT_CHARS),
            "--verbose",
        ],
        cwd=str(BREEZE.parent),
        stdout=logf,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        t0 = time.time()
        with httpx.Client(timeout=3.0) as client:
            while time.time() - t0 < 300:
                try:
                    if client.get(base + "/health").status_code == 200:
                        print(f"breeze ready after {time.time() - t0:.1f}s", flush=True)
                        break
                except Exception:
                    pass
                if proc.poll() is not None:
                    raise RuntimeError("breeze-server exited during startup")
                time.sleep(0.4)
            else:
                raise RuntimeError("breeze-server startup timeout")
    except Exception:
        proc.terminate()
        raise

    try:
        with httpx.Client(timeout=300.0) as client:
            for index, voice in enumerate(VOICES, 1):
                instruction = normalize_voice_instruction(voice["instruction"])
                anchor_id = anchor_voice_id(instruction)
                target = OUT_DIR / f"{anchor_id}.breeze"
                if target.is_file() and target.stat().st_size > 1000:
                    print(f"[{index}/12] {voice['id']} anchor already built: {anchor_id}", flush=True)
                    continue
                t = time.time()
                resp = client.post(
                    base + "/v1/audio/speech",
                    data={
                        "text": ANCHOR_TEXT,
                        "instruction": instruction,
                        "cfg_scale": f"{BREEZE_CFG_SCALE:g}",
                        "seed": str(BREEZE_SEED),
                        "split_chars": str(BREEZE_SPLIT_CHARS),
                    },
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"{voice['id']} design failed: HTTP {resp.status_code} {resp.text[:300]}")
                pcm = resp.content
                rate = int(resp.headers.get("x-sample-rate") or BREEZE_SAMPLE_RATE)
                wav = pcm_to_wav(pcm, rate)
                save = client.post(
                    base + "/v1/voices",
                    files={"ref_audio": (f"{anchor_id}.wav", wav, "audio/wav")},
                    data={
                        "ref_text": ANCHOR_TEXT,
                        "name": anchor_id,
                        "description": ANCHOR_DESCRIPTION,
                    },
                )
                if save.status_code != 200:
                    raise RuntimeError(f"{voice['id']} save failed: HTTP {save.status_code} {save.text[:300]}")
                payload = save.json()
                gen_file = GEN_DIR / f"{anchor_id}.breeze"
                if not gen_file.is_file():
                    raise RuntimeError(f"{voice['id']} anchor file missing: {gen_file}")
                shutil.copy2(gen_file, target)
                print(
                    f"[{index}/12] {voice['id']} -> {payload.get('id')} "
                    f"({float(payload.get('seconds') or 0):.2f}s ref, {len(wav)}B wav, {time.time() - t:.1f}s)",
                    flush=True,
                )
        built = sorted(OUT_DIR.glob("*.breeze"))
        expected = {f"{anchor_voice_id(normalize_voice_instruction(v['instruction']))}.breeze" for v in VOICES}
        missing = expected - {p.name for p in built}
        if missing:
            raise RuntimeError(f"missing preset anchors: {sorted(missing)}")
        print(f"all {len(expected)} preset voice anchors ready in {OUT_DIR}", flush=True)
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        logf.close()


if __name__ == "__main__":
    raise SystemExit(main())