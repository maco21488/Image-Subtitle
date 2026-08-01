from PyQt6.QtWidgets import QLabel, QRubberBand, QMenu
from PyQt6.QtCore import Qt, QRect, QSize, QPointF, QRectF, QSizeF
from PyQt6.QtGui import QPainter, QPen, QBrush, QColor, QCursor, QPixmap, QTransform
import math


class MangaCanvas(QLabel):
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
        self._manual_lasso_active = False
        self._manual_lasso_points = []
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)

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
        transform = QTransform()
        center = block.rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(block.angle)
        transform.translate(-center.x(), -center.y())
        return transform

    def show_context_menu(self, pos):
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

    def mousePressEvent(self, event):
        if not self.app.pixmap:
            return
        if self.app.perspective_warp_mode and not self.app.mask_edit_mode:
            pos = self._to_image_pos(event.position())
            handle_radius = max(6.0, 10.0 / max(0.2, float(self.app.zoom_factor)))
            block, corner_idx = self.app.hit_test_perspective_handle(pos, radius=handle_radius)
            if event.button() == Qt.MouseButton.LeftButton and block is not None:
                self._perspective_drag_block = block
                self._perspective_drag_corner = corner_idx
                self.app.save_undo()
                return
        # Mask edit mode: paint/erase on mask
        if self.app.mask_edit_mode:
            if self.app.mask_tool_mode == "rect":
                if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                    self.origin = event.pos()
                    self.rubber_band.setGeometry(QRect(self.origin, QSize()))
                    self.rubber_band.show()
                    self._mask_rect_erase = self.app.mask_brush_erase or event.button() == Qt.MouseButton.RightButton
                return
            pos = self._to_image_pos(event.position())
            erase = self.app.mask_brush_erase or event.button() == Qt.MouseButton.RightButton
            self.app._mask_painting = True
            self.app.paint_mask(pos.x(), pos.y(), erase=erase)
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
        pos = self._to_image_pos(event.position())
        self.last_mouse_pos = pos
        self.active_block = None
        self.op_mode = None
        hit = False
        H_SIZE = 15
        for block in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(block).inverted()
            if not ok:
                continue
            local_pos = inv.map(pos)
            if block.selected:
                resize_rect = QRectF(block.rect.right() - H_SIZE, block.rect.bottom() - H_SIZE, H_SIZE * 1.5, H_SIZE * 1.5)
                rotate_rect = QRectF(block.rect.right() - H_SIZE, block.rect.top() - H_SIZE / 2, H_SIZE * 1.5, H_SIZE * 1.5)
                if resize_rect.contains(local_pos):
                    self.active_block = block
                    self.op_mode = "RESIZE"
                    hit = True
                    break
                if rotate_rect.contains(local_pos):
                    self.active_block = block
                    self.op_mode = "ROTATE"
                    hit = True
                    break
            if block.rect.contains(local_pos):
                self.active_block = block
                self.op_mode = "MOVE"
                hit = True
                if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                    for item in self.app.ocr_blocks:
                        item.selected = False
                block.selected = True
                break
        if hit:
            if event.button() == Qt.MouseButton.LeftButton:
                self.app.save_undo()
            else:
                # Right/middle click should select but not start move/resize operations.
                self.active_block = None
                self.op_mode = None
            self.app.on_canvas_selection_changed(switch_to_edit=True)
        else:
            for item in self.app.ocr_blocks:
                item.selected = False
            if event.button() == Qt.MouseButton.LeftButton:
                self.origin = event.pos()
                self.rubber_band.setGeometry(QRect(self.origin, QSize()))
                self.rubber_band.show()
            self.app.on_canvas_selection_changed(switch_to_edit=False)

    def mouseMoveEvent(self, event):
        curr_pos = self._to_image_pos(event.position())
        if self._perspective_drag_block is not None and self._perspective_drag_corner >= 0:
            self.app._set_block_perspective_corner(self._perspective_drag_block, self._perspective_drag_corner, curr_pos)
            self.app.update_display()
            return
        if self.app.mask_edit_mode and self.app.mask_tool_mode == "rect" and self.rubber_band.isVisible():
            self.rubber_band.setGeometry(QRect(self.origin, event.pos()).normalized())
            return
        # Mask edit mode: continuous painting
        if self.app.mask_edit_mode and self.app._mask_painting:
            erase = self.app.mask_brush_erase or (event.buttons() & Qt.MouseButton.RightButton)
            self.app.paint_mask(curr_pos.x(), curr_pos.y(), erase=bool(erase))
            return
        if self.app.manual_btn.isChecked() and self._manual_lasso_active:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._manual_lasso_points.append(curr_pos)
                self.update()
            return
        if self.active_block is not None:
            block = self.active_block
            if self.op_mode == "MOVE":
                diff = curr_pos - self.last_mouse_pos
                block.rect.translate(diff.x(), diff.y())
            elif self.op_mode == "RESIZE":
                inv, _ = self.get_transform(block).inverted()
                local_pos = inv.map(curr_pos)
                new_width = max(10, local_pos.x() - block.rect.left())
                new_height = max(10, local_pos.y() - block.rect.top())
                block.rect.setSize(QSizeF(new_width, new_height))
            elif self.op_mode == "ROTATE":
                delta = curr_pos - block.rect.center()
                block.angle = math.degrees(math.atan2(delta.y(), delta.x()))
            self.last_mouse_pos = curr_pos
            self.app.update_display()
        elif self.rubber_band.isVisible():
            self.rubber_band.setGeometry(QRect(self.origin, event.pos()).normalized())
        else:
            if self.app.perspective_warp_mode:
                handle_radius = max(6.0, 10.0 / max(0.2, float(self.app.zoom_factor)))
                block, _ = self.app.hit_test_perspective_handle(curr_pos, radius=handle_radius)
                if block is not None:
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    return
            H_SIZE = 15
            self.setCursor(Qt.CursorShape.ArrowCursor)
            for block in reversed(self.app.ocr_blocks):
                inv, ok = self.get_transform(block).inverted()
                if not ok:
                    continue
                local_pos = inv.map(curr_pos)
                if block.selected:
                    resize_rect = QRectF(block.rect.right() - H_SIZE, block.rect.bottom() - H_SIZE, H_SIZE * 1.5, H_SIZE * 1.5)
                    rotate_rect = QRectF(block.rect.right() - H_SIZE, block.rect.top() - H_SIZE / 2, H_SIZE * 1.5, H_SIZE * 1.5)
                    if resize_rect.contains(local_pos):
                        self.setCursor(Qt.CursorShape.SizeFDiagCursor)
                        return
                    if rotate_rect.contains(local_pos):
                        self.setCursor(self.rotate_cursor)
                        return
                    if block.rect.contains(local_pos):
                        self.setCursor(Qt.CursorShape.SizeAllCursor)
                        return

    def mouseReleaseEvent(self, event):
        if self._perspective_drag_block is not None:
            self._perspective_drag_block = None
            self._perspective_drag_corner = -1
            self.app.on_canvas_selection_changed(switch_to_edit=True)
            return
        # Mask edit mode: stop painting
        if self.app.mask_edit_mode:
            if self.app.mask_tool_mode == "rect" and self.rubber_band.isVisible():
                self.rubber_band.hide()
                rect = self.rubber_band.geometry()
                if rect.width() > 1 and rect.height() > 1:
                    selection = self._rubber_band_to_image_rect(rect)
                    self.app.paint_mask_rect(
                        selection.left(),
                        selection.top(),
                        selection.right(),
                        selection.bottom(),
                        erase=self._mask_rect_erase,
                    )
            self.app._mask_painting = False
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
        pos = self._to_image_pos(event.position())
        for block in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(block).inverted()
            if ok and block.rect.contains(inv.map(pos)):
                self.app.open_inline_editor(block)
                return
