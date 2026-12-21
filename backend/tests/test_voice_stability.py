import threading
import urllib.parse
from pathlib import Path

import httpx
import pytest

import engine as engine_mod
from config import VOICE_BY_ID, VOICE_STYLE_BY_ID, resolve_tts_instruction, resolve_tts_parts
from engine import (
    ANCHOR_TEXT,
    SpeechEngine,
    anchor_voice_id,
    normalize_voice_instruction,
)

RealClient = httpx.Client


def bare_engine(tmp_path: Path, raw_breeze_dir: Path | None = None) -> SpeechEngine:
    eng = object.__new__(SpeechEngine)
    eng._tts_lock = threading.Lock()
    eng._tts_event = threading.Event()
    eng._tts_event.set()
    eng.tts_state = "ready"
    eng.errors = {}
    eng._breeze_url = "http://breeze.test"
    eng.breeze_voices_dir = tmp_path / "voices"
    eng._known_anchors = set()
    eng.raw_breeze_dir = raw_breeze_dir or (tmp_path / "breeze")
    return eng


def form_of(request: httpx.Request) -> dict[str, str]:
    ctype = request.headers.get("content-type", "")
    assert "application/x-www-form-urlencoded" in ctype
    parsed = urllib.parse.parse_qs(request.read().decode("utf-8"))
    return {k: v[0] for k, v in parsed.items()}


class FakeBreeze:
    def __init__(self, voices_status: int = 200):
        self.voices_status = voices_status
        self.calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/audio/speech":
            form = form_of(request)
            self.calls.append({"kind": "speech", "form": form})
            return httpx.Response(
                200,
                stream=httpx.ByteStream(b"\x01\x00" * 2400),
                headers={"x-sample-rate": "24000", "content-type": "audio/pcm"},
            )
        if request.url.path == "/v1/voices":
            body = request.read()
            self.calls.append({"kind": "save", "body": body})
            if self.voices_status != 200:
                return httpx.Response(self.voices_status, text="voices unavailable")
            fields = {}
            for part in body.split(b"\r\n--"):
                if b"Content-Disposition" not in part:
                    continue
                head, _, value = part.partition(b"\r\n\r\n")
                marker = b'name="'
                if marker in head:
                    key = head.split(marker, 1)[1].split(b'"', 1)[0].decode()
                    fields[key] = value.rstrip(b"\r\n")
            name = fields.get("name", b"").decode()
            assert name
            assert fields.get("ref_text", b"").decode() == ANCHOR_TEXT
            assert fields.get("ref_audio", b"").startswith(b"RIFF")
            return httpx.Response(
                200,
                json={"id": name, "saved": True, "seconds": 4.8, "encode_ms": 42},
            )
        raise AssertionError(f"unexpected path {request.url.path}")


def install_fake_breeze(monkeypatch: pytest.MonkeyPatch, fake: FakeBreeze) -> None:
    class FakeTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return fake.handler(request)

    def client_factory(*args, **kwargs):
        kwargs.pop("transport", None)
        return RealClient(transport=FakeTransport(), timeout=kwargs.get("timeout"))

    monkeypatch.setattr(engine_mod.httpx, "Client", client_factory)


def voice_requests(fake: FakeBreeze) -> list[dict]:
    return [c["form"] for c in fake.calls if c["kind"] == "speech"]


def test_resolve_tts_parts_keeps_base_and_style_separate():
    style = VOICE_STYLE_BY_ID["gentle"]["prompt"]
    base, direction = resolve_tts_parts("zf_008", None, None, "gentle")
    assert base == VOICE_BY_ID["zf_008"]["instruction"]
    assert direction == style
    combined, custom = resolve_tts_instruction("zf_008", None, None, "gentle")
    assert custom == ""
    assert combined == f"{base} {style}".strip()

    base, direction = resolve_tts_parts("zm_009", "自定义描述", "被覆盖的自定义", "natural")
    assert base == "自定义描述" and direction == ""
    base, direction = resolve_tts_parts("zm_009", None, "  我的自定义音色  ", "natural")
    assert base == "我的自定义音色" and direction == ""


def test_resolve_voice_parts_strips_style_suffix(tmp_path: Path):
    eng = bare_engine(tmp_path)
    base = VOICE_BY_ID["zf_008"]["instruction"]
    style = VOICE_STYLE_BY_ID["gentle"]["prompt"]
    got_base, got_style = eng._resolve_voice_parts("zf_008", f"{base} {style}", None, style)
    assert got_base == base
    assert got_style == style

    got_base, got_style = eng._resolve_voice_parts("zf_008", None, None, "")
    assert got_base == base and got_style == ""

    got_base, got_style = eng._resolve_voice_parts("zm_009", " 清亮\n 年轻女声 ", None, "")
    assert got_base == "清亮 年轻女声" and got_style == ""


def test_anchor_id_is_stable_and_whitespace_insensitive():
    a = anchor_voice_id("A calm, bright young female voice.")
    b = anchor_voice_id("  A calm,  bright\nyoung female voice. ")
    assert a == b
    assert a.startswith("vc_") and len(a) == 15
    assert a != anchor_voice_id("一位温柔沉稳的男声。")
    assert normalize_voice_instruction("  a \n b  ") == "a b"


def test_anchor_created_once_and_reused_across_chunks_and_replies(tmp_path: Path, monkeypatch):
    fake = FakeBreeze()
    install_fake_breeze(monkeypatch, fake)
    eng = bare_engine(tmp_path)
    base = "清亮知性的年轻女性，吐字清晰。"
    style = "整体语气更加温柔耐心，轻声细语。"
    combined = f"{base} {style}"
    anchor_id = anchor_voice_id(base)

    first = list(eng.stream_wav_chunks("第一句。", "zf_008", 1.0, instruction=combined, style=style))
    assert len(first) == 1 and first[0][1][:4] == b"RIFF"
    kinds = [c["kind"] for c in fake.calls]
    assert kinds == ["speech", "save", "speech"]

    design = fake.calls[0]["form"]
    assert design["text"] == ANCHOR_TEXT
    assert design["instruction"] == base
    assert "voice_id" not in design
    assert design["seed"] == "42"

    save_body = fake.calls[1]["body"]
    assert anchor_id.encode() in save_body
    assert ANCHOR_TEXT.encode("utf-8") in save_body
    assert b"RIFF" in save_body

    synth = fake.calls[2]["form"]
    assert synth["text"] == "第一句。"
    assert synth["voice_id"] == anchor_id
    assert synth["instruction"] == style
    assert base not in synth["instruction"]

    # A second streamed chunk / reply with the same base voice reuses the anchor.
    fake.calls.clear()
    list(eng.stream_wav_chunks("第二句要长一些。", "zf_008", 1.0, instruction=combined, style=style))
    assert [c["kind"] for c in fake.calls] == ["speech"]
    second = fake.calls[0]["form"]
    assert second["voice_id"] == anchor_id
    assert second["instruction"] == style

    # Natural style: pure clone, no direction instruction at all; same base -> same anchor.
    fake.calls.clear()
    list(eng.stream_wav_chunks("自然风格。", "zf_008", 1.0, instruction=base))
    assert [c["kind"] for c in fake.calls] == ["speech"]
    clone = fake.calls[0]["form"]
    assert clone["voice_id"] == anchor_id
    assert "instruction" not in clone

    # A different preset uses its own anchor instead of reusing the custom one.
    fake.calls.clear()
    list(eng.stream_wav_chunks("切换到知夏。", "zf_008", 1.0))
    preset_id = anchor_voice_id(VOICE_BY_ID["zf_008"]["instruction"])
    assert preset_id != anchor_id
    assert [c["kind"] for c in fake.calls] == ["speech", "save", "speech"]
    assert fake.calls[0]["form"]["instruction"] == VOICE_BY_ID["zf_008"]["instruction"]
    assert fake.calls[2]["form"]["voice_id"] == preset_id


def test_existing_anchor_file_skips_design_and_syncs_preset_voices(tmp_path: Path, monkeypatch):
    base = VOICE_BY_ID["zf_008"]["instruction"]
    anchor_id = anchor_voice_id(base)
    src = tmp_path / "breeze" / "preset-voices"
    src.mkdir(parents=True)
    (src / f"{anchor_id}.breeze").write_bytes(b"BRZV-preset-anchor")
    eng = bare_engine(tmp_path, raw_breeze_dir=tmp_path / "breeze")
    eng.breeze_voices_dir.mkdir(parents=True, exist_ok=True)
    eng._sync_preset_voices()
    assert (eng.breeze_voices_dir / f"{anchor_id}.breeze").read_bytes() == b"BRZV-preset-anchor"

    fake = FakeBreeze()
    install_fake_breeze(monkeypatch, fake)
    list(eng.stream_wav_chunks("你好。", "zf_008", 1.0))
    assert [c["kind"] for c in fake.calls] == ["speech"]
    assert fake.calls[0]["form"]["voice_id"] == anchor_id
    assert "instruction" not in fake.calls[0]["form"]


def test_anchor_failure_falls_back_to_voice_design(tmp_path: Path, monkeypatch):
    fake = FakeBreeze(voices_status=500)
    install_fake_breeze(monkeypatch, fake)
    eng = bare_engine(tmp_path)
    base = VOICE_BY_ID["zf_008"]["instruction"]
    style = VOICE_STYLE_BY_ID["gentle"]["prompt"]
    result = list(
        eng.stream_wav_chunks("你好。", "zf_008", 1.0, instruction=f"{base} {style}", style=style)
    )
    assert len(result) == 1
    assert [c["kind"] for c in fake.calls] == ["speech", "save", "speech"]
    fallback = fake.calls[2]["form"]
    assert "voice_id" not in fallback
    assert fallback["instruction"] == f"{base} {style}"


def test_all_presets_have_bundled_voice_anchors():
    preset_dir = Path(__file__).resolve().parents[1] / "breeze" / "preset-voices"
    for voice in VOICE_BY_ID.values():
        anchor = preset_dir / f"{anchor_voice_id(voice['instruction'])}.breeze"
        assert anchor.is_file(), f"missing bundled voice anchor for {voice['id']}: {anchor.name}"
        assert anchor.stat().st_size > 1000 and anchor.read_bytes()[:4] == b"BRZV"