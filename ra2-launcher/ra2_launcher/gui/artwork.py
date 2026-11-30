"""Steam library artwork for the shortcut: Steam's cached RA2 art cropped to size, or drawn here.

Nothing is downloaded. When Steam has already cached the game's own artwork (it does for any game in your
library), that's used; anything missing is drawn in the launcher's style (no logos or trademarks).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QRadialGradient)

SIZES = {"portrait": (600, 900), "wide": (920, 430), "hero": (1920, 620), "logo": (1280, 400), "icon": (256, 256)}
ASSETS = Path(__file__).resolve().parent / "assets"


def ensure_app() -> None:
    """QPainter text needs a QGuiApplication; the CLI has none, so make an offscreen one."""
    if QGuiApplication.instance() is None:
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        ensure_app.app = QGuiApplication([])          # keep a reference


def png(img: QImage) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def _cover(src: QImage, w: int, h: int) -> QImage:
    """Scale to fill w x h, then crop the middle (keeps the top for tall art)."""
    s = src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = (s.width() - w) // 2
    y = (s.height() - h) // 2 if s.height() - h < h // 3 else 0
    return s.copy(x, y, w, h)


def _fit(src: QImage, w: int, h: int) -> QImage:
    out = QImage(w, h, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    s = src.scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    p = QPainter(out)
    p.drawImage((w - s.width()) // 2, (h - s.height()) // 2, s)
    p.end()
    return out


def _star(cx: float, cy: float, r: float) -> QPainterPath:
    import math
    path = QPainterPath()
    for i in range(10):
        rr = r if i % 2 == 0 else r * 0.42
        a = -math.pi / 2 + i * math.pi / 5
        pt = QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    return path


def _background(p: QPainter, w: int, h: int) -> None:
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#2a1f4d"))
    g.setColorAt(0.55, QColor("#14111f"))
    g.setColorAt(1, QColor("#0e1116"))
    p.fillRect(0, 0, w, h, g)
    rg = QRadialGradient(QPointF(w * 0.5, h * 0.42), max(w, h) * 0.6)
    rg.setColorAt(0, QColor(200, 30, 58, 70))
    rg.setColorAt(1, QColor(200, 30, 58, 0))
    p.fillRect(0, 0, w, h, rg)
    p.setPen(QPen(QColor(124, 92, 255, 22), 1))
    step = max(24, w // 30)
    for x in range(-h, w, step):
        p.drawLine(x, h, x + h, 0)


def _draw_star(p: QPainter, cx: float, cy: float, r: float, alpha: int = 255) -> None:
    g = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
    g.setColorAt(0, QColor(255, 107, 91, alpha))
    g.setColorAt(1, QColor(200, 30, 58, alpha))
    p.setPen(QPen(QColor(255, 210, 201, alpha // 2), max(2, r / 40)))
    p.setBrush(QBrush(g))
    p.drawPath(_star(cx, cy, r))


def _text(p: QPainter, rect: QRectF, text: str, size: float, weight=QFont.Black, color="#ffffff",
          flags=Qt.AlignCenter | Qt.TextWordWrap, spacing: float = 0.0, shadow: bool = True) -> None:
    f = QFont()
    f.setFamilies(["Inter", "Cantarell", "Noto Sans", "DejaVu Sans", "Sans Serif"])
    f.setPixelSize(int(size))
    f.setWeight(weight)
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    p.setFont(f)
    if shadow:
        p.setPen(QColor(0, 0, 0, 110))
        off = max(1.5, size / 40)
        p.drawText(rect.translated(off * 0.5, off), flags, text)
    p.setPen(QColor(color))
    p.drawText(rect, flags, text)


def _title(name: str) -> tuple[str, str]:
    """Split 'Red Alert 2 Remaster Project' into a big line and a small line."""
    low = name.lower()
    if low.startswith("red alert 2") and len(name) > len("red alert 2") + 2:
        return "RED ALERT 2", name[len("red alert 2"):].strip(" :-").upper()
    return name.upper(), ""


def drawn(kind: str, name: str) -> QImage:
    w, h = SIZES[kind]
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    big, small = _title(name)
    if kind == "portrait":
        _background(p, w, h)
        _draw_star(p, w / 2, h * 0.33, w * 0.34)
        _text(p, QRectF(30, h * 0.6, w - 60, 170), big, 74, spacing=1)
        if small:
            _text(p, QRectF(30, h * 0.6 + 165, w - 60, 90), small, 34, QFont.DemiBold, "#ffd2c9", spacing=3)
        _text(p, QRectF(0, h - 70, w, 40), "YURI'S REVENGE  ·  HD-2D", 20, QFont.DemiBold, "#9aa5b4",
              spacing=4, shadow=False)
    elif kind == "wide":
        _background(p, w, h)
        _draw_star(p, h * 0.48, h / 2, h * 0.36)
        r = QRectF(h * 0.95, 0, w - h * 0.95 - 36, h)
        _text(p, r.adjusted(0, h * 0.18, 0, -h * 0.45), big, 70, flags=Qt.AlignLeft | Qt.AlignBottom, spacing=1)
        if small:
            _text(p, r.adjusted(0, h * 0.56, 0, -h * 0.2), small, 30, QFont.DemiBold, "#ffd2c9",
                  flags=Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, spacing=3)
    elif kind == "hero":
        _background(p, w, h)
        _draw_star(p, w * 0.8, h * 0.52, h * 0.44, alpha=210)
    elif kind == "logo":
        _text(p, QRectF(0, 0, w, h * 0.66), big, 150, flags=Qt.AlignHCenter | Qt.AlignBottom, spacing=2)
        if small:
            _text(p, QRectF(0, h * 0.68, w, h * 0.3), small, 64, QFont.Bold, "#ffd2c9",
                  flags=Qt.AlignHCenter | Qt.AlignTop, spacing=6)
    elif kind == "icon":
        p.end()
        src = QImage(str(ASSETS / "icon.png"))
        return _fit(src, w, h) if not src.isNull() else img
    p.end()
    return img


def make_art(name: str, cached: dict[str, Path] | None = None) -> tuple[dict[str, bytes], dict[str, str]]:
    """PNG bytes for every kind, and where each came from ('steam' or 'drawn')."""
    ensure_app()
    cached = cached or {}
    out: dict[str, bytes] = {}
    source: dict[str, str] = {}
    for kind, (w, h) in SIZES.items():
        img = QImage(str(cached[kind])) if kind in cached else QImage()
        if not img.isNull():
            img = _fit(img, w, h) if kind == "logo" else _cover(img, w, h)
            source[kind] = "steam"
        else:
            img = drawn(kind, name)
            source[kind] = "drawn"
        out[kind] = png(img)
    return out, source
