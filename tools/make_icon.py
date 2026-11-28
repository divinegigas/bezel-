#!/usr/bin/env python3
"""Generate the app icon (SVG + PNGs) into bezel_builder/gui/assets/."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "bezel_builder" / "gui" / "assets"

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#1d2230"/><stop offset="1" stop-color="#0b0d12"/>
    </linearGradient>
    <linearGradient id="frame" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#9b82ff"/><stop offset="1" stop-color="#5a3df0"/>
    </linearGradient>
    <linearGradient id="screen" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#1b1446"/><stop offset="0.62" stop-color="#7a2a7a"/>
      <stop offset="0.62" stop-color="#0c0620"/><stop offset="1" stop-color="#0c0620"/>
    </linearGradient>
  </defs>
  <rect x="16" y="16" width="480" height="480" rx="108" fill="url(#bg)"/>
  <rect x="64" y="120" width="384" height="272" rx="44" fill="url(#frame)"/>
  <rect x="120" y="148" width="272" height="216" rx="26" fill="url(#screen)"/>
  <circle cx="256" cy="286" r="46" fill="#ffb35c"/>
  <rect x="120" y="282" width="272" height="82" fill="#0c0620"/>
  <path d="M120 300 H392 M120 322 H392 M120 350 H392 M256 282 L256 364 M210 282 L170 364 M302 282 L342 364"
        stroke="#e04fe0" stroke-width="5" fill="none"/>
  <circle cx="92" cy="256" r="10" fill="#3ddc97"/>
  <circle cx="420" cy="256" r="10" fill="#4cc9f0"/>
</svg>
"""


def render(size: int) -> Image.Image:
    s = size / 512
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bg = Image.new("RGBA", (size, size))
    g = ImageDraw.Draw(bg)
    for y in range(size):
        t = y / size
        g.line([(0, y), (size, y)], fill=(int(29 - 18 * t), int(34 - 21 * t), int(48 - 30 * t), 255))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([16 * s, 16 * s, 496 * s, 496 * s], radius=108 * s, fill=255)
    im.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(im)
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle([64 * s, 120 * s, 448 * s, 392 * s], radius=44 * s,
                                           fill=(124, 92, 255, 150))
    im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(18 * s)))
    d.rounded_rectangle([64 * s, 120 * s, 448 * s, 392 * s], radius=44 * s, fill=(118, 88, 250, 255))
    scr = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(scr)
    top, hor, bot = 148 * s, 282 * s, 364 * s
    for y in range(int(top), int(hor)):
        t = (y - top) / (hor - top)
        sd.line([(120 * s, y), (392 * s, y)], fill=(int(27 + 95 * t), int(20 + 22 * t), int(70 + 52 * (1 - t) + 20), 255))
    sd.ellipse([210 * s, 240 * s, 302 * s, 332 * s], fill=(255, 179, 92, 255))
    sd.rectangle([120 * s, hor, 392 * s, bot], fill=(12, 6, 32, 255))
    w = max(1, int(5 * s))
    for y in (300, 322, 350):
        sd.line([(120 * s, y * s), (392 * s, y * s)], fill=(224, 79, 224, 255), width=w)
    for x0, x1 in ((256, 256), (210, 170), (302, 342)):
        sd.line([(x0 * s, hor), (x1 * s, bot)], fill=(224, 79, 224, 255), width=w)
    smask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(smask).rounded_rectangle([120 * s, 148 * s, 392 * s, 364 * s], radius=26 * s, fill=255)
    im.paste(scr, (0, 0), smask)
    d.ellipse([82 * s, 246 * s, 102 * s, 266 * s], fill=(61, 220, 151, 255))
    d.ellipse([410 * s, 246 * s, 430 * s, 266 * s], fill=(76, 201, 240, 255))
    return im


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(SVG)
    big = render(1024).resize((512, 512), Image.LANCZOS)
    big.save(OUT / "icon.png")
    for n in (256, 128, 64):
        big.resize((n, n), Image.LANCZOS).save(OUT / f"icon-{n}.png")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
