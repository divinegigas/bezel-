"""The Add to Steam dialog: name, artwork choice with a preview, which account."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from .. import steam_shortcut as ss
from . import artwork, theme


class AddToSteamDialog(QDialog):
    def __init__(self, parent, users: list[ss.SteamUser]):
        super().__init__(parent)
        self.setWindowTitle("Add to Steam")
        self.users = users
        self.cached = ss.cached_art()
        self.art: dict[str, bytes] = {}
        self.source: dict[str, str] = {}
        self.result_info: ss.Result | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(14)
        title = QLabel("Add to your Steam library")
        title.setObjectName("DetailTitle")
        lay.addWidget(title)
        intro = QLabel("Adds a non-Steam game that starts Red Alert 2 straight away with the mod you picked last, "
                       "so it works from Big Picture and with a controller.")
        intro.setObjectName("Dim")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(ss.DEFAULT_NAME)
        self.name.textChanged.connect(lambda: self.debounce.start())
        form.addRow("Name", self.name)
        self.art_box = QComboBox()
        if self.cached:
            self.art_box.addItem("Red Alert 2 artwork from Steam", "steam")
        self.art_box.addItem("Launcher artwork", "drawn")
        self.art_box.currentIndexChanged.connect(self._render)
        form.addRow("Artwork", self.art_box)
        self.user_box = QComboBox()
        for u in users:
            self.user_box.addItem(u.persona or f"Account {u.account_id}", u)
        if len(users) > 1:
            form.addRow("Steam account", self.user_box)
        lay.addLayout(form)

        prev = QHBoxLayout()
        prev.setSpacing(12)
        self.portrait = QLabel()
        self.wide = QLabel()
        for lab in (self.portrait, self.wide):
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet(f"background: {theme.SURFACE_2}; border: 1px solid {theme.BORDER}; border-radius: 8px;")
        self.portrait.setFixedSize(150, 225)
        self.wide.setFixedSize(300, 141)
        prev.addWidget(self.portrait)
        col = QVBoxLayout()
        col.addWidget(self.wide)
        self.note = QLabel()
        self.note.setObjectName("Faint")
        self.note.setWordWrap(True)
        col.addWidget(self.note, 1)
        prev.addLayout(col, 1)
        lay.addLayout(prev)

        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet(f"color: {theme.WARN};")
        lay.addWidget(self.warn)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = buttons.addButton("Add to Steam", QDialogButtonBox.AcceptRole)
        self.ok.setObjectName("Primary")
        buttons.accepted.connect(self._add)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.debounce = QTimer(self, singleShot=True, interval=250)
        self.debounce.timeout.connect(self._render)
        self._check_steam()
        self._render()

    def _check_steam(self) -> None:
        notes = []
        if ss.steam_running():
            notes.append("Steam is running. Close it (Steam → Exit) before adding, or Steam will undo the change.")
        user = self.user_box.currentData()
        if user is not None and user.flatpak:
            notes.append("This is the Flatpak Steam: it can only start the game if it's allowed to see this "
                         "AppImage's folder (Flatseal → Steam → Filesystem).")
        self.warn.setText("\n".join(notes))
        self.warn.setVisible(bool(notes))

    def _render(self) -> None:
        name = self.name.text().strip() or ss.DEFAULT_NAME
        use_steam = self.art_box.currentData() == "steam"
        self.art, self.source = artwork.make_art(name, self.cached if use_steam else {})
        for lab, kind in ((self.portrait, "portrait"), (self.wide, "wide")):
            img = QImage.fromData(self.art[kind])
            lab.setPixmap(QPixmap.fromImage(img).scaled(lab.size() * lab.devicePixelRatioF(), Qt.KeepAspectRatio,
                                                        Qt.SmoothTransformation))
        self.note.setText("Library capsule, banner, background, logo and icon are all set. You can still change "
                          "any of them in Steam (right-click → Manage → Set custom artwork).")

    def _add(self) -> None:
        while ss.steam_running():
            box = QMessageBox(QMessageBox.Warning, "Close Steam first",
                              "Steam is still running. Exit Steam (Steam → Exit, or right-click the tray icon → "
                              "Exit), then press Try again.", parent=self)
            again = box.addButton("Try again", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() is not again:
                return
        name = self.name.text().strip() or ss.DEFAULT_NAME
        self._render()
        try:
            self.result_info = ss.add_to_steam(self.user_box.currentData(), name, self.art)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Couldn't add to Steam", str(e))
            return
        self.accept()
