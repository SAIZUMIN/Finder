from pathlib import Path

from PIL import Image


ICON_ICO_PATH = Path(__file__).with_name("icon.ico")
ICON_PNG_PATH = Path(__file__).with_name("icon.png")


def render_icon(size: int = 256) -> Image.Image:
    """Load the Finder magnifying-glass icon and resize cleanly to size x size."""
    if ICON_PNG_PATH.exists():
        with Image.open(ICON_PNG_PATH) as im:
            return im.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    return Image.new("RGBA", (size, size), (255, 255, 255, 255))


def ensure_icons() -> tuple[Path, Path]:
    """Return paths to finder/icon.ico and finder/icon.png."""
    if not ICON_PNG_PATH.exists() or not ICON_ICO_PATH.exists():
        img = render_icon(256)
        img.save(ICON_PNG_PATH, format="PNG")
        img.save(
            ICON_ICO_PATH,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    return ICON_ICO_PATH, ICON_PNG_PATH
