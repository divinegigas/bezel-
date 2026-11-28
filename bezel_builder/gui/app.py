"""GUI entry point."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ..config import Settings
from ..engine import Engine
from . import theme
from .main_window import ASSETS, MainWindow


class App:
    def __init__(self, argv: list[str]):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        self.qapp = QApplication.instance() or QApplication(argv)
        self.qapp.setApplicationName("Bezel Builder")
        self.qapp.setOrganizationName("bezel-builder")
        self.qapp.setDesktopFileName("bezel-builder")
        if (ASSETS / "icon.png").is_file():
            self.qapp.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
        self.window: MainWindow | None = None

    def open(self) -> MainWindow:
        settings = Settings.load()
        theme.apply(self.qapp, settings.large_text)
        geo = None
        if self.window is not None:
            geo = self.window.saveGeometry()
            self.window.rebuild_requested.disconnect()
            self.window.close()
            self.window.deleteLater()
        self.window = MainWindow(Engine(settings))
        self.window.rebuild_requested.connect(self.open)
        if geo is not None:
            self.window.restoreGeometry(geo)
        self.window.show()
        return self.window


def main(argv: list[str] | None = None) -> int:
    app = App(sys.argv if argv is None else ["bezel-builder", *argv])
    app.open()
    return app.qapp.exec()


if __name__ == "__main__":
    raise SystemExit(main())
