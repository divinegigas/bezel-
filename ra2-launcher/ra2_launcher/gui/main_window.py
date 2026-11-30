"""The one window: set up the game files once, then pick a mod and press Play."""
from __future__ import annotations

import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import __version__, core, engine, gamefiles, mods, paths, veraconfig
from ..settings import Settings
from . import icons, theme

ASSETS = Path(__file__).resolve().parent / "assets"
ORIGINAL = "Original"


# --- background work ------------------------------------------------------------------------------

class _Signals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class Task(QRunnable):
    """Run ``fn(progress)`` on the thread pool and report back through Qt signals."""
    _live: set["Task"] = set()

    def __init__(self, fn: Callable):
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.signals = _Signals()
        Task._live.add(self)
        self.signals.finished.connect(lambda *_: Task._live.discard(self))
        self.signals.failed.connect(lambda *_: Task._live.discard(self))

    @Slot()
    def run(self) -> None:
        try:
            res = self.fn(lambda d, t, m: self._emit(self.signals.progress, d, t, m))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._emit(self.signals.failed, str(e) or type(e).__name__)
            return
        self._emit(self.signals.finished, res)

    @staticmethod
    def _emit(signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:        # window closed meanwhile
            pass


def run_task(fn, done=None, failed=None, progress=None) -> Task:
    t = Task(fn)
    if done:
        t.signals.finished.connect(done)
    if failed:
        t.signals.failed.connect(failed)
    if progress:
        t.signals.progress.connect(progress)
    QThreadPool.globalInstance().start(t)
    return t


# --- small widgets --------------------------------------------------------------------------------

def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def button(text: str, icon: str | None = None, name: str | None = None, slot=None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if icon:
        col = "#ffffff" if name in ("Primary", "Play") else theme.TEXT_DIM
        b.setIcon(icons.icon(icon, col, 18))
    b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def dot(ok: bool | None) -> str:
    col = theme.OK if ok else (theme.WARN if ok is None else theme.DANGER)
    return f"<span style='color:{col}'>●</span>"


class StatusCard(QFrame):
    """Vulkan / game files / engine, one line each."""

    def __init__(self):
        super().__init__()
        self.setObjectName("StatusCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)
        self.rows: dict[str, QLabel] = {}
        for key in ("vulkan", "game", "engine"):
            lab = QLabel()
            lab.setTextFormat(Qt.RichText)
            lab.setWordWrap(True)
            lay.addWidget(lab)
            self.rows[key] = lab

    def set(self, key: str, name: str, ok: bool | None, detail: str) -> None:
        self.rows[key].setText(f"{dot(ok)}&nbsp; <b>{name}</b>&nbsp; "
                               f"<span style='color:{theme.TEXT_FAINT}'>{detail}</span>")


# --- the window -----------------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None):
        super().__init__()
        self.settings = settings or Settings.load()
        self.status: core.Status | None = None
        self.sources: list[Path] = []
        self.chosen_source: Path | None = None
        self.proc = None
        self.busy = False
        self.setWindowTitle("RA2 Launcher")
        self.setAcceptDrops(True)
        self.resize(760, 640)
        self.setMinimumSize(620, 520)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(28, 22, 28, 18)
        outer.setSpacing(16)

        # Header
        head = QHBoxLayout()
        logo = QLabel()
        pm = QPixmap(str(ASSETS / "icon.png"))
        if not pm.isNull():
            pm = pm.scaled(88, 88, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(2.0)
            logo.setPixmap(pm)
        head.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label("RA2 Launcher", "AppTitle"))
        self.subtitle = label("Red Alert 2: Yuri's Revenge on VERA20K", "AppSubtitle")
        col.addWidget(self.subtitle)
        head.addLayout(col, 1)
        more = button("", "more", "IconButton")
        more.setToolTip("More")
        more.setMenu(self._more_menu())
        head.addWidget(more)
        outer.addLayout(head)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._setup_page())
        self.pages.addWidget(self._play_page())
        outer.addWidget(self.pages, 1)

        # Progress + status line (shared by both pages)
        self.progress = QProgressBar()
        self.progress.setMaximumHeight(10)
        self.progress.hide()
        outer.addWidget(self.progress)
        self.statusline = label("", "Faint")
        outer.addWidget(self.statusline)

        self.poll = QTimer(self, interval=500)
        self.poll.timeout.connect(self._check_game)
        self.refresh(scan_steam=True)

    # ---- pages ----

    def _setup_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        hero = QFrame()
        hero.setObjectName("Hero")
        h = QVBoxLayout(hero)
        h.setContentsMargins(24, 22, 24, 22)
        h.setSpacing(10)
        h.addWidget(label("Import your game files", "HeroTitle"))
        h.addWidget(label("VERA20K needs the files from your copy of Red Alert 2 + Yuri's Revenge. They're "
                          "copied once into the launcher, so after this the game no longer needs Steam.",
                          "Dim", wrap=True))
        self.source_label = label("Looking for your Steam install…", wrap=True)
        self.source_label.setTextFormat(Qt.RichText)
        h.addSpacing(4)
        h.addWidget(self.source_label)
        row = QHBoxLayout()
        self.import_btn = button("Import game files", "download", "Primary", self.do_import_game)
        row.addWidget(self.import_btn)
        row.addWidget(button("Choose folder…", "folder", slot=self.choose_source))
        row.addStretch(1)
        h.addSpacing(6)
        h.addLayout(row)
        lay.addWidget(hero)
        self.store_label = label("", "Faint", wrap=True)
        lay.addWidget(self.store_label)
        lay.addWidget(button("Change where game files are kept…", name="Link", slot=self.change_store),
                      0, Qt.AlignLeft)
        lay.addStretch(1)
        return w

    def _play_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        hero = QFrame()
        hero.setObjectName("Hero")
        h = QVBoxLayout(hero)
        h.setContentsMargins(26, 24, 26, 24)
        h.setSpacing(14)
        h.addWidget(label("Ready to play", "HeroTitle"))
        row = QHBoxLayout()
        row.setSpacing(14)
        mcol = QVBoxLayout()
        mcol.setSpacing(4)
        mcol.addWidget(label("ART / MOD", "SectionLabel"))
        self.mod_box = QComboBox()
        self.mod_box.setObjectName("ModPicker")
        self.mod_box.setMinimumWidth(240)
        self.mod_box.currentTextChanged.connect(self._mod_changed)
        mcol.addWidget(self.mod_box)
        row.addLayout(mcol, 1)
        self.play_btn = button("  PLAY", "play", "Play", self.play)
        self.play_btn.setIconSize(self.play_btn.iconSize() * 1.4)
        row.addWidget(self.play_btn, 0, Qt.AlignBottom)
        h.addLayout(row)
        hrow = QHBoxLayout()
        self.mod_hint = label("", "Faint", wrap=True)
        hrow.addWidget(self.mod_hint, 1)
        self.hd_check = QCheckBox("HD art")
        self.hd_check.setToolTip("VERA20K's Options → HD art ([VERA] HdArt in VERA.INI). Needs an HD art pack "
                                 "such as Yuri HD-2D; in a match, Page Up switches between Classic and HD.")
        self.hd_check.toggled.connect(self._hd_toggled)
        hrow.addWidget(self.hd_check, 0, Qt.AlignTop)
        h.addLayout(hrow)
        lay.addWidget(hero)

        self.card = StatusCard()
        lay.addWidget(self.card)

        btns = QGridLayout()
        btns.setHorizontalSpacing(8)
        btns.setVerticalSpacing(8)
        for i, b in enumerate((
                button("Import mod…", "package", slot=self.import_mod),
                button("Add to Steam", "plus", slot=self.add_to_steam),
                button("Re-import game files", "refresh", slot=self.reimport),
                button("Open data folder", "folder", slot=self.open_data),
                button("VERA20K settings", "settings", slot=self.open_vera_settings))):
            btns.addWidget(b, i // 3, i % 3)
        for c in range(3):
            btns.setColumnStretch(c, 1)
        lay.addLayout(btns)

        self.log_box = QFrame()
        lb = QVBoxLayout(self.log_box)
        lb.setContentsMargins(0, 0, 0, 0)
        lb.setSpacing(6)
        top = QHBoxLayout()
        self.log_title = label("", None)
        self.log_title.setStyleSheet(f"color: {theme.DANGER}; font-weight: 700;")
        top.addWidget(self.log_title, 1)
        top.addWidget(button("Open full log", name="Link", slot=lambda: self._open(engine.launch_log())))
        top.addWidget(button("Hide", name="Ghost", slot=self.log_box.hide))
        lb.addLayout(top)
        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.NoWrap)
        lb.addWidget(self.log, 1)
        self.log_box.hide()
        lay.addWidget(self.log_box, 1)
        lay.addStretch(0)
        return w

    def _more_menu(self) -> QMenu:
        m = QMenu(self)
        m.addAction(icons.icon("folder", theme.TEXT_DIM), "Change where game files are kept…", self.change_store)
        m.addAction(icons.icon("gamepad", theme.TEXT_DIM), "Use a different VERA20K engine…", self.choose_engine)
        m.addAction(icons.icon("reset", theme.TEXT_DIM), "Use the bundled engine", self.reset_engine)
        m.addSeparator()
        m.addAction(icons.icon("file", theme.TEXT_DIM), "Open last launch log", lambda: self._open(engine.launch_log()))
        m.addAction(icons.icon("file", theme.TEXT_DIM), "Open VERA20K's own log",
                    lambda: self._open(paths.vera_dir() / "logs" / "ra2.log"))
        m.addSeparator()
        m.addAction(icons.icon("info", theme.TEXT_DIM), "About", self.about)
        return m

    # ---- state ----

    def refresh(self, scan_steam: bool = False) -> None:
        st = core.status(self.settings)
        self.status = st
        self.store_label.setText(f"Game files will be kept in {st.store}")
        if not st.game_ok:
            self.pages.setCurrentIndex(0)
            if scan_steam:
                self.source_label.setText("Looking for your Steam install…")
                self.import_btn.setEnabled(False)
                run_task(lambda _p: [(s, gamefiles.check(s)) for s in core.find_sources()], self._got_sources,
                         lambda e: self._got_sources([]))
            return
        self.pages.setCurrentIndex(1)
        if self.proc is None:
            core.apply_pending(self.settings)
        self.hd_check.blockSignals(True)
        self.hd_check.setChecked(core.hd_art(self.settings))
        self.hd_check.blockSignals(False)
        self._fill_mods(st.mods)
        e = st.engine
        self.subtitle.setText("Red Alert 2: Yuri's Revenge on VERA20K" + (f" {e.version}" if e and
                                                                         e.version != "unknown" else ""))
        self.card.set("game", "Game files", True, str(st.store))
        if e:
            where = {"bundled": "bundled", "appimage": f"AppImage {e.path.name}", "binary": str(e.path)}[e.kind]
            self.card.set("engine", "Engine", True, f"VERA20K {e.version} · {where}")
        else:
            self.card.set("engine", "Engine", False, "VERA20K not found. More → Use a different VERA20K engine…")
        self.card.set("vulkan", "Vulkan", None, "checking…")
        run_task(lambda _p: engine.vulkan_status(), self._got_vulkan,
                 lambda err: self.card.set("vulkan", "Vulkan", None, err))
        self.play_btn.setEnabled(e is not None and self.proc is None)

    def _got_vulkan(self, v: engine.Vulkan) -> None:
        self.card.set("vulkan", "Vulkan", v.ok, v.detail)

    def _got_sources(self, found: list) -> None:
        self.sources = [s for s, _ in found]
        good = [(s, c) for s, c in found if c.ok]
        if self.chosen_source:
            self._show_source(self.chosen_source, gamefiles.check(self.chosen_source), "Selected folder")
        elif good:
            self._show_source(*good[0], "Found your Steam install")
        elif found:
            self._show_source(*found[0], "Found a Steam install, but it's incomplete")
        else:
            self.source_label.setText(
                f"{dot(None)}&nbsp; No Steam install found. Use <b>Choose folder…</b> to pick the game folder "
                "(a CD install or Wine prefix works too).")
            self.import_btn.setEnabled(False)

    def _show_source(self, src: Path, c: gamefiles.Check, title: str) -> None:
        self.chosen_source = src
        files = " ".join(f"{dot(n not in c.missing)} {n}" for n in gamefiles.REQUIRED)
        size = f"{gamefiles.human_size(c.size)} · {c.files} files" if c.files else ""
        self.source_label.setText(f"<b>{title}</b><br><span style='color:{theme.TEXT_DIM}'>{src}</span><br>"
                                  f"<span style='color:{theme.TEXT_FAINT}'>{size}</span>&nbsp;&nbsp; {files}")
        self.import_btn.setEnabled(c.ok and not self.busy)

    def _fill_mods(self, names: list[str]) -> None:
        want = self.mod_box.currentText() or self.settings.last_mod or ORIGINAL
        self.mod_box.blockSignals(True)
        self.mod_box.clear()
        self.mod_box.addItem(icons.icon("gamepad", theme.TEXT_DIM), ORIGINAL)
        for n in names:
            self.mod_box.addItem(icons.icon("package", theme.TEXT_DIM), n)
        i = self.mod_box.findText(want)
        self.mod_box.setCurrentIndex(max(i, 0))
        self.mod_box.blockSignals(False)
        self._mod_changed(self.mod_box.currentText())

    def _mod_changed(self, name: str) -> None:
        if not name:
            return
        if name == ORIGINAL:
            hint = "The original game, no mod. Add the Yuri HD-2D pack with Import mod…" \
                if not self.status or not self.status.mods else "The original game, no mod."
        elif mods.looks_hd(paths.mods_dir() / name):
            hint = "HD art pack. Tick HD art, then press Page Up in a match to switch between Classic and HD-2D."
        else:
            hint = f"Plays with Mods/{name} on top of the game files."
        self.mod_hint.setText(hint)
        if name != (self.settings.last_mod or ORIGINAL):
            self.settings.last_mod = "" if name == ORIGINAL else name
            self.settings.save()

    def _hd_toggled(self, on: bool) -> None:
        if core.set_hd_art(self.settings, on):
            self.statusline.setText(f"HD art {'on' if on else 'off'} (VERA.INI)")
        else:
            self.statusline.setText(f"HD art will be switched {'on' if on else 'off'} once the game has started "
                                    "once and created its settings file")

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy = busy
        self.progress.setVisible(busy)
        self.progress.setRange(0, 0)
        self.statusline.setText(text)
        for b in (self.import_btn, self.play_btn):
            b.setEnabled(not busy)

    def _progress(self, done: int, total: int, msg: str) -> None:
        if total:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(done * 1000 / total))
            self.statusline.setText(f"{done * 100 // total}%  ·  {msg}")
        else:
            self.progress.setRange(0, 0)
            self.statusline.setText(msg)

    def _error(self, title: str, text: str) -> None:
        QMessageBox.critical(self, title, text)

    def _open(self, path: Path) -> None:
        if not Path(path).exists():
            self.statusline.setText(f"{path} doesn't exist yet")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    # ---- game files ----

    def choose_source(self) -> None:
        start = str(self.chosen_source or Path.home())
        d = QFileDialog.getExistingDirectory(self, "Choose the Red Alert 2 / Yuri's Revenge folder", start)
        if not d:
            return
        c = gamefiles.check(Path(d))
        if not c.ok:
            QMessageBox.warning(self, "Not a game folder",
                                f"{d}\n\ndoesn't contain {' and '.join(c.missing)}. Pick the folder that has "
                                "ra2.mix and ra2md.mix in it.")
            return
        self.chosen_source = Path(d)
        self._show_source(Path(d), c, "Selected folder")
        if self.pages.currentIndex() == 1:
            self.do_import_game()

    def reimport(self) -> None:
        src = self.chosen_source or (Path(self.settings.source) if self.settings.source else None)
        if src is None or not gamefiles.check(src, measure=False).ok:
            srcs = [s for s in core.find_sources() if gamefiles.check(s, measure=False).ok]
            src = srcs[0] if srcs else None
        if src is None:
            self.choose_source()
            return
        box = QMessageBox(QMessageBox.Question, "Re-import game files",
                          f"Copy the game files again from\n{src}\n\ninto {self.settings.store}?", parent=self)
        go = box.addButton("Re-import", QMessageBox.AcceptRole)
        other = box.addButton("Choose another folder…", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        if box.clickedButton() is other:
            self.choose_source()
        elif box.clickedButton() is go:
            self.chosen_source = src
            self.do_import_game()

    def do_import_game(self) -> None:
        src = self.chosen_source
        if src is None or self.busy:
            return
        if not self._confirm_config_change():
            return
        self._set_busy(True, f"Copying from {src}…")
        run_task(lambda p: core.import_game(self.settings, src, p), self._imported, self._import_failed,
                 self._progress)

    def _confirm_config_change(self) -> bool:
        """Ask before re-pointing a config.toml that already names some other game folder."""
        cur = veraconfig.current_ra2_dir()
        if cur and Path(cur) != self.settings.store and gamefiles.check(Path(cur), measure=False).ok:
            r = QMessageBox.question(
                self, "Change VERA20K's game folder?",
                f"VERA20K is currently set to read the game from\n{cur}\n\nSwitch it to the launcher's copy in\n"
                f"{self.settings.store}?\n\n(config.toml is backed up to config.toml.bak first; nothing else in it "
                "changes.)")
            return r == QMessageBox.Yes
        return True

    def _imported(self, c: gamefiles.Check) -> None:
        self._set_busy(False, f"Imported {c.files} files ({gamefiles.human_size(c.size)}). Steam is no longer "
                              "needed to play.")
        self.refresh()

    def _import_failed(self, err: str) -> None:
        self._set_busy(False, "Import failed")
        self._error("Import failed", err)
        self.refresh()

    def change_store(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Where should the game files be kept?",
                                             str(self.settings.store.parent))
        if not d:
            return
        new = Path(d)
        if new.name != "RA2" and any(new.iterdir()):
            new = new / "RA2"
        old = self.settings.store
        if new == old:
            return
        if gamefiles.check(old, measure=False).ok:
            if QMessageBox.question(self, "Move game files", f"Move the game files from\n{old}\nto\n{new}?") \
                    != QMessageBox.Yes:
                return

            def work(_p):
                gamefiles.move_store(old, new)
                self.settings.game_store = str(new)
                self.settings.save()
                veraconfig.write_ra2_dir(new)
            self._set_busy(True, "Moving game files…")
            run_task(work, lambda _r: (self._set_busy(False, f"Game files moved to {new}"), self.refresh()),
                     self._import_failed)
        else:
            self.settings.game_store = str(new)
            self.settings.save()
            self.refresh()

    # ---- mods ----

    def import_mod(self, path: str | None = None) -> None:
        if self.busy:
            return
        if not path:
            menu = QMenu(self)
            a_file = menu.addAction(icons.icon("package", theme.TEXT_DIM), "From a .zip or .7z download…")
            a_dir = menu.addAction(icons.icon("folder", theme.TEXT_DIM), "From an extracted folder…")
            act = menu.exec(self.cursor().pos())
            if act is a_file:
                path, _ = QFileDialog.getOpenFileName(self, "Choose a mod download", str(Path.home() / "Downloads"),
                                                      "Mod archives (*.zip *.7z *.ZIP *.7Z)")
            elif act is a_dir:
                path = QFileDialog.getExistingDirectory(self, "Choose the extracted mod folder",
                                                        str(Path.home() / "Downloads"))
            if not path:
                return
        src = Path(path)
        name, ok = QInputDialog.getText(self, "Mod name", "Name in the mod list (the folder in Mods/):",
                                        text=mods.suggest_name(src))
        name = mods.clean_name(name) if ok else ""
        if not name:
            return
        replace = False
        if (paths.mods_dir() / name).exists():
            if QMessageBox.question(self, "Replace mod?",
                                    f"{name} is already installed. Replace it with this download?") \
                    != QMessageBox.Yes:
                return
            replace = True
        self._set_busy(True, f"Installing {name}…")
        run_task(lambda p: mods.import_mod(src, name, replace=replace, progress=p), self._mod_done,
                 self._mod_failed, self._progress)

    def _mod_done(self, r: mods.ImportResult) -> None:
        self._set_busy(False, f"Installed {r.name} ({r.files} files)"
                              + (f", unwrapped from {r.unwrapped}/" if r.unwrapped else ""))
        if r.has_hd_art:
            self.hd_check.setChecked(True)          # writes VERA.INI (or remembers it until it exists)
        self.refresh()
        self.mod_box.setCurrentText(r.name)
        if r.has_hd_art:
            QMessageBox.information(self, "HD art pack installed",
                                    f"{r.name} is installed and selected, and HD art is switched on"
                                    f"{'' if not self.settings.hd_art_pending else ' (from the first time the game starts)'}"
                                    ".\n\nIn a match, press Page Up to switch between Classic and HD-2D.")
        if r.subfolders:
            QMessageBox.warning(self, "Check this mod",
                                f"{r.name} has subfolders VERA20K doesn't read: {', '.join(r.subfolders[:6])}"
                                f"{'…' if len(r.subfolders) > 6 else ''}.\n\nIf the readme says to copy them "
                                "somewhere, open the data folder and do that.")

    def _mod_failed(self, err: str) -> None:
        self._set_busy(False, "Mod import failed")
        self._error("Mod import failed", err)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() and self.pages.currentIndex() == 1:
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        urls = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            QTimer.singleShot(0, lambda: self.import_mod(urls[0]))

    # ---- play ----

    def play(self) -> None:
        st = self.status
        if not st or not st.engine or self.proc is not None:
            return
        if not st.config_ok:
            if not self._confirm_config_change():
                return
            core.link_config(self.settings)
        core.apply_pending(self.settings)
        mod = core.mod_arg(self.mod_box.currentText())
        try:
            self.proc = engine.start(st.engine, mod)
        except OSError as e:
            self._error("Couldn't start VERA20K", str(e))
            return
        self.log_box.hide()
        self.hd_check.setEnabled(False)            # the game owns VERA.INI while it runs
        self.play_btn.setEnabled(False)
        self.play_btn.setText("  RUNNING")
        self.statusline.setText(f"Started VERA20K{' with ' + mod if mod else ''}")
        self.poll.start()

    def _check_game(self) -> None:
        if self.proc is None:
            self.poll.stop()
            return
        code = self.proc.poll()
        if code is None:
            return
        self.poll.stop()
        self.proc = None
        self.play_btn.setText("  PLAY")
        self.play_btn.setEnabled(True)
        self.hd_check.setEnabled(True)
        if core.apply_pending(self.settings):
            self.hd_check.setChecked(core.hd_art(self.settings))
        if code == 0:
            self.statusline.setText("Game closed")
            return
        self.statusline.setText(f"VERA20K exited with code {code}")
        text = engine.tail(engine.launch_log(), 50)
        vera_log = paths.vera_dir() / "logs" / "ra2.log"
        if not text.strip() and vera_log.is_file():
            text = engine.tail(vera_log, 50)
        self.log_title.setText(f"VERA20K stopped with an error (exit code {code})")
        self.log.setPlainText(text or "(no output)")
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
        self.log_box.show()

    # ---- misc ----

    def open_data(self) -> None:
        paths.vera_dir().mkdir(parents=True, exist_ok=True)
        self._open(paths.vera_dir())

    def open_vera_settings(self) -> None:
        cfg = paths.vera_config()
        if not cfg.exists() and self.status and self.status.game_ok:
            core.link_config(self.settings)
        self._open(cfg)

    def add_to_steam(self) -> None:
        from .. import steam_shortcut as ss
        from .steam_dialog import AddToSteamDialog
        users = ss.find_users()
        if not users:
            self._error("Steam not found", "Couldn't find a Steam account on this PC. Start Steam and log in once, "
                                           "then try again.")
            return
        dlg = AddToSteamDialog(self, users)
        if dlg.exec() and dlg.result_info:
            r = dlg.result_info
            self.statusline.setText(f"{'Updated' if r.updated else 'Added'} \"{r.name}\" in Steam")
            QMessageBox.information(self, "Added to Steam",
                                    f"\"{r.name}\" is in your Steam library{' (updated)' if r.updated else ''}.\n\n"
                                    "Start Steam and look under Non-Steam games. Playing it from Steam starts the "
                                    "game with the mod you picked last.")

    def choose_engine(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Choose a VERA20K AppImage or vera20k binary", str(Path.home()),
                                           "VERA20K (*.AppImage vera20k);;All files (*)")
        if f:
            self.settings.engine = f
            self.settings.save()
            self.refresh()

    def reset_engine(self) -> None:
        self.settings.engine = ""
        self.settings.save()
        self.refresh()

    def about(self) -> None:
        QMessageBox.about(self, "About RA2 Launcher",
                          f"<b>RA2 Launcher {__version__}</b><br>A small launcher for the "
                          "<a href='https://github.com/YuriPlanet/vera20k'>VERA20K</a> engine (GPLv3).<br><br>"
                          f"Game files: {self.settings.store}<br>VERA20K data: {paths.vera_dir()}<br><br>"
                          "Works offline. No game files are included.")

    def closeEvent(self, e) -> None:
        self.poll.stop()
        super().closeEvent(e)
