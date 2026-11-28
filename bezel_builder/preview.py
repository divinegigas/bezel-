"""Preview compositing: a sample game screen framed by a bezel, exactly as the emulator will.

The sample is drawn where the chosen fit mode puts the game (see geometry.game_rect_on_screen),
and the bezel is drawn where the emulator puts the overlay, so the preview shows real framing,
including the crop that adaptive mode applies to the bezel's outer edge.
"""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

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


def _edge_color(im: Image.Image, box) -> tuple[int, int, int]:
    """The most vibrant colour in a region of an RGBA image (top saturation x brightness pixels),
    or a deep indigo when the art there is colourless."""
    import colorsys
    raw = im.crop(box).resize((32, 32), Image.BOX).convert("RGBA").tobytes()
    scored = []
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
        if a < 128:
            continue
        h, sat, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        scored.append((sat * v, r, g, b))
    if not scored:
        return (52, 40, 120)
    scored.sort(reverse=True)
    top = scored[: max(1, len(scored) // 8)]
    if top[0][0] < 0.12:
        return (52, 40, 120)
    n = len(top)
    return (sum(t[1] for t in top) // n, sum(t[2] for t in top) // n, sum(t[3] for t in top) // n)


def ambient_screen(size: tuple[int, int], left: tuple[int, int, int], right: tuple[int, int, int],
                   tint: float = 0.25) -> Image.Image:
    """A CRT 'screen at rest': dark glass with a hint of the bezel's own colours, scanlines,
    a soft reflection and a vignette."""
    w, h = size
    base_top, base_bot = (30, 32, 60), (10, 11, 22)
    grad = Image.new("RGB", (1, 2))
    grad.putpixel((0, 0), base_top)
    grad.putpixel((0, 1), base_bot)
    im = grad.resize((w, h), Image.BILINEAR)
    side = Image.new("RGB", (2, 1))
    side.putpixel((0, 0), left)
    side.putpixel((1, 0), right)
    side = ImageEnhance.Brightness(ImageEnhance.Color(side.resize((w, h), Image.BILINEAR)).enhance(1.5)).enhance(0.55)
    im = Image.blend(im, side, tint)
    sheen = Image.new("L", (w, h), 0)
    ImageDraw.Draw(sheen).polygon([(0, 0), (w * 0.55, 0), (w * 0.18, h * 0.8), (0, h * 0.8)], fill=30)
    sheen = sheen.filter(ImageFilter.GaussianBlur(radius=max(6, w // 10)))
    im = Image.composite(Image.new("RGB", (w, h), (225, 232, 255)), im, sheen)
    d = ImageDraw.Draw(im, "RGBA")
    for y in range(0, h, 3):
        d.line([(0, y), (w, y)], fill=(0, 0, 0, 50))
    vig = Image.new("L", (w, h), 0)
    ImageDraw.Draw(vig).ellipse([-w * 0.2, -h * 0.3, w * 1.2, h * 1.3], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(radius=max(4, w // 7)))
    return Image.composite(im, Image.new("RGB", (w, h), (3, 4, 7)), vig)


def thumbnail(bezel_png: Path, size: tuple[int, int] = (400, 225)) -> Image.Image:
    """Card thumbnail: the bezel framing an 'ambient' screen tinted from its own artwork."""
    w, h = size
    with Image.open(bezel_png) as b:
        b = b.convert("RGBA")
        b.thumbnail(size, Image.LANCZOS)
    bw, bh = b.size
    left = _edge_color(b, (0, 0, max(1, bw // 7), bh))
    right = _edge_color(b, (bw - max(1, bw // 7), 0, bw, bh))
    out = ambient_screen(size, left, right).convert("RGBA")
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    layer.paste(b, ((w - bw) // 2, (h - bh) // 2))
    out.alpha_composite(layer)
    return out.convert("RGB")
