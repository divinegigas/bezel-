"""Bezel geometry: find the transparent "screen" hole, and turn it into emulator settings.

See docs/RESEARCH.md: RetroArch "adaptive" fit scales the overlay (about the screen centre)
so its hole lands on a full-height, centred game image; this is independent of output
resolution. "Exact" fit sets a pixel custom viewport for one resolution. DuckStation takes
the hole rect in image pixels and handles any resolution itself.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

ALPHA_THRESHOLD = 16


@dataclass(frozen=True)
class Hole:
    img_w: int
    img_h: int
    x0: int   # inclusive
    y0: int
    x1: int   # exclusive
    y1: int
    detected: bool = True

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def aspect(self) -> float:
        return self.w / self.h

    @classmethod
    def default(cls, img_w: int = 1920, img_h: int = 1080, aspect: float = 4 / 3) -> "Hole":
        w = round(img_h * aspect)
        x0 = (img_w - w) // 2
        return cls(img_w, img_h, x0, 0, x0 + w, img_h, detected=False)


def _span(values, centre: int) -> tuple[int, int] | None:
    if values[centre] >= ALPHA_THRESHOLD:
        return None
    lo = centre
    while lo > 0 and values[lo - 1] < ALPHA_THRESHOLD:
        lo -= 1
    hi = centre
    while hi < len(values) - 1 and values[hi + 1] < ALPHA_THRESHOLD:
        hi += 1
    return lo, hi + 1


def detect_hole(img: Image.Image) -> Hole:
    """Bounding box of the transparent region around the image centre.

    Spans are measured on several rows/columns through the middle half of the image and the
    median taken, so rounded CRT corners and small decorations don't skew the result.
    """
    w, h = img.size
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    a = img.getchannel("A")
    rows, cols = [], []
    for f in (0.35, 0.42, 0.5, 0.58, 0.65):
        y = min(h - 1, int(h * f))
        x = min(w - 1, int(w * f))
        r = _span(a.crop((0, y, w, y + 1)).tobytes(), w // 2)
        c = _span(a.crop((x, 0, x + 1, h)).tobytes(), h // 2)
        if r:
            rows.append(r)
        if c:
            cols.append(c)
    if len(rows) < 3 or len(cols) < 3:
        return Hole.default(w, h)

    def med(vals):
        vals = sorted(vals)
        return vals[len(vals) // 2]
    x0, x1 = med([r[0] for r in rows]), med([r[1] for r in rows])
    y0, y1 = med([c[0] for c in cols]), med([c[1] for c in cols])
    if (x1 - x0) < w * 0.2 or (y1 - y0) < h * 0.2:
        return Hole.default(w, h)
    return Hole(w, h, x0, y0, x1, y1)


class HoleCache:
    """Hole detection results keyed by file content hash, persisted as JSON."""

    def __init__(self, path: Path | None):
        self.path = path
        self._d: dict[str, dict] = {}
        self._lock = threading.Lock()
        if path and path.is_file():
            try:
                self._d = json.loads(path.read_text())
            except (OSError, ValueError):
                self._d = {}

    def get(self, png: Path) -> Hole:
        data = Path(png).read_bytes()
        key = hashlib.sha1(data).hexdigest()[:16]
        with self._lock:
            if key in self._d:
                return Hole(**self._d[key])
        with Image.open(png) as im:
            hole = detect_hole(im)
        with self._lock:
            self._d[key] = asdict(hole)
        return hole

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self.path.write_text(json.dumps(self._d))


# ----------------------------------------------------------------- RetroArch

def _f(v: float) -> str:
    return f"{v + 0.0:.6f}".replace("-0.000000", "0.000000")


def retroarch_adaptive(hole: Hole, screen_aspect: float | None = None) -> dict[str, str]:
    """Resolution-independent: game drawn full-height at the hole's aspect; overlay scaled to fit.

    RetroArch scales a full-screen overlay about (0.5, 0.5) and adds offsets in normalized
    screen units, with the Y offset sign inverted (input_overlay.c). A full-screen overlay is
    stretched to the screen, so on a screen whose shape differs from the bezel art (16:10 Steam
    Deck, ultrawide) ``input_overlay_aspect_adjust_landscape`` counter-stretches it: the bezel
    keeps its true proportions (height-fit, centred) and the hole still lands on the game.
    """
    s = hole.img_h / hole.h
    cx = (hole.x0 + hole.x1) / 2 / hole.img_w
    cy = (hole.y0 + hole.y1) / 2 / hole.img_h
    rx = 1.0
    if screen_aspect and abs(screen_aspect - hole.img_w / hole.img_h) > 0.01:
        rx = (hole.img_w / hole.img_h) / screen_aspect     # overlay width / screen width, height-fit
    adjust = (rx - 1.0) if rx >= 1.0 else -(1.0 / rx - 1.0)
    return {
        "aspect_ratio_index": "20",                 # ASPECT_RATIO_CONFIG
        "video_aspect_ratio": _f(hole.w / hole.h),   # assumes square pixels in the bezel art
        "input_overlay_scale_landscape": _f(s),
        "input_overlay_aspect_adjust_landscape": _f(adjust),
        "input_overlay_x_offset_landscape": _f(-(cx - 0.5) * s * rx),
        "input_overlay_y_offset_landscape": _f((cy - 0.5) * s),
    }


def retroarch_exact(hole: Hole, res: tuple[int, int]) -> dict[str, str]:
    """Pixel custom viewport for one output resolution; overlay drawn unscaled."""
    rw, rh = res
    kx, ky = rw / hole.img_w, rh / hole.img_h
    return {
        "aspect_ratio_index": "23",                 # ASPECT_RATIO_CUSTOM
        "custom_viewport_x": str(round(hole.x0 * kx)),
        "custom_viewport_y": str(round(hole.y0 * ky)),
        "custom_viewport_width": str(round(hole.w * kx)),
        "custom_viewport_height": str(round(hole.h * ky)),
        "input_overlay_scale_landscape": _f(1.0),
        "input_overlay_x_offset_landscape": _f(0.0),
        "input_overlay_y_offset_landscape": _f(0.0),
    }


def game_rect_on_screen(hole: Hole, fit: str, screen: tuple[int, int] = (1920, 1080)) -> tuple[
        tuple[float, float, float, float], tuple[float, float, float, float]]:
    """Where the game image and the overlay end up on screen (for previews).

    Returns (game_rect, overlay_rect) as (x, y, w, h) in screen pixels.
    """
    sw, sh = screen
    if fit == "exact":
        kx, ky = sw / hole.img_w, sh / hole.img_h
        return (hole.x0 * kx, hole.y0 * ky, hole.w * kx, hole.h * ky), (0, 0, sw, sh)
    v = retroarch_adaptive(hole, sw / sh)
    gw = sh * hole.aspect
    game = ((sw - gw) / 2, 0, gw, sh)
    s = float(v["input_overlay_scale_landscape"])
    a = float(v["input_overlay_aspect_adjust_landscape"])
    xs = s * (a + 1.0) if a >= 0 else s / (1.0 - a)
    ow, oh = sw * xs, sh * s
    ox = sw / 2 - ow / 2 + float(v["input_overlay_x_offset_landscape"]) * sw
    oy = sh / 2 - oh / 2 - float(v["input_overlay_y_offset_landscape"]) * sh
    return game, (ox, oy, ow, oh)


# ----------------------------------------------------------------- DuckStation

def duckstation_rect(hole: Hole) -> dict[str, str]:
    """``[BorderOverlay]`` display rect, in the image's own pixel coordinates."""
    return {"DisplayStartX": str(hole.x0), "DisplayStartY": str(hole.y0),
            "DisplayEndX": str(hole.x1), "DisplayEndY": str(hole.y1)}
