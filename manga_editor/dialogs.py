from .i18n import tr, untr
import os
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
    QScrollArea,
    QWidget,
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QAbstractItemView,
    QStyle,
    QPlainTextEdit,
    QTextEdit,
)
from PyQt6.QtGui import QFont, QColor, QTextCursor, QPixmap, QIcon, QTextCharFormat
from PyQt6.QtCore import Qt, QSize, pyqtSignal

from .pdf_text_import import NEW_TEXTBOX
from .builtin_fonts import DEFAULT_FONT_FAMILY
from .image_io import load_pixmap

from .models import (
    TEXT_SLOT_LABELS,
    TRANSPARENT_MASK_COLOR,
    get_block_slot_text,
    normalize_mask_fill_color,
    text_index_from_qt,
)


class CbzCoverDialog(QDialog):
    def __init__(self, image_paths, parent=None, browse_directory=""):
        super().__init__(parent)
        self.setWindowTitle(tr("Chọn Cover CBZ"))
        self.resize(800, 580)
        self.browse_directory = browse_directory
        self._external_item = None

        layout = QVBoxLayout(self)
        browse_button = QPushButton(tr("Browse ảnh cover..."))
        browse_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        browse_button.clicked.connect(self._browse_cover)
        layout.addWidget(browse_button, alignment=Qt.AlignmentFlag.AlignLeft)

        self.page_list = QListWidget()
        self.page_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.page_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.page_list.setMovement(QListWidget.Movement.Static)
        self.page_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.page_list.setIconSize(QSize(120, 160))
        self.page_list.setGridSize(QSize(170, 210))
        self.page_list.setSpacing(4)
        self.page_list.setWordWrap(True)
        layout.addWidget(self.page_list)
        for index, path in enumerate(image_paths):
            item = self._make_item(path, f"Trang {index + 1}")
            item.setData(Qt.ItemDataRole.UserRole, {"cover_page_index": index, "cover_image_path": None})
            self.page_list.addItem(item)
        if self.page_list.count():
            self.page_list.setCurrentRow(0)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(tr("Kiểu xuất:")))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(tr("Ảnh gốc + file JSON (sửa tiếp được)"), False)
        self.mode_combo.addItem(tr("Ảnh đã render (như Xuất ảnh, không kèm text)"), True)
        mode_row.addWidget(self.mode_combo, 1)
        layout.addLayout(mode_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _make_item(self, path, label):
        pixmap = load_pixmap(path)
        thumbnail = pixmap.scaled(
            self.page_list.iconSize(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ) if not pixmap.isNull() else QPixmap()
        item = QListWidgetItem(QIcon(thumbnail), f"{label}\n{os.path.basename(path)}")
        item.setToolTip(path)
        return item

    def _browse_cover(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn ảnh cover"), self.browse_directory,
            "Images (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff)",
        )
        if path:
            self.set_external_cover(path)

    def set_external_cover(self, path):
        if load_pixmap(path).isNull():
            QMessageBox.warning(self, tr("Chọn Cover CBZ"), tr("Không đọc được ảnh cover."))
            return
        if self._external_item is not None:
            self.page_list.takeItem(self.page_list.row(self._external_item))
        item = self._make_item(path, tr("Cover ngoài"))
        item.setData(Qt.ItemDataRole.UserRole, {"cover_page_index": None, "cover_image_path": path})
        self._external_item = item
        self.page_list.insertItem(0, item)
        self.page_list.setCurrentItem(item)
        self.page_list.scrollToTop()
        self.browse_directory = os.path.dirname(path)

    def values(self):
        item = self.page_list.currentItem()
        values = dict(item.data(Qt.ItemDataRole.UserRole)) if item is not None else {}
        values["render_images"] = bool(self.mode_combo.currentData())
        return values


class EditBlockDialog(QDialog):
    CUSTOM_STYLE_NAME = "Custom"
    changed = pyqtSignal()  # any control changed; used by the reader's live-preview edit pane

    def __init__(self, block, parent=None, display_lang_index=0):
        super().__init__(parent)
        self.setWindowTitle(tr("Thiết lập Textbox"))
        self.block = copy.deepcopy(block)
        self.parent_window = parent
        self.display_lang_index = display_lang_index

        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        form = QFormLayout()
        content_layout.addLayout(form)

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
        self.text_edit.textChanged.connect(self.changed.emit)
        text_default_font = QFont(block.font_family, int(block.get_font_size(display_lang_index)))
        text_default_font.setBold(bool(getattr(block, "font_bold", False)))
        text_default_font.setItalic(bool(getattr(block, "font_italic", False)))
        text_default_font.setUnderline(bool(getattr(block, "font_underline", False)))
        self.text_edit.setFont(text_default_font)
        self.text_edit.document().setDefaultFont(text_default_font)
        if html_text:
            self.text_edit.setHtml(html_text)
        elif initial_text is not None:
            self.text_edit.setPlainText(initial_text)
        label = [tr("Nội dung (Gốc):"), tr("Nội dung (Dịch 1):"), tr("Nội dung (Dịch 2):")][display_lang_index]
        form.addRow(label, self.text_edit)

        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self._set_font_combo_family(block.font_family)
        form.addRow("Font:", self.font_combo)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(1, 500)
        self.size_spin.setValue(int(block.get_font_size(display_lang_index)))
        form.addRow(tr("Cỡ chữ:"), self.size_spin)

        self.vertical_text_check = QCheckBox(tr("Chữ dọc"))
        self.vertical_text_check.setChecked(bool(block.get_vertical_text(display_lang_index)))
        form.addRow(tr("Hướng chữ:"), self.vertical_text_check)

        font_style_layout = QHBoxLayout()
        self.bold_check = QCheckBox(tr("Đậm"))
        self.bold_check.setChecked(bool(getattr(block, "font_bold", False)))
        self.italic_check = QCheckBox(tr("Nghiêng"))
        self.italic_check.setChecked(bool(getattr(block, "font_italic", False)))
        self.underline_check = QCheckBox(tr("Gạch chân"))
        self.underline_check.setChecked(bool(getattr(block, "font_underline", False)))
        font_style_layout.addWidget(self.bold_check)
        font_style_layout.addWidget(self.italic_check)
        font_style_layout.addWidget(self.underline_check)
        form.addRow(tr("Kiểu chữ:"), font_style_layout)

        self.bg_combo = QComboBox()
        self.bg_combo.addItems([tr("Nền Trắng"), tr("Trong suốt"), tr("Tùy chỉnh màu")])
        # Set initial index based on background settings
        if block.background_transparent:
            self.bg_combo.setCurrentIndex(1)  # Transparent
        elif block.background_color != QColor(255, 255, 255):  # Not default white
            self.bg_combo.setCurrentIndex(2)  # Custom color
        else:
            self.bg_combo.setCurrentIndex(0)  # White
        self.bg_combo.currentIndexChanged.connect(self.on_bg_type_changed)
        form.addRow(tr("Nền:"), self.bg_combo)

        # Background color and opacity controls
        self.bg_color_btn = QPushButton(tr("Chọn màu nền"))
        self.bg_color_btn.clicked.connect(self.pick_bg_color)
        self.bg_opacity_spin = QSpinBox()
        self.bg_opacity_spin.setRange(0, 100)
        self.bg_opacity_spin.setValue(int(block.background_opacity * 100))
        self.bg_opacity_spin.setSuffix("%")
        form.addRow(tr("Màu nền:"), self.bg_color_btn)
        form.addRow(tr("Độ trong suốt nền:"), self.bg_opacity_spin)

        self.mask_color_btn = QPushButton(tr("Chọn màu mask"))
        self.mask_color_btn.clicked.connect(self.pick_mask_color)
        self._staged_mask_fill_color = getattr(block, "mask_fill_color", "#FFFFFF")
        self._refresh_mask_color_button()
        form.addRow(tr("Màu mask:"), self.mask_color_btn)

        # Text Render Mode
        self.text_render_mode_combo = QComboBox()
        self.text_render_mode_combo.addItems([
            tr("Luôn hiển thị (nằm trên mask)"),
            tr("Chỉ ngoài mask (che phần trong)"),
            tr("Chỉ trong mask (che phần ngoài)")
        ])
        mode = getattr(block, "text_render_mode", 0)
        self.text_render_mode_combo.setCurrentIndex(int(mode))
        form.addRow(tr("Hiển thị:"), self.text_render_mode_combo)

        self.h_align_combo = QComboBox()
        self.h_align_combo.addItem(tr("Trái"), "left")
        self.h_align_combo.addItem(tr("Giữa"), "center")
        self.h_align_combo.addItem(tr("Phải"), "right")
        current_h = getattr(block, "h_align", "center")
        self.h_align_combo.setCurrentIndex({"left": 0, "center": 1, "right": 2}.get(current_h, 1))
        form.addRow(tr("Căn ngang:"), self.h_align_combo)

        self.v_align_combo = QComboBox()
        self.v_align_combo.addItem(tr("Trên"), "top")
        self.v_align_combo.addItem(tr("Giữa"), "center")
        self.v_align_combo.addItem(tr("Dưới"), "bottom")
        current_v = getattr(block, "v_align", "center")
        self.v_align_combo.setCurrentIndex({"top": 0, "center": 1, "bottom": 2}.get(current_v, 1))
        form.addRow(tr("Căn dọc:"), self.v_align_combo)

        self.warp_type_combo = QComboBox()
        self.warp_type_combo.addItem(tr("Không"), "none")
        self.warp_type_combo.addItem("Arc", "arc")
        self.warp_type_combo.addItem("Flag", "flag")
        self.warp_type_combo.addItem("Wave", "wave")
        self.warp_type_combo.addItem("Bulge", "bulge")
        self.warp_type_combo.addItem("Twist", "twist")
        current_warp = getattr(block, "warp_type", "none")
        self.warp_type_combo.setCurrentIndex({"none": 0, "arc": 1, "flag": 2, "wave": 3, "bulge": 4, "twist": 5}.get(current_warp, 0))
        form.addRow(tr("Hiệu ứng warp:"), self.warp_type_combo)

        self.warp_amount_spin = QSpinBox()
        self.warp_amount_spin.setRange(0, 200)
        self.warp_amount_spin.setValue(int(getattr(block, "warp_amount", 0)))
        self.warp_amount_spin.setSuffix(" %")
        form.addRow(tr("Cường độ warp:"), self.warp_amount_spin)

        # Shape controls
        self.shape_combo = QComboBox()
        self.shape_combo.addItems([tr("Hình chữ nhật"), tr("Hình chữ nhật bo góc"), tr("Hình elip")])
        shape_index = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(block.shape, 0)
        self.shape_combo.setCurrentIndex(shape_index)
        form.addRow(tr("Hình dạng:"), self.shape_combo)

        self.corner_radius_spin = QSpinBox()
        self.corner_radius_spin.setRange(0, 100)
        self.corner_radius_spin.setValue(block.corner_radius)
        form.addRow(tr("Độ bo góc:"), self.corner_radius_spin)

        style_group = QGroupBox("Style Presets")
        style_layout = QHBoxLayout()
        self.style_combo = QComboBox()
        self.style_combo.blockSignals(True)
        try:
            styles = self.parent_window.settings.value("saved_styles", {}, type=dict)
        except AttributeError:
            styles = {}
        self.style_combo.addItem(self.CUSTOM_STYLE_NAME)
        self.style_combo.addItems(styles.keys())

        btn_save_style = QPushButton(tr("Lưu thành Style mới"))
        btn_save_style.clicked.connect(self.save_this_style)

        btn_delete_style = QPushButton(tr("Xóa Style"))
        btn_delete_style.setStyleSheet("color: #e74c3c;")
        btn_delete_style.clicked.connect(self.delete_style)

        style_layout.addWidget(self.style_combo)
        style_layout.addWidget(btn_save_style)
        style_layout.addWidget(btn_delete_style)
        style_group.setLayout(style_layout)

        self.btn_txt_c = QPushButton(tr("Màu Chữ"))
        self.btn_txt_c.clicked.connect(lambda: self.pick("text"))
        self.check_out = QCheckBox(tr("Bật viền (Stroke)"))
        self.check_out.setChecked(block.has_outline)
        self.btn_out_c = QPushButton(tr("Màu Viền"))
        self.btn_out_c.clicked.connect(lambda: self.pick("out"))
        self.spin_out = QSpinBox()
        self.spin_out.setRange(1, 50)
        self.spin_out.setValue(block.outline_thickness)
        self.check_glow = QCheckBox(tr("Bật Phát sáng (Glow)"))
        self.check_glow.setChecked(block.has_glow)
        self.btn_glow_c = QPushButton(tr("Màu Glow"))
        self.btn_glow_c.clicked.connect(lambda: self.pick("glow"))
        self.spin_glow_t = QSpinBox()
        self.spin_glow_t.setRange(1, 100)
        self.spin_glow_t.setValue(block.glow_thickness)

        effect_form = QFormLayout()
        effect_form.addRow(self.btn_txt_c)
        effect_form.addRow(self.check_out)
        effect_form.addRow(self.btn_out_c)
        effect_form.addRow(tr("Độ dày viền:"), self.spin_out)
        effect_form.addRow(self.check_glow)
        effect_form.addRow(self.btn_glow_c)
        effect_form.addRow(tr("Độ dày Glow:"), self.spin_glow_t)

        form.addRow(style_group)
        form.addRow(effect_form)

        btns = QHBoxLayout()
        ok = QPushButton(tr("Áp dụng"))
        ok.clicked.connect(self.accept)
        btns.addWidget(ok)

        content_layout.addLayout(btns)

        scroll.setWidget(content)
        layout.addWidget(scroll)

        self._refresh_style_color_buttons()
        self.style_combo.blockSignals(False)
        self.style_combo.currentTextChanged.connect(self.on_style_preset_changed)
        self._sync_style_combo_to_controls(styles)
        self._connect_style_control_changes()
        self.resize(620, 520)
        self.setMinimumSize(620, 520)
        
        # Initialize control states
        self.on_bg_type_changed(self.bg_combo.currentIndex())

    def save_this_style(self):
        if not hasattr(self.parent_window, "settings"):
            return
        current_name = self.style_combo.currentText()
        if current_name == self.CUSTOM_STYLE_NAME:
            current_name = ""

        name, ok = QInputDialog.getText(
            self,
            tr("Lưu Style"),
            tr("Nhập tên Style (Trùng tên sẽ lưu đè):"),
            QLineEdit.EchoMode.Normal,
            current_name,
        )
        if not ok or not name:
            return

        style_data = self._control_style_data()

        saved = self.parent_window.settings.value("saved_styles", {}, type=dict)
        saved[name] = style_data
        self.parent_window.settings.setValue("saved_styles", saved)
        self.style_combo.blockSignals(True)
        self.style_combo.clear()
        self.style_combo.addItem(self.CUSTOM_STYLE_NAME)
        self.style_combo.addItems(saved.keys())
        self.style_combo.setCurrentText(name)
        self.style_combo.blockSignals(False)
        if hasattr(self.parent_window, "show_toast"):
            self.parent_window.show_toast(tr("✨ Đã lưu style: {0}").format(name))

    def delete_style(self):
        if not hasattr(self.parent_window, "settings"):
            return
        name = self.style_combo.currentText()
        if name == self.CUSTOM_STYLE_NAME:
            return
        confirm = QMessageBox.question(
            self,
            tr("Xác nhận"),
            tr("Bạn có chắc muốn xóa style '{0}' không?").format(name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        saved = self.parent_window.settings.value("saved_styles", {}, type=dict)
        saved.pop(name, None)
        self.parent_window.settings.setValue("saved_styles", saved)
        self.style_combo.blockSignals(True)
        self.style_combo.clear()
        self.style_combo.addItem(self.CUSTOM_STYLE_NAME)
        self.style_combo.addItems(saved.keys())
        self.style_combo.setCurrentText(self.CUSTOM_STYLE_NAME)
        self.style_combo.blockSignals(False)
        if hasattr(self.parent_window, "show_toast"):
            self.parent_window.show_toast(tr("🗑️ Đã xóa style: {0}").format(name), "#e67e22")

    def _control_style_data(self):
        bg_index = self.bg_combo.currentIndex()
        background_color = QColor(255, 255, 255) if bg_index == 0 else self.block.background_color
        return {
            "font_family": self.font_combo.currentFont().family(),
            "font_size": self.size_spin.value(),
            "vertical_text": self.vertical_text_check.isChecked(),
            "h_align": self.h_align_combo.currentData(),
            "v_align": self.v_align_combo.currentData(),
            "font_bold": self.bold_check.isChecked(),
            "font_italic": self.italic_check.isChecked(),
            "font_underline": self.underline_check.isChecked(),
            "warp_type": self.warp_type_combo.currentData(),
            "warp_amount": self.warp_amount_spin.value(),
            "text_color": self.block.text_color.name(),
            "bg_transparent": bg_index == 1,
            "background_color": background_color.name(),
            "background_opacity": self.bg_opacity_spin.value() / 100.0,
            "mask_fill_color": normalize_mask_fill_color(self._staged_mask_fill_color),
            "text_render_mode": self.text_render_mode_combo.currentIndex(),
            "shape": {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}.get(
                self.shape_combo.currentIndex(), "rectangle"
            ),
            "corner_radius": self.corner_radius_spin.value(),
            "has_outline": self.check_out.isChecked(),
            "outline_color": self.block.outline_color.name(),
            "outline_thickness": self.spin_out.value(),
            "has_glow": self.check_glow.isChecked(),
            "glow_color": self.block.glow_color.name(),
            "glow_thickness": self.spin_glow_t.value(),
        }

    def _normalized_preset_data(self, preset):
        defaults = {
            "font_family": DEFAULT_FONT_FAMILY,
            "font_size": 12,
            "vertical_text": False,
            "h_align": "center",
            "v_align": "center",
            "font_bold": False,
            "font_italic": False,
            "font_underline": False,
            "warp_type": "none",
            "warp_amount": 0,
            "text_color": "#000000",
            "bg_transparent": True,
            "background_color": "#ffffff",
            "background_opacity": 1.0,
            "mask_fill_color": "#ffffff",
            "text_render_mode": 0,
            "shape": "rectangle",
            "corner_radius": 10,
            "has_outline": True,
            "outline_color": "#ffffff",
            "outline_thickness": 4,
            "has_glow": False,
            "glow_color": "#ffffff",
            "glow_thickness": 10,
        }
        defaults.update(preset or {})
        defaults["mask_fill_color"] = normalize_mask_fill_color(defaults["mask_fill_color"])
        return defaults

    def _preset_matches_controls(self, preset):
        current = self._control_style_data()
        normalized = self._normalized_preset_data(preset)
        for key, current_value in current.items():
            preset_value = normalized[key]
            if key.endswith("color"):
                preset_value = QColor(preset_value).name()
            elif isinstance(current_value, bool):
                preset_value = bool(preset_value)
            elif isinstance(current_value, int):
                preset_value = int(preset_value)
            elif isinstance(current_value, float):
                preset_value = round(float(preset_value), 4)
                current_value = round(current_value, 4)
            if current_value != preset_value:
                return False
        return True

    def _sync_style_combo_to_controls(self, styles=None):
        if styles is None:
            styles = self.parent_window.settings.value("saved_styles", {}, type=dict)
        matched_name = next(
            (name for name, preset in styles.items() if self._preset_matches_controls(preset)),
            self.CUSTOM_STYLE_NAME,
        )
        self.style_combo.blockSignals(True)
        self.style_combo.setCurrentText(matched_name)
        self.style_combo.blockSignals(False)

    def _mark_style_custom(self, *args):
        if getattr(self, "_applying_style_preset", False):
            return
        self.style_combo.blockSignals(True)
        self.style_combo.setCurrentText(self.CUSTOM_STYLE_NAME)
        self.style_combo.blockSignals(False)
        self.changed.emit()

    def _connect_style_control_changes(self):
        combos = (
            self.font_combo,
            self.bg_combo,
            self.text_render_mode_combo,
            self.h_align_combo,
            self.v_align_combo,
            self.warp_type_combo,
            self.shape_combo,
        )
        spins = (
            self.size_spin,
            self.bg_opacity_spin,
            self.warp_amount_spin,
            self.corner_radius_spin,
            self.spin_out,
            self.spin_glow_t,
        )
        checks = (
            self.vertical_text_check,
            self.bold_check,
            self.italic_check,
            self.underline_check,
            self.check_out,
            self.check_glow,
        )
        for combo in combos:
            combo.currentIndexChanged.connect(self._mark_style_custom)
        for spin in spins:
            spin.valueChanged.connect(self._mark_style_custom)
        for check in checks:
            check.toggled.connect(self._mark_style_custom)

    def _refresh_style_color_buttons(self):
        colors = (
            (self.btn_txt_c, tr("Màu Chữ"), self.block.text_color),
            (self.btn_out_c, tr("Màu Viền"), self.block.outline_color),
            (self.btn_glow_c, tr("Màu Glow"), self.block.glow_color),
            (self.bg_color_btn, tr("Màu nền"), self.block.background_color),
        )
        for button, label, color in colors:
            color = QColor(color)
            button.setText(f"{label}: {color.name()}")

    def on_style_preset_changed(self):
        if not hasattr(self.parent_window, "settings"):
            return
        style_name = self.style_combo.currentText()
        styles = self.parent_window.settings.value("saved_styles", {}, type=dict)
        preset = styles.get(style_name)
        if not preset:
            return
        preset = self._normalized_preset_data(preset)
        self._applying_style_preset = True
        self._set_font_combo_family(preset["font_family"])
        if bool(preset.get("apply_font_size", True)):
            self.size_spin.setValue(int(preset["font_size"]))
        self.vertical_text_check.setChecked(bool(preset["vertical_text"]))
        self.bold_check.setChecked(bool(preset["font_bold"]))
        self.italic_check.setChecked(bool(preset["font_italic"]))
        self.underline_check.setChecked(bool(preset["font_underline"]))
        self.text_render_mode_combo.setCurrentIndex(int(preset["text_render_mode"]))
        
        # Update background settings
        bg_transparent = bool(preset["bg_transparent"])
        bg_color = preset["background_color"]
        if bg_transparent:
            self.bg_combo.setCurrentIndex(1)  # Transparent
        elif bg_color != "#FFFFFF":
            self.bg_combo.setCurrentIndex(2)  # Custom color
        else:
            self.bg_combo.setCurrentIndex(0)  # White
            
        self.bg_opacity_spin.setValue(int(round(float(preset["background_opacity"]) * 100)))
        
        # Update shape settings
        shape_index = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(preset["shape"], 0)
        self.shape_combo.setCurrentIndex(shape_index)
        self.corner_radius_spin.setValue(int(preset["corner_radius"]))
        
        self.check_out.setChecked(bool(preset["has_outline"]))
        self.spin_out.setValue(int(preset["outline_thickness"]))
        self.check_glow.setChecked(bool(preset["has_glow"]))
        self.spin_glow_t.setValue(int(preset["glow_thickness"]))
        
        self.block.text_color = QColor(preset["text_color"])
        self.block.outline_color = QColor(preset["outline_color"])
        self.block.glow_color = QColor(preset["glow_color"])
        self.block.background_color = QColor(bg_color)
        self._staged_mask_fill_color = preset["mask_fill_color"]

        self.h_align_combo.setCurrentIndex({"left": 0, "center": 1, "right": 2}.get(preset["h_align"], 1))
        self.v_align_combo.setCurrentIndex({"top": 0, "center": 1, "bottom": 2}.get(preset["v_align"], 1))
        self.warp_type_combo.setCurrentIndex({"none": 0, "arc": 1, "flag": 2, "wave": 3, "bulge": 4, "twist": 5}.get(preset["warp_type"], 0))
        self.warp_amount_spin.setValue(int(preset["warp_amount"]))
        
        self._refresh_style_color_buttons()
        self._refresh_mask_color_button()
        self.on_bg_type_changed(self.bg_combo.currentIndex())
        self._applying_style_preset = False
        self.changed.emit()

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
        self._refresh_style_color_buttons()
        self._mark_style_custom()

    def pick_bg_color(self):
        color = QColorDialog.getColor(self.block.background_color)
        if color.isValid():
            self.block.background_color = color
            self._refresh_style_color_buttons()
            self._mark_style_custom()

    def _refresh_mask_color_button(self):
        normalized = normalize_mask_fill_color(
            getattr(self, "_staged_mask_fill_color", "#FFFFFF")
        )
        if normalized == TRANSPARENT_MASK_COLOR:
            self.mask_color_btn.setText("Transparent")
            self.mask_color_btn.setStyleSheet(
                "background:transparent; color:#dcdcdc; min-width:96px;"
            )
            return
        color = QColor(normalized)
        if not color.isValid():
            color = QColor("#FFFFFF")
        self.mask_color_btn.setText(color.name())
        self.mask_color_btn.setStyleSheet(
            f"background:{color.name()}; color:#000000; min-width:96px;"
        )

    def pick_mask_color(self):
        normalized = normalize_mask_fill_color(
            getattr(self, "_staged_mask_fill_color", "#FFFFFF")
        )
        current = (
            QColor(0, 0, 0, 0)
            if normalized == TRANSPARENT_MASK_COLOR
            else QColor(normalized)
        )
        if not current.isValid():
            current = QColor("#FFFFFF")
        color = QColorDialog.getColor(
            current,
            self,
            tr("Chọn màu mask (Alpha 0 = transparent)"),
            QColorDialog.ColorDialogOption.ShowAlphaChannel,
        )
        if color.isValid():
            self._staged_mask_fill_color = (
                TRANSPARENT_MASK_COLOR if color.alpha() == 0 else color.name()
            )
            self._refresh_mask_color_button()
            self._mark_style_custom()

    def _set_font_combo_family(self, family):
        family = (family or "").strip()
        if not family:
            return
        installed = family in QFontDatabase.families()
        idx = self.font_combo.findText(family)
        if idx < 0:
            # A font this computer lacks still shows (and keeps) its name instead of silently becoming another font.
            self.font_combo.insertItem(0, family)
            idx = 0
        self.font_combo.setCurrentIndex(idx)
        if installed:
            self.font_combo.setCurrentFont(QFont(family))

    def on_bg_type_changed(self, index):
        """Enable/disable background controls based on selection"""
        if index == 2:  # Custom color
            self.bg_color_btn.setEnabled(True)
            self.bg_opacity_spin.setEnabled(True)
        else:  # White or Transparent
            self.bg_color_btn.setEnabled(False)
            self.bg_opacity_spin.setEnabled(False)

    def accept(self):
        self.apply_to_block()
        super().accept()

    def apply_to_block(self):
        """Write every control into self.block (also used for live preview)."""
        cursor = self.text_edit.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = cursor.charFormat()
        fmt.setFontFamilies([self.font_combo.currentFont().family()])
        fmt.setFontPointSize(float(self.size_spin.value()))
        fmt.setFontWeight(QFont.Weight.Bold if self.bold_check.isChecked() else QFont.Weight.Normal)
        fmt.setFontItalic(self.italic_check.isChecked())
        fmt.setFontUnderline(self.underline_check.isChecked())
        cursor.mergeCharFormat(fmt)
        block_format = cursor.blockFormat()
        block_format.setAlignment({
            "left": Qt.AlignmentFlag.AlignLeft,
            "center": Qt.AlignmentFlag.AlignCenter,
            "right": Qt.AlignmentFlag.AlignRight,
            "justify": Qt.AlignmentFlag.AlignJustify,
        }.get(self.h_align_combo.currentData(), Qt.AlignmentFlag.AlignCenter))
        cursor.mergeBlockFormat(block_format)
        self.text_edit.document().setDefaultFont(
            QFont(self.font_combo.currentFont().family(), self.size_spin.value())
        )

        text_value = self.text_edit.toPlainText()
        if self.display_lang_index == 0:
            self.block.text = text_value
        else:
            idx = self.display_lang_index - 1
            while len(self.block.translations) <= idx:
                self.block.translations.append("")
            self.block.translations[idx] = text_value
        self.block.font_family = self.font_combo.currentFont().family()
        self.block.set_font_size(self.display_lang_index, self.size_spin.value())
        self.block.set_vertical_text(self.display_lang_index, self.vertical_text_check.isChecked())
        self.block.font_bold = self.bold_check.isChecked()
        self.block.font_italic = self.italic_check.isChecked()
        self.block.font_underline = self.underline_check.isChecked()
        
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
        self.block.h_align = self.h_align_combo.currentData()
        self.block.v_align = self.v_align_combo.currentData()
        self.block.warp_type = self.warp_type_combo.currentData()
        self.block.warp_amount = self.warp_amount_spin.value()

        staged_mask_color = getattr(self, "_staged_mask_fill_color", None)
        if staged_mask_color:
            self.block.mask_fill_color = staged_mask_color
        elif not getattr(self.block, "mask_fill_color", None):
            self.block.mask_fill_color = "#FFFFFF"
        


class SplitTextBoxDialog(QDialog):
    """Choose how one text box is cut into two that keep sharing the same mask."""

    SIDES = (
        (tr("Cắt dọc - phần đầu ở bên phải"), "vertical", "right"),
        (tr("Cắt dọc - phần đầu ở bên trái"), "vertical", "left"),
        (tr("Cắt ngang - phần đầu ở trên"), "horizontal", "top"),
        (tr("Cắt ngang - phần đầu ở dưới"), "horizontal", "bottom"),
    )

    def __init__(self, block, parent=None, read_right_to_left=True):
        super().__init__(parent)
        self.setWindowTitle(tr("Tách textbox"))
        self.resize(640, 600)
        self.editors = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("Click vào nơi cần cắt trong từng cột văn bản. Chữ tô vàng sẽ chuyển sang textbox mới; hai textbox vẫn dùng chung một mask.")
        ))

        form = QFormLayout()
        self.side_combo = QComboBox()
        for label, _, _ in self.SIDES:
            self.side_combo.addItem(label)
        wide = block.rect.width() >= block.rect.height() * 0.8
        default_side = ("vertical", "right" if read_right_to_left else "left") if wide else ("horizontal", "top")
        self.side_combo.setCurrentIndex(
            next(i for i, (_, o, s) in enumerate(self.SIDES) if (o, s) == default_side)
        )
        form.addRow(tr("Chia vùng:"), self.side_combo)
        self.ratio_spin = QSpinBox()
        self.ratio_spin.setRange(5, 95)
        self.ratio_spin.setValue(50)
        self.ratio_spin.setSuffix(" %")
        form.addRow(tr("Phần đầu chiếm:"), self.ratio_spin)
        layout.addLayout(form)

        for slot in range(3):
            text = get_block_slot_text(block, slot)
            if not text.strip():
                continue
            box = QGroupBox(TEXT_SLOT_LABELS[slot])
            box_layout = QVBoxLayout(box)
            editor = QPlainTextEdit(text)
            editor.setMinimumHeight(90)
            cursor = editor.textCursor()
            cursor.setPosition(self._default_cut(text))
            editor.setTextCursor(cursor)
            editor.cursorPositionChanged.connect(lambda e=editor: self._highlight_tail(e))
            editor.textChanged.connect(lambda e=editor: self._highlight_tail(e))
            box_layout.addWidget(editor)
            layout.addWidget(box)
            self.editors[slot] = editor
            self._highlight_tail(editor)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Tách"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Hủy"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _default_cut(text):
        """Qt position of the whitespace nearest the middle (the middle itself without any)."""
        middle = len(text) // 2
        gaps = [i for i, char in enumerate(text) if char.isspace()]
        if not gaps:
            return len(text[:middle].encode("utf-16-le")) // 2
        gap = min(gaps, key=lambda i: abs(i - middle))
        return len(text[:gap + 1].encode("utf-16-le")) // 2

    @staticmethod
    def _highlight_tail(editor):
        cursor = editor.textCursor()
        tail = QTextCursor(editor.document())
        tail.setPosition(cursor.position())
        tail.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(255, 235, 59))
        fmt.setForeground(QColor(0, 0, 0))
        selection = QTextEdit.ExtraSelection()
        selection.cursor = tail
        selection.format = fmt
        editor.setExtraSelections([selection])

    def values(self):
        _, orientation, first_side = self.SIDES[self.side_combo.currentIndex()]
        slots = {}
        for slot, editor in self.editors.items():
            text = editor.toPlainText()
            slots[slot] = {"text": text, "cut": text_index_from_qt(text, editor.textCursor().position())}
        return {
            "orientation": orientation,
            "first_side": first_side,
            "ratio": self.ratio_spin.value() / 100.0,
            "slots": slots,
        }

    def accept(self):
        slots = self.values()["slots"]
        if slots and not any(
            info["text"][:info["cut"]].strip() and info["text"][info["cut"]:].strip()
            for info in slots.values()
        ):
            QMessageBox.information(
                self, tr("Tách textbox"),
                tr("Hãy click vào giữa văn bản để mỗi textbox có ít nhất một phần chữ."),
            )
            return
        super().accept()


class ShortcutsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Phím Tắt (Keyboard Shortcuts)"))
        self.setModal(True)
        self.resize(600, 400)

        layout = QVBoxLayout(self)

        # Title
        title = QLabel(tr("Danh sách phím tắt"))
        title.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(title)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(2)
        self.table.setHorizontalHeaderLabels([tr("Phím tắt"), tr("Chức năng")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)

        # Add shortcuts
        shortcuts = [
            (tr("--- Tệp & Project ---"), ""),
            ("Ctrl + O", tr("Mở ảnh mới")),
            ("Ctrl + Shift + O", tr("Nhập text từ file .mgt/.json")),
            ("Ctrl + P", tr("In hoặc xuất PDF vector")),
            ("Ctrl + S", tr("Lưu project (.mgt)")),
            ("Ctrl + Shift + S", tr("Xuất project tổng hợp (JSON + TXT)")),
            (tr("--- Chỉnh sửa ---"), ""),
            ("Ctrl + Z", tr("Hoàn tác (Undo)")),
            ("Ctrl + Y", tr("Làm lại (Redo)")),
            ("Ctrl + A", tr("Chọn tất cả text boxes")),
            ("Ctrl + 1…9, 0", tr("Áp dụng style chữ đã gán phím (gán trong thư viện style, chuột phải > Chỉnh sửa)")),
            ("Ctrl + C / Ctrl + V", tr("Copy / dán textbox, mask đang chọn (lệch xuống phải một chút; theo phạm vi Di chuyển)")),
            (tr("Ctrl + kéo thả"), tr("Nhân bản textbox, mask đang chọn tại vị trí thả chuột")),
            ("Ctrl + F", tr("Tìm kiếm văn bản")),
            ("Ctrl + H", tr("Tìm và thay thế văn bản")),
            ("G", tr("Gộp (merge) các text boxes đang chọn")),
            ("Shift + G", tr("Tách text box đang chọn thành hai (dùng chung mask)")),
            ("Delete", tr("Xóa các text boxes đang chọn")),
            ("← ↑ → ↓", tr("Di chuyển text box đang chọn từng 1px")),
            ("[", tr("Giảm cỡ chữ của text boxes đang chọn")),
            ("]", tr("Tăng cỡ chữ của text boxes đang chọn")),
            (tr("--- Hiển thị ---"), ""),
            ("Ctrl + Shift + 0", tr("Hiển thị văn bản Gốc")),
            ("Ctrl + Shift + 1", tr("Hiển thị Dịch 1")),
            ("Ctrl + Shift + 2", tr("Hiển thị Dịch 2")),
            ("T", tr("Bật/Tắt hiển thị Text Box")),
            ("Ctrl + Wheel", "Zoom in/out"),
            (tr("--- Điều hướng trang ---"), ""),
            ("PageUp", tr("Chuyển sang ảnh trước")),
            ("PageDown", tr("Chuyển sang ảnh sau")),
            ("Ctrl + PageUp", tr("Đẩy dữ liệu toàn bộ trang lùi về")),
            ("Ctrl + PageDown", tr("Đẩy dữ liệu toàn bộ trang tiến lên")),
            ("Ctrl + Shift + PageUp", tr("Đẩy dữ liệu từ trang hiện tại lùi về")),
            ("Ctrl + Shift + PageDown", tr("Đẩy dữ liệu từ trang hiện tại tiến lên")),
            (tr("--- OCR Thủ công ---"), ""),
            ("Ctrl + M", tr("Bật/Tắt chế độ chọn vùng OCR thủ công")),
            (tr("M (giữ)"), tr("Tạm thời bật OCR thủ công; nhả M để tắt")),
            ("--- Perspective Warp ---", ""),
            ("Ctrl + T", tr("Bật/Tắt Perspective Warp cho text box đang chọn")),
            (tr("--- Sửa Mask ---"), ""),
            ("E", tr("Bật/Tắt chế độ sửa Mask")),
            ("X", tr("Đổi chế độ Vẽ ↔ Tẩy (trong chế độ sửa Mask)")),
            ("Enter", tr("Áp dụng & thoát chế độ sửa Mask")),
            ("Scroll (mask mode)", tr("Thay đổi cỡ brush")),
            (tr("--- Chuột ---"), ""),
            ("Double-click", tr("Mở dialog chỉnh sửa text box")),
            ("RMB (mask mode)", tr("Tẩy mask tại vị trí chuột")),
            ("Right-click (canvas)", tr("Menu ngữ cảnh: Bring to Front / Send to Back")),
        ]

        self.table.setRowCount(len(shortcuts))
        for row, (key, desc) in enumerate(shortcuts):
            self.table.setItem(row, 0, QTableWidgetItem(key))
            self.table.setItem(row, 1, QTableWidgetItem(desc))

        layout.addWidget(self.table)

        # Close button
        close_btn = QPushButton(tr("Đóng"))
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignCenter)


class FindReplaceDialog(QDialog):
    def __init__(self, app, replace_mode=False):
        super().__init__(app)
        self.app = app
        self.setWindowTitle(tr("Tìm và Thay thế"))
        self.setModal(False)
        self.resize(620, 320)

        root = QVBoxLayout(self)

        form_grid = QGridLayout()
        form_grid.addWidget(QLabel(tr("Tìm:")), 0, 0)
        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText(tr("Nhập từ/cụm từ hoặc regex"))
        form_grid.addWidget(self.find_edit, 0, 1)

        form_grid.addWidget(QLabel(tr("Thay bằng:")), 1, 0)
        self.replace_edit = QLineEdit()
        form_grid.addWidget(self.replace_edit, 1, 1)
        root.addLayout(form_grid)

        row_opts = QHBoxLayout()
        self.opt_case = QCheckBox(tr("Phân biệt hoa thường"))
        self.opt_word = QCheckBox(tr("Nguyên từ"))
        self.opt_regex = QCheckBox("Regex")
        self.opt_wrap = QCheckBox(tr("Lặp vòng"))
        self.opt_wrap.setChecked(True)
        row_opts.addWidget(self.opt_case)
        row_opts.addWidget(self.opt_word)
        row_opts.addWidget(self.opt_regex)
        row_opts.addWidget(self.opt_wrap)
        row_opts.addStretch()
        root.addLayout(row_opts)

        row_scope = QHBoxLayout()
        row_scope.addWidget(QLabel(tr("Phạm vi:")))
        self.scope_combo = QComboBox()
        self.scope_combo.addItems([tr("Trang hiện tại"), tr("Tất cả trang")])
        row_scope.addWidget(self.scope_combo)

        row_scope.addWidget(QLabel(tr("Tìm trong:")))
        self.field_combo = QComboBox()
        self.field_combo.addItems([tr("Tất cả"), tr("Gốc"), tr("Dịch 1"), tr("Dịch 2")])
        row_scope.addWidget(self.field_combo)
        row_scope.addStretch()
        root.addLayout(row_scope)

        row_btn_1 = QHBoxLayout()
        self.btn_find_next = QPushButton(tr("Tìm tiếp"))
        self.btn_find_prev = QPushButton(tr("Tìm trước"))
        self.btn_count = QPushButton(tr("Đếm kết quả"))
        row_btn_1.addWidget(self.btn_find_next)
        row_btn_1.addWidget(self.btn_find_prev)
        row_btn_1.addWidget(self.btn_count)
        row_btn_1.addStretch()
        root.addLayout(row_btn_1)

        row_btn_2 = QHBoxLayout()
        self.btn_replace = QPushButton(tr("Thay thế"))
        self.btn_replace_find = QPushButton(tr("Thay & tìm tiếp"))
        self.btn_replace_all = QPushButton(tr("Thay tất cả"))
        self.btn_close = QPushButton(tr("Đóng"))
        row_btn_2.addWidget(self.btn_replace)
        row_btn_2.addWidget(self.btn_replace_find)
        row_btn_2.addWidget(self.btn_replace_all)
        row_btn_2.addStretch()
        row_btn_2.addWidget(self.btn_close)
        root.addLayout(row_btn_2)

        self.status_label = QLabel(tr("Sẵn sàng"))
        self.status_label.setStyleSheet("color: #dcdcdc;")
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
            "field": untr(self.field_combo.currentText()),
        }

    def set_status(self, text, color="#dcdcdc"):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color};")

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QPushButton

class ReplaceFontDialog(QDialog):
    def __init__(self, used_fonts, available_fonts, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Thay thế Font hệ thống"))
        layout = QVBoxLayout(self)

        # Font nguồn (chỉ những font đang dùng trong project)
        layout.addWidget(QLabel(tr("Font nguồn (đang sử dụng):")))
        self.combo_source = QComboBox()
        self.combo_source.addItems(used_fonts)
        layout.addWidget(self.combo_source)

        # Font đích (toàn bộ font máy tính)
        layout.addWidget(QLabel(tr("Font đích (thay thế thành):")))
        self.combo_target = QComboBox()
        self.combo_target.addItems(available_fonts)
        # Kết nối sự kiện thay đổi font để preview
        self.combo_target.currentTextChanged.connect(self.update_preview)
        layout.addWidget(self.combo_target)

        # Vùng Preview
        layout.addWidget(QLabel(tr("Xem trước (Preview):")))
        self.preview_label = QLabel("Manga OCR Text Preview 123!")
        self.preview_label.setStyleSheet("border: 1px solid #555; padding: 10px; background: white; color: black;")
        self.preview_label.setFixedHeight(60)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.preview_label)

        # Nút xác nhận
        btn_layout = QHBoxLayout()
        self.btn_ok = QPushButton(tr("Thay thế"))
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
            QMessageBox.warning(self, tr("Thiếu thông tin"), tr("Vui lòng chọn font nguồn và font đích."))
            return
        if vals["source_font"] == vals["target_font"]:
            QMessageBox.information(self, tr("Không thay đổi"), tr("Font nguồn và font đích đang giống nhau."))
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
        form.addRow(tr("Style nguồn:"), self.source_combo)

        self.target_combo = QComboBox()
        self.target_combo.addItems(style_names)
        form.addRow(tr("Style đích:"), self.target_combo)

        self.scope_combo = QComboBox()
        self.scope_combo.addItems([tr("Trang hiện tại"), tr("Tất cả trang")])
        form.addRow(tr("Phạm vi:"), self.scope_combo)

        self.info_label = QLabel(tr("Chỉ thay các block đang khớp style nguồn (font/cỡ/shape/outline/glow)."))
        self.info_label.setStyleSheet("color: #9b9b9b;")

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
            QMessageBox.warning(self, tr("Thiếu thông tin"), tr("Vui lòng chọn style nguồn và style đích."))
            return
        if vals["source_style"] == vals["target_style"]:
            QMessageBox.information(self, tr("Không thay đổi"), tr("Style nguồn và style đích đang giống nhau."))
            return
        super().accept()


class PdfTextImportDialog(QDialog):
    HEADERS = [tr("Nhập"), "Trang", tr("Text từ PDF"), tr("Textbox đích"), tr("Nội dung hiện tại"), tr("Ghép")]

    def __init__(self, records, page_blocks, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Import text từ PDF"))
        self.resize(1180, 700)
        self.records = records
        self.page_blocks = page_blocks

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("Kiểm tra từng vùng text PDF. Dòng mơ hồ hoặc lệch tỉ lệ không được chọn sẵn; hãy chọn textbox đích và đánh dấu nếu muốn áp dụng. Vùng chưa có textbox sẽ được tạo textbox mới (không mask).")
        ))
        slot_row = QHBoxLayout()
        slot_row.addWidget(QLabel(tr("Ghi vào cột:")))
        self.slot_combo = QComboBox()
        self.slot_combo.addItems([tr("Văn bản gốc"), tr("Dịch 1"), tr("Dịch 2")])
        self.slot_combo.setCurrentIndex(1)
        self.slot_combo.currentIndexChanged.connect(self._refresh_before_text)
        slot_row.addWidget(self.slot_combo)
        slot_row.addStretch()
        layout.addLayout(slot_row)

        self.table = QTableWidget(len(records), len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setColumnWidth(0, 45)
        self.table.setColumnWidth(1, 75)
        self.table.setColumnWidth(2, 330)
        self.table.setColumnWidth(3, 250)
        self.table.setColumnWidth(4, 300)
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, record in enumerate(records):
            use_item = QTableWidgetItem()
            use_item.setFlags(use_item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            is_new_default = not record.get("candidates") and record.get("ratio_error", 0.0) <= 0.03
            use_item.setCheckState(
                Qt.CheckState.Checked
                if record.get("automatic_match") or is_new_default else Qt.CheckState.Unchecked
            )
            self.table.setItem(row, 0, use_item)
            self._set_text(row, 1, record["page_label"])
            self._set_text(row, 2, record["text"])

            page_blocks = self.page_blocks[record["page_index"]]
            target_combo = QComboBox()
            target_combo.addItem(tr("— Không ghép —"), None)
            target_combo.addItem(tr("+ Tạo textbox mới (không mask)"), NEW_TEXTBOX)
            for block_index, block in enumerate(page_blocks):
                block_id = getattr(block, "textbox_id", "") or f"#{block_index + 1}"
                preview = (block.text or "").replace("\n", " ")[:48]
                target_combo.addItem(f"{block_id} | {preview}", block_index)
            if record.get("target_index") is not None:
                target_combo.setCurrentIndex(target_combo.findData(record["target_index"]))
            elif not record.get("candidates"):
                target_combo.setCurrentIndex(target_combo.findData(NEW_TEXTBOX))
            target_combo.currentIndexChanged.connect(
                lambda _index, row=row: self._refresh_before_text(row)
            )
            self.table.setCellWidget(row, 3, target_combo)
            self._set_text(row, 4, self._current_target_text(row))
            status_item = QTableWidgetItem(record["status"])
            if untr(record["status"]) != "Khớp":
                status_item.setForeground(QColor("#e6a23c"))
            self.table.setItem(row, 5, status_item)
            self.table.setRowHeight(row, 64)
        layout.addWidget(self.table)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Áp dụng các dòng đã chọn"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Hủy"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _set_text(self, row, column, text):
        item = QTableWidgetItem(str(text or ""))
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, column, item)

    def _current_target_text(self, row):
        target_combo = self.table.cellWidget(row, 3)
        target_index = target_combo.currentData() if target_combo else None
        if target_index is None or target_index == NEW_TEXTBOX:
            return ""
        block = self.page_blocks[self.records[row]["page_index"]][int(target_index)]
        slot = self.slot_combo.currentIndex()
        if slot == 0:
            return block.text or ""
        translation_index = slot - 1
        return block.translations[translation_index] if translation_index < len(block.translations) else ""

    def _refresh_before_text(self, row=None):
        rows = range(self.table.rowCount()) if row is None else (row,)
        for index in rows:
            self._set_text(index, 4, self._current_target_text(index))

    def values(self):
        rows = []
        for row, record in enumerate(self.records):
            combo = self.table.cellWidget(row, 3)
            rows.append({
                **record,
                "use": self.table.item(row, 0).checkState() == Qt.CheckState.Checked,
                "target_index": combo.currentData() if combo else None,
            })
        return {"slot": self.slot_combo.currentIndex(), "rows": rows}

    def accept(self):
        values = self.values()
        if not any(row["use"] and row["target_index"] is not None for row in values["rows"]):
            QMessageBox.information(self, "Import text PDF", tr("Hãy chọn ít nhất một dòng và textbox đích."))
            return
        super().accept()


from .api_key_dialog import ApiKeyManagerDialog  # noqa: E402,F401
from .sync_json_dialog import JsonSyncWizardDialog
