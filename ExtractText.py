import sys
import os
import easyocr
import copy # Dùng để sao chép dữ liệu lịch sử
from PyQt6.QtWidgets import (QApplication, QMainWindow, QPushButton, QVBoxLayout, 
                             QHBoxLayout, QWidget, QFileDialog, QLabel, QScrollArea, QInputDialog)
from PyQt6.QtGui import QPixmap, QPainter, QPen, QFont, QColor, QBrush
from PyQt6.QtCore import Qt, QRect

class MangaOCRApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Manga OCR Editor Pro - Undo Support (Ctrl+Z)")
        self.setGeometry(100, 100, 1300, 900)
        
        self.reader = easyocr.Reader(['vi', 'en'])
        self.image_path = None
        self.ocr_data = [] 
        self.history = [] # Danh sách lưu lịch sử để Undo
        self.pixmap = None
        self.zoom_factor = 1.0

        self.initUI()

    def initUI(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout()

        self.scroll_area = QScrollArea()
        self.image_label = QLabel("HD: G: Gộp | Ctrl+Z: Hoàn tác | Del: Xóa | Double Click: Sửa")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        
        self.image_label.mousePressEvent = self.on_image_click
        self.image_label.mouseDoubleClickEvent = self.on_image_double_click
        
        self.scroll_area.setWidget(self.image_label)
        layout.addWidget(self.scroll_area, stretch=1)

        btn_layout = QHBoxLayout()
        self.btn_open = QPushButton("1. Mở Ảnh")
        self.btn_open.clicked.connect(self.open_image)
        self.btn_extract = QPushButton("2. Extract Thô")
        self.btn_extract.clicked.connect(self.extract_raw)
        self.btn_save = QPushButton("3. Lưu File")
        self.btn_save.clicked.connect(self.save_to_file)
        self.btn_load = QPushButton("4. Load Subtitle")
        self.btn_load.clicked.connect(self.load_subtitle)
        
        btn_layout.addWidget(self.btn_open)
        btn_layout.addWidget(self.btn_extract)
        btn_layout.addWidget(self.btn_save)
        btn_layout.addWidget(self.btn_load)
        
        self.info_label = QLabel("Lịch sử: 0 | Zoom: 100%")
        btn_layout.addWidget(self.info_label)
        
        layout.addLayout(btn_layout)
        main_widget.setLayout(layout)

    def save_history(self):
        """Lưu trạng thái hiện tại vào lịch sử trước khi thay đổi"""
        # Giới hạn lịch sử 20 bước để tránh tốn RAM
        if len(self.history) > 20:
            self.history.pop(0)
        # Deepcopy để copy giá trị thay vì copy tham chiếu
        self.history.append(copy.deepcopy(self.ocr_data))
        self.info_label.setText(f"Lịch sử: {len(self.history)} | Zoom: {int(self.zoom_factor*100)}%")

    def undo(self):
        """Khôi phục trạng thái trước đó"""
        if self.history:
            self.ocr_data = self.history.pop()
            self.info_label.setText(f"Lịch sử: {len(self.history)} | Zoom: {int(self.zoom_factor*100)}%")
            self.update_display()
        else:
            self.info_label.setText("Không còn gì để Undo!")

    def open_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn Manga", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            self.image_path = path
            self.pixmap = QPixmap(path)
            self.zoom_factor = 1.0
            self.ocr_data = []
            self.history = [] # Reset lịch sử khi mở ảnh mới
            self.update_display()

    def extract_raw(self):
        if not self.image_path: return
        self.save_history() # Lưu lại trạng thái trống trước khi extract
        results = self.reader.readtext(self.image_path)
        self.ocr_data = []
        for (bbox, text, prob) in results:
            tl, br = bbox[0], bbox[2]
            rect = QRect(int(tl[0]), int(tl[1]), int(br[0]-tl[0]), int(br[1]-tl[1]))
            self.ocr_data.append({'rect': rect, 'text': text, 'selected': False})
        self.update_display()

    def on_image_click(self, event):
        if not self.ocr_data: return
        real_x = int(event.pos().x() / self.zoom_factor)
        real_y = int(event.pos().y() / self.zoom_factor)
        for item in self.ocr_data:
            if item['rect'].contains(real_x, real_y):
                item['selected'] = not item['selected']
                break
        self.update_display()

    def on_image_double_click(self, event):
        real_x = int(event.pos().x() / self.zoom_factor)
        real_y = int(event.pos().y() / self.zoom_factor)
        for item in self.ocr_data:
            if item['rect'].contains(real_x, real_y):
                new_text, ok = QInputDialog.getMultiLineText(self, "Sửa Text", "Nội dung:", item['text'])
                if ok:
                    self.save_history() # Lưu trước khi sửa
                    item['text'] = new_text.strip()
                    self.update_display()
                break

    def keyPressEvent(self, event):
        # Ctrl + Z: Undo
        if event.key() == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.undo()

        # G: Gộp
        elif event.key() == Qt.Key.Key_G:
            selected = [i for i in self.ocr_data if i['selected']]
            if len(selected) < 2: return
            
            self.save_history() # Lưu trước khi gộp
            selected.sort(key=lambda x: x['rect'].y())
            new_rect = selected[0]['rect']
            texts = []
            for item in selected:
                new_rect = new_rect.united(item['rect'])
                texts.append(item['text'])
                self.ocr_data.remove(item)
            self.ocr_data.append({'rect': new_rect, 'text': " ".join(texts), 'selected': False})
            self.update_display()
            
        # Delete: Xóa
        elif event.key() == Qt.Key.Key_Delete:
            if any(i['selected'] for i in self.ocr_data):
                self.save_history() # Lưu trước khi xóa
                self.ocr_data = [i for i in self.ocr_data if not i['selected']]
                self.update_display()

    def wheelEvent(self, event):
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            self.zoom_factor *= (1.1 if delta > 0 else 0.9)
            self.zoom_factor = max(0.2, min(self.zoom_factor, 4.0))
            self.update_display()

    def save_to_file(self):
        if not self.image_path or not self.ocr_data: return
        fn = os.path.basename(self.image_path)
        self.ocr_data.sort(key=lambda x: (-x['rect'].right(), x['rect'].top()))
        with open(self.image_path + ".txt", "w", encoding="utf-8") as f:
            for item in self.ocr_data:
                r = item['rect']
                cx, cy = r.center().x(), r.center().y()
                f.write(f"{fn}\t{cx},{cy}\tMeiryo UI\t{r.width()}x{r.height()}\t{item['text']}\n")
        self.info_label.setText("Đã lưu file thành công!")

    def load_subtitle(self):
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file .txt", "", "Text Files (*.txt)")
        if not path: return
        self.save_history() # Lưu trạng thái cũ trước khi load cái mới đè lên
        self.ocr_data = []
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                parts = line.strip().split("\t")
                if len(parts) < 5: continue
                cx, cy = map(int, parts[1].split(','))
                w, h = map(int, parts[3].split('x'))
                rect = QRect(cx - w//2, cy - h//2, w, h)
                self.ocr_data.append({'rect': rect, 'text': parts[4], 'selected': False})
        self.update_display()

    def update_display(self):
        if not self.pixmap: return
        canvas = self.pixmap.copy()
        painter = QPainter(canvas)
        for item in self.ocr_data:
            r = item['rect']
            painter.setBrush(QBrush(QColor(255, 255, 255)))
            color = QColor(0, 255, 0) if item['selected'] else QColor(255, 0, 0)
            painter.setPen(QPen(color, 2))
            painter.drawRect(r)
            painter.setPen(QPen(QColor(0, 0, 0)))
            painter.setFont(QFont("Meiryo UI", 9))
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, item['text'])
        painter.end()
        new_w, new_h = int(canvas.width() * self.zoom_factor), int(canvas.height() * self.zoom_factor)
        scaled = canvas.scaled(new_w, new_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.image_label.setPixmap(scaled)
        self.image_label.resize(scaled.size())
        self.info_label.setText(f"Lịch sử: {len(self.history)} | Zoom: {int(self.zoom_factor*100)}%")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MangaOCRApp()
    window.show()
    sys.exit(app.exec())