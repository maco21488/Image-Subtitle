"""Photoshop-like dark theme for the ribbon, side panel and menu bar."""
import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PyQt6.QtWidgets import QDialog

# Palette (Photoshop "Dark Gray" interface)
TAB_BAR_BG = "#2b2b2b"
BODY_BG = "#3c3c3c"
PANEL_BG = "#323232"
INPUT_BG = "#2b2b2b"
INPUT_BORDER = "#1d1d1d"
TEXT = "#dcdcdc"
TEXT_MUTED = "#9b9b9b"
TEXT_BRIGHT = "#ffffff"
LINE = "#262626"
LINE_LIGHT = "#555555"
HOVER_BG = "#505050"
PRESSED_BG = "#262626"
ACCENT = "#2680eb"
CHECKED_BG = "#34506e"
CHECKED_BORDER = "#4d8fdd"

_assets = {}


def _asset_dir():
    path = Path(tempfile.gettempdir()) / "manga_editor_ui_assets"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_glyph(name, polygon_points, color):
    path = _asset_dir() / f"{name}_{color.lstrip('#')}.png"
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in polygon_points]))
    painter.end()
    pixmap.save(str(path), "PNG")
    return path.as_posix()


def _write_check(color):
    path = _asset_dir() / f"check_{color.lstrip('#')}.png"
    pixmap = QPixmap(12, 12)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = painter.pen()
    pen.setColor(QColor(color))
    pen.setWidthF(1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QPolygonF([QPointF(2.5, 6.2), QPointF(5, 8.7), QPointF(9.5, 3.3)]))
    painter.end()
    pixmap.save(str(path), "PNG")
    return path.as_posix()


def ui_assets():
    """Arrow/check images referenced by the stylesheets (written once, needs a QApplication)."""
    if not _assets:
        _assets["down"] = _write_glyph("arrow_down", [(2, 4), (10, 4), (6, 8.5)], TEXT)
        _assets["menu"] = _write_glyph("arrow_menu", [(1, 3), (11, 3), (6, 9.5)], TEXT_BRIGHT)
        _assets["up"] = _write_glyph("arrow_up", [(2, 8), (10, 8), (6, 3.5)], TEXT)
        _assets["check"] = _write_check(TEXT_BRIGHT)
    return _assets


def segment_qss():
    return f"""
QToolButton[role="segment"] {{
    border: 1px solid {INPUT_BORDER}; border-radius: 0; padding: 3px 10px;
    background: {INPUT_BG}; color: {TEXT};
}}
QToolButton[role="segment"]:hover {{ background: {HOVER_BG}; }}
QToolButton[role="segment"]:checked {{
    background: {CHECKED_BG}; border-color: {CHECKED_BORDER}; color: {TEXT_BRIGHT}; font-weight: 600;
}}
"""


def _common_qss():
    a = ui_assets()
    return f"""
QLabel {{ color: {TEXT}; background: transparent; }}
QToolTip {{ background: #1f1f1f; color: #e6e6e6; border: 1px solid {LINE_LIGHT}; padding: 3px; }}
QToolButton {{
    border: 1px solid transparent; border-radius: 3px; padding: 2px; background: transparent; color: {TEXT};
}}
QToolButton:hover {{ background: {HOVER_BG}; border-color: #5f5f5f; }}
QToolButton:checked {{ background: {CHECKED_BG}; border-color: {CHECKED_BORDER}; color: {TEXT_BRIGHT}; }}
QToolButton:pressed {{ background: {PRESSED_BG}; }}
QToolButton:disabled {{ color: #6e6e6e; }}
QToolButton::menu-arrow {{ image: url({a['menu']}); width: 12px; height: 12px; }}
QToolButton::menu-button {{
    border: none; border-left: 1px solid {LINE_LIGHT}; width: 16px;
    border-top-right-radius: 3px; border-bottom-right-radius: 3px;
}}
QToolButton::menu-button:hover {{ background: {HOVER_BG}; }}
QToolButton[popupMode="1"] {{ padding-right: 16px; }}
QPushButton {{
    padding: 2px 7px; min-height: 20px; border: 1px solid {INPUT_BORDER}; border-radius: 3px;
    background: #4a4a4a; color: {TEXT};
}}
QPushButton:hover {{ background: #5a5a5a; }}
QPushButton:pressed {{ background: {PRESSED_BG}; }}
QPushButton:checked {{ background: {CHECKED_BG}; border-color: {CHECKED_BORDER}; color: {TEXT_BRIGHT}; }}
QPushButton:disabled {{ background: #353535; color: #6e6e6e; }}
QComboBox, QSpinBox, QLineEdit, QFontComboBox {{
    min-height: 22px; background: {INPUT_BG}; color: {TEXT}; border: 1px solid {INPUT_BORDER};
    border-radius: 3px; padding: 0 4px; selection-background-color: {ACCENT}; selection-color: {TEXT_BRIGHT};
}}
QComboBox:hover, QSpinBox:hover, QLineEdit:hover, QFontComboBox:hover {{ border-color: #6a6a6a; }}
QTextEdit, QPlainTextEdit {{
    background: {INPUT_BG}; color: {TEXT}; border: 1px solid {INPUT_BORDER};
    selection-background-color: {ACCENT}; selection-color: {TEXT_BRIGHT};
}}
QComboBox:focus, QSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox:disabled, QSpinBox:disabled, QLineEdit:disabled {{ color: #6e6e6e; background: #333333; }}
QComboBox::drop-down, QFontComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox::down-arrow, QFontComboBox::down-arrow {{ image: url({a['down']}); width: 8px; height: 8px; }}
QComboBox QAbstractItemView, QFontComboBox QAbstractItemView {{
    background: {INPUT_BG}; color: {TEXT}; border: 1px solid {LINE_LIGHT};
    selection-background-color: {ACCENT}; selection-color: {TEXT_BRIGHT}; outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button {{ width: 14px; border: none; background: transparent; }}
QSpinBox::up-arrow {{ image: url({a['up']}); width: 8px; height: 8px; }}
QSpinBox::down-arrow {{ image: url({a['down']}); width: 8px; height: 8px; }}
QCheckBox {{ color: {TEXT}; spacing: 6px; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border: 1px solid #6a6a6a; border-radius: 2px; background: {INPUT_BG};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({a['check']}); }}
QRadioButton {{ color: {TEXT}; spacing: 6px; }}
QSlider::groove:horizontal {{ height: 4px; background: {INPUT_BG}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 12px; height: 12px; margin: -5px 0; border-radius: 6px; background: #d6d6d6;
}}
QSlider::handle:horizontal:hover {{ background: {TEXT_BRIGHT}; }}
QSlider::sub-page:horizontal:disabled {{ background: #4a4a4a; }}
QSlider::handle:horizontal:disabled {{ background: #5a5a5a; }}
QMenu {{ background: {INPUT_BG}; color: {TEXT}; border: 1px solid {LINE_LIGHT}; padding: 4px; }}
QMenu::item {{ padding: 4px 22px 4px 18px; }}
QMenu::item:selected {{ background: {ACCENT}; color: {TEXT_BRIGHT}; }}
QMenu::item:disabled {{ color: #6e6e6e; }}
QMenu::separator {{ height: 1px; background: {LINE_LIGHT}; margin: 4px 6px; }}
QScrollBar:vertical {{ background: {PANEL_BG}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #5a5a5a; min-height: 24px; border-radius: 5px; }}
QScrollBar::handle:vertical:hover {{ background: #6f6f6f; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {PANEL_BG}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #5a5a5a; min-width: 24px; border-radius: 5px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
"""


def ribbon_qss():
    return _common_qss() + segment_qss() + f"""
QTabWidget {{ background: {TAB_BAR_BG}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; background: {BODY_BG}; }}
QTabBar {{ background: {TAB_BAR_BG}; }}
QTabBar::tab {{
    padding: 5px 14px; min-width: 48px; color: {TEXT_MUTED}; background: transparent;
    border: none; border-top: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {TEXT_BRIGHT}; background: {BODY_BG}; border-top: 2px solid {ACCENT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; background: #353535; }}
QWidget#ribbonCorner {{ background: {TAB_BAR_BG}; }}
"""


def panel_qss():
    return _common_qss() + segment_qss() + f"""
SidePanel, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {PANEL_BG}; }}
QToolButton[role="section"] {{
    border: none; border-bottom: 1px solid {LINE}; border-radius: 0; padding: 6px 4px;
    font-weight: 600; text-align: left; background: #3a3a3a; color: {TEXT};
}}
QToolButton[role="section"]:hover {{ background: #444444; }}
QToolButton[role="panelTab"] {{ border: 1px solid transparent; border-radius: 3px; padding: 3px; }}
QGroupBox {{ color: {TEXT}; border: 1px solid {LINE_LIGHT}; border-radius: 3px; margin-top: 8px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 3px; }}
QTreeWidget {{
    background: {INPUT_BG}; alternate-background-color: #303030; color: {TEXT};
    border: 1px solid {INPUT_BORDER};
}}
QHeaderView::section {{
    background: #3a3a3a; color: {TEXT}; border: none; border-right: 1px solid {LINE}; padding: 3px 6px;
}}
"""


def menu_qss():
    return f"""
QMenuBar {{ background: {TAB_BAR_BG}; color: {TEXT}; padding: 0; spacing: 0; border: none; }}
QMenuBar::item {{ padding: 6px 12px; margin: 0; background: transparent; }}
QMenuBar::item:selected {{ background: {HOVER_BG}; }}
QMenu {{ background: {INPUT_BG}; color: {TEXT}; border: 1px solid {LINE_LIGHT}; padding: 4px; }}
QMenu::item {{ padding: 4px 22px 4px 18px; }}
QMenu::item:selected {{ background: {ACCENT}; color: {TEXT_BRIGHT}; }}
QMenu::separator {{ height: 1px; background: {LINE_LIGHT}; margin: 4px 6px; }}
"""


def app_qss():
    return f"""
QToolTip {{ background: #1f1f1f; color: #e6e6e6; border: 1px solid {LINE_LIGHT}; padding: 3px; }}
QStatusBar {{ background: {TAB_BAR_BG}; color: {TEXT}; }}
QStatusBar::item {{ border: none; }}
QMainWindow, QMainWindow > QWidget {{ background: {PANEL_BG}; }}
QScrollBar:vertical {{ background: {PANEL_BG}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #5a5a5a; min-height: 24px; border-radius: 5px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: #6f6f6f; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {PANEL_BG}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #5a5a5a; min-width: 24px; border-radius: 5px; margin: 2px; }}
QScrollBar::handle:horizontal:hover {{ background: #6f6f6f; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QSplitter::handle {{ background: {LINE}; }}
QGroupBox {{ color: {TEXT}; border: 1px solid {LINE_LIGHT}; border-radius: 3px; margin-top: 8px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 3px; }}
QTableView, QListView, QTreeView {{
    background: {INPUT_BG}; alternate-background-color: #303030; color: {TEXT};
    border: 1px solid {INPUT_BORDER}; gridline-color: {LINE};
    selection-background-color: {ACCENT}; selection-color: {TEXT_BRIGHT};
}}
QTableCornerButton::section {{ background: #3a3a3a; border: none; }}
QHeaderView::section {{
    background: #3a3a3a; color: {TEXT}; border: none; border-right: 1px solid {LINE};
    border-bottom: 1px solid {LINE}; padding: 3px 6px;
}}
QDialogButtonBox QPushButton {{ min-width: 72px; }}
"""


class _DialogTitleBarFilter(QObject):
    """Dark title bar for every dialog, not just the main window."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and isinstance(obj, QDialog) and obj.isWindow():
            enable_dark_title_bar(obj)
        return False


def _install_dialog_title_bar_filter(app):
    app._dialog_title_filter = _DialogTitleBarFilter(app)
    app.installEventFilter(app._dialog_title_filter)


def apply_app_theme(app):
    """Fusion + dark palette so every window and dialog matches the ribbon."""
    from PyQt6.QtGui import QFont, QPalette

    app.setStyle("Fusion")
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 9))
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: PANEL_BG,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: INPUT_BG,
        QPalette.ColorRole.AlternateBase: "#303030",
        QPalette.ColorRole.ToolTipBase: "#1f1f1f",
        QPalette.ColorRole.ToolTipText: "#e6e6e6",
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: "#444444",
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.BrightText: TEXT_BRIGHT,
        QPalette.ColorRole.Link: CHECKED_BORDER,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: TEXT_BRIGHT,
        QPalette.ColorRole.PlaceholderText: "#8a8a8a",
        QPalette.ColorRole.Light: "#5a5a5a",
        QPalette.ColorRole.Midlight: "#4a4a4a",
        QPalette.ColorRole.Mid: "#3a3a3a",
        QPalette.ColorRole.Dark: "#1e1e1e",
        QPalette.ColorRole.Shadow: "#101010",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#6e6e6e"))
    app.setPalette(palette)
    app.setStyleSheet(app_qss())
    _install_dialog_title_bar_filter(app)


def enable_dark_title_bar(widget):
    """Ask Windows 10/11 for a dark title bar; silently ignored elsewhere."""
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE on new / old builds
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), 4) == 0:
                break
    except Exception:
        pass
