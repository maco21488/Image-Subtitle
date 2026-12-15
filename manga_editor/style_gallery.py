"""Style gallery like Word's: every style shown as it looks, right-click to modify, rename or remove."""

from .i18n import tr
from PyQt6.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFontComboBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget, QColorDialog,
)

from .style_presets import (
    APPLY_SIZE_KEY, HOTKEY_DIGITS, HOTKEY_KEY, applies_font_size, describe_style, hotkey_of, hotkey_owners,
    hotkey_text, normalized_style, ordered_names,
)

TILE_SIZE = QSize(160, 58)
COLUMNS = 4

_SHIFTED_DIGIT_KEYS = {
    Qt.Key.Key_ParenRight: 0, Qt.Key.Key_Exclam: 1, Qt.Key.Key_At: 2, Qt.Key.Key_NumberSign: 3,
    Qt.Key.Key_Dollar: 4, Qt.Key.Key_Percent: 5, Qt.Key.Key_AsciiCircum: 6, Qt.Key.Key_Ampersand: 7,
    Qt.Key.Key_Asterisk: 8, Qt.Key.Key_ParenLeft: 9,
}


def hotkey_map_text(styles):
    """One line per hotkey: which style owns Ctrl+1..9 and Ctrl+0, or that it is free."""
    owners = hotkey_owners(styles)
    return "\n".join(
        f"{hotkey_text(digit)}: {owners[digit]}" if digit in owners else tr("{0}: (trống)").format(hotkey_text(digit))
        for digit in HOTKEY_DIGITS
    )


def hotkey_digit(event, shift=False):
    """The digit of a Ctrl+digit (or, with shift=True, Ctrl+Shift+digit) key press on the digit row, else None."""
    wanted = Qt.KeyboardModifier.ControlModifier | (Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier(0))
    if (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier) != wanted:
        return None
    key = event.key()
    if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
        return key - Qt.Key.Key_0
    if shift and key in _SHIFTED_DIGIT_KEYS:
        return _SHIFTED_DIGIT_KEYS[key]
    virtual = event.nativeVirtualKey()  # Windows reports the digit row as 0x30..0x39 whatever the layout makes of Shift
    return virtual - 0x30 if 0x30 <= virtual <= 0x39 else None


def is_backtick_hotkey(event):
    """Ctrl+` / Ctrl+~ (the key left of 1), whatever the layout makes of it."""
    mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier & ~Qt.KeyboardModifier.ShiftModifier
    if mods != Qt.KeyboardModifier.ControlModifier:
        return False
    return event.key() in (Qt.Key.Key_QuoteLeft, Qt.Key.Key_AsciiTilde) or event.nativeVirtualKey() == 0xC0


class StyleHotkeyFilter(QObject):
    """Ctrl+digit while the window is active, whichever widget has the focus."""

    def __init__(self, window, callback):
        super().__init__(window)
        self._window = window
        self._callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
            digit = hotkey_digit(event)
            if digit is not None and self._window.isActiveWindow():
                self._callback(digit)
                return True
        return False


class StyleCombo(QComboBox):
    """Shows the current style; its drop-down is the gallery."""

    popup_requested = pyqtSignal()

    def showPopup(self):
        self.popup_requested.emit()

    def wheelEvent(self, event):
        event.ignore()  # scrolling the ribbon must not restyle the selection


def _luminance(color):
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) / 255.0


def sample_is_dark(data):
    """Light text with a light outline would vanish on a light tile, so those styles get a dark one."""
    if not data["bg_transparent"]:
        return _luminance(QColor(data["background_color"])) < 0.5
    text_light = _luminance(QColor(data["text_color"])) > 0.8
    outline_light = not data["has_outline"] or _luminance(QColor(data["outline_color"])) > 0.8
    return text_light and outline_light


def paint_style_sample(painter, rect, text, preset, caption=None, hotkey=None, pixel_size=18):
    """Paint `text` in the style's font, colour, outline and glow on its background, with a caption underneath."""
    data = normalized_style(preset)
    dark = sample_is_dark(data)
    base = QColor(58, 58, 62) if dark else QColor(250, 250, 250)
    painter.fillRect(rect, base)
    if not data["bg_transparent"]:
        fill = QColor(data["background_color"])
        fill.setAlphaF(max(0.0, min(1.0, data["background_opacity"])))
        painter.fillRect(rect, fill)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    font = QFont(data["font_family"])
    font.setPixelSize(pixel_size)
    font.setBold(data["font_bold"])
    font.setItalic(data["font_italic"])
    metrics = QFontMetrics(font)
    area = rect.adjusted(8, 3, -8, -(18 if caption or hotkey else 3))
    shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, area.width())
    width = metrics.horizontalAdvance(shown)
    left = area.left() + (area.width() - width) / 2.0
    baseline = area.center().y() + (metrics.ascent() - metrics.descent()) / 2.0
    path = QPainterPath()
    path.addText(left, baseline, font, shown)
    if data["has_glow"]:
        glow = QColor(data["glow_color"])
        glow.setAlpha(90)
        painter.strokePath(path, QPen(glow, 6.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if data["has_outline"]:
        thickness = min(3.0, max(1.0, data["outline_thickness"] / 3.0))
        painter.strokePath(path, QPen(QColor(data["outline_color"]), thickness * 2, Qt.PenStyle.SolidLine,
                                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.fillPath(path, QColor(data["text_color"]))
    if data["font_underline"]:
        painter.setPen(QPen(QColor(data["text_color"]), 1.0))
        painter.drawLine(int(left), int(baseline) + 2, int(left + width), int(baseline) + 2)
    painter.restore()

    if caption or hotkey:
        small = QFont()
        small.setPixelSize(10)
        painter.setFont(small)
        painter.setPen(QColor(200, 200, 205) if dark else QColor(90, 90, 95))
        strip = rect.adjusted(8, rect.height() - 17, -8, -2)
        small_metrics = QFontMetrics(small)
        right_width = small_metrics.horizontalAdvance(hotkey) + 6 if hotkey else 0
        if caption:
            painter.drawText(
                strip.adjusted(0, 0, -right_width, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                small_metrics.elidedText(caption, Qt.TextElideMode.ElideRight, strip.width() - right_width),
            )
        if hotkey:
            painter.drawText(strip, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, hotkey)


def style_caption(preset):
    data = normalized_style(preset)
    size = f"{data['font_size']}pt" if applies_font_size(preset) else tr("cỡ tự động")
    return f"{data['font_family']} · {size}"


class StyleTile(QWidget):
    activated = pyqtSignal(str)
    context_requested = pyqtSignal(str, QPoint)

    def __init__(self, name, preset, current=False, size=TILE_SIZE, parent=None):
        super().__init__(parent)
        self.name = name
        self.preset = preset
        self.current = current
        self._hover = False
        self.setFixedSize(size)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("\n".join(describe_style(name, preset)))

    def set_preset(self, preset):
        self.preset = preset
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit(self.name)

    def contextMenuEvent(self, event):
        self.context_requested.emit(self.name, event.globalPos())

    def paintEvent(self, event):
        painter = QPainter(self)
        digit = hotkey_of(self.preset)
        paint_style_sample(
            painter, self.rect(), self.name, self.preset, caption=style_caption(self.preset),
            hotkey=hotkey_text(digit) if digit is not None else None,
        )
        if self.current or self._hover:
            painter.setPen(QPen(QColor(38, 128, 235) if self.current else QColor(150, 150, 155), 2))
            painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
        painter.end()


class StyleGalleryPopup(QFrame):
    """Drop-down gallery. `controller` supplies the actions (the ribbon)."""

    def __init__(self, controller, styles, current, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.controller = controller
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        names = ordered_names(styles)
        if names:
            grid = QGridLayout()
            grid.setSpacing(6)
            for index, name in enumerate(names):
                tile = StyleTile(name, styles[name], current=(name == current))
                tile.activated.connect(self._choose)
                tile.context_requested.connect(self._show_menu)
                grid.addWidget(tile, index // COLUMNS, index % COLUMNS)
            layout.addLayout(grid)
        else:
            layout.addWidget(QLabel(tr("Chưa có style nào. Chọn một textbox đã chỉnh đẹp rồi bấm “Tạo style…”.")))
        hint = QLabel(tr("Chuột phải vào style để sửa, đổi tên hoặc xóa.\n") + hotkey_map_text(styles))
        hint.setStyleSheet("color: #8a8a8f; font-size: 11px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)
        create = QPushButton(tr("Tạo style từ textbox đang chọn…"))
        create.setFlat(True)
        create.clicked.connect(lambda: self._later(controller.create_style_from_selection))
        layout.addWidget(create)

    def _later(self, action, *args):
        self.close()
        QTimer.singleShot(0, lambda: action(*args))

    def _choose(self, name):
        self._later(self.controller.apply_style_named, name)

    def _show_menu(self, name, global_pos):
        menu = QMenu(self)
        update = menu.addAction(tr("Cập nhật “{0}” theo textbox đang chọn").format(name))
        update.setEnabled(self.controller.has_selection())
        modify = menu.addAction(tr("Chỉnh sửa style…"))
        select = menu.addAction(tr("Chọn tất cả textbox dùng style này"))
        menu.addSeparator()
        rename = menu.addAction(tr("Đổi tên…"))
        remove = menu.addAction(tr("Xóa khỏi thư viện style"))
        chosen = menu.exec(global_pos)
        actions = {
            update: self.controller.update_style_from_selection, modify: self.controller.modify_style,
            select: self.controller.select_blocks_with_style, rename: self.controller.rename_style,
            remove: self.controller.remove_style,
        }
        if chosen in actions:
            self._later(actions[chosen], name)


class ColorButton(QPushButton):
    changed = pyqtSignal()

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedWidth(64)
        self.clicked.connect(self._pick)
        self._paint()

    def color(self):
        return QColor(self._color)

    def _paint(self):
        self.setStyleSheet(f"background-color: {self._color.name()}; border: 1px solid #666; min-height: 18px;")
        self.setToolTip(self._color.name().upper())

    def _pick(self):
        chosen = QColorDialog.getColor(self._color, self)
        if chosen.isValid():
            self._color = chosen
            self._paint()
            self.changed.emit()


class StyleEditDialog(QDialog):
    """Name, hotkey, font-size option and every look setting of one style, with a live preview."""

    def __init__(self, name, preset, styles, parent=None, title="Chỉnh sửa style"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._original_name = name
        self._styles = styles
        self._base = dict(preset)
        data = normalized_style(preset)

        form = QFormLayout()
        self.name_edit = QLineEdit(name)
        form.addRow(tr("Tên style:"), self.name_edit)

        self.hotkey_combo = QComboBox()
        self.hotkey_combo.addItem(tr("Không gán"), None)
        owners = hotkey_owners(styles)
        for digit in HOTKEY_DIGITS:
            owner = owners.get(digit)
            taken = tr("  (đang gán: {0})").format(owner) if owner and owner != name else ""
            self.hotkey_combo.addItem(hotkey_text(digit) + taken, digit)
        self.hotkey_combo.setToolTip(tr("Chọn phím đang gán cho style khác thì phím đó chuyển sang style này"))
        current_hotkey = hotkey_of(preset)
        self.hotkey_combo.setCurrentIndex(0 if current_hotkey is None else self.hotkey_combo.findData(current_hotkey))
        form.addRow(tr("Phím tắt:"), self.hotkey_combo)

        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self.font_combo.setCurrentFont(QFont(data["font_family"]))
        form.addRow("Font:", self.font_combo)

        size_row = QHBoxLayout()
        self.apply_size_check = QCheckBox(tr("Áp dụng cỡ chữ"))
        self.apply_size_check.setChecked(applies_font_size(preset))
        self.apply_size_check.setToolTip(tr("Tắt: style không đổi cỡ chữ, cỡ chữ tự co theo mask"))
        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 500)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setValue(data["font_size"])
        self.size_spin.setEnabled(self.apply_size_check.isChecked())
        self.apply_size_check.toggled.connect(self.size_spin.setEnabled)
        size_row.addWidget(self.apply_size_check)
        size_row.addWidget(self.size_spin)
        size_row.addStretch()
        form.addRow(tr("Cỡ chữ:"), size_row)

        flags = QHBoxLayout()
        self.bold_check = QCheckBox(tr("Đậm"))
        self.italic_check = QCheckBox(tr("Nghiêng"))
        self.underline_check = QCheckBox(tr("Gạch chân"))
        self.vertical_check = QCheckBox(tr("Chữ dọc"))
        for check, key in ((self.bold_check, "font_bold"), (self.italic_check, "font_italic"),
                           (self.underline_check, "font_underline"), (self.vertical_check, "vertical_text")):
            check.setChecked(data[key])
            flags.addWidget(check)
        form.addRow(tr("Kiểu chữ:"), flags)

        self.h_align_combo = QComboBox()
        for value, label in (("left", tr("Trái")), ("center", tr("Giữa")), ("right", tr("Phải")), ("justify", tr("Đều hai bên"))):
            self.h_align_combo.addItem(label, value)
        self.h_align_combo.setCurrentIndex(max(0, self.h_align_combo.findData(data["h_align"])))
        self.v_align_combo = QComboBox()
        for value, label in (("top", tr("Trên")), ("center", tr("Giữa")), ("bottom", tr("Dưới"))):
            self.v_align_combo.addItem(label, value)
        self.v_align_combo.setCurrentIndex(max(0, self.v_align_combo.findData(data["v_align"])))
        align_row = QHBoxLayout()
        align_row.addWidget(self.h_align_combo)
        align_row.addWidget(self.v_align_combo)
        form.addRow(tr("Căn ngang / dọc:"), align_row)

        self.text_color = ColorButton(data["text_color"])
        form.addRow(tr("Màu chữ:"), self.text_color)

        self.outline_check, self.outline_color, self.outline_size = self._effect_row(
            form, tr("Viền"), data["has_outline"], data["outline_color"], data["outline_thickness"], 50,
        )
        self.glow_check, self.glow_color, self.glow_size = self._effect_row(
            form, "Glow", data["has_glow"], data["glow_color"], data["glow_thickness"], 100,
        )

        bg_row = QHBoxLayout()
        self.bg_transparent_check = QCheckBox(tr("Trong suốt"))
        self.bg_transparent_check.setChecked(data["bg_transparent"])
        self.bg_color = ColorButton(data["background_color"])
        self.bg_opacity = QSpinBox()
        self.bg_opacity.setRange(0, 100)
        self.bg_opacity.setSuffix(" %")
        self.bg_opacity.setValue(int(round(data["background_opacity"] * 100)))
        for widget in (self.bg_transparent_check, self.bg_color, self.bg_opacity):
            bg_row.addWidget(widget)
        bg_row.addStretch()
        self.bg_transparent_check.toggled.connect(self._sync_background_enabled)
        form.addRow(tr("Nền:"), bg_row)
        self._sync_background_enabled()

        self.preview = StyleTile(tr("Văn bản mẫu"), self.result_style(), size=QSize(300, 70))
        self.preview.setCursor(Qt.CursorShape.ArrowCursor)
        self.preview.setToolTip("")
        form.addRow(tr("Xem trước:"), self.preview)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        for signal in (
            self.font_combo.currentFontChanged, self.apply_size_check.toggled, self.size_spin.valueChanged,
            self.bold_check.toggled, self.italic_check.toggled, self.underline_check.toggled,
            self.text_color.changed, self.outline_check.toggled, self.outline_color.changed,
            self.outline_size.valueChanged, self.glow_check.toggled, self.glow_color.changed,
            self.glow_size.valueChanged, self.bg_transparent_check.toggled, self.bg_color.changed,
            self.bg_opacity.valueChanged,
        ):
            signal.connect(lambda *_: self.preview.set_preset(self.result_style()))

    @staticmethod
    def _effect_row(form, label, enabled, color, size, maximum):
        row = QHBoxLayout()
        check = QCheckBox(tr("Bật"))
        check.setChecked(enabled)
        button = ColorButton(color)
        spin = QSpinBox()
        spin.setRange(1, maximum)
        spin.setSuffix(" px")
        spin.setValue(int(size))
        for widget in (check, button, spin):
            row.addWidget(widget)
        row.addStretch()
        form.addRow(f"{label}:", row)
        return check, button, spin

    def _sync_background_enabled(self, *_):
        solid = not self.bg_transparent_check.isChecked()
        self.bg_color.setEnabled(solid)
        self.bg_opacity.setEnabled(solid)

    def style_name(self):
        return self.name_edit.text().strip()

    def result_style(self):
        """The edited style: fields this dialog does not show (warp, shape...) stay as they were."""
        style = dict(self._base)
        style.update({
            "font_family": self.font_combo.currentFont().family(),
            "font_size": self.size_spin.value(),
            APPLY_SIZE_KEY: self.apply_size_check.isChecked(),
            "vertical_text": self.vertical_check.isChecked(),
            "h_align": self.h_align_combo.currentData(),
            "v_align": self.v_align_combo.currentData(),
            "font_bold": self.bold_check.isChecked(),
            "font_italic": self.italic_check.isChecked(),
            "font_underline": self.underline_check.isChecked(),
            "text_color": self.text_color.color().name(),
            "has_outline": self.outline_check.isChecked(),
            "outline_color": self.outline_color.color().name(),
            "outline_thickness": self.outline_size.value(),
            "has_glow": self.glow_check.isChecked(),
            "glow_color": self.glow_color.color().name(),
            "glow_thickness": self.glow_size.value(),
            "bg_transparent": self.bg_transparent_check.isChecked(),
            "background_color": self.bg_color.color().name(),
            "background_opacity": self.bg_opacity.value() / 100.0,
        })
        digit = self.hotkey_combo.currentData()
        style.pop(HOTKEY_KEY, None)
        if digit is not None:
            style[HOTKEY_KEY] = digit
        return style

    def _accept(self):
        name = self.style_name()
        if not name:
            QMessageBox.warning(self, "Style", tr("Hãy nhập tên style."))
            return
        if name != self._original_name and name in self._styles:
            QMessageBox.warning(self, "Style", tr("Đã có style tên “{0}”.").format(name))
            return
        self.accept()
