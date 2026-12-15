"""Reusable building blocks for the Excel-style ribbon and side panel."""
from .i18n import tr
from PyQt6.QtCore import Qt, QSize, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from .icons import icon
from .theme import LINE_LIGHT, TEXT_MUTED

SMALL_BUTTON = 26
LARGE_BUTTON_W = 54
BODY_HEIGHT = 78


def set_tip(widget, title, shortcut="", desc=""):
    """Tooltip 'Title (Shortcut)' plus an optional description line; mirrored to the status bar."""
    tip = title + (f" ({shortcut})" if shortcut else "")
    widget.setToolTip(tip + (f"\n{desc}" if desc else ""))
    widget.setStatusTip(tip)


def tool_button(
    icon_name, title, slot=None, *, shortcut="", desc="", text="",
    checkable=False, large=False, menu=None, split=False,
):
    """Icon button; pass `text` only for actions without a universally known icon."""
    btn = QToolButton()
    btn.setAutoRaise(True)
    btn.setCheckable(checkable)
    if icon_name:
        btn.setIcon(icon(icon_name, 28 if large else 18))
        btn.setIconSize(QSize(28, 28) if large else QSize(18, 18))
    if text:
        btn.setText(text)
        btn.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextUnderIcon if large
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
    else:
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    if large:
        btn.setMinimumSize(LARGE_BUTTON_W, BODY_HEIGHT)
        btn.setMaximumHeight(BODY_HEIGHT)
    elif not text:
        # A split button needs room for its arrow part, or the arrow is squeezed to nothing.
        btn.setFixedSize(SMALL_BUTTON + (18 if menu is not None and split else 0), SMALL_BUTTON)
    else:
        btn.setMinimumHeight(SMALL_BUTTON)
    if menu is not None:
        btn.setMenu(menu)
        btn.setPopupMode(
            QToolButton.ToolButtonPopupMode.MenuButtonPopup if split
            else QToolButton.ToolButtonPopupMode.InstantPopup
        )
    if slot is not None:
        btn.clicked.connect(slot)
    set_tip(btn, title, shortcut, desc)
    return btn


def hbox(*items, spacing=2, stretch=False):
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for item in items:
        if isinstance(item, QWidget):
            lay.addWidget(item)
        else:
            lay.addLayout(item)
    if stretch:
        lay.addStretch()
    return lay


def vbox(*items, spacing=2, stretch=True):
    lay = QVBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for item in items:
        if isinstance(item, QWidget):
            lay.addWidget(item)
        else:
            lay.addLayout(item)
    if stretch:
        lay.addStretch()
    return lay


class RibbonGroup(QWidget):
    """Controls on top, group caption underneath (Excel style)."""

    def __init__(self, title, content_layout):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 0)
        outer.setSpacing(1)
        body = QWidget()
        body.setLayout(content_layout)
        body.setFixedHeight(BODY_HEIGHT)
        outer.addWidget(body)
        caption = QLabel(title)
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px;")
        outer.addWidget(caption)


def ribbon_separator():
    line = QFrame()
    line.setFrameShape(QFrame.Shape.VLine)
    line.setStyleSheet(f"color: {LINE_LIGHT};")
    return line


def build_ribbon_page(groups):
    """Horizontal page of groups separated by thin lines; no scrolling."""
    page = QWidget()
    lay = QHBoxLayout(page)
    lay.setContentsMargins(4, 2, 4, 0)
    lay.setSpacing(0)
    for index, group in enumerate(groups):
        if index:
            lay.addWidget(ribbon_separator())
        lay.addWidget(group)
    lay.addStretch()
    return page


class SliderSpin(QWidget):
    """Slider + number box with the same API as ThicknessButton."""

    valueChanged = pyqtSignal(int)

    def __init__(self, init_val=0, min_val=0, max_val=100, suffix="", parent=None):
        super().__init__(parent)
        self._min, self._max = int(min_val), int(max_val)
        self._mixed = False
        self._value = max(self._min, min(self._max, int(init_val)))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(self._min, self._max)
        self._slider.setValue(self._value)
        self._spin = QSpinBox()
        self._spin.setRange(self._min, self._max)
        self._spin.setValue(self._value)
        self._spin.setSuffix(suffix)
        self._spin.setMinimumWidth(62)
        lay.addWidget(self._slider, 1)
        lay.addWidget(self._spin)
        self._slider.valueChanged.connect(self.setValue)
        self._spin.valueChanged.connect(self.setValue)

    def value(self):
        return self._value

    def isMixed(self):
        return self._mixed

    def setMixed(self, mixed):
        """Show no number (several different values at once); the next value set or typed counts as a change."""
        self._mixed = bool(mixed)
        if self._mixed:
            self._spin.blockSignals(True)
            self._spin.setRange(self._min - 1, self._max)  # one step below the minimum shows the blank special text
            self._spin.setSpecialValueText(" ")
            self._spin.setValue(self._min - 1)
            self._spin.blockSignals(False)
        elif self._spin.minimum() < self._min:
            self._spin.blockSignals(True)
            self._spin.setValue(self._value)
            self._spin.setRange(self._min, self._max)
            self._spin.setSpecialValueText("")
            self._spin.blockSignals(False)

    def setValue(self, v):
        v = max(self._min, min(self._max, int(v)))
        was_mixed = self._mixed
        self._mixed = False
        for child, current in ((self._slider, self._slider.value()), (self._spin, self._spin.value())):
            if current != v:
                child.blockSignals(True)
                child.setValue(v)
                child.blockSignals(False)
        if v != self._value or was_mixed:
            self._value = v
            self.valueChanged.emit(v)


class CollapsibleSection(QWidget):
    """Header with chevron; click to expand or collapse the content (state kept in QSettings)."""

    def __init__(self, title, content, expanded=True, settings=None, key=None):
        super().__init__()
        self._settings = settings
        self._key = f"panel_section_{key}" if (settings is not None and key) else None
        if self._key:
            expanded = settings.value(self._key, expanded, type=bool)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._header = QToolButton()
        self._header.setProperty("role", "section")
        self._header.setText(title)
        self._header.setCheckable(True)
        self._header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._header.setToolTip(tr("Nhấn để mở rộng hoặc thu gọn"))
        self._content = content
        content.setContentsMargins(10, 6, 10, 8)
        outer.addWidget(self._header)
        outer.addWidget(content)
        self._header.toggled.connect(self._on_toggled)
        self._header.setChecked(bool(expanded))
        self._on_toggled(bool(expanded))

    def is_expanded(self):
        return self._header.isChecked()

    def set_expanded(self, expanded):
        self._header.setChecked(bool(expanded))

    def _on_toggled(self, expanded):
        self._content.setVisible(expanded)
        self._header.setIcon(icon("chevron_down" if expanded else "chevron_right", 14))
        self._header.setIconSize(QSize(14, 14))
        if self._key:
            self._settings.setValue(self._key, bool(expanded))
