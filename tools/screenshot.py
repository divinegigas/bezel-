#!/usr/bin/env python3
"""Render the GUI offscreen and save screenshots (used for docs and visual checks).

  QT_QPA_PLATFORM=offscreen python3 tools/screenshot.py OUT_DIR [--large] [--select N]
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bezel_builder.config import Settings  # noqa: E402
from bezel_builder.gui.app import App  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--large", action="store_true")
    ap.add_argument("--select", type=int, default=0)
    ap.add_argument("--size", default="1600x960")
    ap.add_argument("--filter-low", action="store_true")
    ap.add_argument("--name", default="main")
    ap.add_argument("--alt", type=int, default=-1, help="preview this alternative in the detail panel")
    ap.add_argument("--search", default="")
    a = ap.parse_args()
    s = Settings.load()
    s.large_text = a.large
    s.resolution = "1080p"      # offscreen platform reports a 4:3 800x600 "screen"
    s.save()
    app = App(["x"])
    win = app.open()
    w, h = (int(v) for v in a.size.split("x"))
    win.resize(w, h)
    a.out.mkdir(parents=True, exist_ok=True)
    start = time.time()

    def tick():
        if win.busy or not win.model.games:
            if time.time() - start > 120:
                QApplication.quit()
            return
        if not getattr(tick, "selected", False):
            tick.selected = True
            if a.filter_low:
                win.low_only.setChecked(True)
            if a.search:
                win.search.setText(a.search)
                win._filters_changed()
            idx = win.proxy.index(min(a.select, win.proxy.rowCount() - 1), 0)
            win.grid.setCurrentIndex(idx)
            if a.alt >= 0:
                QTimer.singleShot(800, lambda: win.detail.alts.setCurrentRow(a.alt))
            tick.t0 = time.time()
            return
        pending = len(win.thumbs._pending)
        if (pending == 0 and time.time() - tick.t0 > 4) or time.time() - tick.t0 > 60:
            win.grab().save(str(a.out / f"{a.name}.png"))
            print("saved", a.out / f"{a.name}.png")
            QApplication.quit()

    t = QTimer()
    t.timeout.connect(tick)
    t.start(300)
    return app.qapp.exec()


if __name__ == "__main__":
    raise SystemExit(main())
