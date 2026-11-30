#!/usr/bin/env python3
"""Makes the Steam library art for the "Add to Steam" shortcut from OpenD2K's own preview
renders (3D mode, redesign art pack: CC BY-NC-SA 4.0; never the watermarked shots of the
original 1998 art) and the Play font (SIL OFL).

    python3 packaging/make-steam-art.py OPEND2K_SOURCE_DIR

Writes crates/gui/assets/steam/: capsule.png (600x900, library), wide.png (920x430),
hero.png (1920x620, library header), logo.png (transparent, over the hero), icon.png.
Needs Pillow.
"""
import sys
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("../opend2k")
PREV = SRC / "assets/previews"
OUT = ROOT / "crates/gui/assets/steam"
FONT_BOLD = ROOT / "crates/gui/assets/fonts/Play-Bold.ttf"
FONT = ROOT / "crates/gui/assets/fonts/Play-Regular.ttf"

BATTLE = "preview-a8dae8d39df7f68b.png"  # 3D battle, explosions
BASE = "preview-d3f7eb98c4fd1622.png"    # 3D base
CLIFF = "preview-b8c94465fbc99cf0.png"   # 3D terrain, burning cliff

SPICE = (227, 139, 45)
SAND = (238, 226, 202)
INK = (22, 18, 15)


def shot(name):
    im = Image.open(PREV / name).convert("RGB")
    w, h = im.size
    return im.crop((0, 22, w, h))  # drop the top status bar


def cover(im, size, focus=(0.5, 0.5)):
    """Scale to cover `size`, cropping around `focus` (fractions)."""
    tw, th = size
    s = max(tw / im.width, th / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x = min(max(0, round(im.width * focus[0] - tw / 2)), im.width - tw)
    y = min(max(0, round(im.height * focus[1] - th / 2)), im.height - th)
    return im.crop((x, y, x + tw, y + th))


def grade(im, blur=0.0, dark=0.85):
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    im = ImageEnhance.Contrast(im).enhance(1.12)
    im = ImageEnhance.Color(im).enhance(1.15)
    return ImageEnhance.Brightness(im).enhance(dark)


def shade(im, top=0, bottom=0, left=0, right=0, vignette=0.35):
    """Gradients to the dark ink colour from the given edges (0..255 strength) plus a vignette."""
    w, h = im.size
    mask = Image.new("L", (w, h), 0)
    px = ImageDraw.Draw(mask)
    for y in range(h):
        a = 0
        if bottom:
            a = max(a, int(bottom * max(0, (y / h - 0.35) / 0.65) ** 1.4))
        if top:
            a = max(a, int(top * max(0, (1 - y / h - 0.55) / 0.45) ** 1.4))
        px.line([(0, y), (w, y)], fill=a)
    if left or right:
        side = Image.new("L", (w, h), 0)
        sp = ImageDraw.Draw(side)
        for x in range(w):
            a = 0
            if left:
                a = max(a, int(left * max(0, (1 - x / w - 0.35) / 0.65) ** 1.2))
            if right:
                a = max(a, int(right * max(0, (x / w - 0.35) / 0.65) ** 1.2))
            sp.line([(x, 0), (x, h)], fill=a)
        mask = ImageChops.lighter(mask, side)
    im = Image.composite(Image.new("RGB", (w, h), INK), im, mask)
    if vignette:
        v = Image.new("L", (w, h), 0)
        ImageDraw.Draw(v).ellipse((-w * 0.25, -h * 0.25, w * 1.25, h * 1.25), fill=255)
        v = v.filter(ImageFilter.GaussianBlur(min(w, h) / 6))
        dark = ImageEnhance.Brightness(im).enhance(1 - vignette)
        im = Image.composite(im, dark, v)
    return im


def title(draw_on, xy, size, anchor="la", sub=True, sub_size=None):
    """'DUNE 2000' in spice with a dark shadow, and 'OPEND2K' under it."""
    layer = Image.new("RGBA", draw_on.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = ImageFont.truetype(str(FONT_BOLD), size)
    x, y = xy
    d.text((x, y), "DUNE 2000", font=f, fill=SPICE + (255,), anchor=anchor, stroke_width=max(2, size // 28), stroke_fill=INK + (255,))
    bbox = d.textbbox((x, y), "DUNE 2000", font=f, anchor=anchor)
    if sub:
        fs = ImageFont.truetype(str(FONT_BOLD), sub_size or max(14, size // 4))
        sx = bbox[0] + 4 if anchor[0] == "l" else (bbox[0] + bbox[2]) // 2
        sa = "la" if anchor[0] == "l" else "ma"
        d.text((sx, bbox[3] + size // 6), "O P E N D 2 K", font=fs, fill=SAND + (235,), anchor=sa, stroke_width=1, stroke_fill=INK + (200,))
    shadow = layer.split()[3].filter(ImageFilter.GaussianBlur(size / 10))
    sh = Image.new("RGBA", layer.size, INK + (0,))
    sh.putalpha(shadow.point(lambda v: int(v * 0.85)))
    out = draw_on.convert("RGBA")
    out.alpha_composite(sh)
    out.alpha_composite(layer)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    battle, base, cliff = shot(BATTLE), shot(BASE), shot(CLIFF)

    # Library capsule 600x900: the base, title at the bottom.
    cap = grade(cover(base, (600, 900), (0.42, 0.5)), blur=0.6)
    cap = shade(cap, bottom=250, top=120)
    cap = title(cap, (300, 690), 104, anchor="ma", sub_size=30)
    cap.convert("RGB").save(OUT / "capsule.png", optimize=True)

    # Wide capsule 920x430: the battle, title left.
    wide = grade(cover(battle, (920, 430), (0.6, 0.5)), blur=0.5)
    wide = shade(wide, left=235, bottom=120)
    wide = title(wide, (48, 150), 92, sub_size=26)
    wide.convert("RGB").save(OUT / "wide.png", optimize=True)

    # Hero 1920x620 (the logo is drawn over it by Steam): the burning cliff, softened.
    hero = grade(cover(cliff, (1920, 620), (0.55, 0.55)), blur=2.2, dark=0.8)
    hero = shade(hero, bottom=150, left=160, vignette=0.3)
    hero.convert("RGB").save(OUT / "hero.png", optimize=True)

    # Logo (transparent).
    logo = title(Image.new("RGBA", (1100, 330), (0, 0, 0, 0)), (550, 40), 190, anchor="ma", sub_size=52)
    logo = logo.crop(logo.getbbox())
    logo.save(OUT / "logo.png", optimize=True)

    Image.open(ROOT / "crates/gui/assets/icon.png").save(OUT / "icon.png", optimize=True)
    for p in sorted(OUT.glob("*.png")):
        print(p.relative_to(ROOT), Image.open(p).size, p.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
