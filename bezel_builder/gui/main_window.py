"""Main window."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QPropertyAnimation, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..engine import Engine
from . import icons, theme
from .detail import DetailPanel
from .library import CardDelegate, CategoryRole, GameFilter, GameModel, GameRole, SystemDelegate
from .settings_dialog import SettingsDialog
from .workers import Task, ThumbnailLoader

ASSETS = Path(__file__).resolve().parent / "assets"
COUNT_ROLE = Qt.UserRole + 1


def dot_icon(color: str, size: int = 12) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


class Toast(QFrame):
    """A small notification that slides in at the bottom-right and fades away."""

    def __init__(self, parent: QWidget, scale: float):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.k = scale
        lay = QHBoxLayout(self)
        lay.setContentsMargins(int(14 * scale), int(12 * scale), int(10 * scale), int(12 * scale))
        lay.setSpacing(int(10 * scale))
        self.icon = QLabel()
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(int(2 * scale))
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 700;")
        self.body = QLabel()
        self.body.setObjectName("Dim")
        self.body.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.body)
        self.action = QPushButton()
        self.action.setObjectName("Link")
        self.action.setCursor(Qt.PointingHandCursor)
        self.action.hide()
        self._action_cb = None
        self.action.clicked.connect(lambda: self._action_cb and self._action_cb())
        col.addWidget(self.action, 0, Qt.AlignLeft)
        lay.addLayout(col, 1)
        close = QPushButton()
        close.setObjectName("Ghost")
        close.setIcon(icons.icon("close", theme.TEXT_FAINT, 14))
        close.clicked.connect(self.hide)
        lay.addWidget(close, 0, Qt.AlignTop)
        self.setFixedWidth(int(380 * scale))
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.anim = QPropertyAnimation(self.effect, b"opacity", self)
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._fade)
        self.hide()

    def show_message(self, title: str, body: str, kind: str = "ok", ms: int = 6000,
                     action: tuple[str, object] | None = None) -> None:
        self.action.setVisible(action is not None)
        if action:
            self.action.setText(action[0])
            self._action_cb = action[1]
        col = {"ok": theme.STATUS_COLORS["exact"], "warn": theme.STATUS_COLORS["fuzzy"],
               "error": theme.DANGER, "info": theme.ACCENT_HOVER}[kind]
        name = {"ok": "check", "warn": "info", "error": "info", "info": "info"}[kind]
        self.icon.setPixmap(icons.pixmap(name, col, int(20 * self.k), 2.2))
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))
        self.adjustSize()
        self._place()
        self.anim.stop()
        self.effect.setOpacity(1.0)
        self.show()
        self.raise_()
        self.timer.start(ms)

    def _place(self) -> None:
        par = self.parentWidget()
        m = int(20 * self.k)
        self.move(par.width() - self.width() - m, par.height() - self.height() - int(96 * self.k))

    def _fade(self) -> None:
        self.anim.setDuration(400)
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.finished.connect(self.hide)
        self.anim.start()


class EmptyState(QWidget):
    def __init__(self, scale: float):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch(2)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.icon)
        self.title = QLabel()
        self.title.setObjectName("EmptyTitle")
        self.title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.title)
        self.text = QLabel()
        self.text.setObjectName("Dim")
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.addStretch(1)
        self.button = QPushButton()
        row.addWidget(self.button)
        row.addStretch(1)
        lay.addSpacing(int(8 * scale))
        lay.addLayout(row)
        lay.addStretch(3)
        self.k = scale
        self._slot = None

    def set(self, icon: str, title: str, text: str, button: str, slot) -> None:
        self.icon.setPixmap(icons.pixmap(icon, theme.TEXT_FAINT, int(48 * self.k), 1.4))
        self.title.setText(title)
        self.text.setText(text)
        self.button.setText(button)
        self.button.setVisible(bool(button))
        if self._slot is not None:
            self.button.clicked.disconnect(self._slot)
        self._slot = slot
        if slot is not None:
            self.button.clicked.connect(slot)


class EmulatorStatus(QPushButton):
    """Sidebar card: is RetroArch / DuckStation found and how."""

    def __init__(self, scale: float):
        super().__init__()
        self.setObjectName("EmuStatus")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to change or find the emulator folders")
        self.k = scale
        lay = QVBoxLayout(self)
        lay.setContentsMargins(int(12 * scale), int(10 * scale), int(12 * scale), int(10 * scale))
        lay.setSpacing(int(5 * scale))
        self.rows = []
        for _ in range(2):
            lab = QLabel()
            lab.setTextFormat(Qt.RichText)
            lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(lab)
            self.rows.append(lab)

    def set(self, items: list[tuple[str, bool, str]]) -> None:
        for lab, (name, ok, detail) in zip(self.rows, items):
            col = theme.STATUS_COLORS["exact"] if ok else theme.TEXT_FAINT
            lab.setText(f"<span style='color:{col}'>●</span>&nbsp; <b>{name}</b> "
                        f"<span style='color:{theme.TEXT_FAINT}'>{detail}</span>")
        self.setMinimumHeight(self.layout().sizeHint().height())


class UpdateBanner(QFrame):
    """Slim banner shown when a newer release is available."""
    update_clicked = Signal()

    def __init__(self, scale: float):
        super().__init__()
        self.setObjectName("ActionBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(int(14 * scale), int(8 * scale), int(8 * scale), int(8 * scale))
        lay.setSpacing(int(10 * scale))
        ic = QLabel()
        ic.setPixmap(icons.pixmap("sparkle", theme.ACCENT_HOVER, int(20 * scale), 1.8))
        lay.addWidget(ic)
        self.text = QLabel()
        self.text.setTextFormat(Qt.RichText)
        lay.addWidget(self.text, 1)
        self.notes = QPushButton("What's new")
        self.notes.setObjectName("Ghost")
        lay.addWidget(self.notes)
        self.btn = QPushButton(" Update now")
        self.btn.setObjectName("Primary")
        self.btn.setIcon(icons.icon("download", "#ffffff", int(16 * scale), None))
        self.btn.setStyleSheet(f"padding: {int(7 * scale)}px {int(16 * scale)}px; font-size: {int(13 * scale)}px;")
        self.btn.clicked.connect(self.update_clicked)
        lay.addWidget(self.btn)
        close = QPushButton()
        close.setObjectName("Ghost")
        close.setIcon(icons.icon("close", theme.TEXT_FAINT, 14))
        close.setToolTip("Later")
        close.clicked.connect(self.hide)
        lay.addWidget(close)
        self.hide()

    def show_release(self, rel, can_install: bool) -> None:
        self.text.setText(f"<b>Bezel Builder {rel.version}</b> is available "
                          f"<span style='color:{theme.TEXT_FAINT}'>(you have {__version__})</span>")
        self.btn.setText(" Update now" if can_install else " Download")
        self._rel = rel
        if not getattr(self, "_notes_connected", False):
            self.notes.clicked.connect(lambda: QMessageBox.information(
                self, f"What's new in {self._rel.version}", self._rel.notes or "See the release page for details."))
            self._notes_connected = True
        self.show()


class MainWindow(QMainWindow):
    rebuild_requested = Signal()

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine
        self.k = 1.35 if engine.settings.large_text else 1.0
        self.pool = QThreadPool.globalInstance()
        self.busy = False
        self.thumbs = ThumbnailLoader(engine)
        self.setWindowTitle("Bezel Builder")
        if (ASSETS / "icon.png").is_file():
            self.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
        self.resize(int(1480 * min(self.k, 1.15)), int(900 * min(self.k, 1.15)))
        self._build()
        self._update_emulators()
        self._release = None
        QTimer.singleShot(0, self.load)
        QTimer.singleShot(1200, self._announce_update)
        if engine.settings.check_updates and not engine.offline:
            QTimer.singleShot(2500, lambda: self.check_for_updates(manual=False))

    # ================================================================ layout
    def _build(self) -> None:
        k = self.k
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # ---- sidebar
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(int(256 * k))
        sl = QVBoxLayout(side)
        sl.setContentsMargins(int(14 * k), int(18 * k), int(14 * k), int(14 * k))
        sl.setSpacing(int(6 * k))
        brand = QHBoxLayout()
        brand.setSpacing(int(10 * k))
        if (ASSETS / "icon.png").is_file():
            ic = QLabel()
            pm = QPixmap(str(ASSETS / "icon.png")).scaled(int(76 * k), int(76 * k), Qt.KeepAspectRatio,
                                                          Qt.SmoothTransformation)
            pm.setDevicePixelRatio(2)
            ic.setPixmap(pm)
            brand.addWidget(ic)
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        t = QLabel("Bezel Builder")
        t.setObjectName("AppTitle")
        st = QLabel(f"Per-game bezels · v{__version__}")
        st.setObjectName("AppSubtitle")
        tcol.addWidget(t)
        tcol.addWidget(st)
        brand.addLayout(tcol, 1)
        sl.addLayout(brand)
        sl.addSpacing(int(6 * k))

        lab = QLabel("SYSTEMS")
        lab.setObjectName("SectionLabel")
        sl.addWidget(lab)
        self.system_list = QListWidget()
        self.system_list.setObjectName("SystemList")
        self.system_list.setItemDelegate(SystemDelegate(k, self.system_list))
        self.system_list.setMouseTracking(True)
        self.system_list.currentRowChanged.connect(self._system_changed)
        self.system_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.system_list.customContextMenuRequested.connect(self._system_menu)
        sl.addWidget(self.system_list, 1)

        lab = QLabel("MATCH STATUS")
        lab.setObjectName("SectionLabel")
        sl.addWidget(lab)
        self.chips: dict[str, QPushButton] = {}
        for cat, label in theme.STATUS_LABELS.items():
            b = QPushButton(label)
            b.setObjectName("Chip")
            b.setCheckable(True)
            b.setChecked(True)
            b.setIcon(dot_icon(theme.STATUS_COLORS[cat], int(11 * k)))
            b.setToolTip({"exact": "File name or disc serial matches a bezel exactly, or you chose it",
                          "normalized": "Same title, different region/revision tags",
                          "fuzzy": "Similar title — worth a quick check",
                          "fallback": "No game bezel; the console's bezel is used",
                          "none": "No bezel at all"}[cat])
            b.toggled.connect(self._filters_changed)
            self.chips[cat] = b
            sl.addWidget(b)
        self.low_only = QPushButton("Needs review only")
        self.low_only.setObjectName("Chip")
        self.low_only.setCheckable(True)
        self.low_only.setIcon(icons.icon("info", theme.STATUS_COLORS["fuzzy"], int(14 * k)))
        self.low_only.setToolTip("Fuzzy, system-bezel and unmatched games, plus anything under the "
                                 "confidence threshold in Settings")
        self.low_only.toggled.connect(self._filters_changed)
        sl.addSpacing(int(4 * k))
        sl.addWidget(self.low_only)
        sl.addSpacing(int(10 * k))
        self.emu_status = EmulatorStatus(k)
        self.emu_status.clicked.connect(lambda: self.open_settings(tab=0))
        sl.addWidget(self.emu_status)
        body.addWidget(side)

        # ---- centre: top bar + grid
        centre = QWidget()
        cl = QVBoxLayout(centre)
        cl.setContentsMargins(int(18 * k), int(14 * k), int(12 * k), 0)
        cl.setSpacing(int(10 * k))
        top = QHBoxLayout()
        top.setSpacing(int(8 * k))
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Search games")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", theme.TEXT_FAINT), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self._search_timer = QTimer(self, singleShot=True, interval=180)
        self._search_timer.timeout.connect(self._filters_changed)
        top.addWidget(self.search, 1)
        self.btn_rescan = QPushButton(" Rescan")
        self.btn_rescan.setIcon(icons.icon("refresh", theme.TEXT_DIM))
        self.btn_rescan.setToolTip("Scan the ROM folder again (F5)")
        self.btn_rescan.clicked.connect(self.load)
        top.addWidget(self.btn_rescan)
        self.btn_settings = QPushButton(" Settings")
        self.btn_settings.setIcon(icons.icon("settings", theme.TEXT_DIM))
        self.btn_settings.setToolTip("Settings (Ctrl+,)")
        self.btn_settings.clicked.connect(self.open_settings)
        top.addWidget(self.btn_settings)
        self.btn_more = QPushButton()
        self.btn_more.setObjectName("IconButton")
        self.btn_more.setIcon(icons.icon("more", theme.TEXT_DIM))
        self.btn_more.setToolTip("More")
        menu = QMenu(self.btn_more)
        menu.addAction(icons.icon("download", theme.TEXT_DIM), "Update bezel lists && PS1 database",
                       self.update_data)
        menu.addAction(icons.icon("folder", theme.TEXT_DIM), "Open data && backups folder", lambda:
                       QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.engine.data_root))))
        menu.addSeparator()
        menu.addAction(icons.icon("sparkle", theme.TEXT_DIM), "Check for updates…",
                       lambda: self.check_for_updates(manual=True))
        menu.addAction(icons.icon("info", theme.TEXT_DIM), "About Bezel Builder", self.about)
        self.btn_more.setMenu(menu)
        top.addWidget(self.btn_more)
        cl.addLayout(top)
        self.update_banner = UpdateBanner(k)
        self.update_banner.update_clicked.connect(self.install_update)
        cl.addWidget(self.update_banner)
        srow = QHBoxLayout()
        self.summary = QLabel("")
        self.summary.setObjectName("Summary")
        self.summary.setTextFormat(Qt.RichText)
        srow.addWidget(self.summary, 1)
        self.btn_system_toggle = QPushButton()
        self.btn_system_toggle.setObjectName("Ghost")
        self.btn_system_toggle.clicked.connect(self._toggle_current_system)
        self.btn_system_toggle.hide()
        srow.addWidget(self.btn_system_toggle)
        cl.addLayout(srow)

        self.stack = QStackedWidget()
        self.model = GameModel(self.engine, self.thumbs, self)
        self.proxy = GameFilter(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.low_threshold = self.engine.settings.low_confidence_below
        self.grid = QListView()
        self.grid.setObjectName("Grid")
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(QListView.ExtendedSelection)     # Ctrl/Shift-click, Ctrl+A
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        self.grid.setMouseTracking(True)
        self.grid.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.grid.verticalScrollBar().setSingleStep(int(24 * k))
        self.delegate = CardDelegate(k, self.grid)
        self.grid.setItemDelegate(self.delegate)
        self.grid.setModel(self.proxy)
        self.grid.selectionModel().currentChanged.connect(self._current_changed)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self._selection_changed())
        self.grid.verticalScrollBar().valueChanged.connect(lambda _: self._scroll_timer.start())
        self._scroll_timer = QTimer(self, singleShot=True, interval=120)
        self._scroll_timer.timeout.connect(self._refresh_visible_thumbs)
        self.stack.addWidget(self.grid)
        self.empty = EmptyState(k)
        self.stack.addWidget(self.empty)
        cl.addWidget(self.stack, 1)

        # ---- detail
        self.detail = DetailPanel(self.engine, self.thumbs, k)
        self.detail.choice_changed.connect(self._choice_changed)
        self.detail.bulk_requested.connect(self._bulk)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(centre)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([int(900 * k), int(430 * k)])
        split.setHandleWidth(1)
        split.setChildrenCollapsible(False)
        self.detail.setMinimumWidth(int(380 * k))
        body.addWidget(split, 1)

        # ---- bottom bar
        bottom = QFrame()
        bottom.setObjectName("BottomBar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(int(18 * k), int(12 * k), int(18 * k), int(12 * k))
        bl.setSpacing(int(14 * k))
        col = QVBoxLayout()
        col.setSpacing(int(5 * k))
        self.status_label = QLabel("")
        self.status_label.setObjectName("Dim")
        col.addWidget(self.status_label)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(int(8 * k))
        self.progress.hide()
        col.addWidget(self.progress)
        bl.addLayout(col, 1)
        self.btn_undo = QPushButton(" Undo all")
        self.btn_undo.setObjectName("Danger")
        self.btn_undo.setIcon(icons.icon("undo", theme.DANGER, disabled=theme.TEXT_FAINT))
        self.btn_undo.setToolTip("Revert every file Bezel Builder has written (restores your backups)")
        self.btn_undo.clicked.connect(self.undo_all)
        bl.addWidget(self.btn_undo)
        self.btn_apply = QPushButton(" Apply bezels")
        self.btn_apply.setObjectName("Primary")
        self.btn_apply.setIcon(icons.icon("sparkle", "#ffffff", int(18 * k), None))
        self.btn_apply.setToolTip("Write per-game configs for the games in view (Ctrl+Enter)")
        self.btn_apply.clicked.connect(self.apply)
        bl.addWidget(self.btn_apply)
        outer.addWidget(bottom)

        self.toast = Toast(root, k)

        for seq, fn in ((QKeySequence.Find, lambda: self.search.setFocus()), ("F5", self.load),
                        ("Ctrl+Return", self.apply), ("Ctrl+,", self.open_settings)):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(fn)
            self.addAction(a)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.toast.isVisible():
            self.toast._place()

    # ================================================================ status
    def _update_emulators(self) -> None:
        e = self.engine
        items = []
        if e.retroarch:
            from ..writers.retroarch import installed_cores
            cores = installed_cores(e.retroarch)
            from ..paths import RETRODECK_ID
            kind = ("RetroDECK" if RETRODECK_ID in str(e.retroarch.root)
                    else "Flatpak" if e.retroarch.flatpak else "native")
            n = f" · {len(cores)} cores" if cores else ""
            items.append(("RetroArch", e.settings.enable_retroarch,
                          f"{kind}{n}" if e.settings.enable_retroarch else "off"))
        else:
            items.append(("RetroArch", False, "not found"))
        if e.duckstation:
            items.append(("DuckStation", e.settings.enable_duckstation,
                          ("RetroDECK" if e.duckstation.kind == "retrodeck" else e.duckstation.kind.capitalize())
                          if e.settings.enable_duckstation else "off"))
        else:
            items.append(("DuckStation", False, "not found"))
        self.emu_status.set(items)

    def _idle_status(self) -> None:
        n = len(self.engine.manifest.files)
        games = len({r.game for r in self.engine.manifest.files.values() if r.game})
        if n:
            self.status_label.setText(f"Bezels installed for {games} game{'s' if games != 1 else ''} "
                                      f"({n} files). Everything can be undone.")
        elif not self.engine.games:
            self.status_label.setText("Choose your ROM folder to begin.")
        else:
            self.status_label.setText("Nothing applied yet. Review the matches, then press Apply.")
        self.btn_undo.setEnabled(bool(n) and not self.busy)

    # ================================================================ busy / progress
    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self.busy = busy
        for b in (self.btn_apply, self.btn_undo, self.btn_rescan, self.btn_settings, self.btn_more):
            b.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)
            self.status_label.setText(msg)
        else:
            self._idle_status()
            self._update_summary()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
            self.status_label.setText(f"{msg}…  {done} of {total}")
        else:
            self.status_label.setText(msg)

    def _run(self, fn, done, msg: str) -> None:
        self._set_busy(True, msg)
        t = Task(fn)
        t.signals.progress.connect(self._on_progress)
        t.signals.finished.connect(done)
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _failed(self, msg: str) -> None:
        self._set_busy(False)
        self.toast.show_message("Something went wrong", msg, "error", 12000)

    # ================================================================ loading
    def load(self) -> None:
        if self.busy:
            return
        eng = self.engine
        if not eng.rom_root or not eng.rom_root.is_dir():
            self._show_empty("gamepad", "Welcome to Bezel Builder",
                             "Point it at your ROM folder to get started.\n"
                             "EmuDeck keeps ROMs in ~/Emulation/roms; RetroDECK's folder is found automatically.", "Choose ROM folder…",
                             self.choose_rom_folder)
            return

        def work(progress):
            progress(0, 0, "Scanning your ROM folder…")
            eng.scan()
            eng.identify(progress)
            eng.match_all(progress)
            return True

        self.thumbs.clear_queue()
        self._run(work, self._loaded, "Scanning your ROM folder…")

    def _show_empty(self, icon, title, text, button="", slot=None) -> None:
        self.empty.set(icon, title, text, button, slot)
        self.stack.setCurrentWidget(self.empty)
        if not self.engine.games:
            self.model.reset([])
            self.system_list.clear()
            self.summary.setText("")
        self._idle_status()
        self.btn_apply.setEnabled(False)

    def _loaded(self, _res) -> None:
        self._set_busy(False)
        self._warn_paths()
        games = self.engine.games
        if not games:
            self._show_empty("folder", "No games found",
                             f"Nothing Bezel Builder recognises in\n{self.engine.rom_root}",
                             "Choose another folder…", self.choose_rom_folder)
            return
        self.stack.setCurrentWidget(self.grid)
        self.model.reset(games)
        self._fill_systems()
        self._filters_changed()
        if self.proxy.rowCount():
            self.grid.setCurrentIndex(self.proxy.index(0, 0))

    def _fill_systems(self) -> None:
        self.system_list.blockSignals(True)
        self.system_list.clear()
        counts = Counter(g.system.key for g in self.engine.games)
        names = {g.system.key: g.system.name for g in self.engine.games}
        it = QListWidgetItem("All systems")
        it.setData(Qt.UserRole, None)
        it.setData(COUNT_ROLE, sum(counts.values()))
        self.system_list.addItem(it)
        off = set(self.engine.settings.no_bezel_systems)
        cur = self.system_list.property("current_key")
        for key in dict.fromkeys(g.system.key for g in self.engine.games):
            it = QListWidgetItem(names[key])
            it.setData(Qt.UserRole, key)
            it.setData(COUNT_ROLE, "off" if key in off else counts[key])
            it.setToolTip(f"{names[key]}: bezels turned off (right-click to turn on)" if key in off
                          else f"{names[key]} (right-click for options)")
            self.system_list.addItem(it)
        row = next((i for i in range(self.system_list.count())
                    if self.system_list.item(i).data(Qt.UserRole) == cur), 0)
        self.system_list.setCurrentRow(row)
        self.system_list.blockSignals(False)

    # ================================================================ filtering
    def _system_changed(self, row: int) -> None:
        it = self.system_list.item(row)
        key = it.data(Qt.UserRole) if it else None
        self.system_list.setProperty("current_key", key)
        self._update_system_toggle(key)
        self.proxy.set(systems=None if key is None else {key})
        self._after_filter()

    def _filters_changed(self, *_):
        self.proxy.set(categories={c for c, b in self.chips.items() if b.isChecked()},
                       low_only=self.low_only.isChecked(), text=self.search.text().strip(),
                       low_threshold=self.engine.settings.low_confidence_below)
        self._after_filter()

    def _after_filter(self) -> None:
        self._update_summary()
        if not self.engine.games:
            return
        if self.proxy.rowCount():
            if self.stack.currentWidget() is not self.grid:
                self.stack.setCurrentWidget(self.grid)
        else:
            self._show_empty("search", "No games match", "Try another search, system or status filter.",
                             "Clear filters", self.clear_filters)

    def clear_filters(self) -> None:
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        for b in self.chips.values():
            b.blockSignals(True)
            b.setChecked(True)
            b.blockSignals(False)
        self.low_only.blockSignals(True)
        self.low_only.setChecked(False)
        self.low_only.blockSignals(False)
        self.system_list.setCurrentRow(0)
        self._filters_changed()

    def _visible_games(self):
        return [self.proxy.index(r, 0).data(GameRole) for r in range(self.proxy.rowCount())]

    def _update_summary(self) -> None:
        eng = self.engine
        # chip counts follow the system + search filters (not the status filters themselves)
        scope = [g for g in eng.games
                 if (self.proxy.systems is None or g.system.key in self.proxy.systems)]
        text = self.search.text().strip().lower()
        if text:
            scope = [g for g in scope if all(t in f"{g.display_title} {g.path.name}".lower() for t in text.split())]
        cats = Counter(eng.matches[g.key].category for g in scope if g.key in eng.matches)
        for cat, b in self.chips.items():
            b.setText(f"{theme.STATUS_LABELS[cat]}   {cats[cat]}")
        games = self._visible_games()
        ready = [g for g in games if eng.matches.get(g.key) and eng.matches[g.key].entry]
        review = sum(1 for g in scope if eng.matches.get(g.key) and not eng.matches[g.key].deliberate and
                     (eng.matches[g.key].category in ("fuzzy", "fallback", "none") or
                      eng.matches[g.key].score < eng.settings.low_confidence_below))
        applied = self.model.applied_keys()
        n_applied = sum(1 for g in games if g.key in applied)
        parts = [f"<b style='color:{theme.TEXT}'>{len(games)}</b> games shown",
                 f"<b style='color:{theme.TEXT}'>{len(ready)}</b> with a bezel"]
        if n_applied:
            parts.append(f"<span style='color:{theme.STATUS_COLORS['exact']}'>✓ {n_applied} applied</span>")
        if review:
            parts.append(f"<span style='color:{theme.STATUS_COLORS['fuzzy']}'>{review} worth a look</span>")
        self.summary.setText("  ·  ".join(parts))
        n = len(ready)
        to_remove = sum(1 for g in games if g.key in applied and not (
            eng.matches.get(g.key) and eng.matches[g.key].entry))
        if n:
            self.btn_apply.setText(f" Apply {n} bezel{'s' if n != 1 else ''}")
        elif to_remove:
            self.btn_apply.setText(" Apply changes")
        else:
            self.btn_apply.setText(" Apply bezels")
        self.btn_apply.setEnabled(bool(n or to_remove) and not self.busy)

    def _selected_games(self):
        return [i.data(GameRole) for i in self.grid.selectionModel().selectedIndexes()]

    def _current_changed(self, cur, _prev) -> None:
        if len(self.grid.selectionModel().selectedIndexes()) > 1:
            return
        self.detail.show_game(cur.data(GameRole) if cur.isValid() else None)

    def _selection_changed(self) -> None:
        games = self._selected_games()
        if len(games) > 1:
            self.detail.show_bulk(games)
        else:
            cur = self.grid.currentIndex()
            g = games[0] if games else (cur.data(GameRole) if cur.isValid() else None)
            if g is not self.detail.game:
                self.detail.show_game(g)

    def _after_bulk_change(self, games, title: str, body: str) -> None:
        self.engine.settings.save()
        self.model.refresh_all()
        self._fill_systems()
        self._filters_changed()
        games_sel = self._selected_games()
        if len(games_sel) > 1:
            self.detail.show_bulk(games_sel)
        else:   # refresh the single game's panel even if it's the same game
            cur = self.grid.currentIndex()
            self.detail.show_game(games_sel[0] if games_sel else (cur.data(GameRole) if cur.isValid() else None))
        self.toast.show_message(title, body, "info", 6000)

    def _bulk(self, games, none: bool) -> None:
        self.engine.set_choice_many(games, none=none)
        n = len(games)
        self._after_bulk_change(games, f"{n} game{'s' if n != 1 else ''}: " +
                                ("no bezel" if none else "back to automatic"),
                                "Press Apply to write the change" +
                                (" (installed bezels are removed)." if none else "."))

    def _set_system(self, key: str, enabled: bool) -> None:
        affected = self.engine.set_system_bezels(key, enabled)
        name = affected[0].system.name if affected else key
        self._after_bulk_change(affected, f"Bezels {'on' if enabled else 'off'} for {name}",
                                "Press Apply to " + ("install them." if enabled else
                                                     "remove any that are already installed."))
        self._update_system_toggle(key)

    def _update_system_toggle(self, key) -> None:
        if key is None:
            self.btn_system_toggle.hide()
            return
        name = next((g.system.name for g in self.engine.games if g.system.key == key), key)
        off = key in self.engine.settings.no_bezel_systems
        self.btn_system_toggle.setText(f" Turn bezels back on for {name}" if off else f" Turn off bezels for {name}")
        self.btn_system_toggle.setIcon(icons.icon("reset" if off else "ban",
                                                  theme.ACCENT_HOVER if off else theme.TEXT_DIM))
        self.btn_system_toggle.show()

    def _toggle_current_system(self) -> None:
        key = self.system_list.property("current_key")
        if key:
            self._set_system(key, key in self.engine.settings.no_bezel_systems)

    def _system_menu(self, pos) -> None:
        it = self.system_list.itemAt(pos)
        key = it.data(Qt.UserRole) if it else None
        if not key:
            return
        off = key in self.engine.settings.no_bezel_systems
        menu = QMenu(self)
        if off:
            menu.addAction(icons.icon("reset", theme.TEXT_DIM), f"Turn bezels back on for {it.text()}",
                           lambda: self._set_system(key, True))
        else:
            menu.addAction(icons.icon("ban", theme.DANGER), f"Turn off bezels for {it.text()}",
                           lambda: self._set_system(key, False))
        menu.exec(self.system_list.viewport().mapToGlobal(pos))

    def _grid_menu(self, pos) -> None:
        idx = self.grid.indexAt(pos)
        if idx.isValid() and not self.grid.selectionModel().isSelected(idx):
            self.grid.setCurrentIndex(idx)
        games = self._selected_games()
        if not games:
            return
        n = len(games)
        what = games[0].display_title if n == 1 else f"{n} games"
        menu = QMenu(self)
        menu.addAction(icons.icon("ban", theme.DANGER), f"No bezel for {what}", lambda: self._bulk(games, True))
        if any(g.key in self.engine.settings.choices for g in games):
            menu.addAction(icons.icon("reset", theme.TEXT_DIM), "Reset to automatic match",
                           lambda: self._bulk(games, False))
        menu.addSeparator()
        menu.addAction("Select all in view  (Ctrl+A)", self.grid.selectAll)
        menu.exec(self.grid.viewport().mapToGlobal(pos))

    def _choice_changed(self, key: str) -> None:
        self.model.refresh_game(key)
        self._update_summary()
        self.toast.show_message("Choice saved", "It will be written the next time you press Apply.", "info",
                                3500)

    def _refresh_visible_thumbs(self) -> None:
        self.thumbs.clear_queue()
        self.grid.viewport().update()

    # ================================================================ actions
    def _screen_res(self):
        scr = self.screen()
        if scr is None:
            return None
        s = scr.size() * scr.devicePixelRatio()
        return (int(s.width()), int(s.height()))

    def apply(self) -> None:
        if self.busy:
            return
        games = self._visible_games()
        if not games:
            return
        eng, res = self.engine, self._screen_res()
        self._run(lambda p: eng.plan(p, games, detected_res=res), self._planned, "Preparing…")

    def _planned(self, plan) -> None:
        self._set_busy(False)
        eng = self.engine
        status = Counter(eng.op_status(op) for op in plan.ops)
        todo = [op for op in plan.ops if eng.op_status(op) != "unchanged"]
        ra = sum(1 for op in todo if op.kind == "ra-cfg")
        ds = sum(1 for op in todo if op.kind == "ini")
        backups = status["backup+merge"] + status["backup+overwrite"]
        if not todo and not plan.stale:
            if plan.ops:
                self.toast.show_message("Already up to date", "Every bezel in view is already applied.", "ok")
            else:
                self._explain_nothing(plan)
            return
        games = len({op.game for op in todo if op.kind in ("ra-cfg", "ini")}) or len({op.game for op in todo})
        rows = [f"RetroArch game overrides: <b>{ra}</b>", f"DuckStation game settings: <b>{ds}</b>",
                f"Bezel images installed: <b>{sum(1 for op in todo if op.kind == 'image')}</b>"]
        text = (f"<p style='font-size:15px'><b>Apply bezels to {games} game{'s' if games != 1 else ''}?</b></p>"
                + "<br>".join(rows))
        notes = []
        if backups:
            notes.append(f"{backups} existing config file(s) will be backed up first; your other settings in them "
                         "are kept.")
        if plan.stale:
            notes.append(f"{len(plan.stale)} earlier file(s) will be reverted.")
        if plan.skipped:
            reasons = Counter(plan.skipped.values())
            notes.append("Skipped: " + "; ".join(f"{n} × {why}" for why, n in reasons.most_common(3)) + ".")
        notes.append("You can undo all of this at any time.")
        text += "<p style='color:%s'>%s</p>" % (theme.TEXT_DIM, "<br>".join(notes))
        box = QMessageBox(self)
        box.setWindowTitle("Apply bezels")
        box.setIconPixmap(icons.pixmap("sparkle", theme.ACCENT_HOVER, int(40 * self.k), 1.6))
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        details = [f"{eng.op_status(op):16} {op.path}" for op in todo[:400]]
        if plan.warnings:
            details = ["Warnings:"] + [f"  {w}" for w in plan.warnings[:50]] + [""] + details
        box.setDetailedText("\n".join(details))
        box.setStandardButtons(QMessageBox.Cancel)
        go = box.addButton("  Apply  ", QMessageBox.AcceptRole)
        go.setObjectName("Primary")
        go.style().unpolish(go)
        go.style().polish(go)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        self._run(lambda p: eng.apply(plan, p), self._applied, "Writing…")

    def _warn_paths(self) -> None:
        from .. import paths
        e = self.engine
        if getattr(self, "_warned_paths", False):
            return
        if paths.in_flatpak_sandbox():
            self._warned_paths = True
            QMessageBox.warning(
                self, "Started inside another app's sandbox",
                "Bezel Builder was started from inside another app's sandbox (for example Gear Lever's "
                "Launch button), so it can't see RetroArch's settings.\n\nClose it and start Bezel Builder from "
                "your application menu, Steam, or by double-clicking the AppImage in your file manager.")
        elif not e.retroarch and not e.duckstation:
            self._warned_paths = True
            self.toast.show_message("RetroArch and DuckStation not found",
                                    "Bezel Builder needs at least one of them to write bezels.", "warn", 15000,
                                    action=("Find them…", lambda: self.open_settings(tab=0)))

    def _explain_nothing(self, plan) -> None:
        """Nothing could be written: say exactly why, instead of failing silently."""
        eng = self.engine
        reasons = Counter(plan.skipped.values())
        hints = []
        if not eng.retroarch and not eng.duckstation:
            hints.append("Neither RetroArch nor DuckStation was found. Set their folders in Settings → Paths.")
        if not eng.settings.enable_retroarch and not eng.settings.enable_duckstation:
            hints.append("Both RetroArch and DuckStation are switched off in Settings → Paths.")
        if any("download" in r for r in reasons):
            hints.append("Bezel images couldn't be downloaded. Check your internet connection; "
                         "images that downloaded once work offline afterwards.")
        if any("core" in r for r in reasons):
            hints.append("No RetroArch core for these systems was found. Install the cores in RetroArch "
                         "(Main Menu → Online Updater → Core Downloader) or through EmuDeck.")
        text = "<p style='font-size:15px'><b>Nothing could be applied</b></p>"
        if reasons:
            text += "<br>".join(f"{n} game{'s' if n != 1 else ''}: {why}" for why, n in reasons.most_common(5))
        if hints:
            text += "<p style='color:%s'>%s</p>" % (theme.TEXT_DIM, "<br><br>".join(hints))
        log = eng.data_root / "last-apply.log"
        text += f"<p style='color:{theme.TEXT_FAINT}'>Full report: {log}</p>"
        box = QMessageBox(self)
        box.setWindowTitle("Nothing to apply")
        box.setIcon(QMessageBox.Warning)
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        if plan.warnings:
            box.setDetailedText("\n".join(plan.warnings[:100]))
        box.addButton(QMessageBox.Ok)
        opn = box.addButton("Open report", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is opn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(log)))

    def _applied(self, counts) -> None:
        self.model.refresh_all()
        self._set_busy(False)
        errs = getattr(self.engine, "last_errors", [])
        body = f"{counts['written']} files written"
        if counts["unchanged"]:
            body += f", {counts['unchanged']} already up to date"
        if counts["removed"]:
            body += f", {counts['removed']} reverted"
        body += ". Launch a game to see it."
        if errs:
            self.toast.show_message(f"Applied with {len(errs)} error(s)", body + "\n" + "\n".join(errs[:3]), "warn",
                                    12000)
        else:
            self.toast.show_message("Bezels applied", body, "ok")

    def undo_all(self) -> None:
        n = len(self.engine.manifest.files)
        if not n or self.busy:
            return
        r = QMessageBox.question(self, "Undo all",
                                 f"Revert all {n} files written by Bezel Builder?\n\n"
                                 "Files it created are deleted and files it changed are restored from backup. "
                                 "If you edited one of them since, only Bezel Builder's settings are removed "
                                 "from it.", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        eng = self.engine

        def work(progress):
            progress(0, 0, "Reverting…")
            return eng.undo_all()

        self._run(work, self._undone, "Reverting…")

    def _undone(self, rep) -> None:
        self.model.refresh_all()
        self._set_busy(False)
        if rep.errors:
            self.toast.show_message("Undo finished with errors", "\n".join(rep.errors[:3]), "warn", 12000)
        else:
            self.toast.show_message("Everything reverted",
                                    f"{len(rep.deleted)} files removed, {len(rep.restored)} restored from backup.",
                                    "ok")

    def choose_rom_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose your ROM folder", str(Path.home()))
        if d:
            self.engine.settings.rom_root = d
            self.engine.settings.save()
            self.engine.rom_root = Path(d)
            self.load()

    def open_settings(self, tab: int = 0) -> None:
        if self.busy:
            return
        s = self.engine.settings
        present = {g.system.key for g in self.engine.games}
        dlg = SettingsDialog(s, self.engine, self._screen_res(), present, self, tab=tab if isinstance(tab, int) else 0)
        if not dlg.exec():
            return

        def snap():
            return (s.rom_root, s.retroarch_root, s.duckstation_root, s.style, s.fallback, s.min_fuzzy_score,
                    tuple(s.disabled_systems), s.large_text, s.enable_retroarch, s.enable_duckstation)
        before = snap()
        dlg.apply_to(s)
        s.save()
        if before != snap():
            self.rebuild_requested.emit()   # new engine + window with the new settings
        else:
            self._filters_changed()
            self.detail.show_game(self.detail.game)
            self.toast.show_message("Settings saved", "", "ok", 2500)

    def update_data(self) -> None:
        if self.busy:
            return
        eng = self.engine
        systems = sorted({g.system.bezel_system for g in eng.games})

        def work(progress):
            from ..identify import gamedb
            errors, n = [], 0
            jobs = [(sid, s) for sid in eng.sources for s in systems]
            for i, (sid, sysname) in enumerate(jobs):
                progress(i, len(jobs), f"Updating bezel list for {sysname}")
                src = eng.sources[sid]
                if hasattr(src, "refresh"):
                    try:
                        src.refresh(sysname)
                        n += 1
                    except Exception as e:  # noqa: BLE001
                        errors.append(f"{sysname} ({sid}): {e}")
            progress(len(jobs), len(jobs), "Updating the PS1 game database")
            try:
                eng._gamedb = gamedb.update(eng.cache_root / "duckstation")
                eng._gamedb_tried = True
            except Exception as e:  # noqa: BLE001
                errors.append(f"PS1 database: {e}")
            eng._indexes.clear()
            return n, errors

        def done(res):
            n, errors = res
            self._set_busy(False)
            if errors:
                self.toast.show_message(f"Updated {n} bezel lists, {len(errors)} failed",
                                        "The lists bundled with the app are still used.\n" + "\n".join(errors[:3]),
                                        "warn", 12000)
            else:
                self.toast.show_message("Up to date", f"Refreshed {n} bezel lists and the PS1 database.", "ok")
            self.load()

        self._run(work, done, "Updating…")

    # ================================================================ self-update
    def _announce_update(self) -> None:
        """After an update, say so once (with a link to the release notes)."""
        from .. import updater
        s = self.engine.settings
        prev, s.last_seen_version = s.last_seen_version, __version__
        s.save()
        if prev and updater.is_newer(__version__, prev):
            url = QUrl(f"{updater.RELEASES_PAGE}/tag/v{__version__}")
            self.toast.show_message(f"Updated to {__version__}",
                                    f"You were on {prev}. Your settings and applied bezels were kept.", "ok", 9000,
                                    action=("What's new", lambda: QDesktopServices.openUrl(url)))

    def check_for_updates(self, manual: bool = False) -> None:
        from .. import updater

        def work(_p):
            return updater.check()

        def done(rel):
            self._release = rel
            if rel:
                self.update_banner.show_release(rel, updater.running_appimage() is not None)
            elif manual:
                self.toast.show_message("You're up to date", f"Bezel Builder {__version__} is the latest version.",
                                        "ok")

        def failed(msg):
            if manual:
                self.toast.show_message("Couldn't check for updates", msg, "warn", 8000)

        t = Task(work)
        t.signals.finished.connect(done)
        t.signals.failed.connect(failed)
        self.pool.start(t)

    def install_update(self) -> None:
        import threading

        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QProgressDialog

        from .. import updater
        rel = self._release
        if rel is None:
            return
        if updater.running_appimage() is None:
            QDesktopServices.openUrl(QUrl(rel.page))      # running from source: open the release page
            return
        cancel = threading.Event()
        dlg = QProgressDialog(f"Downloading Bezel Builder {rel.version}…", "Cancel", 0, 100, self)
        dlg.setWindowTitle("Updating")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.canceled.connect(cancel.set)
        dlg.show()

        def work(progress):
            return updater.download_and_install(rel, progress=lambda d, t: progress(d, t, "download"),
                                                cancel=cancel)

        def on_progress(d, t, _m):
            if t:
                dlg.setValue(int(d * 100 / t))
                dlg.setLabelText(f"Downloading Bezel Builder {rel.version}…  {d // 1048576} of {t // 1048576} MB")

        def done(path):
            dlg.close()
            self.update_banner.hide()
            r = QMessageBox.question(self, "Update installed",
                                     f"Bezel Builder {rel.version} is installed.\n\nRestart now to use it?",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r == QMessageBox.Yes:
                self.engine.settings.save()
                QProcess.startDetached(str(path), [])
                from PySide6.QtWidgets import QApplication
                QApplication.quit()

        def failed(msg):
            dlg.close()
            if "Cancelled" not in msg:
                self.toast.show_message("Update failed", msg + "\nYour current version is unchanged.", "error",
                                        12000)

        t = Task(work)
        t.signals.progress.connect(on_progress)
        t.signals.finished.connect(done)
        t.signals.failed.connect(failed)
        self.pool.start(t)

    def about(self) -> None:
        QMessageBox.about(self, "About Bezel Builder",
                          f"<b>Bezel Builder {__version__}</b><br>Per-game bezels for RetroArch and DuckStation."
                          "<br><br>Bezel artwork by <a href='https://github.com/thebezelproject'>The Bezel Project</a>, "
                          "downloaded on demand. PS1 game data from DuckStation's game database. "
                          "CHD reading by libchdr (BSD-3).<br><br>"
                          f"Data: {self.engine.data_root}")

    def closeEvent(self, e) -> None:
        self.thumbs.clear_queue()
        self.engine.settings.save()
        super().closeEvent(e)
