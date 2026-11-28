"""Right-hand panel: preview of the framing, match details, alternatives and search."""
from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import preview
from ..sources import BezelEntry
from ..sources.bezelproject import file_entry
from . import theme
from .workers import Task

ENTRY_ROLE = Qt.UserRole + 10


def pil_to_qimage(im: Image.Image) -> QImage:
    im = im.convert("RGB")
    data = im.tobytes("raw", "RGB")
    return QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()


class PreviewLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._img: QImage | None = None
        self.setStyleSheet(f"background: #07080b; border-radius: 10px; color: {theme.TEXT_FAINT};")

    def set_image(self, img: QImage | None, text: str = "") -> None:
        self._img = img
        if img is None:
            self.setText(text)          # (setText also clears any pixmap)
        else:
            self._rescale()

    def resizeEvent(self, e):
        self.setFixedHeight(int(self.width() * 9 / 16))
        self._rescale()
        super().resizeEvent(e)

    def _rescale(self):
        if self._img is not None:
            self.setPixmap(QPixmap.fromImage(self._img).scaled(self.size(), Qt.KeepAspectRatio,
                                                               Qt.SmoothTransformation))


class DetailPanel(QFrame):
    choice_changed = Signal(str)   # game key

    def __init__(self, engine, thumbs, scale: float = 1.0):
        super().__init__()
        self.setObjectName("DetailPanel")
        self.engine, self.thumbs, self.k = engine, thumbs, scale
        self.game = None
        self.selected_entry: BezelEntry | None = None
        self.sample: Image.Image | None = None
        self._preview_gen = 0
        self.pool = QThreadPool.globalInstance()

        lay = QVBoxLayout(self)
        m = int(18 * scale)
        lay.setContentsMargins(m, m, m, m)
        lay.setSpacing(int(10 * scale))

        self.preview = PreviewLabel()
        lay.addWidget(self.preview)
        prow = QHBoxLayout()
        self.preview_caption = QLabel("")
        self.preview_caption.setObjectName("Faint")
        self.preview_caption.setWordWrap(True)
        prow.addWidget(self.preview_caption, 1)
        self.btn_shot = QPushButton("Screenshot…")
        self.btn_shot.setObjectName("Ghost")
        self.btn_shot.setToolTip("Preview with your own game screenshot instead of the sample screen")
        self.btn_shot.clicked.connect(self._pick_screenshot)
        prow.addWidget(self.btn_shot)
        lay.addLayout(prow)

        self.title = QLabel("Select a game")
        self.title.setObjectName("DetailTitle")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.meta = QLabel("")
        self.meta.setObjectName("Dim")
        self.meta.setWordWrap(True)
        self.meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.meta)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.RichText)
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.btn_use = QPushButton("Use this bezel")
        self.btn_use.setObjectName("Primary")
        self.btn_use.setStyleSheet(f"padding: {int(8*scale)}px {int(16*scale)}px; font-size: {int(13*scale)}px;")
        self.btn_use.clicked.connect(self._use_selected)
        row.addWidget(self.btn_use)
        self.btn_auto = QPushButton("Automatic")
        self.btn_auto.setToolTip("Forget your choice and use the automatic match")
        self.btn_auto.clicked.connect(self._reset_auto)
        row.addWidget(self.btn_auto)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.btn_file = QPushButton("Choose PNG…")
        self.btn_file.clicked.connect(self._pick_png)
        row2.addWidget(self.btn_file)
        self.btn_none = QPushButton("No bezel")
        self.btn_none.setObjectName("Danger")
        self.btn_none.clicked.connect(self._set_none)
        row2.addWidget(self.btn_none)
        lay.addLayout(row2)

        lab = QLabel("ALTERNATIVES")
        lab.setObjectName("SectionLabel")
        lay.addWidget(lab)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search this system's bezel set…")
        self.search.setClearButtonEnabled(True)
        self._search_timer = QTimer(self, singleShot=True, interval=250)
        self._search_timer.timeout.connect(self._run_search)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        lay.addWidget(self.search)
        self.alts = QListWidget()
        self.alts.setObjectName("AltList")
        self.alts.setViewMode(QListWidget.ListMode)
        self.alts.setIconSize(QSize(int(112 * scale), int(63 * scale)))
        self.alts.setUniformItemSizes(True)
        self.alts.setSpacing(2)
        self.alts.currentItemChanged.connect(self._alt_selected)
        self.alts.itemDoubleClicked.connect(lambda _: self._use_selected())
        lay.addWidget(self.alts, 1)

        thumbs.signals.ready.connect(self._thumb_ready)
        self._set_enabled(False)

    # ------------------------------------------------------------ state
    def _set_enabled(self, on: bool) -> None:
        for w in (self.btn_use, self.btn_auto, self.btn_file, self.btn_none, self.search, self.alts, self.btn_shot):
            w.setEnabled(on)

    def show_game(self, game) -> None:
        self.game = game
        self._set_enabled(game is not None)
        if game is None:
            self.title.setText("Select a game")
            self.meta.setText("")
            self.status.setText("")
            self.alts.clear()
            self.preview.set_image(None, "")
            return
        m = self.engine.matches.get(game.key)
        self.title.setText(game.display_title)
        lines = [f"{game.system.name}", str(game.path.name)]
        if game.is_multidisc:
            lines.append(f"{len(game.discs)} discs")
        if game.serial:
            lines.append(f"Serial {game.serial} (from {game.serial_source.replace('-', ' ')})")
        self.meta.setText(" · ".join(lines[:1]) + "\n" + "\n".join(lines[1:]))
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._fill_alternatives(m)
        self.selected_entry = m.entry if m else None
        self._update_status()
        self._update_preview()

    def _update_status(self) -> None:
        g = self.game
        m = self.engine.matches.get(g.key) if g else None
        if not m:
            self.status.setText("")
            return
        col = theme.STATUS_COLORS[m.category]
        target = m.entry.name if m.entry else "no bezel"
        score = f" · {m.score}%" if m.category in ("fuzzy", "normalized") else ""
        self.status.setText(
            f"<span style='color:{col}; font-weight:700'>● {theme.STATUS_LABELS[m.category]}{score}</span>"
            f"<span style='color:{theme.TEXT_DIM}'> — {m.note}</span><br>"
            f"<span style='color:{theme.TEXT}'>{target}</span>")
        sel = self.selected_entry
        self.btn_use.setEnabled(sel is not None and (m.entry is None or sel.key != m.entry.key))
        self.btn_auto.setEnabled(g.key in self.engine.settings.choices)

    def _add_alt(self, e: BezelEntry, score: int | None, label_prefix: str = "") -> None:
        src = self.engine.sources.get(e.source)
        style = "" if e.source == self.engine.settings.style else f"  [{getattr(src, 'label', e.source)}]"
        text = f"{label_prefix}{e.name}{style}"
        if score is not None and not e.is_system:
            text += f"\n{score}% similar"
        it = QListWidgetItem(text)
        it.setData(ENTRY_ROLE, e)
        img = self.thumbs.get(e)
        if img is not None:
            it.setIcon(QIcon(QPixmap.fromImage(img)))
        self.alts.addItem(it)

    def _fill_alternatives(self, m) -> None:
        self.alts.blockSignals(True)
        self.alts.clear()
        if m and m.entry:
            self._add_alt(m.entry, None, "✓ ")
        if m:
            for e, s in m.alternatives:
                self._add_alt(e, s)
        idx = self.engine.system_index(self.engine.settings.style, self.game.system.bezel_system)
        if idx:
            for e in idx.fallbacks:
                if not (m and m.entry and m.entry.key == e.key):
                    self._add_alt(e, None, "System: ")
        if self.alts.count():
            self.alts.setCurrentRow(0)
        self.alts.blockSignals(False)

    def _run_search(self) -> None:
        if not self.game:
            return
        q = self.search.text().strip()
        if not q:
            self._fill_alternatives(self.engine.matches.get(self.game.key))
            return
        self.alts.blockSignals(True)
        self.alts.clear()
        for sid in self.engine.sources:
            idx = self.engine.system_index(sid, self.game.system.bezel_system)
            if not idx or (sid != self.engine.settings.style and len(q) < 3):
                continue
            for e, s in idx.search(q, limit=40 if sid == self.engine.settings.style else 10):
                self._add_alt(e, s)
        self.alts.blockSignals(False)
        if not self.alts.count():
            it = QListWidgetItem("No bezels found")
            it.setFlags(Qt.NoItemFlags)
            self.alts.addItem(it)

    def _thumb_ready(self, key: str, img: QImage) -> None:
        for i in range(self.alts.count()):
            it = self.alts.item(i)
            e = it.data(ENTRY_ROLE)
            if e is not None and e.key == key:
                it.setIcon(QIcon(QPixmap.fromImage(img)))
        if self.selected_entry is not None and self.selected_entry.key == key:
            self._update_preview()

    def _alt_selected(self, cur, _prev) -> None:
        e = cur.data(ENTRY_ROLE) if cur else None
        if e is None:
            return
        self.selected_entry = e
        self._update_status()
        self._update_preview()

    # ------------------------------------------------------------ preview
    def _update_preview(self) -> None:
        e = self.selected_entry
        self._preview_gen += 1
        gen = self._preview_gen
        fit = self.engine.settings.fit_mode
        self.preview_caption.setText(
            ("Adaptive fit: the game fills the bezel's screen at any resolution"
             if fit == "adaptive" else
             f"Exact fit at {'×'.join(map(str, self.engine.settings.resolution_px(self._screen_res())))}"))
        if e is None:
            self.preview.set_image(None, "No bezel: the game shows with black bars")
            return
        engine, sample = self.engine, self.sample
        res = engine.settings.resolution_px(self._screen_res())   # read on the UI thread

        def work(_progress):
            img = engine.local_image(e, download=not engine.offline)
            if img is None:
                return None
            hole = engine.holes.get(img)
            # adaptive is resolution-independent on 16:9; exact previews the chosen resolution's shape
            screen = (1280, 720) if fit == "adaptive" else (1280, int(1280 * res[1] / res[0]))
            return pil_to_qimage(preview.composite(img, hole, fit, screen, sample))

        t = Task(work)
        t.signals.finished.connect(lambda q, g=gen: g == self._preview_gen and self.preview.set_image(
            q, "Bezel not available offline"))
        t.signals.failed.connect(lambda msg, g=gen: g == self._preview_gen and self.preview.set_image(
            None, "Couldn't load this bezel"))
        self.preview.set_image(None, "Loading preview…")
        self.pool.start(t)

    def _screen_res(self):
        scr = self.screen()
        if scr is None:
            return None
        s = scr.size() * scr.devicePixelRatio()
        return (int(s.width()), int(s.height()))

    def _pick_screenshot(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Choose a game screenshot", str(Path.home()),
                                           "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if f:
            try:
                with Image.open(f) as im:
                    self.sample = im.convert("RGB").copy()
            except OSError:
                return
            self._update_preview()

    # ------------------------------------------------------------ choices
    def _use_selected(self) -> None:
        if self.game and self.selected_entry:
            self.engine.set_choice(self.game, self.selected_entry)
            self._after_choice()

    def _reset_auto(self) -> None:
        if self.game:
            self.engine.set_choice(self.game, None)
            self._after_choice(refill=True)

    def _set_none(self) -> None:
        if self.game:
            self.engine.set_choice(self.game, None, none=True)
            self.selected_entry = None
            self._after_choice()

    def _pick_png(self) -> None:
        if not self.game:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose a bezel PNG (16:9, transparent screen area)",
                                           str(Path.home()), "PNG images (*.png)")
        if f:
            e = file_entry(Path(f), self.game.system.bezel_system)
            self.selected_entry = e
            self.engine.set_choice(self.game, e)
            self._after_choice(refill=True)

    def _after_choice(self, refill: bool = False) -> None:
        self.engine.settings.save()
        if refill:
            self.show_game(self.game)
        else:
            self._update_status()
            self._update_preview()
        self.choice_changed.emit(self.game.key)
