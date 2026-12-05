from PyQt6.QtWidgets import QLabel, QRubberBand, QMenu, QScrollArea
from PyQt6.QtCore import Qt, QPoint, QRect, QSize, QPointF, QRectF, QSizeF, pyqtSignal
from PyQt6.QtGui import QPainter, QPen, QBrush, QColor, QCursor, QPixmap, QTransform
import math
from . import text_layout

# Resize handle ids: corners 0 TL, 1 TR, 2 BR, 3 BL, then edge midpoints 4 top, 5 right, 6 bottom, 7 left.
_HANDLE_SIDES = {0: (-1, -1), 1: (1, -1), 2: (1, 1), 3: (-1, 1), 4: (0, -1), 5: (1, 0), 6: (0, 1), 7: (-1, 0)}


def resize_handle_points(rect):
    l, t, r, b = rect.left(), rect.top(), rect.right(), rect.bottom()
    cx, cy = (l + r) / 2.0, (t + b) / 2.0
    return [(l, t), (r, t), (r, b), (l, b), (cx, t), (r, cy), (cx, b), (l, cy)]


def resize_handle_cursor(handle):
    if handle in (0, 2):
        return Qt.CursorShape.SizeFDiagCursor
    if handle in (1, 3):
        return Qt.CursorShape.SizeBDiagCursor
    return Qt.CursorShape.SizeVerCursor if handle in (4, 6) else Qt.CursorShape.SizeHorCursor


def resized_rect(old, handle, pos, keep_ratio=False, from_center=False, min_size=10.0):
    """Rect after dragging `handle` to `pos`; keep_ratio keeps the aspect, from_center grows around the center."""
    sx, sy = _HANDLE_SIDES[handle]
    ow, oh = max(old.width(), 1e-6), max(old.height(), 1e-6)
    cx, cy = old.center().x(), old.center().y()
    k = 2.0 if from_center else 1.0
    fx = cx if from_center else (old.right() if sx < 0 else old.left())
    fy = cy if from_center else (old.bottom() if sy < 0 else old.top())
    w = abs(pos.x() - fx) * k if sx else ow
    h = abs(pos.y() - fy) * k if sy else oh
    if keep_ratio:
        scale = max(w / ow, h / oh) if sx and sy else (w / ow if sx else h / oh)
        scale = max(scale, min_size / ow, min_size / oh)
        w, h = ow * scale, oh * scale
    else:
        w, h = max(min_size, w), max(min_size, h)
    if from_center or not sx:
        left = cx - w / 2.0
    else:
        left = fx if pos.x() >= fx else fx - w
    if from_center or not sy:
        top = cy - h / 2.0
    else:
        top = fy if pos.y() >= fy else fy - h
    return QRectF(left, top, w, h)


class MangaScrollArea(QScrollArea):
    page_requested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._edge_direction = 0
        self.verticalScrollBar().valueChanged.connect(self.reset_page_scroll)

    def reset_page_scroll(self, *args):
        self._edge_direction = 0

    def wheelEvent(self, event):
        delta = event.pixelDelta().y() or event.angleDelta().y()
        if not delta or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            self.reset_page_scroll()
            super().wheelEvent(event)
            return
        direction = 1 if delta < 0 else -1
        bar = self.verticalScrollBar()
        limit = bar.maximum() if direction > 0 else bar.minimum()
        if bar.value() == limit and self._edge_direction == direction:
            self.reset_page_scroll()
            event.accept()
            self.page_requested.emit(direction)
            return
        super().wheelEvent(event)
        self._edge_direction = direction if bar.value() == limit else 0
        event.accept()


class MangaCanvas(QLabel):
    MOVE_THRESHOLD = 4  # screen pixels of drag before a press on a box starts moving it
    def __init__(self, parent):
        super().__init__(parent)
        self.app = parent
        self.setMouseTracking(True)
        self.rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self.origin = None
        self.active_block = None
        self.op_mode = None
        self.last_mouse_pos = QPointF()
        self.rotate_cursor = self.create_rotate_cursor()
        self._mask_rect_erase = False
        self._perspective_drag_block = None
        self._perspective_drag_corner = -1
        self._perspective_drag_start = None
        self._move_origin = QPoint()
        self._move_started = True  # a press arms a move that only starts after a few pixels of drag
        self._pen_dragging = False
        self._manual_lasso_active = False
        self._manual_lasso_points = []
        self._resize_corner = 2  # Default: Bottom-Right
        self._mask_op_block = None
        self._mask_op_mode = None
        self._mask_op_corner = -1
        self._mask_op_bounds = None
        self._mask_op_last = QPointF()
        self._brush_cursors = {}
        self._copy_pending = False  # Ctrl is down on a selection: a drag duplicates it, a click toggles _copy_toggle
        self._copy_press = QPoint()
        self._copy_toggle = None
        self._copy_toggle_is_mask = False
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)

    def update_brush_cursor(self):
        """In brush mode the cursor is a ring as big as the brush is on screen."""
        app = self.app
        if not (app.mask_edit_mode and app.mask_tool_mode == "brush"):
            return
        diameter = int(round(min(250.0, max(6.0, app.mask_brush_size * app.zoom_factor))))
        key = (diameter, bool(app.mask_brush_erase))
        cursor = self._brush_cursors.get(key)
        if cursor is None:
            side = diameter + 4
            pixmap = QPixmap(side, side)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            ring = QRectF(2.0, 2.0, diameter, diameter)
            painter.setPen(QPen(QColor(255, 255, 255, 230), 3))
            painter.drawEllipse(ring)
            inner = QPen(QColor(230, 126, 34) if key[1] else QColor(0, 0, 0), 1)
            if key[1]:
                inner.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(inner)
            painter.drawEllipse(ring)
            painter.drawPoint(QPointF(side / 2.0, side / 2.0))
            painter.end()
            cursor = QCursor(pixmap, side // 2, side // 2)
            if len(self._brush_cursors) > 64:
                self._brush_cursors.clear()
            self._brush_cursors[key] = cursor
        self.setCursor(cursor)

    def _to_image_pos(self, pos):
        return QPointF(
            pos.x() / self.app.zoom_factor - self.app.canvas_preview_offset.x(),
            pos.y() / self.app.zoom_factor - self.app.canvas_preview_offset.y(),
        )

    def _rubber_band_to_image_rect(self, rect):
        return QRectF(
            rect.x() / self.app.zoom_factor - self.app.canvas_preview_offset.x(),
            rect.y() / self.app.zoom_factor - self.app.canvas_preview_offset.y(),
            rect.width() / self.app.zoom_factor,
            rect.height() / self.app.zoom_factor,
        )

    def create_rotate_cursor(self):
        pix = QPixmap(32, 32)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self.font())
        painter.setPen(Qt.GlobalColor.white)
        painter.drawText(pix.rect().translated(1, 1), Qt.AlignmentFlag.AlignCenter, "↻")
        painter.setPen(Qt.GlobalColor.black)
        painter.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "↻")
        painter.end()
        return QCursor(pix, 16, 16)

    def get_transform(self, block):
        return text_layout.block_transform(block)

    def _inline_mouse(self, kind, event):
        """Give the mouse to the inline editor when it is open; True when it used the event."""
        editor = getattr(self.app, "_inline_editor", None)
        if editor is None or editor.is_closed():
            return False
        return editor.handle_mouse(kind, self._to_image_pos(event.position()), event)

    def show_context_menu(self, pos):
        if not self.app.boxes_interactive():
            return
        real_pos = self._to_image_pos(pos)
        target_block = None
        for block in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(block).inverted()
            if ok and block.rect.contains(inv.map(real_pos)):
                target_block = block
                break
        if target_block is None:
            return
        menu = QMenu(self)
        edit_inline = menu.addAction("Chỉnh sửa văn bản (Inline)")
        edit_dialog = menu.addAction("Thiết lập Textbox (Dialog)...")
        menu.addSeparator()
        
        # Text Render Mode submenu
        render_mode_menu = menu.addMenu("Hiển thị Text")
        mode_always = render_mode_menu.addAction("Luôn hiển thị (nằm trên mask)")
        mode_outside = render_mode_menu.addAction("Chỉ ngoài mask (che phần trong)")
        mode_inside = render_mode_menu.addAction("Chỉ trong mask (che phần ngoài)")
        
        # Mark current mode with checkmark
        current_mode = getattr(target_block, "text_render_mode", 0)
        if current_mode == 0:
            mode_always.setCheckable(True)
            mode_always.setChecked(True)
        elif current_mode == 1:
            mode_outside.setCheckable(True)
            mode_outside.setChecked(True)
        else:
            mode_inside.setCheckable(True)
            mode_inside.setChecked(True)
        
        menu.addSeparator()
        bring_front = menu.addAction("Đẩy lên trên cùng (Bring to Front)")
        send_back = menu.addAction("Đẩy xuống dưới cùng (Send to Back)")
        action = menu.exec(self.mapToGlobal(pos))
        if action == edit_inline:
            self.app.open_inline_editor(target_block)
        elif action == edit_dialog:
            self.app.open_edit_dialog(target_block)
        elif action == mode_always:
            self.app.save_undo()
            target_block.text_render_mode = 0
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            self.app.show_toast("Chế độ: Luôn hiển thị (nằm trên mask)", "#3498db")
            self.app.update_display()
        elif action == mode_outside:
            self.app.save_undo()
            target_block.text_render_mode = 1
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            self.app.show_toast("Chế độ: Chỉ ngoài mask (che phần trong)", "#3498db")
            self.app.update_display()
        elif action == mode_inside:
            self.app.save_undo()
            target_block.text_render_mode = 2
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            self.app.show_toast("Chế độ: Chỉ trong mask (che phần ngoài)", "#3498db")
            self.app.update_display()
        elif action == bring_front:
            self.app.save_undo()
            self.app.ocr_blocks.remove(target_block)
            self.app.ocr_blocks.append(target_block)
            self.app.update_display()
        elif action == send_back:
            self.app.save_undo()
            self.app.ocr_blocks.remove(target_block)
            self.app.ocr_blocks.insert(0, target_block)
            self.app.update_display()

    def _arm_copy(self, event, toggle_block, is_mask):
        """Ctrl+press on a selection: dragging past a few pixels copies it; releasing first just toggles `toggle_block`."""
        self._copy_pending = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        self._copy_press = event.pos()
        self._copy_toggle = toggle_block if self._copy_pending else None
        self._copy_toggle_is_mask = is_mask

    def _begin_copy_drag(self):
        """The drag started: duplicate the selection and let the rest of the drag carry the copies."""
        self._copy_pending = False
        self._copy_toggle = None
        by_source = self.app.duplicate_selection()
        if not by_source:
            return
        clones = list({id(c): c for c in by_source.values()}.values())
        if getattr(self, "_group_op_mode", None) == "GROUP_MOVE":
            self._group_op_snapshots = [(b, b.to_dict()) for b in clones]
        if self.active_block is not None:
            self.active_block = by_source.get(id(self.active_block), clones[0])
        if self._mask_op_block is not None:
            self._mask_op_block = by_source.get(id(self._mask_op_block), clones[0])

    def _finish_ctrl_click(self):
        """Ctrl+click without a drag: take the block out of the selection, as Ctrl+click always did."""
        block = self._copy_toggle
        self._copy_pending = False
        self._copy_toggle = None
        if block is None:
            return
        if self._copy_toggle_is_mask:
            self.app.selected_mask_blocks = [b for b in self.app.selected_mask_blocks if b is not block]
        else:
            block.selected = False
        self.app.on_canvas_selection_changed(switch_to_edit=False)

    def mousePressEvent(self, event):
        self._copy_pending = False
        if not self.app.pixmap:
            return
        if self._inline_mouse("press", event):
            return
        if self.app.perspective_warp_mode and not self.app.mask_edit_mode:
            pos = self._to_image_pos(event.position())
            handle_radius = max(6.0, 10.0 / max(0.2, float(self.app.zoom_factor)))
            block, corner_idx = self.app.hit_test_perspective_handle(pos, radius=handle_radius)
            if event.button() == Qt.MouseButton.LeftButton and block is not None:
                self._perspective_drag_block = block
                self._perspective_drag_corner = corner_idx
                self._perspective_drag_start = (
                    pos, [list(c) for c in getattr(block, "perspective_corners", [])],
                )
                self.app.save_undo()
                return
        # Mask edit mode: paint/erase or move/resize mask regions
        if self.app.mask_edit_mode:
            if self.app.mask_tool_mode in ("move", "resize"):
                pos = self._to_image_pos(event.position())
                if event.button() == Qt.MouseButton.LeftButton:
                    block, corner = self.app.hit_test_mask_region(pos)
                    ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                    removable = None
                    if ctrl:
                        if block is not None:
                            curr_selected = list(self.app.selected_mask_blocks)
                            if block in curr_selected:
                                removable = block  # stays selected until release: a Ctrl+drag copies the selection
                            else:
                                curr_selected.append(block)
                            self.app.selected_mask_blocks = curr_selected
                    else:
                        if block is not None:
                            if block not in self.app.selected_mask_blocks:
                                self.app.selected_mask_blocks = [block]
                        else:
                            self.app.selected_mask_blocks = []
                    self.app.update_display()
                    if block is not None and block in self.app.selected_mask_blocks:
                        if self.app.mask_tool_mode == "resize" and corner >= 0 and len(self.app.selected_mask_blocks) == 1:
                            self._mask_op_mode = "resize"
                            self._mask_op_corner = corner
                        elif self.app.mask_tool_mode == "move" or corner < 0:
                            self._mask_op_mode = "move"
                            self._mask_op_corner = -1
                        else:
                            return
                        self._mask_op_block = block
                        self._mask_op_bounds = self.app._mask_region_bounds(block)
                        self._mask_op_last = pos
                        self.app.save_undo()
                        if self._mask_op_mode == "move":
                            self._arm_copy(event, removable, True)
                return
            if self.app.mask_tool_mode == "pen":
                pos = self._to_image_pos(event.position())
                if event.button() == Qt.MouseButton.LeftButton:
                    if self.app.pen_close_hit(pos):
                        self.app.pen_commit()
                    else:
                        self.app.pen_add_node(pos)
                        self._pen_dragging = True
                        self.app.update_display()
                elif event.button() == Qt.MouseButton.RightButton:
                    self.app.pen_remove_last_node()
                return
            if self.app.mask_tool_mode == "rect":
                if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                    self.origin = event.pos()
                    self.rubber_band.setGeometry(QRect(self.origin, QSize()))
                    self.rubber_band.show()
                    self._mask_rect_erase = self.app.mask_brush_erase or event.button() == Qt.MouseButton.RightButton
                return
            pos = self._to_image_pos(event.position())
            erase = self.app.mask_brush_erase or event.button() == Qt.MouseButton.RightButton
            if self.app.mask_tool_mode == "fill":
                if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                    self.app.fill_mask_at(pos.x(), pos.y(), erase=erase)
                return
            self.app.save_mask_undo()
            self.app._mask_painting = True
            self.app.paint_mask(pos.x(), pos.y(), erase=erase)
            self._mask_paint_last = (pos.x(), pos.y())
            return
        if self.app.manual_btn.isChecked():
            if event.button() == Qt.MouseButton.LeftButton:
                if getattr(self.app, "manual_tool_mode", "rect") == "lasso":
                    self._manual_lasso_active = True
                    self._manual_lasso_points = [self._to_image_pos(event.position())]
                    self.rubber_band.hide()
                    self.update()
                else:
                    self.origin = event.pos()
                    self.rubber_band.setGeometry(QRect(self.origin, QSize()))
                    self.rubber_band.show()
            else:
                for item in self.app.ocr_blocks:
                    item.selected = False
                self.app.on_canvas_selection_changed(switch_to_edit=False)
            return
        if not self.app.boxes_interactive():
            return
        pos = self._to_image_pos(event.position())
        self.last_mouse_pos = pos
        self.active_block = None
        self.op_mode = None

        # Multi-selection group bounding box: handles first, then body drag.
        selected_blocks = self.app.get_selected_blocks()
        if len(selected_blocks) >= 2:
            group_rect = self.app.get_group_bounding_rect()
            if group_rect is not None:
                handles = self.app.get_group_handles(group_rect)
                for h_idx, h_rect in enumerate(handles):
                    if h_rect.contains(pos):
                        if event.button() == Qt.MouseButton.LeftButton:
                            self.app.save_undo()
                            self._group_op_mode = "GROUP_RESIZE"
                            self._group_op_handle = h_idx
                            self._group_op_rect_start = QRectF(group_rect)
                            self._group_op_snapshots = [(b, b.to_dict()) for b in selected_blocks]
                        return
                if group_rect.contains(pos):
                    if event.button() == Qt.MouseButton.LeftButton:
                        self.app.save_undo()
                        self._group_op_mode = "GROUP_MOVE"
                        self.last_mouse_pos = pos
                        self._move_origin, self._move_started = event.pos(), False
                        self._group_op_snapshots = [(b, b.to_dict()) for b in selected_blocks]
                        self._arm_copy(event, None, False)
                    return

        hit = False
        h_size = 16.0
        half = h_size / 2.0
        stem_len = 18.0
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        select_only = False  # the first click on a box only selects it; dragging moves it from the next press
        for block in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(block).inverted()
            if not ok:
                continue
            local_pos = inv.map(pos)
            if block.selected:
                l, t, r, b = block.rect.left(), block.rect.top(), block.rect.right(), block.rect.bottom()
                cx = block.rect.center().x()

                rotate_rect = QRectF(cx - half, t - stem_len - half, h_size, h_size)
                if rotate_rect.contains(local_pos):
                    self.active_block = block
                    self.op_mode = "ROTATE"
                    hit = True
                    break

                resize_corners = list(enumerate(
                    QRectF(px - half, py - half, h_size, h_size) for px, py in resize_handle_points(block.rect)
                ))
                corner_hit = False
                for c_idx, c_rect in resize_corners:
                    if c_rect.contains(local_pos):
                        self.active_block = block
                        self.op_mode = "RESIZE"
                        self._resize_corner = c_idx
                        hit = True
                        corner_hit = True
                        break
                if corner_hit:
                    break
            if block.rect.contains(local_pos):
                self.active_block = block
                self.op_mode = "MOVE"
                hit = True
                if ctrl:
                    was_selected = block.selected
                    block.selected = True
                    if event.button() == Qt.MouseButton.LeftButton:
                        self._arm_copy(event, block if was_selected else None, False)
                else:
                    if not block.selected:
                        for item in self.app.ocr_blocks:
                            item.selected = False
                        block.selected = True
                        select_only = True
                break
        if hit:
            if event.button() == Qt.MouseButton.LeftButton and select_only:
                self.active_block = None
                self.op_mode = None
            elif event.button() == Qt.MouseButton.LeftButton:
                self.app.save_undo()
                self._move_origin, self._move_started = event.pos(), False
            else:
                # Right/middle click should select but not start move/resize operations.
                self.active_block = None
                self.op_mode = None
            self.app.on_canvas_selection_changed(switch_to_edit=True)
        else:
            if not ctrl:
                for item in self.app.ocr_blocks:
                    item.selected = False
            if event.button() == Qt.MouseButton.LeftButton:
                self.origin = event.pos()
                self.rubber_band.setGeometry(QRect(self.origin, QSize()))
                self.rubber_band.show()
            self.app.on_canvas_selection_changed(switch_to_edit=False)

    def mouseMoveEvent(self, event):
        self.update_brush_cursor()
        if self._inline_mouse("move", event):
            return
        curr_pos = self._to_image_pos(event.position())
        if self._copy_pending and event.buttons() & Qt.MouseButton.LeftButton \
                and (event.pos() - self._copy_press).manhattanLength() >= 4:
            self._begin_copy_drag()
        if self._perspective_drag_block is not None and self._perspective_drag_corner >= 0:
            start_pos, start_corners = self._perspective_drag_start
            modifiers = event.modifiers()
            self.app._drag_block_perspective_handle(
                self._perspective_drag_block, self._perspective_drag_corner, start_corners, start_pos, curr_pos,
                shift=bool(modifiers & Qt.KeyboardModifier.ShiftModifier),
                ctrl=bool(modifiers & Qt.KeyboardModifier.ControlModifier),
            )
            self.app.update_display()
            return
        if getattr(self, "_group_op_mode", None) is not None:
            if self._group_op_mode == "GROUP_MOVE":
                if not self._move_started:
                    if (event.pos() - self._move_origin).manhattanLength() < self.MOVE_THRESHOLD:
                        return
                    self._move_started = True
                diff = curr_pos - self.last_mouse_pos
                for block, _ in self._group_op_snapshots:
                    self.app._apply_group_translate(block, diff.x(), diff.y())
                self.app._sync_masks_from([block for block, _ in self._group_op_snapshots])
                self.last_mouse_pos = curr_pos
                self.app.update_display()
                return
            elif self._group_op_mode == "GROUP_RESIZE":
                x1, y1 = self._group_op_rect_start.left(), self._group_op_rect_start.top()
                x2, y2 = self._group_op_rect_start.right(), self._group_op_rect_start.bottom()
                h = self._group_op_handle
                if h in (0, 6, 7):
                    x1 = curr_pos.x()
                if h in (2, 3, 4):
                    x2 = curr_pos.x()
                if h in (0, 1, 2):
                    y1 = curr_pos.y()
                if h in (4, 5, 6):
                    y2 = curr_pos.y()
                new_w = abs(x2 - x1)
                new_h = abs(y2 - y1)
                if new_w >= 10 and new_h >= 10:
                    new_group_rect = QRectF(min(x1, x2), min(y1, y2), new_w, new_h)
                    self.app._scale_selected_group(self._group_op_rect_start, new_group_rect, self._group_op_snapshots)
                    self.app._sync_masks_from([block for block, _ in self._group_op_snapshots])
                    self.app.update_display()
                return
        # Mask region move/resize dragging
        if getattr(self, "_mask_op_block", None) is not None and getattr(self, "_mask_op_mode", None):
            block = self._mask_op_block
            if self._mask_op_mode == "move":
                diff = curr_pos - self._mask_op_last
                if diff.x() or diff.y():
                    targets = self.app.selected_mask_blocks if block in self.app.selected_mask_blocks else [block]
                    for target_block in targets:
                        self.app._translate_block_mask(target_block, diff.x(), diff.y())
                    self.app._sync_masks_from(targets)
                    if self.app.mask_bitmap is not None:
                        self.app._build_mask_bitmap()
            else:
                bounds = self.app._mask_region_bounds(block)
                if bounds is not None:
                    x1, y1, x2, y2 = bounds.left(), bounds.top(), bounds.right(), bounds.bottom()
                    corner = self._mask_op_corner
                    if corner == 0:
                        x1, y1 = curr_pos.x(), curr_pos.y()
                    elif corner == 1:
                        x2, y1 = curr_pos.x(), curr_pos.y()
                    elif corner == 2:
                        x2, y2 = curr_pos.x(), curr_pos.y()
                    else:
                        x1, y2 = curr_pos.x(), curr_pos.y()
                    if abs(x2 - x1) >= 4 and abs(y2 - y1) >= 4:
                        new_bounds = QRectF(
                            min(x1, x2), min(y1, y2),
                            abs(x2 - x1), abs(y2 - y1),
                        )
                        self.app._scale_block_mask(block, bounds, new_bounds)
                        self.app._sync_masks_from([block])
                        if self.app.mask_bitmap is not None:
                            self.app._build_mask_bitmap()
            self._mask_op_last = curr_pos
            self.app.update_display()
            return
        if self.app.mask_edit_mode and self.app.mask_tool_mode == "rect" and self.rubber_band.isVisible():
            self.rubber_band.setGeometry(QRect(self.origin, event.pos()).normalized())
            return
        # Mask edit mode: continuous painting
        if self.app.mask_edit_mode and self.app.mask_tool_mode == "pen":
            if self._pen_dragging:
                self.app.pen_set_last_handle(curr_pos)
            self.app._pen_hover = curr_pos
            if self.app._pen_nodes:
                self.app.update_display()
            return
        if self.app.mask_edit_mode and self.app._mask_painting:
            erase = self.app.mask_brush_erase or (event.buttons() & Qt.MouseButton.RightButton)
            self.app.paint_mask(
                curr_pos.x(), curr_pos.y(), erase=bool(erase), from_pos=getattr(self, "_mask_paint_last", None),
            )
            self._mask_paint_last = (curr_pos.x(), curr_pos.y())
            return
        if self.app.manual_btn.isChecked() and self._manual_lasso_active:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._manual_lasso_points.append(curr_pos)
                self.update()
            return
        if self.active_block is not None:
            block = self.active_block
            if self.op_mode == "MOVE":
                if not self._move_started:
                    if (event.pos() - self._move_origin).manhattanLength() < self.MOVE_THRESHOLD:
                        return
                    self._move_started = True
                diff = curr_pos - self.last_mouse_pos
                selected = self.app.get_selected_blocks()
                targets = selected if block in selected and len(selected) > 1 else [block]
                for b in targets:
                    self.app._apply_group_translate(b, diff.x(), diff.y())
                self.app._sync_masks_from(targets)
            elif self.op_mode == "RESIZE":
                inv, _ = self.get_transform(block).inverted()
                local_pos = inv.map(curr_pos)
                old_rect = QRectF(block.rect)
                mods = event.modifiers()
                new_rect = resized_rect(
                    old_rect, getattr(self, "_resize_corner", 2), local_pos,
                    keep_ratio=bool(mods & Qt.KeyboardModifier.ShiftModifier),
                    from_center=bool(mods & Qt.KeyboardModifier.ControlModifier),
                )

                if self.app.move_scope_mode in ("both", "mask"):
                    self.app._scale_block_mask_region(block, old_rect, new_rect)
                    self.app._sync_masks_from([block])
                if self.app.move_scope_mode in ("both", "textbox"):
                    block.rect = new_rect
            elif self.op_mode == "ROTATE":
                delta = curr_pos - block.rect.center()
                angle_deg = math.degrees(math.atan2(delta.y(), delta.x())) + 90.0
                block.angle = (angle_deg + 180.0) % 360.0 - 180.0
            self.last_mouse_pos = curr_pos
            self.app.update_display()
        elif self.rubber_band.isVisible():
            self.rubber_band.setGeometry(QRect(self.origin, event.pos()).normalized())
        else:
            if self.app.mask_edit_mode:
                return  # the cursor of the mask tool is set when the tool changes
            if self.app.perspective_warp_mode:
                handle_radius = max(6.0, 10.0 / max(0.2, float(self.app.zoom_factor)))
                block, _ = self.app.hit_test_perspective_handle(curr_pos, radius=handle_radius)
                if block is not None:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    return
            h_size = 16.0
            half = h_size / 2.0
            stem_len = 18.0
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if not self.app.boxes_interactive():
                return

            selected_blocks = self.app.get_selected_blocks()
            if len(selected_blocks) >= 2:
                group_rect = self.app.get_group_bounding_rect()
                if group_rect is not None:
                    handles = self.app.get_group_handles(group_rect)
                    for h_idx, h_rect in enumerate(handles):
                        if h_rect.contains(curr_pos):
                            if h_idx in (0, 4):
                                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                            elif h_idx in (2, 6):
                                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
                            elif h_idx in (1, 5):
                                self.setCursor(Qt.CursorShape.SizeVerCursor)
                            else:
                                self.setCursor(Qt.CursorShape.SizeHorCursor)
                            return
                    if group_rect.contains(curr_pos):
                        self.setCursor(Qt.CursorShape.SizeAllCursor)
                        return

            for block in reversed(self.app.ocr_blocks):
                inv, ok = self.get_transform(block).inverted()
                if not ok:
                    continue
                local_pos = inv.map(curr_pos)
                if block.selected and len(selected_blocks) <= 1:
                    l, t, r, b = block.rect.left(), block.rect.top(), block.rect.right(), block.rect.bottom()
                    cx = block.rect.center().x()

                    rotate_rect = QRectF(cx - half, t - stem_len - half, h_size, h_size)
                    if rotate_rect.contains(local_pos):
                        self.setCursor(self.rotate_cursor)
                        return

                    resize_corners = list(enumerate(
                        QRectF(px - half, py - half, h_size, h_size) for px, py in resize_handle_points(block.rect)
                    ))
                    for c_idx, c_rect in resize_corners:
                        if c_rect.contains(local_pos):
                            self.setCursor(resize_handle_cursor(c_idx))
                            return

                    if block.rect.contains(local_pos):
                        self.setCursor(Qt.CursorShape.SizeAllCursor)
                        return

    def mouseReleaseEvent(self, event):
        if self._inline_mouse("release", event):
            return
        if self._copy_pending:
            self._finish_ctrl_click()
        if getattr(self, "_group_op_mode", None) is not None:
            self._group_op_mode = None
            self._group_op_snapshots = None
            self.app.on_canvas_selection_changed(switch_to_edit=True)
            return
        if self._perspective_drag_block is not None:
            self._perspective_drag_block = None
            self._perspective_drag_corner = -1
            self.app.on_canvas_selection_changed(switch_to_edit=True)
            self.app.set_perspective_warp_mode(False, auto=True)  # applied: the button only lights up again when a box with perspective is picked
            return
        # Mask edit mode: stop painting, move, or resize
        if self.app.mask_edit_mode:
            if self.app.mask_tool_mode == "pen":
                self._pen_dragging = False
                return
            if self.app.mask_tool_mode == "rect" and self.rubber_band.isVisible():
                self.rubber_band.hide()
                rect = self.rubber_band.geometry()
                if rect.width() > 1 and rect.height() > 1:
                    selection = self._rubber_band_to_image_rect(rect)
                    self.app.save_mask_undo()
                    self.app.paint_mask_rect(
                        selection.left(),
                        selection.top(),
                        selection.right(),
                        selection.bottom(),
                        erase=self._mask_rect_erase,
                    )
            if self.app._mask_painting:
                self.app.update_display()
            self.app._mask_painting = False
            self._mask_paint_last = None
            if getattr(self, "_mask_op_block", None) is not None:
                self._mask_op_block = None
                self._mask_op_mode = None
                self._mask_op_corner = -1
                self._mask_op_bounds = None
                self.app.on_canvas_selection_changed(switch_to_edit=True)
            return
        if self.app.manual_btn.isChecked() and self._manual_lasso_active:
            self._manual_lasso_active = False
            if len(self._manual_lasso_points) >= 3:
                xs = [p.x() for p in self._manual_lasso_points]
                ys = [p.y() for p in self._manual_lasso_points]
                rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                if rect.width() > 2 and rect.height() > 2:
                    polygon = [[p.x(), p.y()] for p in self._manual_lasso_points]
                    self.app.process_manual_region(rect, polygon=polygon)
            self._manual_lasso_points = []
            self.update()
            return
        if self.rubber_band.isVisible():
            self.rubber_band.hide()
            rect = self.rubber_band.geometry()
            if rect.width() > 5 and rect.height() > 5:
                # Actual drag selection – select intersecting blocks then update UI
                selection = self._rubber_band_to_image_rect(rect)
                if self.app.manual_btn.isChecked():
                    self.app.process_manual_region(selection)
                else:
                    for block in self.app.ocr_blocks:
                        if selection.intersects(block.rect):
                            block.selected = True
                self.app.on_canvas_selection_changed(switch_to_edit=any(b.selected for b in self.app.ocr_blocks))
            # else: zero-size rubber band = simple click.
            # mousePressEvent already deselected blocks + called on_canvas_selection_changed.
            # Do NOT call it again here – that second update_blocks call can re-select block 0.
        elif self.active_block is not None:
            # Block was dragged / resized / rotated – update ribbon to reflect final state
            self.app.on_canvas_selection_changed(switch_to_edit=True)
        self.active_block = None
        self.op_mode = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._manual_lasso_points:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(46, 204, 113), 2, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        pts = []
        for point in self._manual_lasso_points:
            sx = (point.x() + self.app.canvas_preview_offset.x()) * self.app.zoom_factor
            sy = (point.y() + self.app.canvas_preview_offset.y()) * self.app.zoom_factor
            pts.append(QPointF(sx, sy))
        if len(pts) >= 2:
            for i in range(1, len(pts)):
                painter.drawLine(pts[i - 1], pts[i])
            if not self._manual_lasso_active:
                painter.drawLine(pts[-1], pts[0])
        painter.end()

    def mouseDoubleClickEvent(self, event):
        if self._inline_mouse("double", event):
            return
        if not self.app.boxes_interactive():
            return
        pos = self._to_image_pos(event.position())
        for block in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(block).inverted()
            if ok and block.rect.contains(inv.map(pos)):
                self.app.open_inline_editor(block)
                return
