import json
import os
import sys

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from manga_editor.models import TextBlock
from manga_editor.project_io import load_project, load_combined_project, is_combined_project
from manga_editor.dialogs import EditBlockDialog, ReplaceFontDialog




# ─────────────────────────────────────────────────────────────────────────────
# MangaPage – widget that displays one image with its text-blocks overlay
# ─────────────────────────────────────────────────────────────────────────────

class MangaPage(QWidget):
    def __init__(self, img_path, json_path, parent_viewer, auto_load_json=True):
        super().__init__()
        self.viewer = parent_viewer
        self.img_path = img_path
        self.json_path = json_path
        self.base_pixmap = QPixmap(img_path)
        self.blocks: list = []
        self.selected_idx = -1
        self._masked_cache = None
        if auto_load_json:
            self.load_json()
        self.setMouseTracking(True)
        self.setFixedSize(self.base_pixmap.size())

    # ── loading / saving ──────────────────────────────────────────────────────

    def load_json(self):
        if not os.path.exists(self.json_path):
            self.blocks = []
            return
        size = (
            (self.base_pixmap.width(), self.base_pixmap.height())
            if not self.base_pixmap.isNull()
            else None
        )
        try:
            self.blocks = load_project(self.json_path, target_size=size)
        except Exception:
            self.blocks = []

    def set_blocks(self, raw_blocks, original_size=None):
        """Accept list[TextBlock] or list[dict] (raw JSON). Applies coordinate
        scaling when *original_size* differs from the current pixmap size."""
        if not isinstance(raw_blocks, list):
            self.blocks = []
            return
        if raw_blocks and isinstance(raw_blocks[0], TextBlock):
            self.blocks = list(raw_blocks)
        else:
            self.blocks = [
                TextBlock.from_dict(item)
                for item in raw_blocks
                if isinstance(item, dict)
            ]

        if (
            original_size
            and isinstance(original_size, (list, tuple))
            and len(original_size) == 2
            and original_size[0]
            and original_size[1]
            and not self.base_pixmap.isNull()
        ):
            x_scale = self.base_pixmap.width() / float(original_size[0])
            y_scale = self.base_pixmap.height() / float(original_size[1])
            if abs(x_scale - 1.0) > 0.001 or abs(y_scale - 1.0) > 0.001:
                for block in self.blocks:
                    block.rect.setRect(
                        block.rect.x() * x_scale,
                        block.rect.y() * y_scale,
                        block.rect.width() * x_scale,
                        block.rect.height() * y_scale,
                    )
                    block.mask_rects = [
                        [mr[0] * x_scale, mr[1] * y_scale, mr[2] * x_scale, mr[3] * y_scale]
                        for mr in block.mask_rects
                    ]
                    block.mask_polygons = [
                        [[pt[0] * x_scale, pt[1] * y_scale] for pt in poly]
                        for poly in block.mask_polygons
                    ]

    def set_blocks_direct(self, blocks: list):
        """Directly assign a pre-built list of TextBlock objects (no conversion)."""
        self.blocks = list(blocks)
        self.invalidate_cache()
        self.update()

    def to_combined_page_payload(self) -> dict:
        return {
            "filename": os.path.basename(self.img_path),
            "image_size": [self.base_pixmap.width(), self.base_pixmap.height()],
            "blocks": [b.to_dict() for b in self.blocks],
        }

    # ── geometry helpers ──────────────────────────────────────────────────────

    def invalidate_cache(self):
        self._masked_cache = None

    def _get_scaled_rect(self, block: TextBlock, zoom: float) -> QRectF:
        return QRectF(
            block.rect.x() * zoom,
            block.rect.y() * zoom,
            block.rect.width() * zoom,
            block.rect.height() * zoom,
        )

    def get_block_transform(self, block: TextBlock, zoom: float):
        rect = self._get_scaled_rect(block, zoom)
        transform = QTransform()
        center = rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(float(block.angle))
        transform.translate(-center.x(), -center.y())
        return transform, rect

    def hit_test_block(self, pos) -> int:
        if self.viewer.display_mode == 0:
            return -1
        zoom = self.viewer.zoom_factor
        for index in range(len(self.blocks) - 1, -1, -1):
            transform, rect = self.get_block_transform(self.blocks[index], zoom)
            inverse, ok = transform.inverted()
            if ok and rect.contains(inverse.map(pos)):
                return index
        return -1

    def get_selected_block(self):
        if 0 <= self.selected_idx < len(self.blocks):
            return self.blocks[self.selected_idx]
        return None

    # ── mutations ─────────────────────────────────────────────────────────────

    def move_selected(self, dx: float, dy: float) -> bool:
        block = self.get_selected_block()
        if block is None:
            return False
        block.rect.translate(dx, dy)
        block.mask_rects = [
            [mr[0] + dx, mr[1] + dy, mr[2], mr[3]] for mr in block.mask_rects
        ]
        block.mask_polygons = [
            [[pt[0] + dx, pt[1] + dy] for pt in poly] for poly in block.mask_polygons
        ]
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()
        return True

    def mirror_blocks(self):
        width = float(self.base_pixmap.width())
        for block in self.blocks:
            block.rect.moveLeft(width - block.rect.x() - block.rect.width())
            block.mask_rects = [
                [width - mr[0] - mr[2], mr[1], mr[2], mr[3]] for mr in block.mask_rects
            ]
            block.mask_polygons = [
                [[width - pt[0], pt[1]] for pt in reversed(poly)]
                for poly in block.mask_polygons
                if len(poly) >= 3
            ]
            block.angle = -block.angle
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()

    def replace_text(self, find_text: str, replace_str: str) -> int:
        changed = 0
        for block in self.blocks:
            new_text = block.text.replace(find_text, replace_str)
            if new_text != block.text:
                block.text = new_text
                changed += 1
            for idx, item in enumerate(list(block.translations)):
                new_item = item.replace(find_text, replace_str)
                if new_item != item:
                    block.translations[idx] = new_item
                    changed += 1
        if changed:
            self.viewer.mark_dirty()
            self.update()
        return changed

    def replace_font(self, old_font, new_font: str) -> int:
        changed = 0
        for block in self.blocks:
            if old_font is None or block.font_family == old_font:
                if block.font_family != new_font:
                    block.font_family = new_font
                    changed += 1
        if changed:
            self.viewer.mark_dirty()
            self.update()
        return changed

    # ── rendering ─────────────────────────────────────────────────────────────

    def _build_masked_pixmap(self) -> QPixmap:
        pixmap = QPixmap(self.base_pixmap)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        for block in self.blocks:
            fill_color = QColor(getattr(block, "mask_fill_color", "#FFFFFF"))
            if not fill_color.isValid():
                fill_color = QColor("#FFFFFF")
            painter.setBrush(QBrush(fill_color))

            polygons = block.mask_polygons or []
            drew_polygon = False
            for poly in polygons:
                if len(poly) < 3:
                    continue
                path = QPainterPath()
                path.moveTo(float(poly[0][0]), float(poly[0][1]))
                for point in poly[1:]:
                    path.lineTo(float(point[0]), float(point[1]))
                path.closeSubpath()
                painter.drawPath(path)
                drew_polygon = True

            if drew_polygon:
                continue

            for mr in block.mask_rects:
                painter.drawRect(QRectF(float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])))

        painter.end()
        return pixmap

    def _get_display_pixmap(self) -> QPixmap:
        if self.viewer.display_mode == 0:
            return self.base_pixmap
        if self._masked_cache is None:
            self._masked_cache = self._build_masked_pixmap()
        return self._masked_cache

    # ── mouse events ──────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.viewer.set_active_page(self)
        index = self.hit_test_block(event.position())
        self.selected_idx = index
        if not self.viewer.edit_mode and index >= 0:
            text_value = self.viewer.get_block_display_text(self.blocks[index])
            if text_value:
                QGuiApplication.clipboard().setText(text_value)
                QToolTip.showText(
                    self.mapToGlobal(event.position().toPoint()), "Đã copy văn bản!"
                )
        self.update()
        self.viewer.update_ui_state()

    def mouseDoubleClickEvent(self, event):
        if not self.viewer.edit_mode:
            return
        self.viewer.set_active_page(self)
        index = self.hit_test_block(event.position())
        if index < 0:
            return
        self.selected_idx = index
        dialog = EditBlockDialog(
            self.blocks[index],
            parent=self.viewer,
            display_lang_index=self.viewer.get_text_slot(),
        )
        if dialog.exec():
            self.blocks[index] = dialog.block
            self.invalidate_cache()
            self.viewer.mark_dirty()
            self.update()
            self.viewer.statusBar().showMessage("Đã cập nhật text box", 2500)
        self.viewer.update_ui_state()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        zoom = self.viewer.zoom_factor
        pixmap = self._get_display_pixmap()
        target_w = int(pixmap.width() * zoom)
        target_h = int(pixmap.height() * zoom)
        painter.drawPixmap(0, 0, target_w, target_h, pixmap)

        if self.viewer.display_mode != 0:
            for index, block in enumerate(self.blocks):
                self.draw_block(
                    painter, block, zoom, is_selected=(index == self.selected_idx)
                )

    def draw_block(self, painter, block: TextBlock, zoom: float, is_selected=False):
        from PyQt6.QtGui import QTextDocument, QAbstractTextDocumentLayout
        transform, rect = self.get_block_transform(block, zoom)
        text_value = self.viewer.get_block_display_text(block)
        html = None
        if hasattr(block, "html_text") and isinstance(block.html_text, dict):
            lang_idx = getattr(self.viewer, "get_text_slot", lambda: 0)()
            html = block.html_text.get(lang_idx)
        if not (text_value or html):
            return

        painter.save()
        painter.setTransform(transform, True)

        # Apply mask clipping according to block.text_render_mode
        # 1 = show OUTSIDE mask (hole), 2 = show INSIDE mask
        try:
            clip_path = None
            polys = getattr(block, "mask_polygons", []) or []
            rects = getattr(block, "mask_rects", []) or []
            if block.text_render_mode == 1:
                # Outside mask: create rect with polygon holes (OddEven)
                if polys:
                    clip_path = QPainterPath()
                    clip_path.addRect(rect)
                    for poly in polys:
                        if len(poly) < 3:
                            continue
                        ppts = [QPointF(float(pt[0]) * zoom, float(pt[1]) * zoom) for pt in poly]
                        poly_path = QPainterPath()
                        poly_path.moveTo(ppts[0])
                        for p in ppts[1:]:
                            poly_path.lineTo(p)
                        poly_path.closeSubpath()
                        clip_path.addPath(poly_path)
                    clip_path.setFillRule(Qt.FillRule.OddEvenFill)
                elif rects:
                    clip_path = QPainterPath()
                    clip_path.addRect(rect)
                    for mr in rects:
                        try:
                            mx, my, mw, mh = float(mr[0]) * zoom, float(mr[1]) * zoom, float(mr[2]) * zoom, float(mr[3]) * zoom
                            clip_path.addRect(QRectF(mx, my, mw, mh))
                        except Exception:
                            pass
                    clip_path.setFillRule(Qt.FillRule.OddEvenFill)
            elif block.text_render_mode == 2:
                # Inside mask: clip to polygons or rects
                if polys:
                    clip_path = QPainterPath()
                    for poly in polys:
                        if len(poly) < 3:
                            continue
                        ppts = [QPointF(float(pt[0]) * zoom, float(pt[1]) * zoom) for pt in poly]
                        poly_path = QPainterPath()
                        poly_path.moveTo(ppts[0])
                        for p in ppts[1:]:
                            poly_path.lineTo(p)
                        poly_path.closeSubpath()
                        clip_path.addPath(poly_path)
                elif rects:
                    clip_path = QPainterPath()
                    for mr in rects:
                        try:
                            mx, my, mw, mh = float(mr[0]) * zoom, float(mr[1]) * zoom, float(mr[2]) * zoom, float(mr[3]) * zoom
                            clip_path.addRect(QRectF(mx, my, mw, mh))
                        except Exception:
                            pass
            if clip_path:
                painter.setClipPath(clip_path)
        except Exception:
            # Fail silently and draw without clipping
            pass

        if self.viewer.edit_mode:
            border_pen = QPen(QColor(39, 174, 96, 180), 1)
            border_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(border_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            if is_selected:
                painter.setPen(QPen(QColor(0, 120, 215, 190), 2))
                painter.setBrush(QColor(0, 120, 215, 35))
                painter.drawRect(rect.adjusted(-2, -2, 2, 2))

        if not block.background_transparent:
            bg = QColor(block.background_color)
            bg.setAlphaF(max(0.0, min(float(block.background_opacity), 1.0)))
            painter.setBrush(QBrush(bg))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(rect)

        if html:
            # Rich text rendering
            doc = QTextDocument()
            doc.setHtml(html)
            doc.setTextWidth(rect.width())
            default_font = QFont(block.font_family, max(1, int(block.font_size * zoom)))
            doc.setDefaultFont(default_font)
            layout = doc.documentLayout()
            # Center vertically
            text_height = doc.size().height()
            y_offset = rect.top() + (rect.height() - text_height) / 2
            painter.save()
            painter.translate(rect.left(), y_offset)
            ctx = QAbstractTextDocumentLayout.PaintContext()
            layout.draw(painter, ctx)
            painter.restore()
        else:
            # Plain text rendering (legacy)
            font = QFont(block.font_family, max(1, int(block.font_size * zoom)))
            font.setBold(block.font_bold)
            font.setItalic(block.font_italic)
            font.setUnderline(block.font_underline)
            metrics = QFontMetrics(font)
            lines = []
            current = ""
            max_width = max(20.0, rect.width() - 10 * zoom)
            for word in block.text.split() if not text_value else text_value.split():
                test = current + " " + word if current else word
                if metrics.horizontalAdvance(test) < max_width:
                    current = test
                else:
                    if current:
                        lines.append(current)
                    current = word
            if current:
                lines.append(current)
            if not lines:
                lines = [text_value]

            total_h = len(lines) * metrics.height()
            start_y = rect.top() + (rect.height() - total_h) / 2 + metrics.ascent()
            text_path = QPainterPath()
            for line_index, line in enumerate(lines):
                line_width = metrics.horizontalAdvance(line)
                x_line = rect.left() + (rect.width() - line_width) / 2
                y_line = start_y + line_index * metrics.height()
                text_path.addText(x_line, y_line, font, line)

            if block.has_glow:
                thickness = max(1, int(block.glow_thickness * zoom))
                for step in range(thickness, 0, -3):
                    glow = QColor(block.glow_color)
                    glow.setAlpha(
                        max(20, min(140, int(60 * (1 - step / max(thickness, 1)))))
                    )
                    painter.strokePath(text_path, QPen(glow, step))

            if block.has_outline:
                outline_thickness = max(1, int(block.outline_thickness * zoom))
                painter.strokePath(
                    text_path, QPen(QColor(block.outline_color), outline_thickness)
                )

            painter.fillPath(text_path, QBrush(QColor(block.text_color)))
        painter.restore()


# ─────────────────────────────────────────────────────────────────────────────



# ─────────────────────────────────────────────────────────────────────────────
# MangaWebtoonViewer – main window
# ─────────────────────────────────────────────────────────────────────────────





class MangaWebtoonViewer(QMainWindow):
    DISPLAY_LABELS = ["Ảnh gốc", "Ngôn ngữ 1", "Ngôn ngữ 2", "Ngôn ngữ 3"]
    DISPLAY_TOOLTIPS = [
        "Ẩn toàn bộ mask và text box, chỉ xem ảnh gốc",
        "Hiển thị text gốc cùng mask",
        "Hiển thị Dịch 1 cùng mask",
        "Hiển thị Dịch 2 cùng mask",
    ]

    def shift_page_data_forward(self):
        self.shift_pages("forward", "from_here_forward")

    def shift_page_data_backward(self):
        self.shift_pages("backward", "from_here_backward")

    def shift_all_page_data_forward(self):
        self.shift_pages("forward", "all")

    def shift_all_page_data_backward(self):
        self.shift_pages("backward", "all")

    def show_shortcuts(self):
        msg = (
            "Phím tắt dịch chuyển trang:\n"
            "Ctrl+Shift+PageUp: Đẩy từ trang hiện tại lùi về\n"
            "Ctrl+Shift+PageDown: Đẩy từ trang hiện tại tiến lên\n"
            "Ctrl+PageUp: Đẩy tất cả về trước\n"
            "Ctrl+PageDown: Đẩy tất cả về sau\n"
            "PageUp/PageDown: Chuyển trang\n"
            "Ctrl+S: Lưu JSON\n"
        )
        QMessageBox.information(self, "Phím tắt", msg)

    def goto_prev_image(self):
        if not self.pages:
            return
            
        current_idx = -1
        if self.active_page in self.pages:
            current_idx = self.pages.index(self.active_page)
        else:
            # Nếu chưa có trang nào active, tự động tìm trang đang ở giữa màn hình
            auto_page = self._auto_pick_active_page()
            if auto_page in self.pages:
                current_idx = self.pages.index(auto_page)

        # Chuyển về trang trước đó nếu không phải là trang đầu tiên
        if current_idx > 0:
            target_page = self.pages[current_idx - 1]
            self.set_active_page(target_page)
            # Tự động cuộn màn hình tới trang này (lề 20px)
            self.scroll.ensureWidgetVisible(target_page, 0, 20)

    def goto_next_image(self):
        if not self.pages:
            return
            
        current_idx = -1
        if self.active_page in self.pages:
            current_idx = self.pages.index(self.active_page)
        else:
            auto_page = self._auto_pick_active_page()
            if auto_page in self.pages:
                current_idx = self.pages.index(auto_page)

        # Chuyển tới trang tiếp theo nếu không phải là trang cuối cùng
        if current_idx >= 0 and current_idx < len(self.pages) - 1:
            target_page = self.pages[current_idx + 1]
            self.set_active_page(target_page)
            self.scroll.ensureWidgetVisible(target_page, 0, 20)

    def _setup_global_shortcuts(self):
        from PyQt6.QtGui import QShortcut, QKeySequence
        from PyQt6.QtCore import Qt
        self._shortcuts = []
        def _bind(key_seq, callback, context=Qt.ShortcutContext.WindowShortcut):
            sc = QShortcut(QKeySequence(key_seq), self)
            sc.setContext(context)
            sc.activated.connect(callback)
            self._shortcuts.append(sc)
        _bind("Ctrl+PageUp", self.shift_all_page_data_backward)
        _bind("Ctrl+PageDown", self.shift_all_page_data_forward)
        _bind("Ctrl+Shift+PageUp", self.shift_page_data_backward)
        _bind("Ctrl+Shift+PageDown", self.shift_page_data_forward)
        _bind("PageUp", self.goto_prev_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("PageDown", self.goto_next_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("Ctrl+S", self.save_all_pages)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI Manga Reader – Reader + Edit Mode")
        self.setGeometry(100, 100, 1180, 920)
        self.zoom_factor = 0.7
        self.display_mode = 1
        self.edit_mode = False
        self.pages = []
        self.active_page = None
        self.current_directory = None
        self.current_combined_json_path = None
        self.is_dirty = False
        self.init_ui()

    # ── UI construction ───────────────────────────────────────────────────────

    def init_ui(self):
        self._setup_global_shortcuts()
        # ── Menu Bar ──────────────────────────────────────────────
        menubar = self.menuBar()
        edit_menu = menubar.addMenu("Edit")
        edit_menu.addAction("Đẩy từ trang hiện tại tiến lên", self.shift_page_data_forward)
        edit_menu.addAction("Đẩy từ trang hiện tại lùi về", self.shift_page_data_backward)
        edit_menu.addAction("Đẩy tất cả về sau", self.shift_all_page_data_forward)
        edit_menu.addAction("Đẩy tất cả về trước", self.shift_all_page_data_backward)
        edit_menu.addSeparator()
        edit_menu.addAction("Phím tắt", self.show_shortcuts)
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # ── row 1: file / mode controls ──────────────────────────────────────
        controls = QHBoxLayout()
        controls.setSpacing(6)

        self.btn_open = QPushButton("Mở Thư Mục Manga")
        self.btn_open.clicked.connect(self.open_directory)
        controls.addWidget(self.btn_open)

        self.btn_load_json = QPushButton("Load JSON")
        self.btn_load_json.clicked.connect(self.load_combined_json)
        controls.addWidget(self.btn_load_json)

        self.display_group = QButtonGroup(self)
        self.display_buttons = []
        for index, label in enumerate(self.DISPLAY_LABELS):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setToolTip(self.DISPLAY_TOOLTIPS[index])
            if index == self.display_mode:
                btn.setChecked(True)
            self.display_group.addButton(btn, index)
            self.display_buttons.append(btn)
            controls.addWidget(btn)
        self.display_group.idClicked.connect(self.set_display_mode)

        self.btn_mirror = QPushButton("Mirror tất cả")
        self.btn_mirror.setToolTip("Mirror vị trí các khối trên TẤT CẢ trang")
        self.btn_mirror.clicked.connect(self.mirror_all_pages)
        controls.addWidget(self.btn_mirror)

        self.btn_edit_mode = QPushButton("Edit Mode")
        self.btn_edit_mode.setCheckable(True)
        self.btn_edit_mode.clicked.connect(self.toggle_edit_mode)
        controls.addWidget(self.btn_edit_mode)

        self.btn_save = QPushButton("Lưu JSON")
        self.btn_save.clicked.connect(self.save_all_pages)
        controls.addWidget(self.btn_save)

        controls.addStretch()
        controls.addWidget(QLabel("Ctrl+Cuộn = Zoom  |  Double-click block = sửa"))
        root.addLayout(controls)

        # ── row 2: edit controls ──────────────────────────────────────────────
        edit_bar = QHBoxLayout()
        edit_bar.setSpacing(6)

        for label, dx, dy in [("←", -5, 0), ("↑", 0, -5), ("↓", 0, 5), ("→", 5, 0)]:
            btn = QPushButton(label)
            btn.clicked.connect(
                (lambda _dx=dx, _dy=dy: lambda: self.move_selected_block(_dx, _dy))()
            )
            edit_bar.addWidget(btn)

        edit_bar.addWidget(self._separator())

        self.btn_replace_text = QPushButton("Thay thế chữ")
        self.btn_replace_text.clicked.connect(self.replace_text_globally)
        edit_bar.addWidget(self.btn_replace_text)

        self.btn_replace_font = QPushButton("Thay thế font")
        self.btn_replace_font.clicked.connect(self.replace_font_globally)
        edit_bar.addWidget(self.btn_replace_font)

        edit_bar.addWidget(self._separator())

        # ── 4 page-shift operations ───────────────────────────────────────────
        edit_bar.addWidget(QLabel("Dịch khối:"))

        self.btn_shift_all_back = QPushButton("◄◄ Tất cả về trước")
        self.btn_shift_all_back.setToolTip(
            "Dịch chuyển khối của TẤT CẢ trang lên trang trước\n"
            "(trang đầu mất khối, khối cuối bị bỏ)"
        )
        self.btn_shift_all_back.clicked.connect(lambda: self.shift_pages("backward", "all"))
        edit_bar.addWidget(self.btn_shift_all_back)

        self.btn_shift_all_fwd = QPushButton("►► Tất cả về sau")
        self.btn_shift_all_fwd.setToolTip(
            "Dịch chuyển khối của TẤT CẢ trang xuống trang sau\n"
            "(trang cuối mất khối, khối đầu bị bỏ)"
        )
        self.btn_shift_all_fwd.clicked.connect(lambda: self.shift_pages("forward", "all"))
        edit_bar.addWidget(self.btn_shift_all_fwd)

        self.btn_shift_here_back = QPushButton("◄ Từ đây về trước")
        self.btn_shift_here_back.setToolTip(
            "Dịch chuyển khối từ trang active và tất cả trang sau lên một trang"
        )
        self.btn_shift_here_back.clicked.connect(
            lambda: self.shift_pages("backward", "from_here_backward")
        )
        edit_bar.addWidget(self.btn_shift_here_back)

        self.btn_shift_here_fwd = QPushButton("► Từ đây về sau")
        self.btn_shift_here_fwd.setToolTip(
            "Dịch chuyển khối từ trang active và tất cả trang sau xuống một trang"
        )
        self.btn_shift_here_fwd.clicked.connect(
            lambda: self.shift_pages("forward", "from_here_forward")
        )
        edit_bar.addWidget(self.btn_shift_here_fwd)

        edit_bar.addWidget(self._separator())
        self.active_page_label = QLabel("Trang active: chưa chọn")
        edit_bar.addWidget(self.active_page_label)
        edit_bar.addStretch()
        root.addLayout(edit_bar)

        # ── scroll area ───────────────────────────────────────────────────────
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_content = QWidget()
        self.webtoon_layout = QVBoxLayout(self.scroll_content)
        self.webtoon_layout.setSpacing(15)
        self.webtoon_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.scroll_content)
        self.scroll.viewport().installEventFilter(self)
        root.addWidget(self.scroll)

        self.update_ui_state()

    @staticmethod
    def _separator() -> QLabel:
        sep = QLabel("|")
        sep.setStyleSheet("color: #aaa; margin: 0 4px;")
        return sep

    # ── state management ──────────────────────────────────────────────────────

    def set_active_page(self, page):
        if self.active_page is not None and self.active_page is not page:
            self.active_page.selected_idx = -1
            self.active_page.update()
        self.active_page = page
        self.update_ui_state()

    def _auto_pick_active_page(self):
        if not self.pages:
            return None

        # Choose the page closest to the viewport center.
        viewport = self.scroll.viewport()
        center_y = self.scroll.verticalScrollBar().value() + (viewport.height() / 2)
        best_page = None
        best_distance = None
        for page in self.pages:
            page_center_y = page.y() + (page.height() / 2)
            distance = abs(page_center_y - center_y)
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_page = page

        if best_page is not None:
            self.set_active_page(best_page)
        return best_page

    def mark_dirty(self):
        self.is_dirty = True
        self.update_ui_state()

    def update_ui_state(self):
        has_pages = bool(self.pages)
        active_name = ""
        if self.active_page is not None and self.active_page in self.pages:
            idx = self.pages.index(self.active_page) + 1
            active_name = (
                f"Trang {idx}/{len(self.pages)}: "
                f"{os.path.basename(self.active_page.img_path)}"
            )
        self.active_page_label.setText(f"Trang active: {active_name or 'chưa chọn'}")
        self.btn_save.setText("Lưu JSON*" if self.is_dirty else "Lưu JSON")
        for btn in [
            self.btn_mirror,
            self.btn_replace_text,
            self.btn_replace_font,
            self.btn_shift_all_back,
            self.btn_shift_all_fwd,
            self.btn_shift_here_back,
            self.btn_shift_here_fwd,
        ]:
            btn.setEnabled(has_pages)

    def update_all_pages(self):
        for page in self.pages:
            page.setFixedSize(
                int(page.base_pixmap.width() * self.zoom_factor),
                int(page.base_pixmap.height() * self.zoom_factor),
            )
            page.update()

    def _apply_zoom(self, factor: float, anchor_in_viewport=None):
        old_zoom = float(self.zoom_factor)
        new_zoom = max(0.2, min(4.0, old_zoom * float(factor)))
        if abs(new_zoom - old_zoom) < 1e-9:
            return

        viewport = self.scroll.viewport()
        if anchor_in_viewport is None:
            anchor = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
        else:
            anchor = QPointF(float(anchor_in_viewport.x()), float(anchor_in_viewport.y()))

        hbar = self.scroll.horizontalScrollBar()
        vbar = self.scroll.verticalScrollBar()
        content_x = hbar.value() + anchor.x()
        content_y = vbar.value() + anchor.y()

        ratio = new_zoom / old_zoom
        self.zoom_factor = new_zoom
        self.update_all_pages()

        hbar.setValue(int(round(content_x * ratio - anchor.x())))
        vbar.setValue(int(round(content_y * ratio - anchor.y())))

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = event.angleDelta().y()
                factor = 1.1 if delta > 0 else (1 / 1.1)
                self._apply_zoom(factor, event.position())
                event.accept()
                return True
        return super().eventFilter(watched, event)

    # ── directory / JSON loading ──────────────────────────────────────────────

    def _default_combined_json_path(self, directory: str) -> str:
        folder_name = os.path.basename(os.path.normpath(directory)) or "project"
        return os.path.join(directory, f"{folder_name}.json")

    def _clear_pages(self):
        while self.webtoon_layout.count():
            item = self.webtoon_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
        self.pages = []
        self.active_page = None
        self.current_directory = None
        self.current_combined_json_path = None
        self.is_dirty = False

    def _find_preferred_combined_json(self, directory: str):
        candidate = self._default_combined_json_path(directory)
        if os.path.exists(candidate) and is_combined_project(candidate):
            return candidate
        return None

    def _load_combined_pages_into_current_view(self, combined_json_path: str):
        if not is_combined_project(combined_json_path):
            raise ValueError("File JSON không phải project tổng hợp hợp lệ")
        image_paths = [page.img_path for page in self.pages]
        result = load_combined_project(combined_json_path, image_paths)
        for page in self.pages:
            page.set_blocks_direct(result.get(page.img_path, []))
            page.invalidate_cache()

    def _open_directory_core(self, directory: str, combined_json_path=None):
        self._clear_pages()
        self.current_directory = directory

        files = sorted(
            f for f in os.listdir(directory)
            if f.lower().endswith((".jpg", ".png", ".jpeg", ".webp"))
        )
        if not files:
            QMessageBox.information(
                self, "Mở thư mục", "Không tìm thấy ảnh nào trong thư mục đã chọn."
            )
            return

        use_combined = combined_json_path is not None
        for file_name in files:
            img_path = os.path.join(directory, file_name)
            json_path = os.path.splitext(img_path)[0] + ".json"
            page = MangaPage(img_path, json_path, self, auto_load_json=not use_combined)
            self.pages.append(page)
            self.webtoon_layout.addWidget(page, alignment=Qt.AlignmentFlag.AlignHCenter)

        if use_combined:
            try:
                self._load_combined_pages_into_current_view(combined_json_path)
            except Exception as exc:
                QMessageBox.critical(self, "Load JSON", str(exc))
                return
            self.current_combined_json_path = combined_json_path
            self.statusBar().showMessage(
                f"Đã mở {len(self.pages)} trang từ JSON: "
                f"{os.path.basename(combined_json_path)}",
                3000,
            )
        else:
            self.current_combined_json_path = self._default_combined_json_path(directory)
            self.statusBar().showMessage(f"Đã mở {len(self.pages)} trang", 2500)

        self.update_all_pages()
        self.update_ui_state()

    def open_directory(self):
        dir_path = QFileDialog.getExistingDirectory(self, "Chọn thư mục Manga")
        if not dir_path:
            return
        combined_json_path = self._find_preferred_combined_json(dir_path)
        self._open_directory_core(dir_path, combined_json_path=combined_json_path)

    # def load_combined_json(self):
    #     json_path, _ = QFileDialog.getOpenFileName(
    #         self, "Chọn file JSON tổng hợp", "", "JSON (*.json)"
    #     )
    #     if not json_path:
    #         return
    #     directory = os.path.dirname(json_path)
    #     try:
    #         self._open_directory_core(directory, combined_json_path=json_path)
    #     except Exception as exc:
    #         QMessageBox.critical(self, "Load JSON", str(exc))

    def load_combined_json(self):
        json_path, _ = QFileDialog.getOpenFileName(
            self, "Chọn file JSON để nạp Text", "", "JSON (*.json)"
        )
        if not json_path:
            return

        try:
            # If the viewer already has pages loaded, attempt to map JSON data into them
            if self.pages:
                self._load_combined_pages_into_current_view(json_path)
                self.current_combined_json_path = json_path
                self.is_dirty = False
                self.update_all_pages()
                self.update_ui_state()
                self.statusBar().showMessage(f"Đã cập nhật dữ liệu text từ: {os.path.basename(json_path)}", 3000)
                return

            # No pages open: try to open pages described by the JSON file.
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            pages = []
            if isinstance(data, dict) and data.get("type") == "combined_project":
                pages = data.get("pages", [])
            elif isinstance(data, dict) and "blocks" in data:
                # Single-page project stored as dict
                pages = [{
                    "filename": os.path.basename(os.path.splitext(json_path)[0]) + ".jpg",
                    "image_size": data.get("image_size", []),
                    "blocks": data.get("blocks", []),
                }]
            elif isinstance(data, list):
                # Plain array of blocks
                pages = [{
                    "filename": os.path.basename(os.path.splitext(json_path)[0]) + ".jpg",
                    "image_size": [],
                    "blocks": data,
                }]
            else:
                raise ValueError("Định dạng JSON không được nhận diện")

            json_dir = os.path.dirname(json_path)
            created = 0
            for page in pages:
                fname = page.get("filename") or ""
                # Try to find the image in same folder (support common extensions)
                candidates = [fname]
                if not os.path.isabs(fname):
                    candidates = [os.path.join(json_dir, fname)] + [os.path.join(json_dir, os.path.splitext(fname)[0] + ext) for ext in [".jpg", ".png", ".jpeg", ".webp"]]
                found = None
                for c in candidates:
                    if os.path.exists(c):
                        found = c
                        break
                if not found:
                    # Skip pages without matching image file
                    continue
                json_path_for_image = os.path.splitext(found)[0] + ".json"
                page_widget = MangaPage(found, json_path_for_image, self, auto_load_json=False)
                # Set blocks from page data
                page_widget.set_blocks(page.get("blocks", []), original_size=page.get("image_size"))
                self.pages.append(page_widget)
                self.webtoon_layout.addWidget(page_widget, alignment=Qt.AlignmentFlag.AlignHCenter)
                created += 1

            if created == 0:
                raise ValueError("Không tìm thấy ảnh tương ứng trong thư mục JSON")

            self.current_combined_json_path = json_path
            self.current_directory = json_dir
            self.update_all_pages()
            self.update_ui_state()
            self.statusBar().showMessage(f"Đã mở {created} trang từ JSON: {os.path.basename(json_path)}", 3000)

        except Exception as exc:
            QMessageBox.critical(self, "Lỗi nạp dữ liệu", f"Không thể nạp dữ liệu JSON: {str(exc)}")

    # ── display / edit mode ───────────────────────────────────────────────────

    def get_text_slot(self) -> int:
        return max(0, self.display_mode - 1)

    def get_block_display_text(self, block: TextBlock) -> str:
        if self.display_mode == 0:
            return ""
        if self.display_mode == 1:
            return block.text
        translations = block.translations
        idx = self.display_mode - 2
        if idx < len(translations) and translations[idx]:
            return translations[idx]
        for item in translations:
            if item:
                return item
        return block.text

    def set_display_mode(self, mode: int):
        self.display_mode = int(mode)
        self.update_all_pages()
        self.update_ui_state()

    def toggle_edit_mode(self):
        self.edit_mode = self.btn_edit_mode.isChecked()
        self.statusBar().showMessage(
            f"Edit Mode: {'BẬT' if self.edit_mode else 'TẮT'}", 2500
        )
        self.update_ui_state()
        self.update_all_pages()

    # ── block operations ──────────────────────────────────────────────────────

    def move_selected_block(self, dx: float, dy: float):
        if self.active_page:
            self.active_page.move_selected(dx, dy)

    def mirror_all_pages(self):
        for page in self.pages:
            page.mirror_blocks()
        self.statusBar().showMessage(f"Đã mirror {len(self.pages)} trang", 2000)

    def replace_text_globally(self):
        find_text, ok = QInputDialog.getText(self, "Tìm văn bản", "Tìm:")
        if not ok or not find_text:
            return
        replace_str, ok = QInputDialog.getText(self, "Thay thế", "Thay bằng:")
        if not ok:
            return
        changed = sum(page.replace_text(find_text, replace_str) for page in self.pages)
        self.statusBar().showMessage(f"Đã thay {changed} vị trí", 2500)

    def replace_font_globally(self):
        from PyQt6.QtGui import QFontDatabase
        
        used_fonts = sorted({b.font_family for page in self.pages for b in page.blocks})
        if not used_fonts:
            QMessageBox.information(self, "Thay thế font", "Chưa có font nào.")
            return
            
        # Lấy danh sách toàn bộ font hệ thống đang có trên máy
        all_system_fonts = QFontDatabase.families()
        
        dlg = ReplaceFontDialog(
            used_fonts=used_fonts, 
            available_fonts=all_system_fonts,  # Đã sửa: Truyền toàn bộ font máy tính vào đây
            parent=self
        )
        if dlg.exec():
            vals = dlg.values()
            old_font = vals["source_font"]
            new_font = vals["target_font"]
            scope_all = vals.get("all_pages", True)
            target_pages = self.pages if scope_all else (
                [self.active_page] if self.active_page else []
            )
            changed = sum(page.replace_font(old_font, new_font) for page in target_pages)
            if changed:
                self.statusBar().showMessage(f"Đã thay {changed} block", 2500)

    # ── page-shift operations ─────────────────────────────────────────────────

    def shift_pages(self, direction: str, scope: str):
        """Reassign blocks between adjacent pages.

        direction: 'forward'  → each page's blocks shift to page+1
                   'backward' → each page's blocks shift to page-1

        scope: 'all'                → affects all pages
               'from_here_forward' → active page and all pages after it
             'from_here_backward'→ active page and all pages after it

        In 'forward': affected[0] becomes empty; others receive the previous
        page's blocks.  In 'backward': affected[-1] becomes empty; others
        receive the next page's blocks.
        """
        if not self.pages:
            return

        n = len(self.pages)
        active_idx = None
        if self.active_page in self.pages:
            active_idx = self.pages.index(self.active_page)

        if scope in ("from_here_forward", "from_here_backward") and active_idx is None:
            auto_page = self._auto_pick_active_page()
            if auto_page in self.pages:
                active_idx = self.pages.index(auto_page)
                self.statusBar().showMessage(
                    f"Đã tự chọn trang active: {os.path.basename(auto_page.img_path)}",
                    2000,
                )
            else:
                self.statusBar().showMessage("Không thể tự xác định trang active.", 3000)
                return

        if scope == "all":
            affected = list(range(n))
        elif scope == "from_here_forward":
            affected = list(range(active_idx, n))
        elif scope == "from_here_backward":
            affected = list(range(active_idx, n))
        else:
            return

        if len(affected) < 2:
            self.statusBar().showMessage("Cần ít nhất 2 trang để dịch chuyển.", 2500)
            return

        # Snapshot the current block lists before modifying anything
        snap = {i: list(self.pages[i].blocks) for i in range(n)}

        if direction == "forward":
            # affected[0] becomes empty; affected[k] gets snap[affected[k-1]]
            self.pages[affected[0]].set_blocks_direct([])
            for k in range(1, len(affected)):
                self.pages[affected[k]].set_blocks_direct(snap[affected[k - 1]])

        elif direction == "backward":
            # affected[-1] becomes empty; affected[k] gets snap[affected[k+1]]
            for k in range(len(affected) - 1):
                self.pages[affected[k]].set_blocks_direct(snap[affected[k + 1]])
            self.pages[affected[-1]].set_blocks_direct([])

        self.mark_dirty()
        direction_str = "về sau" if direction == "forward" else "về trước"
        self.statusBar().showMessage(
            f"Đã dịch chuyển khối {direction_str} trên {len(affected)} trang", 2500
        )

    # ── save ──────────────────────────────────────────────────────────────────

    def save_all_pages(self):
        if not self.pages:
            return
        path = self.current_combined_json_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "Lưu JSON tổng hợp", "", "JSON (*.json)"
            )
            if not path:
                return
        combined = {
            "type": "combined_project",
            "pages": [p.to_combined_page_payload() for p in self.pages],
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(combined, f, ensure_ascii=False, indent=2)
            self.current_combined_json_path = path
            self.is_dirty = False
            self.update_ui_state()
            self.statusBar().showMessage(
                f"Đã lưu {len(self.pages)} trang → {os.path.basename(path)}", 3000
            )
        except Exception as exc:
            QMessageBox.critical(self, "Lưu JSON", str(exc))

    # ── wheel / keyboard ──────────────────────────────────────────────────────

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            factor = 1.1 if delta > 0 else 1 / 1.1
            self._apply_zoom(factor)
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if modifiers & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_S:
            self.save_all_pages()
            return
        if self.edit_mode and self.active_page:
            step = 1 if modifiers & Qt.KeyboardModifier.ShiftModifier else 5
            if key == Qt.Key.Key_Left:
                self.move_selected_block(-step, 0)
                return
            if key == Qt.Key.Key_Right:
                self.move_selected_block(step, 0)
                return
            if key == Qt.Key.Key_Up:
                self.move_selected_block(0, -step)
                return
            if key == Qt.Key.Key_Down:
                self.move_selected_block(0, step)
                return
        super().keyPressEvent(event)


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MangaWebtoonViewer()
    window.show()
    sys.exit(app.exec())

