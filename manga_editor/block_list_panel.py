from .i18n import tr
from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QPushButton,
    QHBoxLayout,
    QComboBox,
    QAbstractItemView,
    QButtonGroup,
    QRadioButton,
    QGroupBox,
    QTextEdit,
    QStyledItemDelegate,
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSignal as Signal, QRect, QSize
from PyQt6.QtGui import QKeyEvent

ROW_MIN_HEIGHT = 28
CELL_PADDING = 12  # horizontal text margins plus the editor frame


def wrapped_height(font_metrics, text, width):
    """Height needed to show `text` word-wrapped into `width` pixels, newlines included."""
    flags = int(Qt.TextFlag.TextWordWrap.value) | int(Qt.AlignmentFlag.AlignLeft.value)
    return font_metrics.boundingRect(QRect(0, 0, max(20, width), 100000), flags, text or " ").height()


class MultiLineTextEdit(QTextEdit):
    commitRequested = Signal()

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
            else:
                event.accept()
                self.commitRequested.emit()
            return
        super().keyPressEvent(event)


class MultiLineTextDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._editors = {}  # (row, column) -> editor, so the row grows with the text being typed

    def createEditor(self, parent, option, index):
        if index.column() not in (1, 2):
            return super().createEditor(parent, option, index)
        editor = MultiLineTextEdit(parent)
        editor.setAcceptRichText(False)
        editor.setTabChangesFocus(True)
        editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        editor.setPlaceholderText(tr("Shift+Enter để xuống dòng, Enter để hoàn tất"))
        editor.commitRequested.connect(lambda: self.commitData.emit(editor))
        editor.commitRequested.connect(lambda: self.closeEditor.emit(editor, QStyledItemDelegate.EndEditHint.SubmitModelCache))
        key = (index.row(), index.column())
        model = index.model()
        self._editors[key] = editor
        editor.destroyed.connect(lambda *_: self._editors.pop(key, None))
        editor.textChanged.connect(lambda: self.sizeHintChanged.emit(model.index(*key)))
        return editor

    def setEditorData(self, editor, index):
        if isinstance(editor, QTextEdit):
            editor.setPlainText(index.data() or "")
            cursor = editor.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            editor.setTextCursor(cursor)
            return
        super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        if isinstance(editor, QTextEdit):
            model.setData(index, editor.toPlainText())
            return
        super().setModelData(editor, model, index)

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)

    def sizeHint(self, option, index):
        base = super().sizeHint(option, index)
        if index.column() not in (1, 2):
            return base
        editor = self._editors.get((index.row(), index.column()))
        text = editor.toPlainText() if editor is not None else (index.data() or "")
        tree = option.widget
        width = tree.columnWidth(index.column()) if tree is not None else base.width()
        height = wrapped_height(option.fontMetrics, str(text), width - CELL_PADDING) + CELL_PADDING
        return QSize(base.width(), max(ROW_MIN_HEIGHT, height))


class BlockListTree(QTreeWidget):
    order_changed = pyqtSignal()
    row_moved = pyqtSignal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(3)
        self.setHeaderLabels(["STT", tr("Gốc"), tr("Dịch")])
        self.setRootIsDecorated(False)
        # Highlight only selected cells to avoid washing out the whole row.
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setAllColumnsShowFocus(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)  # Disable built-in drag/drop
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setAlternatingRowColors(True)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.header().sectionResized.connect(lambda *_: self.scheduleDelayedItemsLayout())
        self.setColumnWidth(0, 50)
        self.setColumnWidth(1, 200)
        self.setColumnWidth(2, 200)
        self.setStyleSheet(
            "QTreeWidget::item:selected { background-color: rgba(38, 128, 235, 0.35); border: 1px solid #4d8fdd; color: #ffffff; }"
            "QTreeWidget::item:selected:active { background-color: rgba(38, 128, 235, 0.45); color: #ffffff; }"
        )

        # Custom drag/drop variables
        self.drag_start_pos = None
        self.dragged_item = None
        self.active_column = 2
        self._dragging_reorder = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.pos())
            if item:
                self.drag_start_pos = event.pos()
                self.dragged_item = item
                col = self.columnAt(event.pos().x())
                if col in (1, 2):
                    self.active_column = col
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_start_pos and self.dragged_item and (event.pos() - self.drag_start_pos).manhattanLength() > 10:
            # Start dragging
            self._dragging_reorder = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            # Do not pass drag motion to base class; it causes unwanted selection sweep.
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        handled_drag = False
        if event.button() == Qt.MouseButton.LeftButton and self.dragged_item:
            if self._dragging_reorder:
                # Perform drop
                drop_item = self.itemAt(event.pos())
                if drop_item and drop_item != self.dragged_item:
                    current_row = self.indexOfTopLevelItem(self.dragged_item)
                    drop_row = self.indexOfTopLevelItem(drop_item)

                    item = self.takeTopLevelItem(current_row)
                    if current_row < drop_row:
                        drop_row -= 1
                    self.insertTopLevelItem(drop_row, item)
                    self.setCurrentItem(item)
                    self.order_changed.emit()
                handled_drag = True

            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.drag_start_pos = None
            self.dragged_item = None
            self._dragging_reorder = False
            if handled_drag:
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_C:
                parent = self.parent()
                if parent and hasattr(parent, "copy_selected_rows"):
                    parent.copy_selected_rows()
                    return
            if event.key() == Qt.Key.Key_V:
                parent = self.parent()
                if parent and hasattr(parent, "paste_selected_rows"):
                    parent.paste_selected_rows()
                    return
            if event.key() == Qt.Key.Key_Up:
                self._move_current_row(-1)
                return
            if event.key() == Qt.Key.Key_Down:
                self._move_current_row(1)
                return
        super().keyPressEvent(event)

    def _move_current_row(self, delta):
        current = self.currentItem()
        if not current:
            return
        current_row = self.indexOfTopLevelItem(current)
        target_row = current_row + delta
        if target_row < 0 or target_row >= self.topLevelItemCount():
            return
        item = self.takeTopLevelItem(current_row)
        self.insertTopLevelItem(target_row, item)
        self.setCurrentItem(item)
        self.order_changed.emit()


class BlockListPanel(QWidget):
    selection_changed = pyqtSignal(int)
    order_changed = pyqtSignal(list)
    text_changed = pyqtSignal(int, int, str, int)  # index, column, text, translation_index

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

        title = QLabel(tr("Danh sách textbox"))
        title.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(title)

        self.panel_info = QLabel(tr("Danh sách gốc và dịch, sửa trực tiếp vào cột Dịch"))
        self.panel_info.setStyleSheet("color: #9b9b9b; font-size: 11px;")
        layout.addWidget(self.panel_info)

        translation_box = QGroupBox(tr("Bản dịch đang chỉnh"))
        translation_layout = QHBoxLayout(translation_box)
        translation_layout.setContentsMargins(8, 4, 8, 4)
        translation_layout.setSpacing(12)
        translation_layout.addWidget(QLabel(tr("Chọn dịch:")))
        self.translation_group = QButtonGroup(self)
        self.trans_radio1 = QRadioButton(tr("Dịch 1"))
        self.trans_radio2 = QRadioButton(tr("Dịch 2"))
        self.trans_radio1.setChecked(True)
        self.trans_radio1.setToolTip(tr("Chọn để chỉnh nội dung Dịch 1"))
        self.trans_radio2.setToolTip(tr("Chọn để chỉnh nội dung Dịch 2"))
        self.translation_group.addButton(self.trans_radio1, 0)
        self.translation_group.addButton(self.trans_radio2, 1)
        self.translation_group.buttonClicked.connect(self.on_translation_changed)
        translation_layout.addWidget(self.trans_radio1)
        translation_layout.addWidget(self.trans_radio2)
        translation_layout.addStretch()
        layout.addWidget(translation_box)

        copy_box = QGroupBox("Copy / Paste")
        copy_layout = QHBoxLayout(copy_box)
        copy_layout.setContentsMargins(8, 4, 8, 4)
        copy_layout.setSpacing(12)
        copy_layout.addWidget(QLabel(tr("Cột thao tác:")))
        self.copy_group = QButtonGroup(self)
        self.copy_radio0 = QRadioButton(tr("Gốc"))
        self.copy_radio1 = QRadioButton(tr("Dịch (đang chỉnh)"))
        self.copy_radio1.setChecked(True)
        self.copy_radio0.setToolTip(tr("Copy nội dung gốc"))
        self.copy_radio1.setToolTip(tr("Copy nội dung của cột dịch đang chỉnh (Dịch 1 hoặc Dịch 2)"))
        self.copy_group.addButton(self.copy_radio0, 0)
        self.copy_group.addButton(self.copy_radio1, 1)
        copy_layout.addWidget(self.copy_radio0)
        copy_layout.addWidget(self.copy_radio1)
        copy_layout.addStretch()
        layout.addWidget(copy_box)

        self.translation_index = 0  # 0 for translation 1, 1 for translation 2

        self.tree = BlockListTree(self)
        self.tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.order_changed.connect(self._on_order_changed)
        self.tree.setItemDelegate(MultiLineTextDelegate(self.tree))
        layout.addWidget(self.tree)

        controls = QHBoxLayout()
        self.up_btn = QPushButton("↑")
        self.down_btn = QPushButton("↓")
        self.copy_btn = QPushButton(tr("Copy tất cả"))
        self.paste_btn = QPushButton(tr("Dán vào dịch"))
        self.copy_btn.setToolTip(tr("Copy toàn bộ cột đang chọn vào clipboard"))
        self.paste_btn.setToolTip(tr("Dán clipboard thành từng dòng vào cột dịch đang chọn"))
        self.up_btn.clicked.connect(lambda: self.tree._move_current_row(-1))
        self.down_btn.clicked.connect(lambda: self.tree._move_current_row(1))
        self.copy_btn.clicked.connect(self.copy_all_texts)
        self.paste_btn.clicked.connect(self.paste_all_texts)
        controls.addWidget(self.up_btn)
        controls.addWidget(self.down_btn)
        controls.addWidget(self.copy_btn)
        controls.addWidget(self.paste_btn)
        controls.addStretch()
        layout.addLayout(controls)

        self.blocks = []
        self.translation_index = 0
        self._refreshing = False

    def update_blocks(self, blocks):
        self.blocks = blocks
        self._refreshing = True
        self.tree.blockSignals(True)
        self.tree.clear()
        translation_label = tr("Dịch 1") if self.translation_index == 0 else tr("Dịch 2")
        self.tree.setHeaderLabels(["STT", tr("Gốc"), translation_label])
        selected_idx = -1
        for index, block in enumerate(blocks):
            original = block.text if block.text else ""
            translation = ""
            if self.translation_index == 0 and len(block.translations) > 0:
                translation = block.translations[0]
            elif self.translation_index == 1 and len(block.translations) > 1:
                translation = block.translations[1]
            
            # Add render mode indicator to STT column
            mode_indicator = ""
            render_mode = getattr(block, "text_render_mode", 0)
            if render_mode == 1:
                mode_indicator = " [O]"  # O = Outside mask
            elif render_mode == 2:
                mode_indicator = " [I]"  # I = Inside mask
            
            item = QTreeWidgetItem([f"{index + 1}{mode_indicator}", original, translation])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.block = block
            self.tree.addTopLevelItem(item)
            if block.selected and selected_idx == -1:
                selected_idx = index
        # Sync tree highlight to canvas selection without emitting signals
        if selected_idx >= 0:
            self.tree.setCurrentItem(self.tree.topLevelItem(selected_idx))
        else:
            self.tree.clearSelection()
            self.tree.setCurrentItem(None)
        self.tree.blockSignals(False)
        self._refreshing = False
        self.tree.doItemsLayout()

    def select_block(self, index):
        if index < 0 or index >= self.tree.topLevelItemCount():
            return
        item = self.tree.topLevelItem(index)
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)

    def _on_selection_changed(self):
        if self._refreshing:
            return
        item = self.tree.currentItem()
        if not item:
            return
        current_col = self.tree.currentColumn()
        if current_col in (1, 2):
            self.tree.active_column = current_col
        block = getattr(item, 'block', None)
        if block is not None:
            self.selection_changed.emit(self.blocks.index(block))

    def _on_order_changed(self):
        if self._refreshing:
            return
        reordered = []
        for row in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(row)
            block = getattr(item, 'block', None)
            if block is not None:
                reordered.append(block)
                item.setText(0, str(row + 1))
        self.blocks[:] = reordered
        self.order_changed.emit(reordered)

    def _on_item_changed(self, item, column):
        if self._refreshing:
            return
        block = getattr(item, 'block', None)
        if block is None:
            return
        text = item.text(column)
        if column in (1, 2):
            self.text_changed.emit(self.blocks.index(block), column, text, self.translation_index)

    def _ensure_translation_length(self, block, index):
        while len(block.translations) <= index:
            block.translations.append("")

    def on_translation_changed(self, button):
        self.translation_index = self.translation_group.id(button)
        self.update_blocks(self.blocks)

    def copy_all_texts(self):
        copy_mode = self.copy_group.checkedId()  # 0: Gốc, 1: Dịch đang chỉnh
        lines = []
        for block in self.blocks:
            if copy_mode == 0:
                content = block.text.strip()
            else:
                idx = self.translation_index
                content = block.translations[idx] if len(block.translations) > idx else ""
            if content:
                lines.append(content)
        if lines:
            QApplication.clipboard().setText("\n".join(lines))

    def paste_all_texts(self):
        clipboard_text = QApplication.clipboard().text().strip()
        if not clipboard_text:
            return
        lines = [line.strip() for line in clipboard_text.splitlines() if line.strip()]
        if not lines:
            return

        target_index = self.translation_index
        self._refreshing = True
        for row, block in enumerate(self.blocks):
            if row >= len(lines):
                break
            item = self.tree.topLevelItem(row)
            if item is not None:
                item.setText(2, lines[row])
                self.text_changed.emit(row, 2, lines[row], target_index)
        self._refreshing = False

    def _selected_row_indices(self):
        rows = set()
        for item in self.tree.selectedItems():
            row = self.tree.indexOfTopLevelItem(item)
            if row >= 0:
                rows.add(row)
        return sorted(rows)

    def _active_text_column(self):
        col = self.tree.currentColumn()
        if col in (1, 2):
            return col
        if self.tree.active_column in (1, 2):
            return self.tree.active_column
        return 2

    def copy_selected_rows(self):
        rows = self._selected_row_indices()
        if not rows:
            current = self.tree.currentItem()
            if current:
                idx = self.tree.indexOfTopLevelItem(current)
                if idx >= 0:
                    rows = [idx]
        if not rows:
            return

        col = self._active_text_column()
        lines = []
        for row in rows:
            if row >= len(self.blocks):
                continue
            block = self.blocks[row]
            if col == 1:
                lines.append(block.text or "")
            else:
                txt = block.translations[self.translation_index] if len(block.translations) > self.translation_index else ""
                lines.append(txt or "")
        QApplication.clipboard().setText("\n".join(lines))

    def paste_selected_rows(self):
        text = QApplication.clipboard().text()
        if not text:
            return
        lines = text.splitlines()
        if not lines:
            return

        rows = self._selected_row_indices()
        if not rows:
            current = self.tree.currentItem()
            if current:
                idx = self.tree.indexOfTopLevelItem(current)
                if idx >= 0:
                    rows = [idx]
        if not rows:
            return

        col = self._active_text_column()
        start_row = rows[0]
        target_rows = rows if len(rows) > 1 else list(range(start_row, min(len(self.blocks), start_row + len(lines))))

        self._refreshing = True
        for i, row in enumerate(target_rows):
            if i >= len(lines) or row >= len(self.blocks):
                break
            value = lines[i]
            block = self.blocks[row]
            item = self.tree.topLevelItem(row)
            if col == 1:
                if item is not None:
                    item.setText(1, value)
                self.text_changed.emit(row, 1, value, self.translation_index)
            else:
                if item is not None:
                    item.setText(2, value)
                self.text_changed.emit(row, 2, value, self.translation_index)
        self._refreshing = False

