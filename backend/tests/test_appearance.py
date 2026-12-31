from pathlib import Path

import pytest

from config import APPEARANCE_BG_MAX_CHARS, ConfigError, ConfigStore, DEFAULT_CONFIG


TINY_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


def test_appearance_defaults(tmp_path: Path):
    cfg = ConfigStore(tmp_path).public()
    assert cfg["appearance_bg_image"] == ""
    assert cfg["appearance_bg_blur"] == 10.0
    assert cfg["appearance_bg_dim"] == 20.0
    assert cfg["appearance_glass_mode"] == "off"
    assert cfg["appearance_glass_strength"] == 60.0
    assert cfg["appearance_accent"] == ""
    assert cfg["appearance_palette"] == "mono"
    assert cfg["appearance_tone"] == "#5b8def"
    assert cfg["appearance_ui_style"] == "minimal"


def test_appearance_update_clamps_and_persists(tmp_path: Path):
    store = ConfigStore(tmp_path)
    pub = store.update(
        {
            "appearance_bg_image": TINY_PNG,
            "appearance_bg_blur": 99,
            "appearance_bg_dim": -5,
            "appearance_glass_mode": "liquid",
            "appearance_glass_strength": 250,
            "appearance_accent": "#4F6EF7",
            "appearance_palette": "custom",
            "appearance_tone": "#E4869F",
            "appearance_ui_style": "neon",
        }
    )
    assert pub["appearance_bg_image"] == TINY_PNG
    assert pub["appearance_bg_blur"] == 40.0
    assert pub["appearance_bg_dim"] == 0.0
    assert pub["appearance_glass_mode"] == "liquid"
    assert pub["appearance_glass_strength"] == 100.0
    assert pub["appearance_accent"] == "#4f6ef7"
    assert pub["appearance_palette"] == "custom"
    assert pub["appearance_tone"] == "#e4869f"
    assert pub["appearance_ui_style"] == "neon"
    # Secret masking unaffected; appearance is part of the public response.
    assert "api_key" not in pub

    reloaded = ConfigStore(tmp_path).get()
    assert reloaded["appearance_bg_image"] == TINY_PNG
    assert reloaded["appearance_glass_mode"] == "liquid"
    assert reloaded["appearance_accent"] == "#4f6ef7"
    assert reloaded["appearance_tone"] == "#e4869f"
    assert reloaded["appearance_ui_style"] == "neon"

    # Clearing the image and switching back to monochrome works.
    cleared = store.update({"appearance_bg_image": "", "appearance_accent": "", "appearance_palette": "mono", "appearance_glass_mode": "off"})
    assert cleared["appearance_bg_image"] == ""
    assert cleared["appearance_accent"] == ""
    assert cleared["appearance_palette"] == "mono"
    assert cleared["appearance_glass_mode"] == "off"


@pytest.mark.parametrize(
    "patch",
    [
        {"appearance_glass_mode": "plasma"},
        {"appearance_palette": "rainbow"},
        {"appearance_ui_style": "retro"},
        {"appearance_accent": "red"},
        {"appearance_tone": "#12345"},
        {"appearance_bg_image": "javascript:alert(1)"},
        {"appearance_bg_image": "data:image/svg+xml;base64,PHN2Zz4="},
        {"appearance_bg_image": "data:image/png;base64," + "A" * (APPEARANCE_BG_MAX_CHARS + 1)},
        {"appearance_bg_blur": "blurry"},
        {"appearance_bg_dim": None},
        {"appearance_glass_strength": "strong"},
    ],
)
def test_appearance_rejects_invalid_patch(tmp_path: Path, patch):
    store = ConfigStore(tmp_path)
    with pytest.raises(ConfigError):
        store.update(patch)
    assert store.get() == {**DEFAULT_CONFIG}


def test_appearance_load_sanitizes_corrupt_values(tmp_path: Path):
    (tmp_path / "config.json").write_text(
        '{"appearance_bg_image":"bad","appearance_bg_blur":999,"appearance_bg_dim":"x",'
        '"appearance_glass_mode":"weird","appearance_glass_strength":-20,"appearance_accent":"blue",'
        '"appearance_palette":"nope","appearance_tone":"zzz","appearance_ui_style":"hmm"}',
        encoding="utf-8",
    )
    cfg = ConfigStore(tmp_path).get()
    assert cfg["appearance_bg_image"] == ""
    assert cfg["appearance_bg_blur"] == 40.0
    assert cfg["appearance_bg_dim"] == 20.0
    assert cfg["appearance_glass_mode"] == "off"
    assert cfg["appearance_glass_strength"] == 0.0
    assert cfg["appearance_accent"] == ""
    assert cfg["appearance_palette"] == "mono"
    assert cfg["appearance_tone"] == "#5b8def"
    assert cfg["appearance_ui_style"] == "minimal"
