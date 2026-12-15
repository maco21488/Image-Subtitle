from .i18n import tr
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QScrollArea, QLabel, QSizePolicy, QMenu
from PyQt6.QtGui import QPixmap, QColor, QAction
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QEvent, QTimer


class ThumbnailPanel(QWidget):
    """Panel to display thumbnails of loaded images"""
    
    image_selected = pyqtSignal(int)  # Emits index of selected image
    remove_requested = pyqtSignal(int)  # Emits index of thumbnail to remove
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.images = []  # List of (image_path, QPixmap)
        self.selected_index = -1
        self.thumbnail_size = 100
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        
        # Layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        
        # Scroll area for thumbnails
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.installEventFilter(self)
        self.scroll_area.viewport().installEventFilter(self)
        
        # Container for thumbnail widgets
        self.thumbnails_container = QWidget()
        self.thumbnails_layout = QVBoxLayout(self.thumbnails_container)
        self.thumbnails_layout.setContentsMargins(5, 5, 5, 5)
        self.thumbnails_layout.setSpacing(5)
        
        self.scroll_area.setWidget(self.thumbnails_container)
        layout.addWidget(self.scroll_area)
        
        # Store thumbnail labels for updating
        self.thumbnail_labels = []
        
    def add_image(self, image_path, pixmap):
        """Add an image to the thumbnail panel"""
        self.insert_image(len(self.images), image_path, pixmap)

    def insert_image(self, index, image_path, pixmap):
        """Insert an image thumbnail at a specific index."""
        index = max(0, min(index, len(self.images)))
        self.images.insert(index, (image_path, pixmap))
        if 0 <= self.selected_index and index <= self.selected_index:
            self.selected_index += 1
        self._create_thumbnail(index)
        self._reindex_labels()
        
    def _create_thumbnail(self, index):
        """Create a thumbnail label for the image at given index"""
        image_path, pixmap = self.images[index]
        
        # Create clickable label
        label = ThumbnailLabel(self)
        label.index = index
        label.installEventFilter(self)
        label.clicked.connect(lambda: self.setFocus(Qt.FocusReason.MouseFocusReason))
        label.clicked.connect(lambda lbl=label: self.select_image(lbl.index))
        label.remove_requested.connect(self.remove_requested.emit)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setCursor(Qt.CursorShape.PointingHandCursor)
        label.image_path = image_path
        
        self.thumbnail_labels.insert(index, label)
        self.thumbnails_layout.insertWidget(index, label)
        
        # Update thumbnail display
        self._update_thumbnail_display(index)
    
    def replace_pixmap(self, index, pixmap):
        """Show an edited page in its existing thumbnail slot."""
        if 0 <= index < len(self.images):
            self.images[index] = (self.images[index][0], pixmap)
            self._update_thumbnail_display(index)

    def _update_thumbnail_display(self, index):
        """Update the display of a specific thumbnail"""
        if 0 <= index < len(self.thumbnail_labels):
            _, pixmap = self.images[index]
            label = self.thumbnail_labels[index]
            
            # Scale pixmap to fit within the thumbnail area while preserving aspect ratio
            scaled_pixmap = pixmap.scaled(
                self.thumbnail_size,
                self.thumbnail_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            label.setPixmap(scaled_pixmap)
            label.setFixedSize(scaled_pixmap.width() + 10, scaled_pixmap.height() + 10)
    
    def select_image(self, index):
        """Select an image by index"""
        if 0 <= index < len(self.images):
            # Update previous selection
            if 0 <= self.selected_index < len(self.thumbnail_labels):
                self.thumbnail_labels[self.selected_index].set_selected(False)
            
            # Update new selection
            self.selected_index = index
            self.thumbnail_labels[index].set_selected(True)
            
            # Scroll to selected thumbnail once the layout has placed it
            self.thumbnails_layout.activate()
            label = self.thumbnail_labels[index]

            def _scroll_to_label(lbl=label):
                try:
                    lbl.scrollIntoView(self.scroll_area, Qt.AlignmentFlag.AlignVCenter)
                except RuntimeError:
                    pass  # label was removed before the timer fired

            QTimer.singleShot(0, _scroll_to_label)
            
            # Emit signal
            self.image_selected.emit(index)
    
    def _navigate_by_key(self, event):
        if event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_PageUp):
            direction = -1
        elif event.key() in (Qt.Key.Key_Down, Qt.Key.Key_PageDown):
            direction = 1
        else:
            return False
        if self.images:
            index = 0 if self.selected_index < 0 else self.selected_index + direction
            if 0 <= index < len(self.images) and index != self.selected_index:
                self.select_image(index)
        event.accept()
        return True

    def event(self, event):
        # Without this the window's Up/Down shortcuts (nudge blocks) swallow the keys before keyPressEvent sees them.
        if event.type() == QEvent.Type.ShortcutOverride and self._is_navigation_key(event):
            event.accept()
            return True
        return super().event(event)

    @staticmethod
    def _is_navigation_key(event):
        return event.modifiers() == Qt.KeyboardModifier.NoModifier and event.key() in (
            Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
        )

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and self._navigate_by_key(event):
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if not self._navigate_by_key(event):
            super().keyPressEvent(event)

    def get_current_image(self):
        """Get the currently selected image"""
        if 0 <= self.selected_index < len(self.images):
            return self.images[self.selected_index]
        return None, None
    
    def get_image_count(self):
        """Get the number of loaded images"""
        return len(self.images)
    
    def clear_images(self):
        """Clear all thumbnails"""
        self.images.clear()
        self.thumbnail_labels.clear()
        self.selected_index = -1
        
        # Clear layout
        while self.thumbnails_layout.count():
            child = self.thumbnails_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

    def remove_image(self, index):
        """Remove an image thumbnail and reindex remaining items."""
        if not (0 <= index < len(self.images)):
            return

        self.images.pop(index)

        label = self.thumbnail_labels.pop(index)
        self.thumbnails_layout.removeWidget(label)
        label.deleteLater()

        self._reindex_labels()

        if not self.images:
            self.selected_index = -1
            return

        if self.selected_index == index:
            self.selected_index = -1
            new_index = min(index, len(self.images) - 1)
            self.select_image(new_index)
        elif self.selected_index > index:
            self.selected_index -= 1

    def _reindex_labels(self):
        for i, thumb_label in enumerate(self.thumbnail_labels):
            thumb_label.index = i
    
    def resizeEvent(self, event):
        """Handle panel resize to adjust thumbnail sizes"""
        super().resizeEvent(event)
        # Calculate new thumbnail size based on panel width
        new_size = max(50, min(150, self.width() - 20))
        if new_size != self.thumbnail_size:
            self.thumbnail_size = new_size
            # Update all thumbnails
            for i in range(len(self.thumbnail_labels)):
                self._update_thumbnail_display(i)


class ThumbnailLabel(QLabel):
    """Custom label for thumbnails with click detection"""
    
    clicked = pyqtSignal()
    remove_requested = pyqtSignal(int)
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.index = -1
        self.selected = False
        self.image_path = ""
        self.setScaledContents(False)
    
    def mousePressEvent(self, event):
        """Emit clicked signal on mouse click"""
        if event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            return
        self.clicked.emit()

    def _show_context_menu(self, global_pos):
        menu = QMenu(self)
        remove_action = QAction(tr("Xóa trang"), self)
        remove_action.triggered.connect(lambda: self.remove_requested.emit(self.index))
        menu.addAction(remove_action)
        menu.exec(global_pos)
    
    def set_selected(self, selected):
        """Set the selected state and update appearance"""
        self.selected = selected
        if selected:
            self.setStyleSheet("""
                QLabel {
                    border: 3px solid #2ecc71;
                    background-color: #2b2b2b;
                }
            """)
        else:
            self.setStyleSheet("""
                QLabel {
                    border: 1px solid #555555;
                    background-color: #2b2b2b;
                }
            """)
    
    def scrollIntoView(self, scroll_area, align):
        """Scroll this label into view within the scroll area"""
        scroll_area.ensureWidgetVisible(self, 0, 50)
