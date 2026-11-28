"""Preview compositing: a sample game screen framed by a bezel, exactly as the emulator will.

The sample is drawn where the chosen fit mode puts the game (see geometry.game_rect_on_screen),
and the bezel is drawn where the emulator puts the overlay, so the preview shows real framing,
including the crop that adaptive mode applies to the bezel's outer edge.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import geometry


def sample_screen(w: int = 320, h: int = 240) -> Image.Image:
    """A synthwave-ish 240p scene with a grid and sun, so framing and edges are easy to judge."""
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    horizon = int(h * 0.62)
    for y in range(horizon):
        t = y / horizon
        d.line([(0, y), (w, y)], fill=(int(20 + 90 * t), int(10 + 20 * t), int(60 + 80 * (1 - t))))
    cx, r = w // 2, int(h * 0.2)
    for y in range(horizon - r, horizon):
        dy = horizon - y
        if (dy // 3) % 3 == 2 and dy < r * 0.7:
            continue
        half = int(math.sqrt(max(0, r * r - (y - (horizon - r * 0.15)) ** 2)))
        t = (y - (horizon - r)) / r
        d.line([(cx - half, y), (cx + half, y)], fill=(255, int(210 - 120 * t), int(80 + 60 * t)))
    d.rectangle([0, horizon, w, h], fill=(12, 6, 30))
    for i in range(-12, 13):
        d.line([(cx + i * 6, horizon), (cx + i * 60, h)], fill=(220, 60, 220))
    y, step = horizon, 2.0
    while y < h:
        d.line([(0, int(y)), (w, int(y))], fill=(220, 60, 220))
        step *= 1.35
        y += step
    for x0, hh in ((10, 30), (40, 18), (w - 60, 26), (w - 25, 14)):
        d.polygon([(x0 - 30, horizon), (x0, horizon - hh), (x0 + 30, horizon)], fill=(40, 20, 70))
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 255, 255))
    d.rectangle([6, 6, 70, 16], fill=(0, 0, 0))
    d.text((9, 6), "1P 012300", fill=(255, 255, 120))
    return im


def composite(bezel_png: Path | None, hole: geometry.Hole | None, fit: str = "adaptive",
              screen: tuple[int, int] = (1280, 720), sample: Image.Image | None = None) -> Image.Image:
    sw, sh = screen
    out = Image.new("RGB", (sw, sh), (0, 0, 0))
    sample = sample or sample_screen()
    if bezel_png is None or hole is None:
        # no bezel: the game alone at 4:3, black bars
        gw = int(sh * 4 / 3)
        out.paste(sample.resize((gw, sh), Image.NEAREST), ((sw - gw) // 2, 0))
        return out
    game, ov = geometry.game_rect_on_screen(hole, fit, screen)
    gx, gy, gw, gh = (int(round(v)) for v in game)
    if gw > 0 and gh > 0:
        out.paste(sample.resize((gw, gh), Image.NEAREST), (gx, gy))
    with Image.open(bezel_png) as b:
        b = b.convert("RGBA")
        ox, oy, ow, oh = ov
        b = b.resize((max(1, int(round(ow))), max(1, int(round(oh)))), Image.LANCZOS)
        layer = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        layer.paste(b, (int(round(ox)), int(round(oy))))
    out = out.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")


def thumbnail(bezel_png: Path, size: tuple[int, int] = (400, 225)) -> Image.Image:
    """Card thumbnail: the bezel over a dark, softly lit 'screen'."""
    w, h = size
    bg = Image.new("RGB", size, (10, 12, 16))
    glow = Image.new("RGB", size, (10, 12, 16))
    d = ImageDraw.Draw(glow)
    d.ellipse([w * 0.25, h * 0.2, w * 0.75, h * 0.8], fill=(38, 34, 70))
    bg = glow.filter(ImageFilter.GaussianBlur(radius=w / 10))
    with Image.open(bezel_png) as b:
        b = b.convert("RGBA")
        b.thumbnail(size, Image.LANCZOS)
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        layer.paste(b, ((w - b.width) // 2, (h - b.height) // 2))
    out = bg.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")
