"""Dark theme shared with Bezel Builder: palette, status colours and the application stylesheet."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BG = "#0e1116"
SURFACE = "#151a21"
SURFACE_2 = "#1b2129"
SURFACE_3 = "#232b35"
BORDER = "#2a323d"
TEXT = "#e8ecf1"
TEXT_DIM = "#9aa5b4"
TEXT_FAINT = "#6b7684"
ACCENT = "#7c5cff"
ACCENT_HOVER = "#8f74ff"
ACCENT_PRESSED = "#6a49f0"
DANGER = "#ff5d6c"

OK = "#3ddc97"
WARN = "#ffc857"


def base_point_size(large: bool) -> float:
    return 14.0 if large else 10.5


def apply(app: QApplication, large_text: bool = False) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, col in (
        (QPalette.Window, BG), (QPalette.WindowText, TEXT), (QPalette.Base, SURFACE),
        (QPalette.AlternateBase, SURFACE_2), (QPalette.Text, TEXT), (QPalette.Button, SURFACE_2),
        (QPalette.ButtonText, TEXT), (QPalette.Highlight, ACCENT), (QPalette.HighlightedText, "#ffffff"),
        (QPalette.ToolTipBase, SURFACE_3), (QPalette.ToolTipText, TEXT), (QPalette.PlaceholderText, TEXT_FAINT),
        (QPalette.Link, ACCENT_HOVER),
    ):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(TEXT_FAINT))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(TEXT_FAINT))
    app.setPalette(pal)
    f = QFont()
    f.setFamilies(["Inter", "Cantarell", "Noto Sans", "DejaVu Sans", "Sans Serif"])
    f.setPointSizeF(base_point_size(large_text))
    app.setFont(f)
    from .. import paths
    from . import icons
    try:
        files = icons.write_svg_files(paths.launcher_dir() / "ui")
    except OSError:
        files = {}
    app.setStyleSheet(stylesheet(large_text, files))


def stylesheet(large: bool, files: dict | None = None) -> str:
    k = 1.35 if large else 1.0
    files = files or {}
    check_img = f"image: url({files['check']});" if "check" in files else ""
    arrow_img = f"image: url({files['chevron']});" if "chevron" in files else ""

    def px(v: float) -> str:
        return f"{round(v * k)}px"
    return f"""
    QWidget {{ color: {TEXT}; }}
    QMainWindow, QDialog {{ background: {BG}; }}
    #Sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
    #TopBar {{ background: {BG}; }}
    #BottomBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
    #DetailPanel {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
    #AppTitle {{ font-size: {px(19)}; font-weight: 700; letter-spacing: 0.3px; }}
    #AppSubtitle {{ color: {TEXT_FAINT}; font-size: {px(11)}; }}
    #SectionLabel {{ color: {TEXT_FAINT}; font-size: {px(10.5)}; font-weight: 700; letter-spacing: 1.2px;
                     text-transform: uppercase; padding-top: {px(10)}; }}
    #DetailTitle {{ font-size: {px(17)}; font-weight: 700; }}
    #Dim {{ color: {TEXT_DIM}; }}
    #Faint {{ color: {TEXT_FAINT}; }}
    #Summary {{ color: {TEXT_DIM}; }}
    #EmptyState {{ color: {TEXT_DIM}; font-size: {px(15)}; }}

    QLineEdit, QComboBox, QSpinBox {{
        background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(9)};
        padding: {px(7)} {px(11)}; selection-background-color: {ACCENT};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
    QComboBox::drop-down {{ border: none; width: {px(28)}; }}
    QComboBox::down-arrow {{ {arrow_img} width: {px(14)}; height: {px(14)}; }}
    QComboBox QAbstractItemView {{ background: {SURFACE_2}; border: 1px solid {BORDER};
        selection-background-color: {SURFACE_3}; outline: none; }}

    QPushButton {{
        background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(9)};
        padding: {px(8)} {px(16)}; font-weight: 600;
    }}
    QPushButton:hover {{ background: {SURFACE_3}; border-color: #34404e; }}
    QPushButton:pressed {{ background: {BORDER}; }}
    QPushButton:disabled {{ color: {TEXT_FAINT}; background: {SURFACE}; border-color: {SURFACE_3}; }}
    QPushButton#Primary {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT_HOVER}, stop:1 {ACCENT_PRESSED});
        border: none; color: white; font-size: {px(15)}; font-weight: 700; padding: {px(12)} {px(34)};
        border-radius: {px(12)};
    }}
    QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#Primary:disabled {{ background: {SURFACE_3}; color: {TEXT_FAINT}; }}
    QPushButton#Danger {{ color: {DANGER}; }}
    QPushButton#Danger:hover {{ border-color: {DANGER}; }}
    QPushButton#Danger:disabled {{ color: {TEXT_FAINT}; border-color: {SURFACE_3}; }}
    QPushButton#Ghost {{ background: transparent; border: none; color: {TEXT_DIM}; padding: {px(6)} {px(10)}; }}
    QPushButton#Ghost:hover {{ color: {TEXT}; background: {SURFACE_2}; }}

    QPushButton#Chip {{
        background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(14)};
        padding: {px(5)} {px(12)}; font-weight: 600; text-align: left; color: {TEXT_DIM};
    }}
    QPushButton#Chip:checked {{ background: {SURFACE_3}; color: {TEXT}; border-color: #3a4656; }}

    QListWidget#SystemList {{ background: transparent; border: none; outline: none; }}
    QListWidget#SystemList::item {{ padding: {px(8)} {px(10)}; border-radius: {px(8)}; color: {TEXT_DIM}; }}
    QListWidget#SystemList::item:hover {{ background: {SURFACE_2}; color: {TEXT}; }}
    QListWidget#SystemList::item:selected {{ background: {SURFACE_3}; color: {TEXT}; }}

    QListView#Grid {{ background: {BG}; border: none; outline: none; }}
    QListWidget#AltList {{ background: transparent; border: none; outline: none; }}
    QListWidget#AltList::item {{ border-radius: {px(8)}; padding: {px(4)}; }}
    QListWidget#AltList::item:hover {{ background: {SURFACE_2}; }}
    QListWidget#AltList::item:selected {{ background: {SURFACE_3}; }}

    QProgressBar {{ background: {SURFACE_2}; border: none; border-radius: {px(5)}; height: {px(10)};
                   text-align: center; color: transparent; }}
    QProgressBar::chunk {{ border-radius: {px(5)};
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 #4cc9f0); }}

    QCheckBox {{ spacing: {px(9)}; }}
    QCheckBox::indicator {{ width: {px(18)}; height: {px(18)}; border-radius: {px(5)};
        border: 1px solid #3a4656; background: {SURFACE_2}; }}
    QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; {check_img} }}
    QCheckBox::indicator:hover {{ border-color: {ACCENT_HOVER}; }}
    QRadioButton::indicator {{ width: {px(16)}; height: {px(16)}; }}

    QScrollBar:vertical {{ background: transparent; width: {px(12)}; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {SURFACE_3}; border-radius: {px(5)}; min-height: 40px; }}
    QScrollBar::handle:vertical:hover {{ background: #33404f; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QScrollBar:horizontal {{ height: 0; }}

    QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: {px(10)}; top: -1px; background: {SURFACE}; }}
    QTabBar::tab {{ background: transparent; color: {TEXT_DIM}; padding: {px(8)} {px(16)}; font-weight: 600;
        border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
    QGroupBox {{ border: 1px solid {BORDER}; border-radius: {px(10)}; margin-top: {px(16)};
        padding: {px(12)}; font-weight: 600; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: {px(12)}; padding: 0 {px(4)}; color: {TEXT_DIM}; }}
    QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(10)}; padding: {px(6)}; }}
    QMenu::item {{ padding: {px(8)} {px(18)} {px(8)} {px(12)}; border-radius: {px(6)}; }}
    QMenu::item:selected {{ background: {SURFACE_3}; }}
    QMenu::separator {{ height: 1px; background: {BORDER}; margin: {px(5)} {px(4)}; }}
    QMenu::icon {{ padding-left: {px(8)}; }}
    QPushButton::menu-indicator {{ width: 0; image: none; }}
    QMessageBox {{ background: {SURFACE}; }}
    QMessageBox QPushButton {{ min-width: {px(90)}; }}
    QTextEdit, QPlainTextEdit {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(8)}; }}

    #Card {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(12)}; }}
    #StatusCard {{ background: {SURFACE_2}; border-radius: {px(12)}; border: 1px solid {BORDER}; }}
    #ActionBar {{ background: {SURFACE_2}; border: 1px solid #3a3070; border-radius: {px(12)}; }}
    #Badge {{ background: {SURFACE_3}; color: {TEXT_DIM}; border-radius: {px(9)}; padding: {px(1)} {px(8)};
              font-size: {px(10.5)}; font-weight: 700; }}
    #EmuStatus {{ background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {px(10)}; }}
    #EmuStatus:hover {{ border-color: #3a4656; }}
    #Toast {{ background: {SURFACE_3}; border: 1px solid #3a4656; border-radius: {px(12)}; }}
    #EmptyTitle {{ font-size: {px(20)}; font-weight: 700; }}
    QPushButton#Link {{ background: transparent; border: none; color: {ACCENT_HOVER}; padding: 0; font-weight: 600; }}
    QPushButton#Link:hover {{ color: #b3a3ff; text-decoration: underline; }}
    QPushButton#IconButton {{ padding: {px(8)}; min-width: {px(20)}; }}
    QListWidget#AltGrid {{ background: transparent; border: none; outline: none; }}
    QLineEdit#Search {{ padding-left: {px(4)}; border-radius: {px(11)}; }}

    QPushButton#Play {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {ACCENT_HOVER}, stop:1 {ACCENT_PRESSED});
        border: none; color: white; font-size: {px(22)}; font-weight: 800; letter-spacing: 1px;
        padding: {px(18)} {px(48)}; border-radius: {px(16)};
    }}
    QPushButton#Play:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#Play:disabled {{ background: {SURFACE_3}; color: {TEXT_FAINT}; }}
    QComboBox#ModPicker {{ font-size: {px(14)}; padding: {px(10)} {px(14)}; border-radius: {px(12)}; }}
    #Hero {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1d1830, stop:1 {SURFACE});
             border: 1px solid #3a3070; border-radius: {px(16)}; }}
    #HeroTitle {{ font-size: {px(24)}; font-weight: 800; }}
    QPlainTextEdit#Log {{ font-family: "JetBrains Mono", "Source Code Pro", "DejaVu Sans Mono", monospace;
                          font-size: {px(9.5)}; color: {TEXT_DIM}; }}

    QToolTip {{ background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px; border-radius: 6px; }}
    QMessageBox QLabel {{ min-width: 360px; }}
    QSplitter::handle {{ background: {BORDER}; }}
    """
