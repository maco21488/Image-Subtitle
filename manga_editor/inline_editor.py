"""Inline rich-text editor overlay and formatting toolbar for the manga canvas."""

from PyQt6.QtWidgets import (
    QTextEdit, QWidget, QHBoxLayout, QPushButton,
    QFontComboBox, QSpinBox, QColorDialog, QApplication,
)
from PyQt6.QtGui import (
    QFont, QColor, QTextCharFormat, QTextCursor, QKeySequence,
    QShortcut, QPalette, QTextOption,
)
from PyQt6.QtCore import Qt, QRectF, QPointF, QSizeF, pyqtSignal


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

    def _current_format(self):
        if self._editor is None:
            return QTextCharFormat()
        return self._editor.currentCharFormat()

    def update_from_cursor(self):
        """Sync toolbar buttons with the format at the current cursor position."""
        if self._editor is None:
            return
        self._updating = True
        fmt = self._current_format()
        self.bold_btn.setChecked(fmt.fontWeight() == QFont.Weight.Bold)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.underline_btn.setChecked(fmt.fontUnderline())
        font_family = fmt.fontFamily()
        if font_family:
            self.font_combo.setCurrentFont(QFont(font_family))
        size = int(fmt.fontPointSize()) if fmt.fontPointSize() > 0 else 12
        self.size_spin.setValue(size)
        self._updating = False

    def _apply_format(self, fmt):
        if self._editor is None or self._updating:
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
        color = QColorDialog.getColor(current, self, "Chọn màu chữ")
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


class InlineTextEditor(QTextEdit):
    """A QTextEdit that overlays the canvas for in-place rich text editing."""

    editing_finished = pyqtSignal(object, str)  # (block, html_text)
    editing_cancelled = pyqtSignal()

    def __init__(self, parent_canvas, block, app, display_lang_index=0):
        super().__init__(parent_canvas)
        self.block = block
        self.app = app
        self.display_lang_index = display_lang_index
        self._toolbar = None
        self._committed = False
        self._block_html_text = getattr(block, "html_text", {}) or {}
        self._block_translations = getattr(block, "translations", []) or []
        self._block_text = getattr(block, "text", "")

        self.setAcceptRichText(True)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setContentsMargins(0, 0, 0, 0)
        self.setViewportMargins(0, 0, 0, 0)
        self.setAutoFillBackground(False)
        self.document().setDocumentMargin(0)
        text_option = QTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(text_option)
        self.setStyleSheet("QTextEdit { background: transparent; border: none; padding: 0px; margin: 0px; }")

        # Semi-transparent background so user sees the image beneath
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(255, 255, 255, 180))
        self.setPalette(palette)
        self.setStyleSheet("QTextEdit { border: 2px solid #0078d4; border-radius: 2px; }")

        # Set default font from block
        font_family = getattr(block, "font_family", None) or "Arial"
        font_size = int(getattr(block, "font_size", 12) or 12)
        default_font = QFont(font_family, font_size)
        default_font.setBold(bool(getattr(block, "font_bold", False)))
        default_font.setItalic(bool(getattr(block, "font_italic", False)))
        default_font.setUnderline(bool(getattr(block, "font_underline", False)))
        self.setFont(default_font)
        self.document().setDefaultFont(default_font)

        # Load existing content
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
                text_color = getattr(block, "text_color", None)
                if isinstance(text_color, str):
                    try:
                        text_color = QColor(text_color)
                    except Exception:
                        text_color = QColor("#000000")
                if not isinstance(text_color, QColor):
                    text_color = QColor("#000000")
                fmt.setForeground(text_color)
                cursor.mergeCharFormat(fmt)
                cursor.clearSelection()
                self.setTextCursor(cursor)

        # Position overlay on canvas
        self._reposition()

        # Ensure document width matches text wrapping used by the canvas renderer
        self._sync_document_layout()

        # Connect cursor changes to toolbar sync
        self.cursorPositionChanged.connect(self._on_cursor_moved)
        self.currentCharFormatChanged.connect(self._on_format_at_cursor)

        self.show()
        self.setFocus()
        # Select all initially for convenience
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)

    def _get_plain_text(self):
        translations = self._block_translations
        if self.display_lang_index == 1 and len(translations) > 0:
            return translations[0] or self._block_text
        elif self.display_lang_index == 2 and len(translations) > 1:
            return translations[1] or self._block_text
        return self._block_text

    def _reposition(self):
        """Map block's image-space rect to canvas widget coordinates."""
        zoom = self.app.zoom_factor
        offset = self.app.canvas_preview_offset
        r = self.block.rect
        x = (r.x() + offset.x()) * zoom
        y = (r.y() + offset.y()) * zoom
        w = r.width() * zoom
        h = r.height() * zoom
        self.setGeometry(int(x), int(y), int(w), int(h))
        self._sync_document_layout()
        self._sync_vertical_alignment()

    def _sync_vertical_alignment(self):
        if self.block is None:
            return
        v_align = getattr(self.block, "v_align", "center")
        doc_height = self.document().size().height()
        widget_height = max(1, self.height())
        if v_align == "top":
            top_margin = 0
        elif v_align == "bottom":
            top_margin = max(0, int(widget_height - doc_height))
        else:
            top_margin = max(0, int((widget_height - doc_height) / 2))
        self.setViewportMargins(0, top_margin, 0, 0)

    def _sync_document_layout(self):
        line_wrap_width = max(1, self.width() - 4)
        self.setLineWrapMode(QTextEdit.LineWrapMode.FixedPixelWidth)
        self.setLineWrapColumnOrWidth(line_wrap_width)
        self.document().setTextWidth(line_wrap_width)
        self.document().setPageSize(QSizeF(line_wrap_width, 1_000_000))
        self.setContentsMargins(0, 0, 0, 0)
        self.setViewportMargins(0, 0, 0, 0)
        text_option = QTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        if getattr(self.block, "h_align", "center") == "right":
            text_option.setAlignment(Qt.AlignmentFlag.AlignRight)
        elif getattr(self.block, "h_align", "center") == "center":
            text_option.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            text_option.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self.document().setDefaultTextOption(text_option)
        self.setAlignment(text_option.alignment())
        self._sync_vertical_alignment()

    def attach_toolbar(self, toolbar):
        self._toolbar = toolbar
        toolbar.attach_editor(self)
        toolbar.update_from_cursor()
        self._position_toolbar()

    def _position_toolbar(self):
        """Position toolbar above the editor."""
        if self._toolbar is None:
            return
        # Map editor's top-left to global, then place toolbar above
        global_pos = self.mapToGlobal(self.rect().topLeft())
        tb_height = self._toolbar.sizeHint().height()
        self._toolbar.move(global_pos.x(), global_pos.y() - tb_height - 4)
        self._toolbar.show()

    def _on_cursor_moved(self):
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
        from PyQt6.QtCore import QTimer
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
