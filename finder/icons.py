from pathlib import Path

from PIL import Image, ImageDraw


ICON_ICO_PATH = Path(__file__).with_name("icon.ico")
ICON_PNG_PATH = Path(__file__).with_name("icon.png")


def render_icon(size: int = 256) -> Image.Image:
    """Render a supersampled, anti-aliased Finder magnifying-glass icon."""
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded squircle background with subtle vertical gradient
    pad = int(s * 0.06)
    rad = int(s * 0.24)
    bg = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(bg)
    for y in range(pad, s - pad):
        t = (y - pad) / max(1, (s - 2 * pad))
        r = int(13 + t * 14)
        g = int(20 + t * 34)
        b = int(38 + t * 82)
        bg_draw.line([(pad, y), (s - pad, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (pad, pad, s - pad, s - pad), radius=rad, fill=255
    )
    img.paste(bg, (0, 0), mask)

    # Subtle cyan/blue border ring
    draw.rounded_rectangle(
        (pad, pad, s - pad, s - pad),
        radius=rad,
        outline=(56, 189, 248, 170),
        width=max(4, int(s * 0.025)),
    )

    # Magnifying glass lens
    cx, cy = int(s * 0.43), int(s * 0.43)
    lr = int(s * 0.22)
    ring_w = max(6, int(s * 0.065))
    draw.ellipse(
        (cx - lr, cy - lr, cx + lr, cy + lr),
        fill=(56, 189, 248, 42),
        outline=(241, 245, 249, 255),
        width=ring_w,
    )

    # Inner lens highlight arc
    hl_r = int(lr * 0.68)
    draw.arc(
        (cx - hl_r, cy - hl_r, cx + hl_r, cy + hl_r),
        start=200,
        end=265,
        fill=(186, 230, 253, 210),
        width=max(3, int(s * 0.02)),
    )

    # 4-point smart-search sparkle inside lens
    sp_r = int(lr * 0.42)
    sp_in = int(sp_r * 0.28)
    sparkle = [
        (cx, cy - sp_r),
        (cx + sp_in, cy - sp_in),
        (cx + sp_r, cy),
        (cx + sp_in, cy + sp_in),
        (cx, cy + sp_r),
        (cx - sp_in, cy + sp_in),
        (cx - sp_r, cy),
        (cx - sp_in, cy - sp_in),
    ]
    draw.polygon(sparkle, fill=(56, 189, 248, 245))

    # Handle with cyan accent tip
    hx0, hy0 = int(cx + lr * 0.72), int(cy + lr * 0.72)
    hx1, hy1 = int(s * 0.78), int(s * 0.78)
    hw = max(8, int(s * 0.075))
    draw.line((hx0, hy0, hx1, hy1), fill=(56, 189, 248, 255), width=hw)
    hx_mid, hy_mid = int((hx0 + hx1) * 0.55), int((hy0 + hy1) * 0.55)
    draw.line((hx0, hy0, hx_mid, hy_mid), fill=(241, 245, 249, 255), width=hw)

    # Rounded caps on handle
    cap_r = hw // 2
    draw.ellipse((hx0 - cap_r, hy0 - cap_r, hx0 + cap_r, hy0 + cap_r), fill=(241, 245, 249, 255))
    draw.ellipse((hx1 - cap_r, hy1 - cap_r, hx1 + cap_r, hy1 + cap_r), fill=(56, 189, 248, 255))

    return img.resize((size, size), Image.Resampling.LANCZOS)


def ensure_icons() -> tuple[Path, Path]:
    """Ensure finder/icon.ico and finder/icon.png exist on disk."""
    if not ICON_PNG_PATH.exists() or not ICON_ICO_PATH.exists():
        img = render_icon(256)
        img.save(ICON_PNG_PATH, format="PNG")
        img.save(
            ICON_ICO_PATH,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    return ICON_ICO_PATH, ICON_PNG_PATH
