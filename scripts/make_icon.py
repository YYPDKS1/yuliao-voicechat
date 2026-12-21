"""Render the VoiceChat app icon (black squircle + white voice bars) into build/icon.ico."""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT / "build"
BUILD_DIR.mkdir(parents=True, exist_ok=True)

SCALE = 4
UNIT = 1024 * SCALE  # draw at 4096px, downsample for crisp anti-aliasing


def u(value: float) -> float:
    """Map a coordinate in the 24x24 logo viewBox to the supersampled canvas."""
    return value / 24.0 * UNIT


def render(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (UNIT, UNIT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Squircle-like rounded square background.
    bg = (11, 11, 11, 255)
    radius = u(4.6)
    draw.rounded_rectangle([0, 0, UNIT - 1, UNIT - 1], radius=radius, fill=bg)

    # Four rounded voice bars, centered version of the in-app Logo geometry.
    white = (255, 255, 255, 255)
    bar_width = 2.6
    offset_x = 0.9
    bars = [
        (3.2, 9.8, 4.4),
        (7.6, 6.2, 11.6),
        (12.0, 3.6, 16.8),
        (16.4, 7.6, 8.8),
    ]
    for x, y, height in bars:
        x0 = u(x + offset_x)
        y0 = u(y)
        x1 = u(x + offset_x + bar_width)
        y1 = u(y + height)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=u(1.3), fill=white)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    master = render(1024)
    master.resize((512, 512), Image.Resampling.LANCZOS).save(BUILD_DIR / "icon.png")
    master.resize((256, 256), Image.Resampling.LANCZOS).save(BUILD_DIR / "icon-256.png")

    ico_sizes = [(16, 16), (20, 20), (24, 24), (32, 32), (40, 40), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(BUILD_DIR / "icon.ico", format="ICO", sizes=ico_sizes)
    print(f"icon written: {BUILD_DIR / 'icon.ico'}")


if __name__ == "__main__":
    main()