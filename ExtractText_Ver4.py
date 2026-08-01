import sys
import os
from huggingface_hub import hf_hub_download
from ultralytics import YOLO
import warnings
import io

# === FIX ENCODING - Với try-except ===
if sys.platform == 'win32':
    try:
        # Kiểm tra và fix stdout
        if sys.stdout and sys.stdout.buffer:
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='ignore')
    except:
        pass
    
    try:
        # Kiểm tra và fix stderr
        if sys.stderr and sys.stderr.buffer:
            sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='ignore')
    except:
        pass
    
    # Luôn set environment variables
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    os.environ['PYTHONUTF8'] = '1'

# Ẩn các cảnh báo về bảo mật Torch và pin_memory rác mắt
warnings.filterwarnings("ignore", category=UserWarning)
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import torch
import numpy as np
import cv2
import easyocr
import copy
import json
import math
from PIL import Image
from manga_ocr import MangaOcr

# Khắc phục lỗi tương thích torch khi đóng gói
if hasattr(torch, '_numpy'):
    torch._numpy = None

from PyQt6.QtWidgets import (QApplication, QInputDialog, QLineEdit, QMainWindow, QPushButton, QStatusBar, QVBoxLayout, 
                             QHBoxLayout, QWidget, QFileDialog, QLabel, QScrollArea, 
                             QDialog, QFormLayout, QSpinBox, QGroupBox, 
                             QRubberBand, QFontComboBox, QComboBox, QTextEdit, 
                             QColorDialog, QCheckBox, QMessageBox, QMenu) 
from PyQt6.QtGui import (QPixmap, QPainter, QPen, QFont, QColor, QBrush, 
                         QTransform, QCursor, QPainterPath, QFontMetrics, QAction, QImage)
from PyQt6.QtCore import Qt, QRect, QPoint, QSize, QPointF, QRectF, QSizeF, QSettings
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
        
        style_group = QGroupBox("Style Presets")
        style_layout = QHBoxLayout()
        
        self.style_combo = QComboBox()
        # Nạp các style từ QSettings của app chính
        all_styles = self.parent().settings.value("saved_styles", {}, type=dict)
        self.style_combo.addItems(all_styles.keys()) if all_styles else self.style_combo.addItem("Chưa có style")
        
        btn_save_style = QPushButton("Lưu thành Style mới")
        btn_save_style.clicked.connect(self.save_this_style)
        
        btn_delete_style = QPushButton("Xóa Style")
        btn_delete_style.setStyleSheet("color: #e74c3c;") # Màu đỏ cho nút xóa
        btn_delete_style.clicked.connect(self.delete_style)
        style_layout.addWidget(btn_delete_style)

        style_layout.addWidget(self.style_combo)
        style_layout.addWidget(btn_save_style)
        style_group.setLayout(style_layout)
        layout.addWidget(style_group) # Thêm vào layout chính của Dialog

        for w in [self.btn_txt_c, self.check_out, self.btn_out_c, QLabel("Độ dày viền:"), self.spin_out, self.check_glow, self.btn_glow_c, QLabel("Độ dày Glow:"), self.spin_glow_t]:
            glayout.addWidget(w)
        group.setLayout(glayout); form.addRow(group)

        btns = QHBoxLayout(); ok = QPushButton("Áp dụng"); ok.clicked.connect(self.accept)
        btns.addWidget(ok); layout.addLayout(form); layout.addLayout(btns)

    # def save_this_style(self):
    #     name, ok = QInputDialog.getText(self, "Lưu Style", "Nhập tên Style:")
    #     if ok and name:
    #         # Lấy các thông số hiện tại trên Dialog để đóng gói thành Style
    #         style_data = {
    #             "font_family": self.font_combo.currentFont().family(),
    #             "font_size": self.size_spin.value(),
    #             "text_color": self.block.text_color.name(),
    #             "bg_transparent": (self.bg_combo.currentIndex() == 1),
    #             "has_outline": self.check_out.isChecked(),
    #             "outline_color": self.block.outline_color.name(),
    #             "outline_thickness": self.spin_out.value(),
    #             "has_glow": self.check_glow.isChecked(),
    #             "glow_color": self.block.glow_color.name(),
    #             "glow_thickness": self.spin_glow_t.value()
    #         }
    #         # Lưu vào settings của cửa sổ chính
    #         all_styles = self.parent().settings.value("saved_styles", {}, type=dict)
    #         all_styles[name] = style_data
    #         self.parent().settings.setValue("saved_styles", all_styles)
            
    #         # Cập nhật lại ComboBox ngay lập tức
    #         self.style_combo.clear()
    #         self.style_combo.addItems(all_styles.keys())
    #         self.style_combo.setCurrentText(name)

    def save_this_style(self):
        # Lấy tên hiện tại từ ComboBox để gợi ý ghi đè
        current_name = self.style_combo.currentText()
        if current_name == "Chưa có style": current_name = ""

        name, ok = QInputDialog.getText(self, "Lưu Style", "Nhập tên Style (Trùng tên sẽ lưu đè):", 
                                        QLineEdit.EchoMode.Normal, current_name)
        
        if ok and name:
            # Thu thập thông số hiện tại
            style_data = {
                "font_family": self.font_combo.currentFont().family(),
                "font_size": self.size_spin.value(),
                "text_color": self.block.text_color.name(),
                "bg_transparent": (self.bg_combo.currentIndex() == 1),
                "has_outline": self.check_out.isChecked(),
                "outline_color": self.block.outline_color.name(),
                "outline_thickness": self.spin_out.value(),
                "has_glow": self.check_glow.isChecked(),
                "glow_color": self.block.glow_color.name(),
                "glow_thickness": self.spin_glow_t.value()
            }

            # Truy cập vào settings của cửa sổ chính
            all_styles = self.parent().settings.value("saved_styles", {}, type=dict)
            
            # Kiểm tra nếu trùng tên để hiển thị log (tùy chọn)
            is_overwrite = name in all_styles
            
            all_styles[name] = style_data
            self.parent().settings.setValue("saved_styles", all_styles)
            
            # Cập nhật lại ComboBox
            self.style_combo.clear()
            self.style_combo.addItems(all_styles.keys())
            self.style_combo.setCurrentText(name)

            # Thông báo nhanh (Toast) để biết đã lưu/ghi đè thành công
            msg = f"🔄 Đã cập nhật style: {name}" if is_overwrite else f"✨ Đã lưu style mới: {name}"
            # Nếu class chính có hàm show_toast, ta gọi nó
            if hasattr(self.parent(), 'show_toast'):
                self.parent().show_toast(msg)

    def delete_style(self):
        name = self.style_combo.currentText()
        if name == "Chưa có style": return
        
        confirm = QMessageBox.question(self, "Xác nhận", f"Bạn có chắc muốn xóa style '{name}' không?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        
        if confirm == QMessageBox.StandardButton.Yes:
            all_styles = self.parent().settings.value("saved_styles", {}, type=dict)
            if name in all_styles:
                del all_styles[name]
                self.parent().settings.setValue("saved_styles", all_styles)
                
                # Cập nhật lại ComboBox
                self.style_combo.clear()
                if all_styles:
                    self.style_combo.addItems(all_styles.keys())
                else:
                    self.style_combo.addItem("Chưa có style")
                
                if hasattr(self.parent(), 'show_toast'):
                    self.parent().show_toast(f"🗑️ Đã xóa style: {name}", "#e67e22")
            
    def pick(self, t):
        c = QColorDialog.getColor()
        if c.isValid():
            if t == 'text': self.block.text_color = c
            elif t == 'out': self.block.outline_color = c
            elif t == 'glow': self.block.glow_color = c

# ==========================================
# 3. VÙNG VẼ (CANVAS)
# ==========================================
class MangaCanvas(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        
        self.app = parent

        self.is_drawing_manual = False
        self.start_point = None
        self.current_endpoint = None
        self.last_mouse_pos = QPointF(0, 0)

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
        
        # --- LOGIC MỚI: CHẾ ĐỘ KHOANH VÙNG TAY ---
        if self.app.manual_btn.isChecked():
            self.is_drawing_manual = True # Cần thêm biến này vào __init__ của Canvas
            self.origin = event.pos()
            self.rubber_band.setGeometry(QRect(self.origin, QSize()))
            self.rubber_band.show()
            return # Thoát ra, không chạy logic chọn block bên dưới
        # ---------------------------------------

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
            # ... (Giữ nguyên logic Move/Resize/Rotate của bạn) ...
            b = self.active_block
            if self.op_mode == 'MOVE':
                diff = curr_pos - self.last_mouse_pos
                b.rect.translate(diff.x(), diff.y())
            elif self.op_mode == 'RESIZE':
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

    def paintEvent(self, event):
        super().paintEvent(event)
        # Kiểm tra xem các biến có tồn tại và có giá trị không trước khi dùng
        can_draw = (hasattr(self, 'is_drawing_manual') and self.is_drawing_manual and 
                    hasattr(self, 'start_point') and self.start_point is not None and 
                    hasattr(self, 'current_endpoint') and self.current_endpoint is not None)
        
        if can_draw:
            painter = QPainter(self)
            # Viền đỏ nét đứt
            pen = QPen(Qt.GlobalColor.red, 2, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            # Màu nền xanh nhạt mờ (Alpha = 50)
            painter.setBrush(QBrush(QColor(0, 120, 215, 50)))
            
            rect = QRect(self.start_point, self.current_endpoint).normalized()
            painter.drawRect(rect)

    def mouseReleaseEvent(self, event):
        if self.rubber_band.isVisible():
            r = self.rubber_band.geometry()
            self.rubber_band.hide()
            z = self.app.zoom_factor
            
            # 1. Tọa độ thực tế trên ảnh
            sel = QRectF(r.x()/z, r.y()/z, r.width()/z, r.height()/z)

            # 2. KIỂM TRA CHẾ ĐỘ
            if self.app.manual_btn.isChecked():
                # CHẾ ĐỘ KHOANH VÙNG TAY: Chạy OCR
                if r.width() > 5 and r.height() > 5:
                    self.app.process_manual_region(sel)
            else:
                # CHẾ ĐỘ BÌNH THƯỜNG: Chọn block
                for b in self.app.ocr_blocks:
                    if sel.intersects(b.rect): 
                        b.selected = True
        
        self.active_block = None
        self.app.update_display()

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
        # 1. Cấu hình cơ bản
        self.setWindowTitle("AI Manga Editor - Pro Edition")
        self.setGeometry(100, 100, 1300, 850)
        self.settings = QSettings("MyMangaTool", "MangaEditor")
        
        # 2. Khởi tạo các biến dữ liệu
        self.ocr_blocks, self.undo_stack, self.pixmap, self.zoom_factor, self.image_path = [], [], None, 1.0, None
        self.current_reader = None # Biến này sẽ chứa EasyOCR tùy theo ngôn ngữ
        
        # 3. Đọc cấu hình cũ
        last_lang = self.settings.value("last_language", "Tiếng Anh")
        self.read_right_to_left = self.settings.value("rtl_mode", False, type=bool)

        # 4. Nạp các Model nặng (Chỉ nạp 1 lần)
        try:
            print("Đang tải model ONNX chuyên dụng cho Manga...")
            self.model_path = hf_hub_download(
                repo_id="khanhromvn/manga_bubble_seg", 
                filename="manga_bubble_seg.onnx"
            )
            self.bubble_detector = YOLO(self.model_path, task='segment') 
            print("Nạp model ONNX thành công!")
        except Exception as e:
            print(f"Lỗi nạp YOLO: {e}")
            self.bubble_detector = None

        # Nạp MangaOCR (luôn dùng cho mode Nhật)
        self.manga_reader = MangaOcr()
        
        # Nạp bộ đọc EasyOCR tương ứng với ngôn ngữ lúc tắt máy
        self.load_ocr_by_lang(last_lang)

        # 5. KHỞI TẠO UI (CHỈ GỌI 1 LẦN DUY NHẤT Ở ĐÂY)
        self.initUI(last_lang)

    def on_lang_changed(self, lang):
        # Lưu lại lựa chọn vào máy
        self.settings.setValue("last_language", lang)
        # Nạp lại bộ OCR tương ứng (để tránh load cả 2 cùng lúc gây nặng)
        self.load_ocr_by_lang(lang)

    def on_direction_changed(self, index):
        """
        Index 0: Trái sang Phải
        Index 1: Phải sang Trái
        """
        self.read_right_to_left = (index == 1)
        # Lưu lại vào máy tính
        self.settings.setValue("rtl_mode", self.read_right_to_left)
        
        # Sắp xếp lại ngay lập tức nếu đang có dữ liệu trên màn hình
        if self.ocr_blocks:
            self.sort_blocks()
            self.update_display()

    def load_ocr_by_lang(self, lang):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if "Nhật" in lang:
                # Chỉ load model Nhật nếu chưa có
                if not hasattr(self, 'reader_ja'):
                    self.reader_ja = easyocr.Reader(['ja', 'en'])
                self.current_reader = self.reader_ja
            else:
                # Load model Anh/Việt
                if not hasattr(self, 'reader_en_vi'):
                    self.reader_en_vi = easyocr.Reader(['vi', 'en'])
                self.current_reader = self.reader_en_vi
        finally:
            QApplication.restoreOverrideCursor()

    def toggle_manual_mode(self, checked):
        if checked:
            # Đổi con trỏ chuột sang hình chữ thập để báo hiệu đang ở chế độ vẽ
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
            print("Chế độ khoanh vùng tay: BẬT")
        else:
            self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
            print("Chế độ khoanh vùng tay: TẮT")

    def process_manual_region(self, rect):
        """Xử lý OCR cho vùng người dùng tự khoanh"""
        if not self.image_path: return
        
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            # 1. Cắt ảnh theo tọa độ rect (pixel thực tế)
            img_array = np.fromfile(self.image_path, np.uint8)
            img_cv = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            
            x, y, w, h = int(rect.x()), int(rect.y()), int(rect.width()), int(rect.height())
            roi = img_cv[y:y+h, x:x+w]
            
            if roi.size == 0: return

            # 2. Nhận diện chữ
            current_lang = self.lang_combo.currentText()
            if "Nhật" in current_lang:
                roi_pil = Image.fromarray(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
                text_result = self.manga_reader(roi_pil)
            else:
                res = self.current_reader.readtext(roi, paragraph=True)
                text_result = " ".join([t[1] for t in res])

            # 3. Tạo block mới nếu có chữ
            if text_result.strip():
                # from model import TextBlock # Đảm bảo đã import
                new_block = TextBlock(QRectF(x, y, w, h), text_result)
                self.ocr_blocks.append(new_block)
                self.sort_blocks()
                self.update_display()
                self.save_undo()

        except Exception as e:
            print(f"Lỗi quét vùng thủ công: {e}")
        finally:
            # --- THÊM 2 DÒNG NÀY ĐỂ THOÁT CHẾ ĐỘ ---
            self.manual_btn.setChecked(False) 
            self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
            
            QApplication.restoreOverrideCursor()


    def initUI(self, last_lang):
        w = QWidget()
        self.setCentralWidget(w)
        layout = QVBoxLayout(w)
        
        # --- Toolbar Cấu hình (Hàng trên cùng) ---
        config_bar = QHBoxLayout()
        
        # 1. Ngôn ngữ OCR
        config_bar.addWidget(QLabel("Ngôn ngữ OCR:"))
        self.lang_combo = QComboBox()
        # Chú ý: Nên để tên khớp với logic trong hàm on_lang_changed
        self.lang_combo.addItems(["Tiếng Nhật", "Tiếng Anh", "Tiếng Việt"]) 
        self.lang_combo.setCurrentText(last_lang)
        self.lang_combo.currentTextChanged.connect(self.on_lang_changed)
        config_bar.addWidget(self.lang_combo)
        
        config_bar.addSpacing(20) # Tạo khoảng cách giữa 2 nhóm

        # 2. Hướng đọc (Dùng ComboBox cho chuyên nghiệp thay vì Checkbox)
        config_bar.addWidget(QLabel("Hướng đọc:"))
        self.dir_combo = QComboBox()
        self.dir_combo.addItems(["Trái sang Phải (Webtoon)", "Phải sang Trái (Manga)"])
        # Thiết lập giá trị cũ dựa trên self.read_right_to_left
        self.dir_combo.setCurrentIndex(1 if self.read_right_to_left else 0)
        self.dir_combo.currentIndexChanged.connect(self.on_direction_changed)
        config_bar.addWidget(self.dir_combo)
        
        config_bar.addStretch() # Đẩy các thành phần về bên trái
        layout.addLayout(config_bar)

        # --- Vùng hiển thị ảnh (Scroll Area) ---
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.canvas_container = QWidget()
        self.container_layout = QVBoxLayout(self.canvas_container)
        self.container_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas = MangaCanvas(self)
        self.container_layout.addWidget(self.canvas)
        self.scroll.setWidget(self.canvas_container)
        layout.addWidget(self.scroll)
        
        self.manual_btn = QPushButton("Khoanh vùng tay (Manual)")
        self.manual_btn.setCheckable(True) # Biến nút thành công tắc On/Off
        self.manual_btn.clicked.connect(self.toggle_manual_mode)
        config_bar.addWidget(self.manual_btn)

        # --- Bottom Buttons ---
        btns = QHBoxLayout()
        for t, f in [("Mở Ảnh", self.open_image), ("AI OCR", self.run_ocr), ("Nhập Bản Dịch", self.import_translation), 
                     ("Lưu Project", self.auto_save_project), ("Mở Project", self.load_project)]:
            b = QPushButton(t); b.clicked.connect(f); btns.addWidget(b)
        layout.addLayout(btns)

        self.statusBar = QStatusBar()
        self.setStatusBar(self.statusBar)

    def change_ocr_lang(self):
        selection = self.lang_combo.currentText()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if selection == "Nhật + Anh": self.current_langs = ['ja', 'en']
            else: self.current_langs = ['vi', 'en']
            self.reader = easyocr.Reader(self.current_langs, gpu=True)
            QMessageBox.information(self, "Thông báo", f"Đã chuyển sang model {selection}")
        except Exception as e: QMessageBox.critical(self, "Lỗi", str(e))
        finally: QApplication.restoreOverrideCursor()

    def save_undo(self):
        self.undo_stack.append([copy.deepcopy(b.to_dict()) for b in self.ocr_blocks])
        if len(self.undo_stack) > 50: self.undo_stack.pop(0)

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn Manga", "", "Ảnh (*.jpg *.png *.jpeg)")
        if path:
            self.image_path = path
            self.pixmap = QPixmap(path)
            self.zoom_factor = 1.0
            self.ocr_blocks = [] # Xóa dữ liệu cũ của ảnh trước
            
            # --- KHÔI PHỤC TỰ ĐỘNG LOAD JSON ---
            # Tìm file JSON có cùng tên với file ảnh
            json_auto_path = os.path.splitext(path)[0] + ".json"
            
            if os.path.exists(json_auto_path):
                try:
                    with open(json_auto_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    # Chuyển đổi dữ liệu dict từ JSON thành các đối tượng TextBlock
                    self.ocr_blocks = [TextBlock.from_dict(d) for d in data]
                    
                    # Sau khi nạp, hãy sắp xếp lại theo hướng đọc đang chọn
                    self.sort_blocks()
                    print(f"Đã tự động nạp dữ liệu từ: {os.path.basename(json_auto_path)}")
                except Exception as e:
                    print(f"Lỗi khi nạp file JSON tự động: {e}")
            
            self.update_display()


    def custom_grouping(self, detections, x_threshold=25, y_threshold=60):
        if not detections: return []
        # Sắp xếp các box từ trên xuống dưới
        detections.sort(key=lambda x: x[0][0][1])
        
        merged_groups = []
        used_indices = set()

        for i in range(len(detections)):
            if i in used_indices: continue
            current_group = [detections[i]]
            used_indices.add(i)
            
            changed = True
            while changed:
                changed = False
                for j in range(len(detections)):
                    if j in used_indices: continue
                    
                    box_j = detections[j][0]
                    last_box = current_group[-1][0]
                    
                    # Tính khoảng cách dọc (Y) và độ lệch ngang (X)
                    dist_y = box_j[0][1] - last_box[2][1]
                    center_x_j = (box_j[0][0] + box_j[1][0]) / 2
                    center_x_last = (last_box[0][0] + last_box[1][0]) / 2
                    dist_x = abs(center_x_j - center_x_last)

                    # Điều kiện gộp: Thẳng hàng dọc (X nhỏ) và gần nhau (Y nhỏ)
                    if dist_x < x_threshold and -10 < dist_y < y_threshold:
                        current_group.append(detections[j])
                        used_indices.add(j)
                        changed = True
            merged_groups.append(current_group)

        final_res = []
        for group in merged_groups:
            all_pts = [pt for b in group for pt in b[0]]
            xs = [p[0] for p in all_pts]; ys = [p[1] for p in all_pts]
            merged_box = [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]]
            # Với tiếng Nhật Manga, thường các ký tự đứng riêng lẻ, ta nối lại không cần khoảng trắng
            merged_text = "".join([b[1] for b in group])
            final_res.append((merged_box, merged_text))
        return final_res


    def sort_blocks(self):
        """
        HÀM SẮP XẾP DUY NHẤT:
        Tự động nhận diện hướng đọc dựa trên cấu hình người dùng.
        """
        if not self.ocr_blocks:
            return

        # Chia trang thành các 'dải' (bins) cao 50px để tránh lệch tọa độ nhẹ
        # Sắp xếp theo Y trước (từ trên xuống dưới)
        
        if hasattr(self, 'read_right_to_left') and self.read_right_to_left:
            # CHẾ ĐỘ MANGA: Phải -> Trái
            # Dùng -b.rect.x() để tọa độ X lớn hơn (bên phải hơn) được đứng trước
            self.ocr_blocks.sort(key=lambda b: (b.rect.y() // 50, -b.rect.x()))
            print("Đã sắp xếp theo thứ tự Manga (Phải qua Trái)")
        else:
            # CHẾ ĐỘ WEBTOON/ANH/VIỆT: Trái -> Phải
            # Dùng b.rect.x() mặc định
            self.ocr_blocks.sort(key=lambda b: (b.rect.y() // 50, b.rect.x()))
            print("Đã sắp xếp theo thứ tự Latinh (Trái qua Phải)")

    def run_ocr(self):
        if not self.pixmap: return
        self.save_undo()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        
        try:
            img_array = np.fromfile(self.image_path, np.uint8)
            img_cv = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            current_lang = self.lang_combo.currentText()
            
            self.ocr_blocks = []

            # --- TRƯỜNG HỢP 1: TIẾNG NHẬT ---
            if "Nhật" in current_lang:
                if self.bubble_detector:
                    results = self.bubble_detector.predict(img_cv, conf=0.3)
                    if results[0].boxes is not None:
                        boxes = results[0].boxes.xyxy.cpu().numpy()
                        for box in boxes:
                            x1, y1, x2, y2 = map(int, box)
                            roi = img_cv[y1:y2, x1:x2]
                            if roi.size > 0:
                                roi_pil = Image.fromarray(cv2.cvtColor(roi, cv2.COLOR_BGR2RGB))
                                text_val = self.manga_reader(roi_pil)
                                self.ocr_blocks.append(TextBlock(QRectF(x1, y1, x2-x1, y2-y1), text_val))
                else:
                    QMessageBox.warning(self, "Lỗi", "Model Nhật chưa được nạp!")

            # --- TRƯỜNG HỢP 2: TIẾNG ANH / VIỆT ---
            else:
                # THAY ĐỔI 1: Thay 'self.reader' bằng 'self.current_reader'
                # Vì bây giờ chúng ta nạp động vào biến current_reader dựa theo ComboBox
                if hasattr(self, 'current_reader') and self.current_reader:
                    res = self.current_reader.readtext(img_cv, paragraph=False, detail=1)
                    
                    for (bbox, text, prob) in res:
                        x = bbox[0][0]
                        y = bbox[0][1]
                        w = bbox[2][0] - x
                        h = bbox[2][1] - y
                        self.ocr_blocks.append(TextBlock(QRectF(x, y, w, h), text))
                else:
                    QMessageBox.warning(self, "Lỗi", "Bộ đọc OCR chưa sẵn sàng!")

            # THAY ĐỔI 2: Luôn chạy sort_blocks
            # Hàm này giờ đã thông minh hơn, tự nhìn vào hướng đọc (RTL) để sắp xếp
            if hasattr(self, 'sort_blocks'):
                self.sort_blocks()
            
            self.update_display()
            
        except Exception as e:
            QMessageBox.critical(self, "Lỗi OCR", f"Đã xảy ra lỗi: {str(e)}")
        finally:
            QApplication.restoreOverrideCursor()

    def update_display(self):
        if not self.pixmap: return
        img = self.pixmap.copy()
        painter = QPainter(img)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        
        for b in self.ocr_blocks:
            painter.save()
            center = b.rect.center()
            painter.translate(center)
            painter.rotate(b.angle)
            painter.translate(-center)
            
            if not b.background_transparent:
                painter.setBrush(QBrush(Qt.GlobalColor.white))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRect(b.rect)
            
            current_font_size = b.font_size if b.font_size else 12
            font = QFont(b.font_family, int(current_font_size))
            metrics = QFontMetrics(font)
            
            lines = []
            text_to_process = b.text if b.text else ""
            words = text_to_process.split()
            
            if len(words) <= 1 and len(text_to_process) > 3:
                curr = ""
                for char in text_to_process:
                    if metrics.horizontalAdvance(curr + char) < b.rect.width() - 10:
                        curr += char
                    else:
                        lines.append(curr); curr = char
                lines.append(curr)
            else:
                curr = ""
                for w in words:
                    if metrics.horizontalAdvance(curr + " " + w if curr else w) < b.rect.width() - 10:
                        curr = curr + " " + w if curr else w
                    else:
                        lines.append(curr); curr = w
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
                for j in range(b.glow_thickness, 0, -2):
                    c = QColor(b.glow_color); c.setAlpha(int(40 * (1 - j/b.glow_thickness)))
                    painter.strokePath(text_path, QPen(c, j + (b.outline_thickness if b.has_outline else 0), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

            if b.has_outline:
                painter.strokePath(text_path, QPen(b.outline_color, b.outline_thickness, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            
            painter.fillPath(text_path, QBrush(b.text_color))
            
            painter.setPen(QPen(QColor(0, 255, 0) if b.selected else QColor(255, 0, 0, 150), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(b.rect)
            painter.restore()
        
        painter.end()
        scaled = img.scaled(img.size() * self.zoom_factor, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.canvas.setPixmap(scaled)
        self.canvas.resize(scaled.size())


    def auto_save_project(self):
        if not self.image_path:
            QMessageBox.warning(self, "Chú ý", "Bạn chưa mở ảnh nào để lưu!")
            return
            
        # Lấy tên file gốc (bỏ đuôi .png/.jpg)
        base_path = os.path.splitext(self.image_path)[0]
        
        try:
            # 1. LƯU FILE JSON (Dành cho App)
            json_path = base_path + ".json"
            with open(json_path, 'w', encoding='utf-8') as f:
                # Chuyển đổi danh sách TextBlock thành dict để lưu
                json.dump([b.to_dict() for b in self.ocr_blocks], f, ensure_ascii=False, indent=2)
            
            # 2. LƯU FILE TXT (Dành cho người đọc/dịch)
            txt_path = base_path + ".txt"
            with open(txt_path, 'w', encoding='utf-8') as f:
                for b in self.ocr_blocks:
                    # Thay thế xuống dòng bằng khoảng cách để mỗi bong bóng nằm trên 1 dòng
                    clean_text = b.text.replace('\n', ' ').strip()
                    if clean_text:
                        f.write(clean_text + '\n')
            
            print(f"Đã lưu thành công: {os.path.basename(json_path)} và {os.path.basename(txt_path)}")
            # Thông báo cho người dùng
            # Thông báo lên thanh trạng thái trong 3000ms (3 giây)
            self.statusBar.showMessage(f"✅ Đã lưu: {os.path.basename(json_path)}", 3000)
            self.statusBar.setStyleSheet("color: green; font-weight: bold;")
            
        except Exception as e:
            QMessageBox.critical(self, "Lỗi Lưu File", f"Không thể lưu project: {str(e)}")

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
            self.save_undo()
            for i in range(min(len(lines), len(self.ocr_blocks))): self.ocr_blocks[i].text = lines[i]
            self.update_display()


    def open_edit_dialog(self, block):
        d = EditBlockDialog(block, self)
        
        # Kết nối sự kiện khi người dùng đổi Style trong ComboBox của Dialog
        def on_style_preset_changed():
            style_name = d.style_combo.currentText()
            all_styles = self.settings.value("saved_styles", {}, type=dict)
            s = all_styles.get(style_name)
            if s:
                # Áp dụng các thông số từ Style vào các ô nhập liệu trên Dialog
                d.font_combo.setCurrentFont(QFont(s["font_family"]))
                d.size_spin.setValue(s["font_size"])
                d.bg_combo.setCurrentIndex(1 if s["bg_transparent"] else 0)
                d.check_out.setChecked(s["has_outline"])
                d.spin_out.setValue(s["outline_thickness"])
                d.check_glow.setChecked(s["has_glow"])
                d.spin_glow_t.setValue(s["glow_thickness"])
                # Cập nhật màu sắc tạm thời vào biến block của Dialog
                d.block.text_color = QColor(s["text_color"])
                d.block.outline_color = QColor(s["outline_color"])
                d.block.glow_color = QColor(s["glow_color"])
        
        d.style_combo.currentTextChanged.connect(on_style_preset_changed)

        if d.exec():
            self.save_undo()
            # 1. Lưu nội dung văn bản
            block.text = d.text_edit.toPlainText()
            
            # 2. Lưu Style (Lấy từ các widget của Dialog)
            block.font_size = d.size_spin.value()
            block.font_family = d.font_combo.currentFont().family()
            block.background_transparent = (d.bg_combo.currentIndex() == 1)
            block.text_color = d.block.text_color
            
            # Outline
            block.has_outline = d.check_out.isChecked()
            block.outline_color = d.block.outline_color
            block.outline_thickness = d.spin_out.value()
            
            # Glow
            block.has_glow = d.check_glow.isChecked()
            block.glow_color = d.block.glow_color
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
        new_block.selected = True
        self.ocr_blocks.append(new_block)
        for b in sel: self.ocr_blocks.remove(b)
        self.update_display()

    def keyPressEvent(self, event):
        modifiers = event.modifiers()
        key = event.key()
        ctrl = modifiers & Qt.KeyboardModifier.ControlModifier
        shift = modifiers & Qt.KeyboardModifier.ShiftModifier

        # --- NHÓM CTRL + ... ---
        if ctrl:
            # Ctrl + A: Chọn tất cả
            if key == Qt.Key.Key_A:
                for b in self.ocr_blocks: b.selected = True
                self.update_display()
                return # Kết thúc hàm để tránh xử lý tiếp bên dưới

            # Ctrl + M: Bật/Tắt chế độ quét Manual
            elif key == Qt.Key.Key_M:
                is_active = not self.manual_btn.isChecked()
                self.manual_btn.setChecked(is_active)
                self.toggle_manual_mode(is_active)
                return

            # Ctrl + S: Lưu Project
            elif key == Qt.Key.Key_S:
                self.auto_save_project()
                return

            # Ctrl + Shift + O: Load Project JSON thủ công
            elif key == Qt.Key.Key_O and shift:
                self.load_project_manually()
                return

            # Ctrl + O: Mở ảnh mới
            elif key == Qt.Key.Key_O:
                self.open_image()
                return

            # Ctrl + Z: Hoàn tác
            elif key == Qt.Key.Key_Z:
                if self.undo_stack: 
                    self.ocr_blocks = [TextBlock.from_dict(d) for d in self.undo_stack.pop()]
                    self.update_display()
                return

        # --- NHÓM PHÍM ĐƠN ---
        # Phím G: Gom nhóm
        if key == Qt.Key.Key_G: 
            self.group_selected()
        
        # Phím Delete: Xóa
        elif key == Qt.Key.Key_Delete: 
            self.save_undo()
            self.ocr_blocks = [b for b in self.ocr_blocks if not b.selected]
            self.update_display()
            
        # Phím [ : Giảm cỡ chữ
        elif key == Qt.Key.Key_BracketLeft:
            self.save_undo()
            for b in self.ocr_blocks:
                if b.selected: b.font_size = max(1, b.font_size - 1)
            self.update_display()
            
        # Phím ] : Tăng cỡ chữ
        elif key == Qt.Key.Key_BracketRight:
            self.save_undo()
            for b in self.ocr_blocks:
                if b.selected: b.font_size += 1
            self.update_display()

    def wheelEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.zoom_factor *= (1.1 if event.angleDelta().y() > 0 else 0.9); self.update_display()

if __name__ == "__main__":
    app = QApplication(sys.argv); win = MangaEditorPro(); win.show(); sys.exit(app.exec())