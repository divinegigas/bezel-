"""Settings dialog: paths, display/fit, systems, matching."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..config import Settings
from ..systems import SYSTEMS


class PathRow(QWidget):
    def __init__(self, value: str, placeholder: str, finder=None, what: str = ""):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(value)
        self.edit.setPlaceholderText(placeholder)
        lay.addWidget(self.edit, 1)
        self.finder, self.what = finder, what
        if finder is not None:
            f = QPushButton("Find")
            f.setToolTip(f"Search your home folder for {what}")
            f.clicked.connect(self._find)
            lay.addWidget(f)
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse)
        lay.addWidget(b)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose folder", self.edit.text() or str(Path.home()))
        if d:
            self.edit.setText(d)

    def _find(self):
        found = self.finder()
        if not found:
            QMessageBox.information(self, "Not found",
                                    f"Couldn't find {self.what} anywhere in your home folder.\n\n"
                                    f"If it's installed, start it once so it creates its settings, then try again. "
                                    f"Or use Browse… to pick its folder.")
            return
        if len(found) == 1:
            self.edit.setText(str(found[0]))
            return
        menu = QMenu(self)
        for p in found[:12]:
            menu.addAction(str(p), lambda p=p: self.edit.setText(str(p)))
        menu.exec(self.mapToGlobal(QPoint(0, self.height())))

    def value(self) -> str:
        return self.edit.text().strip()


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, engine, detected_res, present_systems: set[str], parent=None,
                 tab: int = 0):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(640)
        self.s = settings
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # ---- Paths
        w = QWidget()
        f = QFormLayout(w)
        f.setVerticalSpacing(12)
        self.rom = PathRow(settings.rom_root, f"auto: {engine.rom_root or 'not found'}")
        from .. import paths as P
        self.ra = PathRow(settings.retroarch_root,
                          f"auto: {engine.retroarch.root if engine.retroarch else 'not found, use Find'}",
                          lambda: [r.root for r in P.find_retroarch_all(engine.rom_root)], "a RetroArch configuration")
        self.ds = PathRow(settings.duckstation_root,
                          f"auto: {engine.duckstation.root if engine.duckstation else 'not found, use Find'}",
                          lambda: [d.root for d in P.find_duckstation_all(engine.rom_root)],
                          "DuckStation's settings")
        f.addRow("ROM folder", self.rom)
        f.addRow("RetroArch config", self.ra)
        f.addRow("DuckStation data", self.ds)
        self.en_ra = QCheckBox("Write RetroArch per-game overrides")
        self.en_ra.setChecked(settings.enable_retroarch)
        self.en_ds = QCheckBox("Write DuckStation per-game border overlays (PS1)")
        self.en_ds.setChecked(settings.enable_duckstation)
        f.addRow("", self.en_ra)
        f.addRow("", self.en_ds)
        hint = QLabel("Leave a path empty to auto-detect. Nothing outside your home folder is ever written.")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        f.addRow("", hint)
        tabs.addTab(w, "Paths")

        # ---- Display
        w = QWidget()
        f = QFormLayout(w)
        f.setVerticalSpacing(12)
        self.fit = QComboBox()
        self.fit.addItem("Adaptive: fits any resolution (recommended)", "adaptive")
        self.fit.addItem("Exact: pixel-perfect for one resolution", "exact")
        self.fit.setCurrentIndex(0 if settings.fit_mode == "adaptive" else 1)
        f.addRow("RetroArch fit", self.fit)
        self.res = QComboBox()
        det = f"{detected_res[0]}×{detected_res[1]}" if detected_res else "unknown"
        for label, val in ((f"Auto-detect ({det})", "auto"), ("1080p (1920×1080)", "1080p"),
                           ("1440p (2560×1440)", "1440p"), ("4K (3840×2160)", "4k"),
                           ("800p (1280×800, Steam Deck)", "800p"), ("720p (1280×720)", "720p")):
            self.res.addItem(label, val)
        i = self.res.findData(settings.resolution)
        self.res.setCurrentIndex(max(0, i))
        f.addRow("Screen resolution", self.res)
        note = QLabel("Resolution only matters for Exact fit. Adaptive fit and DuckStation scale automatically, "
                      "which is what you want in Gamescope / game mode.")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        f.addRow("", note)
        self.large = QCheckBox("Large text (TV / couch distance)")
        self.large.setChecked(settings.large_text)
        f.addRow("", self.large)
        self.updates = QCheckBox("Check for app updates on startup")
        self.updates.setChecked(settings.check_updates)
        f.addRow("", self.updates)
        tabs.addTab(w, "Display")

        # ---- Matching
        w = QWidget()
        f = QFormLayout(w)
        f.setVerticalSpacing(12)
        self.style = QComboBox()
        self.style.addItem("Theme: game artwork", "theme")
        self.style.addItem("System Artwork: console branding + box art", "sa")
        self.style.setCurrentIndex(0 if settings.style == "theme" else 1)
        f.addRow("Bezel style", self.style)
        self.fallback = QComboBox()
        self.fallback.addItem("Use the system bezel", "system")
        self.fallback.addItem("No bezel", "none")
        self.fallback.setCurrentIndex(0 if settings.fallback == "system" else 1)
        f.addRow("When no game bezel matches", self.fallback)
        self.minfuzzy = QSpinBox()
        self.minfuzzy.setRange(60, 100)
        self.minfuzzy.setValue(settings.min_fuzzy_score)
        self.minfuzzy.setSuffix(" %")
        f.addRow("Minimum fuzzy similarity", self.minfuzzy)
        self.lowconf = QSpinBox()
        self.lowconf.setRange(50, 100)
        self.lowconf.setValue(settings.low_confidence_below)
        self.lowconf.setSuffix(" %")
        f.addRow("'Low confidence' means below", self.lowconf)
        self.dolphin43 = QCheckBox("Wii: switch games with a bezel to 4:3 so they fit the frame")
        self.dolphin43.setToolTip("Bezel art has a 4:3 screen. Wii games default to widescreen in RetroArch's "
                                  "Dolphin core and would be squeezed; this turns Wii widescreen off for those games "
                                  "only (your other Dolphin options are kept).")
        self.dolphin43.setChecked(settings.dolphin_4_3)
        f.addRow("", self.dolphin43)
        tabs.addTab(w, "Matching")

        # ---- Systems
        w = QWidget()
        v = QVBoxLayout(w)
        lab = QLabel("Systems to include. Systems found in your ROM folder are listed first.")
        lab.setObjectName("Faint")
        v.addWidget(lab)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        inner = QWidget()
        grid = QGridLayout(inner)
        self.sys_boxes: dict[str, QCheckBox] = {}
        ordered = sorted(SYSTEMS, key=lambda s: (s.key not in present_systems, s.name))
        for i, s in enumerate(ordered):
            cb = QCheckBox(s.name + ("" if s.key in present_systems else "  (not found)"))
            cb.setChecked(s.key not in settings.disabled_systems)
            self.sys_boxes[s.key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        sc.setWidget(inner)
        v.addWidget(sc)
        tabs.addTab(w, "Systems")

        tabs.setCurrentIndex(tab)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def apply_to(self, s: Settings) -> None:
        s.rom_root, s.retroarch_root, s.duckstation_root = self.rom.value(), self.ra.value(), self.ds.value()
        s.enable_retroarch, s.enable_duckstation = self.en_ra.isChecked(), self.en_ds.isChecked()
        s.fit_mode = self.fit.currentData()
        s.resolution = self.res.currentData()
        s.large_text = self.large.isChecked()
        s.check_updates = self.updates.isChecked()
        s.style = self.style.currentData()
        s.fallback = self.fallback.currentData()
        s.min_fuzzy_score = self.minfuzzy.value()
        s.low_confidence_below = self.lowconf.value()
        s.dolphin_4_3 = self.dolphin43.isChecked()
        s.disabled_systems = sorted(k for k, cb in self.sys_boxes.items() if not cb.isChecked())
