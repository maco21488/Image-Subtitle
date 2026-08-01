import sys
import os
# Vá lỗi NameError 'name' của torch khi đóng gói - KHÔNG CẦN torch._numpy
import torch
# Bỏ qua hoàn toàn lỗi torch._numpy
if hasattr(torch, '_numpy'):
    # Nếu torch có _numpy, vô hiệu hóa nó để tránh lỗi
    torch._numpy = None
import easyocr
import copy
import json
import math
from PyQt6.QtWidgets import (QApplication, QMainWindow, QPushButton, QVBoxLayout, 
                             QHBoxLayout, QWidget, QFileDialog, QLabel, QScrollArea, 
                             QDialog, QFormLayout, QSpinBox, QGroupBox, 
                             QRubberBand, QFontComboBox, QComboBox, QTextEdit, 
                             QColorDialog, QCheckBox, QMessageBox, QMenu) 
from PyQt6.QtGui import (QPixmap, QPainter, QPen, QFont, QColor, QBrush, 
                         QTransform, QCursor, QPainterPath, QFontMetrics, QAction)
from PyQt6.QtCore import Qt, QRect, QPoint, QSize, QPointF, QRectF, QSizeF

# ==========================================
# 1. ĐỐI TƯỢNG DỮ LIỆU (TEXT BLOCK)
# ==========================================
class TextBlock:
    def __init__(self, rect, text):
        self.rect = QRectF(rect)
        self.text = text
        self.selected = False
        self.angle = 0.0
        self.font_family = "Comic Sans MS"
        self.font_size = 12
        self.background_transparent = False 
        self.text_color = QColor(0, 0, 0)
        self.has_outline = True
        self.outline_color = QColor(255, 255, 255)
        self.outline_thickness = 4
        self.has_glow = False
        self.glow_color = QColor(255, 255, 255)
        self.glow_thickness = 10
        
    def to_dict(self):
        return {
            'rect': [self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height()],
            'text': self.text,
            'angle': float(self.angle),
            'font_family': self.font_family,
            'font_size': int(self.font_size),
            'background_transparent': bool(self.background_transparent),
            'text_color': self.text_color.name(),
            'has_outline': bool(self.has_outline),
            'outline_color': self.outline_color.name(),
            'outline_thickness': int(self.outline_thickness),
            'has_glow': bool(self.has_glow),
            'glow_color': self.glow_color.name(),
            'glow_thickness': int(self.glow_thickness)
        }
        
    @classmethod
    def from_dict(cls, data):
        r = QRectF(*data['rect'])
        b = cls(r, data['text'])
        b.angle = data.get('angle', 0.0)
        b.font_family = data.get('font_family', "Comic Sans MS")
        b.font_size = data.get('font_size', 12)
        b.background_transparent = data.get('background_transparent', False)
        b.text_color = QColor(data.get('text_color', "#000000"))
        b.has_outline = data.get('has_outline', True)
        b.outline_color = QColor(data.get('outline_color', "#FFFFFF"))
        b.outline_thickness = data.get('outline_thickness', 4)
        b.has_glow = data.get('has_glow', False)
        b.glow_color = QColor(data.get('glow_color', "#FFFFFF"))
        b.glow_thickness = data.get('glow_thickness', 10)
        return b

# ==========================================
# 2. DIALOG CHỈNH SỬA CHI TIẾT
# ==========================================
class EditBlockDialog(QDialog):
    def __init__(self, block, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thiết lập Textbox")
        self.block = copy.deepcopy(block)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.text_edit = QTextEdit(block.text); form.addRow("Nội dung:", self.text_edit)
        self.font_combo = QFontComboBox(); self.font_combo.setCurrentFont(QFont(block.font_family)); form.addRow("Font:", self.font_combo)
        self.size_spin = QSpinBox(); self.size_spin.setRange(1, 500); self.size_spin.setValue(int(block.font_size))
        form.addRow("Cỡ chữ:", self.size_spin)

        self.bg_combo = QComboBox(); self.bg_combo.addItems(["Nền Trắng", "Trong suốt"])
        self.bg_combo.setCurrentIndex(1 if block.background_transparent else 0); form.addRow("Nền:", self.bg_combo)

        group = QGroupBox("Hiệu ứng Photoshop")
        glayout = QVBoxLayout()
        self.btn_txt_c = QPushButton("Màu Chữ"); self.btn_txt_c.clicked.connect(lambda: self.pick('text'))
        self.check_out = QCheckBox("Bật viền (Stroke)"); self.check_out.setChecked(block.has_outline)
        self.btn_out_c = QPushButton("Màu Viền"); self.btn_out_c.clicked.connect(lambda: self.pick('out'))
        self.spin_out = QSpinBox(); self.spin_out.setRange(1, 50); self.spin_out.setValue(block.outline_thickness)
        self.check_glow = QCheckBox("Bật Phát sáng (Glow)"); self.check_glow.setChecked(block.has_glow)
        self.btn_glow_c = QPushButton("Màu Glow"); self.btn_glow_c.clicked.connect(lambda: self.pick('glow'))
        self.spin_glow_t = QSpinBox(); self.spin_glow_t.setRange(1, 100); self.spin_glow_t.setValue(block.glow_thickness)
        
        for w in [self.btn_txt_c, self.check_out, self.btn_out_c, QLabel("Độ dày viền:"), self.spin_out, self.check_glow, self.btn_glow_c, QLabel("Độ dày Glow:"), self.spin_glow_t]:
            glayout.addWidget(w)
        group.setLayout(glayout); form.addRow(group)

        btns = QHBoxLayout(); ok = QPushButton("Áp dụng"); ok.clicked.connect(self.accept)
        btns.addWidget(ok); layout.addLayout(form); layout.addLayout(btns)

    def pick(self, t):
        c = QColorDialog.getColor()
        if c.isValid():
            if t == 'text': self.block.text_color = c
            elif t == 'out': self.block.outline_color = c
            elif t == 'glow': self.block.glow_color = c

# ==========================================
# 3. VÙNG VẼ (CANVAS) - CHỨA TOÀN BỘ LOGIC TƯƠNG TÁC
# ==========================================
class MangaCanvas(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.app = parent
        self.rubber_band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self.active_block, self.op_mode = None, None
        self.last_mouse_pos = QPointF()
        self.setMouseTracking(True)
        self.rotate_cursor = self.create_rotate_cursor()
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)

    def create_rotate_cursor(self):
        pix = QPixmap(32, 32); pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Arial", 18, QFont.Weight.Bold))
        p.setPen(Qt.GlobalColor.white); p.drawText(pix.rect().translated(1, 1), Qt.AlignmentFlag.AlignCenter, "↻")
        p.setPen(Qt.GlobalColor.black); p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "↻"); p.end()
        return QCursor(pix, 16, 16)

    def get_transform(self, block):
        t = QTransform(); c = block.rect.center()
        t.translate(c.x(), c.y()); t.rotate(block.angle); t.translate(-c.x(), -c.y())
        return t

    def show_context_menu(self, pos):
        real_pos = QPointF(pos.x() / self.app.zoom_factor, pos.y() / self.app.zoom_factor)
        target_block = None
        for b in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(b).inverted()
            if ok and b.rect.contains(inv.map(real_pos)): target_block = b; break
        
        if target_block:
            menu = QMenu(self)
            f = menu.addAction("Đẩy lên trên cùng (Bring to Front)")
            b = menu.addAction("Đẩy xuống dưới cùng (Send to Back)")
            action = menu.exec(self.mapToGlobal(pos))
            if action == f: 
                self.app.save_undo()
                self.app.ocr_blocks.remove(target_block); self.app.ocr_blocks.append(target_block)
            elif action == b: 
                self.app.save_undo()
                self.app.ocr_blocks.remove(target_block); self.app.ocr_blocks.insert(0, target_block)
            self.app.update_display()

    def mousePressEvent(self, event):
        if not self.app.pixmap or event.button() == Qt.MouseButton.RightButton: return
        pos = event.position() / self.app.zoom_factor
        self.last_mouse_pos = pos 
        hit = False
        H_SIZE = 15 
        for b in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(b).inverted()
            if ok:
                lp = inv.map(pos)
                if b.selected:
                    if QRectF(b.rect.right()-H_SIZE, b.rect.bottom()-H_SIZE, H_SIZE*1.5, H_SIZE*1.5).contains(lp):
                        self.active_block, self.op_mode, hit = b, 'RESIZE', True; break
                    if QRectF(b.rect.right()-H_SIZE, b.rect.top()-H_SIZE/2, H_SIZE*1.5, H_SIZE*1.5).contains(lp):
                        self.active_block, self.op_mode, hit = b, 'ROTATE', True; break
                if b.rect.contains(lp):
                    self.active_block, self.op_mode, hit = b, 'MOVE', True
                    if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
                        for x in self.app.ocr_blocks: x.selected = False
                    b.selected = True; break
        if hit: self.app.save_undo()
        else:
            for x in self.app.ocr_blocks: x.selected = False
            self.origin = event.pos(); self.rubber_band.setGeometry(QRect(self.origin, QSize())); self.rubber_band.show()
        self.app.update_display()

    def mouseMoveEvent(self, event):
        curr_pos = event.position() / self.app.zoom_factor
        if self.active_block:
            b = self.active_block
            if self.op_mode == 'MOVE':
                diff = curr_pos - self.last_mouse_pos
                b.rect.translate(diff.x(), diff.y())
            elif self.op_mode == 'RESIZE':
                # FIXED: Cố định góc Top-Left tuyệt đối
                old_top_left_world = self.get_transform(b).map(b.rect.topLeft())
                inv, _ = self.get_transform(b).inverted()
                lp = inv.map(curr_pos)
                b.rect.setSize(QSizeF(max(10, lp.x()-b.rect.left()), max(10, lp.y()-b.rect.top())))
                new_top_left_world = self.get_transform(b).map(b.rect.topLeft())
                offset = old_top_left_world - new_top_left_world
                b.rect.translate(offset)
            elif self.op_mode == 'ROTATE':
                delta = curr_pos - b.rect.center()
                b.angle = math.degrees(math.atan2(delta.y(), delta.x()))
            self.last_mouse_pos = curr_pos
            self.app.update_display()
        elif self.rubber_band.isVisible():
            self.rubber_band.setGeometry(QRect(self.origin, event.pos()).normalized())
        else:
            H_SIZE = 15; cursor = Qt.CursorShape.ArrowCursor
            for b in reversed(self.app.ocr_blocks):
                if b.selected:
                    inv, _ = self.get_transform(b).inverted(); lp = inv.map(curr_pos)
                    if QRectF(b.rect.right()-H_SIZE, b.rect.bottom()-H_SIZE, H_SIZE*1.5, H_SIZE*1.5).contains(lp): cursor = Qt.CursorShape.SizeFDiagCursor; break
                    if QRectF(b.rect.right()-H_SIZE, b.rect.top()-H_SIZE/2, H_SIZE*1.5, H_SIZE*1.5).contains(lp): cursor = self.rotate_cursor; break
                    if b.rect.contains(lp): cursor = Qt.CursorShape.SizeAllCursor; break
            self.setCursor(cursor)

    def mouseReleaseEvent(self, event):
        if self.rubber_band.isVisible():
            r = self.rubber_band.geometry(); self.rubber_band.hide(); z = self.app.zoom_factor
            sel = QRectF(r.x()/z, r.y()/z, r.width()/z, r.height()/z)
            for b in self.app.ocr_blocks:
                if sel.intersects(b.rect): b.selected = True
        self.active_block = None; self.app.update_display()

    def mouseDoubleClickEvent(self, event):
        pos = event.position() / self.app.zoom_factor
        for b in reversed(self.app.ocr_blocks):
            inv, ok = self.get_transform(b).inverted()
            if ok and b.rect.contains(inv.map(pos)): self.app.open_edit_dialog(b); break

# ==========================================
# 4. CHƯƠNG TRÌNH CHÍNH
# ==========================================
class MangaEditorPro(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI Manga Editor - Ultimate Version")
        self.setGeometry(100, 100, 1200, 850)
        self.reader = easyocr.Reader(['vi', 'en'])
        self.ocr_blocks, self.undo_stack, self.pixmap, self.zoom_factor, self.image_path = [], [], None, 1.0, None
        self.initUI()

    def initUI(self):
        w = QWidget(); self.setCentralWidget(w); layout = QVBoxLayout(w)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.canvas_container = QWidget(); self.container_layout = QVBoxLayout(self.canvas_container)
        self.container_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas = MangaCanvas(self); self.container_layout.addWidget(self.canvas)
        self.scroll.setWidget(self.canvas_container); layout.addWidget(self.scroll)
        btns = QHBoxLayout()
        for t, f in [("Mở Ảnh", self.open_image), ("AI OCR", self.run_ocr), ("Nhập Bản Dịch", self.import_translation), 
                     ("Lưu Project", self.auto_save_project), ("Mở Project", self.load_project)]:
            b = QPushButton(t); b.clicked.connect(f); btns.addWidget(b)
        layout.addLayout(btns)

    def save_undo(self):
        self.undo_stack.append([copy.deepcopy(b.to_dict()) for b in self.ocr_blocks])
        if len(self.undo_stack) > 50: self.undo_stack.pop(0)

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn Manga", "", "Ảnh (*.jpg *.png *.jpeg)")
        if path:
            self.image_path = path; self.pixmap = QPixmap(path); self.zoom_factor = 1.0; self.ocr_blocks = []
            json_auto_path = os.path.splitext(path)[0] + ".json"
            if os.path.exists(json_auto_path):
                try:
                    with open(json_auto_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    self.ocr_blocks = [TextBlock.from_dict(d) for d in data]
                except: pass
            self.update_display()

    def run_ocr(self):
        if not self.pixmap: return
        self.save_undo()
        res = self.reader.readtext(self.image_path)
        for (bbox, text, prob) in res:
            x, y = bbox[0][0], bbox[0][1]; w, h = bbox[2][0] - x, bbox[2][1] - y
            self.ocr_blocks.append(TextBlock(QRectF(x, y, w, h), text))
        self.update_display()

    def auto_save_project(self):
        if not self.image_path: return
        base_path = os.path.splitext(self.image_path)[0]
        try:
            with open(base_path + ".json", 'w', encoding='utf-8') as f:
                json.dump([b.to_dict() for b in self.ocr_blocks], f, ensure_ascii=False, indent=2)
            with open(base_path + ".txt", 'w', encoding='utf-8') as f:
                for b in self.ocr_blocks: f.write(b.text.replace('\n', ' ') + '\n')
            QMessageBox.information(self, "Thành công", "Đã lưu JSON & TXT.")
        except Exception as e: QMessageBox.critical(self, "Lỗi", str(e))

    def load_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Mở Project", "", "JSON (*.json)")
        if path:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.save_undo(); self.ocr_blocks = [TextBlock.from_dict(d) for d in data]; self.update_display()

    def import_translation(self):
        if not self.ocr_blocks: return
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file bản dịch", "", "Text (*.txt)")
        if path:
            with open(path, 'r', encoding='utf-8') as f:
                lines = [l.strip() for l in f.readlines() if l.strip()]
            if len(lines) != len(self.ocr_blocks):
                QMessageBox.warning(self, "Lỗi", f"Số dòng không khớp! (Ảnh có {len(self.ocr_blocks)} ô, File có {len(lines)} dòng)")
                return
            self.save_undo()
            for i in range(len(lines)): self.ocr_blocks[i].text = lines[i]
            self.update_display()

    def open_edit_dialog(self, block):
        d = EditBlockDialog(block, self)
        if d.exec():
            self.save_undo(); block.text = d.text_edit.toPlainText(); block.font_size = d.size_spin.value()
            block.font_family = d.font_combo.currentFont().family(); block.background_transparent = (d.bg_combo.currentIndex() == 1)
            block.text_color = d.block.text_color; block.has_outline = d.check_out.isChecked()
            block.outline_color = d.block.outline_color; block.outline_thickness = d.spin_out.value()
            block.has_glow = d.check_glow.isChecked(); block.glow_color = d.block.glow_color
            block.glow_thickness = d.spin_glow_t.value()
            self.update_display()

    def group_selected(self):
        sel = [b for b in self.ocr_blocks if b.selected]
        if len(sel) < 2: return
        self.save_undo()
        sel.sort(key=lambda b: (b.rect.y(), b.rect.x()))
        new_rect = sel[0].rect
        for b in sel: new_rect = new_rect.united(b.rect)
        combined_text = " ".join([b.text for b in sel])
        new_block = TextBlock(new_rect, combined_text)
        new_block.selected = True; new_block.font_family = sel[0].font_family; new_block.font_size = sel[0].font_size
        self.ocr_blocks.append(new_block)
        for b in sel: self.ocr_blocks.remove(b)
        self.update_display()

    def update_display(self):
        if not self.pixmap: return
        img = self.pixmap.copy(); painter = QPainter(img)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        
        for b in self.ocr_blocks:
            painter.save()
            painter.setTransform(self.canvas.get_transform(b), True)
            if not b.background_transparent:
                painter.setBrush(Qt.GlobalColor.white); painter.setPen(Qt.PenStyle.NoPen); painter.drawRect(b.rect)
            
            painter.setPen(QPen(QColor("#00ff00") if b.selected else QColor("#ff0000"), 1, Qt.PenStyle.DashLine))
            painter.drawRect(b.rect)
            if b.selected:
                painter.setBrush(QColor("#00ff00")); painter.drawEllipse(b.rect.topRight(), 6, 6)
                painter.setBrush(QColor("#0000ff")); painter.drawEllipse(b.rect.bottomRight(), 6, 6)

            # WORD WRAP LOGIC
            font = QFont(b.font_family, int(b.font_size)); metrics = QFontMetrics(font)
            lines, words = [], b.text.split(); curr = ""
            for w in words:
                test = curr + " " + w if curr else w
                if metrics.horizontalAdvance(test) < b.rect.width() - 10: curr = test
                else: lines.append(curr); curr = w
            lines.append(curr)
            
            total_h = len(lines) * metrics.height()
            start_y = b.rect.top() + (b.rect.height() - total_h) / 2 + metrics.ascent()
            
            text_path = QPainterPath()
            for i, line in enumerate(lines):
                w_line = metrics.horizontalAdvance(line)
                x_line = b.rect.left() + (b.rect.width() - w_line) / 2
                y_line = start_y + i * metrics.height()
                text_path.addText(x_line, y_line, font, line)

            if b.has_glow:
                STEP = 3
                for j in range(b.glow_thickness, 0, -STEP):
                    c = QColor(b.glow_color); c.setAlpha(int(60 * (1 - j/b.glow_thickness)))
                    glow_pen = QPen(c, j + (b.outline_thickness if b.has_outline else 0))
                    glow_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin); glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.strokePath(text_path, glow_pen)

            if b.has_outline:
                out_pen = QPen(b.outline_color, b.outline_thickness)
                out_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin); out_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.strokePath(text_path, out_pen)
            
            painter.fillPath(text_path, QBrush(b.text_color))
            painter.restore()
        
        painter.end()
        scaled = img.scaled(img.size() * self.zoom_factor, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.canvas.setPixmap(scaled); self.canvas.resize(scaled.size())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if self.undo_stack: self.ocr_blocks = [TextBlock.from_dict(d) for d in self.undo_stack.pop()]; self.update_display()
        elif event.key() == Qt.Key.Key_BracketLeft: 
            for b in self.ocr_blocks: 
                if b.selected: b.font_size = max(1, b.font_size - 1)
            self.update_display()
        elif event.key() == Qt.Key.Key_BracketRight:
            for b in self.ocr_blocks: 
                if b.selected: b.font_size += 1
            self.update_display()
        elif event.key() == Qt.Key.Key_G: self.group_selected()
        elif event.key() == Qt.Key.Key_Delete: 
            self.save_undo(); self.ocr_blocks = [b for b in self.ocr_blocks if not b.selected]; self.update_display()

    def wheelEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.zoom_factor *= (1.1 if event.angleDelta().y() > 0 else 0.9); self.update_display()

if __name__ == "__main__":
    app = QApplication(sys.argv); win = MangaEditorPro(); win.show(); sys.exit(app.exec())