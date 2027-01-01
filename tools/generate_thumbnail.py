#!/usr/bin/env python3
"""Generate the 1024x1024 Stellaris Workshop / launcher thumbnail.

The artwork is procedural: a deep-space background, a gold "civic appointments"
seal with a balance scale, and plus/minus tokens for adding and removing civics.
It uses only fonts installed with Windows (Microsoft YaHei and Bahnschrift) and
Pillow + NumPy, so it can be regenerated without any external assets.

Usage:
    python tools/generate_thumbnail.py
    python tools/generate_thumbnail.py --out thumbnail.png
"""
from __future__ import annotations

import argparse
import math
import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
MOD_ROOT = HERE.parent
SIZE = 1024

FONT_BOLD_CN = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_CN = r"C:\Windows\Fonts\msyh.ttc"
FONT_LATIN = r"C:\Windows\Fonts\bahnschrift.ttf"

GOLD = (211, 170, 95)
GOLD_LIGHT = (242, 219, 166)
GOLD_DARK = (137, 104, 53)
TEAL = (81, 148, 151)
PALE = (233, 226, 207)
MUTED = (148, 174, 181)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size=size)


def smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def make_background() -> Image.Image:
    """Deep navy space with teal/gold nebula glows, stars and orbital arcs."""
    rng = random.Random(413062)
    y, x = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    t = (y / (SIZE - 1))[..., None]
    top = np.array([7, 16, 27], dtype=np.float32)
    bottom = np.array([3, 8, 14], dtype=np.float32)
    arr = top * (1.0 - t) + bottom * t

    def glow(cx: float, cy: float, sigma: float, color: tuple[int, int, int], strength: float) -> None:
        nonlocal arr
        g = np.exp(-(((x - cx) ** 2 + (y - cy) ** 2) / (2.0 * sigma * sigma)))
        arr += g[..., None] * np.array(color, dtype=np.float32) * strength

    # Broad cold glows keep the centre readable while the edges stay dark.
    glow(770, 240, 360, (18, 89, 103), 0.52)
    glow(180, 350, 330, (133, 83, 37), 0.25)
    glow(520, 780, 500, (30, 42, 92), 0.25)
    glow(250, 120, 290, (24, 70, 126), 0.18)
    # Fine grain breaks up banding in the large gradients.
    noise = np.random.default_rng(41).normal(0.0, 1.35, size=(SIZE, SIZE, 1)).astype(np.float32)
    arr += noise

    # Vignette.
    dx = (x - SIZE / 2.0) / (SIZE / 2.0)
    dy = (y - SIZE / 2.0) / (SIZE / 2.0)
    r = np.sqrt(dx * dx + dy * dy)
    arr *= (1.0 - 0.38 * smoothstep(0.45, 1.18, r))[..., None]
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    base = Image.fromarray(arr, "RGB").convert("RGBA")

    # Orbital arcs behind the seal.
    arcs = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ad = ImageDraw.Draw(arcs)
    c = (512, 340)
    for radius, start, end, color, width in (
        (298, 196, 338, (80, 152, 154, 34), 1),
        (298, 20, 160, (209, 170, 95, 30), 1),
        (358, 225, 325, (192, 163, 105, 25), 1),
        (416, 28, 118, (70, 144, 153, 25), 1),
        (416, 205, 305, (70, 144, 153, 25), 1),
    ):
        bbox = (c[0] - radius, c[1] - radius, c[0] + radius, c[1] + radius)
        ad.arc(bbox, start=start, end=end, fill=color, width=width)
    # A few dotted markers on the largest orbit.
    for angle in (14, 52, 118, 170, 212, 268, 320):
        rad = math.radians(angle)
        px, py = c[0] + 416 * math.cos(rad), c[1] + 416 * math.sin(rad)
        ad.ellipse((px - 2.2, py - 2.2, px + 2.2, py + 2.2), fill=(196, 166, 105, 95))
    base = Image.alpha_composite(base, arcs)

    # Stars.  Most are tiny and cool; a few warm ones add depth.
    stars = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(stars)
    for _ in range(540):
        sx = rng.randrange(3, SIZE - 3)
        sy = rng.randrange(3, SIZE - 3)
        # Denser near the upper nebula, still sparse near the title.
        if rng.random() < 0.22 and sy > 640:
            continue
        band = rng.random()
        if band < 0.72:
            rad = rng.uniform(0.45, 1.05)
            alpha = rng.randrange(32, 120)
        elif band < 0.96:
            rad = rng.uniform(1.05, 1.85)
            alpha = rng.randrange(80, 180)
        else:
            rad = rng.uniform(1.9, 2.7)
            alpha = rng.randrange(125, 225)
        warm = rng.random() < 0.28
        col = (255, 226, 174) if warm else (188, 226, 249)
        sd.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=col + (alpha,))
    # A handful of brighter compass-like stars with thin cross flares.
    for sx, sy, rad, alpha in ((122, 182, 2.4, 190), (882, 392, 2.7, 195), (744, 608, 2.2, 160), (202, 636, 2.0, 145)):
        sd.ellipse((sx - rad, sy - rad, sx + rad, sy + rad), fill=(255, 236, 197, alpha))
        sd.line((sx - 11, sy, sx + 11, sy), fill=(240, 218, 174, 72), width=1)
        sd.line((sx, sy - 11, sx, sy + 11), fill=(240, 218, 174, 72), width=1)
    star_glow = stars.filter(ImageFilter.GaussianBlur(2.8))
    # Blurred copy for bloom, crisp copy on top.
    base = Image.alpha_composite(base, star_glow)
    base = Image.alpha_composite(base, stars)
    return base


def radial_disk(base: Image.Image, center: tuple[int, int], radius: int) -> None:
    """Paste a deep teal disk with a soft radial gradient."""
    c = radius
    y, x = np.mgrid[0:2 * c, 0:2 * c].astype(np.float32)
    d = np.sqrt((x - c + 0.5) ** 2 + (y - c + 0.5) ** 2) / float(radius)
    t = np.clip(d, 0.0, 1.0)[..., None]
    inner = np.array([19, 48, 58], dtype=np.float32)
    outer = np.array([4, 12, 20], dtype=np.float32)
    rgb = inner * (1.0 - t) + outer * t
    # A subtle warm lift near the lower edge (under the scales).
    lift = np.exp(-((x - c) ** 2 + (y - (c * 1.15)) ** 2) / (2.0 * (radius * 0.65) ** 2))
    rgb += lift[..., None] * np.array([25, 15, 4], dtype=np.float32)
    alpha = np.where(d <= 1.0, 255, 0).astype(np.uint8)
    arr = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), alpha])
    disk = Image.fromarray(arr, "RGBA")
    base.alpha_composite(disk, (center[0] - radius, center[1] - radius))


def draw_emblem(base: Image.Image) -> None:
    """Draw the gold seal, balance scales and add/remove medallions."""
    overlay = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    cx, cy = 512, 340
    outer = 204
    inner = 190

    # 72 compass ticks around the seal.  Every sixth tick is longer/brighter.
    for i in range(72):
        angle = math.radians(i * 5 - 90)
        major = i % 6 == 0
        r0 = 214 if major else 211
        r1 = 225 if major else 220
        x0, y0 = cx + r0 * math.cos(angle), cy + r0 * math.sin(angle)
        x1, y1 = cx + r1 * math.cos(angle), cy + r1 * math.sin(angle)
        d.line((x0, y0, x1, y1), fill=(214, 176, 104, 165 if major else 78), width=3 if major else 2)

    # Faint outer halo and double ring.
    d.ellipse((cx - outer - 5, cy - outer - 5, cx + outer + 5, cy + outer + 5),
              outline=(209, 170, 95, 55), width=8)
    d.ellipse((cx - outer, cy - outer, cx + outer, cy + outer),
              outline=(211, 170, 95, 240), width=4)
    d.ellipse((cx - inner, cy - inner, cx + inner, cy + inner),
              outline=(169, 131, 70, 180), width=2)
    d.ellipse((cx - inner + 9, cy - inner + 9, cx + inner - 9, cy + inner - 9),
              outline=(85, 114, 117, 70), width=1)

    # Compass star behind the scales.
    for radius, alpha in ((162, 20), (118, 22)):
        pts = []
        for i in range(16):
            ang = math.radians(i * 22.5 - 90)
            rr = radius if i % 4 == 0 else (radius * (0.38 if i % 2 else 0.74))
            pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
        d.polygon(pts, fill=(193, 164, 108, alpha))
    for angle in range(0, 360, 45):
        a = math.radians(angle)
        d.line((cx, cy, cx + 176 * math.cos(a), cy + 176 * math.sin(a)),
               fill=(199, 169, 110, 30), width=2)

    # Balance scales.
    gold = (214, 174, 98, 245)
    gold_soft = (191, 151, 83, 230)
    # Pillar and finial.
    d.line((cx, 258, cx, 463), fill=gold, width=10)
    d.ellipse((cx - 18, 229, cx + 18, 265), outline=gold, width=6)
    d.ellipse((cx - 8, 239, cx + 8, 255), fill=(236, 208, 146, 240))
    # Beam.
    beam_y = 308
    d.line((cx - 154, beam_y, cx + 154, beam_y), fill=gold, width=9)
    for ex in (cx - 154, cx + 154):
        d.ellipse((ex - 10, beam_y - 10, ex + 10, beam_y + 10), fill=(231, 199, 132, 255))
    # Suspension strings and shallow pans.
    for side in (-1, 1):
        pivot = cx + side * 154
        pan_cx = pivot
        top_y = beam_y + 8
        rim_y = 396
        left = pan_cx - 51
        right = pan_cx + 51
        d.line((pivot, top_y, left, rim_y), fill=gold_soft, width=3)
        d.line((pivot, top_y, right, rim_y), fill=gold_soft, width=3)
        # Bowl fill (parabolic approximation) then outline.
        bowl = []
        for k in range(21):
            u = -1.0 + 2.0 * k / 20.0
            bx = pan_cx + 51 * u
            by = rim_y + 24 * (1.0 - u * u)
            bowl.append((bx, by))
        poly = [(left, rim_y)] + bowl + [(right, rim_y)]
        d.polygon(poly, fill=(197, 156, 84, 58))
        d.line(bowl, fill=gold, width=5, joint="curve")
        d.line((left, rim_y, right, rim_y), fill=(242, 215, 157, 250), width=4)
    # Base.
    d.line((cx - 58, 463, cx + 58, 463), fill=gold, width=10)
    d.line((cx - 78, 478, cx + 78, 478), fill=gold_soft, width=6)
    d.ellipse((cx - 11, 452, cx + 11, 474), fill=(232, 202, 137, 240))
    # A small diamond on top of the pillar.
    dia = [(cx, 207), (cx + 9, 224), (cx, 241), (cx - 9, 224)]
    d.polygon(dia, fill=(236, 204, 136, 235))

    # Add / remove medallions at the lower sides of the seal.
    for side, symbol in ((-1, "plus"), (1, "minus")):
        mx, my = cx + side * 272, 470
        mr = 47
        # faint outer track
        d.ellipse((mx - mr - 9, my - mr - 9, mx + mr + 9, my + mr + 9),
                  outline=(193, 163, 105, 50), width=2)
        d.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=(5, 14, 23, 236))
        d.ellipse((mx - mr, my - mr, mx + mr, my + mr), outline=(211, 170, 95, 225), width=4)
        color = (239, 210, 147, 245)
        if symbol == "plus":
            d.line((mx - 22, my, mx + 22, my), fill=color, width=8)
            d.line((mx, my - 22, mx, my + 22), fill=color, width=8)
        else:
            d.line((mx - 22, my, mx + 22, my), fill=color, width=8)
        # tiny diamond above each medallion
        d.polygon([(mx, my - mr - 18), (mx + 5, my - mr - 11), (mx, my - mr - 4), (mx - 5, my - mr - 11)],
                  fill=(213, 176, 105, 180))

    # Soft shadow, then the crisp emblem.  Filled medallions are opaque so they
    # sit naturally in front of the starfield.
    shadow_alpha = overlay.getchannel("A").filter(ImageFilter.GaussianBlur(8))
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    shadow.putalpha(shadow_alpha.point(lambda p: int(p * 0.55)))
    shadow = ImageChops.offset(shadow, 0, 8)
    base.alpha_composite(shadow)
    base.alpha_composite(overlay)


def tracked_mask(size: tuple[int, int], text: str, fnt: ImageFont.FreeTypeFont, center: tuple[float, float], tracking: float) -> Image.Image:
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    widths = [fnt.getlength(ch) for ch in text]
    total = sum(widths) + tracking * max(0, len(text) - 1)
    x = center[0] - total / 2.0
    for ch, width in zip(text, widths):
        md.text((x, center[1]), ch, font=fnt, fill=255, anchor="lm")
        x += width + tracking
    return mask


def draw_tracked(base: Image.Image, text: str, fnt: ImageFont.FreeTypeFont, center: tuple[float, float],
                 fill: tuple[int, int, int, int], tracking: float) -> None:
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    mask = tracked_mask((SIZE, SIZE), text, fnt, center, tracking)
    layer.paste(Image.new("RGBA", (SIZE, SIZE), fill), (0, 0), mask)
    base.alpha_composite(layer)


def gradient_text(base: Image.Image, text: str, fnt: ImageFont.FreeTypeFont, center: tuple[float, float],
                  top_color: tuple[int, int, int], bottom_color: tuple[int, int, int], tracking: float) -> None:
    mask = tracked_mask((SIZE, SIZE), text, fnt, center, tracking)
    bbox = mask.getbbox()
    if bbox is None:
        return
    # Soft gold bloom, then a dark drop shadow.
    glow_mask = mask.filter(ImageFilter.GaussianBlur(22))
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    glow.putalpha(glow_mask.point(lambda p: int(p * 0.20)))
    glow.paste((226, 169, 73, 255), (0, 0), glow_mask)
    base.alpha_composite(glow)
    shadow_mask = ImageChops.offset(mask.filter(ImageFilter.GaussianBlur(9)), 0, 9)
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    shadow.putalpha(shadow_mask.point(lambda p: int(p * 0.72)))
    base.alpha_composite(shadow)

    # Vertical gold gradient restricted to the glyph bounding box.
    y0, y1 = bbox[1], bbox[3]
    ys = np.clip((np.arange(SIZE, dtype=np.float32) - y0) / max(1, y1 - y0), 0.0, 1.0)
    top = np.array(top_color, dtype=np.float32)
    bottom = np.array(bottom_color, dtype=np.float32)
    rows = top[None, :] * (1.0 - ys[:, None]) + bottom[None, :] * ys[:, None]
    rgb = np.repeat(rows[:, None, :], SIZE, axis=1).astype(np.uint8)
    alpha = np.array(mask, dtype=np.uint8)
    grad = Image.fromarray(np.dstack([rgb, alpha]), "RGBA")
    base.alpha_composite(grad)


def draw_frame_and_rules(base: Image.Image) -> None:
    overlay = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    # Double frame.
    d.rounded_rectangle((26, 26, SIZE - 27, SIZE - 27), radius=24, outline=(196, 158, 91, 145), width=2)
    d.rounded_rectangle((38, 38, SIZE - 39, SIZE - 39), radius=18, outline=(86, 132, 139, 60), width=1)
    # Corner accents.
    for sx, sy in ((52, 52), (SIZE - 53, 52), (52, SIZE - 53), (SIZE - 53, SIZE - 53)):
        d.ellipse((sx - 3, sy - 3, sx + 3, sy + 3), fill=(224, 193, 128, 170))
        d.line((sx - 12, sy, sx - 6, sy), fill=(224, 193, 128, 115), width=2)
        d.line((sx + 6, sy, sx + 12, sy), fill=(224, 193, 128, 115), width=2)
        d.line((sx, sy - 12, sx, sy - 6), fill=(224, 193, 128, 115), width=2)
        d.line((sx, sy + 6, sx, sy + 12), fill=(224, 193, 128, 115), width=2)
    # Divider under the subtitle.
    y = 902
    for x0, x1 in ((288, 444), (580, 736)):
        d.line((x0, y, x1, y), fill=(202, 166, 99, 80), width=2)
        d.ellipse((x0 - 3, y - 3, x0 + 3, y + 3), fill=(202, 166, 99, 150))
        d.ellipse((x1 - 3, y - 3, x1 + 3, y + 3), fill=(202, 166, 99, 150))
    d.polygon([(512, y - 9), (522, y), (512, y + 9), (502, y)], fill=(221, 186, 116, 210))
    d.ellipse((512 - 3, y - 3, 512 + 3, y + 3), fill=(7, 15, 24, 230))
    # Tiny stars flanking the top eyebrow.
    for sx in (173, 851):
        sy = 88
        d.polygon([(sx, sy - 9), (sx + 2.4, sy - 2.4), (sx + 9, sy), (sx + 2.4, sy + 2.4),
                   (sx, sy + 9), (sx - 2.4, sy + 2.4), (sx - 9, sy), (sx - 2.4, sy - 2.4)],
                  fill=(218, 180, 108, 180))
        d.ellipse((sx - 14, sy - 1, sx - 10, sy + 1), fill=(218, 180, 108, 110))
        d.ellipse((sx + 10, sy - 1, sx + 14, sy + 1), fill=(218, 180, 108, 110))
    base.alpha_composite(overlay)


def render() -> Image.Image:
    base = make_background()
    radial_disk(base, (512, 340), 186)
    draw_emblem(base)

    eyebrow = font(FONT_LATIN, 28)
    draw_tracked(base, "CIVIC APPOINTMENTS BUREAU", eyebrow, (512, 88), (214, 186, 127, 226), tracking=5.2)

    title_font = font(FONT_BOLD_CN, 168)
    gradient_text(base, "国是任免局", title_font, (512, 704), (255, 244, 219), (208, 165, 88), tracking=9.0)

    sub_font = font(FONT_CN, 38)
    draw_tracked(base, "国民理念 · 运行时任免", sub_font, (512, 842), (154, 193, 195, 235), tracking=4.4)

    draw_frame_and_rules(base)
    footer = font(FONT_LATIN, 20)
    draw_tracked(base, "CIVIC MANAGER  ·  STELLARIS 4.6", footer, (512, 946), (180, 162, 125, 214), tracking=4.0)
    return base.convert("RGB")


def main() -> int:
    ap = argparse.ArgumentParser(description="Regenerate the Civic Manager thumbnail")
    ap.add_argument("--out", default=str(MOD_ROOT / "thumbnail.png"))
    args = ap.parse_args()
    out = Path(args.out)
    img = render()
    out.parent.mkdir(parents=True, exist_ok=True)
    # optimize keeps the PNG compact without reducing the 1024x1024 resolution.
    img.save(out, "PNG", optimize=True)
    print(f"wrote {out} ({img.size[0]}x{img.size[1]}, {out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
