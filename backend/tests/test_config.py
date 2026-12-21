from pathlib import Path

import pytest

from config import ConfigError, ConfigStore, DEFAULT_CONFIG


def test_defaults_and_masking(tmp_path: Path):
    store = ConfigStore(tmp_path)
    pub = store.public()
    assert pub["model"] == "deepseek-flash"
    assert pub["thinking"] is False
    assert pub["has_api_key"] is False
    assert pub["api_key_hint"] == ""
    assert pub["voice_style"] == "natural"
    assert pub["call_barge_in"] is True
    assert "api_key" not in pub

    store.update({"api_key": "sk-test-12345678"})
    pub = store.public()
    assert pub["has_api_key"] is True
    assert pub["api_key_hint"].endswith("5678")
    assert "sk-test" not in str(pub)
    assert store.get()["api_key"] == "sk-test-12345678"


def test_update_and_persistence(tmp_path: Path):
    store = ConfigStore(tmp_path)
    pub = store.update(
        {
            "model": "deepseek-v4-pro",
            "thinking": True,
            "reasoning_effort": "max",
            "temperature": 5,
            "voice_id": "zm_009",
            "voice_speed": 0.1,
            "voice_instruction": "  一位温柔沉稳的男声。  ",
            "voice_style": "latenight",
            "call_barge_in": False,
            "auto_speak": False,
            "asr_language": "zh",
            "api_key": "  sk-abc  ",
        }
    )
    assert pub["model"] == "deepseek-v4-pro"
    assert pub["thinking"] is True
    assert pub["reasoning_effort"] == "max"
    assert pub["temperature"] == 2.0
    assert pub["voice_id"] == "zm_009"
    assert pub["voice_speed"] == 0.6
    assert pub["voice_instruction"] == "一位温柔沉稳的男声。"
    assert pub["voice_style"] == "latenight"
    assert pub["call_barge_in"] is False
    assert pub["auto_speak"] is False
    assert pub["asr_language"] == "zh"

    reloaded = ConfigStore(tmp_path)
    cfg = reloaded.get()
    assert cfg["model"] == "deepseek-v4-pro"
    assert cfg["api_key"] == "sk-abc"
    assert cfg["voice_id"] == "zm_009"
    assert cfg["voice_style"] == "latenight"
    assert cfg["call_barge_in"] is False


def test_clear_key_and_empty_key_preserves(tmp_path: Path):
    store = ConfigStore(tmp_path)
    store.update({"api_key": "sk-secret"})
    store.update({"api_key": "   "})
    assert store.get()["api_key"] == "sk-secret"
    store.update({"clear_api_key": True})
    assert store.get()["api_key"] == ""
    store.update({"api_key": "sk-2"})
    store.clear_api_key()
    assert store.get()["api_key"] == ""


def test_validation_errors(tmp_path: Path):
    store = ConfigStore(tmp_path)
    for bad in (
        {"base_url": "ftp://example.com"},
        {"model": "   "},
        {"voice_id": "nope"},
        {"voice_instruction": 123},
        {"voice_style": "nope"},
        {"asr_language": "fr"},
        {"reasoning_effort": "low"},
        {"temperature": "hot"},
    ):
        with pytest.raises(ConfigError):
            store.update(bad)
    # A failed update must not partially mutate config.
    assert store.get() == {**DEFAULT_CONFIG}


def test_corrupt_config_falls_back(tmp_path: Path):
    (tmp_path / "config.json").write_text("{not-json", encoding="utf-8")
    store = ConfigStore(tmp_path)
    assert store.get()["model"] == "deepseek-flash"
    assert (tmp_path / "config.corrupt.json").exists()


def test_legacy_model_migrates(tmp_path: Path):
    (tmp_path / "config.json").write_text('{"model": "deepseek-v4-flash"}', encoding="utf-8")
    store = ConfigStore(tmp_path)
    assert store.get()["model"] == "deepseek-flash"
    assert store.public()["model"] == "deepseek-flash"


def test_model_presets_vision_flags():
    from config import MODEL_PRESETS

    by_id = {p["id"]: p for p in MODEL_PRESETS}
    assert by_id["flash"]["model"] == "deepseek-flash" and by_id["flash"]["vision"] is True
    assert by_id["flash-think"]["model"] == "deepseek-flash" and by_id["flash-think"]["thinking"] is True
    assert by_id["flash-think"]["vision"] is True
    assert by_id["pro"]["model"] == "deepseek-v4-pro" and by_id["pro"]["vision"] is False