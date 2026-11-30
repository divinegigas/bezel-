"""GUI entry point."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from . import theme
from .main_window import ASSETS, MainWindow


def main(argv: list[str] | None = None) -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(["ra2-launcher", *(argv or [])])
    app.setApplicationName("RA2 Launcher")
    app.setOrganizationName("ra2-launcher")
    app.setDesktopFileName("ra2-launcher")
    if (ASSETS / "icon.png").is_file():
        app.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
    theme.apply(app)
    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
