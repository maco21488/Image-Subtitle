"""Inline rich-text editor for the manga canvas.

Typing goes to a hidden QTextEdit whose document has exactly the layout the canvas draws (image pixels, shared via
`text_layout`); the canvas draws the text, an overlay draws the caret and selection, and mouse clicks are mapped to
characters through that same layout, so what is clicked is what is seen at any zoom or rotation.
"""

from .i18n import tr
import time

from PyQt6 import sip
from PyQt6.QtWidgets import (
    QTextEdit, QWidget, QHBoxLayout, QPushButton,
    QFontComboBox, QSpinBox, QColorDialog, QApplication,
)
from PyQt6.QtGui import QFont, QColor, QPen, QTextCharFormat, QTextCursor, QPainter, QTransform
from PyQt6.QtCore import Qt, QPoint, QPointF, QRectF, QTimer, pyqtSignal

from . import text_layout


class FormatToolbar(QWidget):
    """Floating mini toolbar for rich-text formatting (Bold, Italic, Underline, Color, Font, Size)."""

    format_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setStyleSheet("""
            QWidget { background: #2b2b2b; border: 1px solid #555; border-radius: 4px; }
            QPushButton { color: white; background: #3c3c3c; border: 1px solid #555;
                          border-radius: 3px; padding: 2px 6px; min-width: 24px; font-size: 12px; }
            QPushButton:checked { background: #0078d4; border-color: #0078d4; }
            QPushButton:hover { background: #505050; }
            QFontComboBox, QSpinBox { color: white; background: #3c3c3c; border: 1px solid #555;
                                       border-radius: 3px; padding: 1px 3px; font-size: 11px; }
            QFontComboBox { min-width: 120px; max-width: 150px; }
            QFontComboBox QAbstractItemView { color: white; background: #3c3c3c;
                                              selection-background-color: #0078d4;
                                              selection-color: white; border: 1px solid #555; }
            QFontComboBox::drop-down { border: none; background: #505050; width: 18px; }
            QSpinBox { min-width: 45px; max-width: 55px; }
            QSpinBox::up-button { width: 16px; subcontrol-origin: border;
                                  subcontrol-position: top right; }
            QSpinBox::down-button { width: 16px; subcontrol-origin: border;
                                    subcontrol-position: bottom right; }
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)

        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self.font_combo.currentFontChanged.connect(self._on_font_changed)
        layout.addWidget(self.font_combo)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 500)
        self.size_spin.setValue(12)
        self.size_spin.valueChanged.connect(self._on_size_changed)
        layout.addWidget(self.size_spin)

        self.bold_btn = QPushButton("B")
        self.bold_btn.setCheckable(True)
        self.bold_btn.setFont(QFont("", -1, QFont.Weight.Bold))
        self.bold_btn.clicked.connect(self._on_bold)
        layout.addWidget(self.bold_btn)

        self.italic_btn = QPushButton("I")
        self.italic_btn.setCheckable(True)
        f = QFont()
        f.setItalic(True)
        self.italic_btn.setFont(f)
        self.italic_btn.clicked.connect(self._on_italic)
        layout.addWidget(self.italic_btn)

        self.underline_btn = QPushButton("U")
        self.underline_btn.setCheckable(True)
        f2 = QFont()
        f2.setUnderline(True)
        self.underline_btn.setFont(f2)
        self.underline_btn.clicked.connect(self._on_underline)
        layout.addWidget(self.underline_btn)

        self.color_btn = QPushButton("A")
        self.color_btn.setStyleSheet(
            "QPushButton { color: #e74c3c; font-weight: bold; }"
        )
        self.color_btn.clicked.connect(self._on_color)
        layout.addWidget(self.color_btn)

        self._editor = None
        self._updating = False

    def attach_editor(self, editor):
        self._editor = editor

    def _live_editor(self):
        # The editor can be deleted while this toolbar still gets signals (late font-combo notifications).
        if self._editor is not None and sip.isdeleted(self._editor):
            self._editor = None
        return self._editor

    def _current_format(self):
        editor = self._live_editor()
        if editor is None:
            return QTextCharFormat()
        return editor.currentCharFormat()

    def update_from_cursor(self):
        """Sync toolbar buttons with the format at the current cursor position."""
        if self._live_editor() is None:
            return
        self._updating = True
        fmt = self._current_format()
        self.bold_btn.setChecked(fmt.fontWeight() == QFont.Weight.Bold)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.underline_btn.setChecked(fmt.fontUnderline())
        # Not fmt.fontFamily(): on an empty paragraph (its whole text was just deleted) it crashes Qt natively.
        families = fmt.fontFamilies()
        font_family = str(families[0]) if families else ""
        if font_family:
            self.font_combo.setCurrentFont(QFont(font_family))
        size = int(round(fmt.fontPointSize())) if fmt.fontPointSize() > 0 else 12
        self.size_spin.setValue(size)
        self._updating = False

    def _apply_format(self, fmt):
        if self._live_editor() is None or self._updating:
            return
        cursor = self._editor.textCursor()
        if cursor.hasSelection():
            cursor.mergeCharFormat(fmt)
        else:
            self._editor.mergeCurrentCharFormat(fmt)
        self.format_changed.emit()

    def _on_bold(self):
        fmt = QTextCharFormat()
        fmt.setFontWeight(
            QFont.Weight.Bold if self.bold_btn.isChecked() else QFont.Weight.Normal
        )
        self._apply_format(fmt)

    def _on_italic(self):
        fmt = QTextCharFormat()
        fmt.setFontItalic(self.italic_btn.isChecked())
        self._apply_format(fmt)

    def _on_underline(self):
        fmt = QTextCharFormat()
        fmt.setFontUnderline(self.underline_btn.isChecked())
        self._apply_format(fmt)

    def _on_color(self):
        current = self._current_format().foreground().color()
        color = QColorDialog.getColor(current, self, tr("Chọn màu chữ"))
        if color.isValid():
            fmt = QTextCharFormat()
            fmt.setForeground(color)
            self._apply_format(fmt)

    def _on_font_changed(self, font):
        if self._updating:
            return
        fmt = QTextCharFormat()
        fmt.setFontFamilies([font.family()])
        self._apply_format(fmt)

    def _on_size_changed(self, size):
        if self._updating:
            return
        fmt = QTextCharFormat()
        fmt.setFontPointSize(float(size))
        self._apply_format(fmt)


class InlineCaretOverlay(QWidget):
    """Selection highlight and caret over the canvas, drawn through the box's own transform (zoom, offset, rotation)."""

    def __init__(self, canvas, editor):
        super().__init__(canvas)
        self._editor = editor
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAutoFillBackground(False)

    def paintEvent(self, event):
        editor = self._editor
        if editor is None or editor.is_closed():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setTransform(editor.canvas_transform())
        if editor.textCursor().hasSelection():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 120, 215, 110))
            for rect in editor.selection_rects():
                painter.drawRect(rect)
        elif editor.caret_visible():
            rect = editor.caret_rect_local()
            for color, width in ((QColor(0, 0, 0, 150), 3.0), (QColor(255, 255, 255), 1.0)):
                pen = QPen(color, width)
                pen.setCosmetic(True)  # stays a hairline at any zoom
                painter.setPen(pen)
                painter.drawLine(QPointF(rect.x(), rect.y()), QPointF(rect.x(), rect.bottom()))
        painter.end()


class InlineTextEditor(QTextEdit):
    """Input layer over the canvas: it takes the typing, the canvas keeps drawing the text.

    The widget itself paints nothing and ignores the mouse. Its document is laid out in image pixels with the
    same configuration the canvas uses, so `render_document()` can be drawn as is and mouse positions map to
    characters through the very layout that is on screen.
    """

    editing_finished = pyqtSignal(object, str)  # (block, html_text)
    editing_cancelled = pyqtSignal()
    content_changed = pyqtSignal()  # the canvas should redraw this box from render_document()

    def __init__(self, parent_canvas, block, app, display_lang_index=0):
        super().__init__(parent_canvas)
        self.block = block
        self.app = app
        self.display_lang_index = display_lang_index
        self._toolbar = None
        self._overlay = None
        self._committed = False
        self._block_html_text = getattr(block, "html_text", {}) or {}
        self._block_translations = getattr(block, "translations", []) or []
        self._block_text = getattr(block, "text", "")
        self._had_html = bool(self._block_html_text.get(display_lang_index))
        self._preedit = ""
        self._caret_on = True
        self._laying_out = False
        self._dragging = False
        self._last_double_click = 0.0

        self.setAcceptRichText(True)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # Transparent and borderless: the canvas draws the box, its background, the text and its effects.
        self.setStyleSheet("QTextEdit { background: transparent; border: none; padding: 0px; margin: 0px; }")

        font_family = getattr(block, "font_family", None) or "Arial"
        resolve_font = getattr(app, "_effective_font_family", None)
        if callable(resolve_font):
            font_family = resolve_font(font_family) or font_family  # the canvas draws with this family
        font_size = int(block.get_font_size(display_lang_index) or 12)
        default_font = QFont(font_family)
        default_font.setPointSizeF(float(font_size))
        default_font.setBold(bool(getattr(block, "font_bold", False)))
        default_font.setItalic(bool(getattr(block, "font_italic", False)))
        default_font.setUnderline(bool(getattr(block, "font_underline", False)))
        self._default_font = default_font
        self.setFont(default_font)

        # Load existing content
        text_color = getattr(block, "text_color", None)
        if isinstance(text_color, str):
            text_color = QColor(text_color)
        if not isinstance(text_color, QColor) or not text_color.isValid():
            text_color = QColor("#000000")
        self._base_family, self._base_size, self._base_color = font_family, float(font_size), text_color
        html = self._block_html_text.get(display_lang_index)
        if html:
            self.setHtml(html)
        else:
            # Convert plain text to initial HTML with block's default styling
            plain = self._get_plain_text()
            if plain:
                self.setPlainText(plain)
                # Apply block's default formatting to all text
                cursor = self.textCursor()
                cursor.select(QTextCursor.SelectionType.Document)
                fmt = QTextCharFormat()
                fmt.setFontFamilies([font_family])
                fmt.setFontPointSize(float(font_size))
                if default_font.bold():
                    fmt.setFontWeight(QFont.Weight.Bold)
                if default_font.italic():
                    fmt.setFontItalic(True)
                if default_font.underline():
                    fmt.setFontUnderline(True)
                fmt.setForeground(text_color)
                cursor.mergeCharFormat(fmt)
                cursor.clearSelection()
                self.setTextCursor(cursor)

        self._apply_layout()
        self.setGeometry(parent_canvas.rect())
        self._overlay = InlineCaretOverlay(parent_canvas, self)
        self._overlay.setGeometry(parent_canvas.rect())

        # Connect cursor changes to toolbar sync
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.selectionChanged.connect(self._refresh_overlay)
        self.currentCharFormatChanged.connect(self._on_format_at_cursor)

        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)

        self._blink = QTimer(self)
        self._blink.timeout.connect(self._toggle_caret)
        self.document().contentsChanged.connect(self._on_contents_changed)

    def begin_editing(self):
        """Show the editor and start the caret."""
        self.show()
        self._overlay.show()
        self._overlay.raise_()
        self.setFocus()
        flash = QApplication.cursorFlashTime()
        if flash > 0:
            self._blink.start(max(100, flash // 2))

    def is_closed(self):
        return self._committed

    def caret_visible(self):
        return self._caret_on and self.hasFocus()

    def _refresh_overlay(self):
        if self._overlay is not None and not sip.isdeleted(self._overlay):
            self._overlay.update()

    def _toggle_caret(self):
        self._caret_on = not self._caret_on
        self._refresh_overlay()

    def _apply_layout(self):
        """Lay the document out exactly as the canvas does (QTextEdit would otherwise round the width to whole pixels)."""
        if self._laying_out:
            return
        self._laying_out = True
        try:
            self.setLineWrapMode(QTextEdit.LineWrapMode.FixedPixelWidth)
            self.setLineWrapColumnOrWidth(max(1, int(text_layout.box_width(self.block))))
            text_layout.configure_document(self.document(), self.block, self._default_font)
        finally:
            self._laying_out = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_layout()

    def _on_contents_changed(self):
        self._caret_on = True
        if abs(self.document().textWidth() - text_layout.box_width(self.block)) > 1e-6:
            self._apply_layout()
        self._refresh_overlay()
        self.content_changed.emit()

    def uses_rich_text(self):
        """True when the box needs HTML: it had some, or the text now carries formatting beyond the box's style."""
        return self._had_html or self._has_custom_formatting()

    def _has_custom_formatting(self):
        block = self.document().begin()
        while block.isValid():
            for fragment in block.textFormats():
                if fragment.length <= 0:
                    continue
                fmt = fragment.format
                families = fmt.fontFamilies()
                if families and str(families[0]) != self._base_family:
                    return True
                size = fmt.fontPointSize()
                if size > 0 and abs(size - self._base_size) > 0.05:
                    return True
                if (fmt.fontWeight() >= QFont.Weight.DemiBold) != bool(getattr(self.block, "font_bold", False)):
                    return True
                if fmt.fontItalic() != bool(getattr(self.block, "font_italic", False)):
                    return True
                if fmt.fontUnderline() != bool(getattr(self.block, "font_underline", False)):
                    return True
                brush = fmt.foreground()
                if brush.style() != Qt.BrushStyle.NoBrush and brush.color().rgb() != self._base_color.rgb():
                    return True
            block = block.next()
        return False

    def render_document(self):
        """The document the canvas draws for the box: this one, plus the text still being composed (IME)."""
        if not self._preedit:
            return self.document()
        clone = self.document().clone()
        cursor = QTextCursor(clone)
        cursor.setPosition(self.textCursor().position())
        cursor.insertText(self._preedit)
        text_layout.configure_document(clone, self.block, self._default_font)
        return clone

    def render_key(self):
        """Changes whenever what `render_document()` shows changes."""
        return (self.document().revision(), self._preedit, self.textCursor().position())

    def inputMethodEvent(self, event):
        self._preedit = event.preeditString()
        super().inputMethodEvent(event)
        self.content_changed.emit()

    def inputMethodQuery(self, query, *args):
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            rect = self.caret_rect_local()
            return self.canvas_transform().mapRect(QRectF(rect.x(), rect.y(), 1.0, rect.height())).toAlignedRect()
        return super().inputMethodQuery(query, *args)

    def paintEvent(self, event):
        # Nothing is painted here: the canvas draws the text and the overlay draws the caret and selection.
        pass

    # ── Geometry shared with the canvas ───────────────────────────────────
    def _shift_wide(self):
        # Plain boxes are drawn line by line, which lets over-wide lines overflow both sides.
        return not self.uses_rich_text()

    def doc_origin(self):
        return text_layout.document_origin(self.block, self.document())

    def canvas_transform(self):
        """Document coordinates to canvas pixels: box rotation, image offset and zoom, as the canvas paints them."""
        zoom = float(self.app.zoom_factor)
        offset = self.app.canvas_preview_offset
        transform = QTransform()
        transform.scale(zoom, zoom)
        transform.translate(offset.x(), offset.y())
        center = self.block.rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(self.block.angle)
        transform.translate(-center.x(), -center.y())
        origin = self.doc_origin()
        transform.translate(origin.x(), origin.y())
        return transform

    def caret_rect_local(self):
        return text_layout.caret_rect(self.document(), self.block, self.textCursor().position(), self._shift_wide())

    def selection_rects(self):
        cursor = self.textCursor()
        return text_layout.selection_rects(
            self.document(), self.block, cursor.selectionStart(), cursor.selectionEnd(), self._shift_wide(),
        )

    def _to_document_point(self, image_pos):
        inverse, ok = text_layout.block_transform(self.block).inverted()
        local = inverse.map(image_pos) if ok else QPointF(image_pos)
        return local - self.doc_origin()

    def contains_point(self, image_pos):
        """True when `image_pos` (image coordinates) is on the box or on the text that overflows it."""
        doc = self.document()
        inverse, ok = text_layout.block_transform(self.block).inverted()
        if not ok:
            return False
        area = QRectF(self.doc_origin(), doc.size()).united(self.block.rect)
        return area.contains(inverse.map(image_pos))

    def position_at(self, image_pos):
        return text_layout.position_at(self.document(), self.block, self._to_document_point(image_pos), self._shift_wide())

    def handle_mouse(self, kind, image_pos, event):
        """Mouse input from the canvas; True when it was used for editing (a click outside commits and is not used)."""
        if self._committed:
            return False
        inside = self.contains_point(image_pos)
        if kind == "move":
            if self._dragging and event.buttons() & Qt.MouseButton.LeftButton:
                cursor = self.textCursor()
                cursor.setPosition(self.position_at(image_pos), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(cursor)
                return True
            if inside:
                self.parentWidget().setCursor(Qt.CursorShape.IBeamCursor)
            return inside
        if kind == "release":
            was_dragging, self._dragging = self._dragging, False
            return was_dragging
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if not inside:
            if kind == "press":
                self.commit()
            return False
        cursor = self.textCursor()
        position = self.position_at(image_pos)
        now = time.monotonic()
        if kind == "double":
            cursor.setPosition(position)
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            self._last_double_click = now
            self._dragging = False
        elif now - self._last_double_click < QApplication.doubleClickInterval() / 1000.0:
            cursor.setPosition(position)
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            self._last_double_click = 0.0
            self._dragging = False
        elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
            self._dragging = True
        else:
            cursor.setPosition(position)
            self._dragging = True
        self.setTextCursor(cursor)
        self.setFocus()
        return True

    def _get_plain_text(self):
        translations = self._block_translations
        if self.display_lang_index == 1 and len(translations) > 0:
            return translations[0] or self._block_text
        elif self.display_lang_index == 2 and len(translations) > 1:
            return translations[1] or self._block_text
        return self._block_text

    def sync_view(self):
        """Follow canvas resizes, zoom and image offset changes while the editor is open."""
        canvas = self.parentWidget()
        if canvas is not None:
            if self.geometry() != canvas.rect():
                self.setGeometry(canvas.rect())
            if self._overlay is not None and self._overlay.geometry() != canvas.rect():
                self._overlay.setGeometry(canvas.rect())
        self._refresh_overlay()
        self._position_toolbar()

    def attach_toolbar(self, toolbar):
        self._toolbar = toolbar
        toolbar.attach_editor(self)
        toolbar.update_from_cursor()
        self._position_toolbar()

    def _position_toolbar(self):
        """Position toolbar above the box."""
        if self._toolbar is None:
            return
        bounds = text_layout.block_transform(self.block).mapRect(QRectF(self.block.rect))
        zoom = float(self.app.zoom_factor)
        offset = self.app.canvas_preview_offset
        corner = QPoint(int((bounds.x() + offset.x()) * zoom), int((bounds.y() + offset.y()) * zoom))
        global_pos = self.mapToGlobal(corner)
        tb_height = self._toolbar.sizeHint().height()
        self._toolbar.move(global_pos.x(), global_pos.y() - tb_height - 4)
        self._toolbar.show()

    def _on_cursor_moved(self):
        self._caret_on = True
        self._refresh_overlay()
        if self._toolbar:
            self._toolbar.update_from_cursor()

    def _on_format_at_cursor(self, fmt):
        if self._toolbar:
            self._toolbar.update_from_cursor()

    def commit(self):
        """Save HTML content back to the block and close."""
        if self._committed:
            return
        self._committed = True
        html = self.toHtml()
        self.editing_finished.emit(self.block, html)
        self._close()

    def cancel(self):
        """Discard changes and close."""
        if self._committed:
            return
        self._committed = True
        self.editing_cancelled.emit()
        self._close()

    def _close(self):
        if self._toolbar:
            self._toolbar.hide()
            self._toolbar.attach_editor(None)
        self.hide()
        self._blink.stop()
        if self._overlay is not None and not sip.isdeleted(self._overlay):
            self._overlay.hide()
            self._overlay.deleteLater()
        self._overlay = None
        self.deleteLater()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            return
        if event.key() == Qt.Key.Key_Return and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.commit()
            return

        if event.key() == Qt.Key.Key_Space and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            cursor = self.textCursor()
            if not cursor.hasSelection():
                block = cursor.block()
                if block.isValid():
                    pos = cursor.positionInBlock()
                    layout = block.layout()
                    if layout is not None:
                        line = layout.lineForTextPosition(pos)
                        if line.isValid():
                            if line.textStart() == pos:
                                cursor.insertText("\u00A0")
                                self.setTextCursor(cursor)
                                self.ensureCursorVisible()
                                event.accept()
                                return

        super().keyPressEvent(event)

    def _focus_is_on_toolbar(self):
        """Check if the current focus widget belongs to the toolbar or its popups."""
        focus_widget = QApplication.focusWidget()
        if focus_widget is None:
            return False
        # Direct child of toolbar
        if self._toolbar and (focus_widget is self._toolbar or
                              self._toolbar.isAncestorOf(focus_widget)):
            return True
        # Focus on a popup window (e.g. font combo dropdown, color dialog)
        focus_window = focus_widget.window()
        if focus_window and focus_window is not self.window():
            return True
        return False

    def focusOutEvent(self, event):
        # Don't commit if focus went to the toolbar or a popup
        if self._toolbar and self._focus_is_on_toolbar():
            return
        # Use a short delay so popup windows can register as focus targets
        QTimer.singleShot(100, self._check_focus_and_maybe_commit)
        super().focusOutEvent(event)

    def _check_focus_and_maybe_commit(self):
        """Deferred focus check — commit only if focus truly left the editor+toolbar."""
        if self._committed:
            return
        # Re-check: is focus back on us or on the toolbar?
        focus_widget = QApplication.focusWidget()
        if focus_widget is self:
            return
        if self._toolbar and self._focus_is_on_toolbar():
            return
        self.commit()
