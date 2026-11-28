"""Main window."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..engine import Engine
from . import theme
from .detail import DetailPanel
from .library import CardDelegate, GameFilter, GameModel, GameRole
from .settings_dialog import SettingsDialog
from .workers import Task, ThumbnailLoader

ASSETS = Path(__file__).resolve().parent / "assets"


def dot_icon(color: str, size: int = 12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(pm)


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
        QTimer.singleShot(0, self.load)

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
        side.setFixedWidth(int(250 * k))
        sl = QVBoxLayout(side)
        sl.setContentsMargins(int(16 * k), int(18 * k), int(12 * k), int(14 * k))
        sl.setSpacing(int(6 * k))
        brand = QHBoxLayout()
        if (ASSETS / "icon.png").is_file():
            ic = QLabel()
            ic.setPixmap(QPixmap(str(ASSETS / "icon.png")).scaled(int(36 * k), int(36 * k), Qt.KeepAspectRatio,
                                                                    Qt.SmoothTransformation))
            brand.addWidget(ic)
        tcol = QVBoxLayout()
        tcol.setSpacing(0)
        t = QLabel("Bezel Builder")
        t.setObjectName("AppTitle")
        st = QLabel(f"v{__version__} · RetroArch + DuckStation")
        st.setObjectName("AppSubtitle")
        tcol.addWidget(t)
        tcol.addWidget(st)
        brand.addLayout(tcol, 1)
        sl.addLayout(brand)

        lab = QLabel("SYSTEMS")
        lab.setObjectName("SectionLabel")
        sl.addWidget(lab)
        self.system_list = QListWidget()
        self.system_list.setObjectName("SystemList")
        self.system_list.currentRowChanged.connect(self._system_changed)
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
            b.setIcon(dot_icon(theme.STATUS_COLORS[cat], int(12 * k)))
            b.toggled.connect(self._filters_changed)
            self.chips[cat] = b
            sl.addWidget(b)
        self.low_only = QPushButton("Low confidence only")
        self.low_only.setObjectName("Chip")
        self.low_only.setCheckable(True)
        self.low_only.setToolTip("Fuzzy, system-bezel and unmatched games, plus anything under the "
                                 "confidence threshold in Settings")
        self.low_only.toggled.connect(self._filters_changed)
        sl.addSpacing(int(6 * k))
        sl.addWidget(self.low_only)
        body.addWidget(side)

        # ---- centre: top bar + grid
        centre = QWidget()
        cl = QVBoxLayout(centre)
        cl.setContentsMargins(int(18 * k), int(14 * k), int(12 * k), 0)
        cl.setSpacing(int(10 * k))
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search games…   (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self._search_timer = QTimer(self, singleShot=True, interval=180)
        self._search_timer.timeout.connect(self._filters_changed)
        top.addWidget(self.search, 1)
        self.btn_rescan = QPushButton("Rescan")
        self.btn_rescan.setToolTip("Scan the ROM folder again (F5)")
        self.btn_rescan.clicked.connect(self.load)
        top.addWidget(self.btn_rescan)
        self.btn_settings = QPushButton("Settings")
        self.btn_settings.clicked.connect(self.open_settings)
        top.addWidget(self.btn_settings)
        self.btn_more = QPushButton("More")
        menu = QMenu(self.btn_more)
        menu.addAction("Update bezel lists && PS1 database", self.update_data)
        menu.addAction("Open data && backups folder", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.engine.data_root))))
        menu.addSeparator()
        menu.addAction("About Bezel Builder", self.about)
        self.btn_more.setMenu(menu)
        top.addWidget(self.btn_more)
        cl.addLayout(top)
        self.summary = QLabel("")
        self.summary.setObjectName("Summary")
        self.summary.setTextFormat(Qt.RichText)
        cl.addWidget(self.summary)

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
        self.grid.setSelectionMode(QListView.SingleSelection)
        self.grid.setMouseTracking(True)
        self.grid.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.grid.verticalScrollBar().setSingleStep(int(24 * k))
        self.delegate = CardDelegate(k, self.grid)
        self.grid.setItemDelegate(self.delegate)
        self.grid.setModel(self.proxy)
        self.grid.selectionModel().currentChanged.connect(self._current_changed)
        self.grid.verticalScrollBar().valueChanged.connect(lambda _: self._scroll_timer.start())
        self._scroll_timer = QTimer(self, singleShot=True, interval=120)
        self._scroll_timer.timeout.connect(self._refresh_visible_thumbs)
        self.stack.addWidget(self.grid)

        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch(1)
        self.empty_label = QLabel("")
        self.empty_label.setObjectName("EmptyState")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        el.addWidget(self.empty_label)
        self.empty_btn = QPushButton("Choose ROM folder…")
        self.empty_btn.clicked.connect(self.choose_rom_folder)
        hb = QHBoxLayout()
        hb.addStretch(1)
        hb.addWidget(self.empty_btn)
        hb.addStretch(1)
        el.addLayout(hb)
        el.addStretch(2)
        self.stack.addWidget(self.empty)
        cl.addWidget(self.stack, 1)

        # ---- detail
        self.detail = DetailPanel(self.engine, self.thumbs, k)
        self.detail.choice_changed.connect(self._choice_changed)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(centre)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([int(900 * k), int(420 * k)])
        split.setHandleWidth(1)
        self.detail.setMinimumWidth(int(360 * k))
        body.addWidget(split, 1)

        # ---- bottom bar
        bottom = QFrame()
        bottom.setObjectName("BottomBar")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(int(18 * k), int(12 * k), int(18 * k), int(12 * k))
        bl.setSpacing(int(14 * k))
        self.btn_undo = QPushButton("Undo all")
        self.btn_undo.setObjectName("Danger")
        self.btn_undo.setToolTip("Revert every file Bezel Builder has written (restores backups)")
        self.btn_undo.clicked.connect(self.undo_all)
        bl.addWidget(self.btn_undo)
        col = QVBoxLayout()
        col.setSpacing(int(4 * k))
        self.status_label = QLabel("")
        self.status_label.setObjectName("Dim")
        col.addWidget(self.status_label)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(int(8 * k))
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        col.addWidget(self.progress)
        bl.addLayout(col, 1)
        self.btn_apply = QPushButton("Apply bezels")
        self.btn_apply.setObjectName("Primary")
        self.btn_apply.setToolTip("Write per-game configs for the games in view (Ctrl+Enter)")
        self.btn_apply.clicked.connect(self.apply)
        bl.addWidget(self.btn_apply)
        outer.addWidget(bottom)

        for seq, fn in ((QKeySequence.Find, lambda: self.search.setFocus()), ("F5", self.load),
                        ("Ctrl+Return", self.apply), ("Ctrl+,", self.open_settings)):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(fn)
            self.addAction(a)

    # ================================================================ loading
    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self.busy = busy
        for b in (self.btn_apply, self.btn_undo, self.btn_rescan, self.btn_settings, self.btn_more):
            b.setEnabled(not busy)
        if busy:
            self.progress.setRange(0, 0)
            self.status_label.setText(msg)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(1 if msg else 0)
            self._update_undo()

    def _on_progress(self, done: int, total: int, msg: str) -> None:
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
        self.status_label.setText(f"{msg}  {done}/{total}" if total else msg)

    def _run(self, fn, done, msg: str) -> None:
        self._set_busy(True, msg)
        t = Task(fn)
        t.signals.progress.connect(self._on_progress)
        t.signals.finished.connect(done)
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _failed(self, msg: str) -> None:
        self._set_busy(False)
        self.status_label.setText("Something went wrong")
        QMessageBox.critical(self, "Bezel Builder", msg)

    def load(self) -> None:
        if self.busy:
            return
        eng = self.engine
        if not eng.rom_root or not eng.rom_root.is_dir():
            self._show_empty("No ROM folder found.\nEmuDeck usually keeps ROMs in ~/Emulation/roms.")
            return

        def work(progress):
            progress(0, 0, "Scanning ROM folder…")
            eng.scan()
            eng.identify(progress)
            eng.match_all(progress)
            return True

        self.thumbs.clear_queue()
        self._run(work, self._loaded, "Scanning ROM folder…")

    def _show_empty(self, msg: str) -> None:
        self.empty_label.setText(msg)
        self.stack.setCurrentWidget(self.empty)
        self.model.reset([])
        self.system_list.clear()
        self.summary.setText("")
        self.status_label.setText("")
        self._update_undo()

    def _loaded(self, _res) -> None:
        self._set_busy(False)
        games = self.engine.games
        if not games:
            self._show_empty(f"No games found in\n{self.engine.rom_root}")
            return
        self.stack.setCurrentWidget(self.grid)
        self.model.reset(games)
        self._fill_systems()
        self._filters_changed()
        self.status_label.setText(f"Ready · {self._paths_summary()}")
        if self.proxy.rowCount():
            self.grid.setCurrentIndex(self.proxy.index(0, 0))

    def _paths_summary(self) -> str:
        e = self.engine
        parts = []
        parts.append("RetroArch ✓" if e.retroarch and e.settings.enable_retroarch else "RetroArch ✗")
        parts.append("DuckStation ✓" if e.duckstation and e.settings.enable_duckstation else "DuckStation ✗")
        return " · ".join(parts)

    def _fill_systems(self) -> None:
        self.system_list.blockSignals(True)
        self.system_list.clear()
        counts = Counter(g.system.key for g in self.engine.games)
        names = {g.system.key: g.system.name for g in self.engine.games}
        it = QListWidgetItem(f"All systems   {sum(counts.values())}")
        it.setData(Qt.UserRole, None)
        self.system_list.addItem(it)
        for key in dict.fromkeys(g.system.key for g in self.engine.games):
            it = QListWidgetItem(f"{names[key]}   {counts[key]}")
            it.setData(Qt.UserRole, key)
            it.setToolTip(names[key])
            self.system_list.addItem(it)
        self.system_list.setCurrentRow(0)
        self.system_list.blockSignals(False)

    # ================================================================ filtering
    def _system_changed(self, row: int) -> None:
        it = self.system_list.item(row)
        key = it.data(Qt.UserRole) if it else None
        self.proxy.set(systems=None if key is None else {key})
        self._update_summary()

    def _filters_changed(self, *_):
        self.proxy.set(categories={c for c, b in self.chips.items() if b.isChecked()},
                       low_only=self.low_only.isChecked(), text=self.search.text().strip(),
                       low_threshold=self.engine.settings.low_confidence_below)
        self._update_summary()

    def _visible_games(self):
        return [self.proxy.index(r, 0).data(GameRole) for r in range(self.proxy.rowCount())]

    def _update_summary(self) -> None:
        games = self._visible_games()
        c = Counter(self.engine.matches[g.key].category for g in games if g.key in self.engine.matches)
        parts = [f"<b style='color:{theme.TEXT}'>{len(games)}</b> games in view"]
        for cat, label in theme.STATUS_LABELS.items():
            if c[cat]:
                parts.append(f"<span style='color:{theme.STATUS_COLORS[cat]}'>●</span> {c[cat]} {label.lower()}")
        self.summary.setText("   ".join(parts))
        n = len([g for g in games if self.engine.matches.get(g.key) and self.engine.matches[g.key].entry])
        self.btn_apply.setText(f"Apply {n} bezel{'s' if n != 1 else ''}" if n else "Apply bezels")
        self.btn_apply.setEnabled(bool(n) and not self.busy)

    def _current_changed(self, cur, _prev) -> None:
        self.detail.show_game(cur.data(GameRole) if cur.isValid() else None)

    def _choice_changed(self, key: str) -> None:
        self.model.refresh_game(key)
        self._update_summary()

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
            QMessageBox.information(self, "Bezel Builder", "Everything is already up to date.")
            return
        games = len({op.game for op in todo if op.kind in ("ra-cfg", "ini")}) or len({op.game for op in todo})
        text = (f"<b>Write bezels for {games} game{'s' if games != 1 else ''}?</b><br><br>"
                f"RetroArch overrides: {ra}<br>DuckStation game settings: {ds}<br>"
                f"Bezel images: {sum(1 for op in todo if op.kind == 'image')}<br>")
        if backups:
            text += f"<br>{backups} existing file(s) will be backed up and merged (your other settings are kept)."
        if plan.stale:
            text += f"<br>{len(plan.stale)} earlier file(s) will be reverted."
        if plan.skipped:
            reasons = Counter(plan.skipped.values())
            text += "<br>Skipped: " + "; ".join(f"{n} × {why}" for why, n in reasons.most_common(4))
        text += "<br><br>Everything can be reverted with <i>Undo all</i>."
        box = QMessageBox(self)
        box.setWindowTitle("Apply bezels")
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        details = [f"{eng.op_status(op):16} {op.path}" for op in todo[:400]]
        if plan.warnings:
            details = ["Warnings:"] + [f"  {w}" for w in plan.warnings[:50]] + [""] + details
        box.setDetailedText("\n".join(details))
        box.setStandardButtons(QMessageBox.Cancel)
        go = box.addButton("Apply", QMessageBox.AcceptRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        self._run(lambda p: eng.apply(plan, p), self._applied, "Writing…")

    def _applied(self, counts) -> None:
        self._set_busy(False, "done")
        errs = getattr(self.engine, "last_errors", [])
        self.status_label.setText(
            f"Applied: {counts['written']} files written, {counts['unchanged']} unchanged"
            + (f", {counts['removed']} reverted" if counts["removed"] else "")
            + (f", {counts['errors']} errors" if counts["errors"] else ""))
        if errs:
            QMessageBox.warning(self, "Some files could not be written", "\n".join(errs[:30]))

    def _update_undo(self) -> None:
        n = len(self.engine.manifest.files)
        self.btn_undo.setEnabled(bool(n) and not self.busy)
        self.btn_undo.setText(f"Undo all ({n})" if n else "Undo all")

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
        self._set_busy(False, "done")
        self.status_label.setText("Undo complete: " + rep.summary())
        if rep.errors:
            QMessageBox.warning(self, "Undo", "\n".join(rep.errors[:30]))

    def choose_rom_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose your ROM folder", str(Path.home()))
        if d:
            self.engine.settings.rom_root = d
            self.engine.settings.save()
            self.engine.rom_root = Path(d)
            self.load()

    def open_settings(self) -> None:
        if self.busy:
            return
        s = self.engine.settings
        present = {g.system.key for g in self.engine.games}
        dlg = SettingsDialog(s, self.engine, self._screen_res(), present, self)
        if not dlg.exec():
            return
        before = (s.rom_root, s.retroarch_root, s.duckstation_root, s.style, s.fallback, s.min_fuzzy_score,
                  tuple(s.disabled_systems), s.large_text, s.enable_retroarch, s.enable_duckstation)
        dlg.apply_to(s)
        s.save()
        after = (s.rom_root, s.retroarch_root, s.duckstation_root, s.style, s.fallback, s.min_fuzzy_score,
                 tuple(s.disabled_systems), s.large_text, s.enable_retroarch, s.enable_duckstation)
        if before != after:
            self.rebuild_requested.emit()   # new engine + window with the new settings
        else:
            self._filters_changed()
            self.detail.show_game(self.detail.game)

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
                progress(i, len(jobs), f"Updating bezel list {sysname}")
                src = eng.sources[sid]
                if hasattr(src, "refresh"):
                    try:
                        src.refresh(sysname)
                        n += 1
                    except Exception as e:  # noqa: BLE001
                        errors.append(f"{sysname} ({sid}): {e}")
            progress(len(jobs), len(jobs), "Updating PS1 game database")
            try:
                eng._gamedb = gamedb.update(eng.cache_root / "duckstation")
                eng._gamedb_tried = True
            except Exception as e:  # noqa: BLE001
                errors.append(f"PS1 database: {e}")
            eng._indexes.clear()
            return n, errors

        def done(res):
            n, errors = res
            self._set_busy(False, "done")
            self.status_label.setText(f"Updated {n} bezel lists" + (f", {len(errors)} failed" if errors else ""))
            if errors:
                QMessageBox.warning(self, "Update", "Some updates failed (the bundled lists are still used):\n\n"
                                    + "\n".join(errors[:20]))
            self.load()

        self._run(work, done, "Updating…")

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
