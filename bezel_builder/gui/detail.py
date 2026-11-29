"""Right-hand panel: framing preview, match status, and choosing a different bezel.

Interaction model: clicking an alternative only *previews* it; an action bar then offers
"Use this bezel" / "Cancel". Nothing changes until the user confirms.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QStyle,
                               QStyledItemDelegate, QVBoxLayout, QWidget)

from .. import preview
from ..sources import BezelEntry
from ..sources.bezelproject import file_entry
from . import icons, theme
from .workers import Task

ENTRY_ROLE = Qt.UserRole + 10
TAG_ROLE = Qt.UserRole + 12


def pil_to_qimage(im: Image.Image) -> QImage:
    im = im.convert("RGB")
    data = im.tobytes("raw", "RGB")
    return QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()


class PreviewView(QWidget):
    """16:9 rounded preview with a small badge in the corner."""

    def __init__(self, scale: float):
        super().__init__()
        self.k = scale
        self._img: QImage | None = None
        self._text = ""
        self.badge = ""
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(120)

    def set_image(self, img: QImage | None, text: str = "") -> None:
        self._img, self._text = img, text
        self.update()

    def resizeEvent(self, e):
        self.setFixedHeight(int(self.width() * 9 / 16))
        super().resizeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, 12 * self.k, 12 * self.k)
        p.setClipPath(path)
        p.fillRect(r, QColor("#07080b"))
        if self._img is not None:   # keep the image's aspect (letterbox if the screen shape differs)
            iw, ih = self._img.width(), self._img.height()
            sc = min(r.width() / iw, r.height() / ih)
            dw, dh = iw * sc, ih * sc
            p.drawImage(QRectF(r.x() + (r.width() - dw) / 2, r.y() + (r.height() - dh) / 2, dw, dh), self._img)
        elif self._text:
            p.setPen(QColor(theme.TEXT_FAINT))
            p.drawText(r.adjusted(20, 0, -20, 0), Qt.AlignCenter | Qt.TextWordWrap, self._text)
        if self.badge:
            f = QFont(self.font())
            f.setPointSizeF(self.font().pointSizeF() * 0.8)
            f.setBold(True)
            p.setFont(f)
            fm = QFontMetrics(f)
            bw, bh = fm.horizontalAdvance(self.badge) + 20 * self.k, fm.height() + 8 * self.k
            br = QRectF(r.right() - bw - 10 * self.k, r.top() + 10 * self.k, bw, bh)
            bp = QPainterPath()
            bp.addRoundedRect(br, bh / 2, bh / 2)
            p.fillPath(bp, QColor(8, 10, 14, 200))
            p.setPen(QColor(theme.TEXT))
            p.drawText(br, Qt.AlignCenter, self.badge)
        p.setClipping(False)
        p.setPen(QColor(255, 255, 255, 18))
        p.drawPath(path)


class AltDelegate(QStyledItemDelegate):
    """Thumbnail tile with a caption and a small tag (Current / similarity / style)."""

    def __init__(self, scale: float, parent=None):
        super().__init__(parent)
        self.k = scale
        self.tile = QSize(160, 120)

    def sizeHint(self, option, index):
        return self.tile

    def paint(self, p: QPainter, option, index):
        k = self.k
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(option.rect).adjusted(4 * k, 4 * k, -4 * k, -4 * k)
        sel = bool(option.state & QStyle.State_Selected)
        hov = bool(option.state & QStyle.State_MouseOver)
        bg = QPainterPath()
        bg.addRoundedRect(r, 10 * k, 10 * k)
        p.fillPath(bg, QColor(theme.SURFACE_3 if (sel or hov) else theme.SURFACE_2))
        if sel:
            p.setPen(QColor(theme.ACCENT))
            p.drawPath(bg)
        e = index.data(ENTRY_ROLE)
        if e is None:  # message row
            p.setPen(QColor(theme.TEXT_FAINT))
            p.drawText(r, Qt.AlignCenter, index.data(Qt.DisplayRole) or "")
            p.restore()
            return
        pad = 6 * k
        tw = r.width() - 2 * pad
        tr = QRectF(r.x() + pad, r.y() + pad, tw, tw * 9 / 16)
        tp = QPainterPath()
        tp.addRoundedRect(tr, 7 * k, 7 * k)
        p.save()
        p.setClipPath(tp)
        p.fillRect(tr, QColor("#0a0c10"))
        ic = index.data(Qt.DecorationRole)
        if isinstance(ic, QIcon) and not ic.isNull():
            pm = ic.pixmap(QSize(400, 225))
            p.drawPixmap(tr, pm, QRectF(pm.rect()))
        p.restore()
        tag = index.data(TAG_ROLE) or ""
        if tag:
            f = QFont(option.font)
            f.setPointSizeF(option.font.pointSizeF() * 0.75)
            f.setBold(True)
            fm = QFontMetrics(f)
            bw, bh = fm.horizontalAdvance(tag) + 12 * k, fm.height() + 4 * k
            br = QRectF(tr.x() + 5 * k, tr.y() + 5 * k, bw, bh)
            bp = QPainterPath()
            bp.addRoundedRect(br, bh / 2, bh / 2)
            p.fillPath(bp, QColor(theme.ACCENT) if tag == "Current" else QColor(8, 10, 14, 210))
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(br, Qt.AlignCenter, tag)
        f = QFont(option.font)
        f.setPointSizeF(option.font.pointSizeF() * 0.86)
        p.setFont(f)
        fm = QFontMetrics(f)
        cap = QRectF(r.x() + pad, tr.bottom() + 4 * k, tw, r.bottom() - tr.bottom() - 6 * k)
        p.setPen(QColor(theme.TEXT if sel else theme.TEXT_DIM))
        p.drawText(cap, Qt.AlignLeft | Qt.AlignTop, "\n".join(_wrap2(e.name, fm, cap.width())))
        p.restore()


def _wrap2(text: str, fm: QFontMetrics, width: float) -> list[str]:
    """Wrap to at most two lines, eliding the second."""
    words = text.split()
    line = ""
    for i, w in enumerate(words):
        cand = f"{line} {w}".strip()
        if fm.horizontalAdvance(cand) <= width or not line:
            line = cand
        else:
            rest = " ".join(words[i:])
            return [line, fm.elidedText(rest, Qt.ElideRight, int(width))]
    return [fm.elidedText(line, Qt.ElideRight, int(width))]


def _explain(m) -> str:
    if m.deliberate and "turned off" in m.note:
        return (f"Bezels are {m.note}. Pick a bezel below to give this game one anyway, "
                "or turn the system back on above the grid.")
    if m.deliberate:
        return "You chose no bezel for this game."
    return {
        "exact": "The file name matches a Bezel Project bezel exactly.",
        "serial": "Identified from the disc's serial number.",
        "manual": "You picked this bezel.",
        "normalized": "Same game title; region or revision tags differ.",
        "fuzzy": "Similar title. Worth a quick look.",
        "fallback": "No bezel exists for this game, so the console's own bezel is used.",
        "none": "Nothing will be written for this game.",
    }.get(m.status, m.note)


class DetailPanel(QFrame):
    choice_changed = Signal(str)   # game key
    bulk_requested = Signal(list, bool)   # games, none (True = no bezel, False = back to automatic)

    def __init__(self, engine, thumbs, scale: float = 1.0):
        super().__init__()
        self.setObjectName("DetailPanel")
        self.engine, self.thumbs, self.k = engine, thumbs, scale
        self.game = None
        self.selected_entry: BezelEntry | None = None
        self.sample: Image.Image | None = None
        self._preview_gen = 0
        self.pool = QThreadPool.globalInstance()
        k = scale

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        outer.addWidget(scroll, 1)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        m = int(18 * k)
        lay.setContentsMargins(m, m, m, int(10 * k))
        lay.setSpacing(int(10 * k))

        # --- preview
        self.preview = PreviewView(k)
        lay.addWidget(self.preview)
        prow = QHBoxLayout()
        self.preview_caption = QLabel("")
        self.preview_caption.setObjectName("Faint")
        self.preview_caption.setWordWrap(True)
        prow.addWidget(self.preview_caption, 1)
        self.btn_shot = QPushButton("Use my screenshot")
        self.btn_shot.setObjectName("Link")
        self.btn_shot.setCursor(Qt.PointingHandCursor)
        self.btn_shot.setToolTip("Preview the framing with one of your own game screenshots")
        self.btn_shot.clicked.connect(self._toggle_screenshot)
        prow.addWidget(self.btn_shot, 0, Qt.AlignTop)
        lay.addLayout(prow)

        # --- placeholder (no game selected)
        self.placeholder = QLabel("Select a game to see how its bezel will look,\n"
                                  "and to pick a different one.")
        self.placeholder.setObjectName("Faint")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        lay.addWidget(self.placeholder)
        # --- bulk view (several games selected)
        self.bulk = QFrame()
        self.bulk.setObjectName("StatusCard")
        bl = QVBoxLayout(self.bulk)
        bl.setContentsMargins(int(16 * k), int(14 * k), int(16 * k), int(16 * k))
        bl.setSpacing(int(8 * k))
        self.bulk_title = QLabel("")
        self.bulk_title.setObjectName("DetailTitle")
        bl.addWidget(self.bulk_title)
        self.bulk_info = QLabel("")
        self.bulk_info.setObjectName("Dim")
        self.bulk_info.setWordWrap(True)
        self.bulk_info.setTextFormat(Qt.RichText)
        bl.addWidget(self.bulk_info)
        self.bulk_none = QPushButton(" No bezel for these")
        self.bulk_none.setObjectName("Danger")
        self.bulk_none.setIcon(icons.icon("ban", theme.DANGER))
        self.bulk_none.clicked.connect(lambda: self.bulk_requested.emit(self._bulk_games, True))
        bl.addWidget(self.bulk_none)
        self.bulk_auto = QPushButton(" Reset to automatic match")
        self.bulk_auto.setIcon(icons.icon("reset", theme.TEXT_DIM))
        self.bulk_auto.clicked.connect(lambda: self.bulk_requested.emit(self._bulk_games, False))
        bl.addWidget(self.bulk_auto)
        hint = QLabel("Ctrl-click or Shift-click to change the selection; Ctrl+A selects every game in view. "
                      "Changes are written the next time you press Apply.")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        bl.addWidget(hint)
        lay.addWidget(self.bulk)
        self.bulk.hide()
        self._bulk_games: list = []

        self.content = QWidget()
        lay.addWidget(self.content)
        lay_outer = lay
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(10 * k))

        # --- identity
        self.title = QLabel("Select a game")
        self.title.setObjectName("DetailTitle")
        self.title.setWordWrap(True)
        lay.addSpacing(int(4 * k))
        lay.addWidget(self.title)
        self.meta = QLabel("")
        self.meta.setObjectName("Dim")
        self.meta.setWordWrap(True)
        self.meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.meta)
        self.badge_row = QWidget()
        self.badges = QHBoxLayout(self.badge_row)
        self.badges.setContentsMargins(0, 0, 0, 0)
        self.badges.setSpacing(int(6 * k))
        lay.addWidget(self.badge_row)

        # --- status card
        self.status_card = QFrame()
        self.status_card.setObjectName("StatusCard")
        sc = QVBoxLayout(self.status_card)
        sc.setContentsMargins(int(14 * k), int(11 * k), int(14 * k), int(11 * k))
        sc.setSpacing(int(3 * k))
        self.status_head = QLabel("")
        self.status_head.setTextFormat(Qt.RichText)
        self.status_target = QLabel("")
        self.status_target.setWordWrap(True)
        self.status_target.setStyleSheet("font-weight: 600;")
        self.status_note = QLabel("")
        self.status_note.setObjectName("Faint")
        self.status_note.setWordWrap(True)
        for w in (self.status_head, self.status_target, self.status_note):
            sc.addWidget(w)
        lay.addWidget(self.status_card)
        self.system_note = QLabel("")
        self.system_note.setObjectName("Dim")
        self.system_note.setWordWrap(True)
        self.system_note.setTextFormat(Qt.RichText)
        lay.addWidget(self.system_note)

        # --- choose another
        lab = QLabel("CHOOSE A DIFFERENT BEZEL")
        lab.setObjectName("SectionLabel")
        lay.addWidget(lab)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search this system's bezels…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_FAINT), QLineEdit.LeadingPosition)
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self._run_search)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        lay.addWidget(self.search)
        self.alts = QListWidget()
        self.alts.setObjectName("AltGrid")
        self.alts.setViewMode(QListView.IconMode)
        self.alts.setResizeMode(QListView.Adjust)
        self.alts.setMovement(QListView.Static)
        self.alts.setUniformItemSizes(True)
        self.alts.setMouseTracking(True)
        self.alts.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.alts.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.alt_delegate = AltDelegate(k, self.alts)
        self.alts.setItemDelegate(self.alt_delegate)
        self.alts.currentItemChanged.connect(self._alt_selected)
        self.alts.itemDoubleClicked.connect(lambda _: self._use_selected())
        self.alts.installEventFilter(self)
        lay.addWidget(self.alts)

        row = QHBoxLayout()
        row.setSpacing(int(8 * k))
        self.btn_file = QPushButton(" Choose PNG…")
        self.btn_file.setIcon(icons.icon("image", theme.TEXT_DIM))
        self.btn_file.setToolTip("Use your own bezel image (1920×1080 PNG with a transparent screen area)")
        self.btn_file.clicked.connect(self._pick_png)
        row.addWidget(self.btn_file)
        self.btn_none = QPushButton(" No bezel")
        self.btn_none.setIcon(icons.icon("ban", theme.DANGER))
        self.btn_none.setObjectName("Danger")
        self.btn_none.setToolTip("Don't use a bezel for this game")
        self.btn_none.clicked.connect(self._set_none)
        row.addWidget(self.btn_none)
        lay.addLayout(row)
        self.btn_auto = QPushButton(" Reset to automatic match")
        self.btn_auto.setIcon(icons.icon("reset", theme.TEXT_DIM))
        self.btn_auto.setObjectName("Ghost")
        self.btn_auto.clicked.connect(self._reset_auto)
        lay.addWidget(self.btn_auto, 0, Qt.AlignLeft)
        lay_outer.addStretch(1)

        # --- action bar (appears while previewing a different bezel)
        self.action_bar = QFrame()
        self.action_bar.setObjectName("ActionBar")
        ab = QVBoxLayout(self.action_bar)
        ab.setContentsMargins(int(14 * k), int(10 * k), int(12 * k), int(12 * k))
        ab.setSpacing(int(8 * k))
        self.action_name = QLabel("")
        self.action_name.setWordWrap(True)
        self.action_name.setTextFormat(Qt.RichText)
        ab.addWidget(self.action_name)
        brow = QHBoxLayout()
        brow.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self._cancel_preview)
        brow.addWidget(cancel)
        self.btn_use = QPushButton(" Use this bezel")
        self.btn_use.setIcon(icons.icon("check", "#ffffff"))
        self.btn_use.setObjectName("Primary")
        self.btn_use.setStyleSheet(f"padding: {int(9 * k)}px {int(18 * k)}px; font-size: {int(13 * k)}px;")
        self.btn_use.clicked.connect(self._use_selected)
        brow.addWidget(self.btn_use)
        ab.addLayout(brow)
        wrap = QVBoxLayout()
        wrap.setContentsMargins(int(14 * k), int(4 * k), int(14 * k), int(14 * k))
        wrap.addWidget(self.action_bar)
        outer.addLayout(wrap)
        self.action_bar.hide()

        thumbs.signals.ready.connect(self._thumb_ready)
        self.show_game(None)

    # ------------------------------------------------------------ layout helpers
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_alts()

    def eventFilter(self, obj, ev):
        if obj is self.alts and ev.type() == ev.Type.Resize:
            QTimer.singleShot(0, self._layout_alts)
        return super().eventFilter(obj, ev)

    def _layout_alts(self) -> None:
        vw = self.alts.viewport().width()
        # the real viewport once laid out; before that, the panel width minus margins
        w = vw if self.alts.isVisible() and vw > 50 else self.width() - int(36 * self.k) - 18
        cols = 2
        tile_w = max(110, (w - 2) // cols)
        tile_h = int((tile_w - 20 * self.k) * 9 / 16 + 56 * self.k)
        self.alt_delegate.tile = QSize(tile_w, tile_h)
        self.alts.setGridSize(QSize(tile_w, tile_h))
        rows = (self.alts.count() + cols - 1) // cols
        self.alts.setFixedHeight(max(tile_h // 2, rows * tile_h + 6))
        self.alts.doItemsLayout()

    def _set_enabled(self, on: bool) -> None:
        for w in (self.btn_auto, self.btn_file, self.btn_none, self.search, self.alts, self.btn_shot):
            w.setEnabled(on)

    def _clear_badges(self) -> None:
        while self.badges.count():
            it = self.badges.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _badge(self, text: str) -> None:
        b = QLabel(text)
        b.setObjectName("Badge")
        self.badges.addWidget(b)

    # ------------------------------------------------------------ state
    def show_game(self, game) -> None:
        self.game = game
        self._set_enabled(game is not None)
        self.action_bar.hide()
        self._clear_badges()
        self.bulk.hide()
        self.placeholder.setVisible(game is None)
        self.content.setVisible(game is not None)
        self.preview.setVisible(game is not None)
        self.preview_caption.setVisible(game is not None)
        self.btn_shot.setVisible(game is not None)
        if game is None:
            self._preview_gen += 1          # drop any preview still being rendered
            self.alts.clear()
            self.preview.badge = ""
            self.preview.set_image(None, "")
            return
        m = self.engine.matches.get(game.key)
        self.title.setText(game.display_title)
        self.meta.setText(f"{game.system.name}  ·  {game.path.name}")
        if game.is_multidisc:
            self._badge(f"{len(game.discs)} discs")
        if game.serial:
            self._badge(game.serial)
        if game.key in self.engine.settings.choices:
            self._badge("Your choice")
        self.badges.addStretch(1)
        self.badge_row.setVisible(self.badges.count() > 1)
        note = game.system.extra.get("note", "")
        self.system_note.setText(f"<span style='color:{theme.STATUS_COLORS['fuzzy']}'>ⓘ</span>&nbsp; {note}"
                                 if note else "")
        self.system_note.setVisible(bool(note))
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._fill_alternatives(m)
        QTimer.singleShot(0, self._layout_alts)
        self.selected_entry = m.entry if m else None
        self._update_status()
        self._update_preview()

    def show_bulk(self, games: list) -> None:
        """Several games selected: bulk actions instead of a single game's details."""
        from collections import Counter
        self.game = None
        self._bulk_games = list(games)
        self._preview_gen += 1
        self.action_bar.hide()
        for w in (self.placeholder, self.content, self.preview, self.preview_caption, self.btn_shot):
            w.hide()
        n = len(games)
        self.bulk_title.setText(f"{n} games selected")
        systems = Counter(g.system.name for g in games)
        cats = Counter(self.engine.matches[g.key].category for g in games if g.key in self.engine.matches)
        lines = [", ".join(f"{c} {name}" for name, c in systems.most_common(4))
                 + (" …" if len(systems) > 4 else "")]
        lines.append(" · ".join(f"<span style='color:{theme.STATUS_COLORS[c]}'>●</span> {cats[c]} "
                                f"{theme.STATUS_LABELS[c].lower()}" for c in theme.STATUS_LABELS if cats[c]))
        self.bulk_info.setText("<br>".join(lines))
        self.bulk_auto.setEnabled(any(g.key in self.engine.settings.choices for g in games))
        self.bulk.show()

    def _current(self):
        return self.engine.matches.get(self.game.key) if self.game else None

    def _update_status(self) -> None:
        m = self._current()
        if not m:
            return
        col = theme.STATUS_COLORS[m.category]
        score = f"  ·  {m.score}% match" if m.category in ("fuzzy", "normalized") else ""
        self.status_head.setText(f"<span style='color:{col}; font-weight:700'>●&nbsp; "
                                 f"{theme.STATUS_LABELS[m.category]}</span>"
                                 f"<span style='color:{theme.TEXT_FAINT}'>{score}</span>")
        self.status_target.setText(m.entry.name if m.entry else "No bezel will be applied")
        self.status_note.setText(_explain(m))
        self.status_card.setStyleSheet(f"#StatusCard {{ border-left: 3px solid {col}; }}")
        self.btn_auto.setVisible(self.game.key in self.engine.settings.choices)
        sel = self.selected_entry
        differs = sel is not None and (m.entry is None or sel.key != m.entry.key)
        self.action_bar.setVisible(differs)
        if differs:
            self.action_name.setText(f"<span style='color:{theme.TEXT_FAINT}'>Previewing</span><br>"
                                     f"<b>{sel.name}</b>")

    def _add_alt(self, e: BezelEntry, tag: str = "") -> None:
        it = QListWidgetItem(e.name)
        it.setData(ENTRY_ROLE, e)
        it.setData(TAG_ROLE, tag)
        src = self.engine.sources.get(e.source)
        it.setToolTip(e.name if e.source in (self.engine.settings.style, "file")
                      else f"{e.name}\n{getattr(src, 'label', e.source)}")
        img = self.thumbs.get(e)
        if img is not None:
            it.setIcon(QIcon(QPixmap.fromImage(img)))
        self.alts.addItem(it)

    def _style_tag(self, e: BezelEntry) -> str:
        if e.source not in (self.engine.settings.style, "file"):
            return "System Artwork" if e.source == "sa" else "Theme"
        return ""

    def _fill_alternatives(self, m) -> None:
        self.alts.blockSignals(True)
        self.alts.clear()
        seen = set()
        if m and m.entry:
            self._add_alt(m.entry, "Current")
            seen.add(m.entry.key)
        if m:
            for e, s in m.alternatives:
                if e.key not in seen:
                    seen.add(e.key)
                    self._add_alt(e, self._style_tag(e) or (f"{s}%" if s < 100 else ""))
        idx = self.engine.system_index(self.engine.settings.style, self.game.system.bezel_system)
        if idx:
            for e in idx.fallbacks:
                if e.key not in seen:
                    self._add_alt(e, "System")
        if self.alts.count() and m and m.entry:
            self.alts.setCurrentRow(0)
        self.alts.blockSignals(False)
        self._layout_alts()

    def _run_search(self) -> None:
        if not self.game:
            return
        q = self.search.text().strip()
        if not q:
            self._fill_alternatives(self._current())
            return
        self.alts.blockSignals(True)
        self.alts.clear()
        for sid in self.engine.sources:
            idx = self.engine.system_index(sid, self.game.system.bezel_system)
            if not idx or (sid != self.engine.settings.style and len(q) < 3):
                continue
            for e, _s in idx.search(q, limit=24 if sid == self.engine.settings.style else 6):
                self._add_alt(e, self._style_tag(e))
        self.alts.blockSignals(False)
        if not self.alts.count():
            it = QListWidgetItem("No bezels found")
            it.setFlags(Qt.NoItemFlags)
            self.alts.addItem(it)
        self._layout_alts()

    def _thumb_ready(self, key: str, img: QImage) -> None:
        for i in range(self.alts.count()):
            it = self.alts.item(i)
            e = it.data(ENTRY_ROLE)
            if e is not None and e.key == key:
                it.setIcon(QIcon(QPixmap.fromImage(img)))

    def _alt_selected(self, cur, _prev) -> None:
        e = cur.data(ENTRY_ROLE) if cur else None
        if e is None:
            return
        self.selected_entry = e
        self._update_status()
        self._update_preview()

    def _cancel_preview(self) -> None:
        m = self._current()
        self.selected_entry = m.entry if m else None
        self.alts.blockSignals(True)
        self.alts.setCurrentRow(0 if (m and m.entry and not self.search.text()) else -1)
        self.alts.blockSignals(False)
        self._update_status()
        self._update_preview()

    # ------------------------------------------------------------ preview
    def _screen_res(self):
        scr = self.screen()
        if scr is None:
            return None
        s = scr.size() * scr.devicePixelRatio()
        return (int(s.width()), int(s.height()))

    def _update_preview(self) -> None:
        e = self.selected_entry
        self._preview_gen += 1
        gen = self._preview_gen
        fit = self.engine.settings.fit_mode
        res = self.engine.settings.resolution_px(self._screen_res())   # read on the UI thread
        self.preview.badge = "Adaptive fit" if fit == "adaptive" else f"Exact · {res[0]}×{res[1]}"
        self.preview_caption.setText("A sample screen, shown where your game will appear."
                                     if self.sample is None else "Your screenshot, framed as it will appear.")
        if e is None:
            self.preview.set_image(None, "No bezel — the game will show with black bars")
            return
        engine, sample = self.engine, self.sample

        def work(_progress):
            img = engine.local_image(e, download=not engine.offline)
            if img is None:
                return None
            hole = engine.holes.get(img)
            screen = (1280, int(round(1280 * res[1] / res[0])))   # the target screen's shape
            return pil_to_qimage(preview.composite(img, hole, fit, screen, sample))

        t = Task(work)
        t.signals.finished.connect(lambda q, g=gen: g == self._preview_gen and self.preview.set_image(
            q, "This bezel isn't downloaded yet and you're offline"))
        t.signals.failed.connect(lambda msg, g=gen: g == self._preview_gen and self.preview.set_image(
            None, "Couldn't load this bezel"))
        self.preview.set_image(None, "Loading preview…")
        self.pool.start(t)

    def _toggle_screenshot(self) -> None:
        if self.sample is not None:
            self.sample = None
            self.btn_shot.setText("Use my screenshot")
            self._update_preview()
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose a game screenshot", str(Path.home()),
                                           "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if f:
            try:
                with Image.open(f) as im:
                    self.sample = im.convert("RGB").copy()
            except OSError:
                return
            self.btn_shot.setText("Use sample screen")
            self._update_preview()

    # ------------------------------------------------------------ choices
    def _use_selected(self) -> None:
        if self.game and self.selected_entry:
            self.engine.set_choice(self.game, self.selected_entry)
            self._after_choice()

    def _reset_auto(self) -> None:
        if self.game:
            self.engine.set_choice(self.game, None)
            self._after_choice()

    def _set_none(self) -> None:
        if self.game:
            self.engine.set_choice(self.game, None, none=True)
            self._after_choice()

    def _pick_png(self) -> None:
        if not self.game:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose a bezel PNG (16:9, transparent screen area)",
                                           str(Path.home()), "PNG images (*.png)")
        if f:
            self.engine.set_choice(self.game, file_entry(Path(f), self.game.system.bezel_system))
            self._after_choice()

    def _after_choice(self) -> None:
        self.engine.settings.save()
        key = self.game.key
        self.show_game(self.game)
        self.choice_changed.emit(key)
