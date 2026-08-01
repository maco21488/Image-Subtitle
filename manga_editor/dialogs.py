import copy
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLineEdit,
    QFontComboBox,
    QComboBox,
    QTextEdit,
    QGroupBox,
    QSpinBox,
    QCheckBox,
    QColorDialog,
    QMessageBox,
    QLabel,
    QInputDialog,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QGridLayout,
    QDialogButtonBox,
)
from PyQt6.QtGui import QFont, QColor
from PyQt6.QtCore import Qt


class EditBlockDialog(QDialog):
    def __init__(self, block, parent=None, display_lang_index=0):
        super().__init__(parent)
        self.setWindowTitle("Thiết lập Textbox")
        self.block = copy.deepcopy(block)
        self.parent_window = parent
        self.display_lang_index = display_lang_index

        layout = QVBoxLayout(self)
        form = QFormLayout()

        # Show text based on display language
        # Check for rich text (HTML) first, fallback to plain text
        html_text = block.html_text.get(display_lang_index) if hasattr(block, 'html_text') else None
        if html_text:
            initial_text = None  # will use HTML
        elif display_lang_index == 1 and len(block.translations) > 0:
            initial_text = block.translations[0]
        elif display_lang_index == 2 and len(block.translations) > 1:
            initial_text = block.translations[1]
        else:
            initial_text = block.text
        self.text_edit = QTextEdit()
        self.text_edit.setAcceptRichText(True)
        if html_text:
            self.text_edit.setHtml(html_text)
        elif initial_text is not None:
            self.text_edit.setPlainText(initial_text)
        label = ["Nội dung (Gốc):", "Nội dung (Dịch 1):", "Nội dung (Dịch 2):"][display_lang_index]
        form.addRow(label, self.text_edit)

        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self.font_combo.setCurrentFont(QFont(block.font_family))
        form.addRow("Font:", self.font_combo)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 500)
        self.size_spin.setValue(int(block.font_size))
        form.addRow("Cỡ chữ:", self.size_spin)

        self.bg_combo = QComboBox()
        self.bg_combo.addItems(["Nền Trắng", "Trong suốt", "Tùy chỉnh màu"])
        # Set initial index based on background settings
        if block.background_transparent:
            self.bg_combo.setCurrentIndex(1)  # Transparent
        elif block.background_color != QColor(255, 255, 255):  # Not default white
            self.bg_combo.setCurrentIndex(2)  # Custom color
        else:
            self.bg_combo.setCurrentIndex(0)  # White
        self.bg_combo.currentIndexChanged.connect(self.on_bg_type_changed)
        form.addRow("Nền:", self.bg_combo)

        # Background color and opacity controls
        self.bg_color_btn = QPushButton("Chọn màu nền")
        self.bg_color_btn.clicked.connect(self.pick_bg_color)
        self.bg_opacity_spin = QSpinBox()
        self.bg_opacity_spin.setRange(0, 100)
        self.bg_opacity_spin.setValue(int(block.background_opacity * 100))
        self.bg_opacity_spin.setSuffix("%")
        form.addRow("Màu nền:", self.bg_color_btn)
        form.addRow("Độ trong suốt nền:", self.bg_opacity_spin)

        self.mask_color_btn = QPushButton("Chọn màu mask")
        self.mask_color_btn.clicked.connect(self.pick_mask_color)
        self._refresh_mask_color_button()
        form.addRow("Màu mask:", self.mask_color_btn)

        # Text Render Mode
        self.text_render_mode_combo = QComboBox()
        self.text_render_mode_combo.addItems([
            "Luôn hiển thị (nằm trên mask)",
            "Chỉ ngoài mask (che phần trong)",
            "Chỉ trong mask (che phần ngoài)"
        ])
        mode = getattr(block, "text_render_mode", 0)
        self.text_render_mode_combo.setCurrentIndex(int(mode))
        form.addRow("Hiển thị:", self.text_render_mode_combo)

        # Shape controls
        self.shape_combo = QComboBox()
        self.shape_combo.addItems(["Hình chữ nhật", "Hình chữ nhật bo góc", "Hình elip"])
        shape_index = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(block.shape, 0)
        self.shape_combo.setCurrentIndex(shape_index)
        form.addRow("Hình dạng:", self.shape_combo)

        self.corner_radius_spin = QSpinBox()
        self.corner_radius_spin.setRange(0, 100)
        self.corner_radius_spin.setValue(block.corner_radius)
        form.addRow("Độ bo góc:", self.corner_radius_spin)

        style_group = QGroupBox("Style Presets")
        style_layout = QHBoxLayout()
        self.style_combo = QComboBox()
        try:
            styles = self.parent_window.settings.value("saved_styles", {}, type=dict)
        except AttributeError:
            styles = {}
        if styles:
            self.style_combo.addItems(styles.keys())
        else:
            self.style_combo.addItem("Chưa có style")

        btn_save_style = QPushButton("Lưu thành Style mới")
        btn_save_style.clicked.connect(self.save_this_style)

        btn_delete_style = QPushButton("Xóa Style")
        btn_delete_style.setStyleSheet("color: #e74c3c;")
        btn_delete_style.clicked.connect(self.delete_style)

        style_layout.addWidget(self.style_combo)
        style_layout.addWidget(btn_save_style)
        style_layout.addWidget(btn_delete_style)
        style_group.setLayout(style_layout)

        self.btn_txt_c = QPushButton("Màu Chữ")
        self.btn_txt_c.clicked.connect(lambda: self.pick("text"))
        self.check_out = QCheckBox("Bật viền (Stroke)")
        self.check_out.setChecked(block.has_outline)
        self.btn_out_c = QPushButton("Màu Viền")
        self.btn_out_c.clicked.connect(lambda: self.pick("out"))
        self.spin_out = QSpinBox()
        self.spin_out.setRange(1, 50)
        self.spin_out.setValue(block.outline_thickness)
        self.check_glow = QCheckBox("Bật Phát sáng (Glow)")
        self.check_glow.setChecked(block.has_glow)
        self.btn_glow_c = QPushButton("Màu Glow")
        self.btn_glow_c.clicked.connect(lambda: self.pick("glow"))
        self.spin_glow_t = QSpinBox()
        self.spin_glow_t.setRange(1, 100)
        self.spin_glow_t.setValue(block.glow_thickness)

        effect_form = QFormLayout()
        effect_form.addRow(self.btn_txt_c)
        effect_form.addRow(self.check_out)
        effect_form.addRow(self.btn_out_c)
        effect_form.addRow("Độ dày viền:", self.spin_out)
        effect_form.addRow(self.check_glow)
        effect_form.addRow(self.btn_glow_c)
        effect_form.addRow("Độ dày Glow:", self.spin_glow_t)

        form.addRow(style_group)
        form.addRow(effect_form)

        btns = QHBoxLayout()
        ok = QPushButton("Áp dụng")
        ok.clicked.connect(self.accept)
        btns.addWidget(ok)

        layout.addLayout(form)
        layout.addLayout(btns)

        self.style_combo.currentTextChanged.connect(self.on_style_preset_changed)
        
        # Initialize control states
        self.on_bg_type_changed(self.bg_combo.currentIndex())

    def save_this_style(self):
        if not hasattr(self.parent_window, "settings"):
            return
        current_name = self.style_combo.currentText()
        if current_name == "Chưa có style":
            current_name = ""

        name, ok = QInputDialog.getText(
            self,
            "Lưu Style",
            "Nhập tên Style (Trùng tên sẽ lưu đè):",
            QLineEdit.EchoMode.Normal,
            current_name,
        )
        if not ok or not name:
            return

        style_data = {
            "font_family": self.font_combo.currentFont().family(),
            "font_size": self.size_spin.value(),
            "vertical_text": bool(getattr(self.block, "vertical_text", False)),
            "h_align": getattr(self.block, "h_align", "center"),
            "v_align": getattr(self.block, "v_align", "center"),
            "font_bold": bool(getattr(self.block, "font_bold", False)),
            "font_italic": bool(getattr(self.block, "font_italic", False)),
            "font_underline": bool(getattr(self.block, "font_underline", False)),
            "warp_type": getattr(self.block, "warp_type", "none"),
            "warp_amount": int(getattr(self.block, "warp_amount", 0)),
            "text_color": self.block.text_color.name(),
            "bg_transparent": self.bg_combo.currentIndex() == 1,
            "background_color": self.block.background_color.name(),
            "background_opacity": self.bg_opacity_spin.value() / 100.0,
            "shape": self.block.shape,
            "corner_radius": self.corner_radius_spin.value(),
            "has_outline": self.check_out.isChecked(),
            "outline_color": self.block.outline_color.name(),
            "outline_thickness": self.spin_out.value(),
            "has_glow": self.check_glow.isChecked(),
            "glow_color": self.block.glow_color.name(),
            "glow_thickness": self.spin_glow_t.value(),
        }

        saved = self.parent_window.settings.value("saved_styles", {}, type=dict)
        saved[name] = style_data
        self.parent_window.settings.setValue("saved_styles", saved)
        self.style_combo.clear()
        self.style_combo.addItems(saved.keys())
        self.style_combo.setCurrentText(name)
        if hasattr(self.parent_window, "show_toast"):
            self.parent_window.show_toast(f"✨ Đã lưu style: {name}")

    def delete_style(self):
        if not hasattr(self.parent_window, "settings"):
            return
        name = self.style_combo.currentText()
        if name == "Chưa có style":
            return
        confirm = QMessageBox.question(
            self,
            "Xác nhận",
            f"Bạn có chắc muốn xóa style '{name}' không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        saved = self.parent_window.settings.value("saved_styles", {}, type=dict)
        saved.pop(name, None)
        self.parent_window.settings.setValue("saved_styles", saved)
        self.style_combo.clear()
        if saved:
            self.style_combo.addItems(saved.keys())
        else:
            self.style_combo.addItem("Chưa có style")
        if hasattr(self.parent_window, "show_toast"):
            self.parent_window.show_toast(f"🗑️ Đã xóa style: {name}", "#e67e22")

    def on_style_preset_changed(self):
        if not hasattr(self.parent_window, "settings"):
            return
        style_name = self.style_combo.currentText()
        styles = self.parent_window.settings.value("saved_styles", {}, type=dict)
        preset = styles.get(style_name)
        if not preset:
            return
        self.font_combo.setCurrentFont(QFont(preset["font_family"]))
        self.size_spin.setValue(preset["font_size"])
        
        # Update background settings
        bg_transparent = preset.get("bg_transparent", False)
        bg_color = preset.get("background_color", "#FFFFFF")
        if bg_transparent:
            self.bg_combo.setCurrentIndex(1)  # Transparent
        elif bg_color != "#FFFFFF":
            self.bg_combo.setCurrentIndex(2)  # Custom color
        else:
            self.bg_combo.setCurrentIndex(0)  # White
            
        self.bg_opacity_spin.setValue(int(preset.get("background_opacity", 1.0) * 100))
        
        # Update shape settings
        shape_index = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(preset.get("shape", "rectangle"), 0)
        self.shape_combo.setCurrentIndex(shape_index)
        self.corner_radius_spin.setValue(preset.get("corner_radius", 10))
        
        self.check_out.setChecked(preset["has_outline"])
        self.spin_out.setValue(preset["outline_thickness"])
        self.check_glow.setChecked(preset["has_glow"])
        self.spin_glow_t.setValue(preset["glow_thickness"])
        
        self.block.text_color = QColor(preset["text_color"])
        self.block.outline_color = QColor(preset["outline_color"])
        self.block.glow_color = QColor(preset["glow_color"])
        self.block.background_color = QColor(bg_color)
        self.block.h_align = preset.get("h_align", getattr(self.block, "h_align", "center"))
        self.block.v_align = preset.get("v_align", getattr(self.block, "v_align", "center"))
        self.block.font_bold = bool(preset.get("font_bold", getattr(self.block, "font_bold", False)))
        self.block.font_italic = bool(preset.get("font_italic", getattr(self.block, "font_italic", False)))
        self.block.font_underline = bool(preset.get("font_underline", getattr(self.block, "font_underline", False)))
        self.block.warp_type = preset.get("warp_type", getattr(self.block, "warp_type", "none"))
        self.block.warp_amount = int(preset.get("warp_amount", getattr(self.block, "warp_amount", 0)))
        
        # Update control states
        self.on_bg_type_changed(self.bg_combo.currentIndex())

    def pick(self, target):
        color = QColorDialog.getColor()
        if not color.isValid():
            return
        if target == "text":
            self.block.text_color = color
        elif target == "out":
            self.block.outline_color = color
        elif target == "glow":
            self.block.glow_color = color

    def pick_bg_color(self):
        color = QColorDialog.getColor(self.block.background_color)
        if color.isValid():
            self.block.background_color = color

    def _refresh_mask_color_button(self):
        color = QColor(getattr(self.block, "mask_fill_color", "#FFFFFF"))
        if not color.isValid():
            color = QColor("#FFFFFF")
        self.mask_color_btn.setText(color.name())
        self.mask_color_btn.setStyleSheet(
            f"background:{color.name()}; color:#000000; min-width:96px;"
        )

    def pick_mask_color(self):
        current = QColor(getattr(self.block, "mask_fill_color", "#FFFFFF"))
        if not current.isValid():
            current = QColor("#FFFFFF")
        color = QColorDialog.getColor(current, self, "Chọn màu mask")
        if color.isValid():
            self.block.mask_fill_color = color.name()
            self._refresh_mask_color_button()

    def on_bg_type_changed(self, index):
        """Enable/disable background controls based on selection"""
        if index == 2:  # Custom color
            self.bg_color_btn.setEnabled(True)
            self.bg_opacity_spin.setEnabled(True)
        else:  # White or Transparent
            self.bg_color_btn.setEnabled(False)
            self.bg_opacity_spin.setEnabled(False)

    def accept(self):
        # Update block properties from dialog controls
        text_value = self.text_edit.toPlainText()
        if self.display_lang_index == 0:
            self.block.text = text_value
        else:
            idx = self.display_lang_index - 1
            while len(self.block.translations) <= idx:
                self.block.translations.append("")
            self.block.translations[idx] = text_value
        self.block.font_family = self.font_combo.currentFont().family()
        self.block.font_size = self.size_spin.value()
        
        # Background settings
        bg_index = self.bg_combo.currentIndex()
        if bg_index == 0:  # White
            self.block.background_transparent = False
            self.block.background_color = QColor(255, 255, 255)
        elif bg_index == 1:  # Transparent
            self.block.background_transparent = True
        elif bg_index == 2:  # Custom color
            self.block.background_transparent = False
            # Keep the current background_color (set by pick_bg_color)
        
        self.block.background_opacity = self.bg_opacity_spin.value() / 100.0
        
        # Shape settings
        shape_map = {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}
        self.block.shape = shape_map.get(self.shape_combo.currentIndex(), "rectangle")
        self.block.corner_radius = self.corner_radius_spin.value()
        
        # Text color
        self.block.text_color = self.block.text_color
        
        # Outline
        self.block.has_outline = self.check_out.isChecked()
        self.block.outline_color = self.block.outline_color
        self.block.outline_thickness = self.spin_out.value()
        
        # Glow
        self.block.has_glow = self.check_glow.isChecked()
        self.block.glow_color = self.block.glow_color
        self.block.glow_thickness = self.spin_glow_t.value()

        # Text Render Mode
        self.block.text_render_mode = self.text_render_mode_combo.currentIndex()

        if not getattr(self.block, "mask_fill_color", None):
            self.block.mask_fill_color = "#FFFFFF"
        
        super().accept()


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Phím Tắt (Keyboard Shortcuts)")
        self.setModal(True)
        self.resize(600, 400)

        layout = QVBoxLayout(self)

        # Title
        title = QLabel("Danh sách phím tắt")
        title.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(title)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels(["Phím tắt", "Chức năng"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)

        # Add shortcuts
        shortcuts = [
            ("--- Tệp & Project ---", ""),
            ("Ctrl + O", "Mở ảnh mới"),
            ("Ctrl + Shift + O", "Mở project JSON"),
            ("Ctrl + S", "Lưu project"),
            ("Ctrl + Shift + S", "Xuất project tổng hợp (JSON + TXT)"),
            ("--- Chỉnh sửa ---", ""),
            ("Ctrl + Z", "Hoàn tác (Undo)"),
            ("Ctrl + Y", "Làm lại (Redo)"),
            ("Ctrl + A", "Chọn tất cả text boxes"),
            ("Ctrl + F", "Tìm kiếm văn bản"),
            ("Ctrl + H", "Tìm và thay thế văn bản"),
            ("G", "Gộp (merge) các text boxes đang chọn"),
            ("Delete", "Xóa các text boxes đang chọn"),
            ("← ↑ → ↓", "Di chuyển text box đang chọn từng 1px"),
            ("[", "Giảm cỡ chữ của text boxes đang chọn"),
            ("]", "Tăng cỡ chữ của text boxes đang chọn"),
            ("--- Hiển thị ---", ""),
            ("Ctrl + 0", "Hiển thị văn bản Gốc"),
            ("Ctrl + 1", "Hiển thị Dịch 1"),
            ("Ctrl + 2", "Hiển thị Dịch 2"),
            ("T", "Bật/Tắt hiển thị Text Box"),
            ("Ctrl + Wheel", "Zoom in/out"),
            ("--- Điều hướng trang ---", ""),
            ("PageUp", "Chuyển sang ảnh trước"),
            ("PageDown", "Chuyển sang ảnh sau"),
            ("Ctrl + PageUp", "Đẩy dữ liệu toàn bộ trang lùi về"),
            ("Ctrl + PageDown", "Đẩy dữ liệu toàn bộ trang tiến lên"),
            ("Ctrl + Shift + PageUp", "Đẩy dữ liệu từ trang hiện tại lùi về"),
            ("Ctrl + Shift + PageDown", "Đẩy dữ liệu từ trang hiện tại tiến lên"),
            ("--- OCR Thủ công ---", ""),
            ("Ctrl + M", "Bật/Tắt chế độ chọn vùng OCR thủ công"),
            ("M (giữ)", "Tạm thời bật OCR thủ công; nhả M để tắt"),
            ("--- Perspective Warp ---", ""),
            ("Ctrl + T", "Bật/Tắt Perspective Warp cho text box đang chọn"),
            ("--- Sửa Mask ---", ""),
            ("E", "Bật/Tắt chế độ sửa Mask"),
            ("X", "Đổi chế độ Vẽ ↔ Tẩy (trong chế độ sửa Mask)"),
            ("Enter", "Áp dụng & thoát chế độ sửa Mask"),
            ("Scroll (mask mode)", "Thay đổi cỡ brush"),
            ("--- Chuột ---", ""),
            ("Double-click", "Mở dialog chỉnh sửa text box"),
            ("RMB (mask mode)", "Tẩy mask tại vị trí chuột"),
            ("Right-click (canvas)", "Menu ngữ cảnh: Bring to Front / Send to Back"),
        ]

        self.table.setRowCount(len(shortcuts))
        for row, (key, desc) in enumerate(shortcuts):
            self.table.setItem(row, 0, QTableWidgetItem(key))
            self.table.setItem(row, 1, QTableWidgetItem(desc))

        layout.addWidget(self.table)

        # Close button
        close_btn = QPushButton("Đóng")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignCenter)


class FindReplaceDialog(QDialog):
    def __init__(self, app, replace_mode=False):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Tìm và Thay thế")
        self.setModal(False)
        self.resize(620, 320)

        root = QVBoxLayout(self)

        form_grid = QGridLayout()
        form_grid.addWidget(QLabel("Tìm:"), 0, 0)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("Nhập từ/cụm từ hoặc regex")
        form_grid.addWidget(self.find_edit, 0, 1)

        form_grid.addWidget(QLabel("Thay bằng:"), 1, 0)
        self.replace_edit = QLineEdit()
        form_grid.addWidget(self.replace_edit, 1, 1)
        root.addLayout(form_grid)

        row_opts = QHBoxLayout()
        self.opt_case = QCheckBox("Phân biệt hoa thường")
        self.opt_word = QCheckBox("Nguyên từ")
        self.opt_regex = QCheckBox("Regex")
        self.opt_wrap = QCheckBox("Lặp vòng")
        self.opt_wrap.setChecked(True)
        row_opts.addWidget(self.opt_case)
        row_opts.addWidget(self.opt_word)
        row_opts.addWidget(self.opt_regex)
        row_opts.addWidget(self.opt_wrap)
        row_opts.addStretch()
        root.addLayout(row_opts)

        row_scope = QHBoxLayout()
        row_scope.addWidget(QLabel("Phạm vi:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["Trang hiện tại", "Tất cả trang"])
        row_scope.addWidget(self.scope_combo)

        row_scope.addWidget(QLabel("Tìm trong:"))
        self.field_combo = QComboBox()
        self.field_combo.addItems(["Tất cả", "Gốc", "Dịch 1", "Dịch 2"])
        row_scope.addWidget(self.field_combo)
        row_scope.addStretch()
        root.addLayout(row_scope)

        row_btn_1 = QHBoxLayout()
        self.btn_find_next = QPushButton("Tìm tiếp")
        self.btn_find_prev = QPushButton("Tìm trước")
        self.btn_count = QPushButton("Đếm kết quả")
        row_btn_1.addWidget(self.btn_find_next)
        row_btn_1.addWidget(self.btn_find_prev)
        row_btn_1.addWidget(self.btn_count)
        row_btn_1.addStretch()
        root.addLayout(row_btn_1)

        row_btn_2 = QHBoxLayout()
        self.btn_replace = QPushButton("Thay thế")
        self.btn_replace_find = QPushButton("Thay & tìm tiếp")
        self.btn_replace_all = QPushButton("Thay tất cả")
        self.btn_close = QPushButton("Đóng")
        row_btn_2.addWidget(self.btn_replace)
        row_btn_2.addWidget(self.btn_replace_find)
        row_btn_2.addWidget(self.btn_replace_all)
        row_btn_2.addStretch()
        row_btn_2.addWidget(self.btn_close)
        root.addLayout(row_btn_2)

        self.status_label = QLabel("Sẵn sàng")
        self.status_label.setStyleSheet("color: #2c3e50;")
        root.addWidget(self.status_label)

        self.btn_find_next.clicked.connect(lambda: self.app._fr_find_next(prev=False))
        self.btn_find_prev.clicked.connect(lambda: self.app._fr_find_next(prev=True))
        self.btn_count.clicked.connect(self.app._fr_count_matches)
        self.btn_replace.clicked.connect(self.app._fr_replace_current)
        self.btn_replace_find.clicked.connect(self.app._fr_replace_and_find_next)
        self.btn_replace_all.clicked.connect(self.app._fr_replace_all)
        self.btn_close.clicked.connect(self.close)

        self.find_edit.returnPressed.connect(lambda: self.app._fr_find_next(prev=False))

        if replace_mode:
            self.replace_edit.setFocus()
        else:
            self.find_edit.setFocus()

    def set_replace_mode(self, enabled):
        self.replace_edit.setEnabled(enabled)
        self.btn_replace.setEnabled(enabled)
        self.btn_replace_find.setEnabled(enabled)
        self.btn_replace_all.setEnabled(enabled)

    def get_options(self):
        return {
            "keyword": self.find_edit.text(),
            "replacement": self.replace_edit.text(),
            "match_case": self.opt_case.isChecked(),
            "whole_word": self.opt_word.isChecked(),
            "use_regex": self.opt_regex.isChecked(),
            "wrap": self.opt_wrap.isChecked(),
            "all_pages": self.scope_combo.currentIndex() == 1,
            "field": self.field_combo.currentText(),
        }

    def set_status(self, text, color="#2c3e50"):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color};")

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QPushButton

class ReplaceFontDialog(QDialog):
    def __init__(self, used_fonts, available_fonts, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thay thế Font hệ thống")
        layout = QVBoxLayout(self)

        # Font nguồn (chỉ những font đang dùng trong project)
        layout.addWidget(QLabel("Font nguồn (đang sử dụng):"))
        self.combo_source = QComboBox()
        self.combo_source.addItems(used_fonts)
        layout.addWidget(self.combo_source)

        # Font đích (toàn bộ font máy tính)
        layout.addWidget(QLabel("Font đích (thay thế thành):"))
        self.combo_target = QComboBox()
        self.combo_target.addItems(available_fonts)
        # Kết nối sự kiện thay đổi font để preview
        self.combo_target.currentTextChanged.connect(self.update_preview)
        layout.addWidget(self.combo_target)

        # Vùng Preview
        layout.addWidget(QLabel("Xem trước (Preview):"))
        self.preview_label = QLabel("Manga OCR Text Preview 123!")
        self.preview_label.setStyleSheet("border: 1px solid #ccc; padding: 10px; background: white;")
        self.preview_label.setFixedHeight(60)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview_label)

        # Nút xác nhận
        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton("Thay thế")
        self.btn_ok.clicked.connect(self.accept)
        btn_layout.addWidget(self.btn_ok)
        layout.addLayout(btn_layout)
        
        # Chạy preview lần đầu
        self.update_preview(self.combo_target.currentText())

    def update_preview(self, font_family):
        font = QFont(font_family, 16)
        self.preview_label.setFont(font)

    def values(self):
        return {
            "source_font": self.combo_source.currentText(),
            "target_font": self.combo_target.currentText(),
            "all_pages": True # Mặc định thay thế toàn bộ
        }
    
# class ReplaceFontDialog(QDialog):
#     def __init__(self, used_fonts, available_fonts, parent=None):
#         super().__init__(parent)
#         self.setWindowTitle("Thay Font")
#         self.setModal(True)
#         self.resize(520, 220)

#         layout = QVBoxLayout(self)
#         form = QFormLayout()

#         self.source_combo = QComboBox()
#         self.source_combo.addItems(used_fonts)
#         form.addRow("Font nguồn:", self.source_combo)

#         self.target_combo = QComboBox()
#         self.target_combo.setEditable(True)
#         self.target_combo.addItems(available_fonts)
#         form.addRow("Font đích:", self.target_combo)

#         self.scope_combo = QComboBox()
#         self.scope_combo.addItems(["Trang hiện tại", "Tất cả trang"])
#         form.addRow("Phạm vi:", self.scope_combo)

#         self.info_label = QLabel("Thay tất cả block đang dùng font nguồn trong phạm vi đã chọn.")
#         self.info_label.setStyleSheet("color: #555;")

#         layout.addLayout(form)
#         layout.addWidget(self.info_label)

#         buttons = QDialogButtonBox(
#             QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
#             parent=self,
#         )
#         buttons.accepted.connect(self.accept)
#         buttons.rejected.connect(self.reject)
#         layout.addWidget(buttons)

#     def values(self):
#         return {
#             "source_font": self.source_combo.currentText().strip(),
#             "target_font": self.target_combo.currentText().strip(),
#             "all_pages": self.scope_combo.currentIndex() == 1,
#         }

    def accept(self):
        vals = self.values()
        if not vals["source_font"] or not vals["target_font"]:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn font nguồn và font đích.")
            return
        if vals["source_font"] == vals["target_font"]:
            QMessageBox.information(self, "Không thay đổi", "Font nguồn và font đích đang giống nhau.")
            return
        super().accept()


class ReplaceStyleDialog(QDialog):
    def __init__(self, style_names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thay Style")
        self.setModal(True)
        self.resize(520, 220)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.source_combo = QComboBox()
        self.source_combo.addItems(style_names)
        form.addRow("Style nguồn:", self.source_combo)

        self.target_combo = QComboBox()
        self.target_combo.addItems(style_names)
        form.addRow("Style đích:", self.target_combo)

        self.scope_combo = QComboBox()
        self.scope_combo.addItems(["Trang hiện tại", "Tất cả trang"])
        form.addRow("Phạm vi:", self.scope_combo)

        self.info_label = QLabel("Chỉ thay các block đang khớp style nguồn (font/cỡ/shape/outline/glow).")
        self.info_label.setStyleSheet("color: #555;")

        layout.addLayout(form)
        layout.addWidget(self.info_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return {
            "source_style": self.source_combo.currentText().strip(),
            "target_style": self.target_combo.currentText().strip(),
            "all_pages": self.scope_combo.currentIndex() == 1,
        }

    def accept(self):
        vals = self.values()
        if not vals["source_style"] or not vals["target_style"]:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng chọn style nguồn và style đích.")
            return
        if vals["source_style"] == vals["target_style"]:
            QMessageBox.information(self, "Không thay đổi", "Style nguồn và style đích đang giống nhau.")
            return
        super().accept()


class ApiKeyManagerDialog(QDialog):
    PROVIDER_MAP = {
        "Gemini": ("gemini_api_keys", "gemini_api_key"),
        "OpenAI (Cloud GPT)": ("openai_cloud_api_keys", "openai_cloud_api_key"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        self.setWindowTitle("Quản Lý API Keys")
        self.setModal(True)
        self.resize(560, 260)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.provider_combo = QComboBox()
        self.provider_combo.addItems(list(self.PROVIDER_MAP.keys()))
        self.provider_combo.currentTextChanged.connect(self._reload_keys)
        form.addRow("Provider:", self.provider_combo)

        self.key_combo = QComboBox()
        self.key_combo.setEditable(True)
        self.key_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.key_combo.lineEdit().setEchoMode(QLineEdit.EchoMode.Password)
        self.key_combo.lineEdit().setPlaceholderText("Dán API key tại đây")
        form.addRow("API Key:", self.key_combo)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.btn_save = QPushButton("Lưu key")
        self.btn_set_active = QPushButton("Đặt làm key hiện tại")
        self.btn_remove = QPushButton("Xóa key")
        self.btn_remove.setStyleSheet("color: #e74c3c;")
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_set_active)
        btn_row.addWidget(self.btn_remove)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #34495e;")
        layout.addWidget(self.status_label)

        close_row = QHBoxLayout()
        close_row.addStretch()
        self.btn_close = QPushButton("Đóng")
        close_row.addWidget(self.btn_close)
        layout.addLayout(close_row)

        self.btn_save.clicked.connect(self._save_key)
        self.btn_set_active.clicked.connect(self._set_active)
        self.btn_remove.clicked.connect(self._remove_key)
        self.btn_close.clicked.connect(self.accept)

        self._reload_keys()

    def _settings_names(self):
        return self.PROVIDER_MAP[self.provider_combo.currentText()]

    def _get_keys(self):
        list_name, _ = self._settings_names()
        keys = self.parent_window.settings.value(list_name, [], type=list) or []
        return [k for k in keys if isinstance(k, str) and k.strip()]

    def _set_keys(self, keys):
        list_name, _ = self._settings_names()
        self.parent_window.settings.setValue(list_name, keys[:20])

    def _get_active(self):
        _, active_name = self._settings_names()
        return (self.parent_window.settings.value(active_name, "") or "").strip()

    def _set_active_value(self, value):
        _, active_name = self._settings_names()
        self.parent_window.settings.setValue(active_name, value)

    def _reload_keys(self):
        keys = self._get_keys()
        active = self._get_active()
        self.key_combo.blockSignals(True)
        self.key_combo.clear()
        if keys:
            self.key_combo.addItems(keys)
        if active:
            if active not in keys:
                self.key_combo.addItem(active)
            self.key_combo.setCurrentText(active)
        self.key_combo.blockSignals(False)
        self._set_status(f"Đang có {len(keys)} key đã lưu")

    def _set_status(self, text, color="#34495e"):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color};")

    def _save_key(self):
        value = self.key_combo.currentText().strip()
        if not value:
            self._set_status("API key trống", "#e67e22")
            return
        keys = self._get_keys()
        if value in keys:
            keys.remove(value)
        keys.insert(0, value)
        self._set_keys(keys)
        self._set_active_value(value)
        self._reload_keys()
        self._set_status("Đã lưu key và đặt làm key hiện tại", "#2ecc71")

    def _set_active(self):
        value = self.key_combo.currentText().strip()
        if not value:
            self._set_status("API key trống", "#e67e22")
            return
        keys = self._get_keys()
        if value not in keys:
            keys.insert(0, value)
            self._set_keys(keys)
        self._set_active_value(value)
        self._reload_keys()
        self._set_status("Đã đổi key hiện tại", "#2ecc71")

    def _remove_key(self):
        value = self.key_combo.currentText().strip()
        if not value:
            return
        keys = self._get_keys()
        if value in keys:
            keys.remove(value)
            self._set_keys(keys)
        active = self._get_active()
        if active == value:
            self._set_active_value(keys[0] if keys else "")
        self._reload_keys()
        self._set_status("Đã xóa key", "#e67e22")
