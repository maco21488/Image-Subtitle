"""
Ribbon-style tabbed toolbar widget for MangaEditorPro.
Organizes tools into tabs: Home, Edit.
"""
from PyQt6.QtWidgets import (
    QWidget, QTabWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QLabel,
    QPushButton, QComboBox, QSpinBox, QFontComboBox, QCheckBox, QToolButton,
    QGroupBox, QColorDialog, QFrame, QSizePolicy, QSlider, QLineEdit, QFormLayout,
    QWidgetAction, QMenu, QButtonGroup, QStyle,
)
from PyQt6.QtGui import QFont, QColor, QIntValidator, QPixmap, QIcon, QCursor, QPainter
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QEvent, QTimer, QItemSelectionModel


def _make_group(title, widgets_layout):
    """Create a labeled group box for ribbon sections."""
    group = QGroupBox(title)
    group.setStyleSheet("""
        QGroupBox {
            font-size: 11px;
            font-weight: bold;
            border: 1px solid #ccc;
            border-radius: 4px;
            margin-top: 5px;
            padding: 1px 3px 2px 3px;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            left: 4px;
            padding: 0 2px;
        }
    """)
    group.setLayout(widgets_layout)
    return group


class ColorSwatchButton(QPushButton):
    """18×18 color swatch that fires hovered/unhovered signals for live preview."""
    hovered = pyqtSignal()
    unhovered = pyqtSignal()

    def enterEvent(self, event):
        self.hovered.emit()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.unhovered.emit()
        super().leaveEvent(event)


class ThicknessButton(QPushButton):
    """Button showing current value; click opens a popup with slider + input."""
    valueChanged = pyqtSignal(int)

    def __init__(self, init_val=4, min_val=1, max_val=100, parent=None):
        super().__init__(parent)
        self._value = init_val
        self._min = min_val
        self._max = max_val
        self.setText(str(init_val))
        self.setFixedWidth(46)
        self.clicked.connect(self._show_popup)

    # ── Drop-in API matching QSpinBox ──────────────────────────
    def value(self):
        return self._value

    def setValue(self, v):
        v = max(self._min, min(self._max, int(v)))
        if v != self._value:
            self._value = v
            self.setText(str(v))
            self.valueChanged.emit(v)

    # blockSignals is inherited from QObject – no need to override

    # ── Popup ──────────────────────────────────────────────────
    def _show_popup(self):
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { padding: 4px; background: #f5f5f5; border: 1px solid #999; }"
        )

        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        edit = QLineEdit(str(self._value))
        edit.setValidator(QIntValidator(self._min, self._max))
        edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        edit.setFixedWidth(58)

        btn_up = QPushButton("▲")
        btn_up.setFixedSize(58, 20)

        slider = QSlider(Qt.Orientation.Vertical)
        slider.setRange(self._min, self._max)
        slider.setValue(self._value)
        slider.setFixedHeight(90)

        btn_down = QPushButton("▼")
        btn_down.setFixedSize(58, 20)

        for w in (edit, btn_up, slider, btn_down):
            lay.addWidget(w, alignment=Qt.AlignmentFlag.AlignHCenter)

        def _apply(v):
            v = max(self._min, min(self._max, v))
            self._value = v
            self.setText(str(v))
            self.valueChanged.emit(v)
            edit.blockSignals(True)
            slider.blockSignals(True)
            edit.setText(str(v))
            slider.setValue(v)
            edit.blockSignals(False)
            slider.blockSignals(False)

        edit.editingFinished.connect(
            lambda: _apply(int(edit.text())) if edit.text().isdigit() else None
        )
        slider.valueChanged.connect(_apply)
        btn_up.clicked.connect(lambda: _apply(self._value + 1))
        btn_down.clicked.connect(lambda: _apply(self._value - 1))

        action = QWidgetAction(menu)
        action.setDefaultWidget(container)
        menu.addAction(action)
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))


class RibbonWidget(QTabWidget):
    """Tabbed ribbon toolbar replacing the old single QToolBar."""

    CUSTOM_STYLE_NAME = "Custom"

    def __init__(self, app, last_lang="Tiếng Anh"):
        super().__init__()
        self.app = app
        self._recent_colors = []
        self._font_preview_active = False
        self._font_preview_originals = []
        self._font_hover_timer = QTimer(self)
        self._font_hover_timer.setInterval(30)
        self._font_hover_timer.timeout.connect(self._preview_font_under_cursor)
        self._palette_colors = [
            "#000000", "#434343", "#666666", "#999999", "#B7B7B7", "#CCCCCC", "#D9D9D9", "#EFEFEF", "#F3F3F3", "#FFFFFF",
            "#980000", "#FF0000", "#FF9900", "#FFFF00", "#00FF00", "#00FFFF", "#4A86E8", "#0000FF", "#9900FF", "#FF00FF",
            "#E6B8AF", "#F4CCCC", "#FCE5CD", "#FFF2CC", "#D9EAD3", "#D0E0E3", "#C9DAF8", "#CFE2F3", "#D9D2E9", "#EAD1DC",
        ]
        self.setMinimumHeight(132)
        self.setMaximumHeight(156)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet("""
            QTabWidget::pane { border: 1px solid #c9d2dd; top: -1px; }
            QTabBar::tab {
                padding: 4px 12px;
                font-weight: bold;
                min-width: 80px;
                background: #e9edf2;
                border: 1px solid #bfc8d4;
                border-bottom: none;
                color: #495464;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #1f2a37;
                border-color: #8fa7c2;
            }
            QTabBar::tab:hover { background: #f4f7fb; }
            QPushButton {
                padding: 2px 7px;
                min-height: 20px;
                border: 1px solid #aeb8c5;
                border-radius: 4px;
                background: #f7f9fc;
                color: #1f2937;
            }
            QPushButton:hover { background: #edf2f8; }
            QPushButton:checked {
                background: #2f6ea9;
                color: #ffffff;
                border: 1px solid #245681;
            }
            QComboBox, QSpinBox, QFontComboBox {
                min-height: 22px;
            }
            QSpinBox::up-button {
                subcontrol-origin: border;
                subcontrol-position: top right;
            }
            QSpinBox::down-button {
                subcontrol-origin: border;
                subcontrol-position: bottom right;
            }
        """)

        self.ai_tab_index = self.addTab(self._build_ai_tab(last_lang), "AI")
        self.edit_tab_index = self.addTab(self._build_text_tab(), "Edit")
        self.mask_tab_index = self.addTab(self._build_mask_tab(), "Mask")

    # ── Tab: Home (File + Tools) ──────────────────────────────────
    def _build_home_tab(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)
        style = self.style()

        file_lay = QVBoxLayout()
        file_lay.setSpacing(2)
        self.btn_open = QPushButton("")
        self.btn_open.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DialogOpenButton))
        self.btn_open.setToolTip("Mở ảnh")
        self.btn_open.clicked.connect(self.app.open_image)
        self.btn_save = QPushButton("")
        self.btn_save.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DialogSaveButton))
        self.btn_save.setToolTip("Lưu project")
        self.btn_save.clicked.connect(self.app.auto_save_project)
        self.btn_load = QPushButton("")
        self.btn_load.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_DirOpenIcon))
        self.btn_load.setToolTip("Mở project JSON")
        self.btn_load.clicked.connect(self.app.load_project)
        file_lay.addWidget(self.btn_open)
        file_lay.addWidget(self.btn_save)
        file_lay.addWidget(self.btn_load)
        layout.addWidget(_make_group("File", file_lay))

        tools_lay = QVBoxLayout()
        tools_lay.setSpacing(2)
        self.btn_import = QPushButton("")
        self.btn_import.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_ArrowDown))
        self.btn_import.setToolTip("Nhập bản dịch")
        self.btn_import.clicked.connect(self.app.import_translation)
        tools_lay.addWidget(self.btn_import)

        self.btn_export = QPushButton("")
        self.btn_export.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_ArrowUp))
        self.btn_export.clicked.connect(self.app.export_flatten)
        self.btn_export.setToolTip("Xuất toàn bộ ảnh đã chỉnh sửa (flatten)")
        tools_lay.addWidget(self.btn_export)

        self.btn_shortcuts = QPushButton("")
        self.btn_shortcuts.setIcon(style.standardIcon(QStyle.StandardPixmap.SP_TitleBarMenuButton))
        self.btn_shortcuts.setToolTip("Phím tắt")
        self.btn_shortcuts.clicked.connect(self.app.show_shortcuts)
        tools_lay.addWidget(self.btn_shortcuts)
        layout.addWidget(_make_group("Công cụ", tools_lay))

        layout.addStretch()
        return tab

    # ── Tab: AI (OCR + Translate) ─────────────────────────────────
    def _build_ai_tab(self, last_lang):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        layout.addWidget(self._build_display_group("ai"))
        layout.addWidget(self._build_manual_group("ai"))

        ocr_lay = QGridLayout()
        ocr_lay.setHorizontalSpacing(4)
        ocr_lay.setVerticalSpacing(2)
        self.btn_ocr = QPushButton("AI OCR")
        self.btn_ocr.clicked.connect(self.app.run_ocr)
        self.btn_ocr_all = QPushButton("OCR All")
        self.btn_ocr_all.clicked.connect(self.app.run_ocr_all)
        ocr_lay.addWidget(self.btn_ocr, 0, 0)
        ocr_lay.addWidget(self.btn_ocr_all, 1, 0)

        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["Tiếng Nhật", "Tiếng Anh", "Tiếng Việt"])
        self.lang_combo.setCurrentText(last_lang)
        self.lang_combo.currentTextChanged.connect(self.app.on_lang_changed)
        self.direction_combo = QComboBox()
        self.direction_combo.addItems(["Trái→Phải", "Phải→Trái"])
        self.direction_combo.setCurrentIndex(1 if self.app.read_right_to_left else 0)
        self.direction_combo.currentIndexChanged.connect(self.app.on_direction_changed)
        ocr_lay.addWidget(self.lang_combo, 0, 1)
        ocr_lay.addWidget(self.direction_combo, 1, 1)

        self.ocr_method_combo = QComboBox()
        self.ocr_method_combo.addItems([
            "OCR: Tự động theo ngôn ngữ",
            "OCR: EasyOCR",
            "OCR: MangaOCR (Tiếng Nhật)",
            "OCR: PaddleOCR",
            "OCR: Vintern (Tiếng Việt)",
        ])
        self.ocr_method_combo.currentTextChanged.connect(self.app.on_ocr_method_changed)

        self.detect_method_combo = QComboBox()
        self.detect_method_combo.addItems([
            "Detect: YOLO Bubble Seg",
            "Detect: Comic Text Detector",
            "Detect: Không detect (toàn ảnh)",
        ])
        self.detect_method_combo.currentTextChanged.connect(self.app.on_detect_method_changed)

        ocr_lay.addWidget(self.ocr_method_combo, 2, 0, 1, 2)
        ocr_lay.addWidget(self.detect_method_combo, 3, 0, 1, 2)

        layout.addWidget(_make_group("OCR", ocr_lay))

        translate_group = self._build_translate_group()
        translate_group.setMinimumWidth(560)
        translate_group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(translate_group)

        layout.addStretch()
        return tab

    # ── Tab: Chỉnh Text ─────────────────────────────────────────
    def _build_text_tab(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(6)

        layout.addWidget(self._build_display_group("edit"))
        layout.addWidget(self._build_manual_group("edit"))

        # Font group — two-column layout for breathing room
        font_outer = QHBoxLayout()
        font_outer.setContentsMargins(2, 6, 2, 0)
        font_outer.setSpacing(8)

        # ── Left column: family / size / style ──
        font_left = QVBoxLayout()
        font_left.setSpacing(3)

        row_f1 = QHBoxLayout()
        row_f1.setContentsMargins(0, 2, 0, 0)
        row_f1.setSpacing(4)
        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self.font_combo.setCurrentFont(QFont("Comic Sans MS"))
        self.font_combo.setMinimumWidth(72)
        self.font_combo.setMaximumWidth(88)
        self.font_combo.currentFontChanged.connect(self._on_font_changed)
        self.font_combo.view().installEventFilter(self)
        self.font_combo.view().viewport().installEventFilter(self)
        self.font_combo.view().setMouseTracking(True)
        self.font_combo.view().viewport().setMouseTracking(True)
        try:
            self.font_combo.view().entered.connect(self._on_font_item_entered)
        except Exception:
            pass
        try:
            self.font_combo.textHighlighted.connect(self._preview_font_family)
        except Exception:
            pass
        row_f1.addWidget(self.font_combo)

        self.size_spin = ThicknessButton(12, 1, 500)
        self.size_spin.valueChanged.connect(self._on_size_changed)
        row_f1.addWidget(self.size_spin)

        self.btn_text_color = QPushButton()
        self.btn_text_color.setFixedSize(24, 22)
        self.btn_text_color.setToolTip("Màu chữ")
        self.btn_text_color.clicked.connect(lambda: self._pick_color("text", self.btn_text_color))
        row_f1.addWidget(self.btn_text_color)
        row_f1.addStretch()

        font_left.addLayout(row_f1)

        row_f2 = QHBoxLayout()
        row_f2.setSpacing(4)
        row_f2.setContentsMargins(0, 1, 0, 0)
        font_left.addLayout(row_f2)

        row_f3 = QHBoxLayout()
        row_f3.setSpacing(4)
        self.bold_check = QToolButton()
        self.bold_check.setText("B")
        self.bold_check.setCheckable(True)
        self.bold_check.setToolTip("Bold")
        self.bold_check.toggled.connect(self._on_bold_toggled)
        row_f3.addWidget(self.bold_check)

        self.italic_check = QToolButton()
        self.italic_check.setText("I")
        self.italic_check.setCheckable(True)
        self.italic_check.setToolTip("Italic")
        self.italic_check.toggled.connect(self._on_italic_toggled)
        row_f3.addWidget(self.italic_check)

        self.underline_check = QToolButton()
        self.underline_check.setText("U")
        self.underline_check.setCheckable(True)
        self.underline_check.setToolTip("Underline")
        self.underline_check.toggled.connect(self._on_underline_toggled)
        row_f3.addWidget(self.underline_check)

        self.vertical_text_check = QCheckBox("Dọc")
        self.vertical_text_check.setToolTip("Chữ dọc")
        self.vertical_text_check.toggled.connect(self._on_vertical_text_toggled)
        row_f3.addWidget(self.vertical_text_check)
        row_f3.addStretch()
        font_left.addLayout(row_f3)

        font_left.addStretch()

        # ── Vertical separator ──
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)

        # ── Right column: alignment / warp ──
        font_right = QVBoxLayout()
        font_right.setSpacing(3)

        row_f4 = QHBoxLayout()
        row_f4.setSpacing(4)
        self.h_align_combo = QComboBox()
        self.h_align_combo.addItems(["Trái", "Giữa", "Phải", "Justify"])
        self.h_align_combo.currentIndexChanged.connect(self._on_h_align_changed)
        self.h_align_combo.currentIndexChanged.connect(lambda _: self._refresh_align_button_icon())
        self.v_align_combo = QComboBox()
        self.v_align_combo.addItems(["Trên", "Giữa", "Dưới"])
        self.v_align_combo.currentIndexChanged.connect(self._on_v_align_changed)
        self.v_align_combo.currentIndexChanged.connect(lambda _: self._refresh_align_button_icon())

        # Keep combos hidden as backing state for existing logic/presets.
        self.h_align_combo.hide()
        self.v_align_combo.hide()

        self.align_menu_btn = QToolButton()
        self.align_menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.align_menu_btn.setToolTip("Chọn Align")
        align_menu = QMenu(self.align_menu_btn)

        action_left = align_menu.addAction(self._make_align_icon("left"), "Canh trái")
        action_center = align_menu.addAction(self._make_align_icon("center"), "Canh giữa")
        action_right = align_menu.addAction(self._make_align_icon("right"), "Canh phải")
        action_justify = align_menu.addAction(self._make_align_icon("justify"), "Canh đều")
        align_menu.addSeparator()
        action_top = align_menu.addAction(self._make_align_icon("top"), "Canh trên")
        action_middle = align_menu.addAction(self._make_align_icon("middle"), "Canh giữa dọc")
        action_bottom = align_menu.addAction(self._make_align_icon("bottom"), "Canh dưới")

        action_left.triggered.connect(lambda: self.h_align_combo.setCurrentIndex(0))
        action_center.triggered.connect(lambda: self.h_align_combo.setCurrentIndex(1))
        action_right.triggered.connect(lambda: self.h_align_combo.setCurrentIndex(2))
        action_justify.triggered.connect(lambda: self.h_align_combo.setCurrentIndex(3))
        action_top.triggered.connect(lambda: self.v_align_combo.setCurrentIndex(0))
        action_middle.triggered.connect(lambda: self.v_align_combo.setCurrentIndex(1))
        action_bottom.triggered.connect(lambda: self.v_align_combo.setCurrentIndex(2))

        self.align_menu_btn.setMenu(align_menu)
        row_f4.addWidget(self.align_menu_btn)
        row_f4.addStretch()
        font_right.addLayout(row_f4)

        row_f5 = QHBoxLayout()
        row_f5.setSpacing(4)
        row_f5.addWidget(QLabel("W"))
        self.warp_type_combo = QComboBox()
        self.warp_type_combo.addItems(["None", "Arc", "Flag", "Bulge", "Twist", "Wave"])
        self.warp_type_combo.setMinimumWidth(72)
        self.warp_type_combo.currentIndexChanged.connect(self._on_warp_type_changed)
        row_f5.addWidget(self.warp_type_combo)
        font_right.addLayout(row_f5)

        row_f6 = QHBoxLayout()
        row_f6.setSpacing(4)
        row_f6.addWidget(QLabel("%"))
        self.warp_amount_spin = ThicknessButton(0, -100, 100)
        self.warp_amount_spin.valueChanged.connect(self._on_warp_amount_changed)
        row_f6.addWidget(self.warp_amount_spin)
        font_right.addLayout(row_f6)

        font_right.addStretch()

        font_outer.addLayout(font_left)
        font_outer.addWidget(sep)
        font_outer.addLayout(font_right)
        font_group = _make_group("Font", font_outer)
        font_group.setMinimumWidth(340)
        font_group.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        layout.addWidget(font_group)

        # Background group
        bg_lay = QVBoxLayout()
        row_b1 = QHBoxLayout()
        self.bg_combo = QComboBox()
        self.bg_combo.addItems(["Trong suốt", "Nền Trắng", "Tùy chỉnh màu"])
        self.bg_combo.currentIndexChanged.connect(self._on_bg_changed)
        row_b1.addWidget(self.bg_combo)
        self.btn_bg_color = QPushButton()
        self.btn_bg_color.setFixedSize(24, 22)
        self.btn_bg_color.clicked.connect(lambda: self._pick_color("bg", self.btn_bg_color))
        self.btn_bg_color.setEnabled(False)
        row_b1.addWidget(self.btn_bg_color)
        bg_lay.addLayout(row_b1)

        row_b2 = QHBoxLayout()
        row_b2.addWidget(QLabel("Sh"))
        self.shape_combo = QComboBox()
        self.shape_combo.addItems(["Chữ nhật", "Bo góc", "Elip"])
        self.shape_combo.setToolTip("Hình dạng nền")
        self.shape_combo.currentIndexChanged.connect(self._on_shape_changed)
        row_b2.addWidget(self.shape_combo)
        bg_lay.addLayout(row_b2)

        row_b3 = QHBoxLayout()
        row_b3.addWidget(QLabel("Op"))
        self.bg_opacity_spin = ThicknessButton(100, 0, 100)
        self.bg_opacity_spin.setToolTip("Độ mờ nền")
        self.bg_opacity_spin.valueChanged.connect(self._on_bg_opacity_changed)
        row_b3.addWidget(self.bg_opacity_spin)
        row_b3.addWidget(QLabel("R"))
        self.corner_radius_spin = ThicknessButton(10, 0, 100)
        self.corner_radius_spin.setToolTip("Bo góc")
        self.corner_radius_spin.valueChanged.connect(self._on_corner_radius_changed)
        row_b3.addWidget(self.corner_radius_spin)
        bg_lay.addLayout(row_b3)
        layout.addWidget(_make_group("Nền", bg_lay))

        # Outline/Glow group
        fx_lay = QVBoxLayout()
        row_o = QHBoxLayout()
        self.check_outline = QCheckBox("O")
        self.check_outline.setToolTip("Viền")
        self.check_outline.setChecked(True)
        self.check_outline.toggled.connect(self._on_outline_toggled)
        row_o.addWidget(self.check_outline)
        self.btn_outline_color = QPushButton()
        self.btn_outline_color.setFixedSize(24, 22)
        self.btn_outline_color.clicked.connect(lambda: self._pick_color("outline", self.btn_outline_color))
        row_o.addWidget(self.btn_outline_color)
        self.spin_outline = ThicknessButton(4, 1, 50)
        self.spin_outline.valueChanged.connect(self._on_outline_thickness_changed)
        row_o.addWidget(self.spin_outline)
        fx_lay.addLayout(row_o)

        row_g = QHBoxLayout()
        self.check_glow = QCheckBox("G")
        self.check_glow.setToolTip("Glow")
        self.check_glow.toggled.connect(self._on_glow_toggled)
        row_g.addWidget(self.check_glow)
        self.btn_glow_color = QPushButton()
        self.btn_glow_color.setFixedSize(24, 22)
        self.btn_glow_color.clicked.connect(lambda: self._pick_color("glow", self.btn_glow_color))
        row_g.addWidget(self.btn_glow_color)
        self.spin_glow = ThicknessButton(10, 1, 100)
        self.spin_glow.valueChanged.connect(self._on_glow_thickness_changed)
        row_g.addWidget(self.spin_glow)
        fx_lay.addLayout(row_g)
        layout.addWidget(_make_group("Hiệu ứng", fx_lay))

        # Scope group (Trang này / Toàn bộ / Đang chọn)
        scope_lay = QVBoxLayout()
        scope_lay.setSpacing(2)
        row_scope = QVBoxLayout()
        row_scope.setSpacing(2)
        self.scope_current_btn = QPushButton("Trang này")
        self.scope_current_btn.setCheckable(True)
        self.scope_current_btn.setChecked(True)
        self.scope_current_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_current_btn, self.scope_all_btn, self.scope_selected_btn, False))
        row_scope.addWidget(self.scope_current_btn)
        
        self.scope_all_btn = QPushButton("Toàn bộ trang")
        self.scope_all_btn.setCheckable(True)
        self.scope_all_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_all_btn, self.scope_current_btn, self.scope_selected_btn, True))
        row_scope.addWidget(self.scope_all_btn)
        
        self.scope_selected_btn = QPushButton("Đang chọn")
        self.scope_selected_btn.setCheckable(True)
        self.scope_selected_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_selected_btn, self.scope_current_btn, self.scope_all_btn, None))
        row_scope.addWidget(self.scope_selected_btn)
        scope_lay.addLayout(row_scope)
        layout.addWidget(_make_group("Phạm vi", scope_lay))

        # Style presets group
        style_lay = QVBoxLayout()
        style_lay.setSpacing(4)
        self.style_preset_combo = QComboBox()
        self._refresh_style_presets()
        self.style_preset_combo.currentTextChanged.connect(self._on_style_preset_changed)
        style_lay.addWidget(self.style_preset_combo)
        row_s = QHBoxLayout()
        self.btn_apply_style = QPushButton("Áp style")
        self.btn_apply_style.clicked.connect(self._apply_selected_style_preset)
        row_s.addWidget(self.btn_apply_style)
        btn_save_s = QPushButton("Lưu Style")
        btn_save_s.clicked.connect(self._save_style)
        btn_del_s = QPushButton("Xóa")
        btn_del_s.setStyleSheet("color: #e74c3c;")
        btn_del_s.clicked.connect(self._delete_style)
        row_s.addWidget(btn_save_s)
        row_s.addWidget(btn_del_s)
        style_lay.addLayout(row_s)
        self._update_style_buttons_state()
        layout.addWidget(_make_group("Style", style_lay))

        # Page sync group (manual index shift for mismatched page sets)
        page_sync_lay = QVBoxLayout()
        page_sync_lay.setSpacing(3)
        self.btn_shift_forward = QPushButton("Từ trang này tiến lên")
        self.btn_shift_forward.setToolTip("Trang hiện tại sẽ thành rỗng, các trang sau lùi về 1 bậc (Ctrl+Shift+PageDown)")
        self.btn_shift_forward.clicked.connect(self.app.shift_page_data_forward)
        page_sync_lay.addWidget(self.btn_shift_forward)

        self.btn_shift_back = QPushButton("Từ trang này lùi về")
        self.btn_shift_back.setToolTip("Trang hiện tại nhận dữ liệu từ trang sau, các trang dưới tiến lên 1 bậc (Ctrl+Shift+PageUp)")
        self.btn_shift_back.clicked.connect(self.app.shift_page_data_backward)
        page_sync_lay.addWidget(self.btn_shift_back)

        layout.addWidget(_make_group("Đồng bộ trang", page_sync_lay))

        # Initialize color preview on color buttons
        self._set_color_button_preview(self.btn_text_color, QColor("#000000"))
        self._set_color_button_preview(self.btn_bg_color, QColor("#ffffff"))
        self._set_color_button_preview(self.btn_outline_color, QColor("#000000"))
        self._set_color_button_preview(self.btn_glow_color, QColor("#ffffff"))
        self._refresh_align_button_icon()

        layout.addStretch()
        return tab

    def _build_mask_tab(self):
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(6)

        layout.addWidget(self._build_mask_group())
        layout.addStretch()
        return tab

    def _build_display_group(self, key):
        disp_lay = QVBoxLayout()
        disp_lay.setSpacing(2)

        display_row = QHBoxLayout()
        display_row.setSpacing(4)
        display_group = QButtonGroup(self)

        col_lang = QVBoxLayout()
        col_lang.setSpacing(2)

        btn_orig = QPushButton("Gốc")
        btn_trans1 = QPushButton("Dịch 1")
        btn_trans2 = QPushButton("Dịch 2")
        for i, btn in enumerate((btn_orig, btn_trans1, btn_trans2)):
            btn.setCheckable(True)
            display_group.addButton(btn, i)
            col_lang.addWidget(btn)

        col_toggles = QVBoxLayout()
        col_toggles.setSpacing(2)

        display_group.idClicked.connect(self.app.on_display_lang_changed)

        textbox_btn = QPushButton("Hiện Textbox")
        textbox_btn.setCheckable(True)
        textbox_btn.setChecked(True)
        textbox_btn.clicked.connect(self.app.toggle_textboxes)
        col_toggles.addWidget(textbox_btn)

        mask_btn = QPushButton("Hiện Mask")
        mask_btn.setCheckable(True)
        mask_btn.setChecked(True)
        mask_btn.clicked.connect(self.app.toggle_masking)
        col_toggles.addWidget(mask_btn)

        mirror_btn = QPushButton("Mirror")
        mirror_btn.clicked.connect(self.app.mirror_textboxes_current_page)
        mirror_btn.setToolTip("Đối xứng vị trí textbox/mask theo trục dọc của ảnh hiện tại")
        col_toggles.addWidget(mirror_btn)

        display_row.addLayout(col_lang)
        display_row.addLayout(col_toggles)
        disp_lay.addLayout(display_row)

        setattr(self, f"display_group_{key}", display_group)
        setattr(self, f"display_btn_orig_{key}", btn_orig)
        setattr(self, f"display_btn_trans1_{key}", btn_trans1)
        setattr(self, f"display_btn_trans2_{key}", btn_trans2)
        setattr(self, f"textbox_btn_{key}", textbox_btn)
        setattr(self, f"mask_btn_{key}", mask_btn)
        setattr(self, f"mirror_btn_{key}", mirror_btn)

        # Backward compatibility aliases used in main_window
        if key == "edit":
            self.display_group = display_group
            self.textbox_btn = textbox_btn
            self.mask_btn = mask_btn

        self.set_display_index(self.app.display_lang_index)

        return _make_group("Hiển thị", disp_lay)

    def set_display_index(self, index):
        idx = max(0, min(2, int(index)))
        for key in ("edit", "ai"):
            group = getattr(self, f"display_group_{key}", None)
            if not group:
                continue
            btn = group.button(idx)
            if not btn:
                continue
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def _build_manual_group(self, key):
        manual_lay = QVBoxLayout()
        manual_lay.setSpacing(2)

        manual_btn = QPushButton("Chọn vùng OCR thủ công")
        manual_btn.setCheckable(True)
        manual_btn.clicked.connect(self.app.toggle_manual_mode)
        manual_lay.addWidget(manual_btn)

        tool_row = QHBoxLayout()
        tool_row.setSpacing(2)
        tool_row.addWidget(QLabel("Kiểu:"))

        tool_group = QButtonGroup(self)
        rect_btn = QPushButton("Rectangle")
        rect_btn.setCheckable(True)
        lasso_btn = QPushButton("Lasso")
        lasso_btn.setCheckable(True)
        tool_group.addButton(rect_btn, 0)
        tool_group.addButton(lasso_btn, 1)
        tool_group.idClicked.connect(self._on_manual_tool_selected)
        rect_btn.setChecked(True)

        tool_row.addWidget(rect_btn)
        tool_row.addWidget(lasso_btn)
        tool_row.addStretch()
        manual_lay.addLayout(tool_row)

        setattr(self, f"manual_btn_{key}", manual_btn)
        setattr(self, f"manual_tool_group_{key}", tool_group)
        setattr(self, f"manual_rect_btn_{key}", rect_btn)
        setattr(self, f"manual_lasso_btn_{key}", lasso_btn)

        if key == "edit":
            self.manual_btn = manual_btn
            self.manual_rect_btn = rect_btn
            self.manual_lasso_btn = lasso_btn

        return _make_group("OCR Thủ công", manual_lay)

    def _make_align_icon(self, kind):
        pix = QPixmap(16, 16)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        pen = QColor("#2d3748")
        p.setPen(pen)

        if kind in ("left", "center", "right", "justify"):
            ys = [3, 6, 9, 12]
            widths = {
                "left": [9, 7, 10, 6],
                "center": [9, 7, 10, 6],
                "right": [9, 7, 10, 6],
                "justify": [10, 10, 10, 10],
            }[kind]
            for y, w in zip(ys, widths):
                if kind == "left" or kind == "justify":
                    x1 = 2
                elif kind == "center":
                    x1 = (16 - w) // 2
                else:
                    x1 = 14 - w
                p.drawLine(x1, y, x1 + w, y)
        else:
            # Vertical align icons: simple text box with marker bar.
            p.drawRect(3, 2, 10, 12)
            if kind == "top":
                p.drawLine(4, 4, 12, 4)
            elif kind == "middle":
                p.drawLine(4, 8, 12, 8)
            else:
                p.drawLine(4, 12, 12, 12)

        p.end()
        return QIcon(pix)

    def _refresh_align_button_icon(self):
        if not hasattr(self, "align_menu_btn"):
            return
        idx = self.h_align_combo.currentIndex() if hasattr(self, "h_align_combo") else 1
        h_kind = {0: "left", 1: "center", 2: "right", 3: "justify"}.get(idx, "center")
        self.align_menu_btn.setIcon(self._make_align_icon(h_kind))
        self.align_menu_btn.setIconSize(QSize(16, 16))

    def _build_translate_group(self):
        from .translator import STYLE_PRESETS, GEMINI_MODELS, PROVIDERS
        translate_lay = QVBoxLayout()
        translate_lay.setSpacing(6)

        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(10)
        top_grid.setVerticalSpacing(4)

        col_lang = QVBoxLayout()
        col_lang.setSpacing(6)
        col_provider = QVBoxLayout()
        col_provider.setSpacing(6)
        col_style = QVBoxLayout()
        col_style.setSpacing(6)
        col_actions = QVBoxLayout()
        col_actions.setSpacing(6)

        self.provider_combo = QComboBox()
        self.provider_combo.addItems(list(PROVIDERS.keys()))
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)

        lang_form = QFormLayout()
        lang_form.setContentsMargins(0, 0, 0, 0)
        lang_form.setHorizontalSpacing(6)
        lang_form.setVerticalSpacing(4)
        self.trans_source_combo = QComboBox()
        self._lang_items = [
            ("Tự động (theo OCR)", None),
            ("Japanese", "ja"), ("English", "en"), ("Vietnamese", "vi"),
            ("Chinese", "zh"), ("Korean", "ko"), ("Thai", "th"),
            ("Indonesian", "id"), ("French", "fr"), ("German", "de"),
            ("Spanish", "es"), ("Russian", "ru"),
        ]
        for label, _ in self._lang_items:
            self.trans_source_combo.addItem(label)
        lang_form.addRow("Từ:", self.trans_source_combo)

        self.trans_target_combo = QComboBox()
        self._target_items = [
            ("Vietnamese", "vi"), ("English", "en"), ("Japanese", "ja"),
            ("Chinese", "zh"), ("Korean", "ko"), ("Thai", "th"),
            ("Indonesian", "id"), ("French", "fr"), ("German", "de"),
            ("Spanish", "es"), ("Russian", "ru"),
        ]
        for label, _ in self._target_items:
            self.trans_target_combo.addItem(label)
        lang_form.addRow("Sang:", self.trans_target_combo)
        col_lang.addLayout(lang_form)

        model_form = QFormLayout()
        model_form.setContentsMargins(0, 0, 0, 0)
        model_form.setHorizontalSpacing(6)
        model_form.setVerticalSpacing(4)
        model_form.addRow("Provider:", self.provider_combo)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(GEMINI_MODELS)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        model_form.addRow("Model:", self.model_combo)
        col_provider.addLayout(model_form)

        self.provider_kind_label = QLabel("")
        self.provider_kind_label.setStyleSheet("color: #4b5563; font-size: 11px;")
        col_provider.addWidget(self.provider_kind_label)

        row_style = QFormLayout()
        row_style.setContentsMargins(0, 0, 0, 0)
        row_style.setHorizontalSpacing(6)
        self.translate_style_combo = QComboBox()
        self.translate_style_combo.addItems(list(STYLE_PRESETS.keys()))
        row_style.addRow("Style dịch:", self.translate_style_combo)
        col_style.addLayout(row_style)

        row2b = QHBoxLayout()
        row2b.setSpacing(4)
        self.btn_apply_trans_style = QPushButton("Áp Visual Style")
        self.btn_apply_trans_style.setCheckable(True)
        self.btn_apply_trans_style.setToolTip("Bật để áp visual style vào blocks đã dịch")
        row2b.addWidget(self.btn_apply_trans_style)
        self.trans_visual_style_combo = QComboBox()
        self.trans_visual_style_combo.addItem("(chọn style)")
        self.trans_visual_style_combo.setEnabled(False)
        self.btn_apply_trans_style.toggled.connect(self.trans_visual_style_combo.setEnabled)
        row2b.addWidget(self.trans_visual_style_combo)
        row2b.setStretch(1, 1)
        col_style.addLayout(row2b)

        self.btn_translate = QPushButton("Dịch trang này")
        self.btn_translate.clicked.connect(self.app.translate_current)
        col_actions.addWidget(self.btn_translate)
        self.btn_translate_range = QPushButton("Dịch từ...đến")
        self.btn_translate_range.clicked.connect(self.app.translate_range)
        col_actions.addWidget(self.btn_translate_range)
        self.btn_translate_all = QPushButton("Dịch tất cả")
        self.btn_translate_all.clicked.connect(self.app.translate_all)
        col_actions.addWidget(self.btn_translate_all)
        col_actions.addStretch()

        top_grid.addLayout(col_lang, 0, 0)
        top_grid.addLayout(col_provider, 0, 1)
        top_grid.addLayout(col_style, 0, 2)
        top_grid.addLayout(col_actions, 0, 3)
        top_grid.setColumnStretch(0, 3)
        top_grid.setColumnStretch(1, 3)
        top_grid.setColumnStretch(2, 3)
        top_grid.setColumnStretch(3, 2)
        translate_lay.addLayout(top_grid)

        self._on_provider_changed(self.provider_combo.currentText())

        return _make_group("Dịch AI", translate_lay)

    def get_current_cloud_api_key(self):
        return ""

    def _build_mask_group(self):
        mask_lay = QVBoxLayout()
        mask_lay.setSpacing(2)

        row_mask = QHBoxLayout()
        row_mask.setSpacing(2)
        self.mask_btn = QPushButton("Masking")
        self.mask_btn.setCheckable(True)
        self.mask_btn.setChecked(True)
        self.mask_btn.clicked.connect(self.app.toggle_masking)
        self.mask_btn.setToolTip("Bật/tắt che chữ gốc (masking)")
        row_mask.addWidget(self.mask_btn)

        self.mask_edit_btn = QPushButton("Sửa Mask")
        self.mask_edit_btn.setCheckable(True)
        self.mask_edit_btn.clicked.connect(self.app.toggle_mask_edit_mode)
        self.mask_edit_btn.setToolTip("Chế độ chỉnh sửa mask (E)")
        row_mask.addWidget(self.mask_edit_btn)
        mask_lay.addLayout(row_mask)

        row_tool = QHBoxLayout()
        row_tool.setSpacing(2)
        row_tool.addWidget(QLabel("Công cụ:"))
        self.mask_tool_group = QButtonGroup(self)
        self.mask_tool_brush_btn = QPushButton("Brush")
        self.mask_tool_brush_btn.setCheckable(True)
        self.mask_tool_rect_btn = QPushButton("Rect")
        self.mask_tool_rect_btn.setCheckable(True)
        self.mask_tool_group.addButton(self.mask_tool_brush_btn, 0)
        self.mask_tool_group.addButton(self.mask_tool_rect_btn, 1)
        self.mask_tool_group.idClicked.connect(self._on_mask_tool_selected)
        row_tool.addWidget(self.mask_tool_brush_btn)
        row_tool.addWidget(self.mask_tool_rect_btn)
        row_tool.addStretch()
        mask_lay.addLayout(row_tool)

        row_br = QHBoxLayout()
        row_br.setSpacing(2)
        row_br.addWidget(QLabel("Brush:"))
        self.brush_size_spin = QSpinBox()
        self.brush_size_spin.setRange(3, 200)
        self.brush_size_spin.setValue(20)
        self.brush_size_spin.setSuffix("px")
        self.brush_size_spin.valueChanged.connect(self._on_brush_size_changed)
        row_br.addWidget(self.brush_size_spin)

        self.brush_mode_btn = QPushButton("Vẽ (LMB)")
        self.brush_mode_btn.setCheckable(True)
        self.brush_mode_btn.setToolTip("Checked = Tẩy, Unchecked = Vẽ (X)")
        self.brush_mode_btn.clicked.connect(self._on_brush_mode_toggled)
        row_br.addWidget(self.brush_mode_btn)
        mask_lay.addLayout(row_br)

        row_apply = QHBoxLayout()
        row_apply.setSpacing(2)
        self.mask_apply_btn = QPushButton("Áp dụng Mask")
        self.mask_apply_btn.clicked.connect(lambda: self.app.toggle_mask_edit_mode(False) if self.app.mask_edit_mode else None)
        row_apply.addWidget(self.mask_apply_btn)

        self.mask_refine_btn = QPushButton("Refine contour")
        self.mask_refine_btn.setToolTip("Làm mịn/khít contour mask theo bóng thoại của ảnh hiện tại")
        self.mask_refine_btn.clicked.connect(self.app.refine_mask_contours_current_page)
        row_apply.addWidget(self.mask_refine_btn)

        row_apply.addStretch()
        mask_lay.addLayout(row_apply)

        self.mask_tool_brush_btn.setChecked(True)

        return _make_group("Mask", mask_lay)

    # ── Text tab callbacks ────────────────────────────────────────
    def _get_selected_blocks(self):
        return [b for b in self.app.ocr_blocks if b.selected]

    def eventFilter(self, obj, event):
        if obj is self.font_combo.view() and event.type() == QEvent.Type.Show:
            self._font_hover_timer.start()
        elif obj is self.font_combo.view() and event.type() == QEvent.Type.Hide:
            self._font_hover_timer.stop()
            # Commit highlighted font once popup closes, then clear preview state.
            if self._font_preview_active:
                chosen_family = self.font_combo.currentFont().family()
                originals = list(self._font_preview_originals)
                for block, orig_family in originals:
                    block.font_family = orig_family
                if originals and any(orig_family != chosen_family for _, orig_family in originals):
                    self._apply_to_selected(lambda b: setattr(b, "font_family", chosen_family))
                else:
                    self.app.update_display()
                self._font_preview_active = False
                self._font_preview_originals = []
        elif obj is self.font_combo.view().viewport():
            if event.type() == QEvent.Type.MouseMove:
                pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
                self._preview_font_under_pos(pos)
            elif event.type() == QEvent.Type.Wheel:
                QTimer.singleShot(0, self._preview_font_under_cursor)
        return super().eventFilter(obj, event)

    def _preview_font_under_cursor(self):
        view = self.font_combo.view()
        pos = view.viewport().mapFromGlobal(QCursor.pos())
        self._preview_font_under_pos(pos)

    def _preview_font_under_pos(self, pos):
        view = self.font_combo.view()
        index = view.indexAt(pos)
        if not index.isValid():
            return
        self._preview_font_index(index)

    def _on_font_item_entered(self, index):
        if index.isValid():
            self._preview_font_index(index)

    def _preview_font_index(self, index):
        if not index.isValid():
            return
        view = self.font_combo.view()
        try:
            view.selectionModel().setCurrentIndex(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect,
            )
        except Exception:
            pass
        view.setCurrentIndex(index)
        if self.font_combo.currentIndex() != index.row():
            self.font_combo.setCurrentIndex(index.row())
        else:
            self._preview_font_family(str(index.data()))

    def _preview_font_family(self, family_text):
        selected = self._get_selected_blocks()
        if not selected:
            return
        family = str(family_text).strip()
        if not family:
            return
        if not self._font_preview_active:
            self._font_preview_active = True
            self._font_preview_originals = [(block, block.font_family) for block in selected]
        for block in selected:
            block.font_family = family
        self.app.update_display()

    def _update_background_controls_enabled(self, block=None):
        has_selected_block = True
        if block is None:
            selected = self._get_selected_blocks()
            block = selected[0] if selected else None
            has_selected_block = block is not None

        if block is not None:
            has_background = not bool(block.background_transparent)
            is_rounded = block.shape == "rounded_rectangle"
        else:
            has_background = self.bg_combo.currentIndex() != 0
            is_rounded = self.shape_combo.currentIndex() == 1

        if not has_selected_block:
            has_background = False
            is_rounded = False

        if not has_selected_block:
            opacity_tip = "Chọn Text Box trước."
            corner_tip = "Chọn Text Box trước."
        else:
            opacity_tip = "Nền trong suốt: không chỉnh Opacity."
            corner_tip = "Chỉ chỉnh khi dạng Bo góc."

        self._set_dimmed_control_state(self.bg_opacity_spin, has_background, opacity_tip)
        self._set_dimmed_control_state(self.corner_radius_spin, is_rounded, corner_tip)
        self.btn_bg_color.setEnabled(self.bg_combo.currentIndex() == 2)

    def _set_dimmed_control_state(self, control, enabled, disabled_tooltip):
        control.setEnabled(bool(enabled))
        if enabled:
            control.setStyleSheet("")
            control.setToolTip("")
        else:
            control.setStyleSheet(
                "QPushButton { background: #eceff3; color: #8b93a1; border: 1px dashed #c0c8d2; }"
            )
            control.setToolTip(disabled_tooltip)

    def update_from_selection(self):
        """Update controls from selected block, else fallback to currently selected style preset."""
        selected = self._get_selected_blocks()
        if not selected:
            current_style = self.style_preset_combo.currentText()
            styles = self.app.settings.value("saved_styles", {}, type=dict)
            preset = styles.get(current_style)
            if preset:
                self._sync_controls_from_style_preset(preset)
                self._set_style_combo_text(current_style)
            else:
                self._update_background_controls_enabled(None)
            return
        block = selected[0]
        self.font_combo.blockSignals(True)
        self.size_spin.blockSignals(True)
        self.vertical_text_check.blockSignals(True)
        self.bold_check.blockSignals(True)
        self.italic_check.blockSignals(True)
        self.underline_check.blockSignals(True)
        self.h_align_combo.blockSignals(True)
        self.v_align_combo.blockSignals(True)
        self.warp_type_combo.blockSignals(True)
        self.warp_amount_spin.blockSignals(True)
        self.check_outline.blockSignals(True)
        self.spin_outline.blockSignals(True)
        self.check_glow.blockSignals(True)
        self.spin_glow.blockSignals(True)
        self.bg_combo.blockSignals(True)
        self.bg_opacity_spin.blockSignals(True)
        self.shape_combo.blockSignals(True)
        self.corner_radius_spin.blockSignals(True)

        self.font_combo.setCurrentFont(QFont(block.font_family))
        self.size_spin.setValue(int(block.font_size))
        self.vertical_text_check.setChecked(bool(getattr(block, "vertical_text", False)))
        self.bold_check.setChecked(bool(getattr(block, "font_bold", False)))
        self.italic_check.setChecked(bool(getattr(block, "font_italic", False)))
        self.underline_check.setChecked(bool(getattr(block, "font_underline", False)))
        h_map = {"left": 0, "center": 1, "right": 2, "justify": 3}
        v_map = {"top": 0, "center": 1, "bottom": 2}
        self.h_align_combo.setCurrentIndex(h_map.get(getattr(block, "h_align", "center"), 1))
        self.v_align_combo.setCurrentIndex(v_map.get(getattr(block, "v_align", "center"), 1))
        warp_map = {"none": 0, "arc": 1, "flag": 2, "bulge": 3, "twist": 4, "wave": 5}
        self.warp_type_combo.setCurrentIndex(warp_map.get(getattr(block, "warp_type", "none"), 0))
        self.warp_amount_spin.setValue(int(getattr(block, "warp_amount", 0)))
        self.check_outline.setChecked(block.has_outline)
        self.spin_outline.setValue(block.outline_thickness)
        self.check_glow.setChecked(block.has_glow)
        self.spin_glow.setValue(block.glow_thickness)

        if block.background_transparent:
            self.bg_combo.setCurrentIndex(0)
        elif block.background_color == QColor(255, 255, 255):
            self.bg_combo.setCurrentIndex(1)
        else:
            self.bg_combo.setCurrentIndex(2)
        self.bg_opacity_spin.setValue(int(round(float(block.background_opacity) * 100)))

        shape_idx = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(block.shape, 0)
        self.shape_combo.setCurrentIndex(shape_idx)
        self.corner_radius_spin.setValue(int(block.corner_radius))
        self._update_color_button_previews(block)

        self.font_combo.blockSignals(False)
        self.size_spin.blockSignals(False)
        self.vertical_text_check.blockSignals(False)
        self.bold_check.blockSignals(False)
        self.italic_check.blockSignals(False)
        self.underline_check.blockSignals(False)
        self.h_align_combo.blockSignals(False)
        self.v_align_combo.blockSignals(False)
        self.warp_type_combo.blockSignals(False)
        self.warp_amount_spin.blockSignals(False)
        self.check_outline.blockSignals(False)
        self.spin_outline.blockSignals(False)
        self.check_glow.blockSignals(False)
        self.spin_glow.blockSignals(False)
        self.bg_combo.blockSignals(False)
        self.bg_opacity_spin.blockSignals(False)
        self.shape_combo.blockSignals(False)
        self.corner_radius_spin.blockSignals(False)
        self._update_background_controls_enabled(block)
        self._sync_style_combo_to_block(block)

    def _apply_to_selected(self, setter, clear_rich_text=True):
        self.app.save_undo()
        lang_idx = self.app.display_lang_index

        def _apply(block):
            setter(block)
            if clear_rich_text and hasattr(block, 'html_text'):
                block.html_text.pop(lang_idx, None)

        # Highest priority: if user selected one or more blocks, apply to selected only.
        selected = self._get_selected_blocks()
        if selected:
            for block in selected:
                _apply(block)
            self.app.update_display()
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            self.update_from_selection()
            return

        # Scope: all pages
        if self.scope_all_btn.isChecked():
            for path in self.app.image_paths:
                blocks = self.app.image_ocr_data.get(path, [])
                for block in blocks:
                    _apply(block)
                self.app.image_ocr_data[path] = blocks
            if self.app.image_path:
                self.app.ocr_blocks = self.app.image_ocr_data.get(self.app.image_path, self.app.ocr_blocks)
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            self.app.update_display()
            return

        # Scope: current page (all blocks in current page)
        if self.scope_current_btn.isChecked():
            for block in self.app.ocr_blocks:
                _apply(block)
            if self.app.image_path:
                self.app.image_ocr_data[self.app.image_path] = self.app.ocr_blocks
            self.app.update_display()
            self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
            return

        # Scope selected but no block selected: nothing to apply.
        return

    def _on_font_changed(self, font):
        if self.font_combo.view().isVisible():
            self._preview_font_family(font.family())
            return
        self._apply_to_selected(lambda b: setattr(b, 'font_family', font.family()))

    def _on_size_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'font_size', val))

    def _on_vertical_text_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'vertical_text', bool(checked)))

    def _on_bold_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'font_bold', bool(checked)))

    def _on_italic_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'font_italic', bool(checked)))

    def _on_underline_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'font_underline', bool(checked)))

    def _on_h_align_changed(self, idx):
        mapping = {0: "left", 1: "center", 2: "right", 3: "justify"}
        self._apply_to_selected(lambda b: setattr(b, 'h_align', mapping.get(idx, "center")))

    def _on_v_align_changed(self, idx):
        mapping = {0: "top", 1: "center", 2: "bottom"}
        self._apply_to_selected(lambda b: setattr(b, 'v_align', mapping.get(idx, "center")))

    def _on_warp_type_changed(self, idx):
        mapping = {0: "none", 1: "arc", 2: "flag", 3: "bulge", 4: "twist", 5: "wave"}
        self._apply_to_selected(lambda b: setattr(b, 'warp_type', mapping.get(idx, "none")))

    def _on_warp_amount_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'warp_amount', int(val)))

    def _on_bg_changed(self, idx):
        def setter(b):
            if idx == 0:
                b.background_transparent = True
            elif idx == 1:
                b.background_transparent = False
                b.background_color = QColor(255, 255, 255)
            else:
                b.background_transparent = False
        self._apply_to_selected(setter)
        self._update_background_controls_enabled()

    def _on_shape_changed(self, idx):
        shape_map = {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}
        self._apply_to_selected(lambda b: setattr(b, 'shape', shape_map.get(idx, "rectangle")))
        self._update_background_controls_enabled()

    def _on_bg_opacity_changed(self, val):
        opacity = max(0.0, min(1.0, float(val) / 100.0))
        self._apply_to_selected(lambda b: setattr(b, 'background_opacity', opacity))

    def _on_corner_radius_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'corner_radius', int(val)))

    def _on_outline_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'has_outline', checked))

    def _on_outline_thickness_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'outline_thickness', val))

    def _on_glow_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'has_glow', checked))

    def _on_glow_thickness_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'glow_thickness', val))

    def _on_scope_button_clicked(self, button, btn2, btn3, scope_all_pages):
        """Handle scope button clicks. Set one button checked, uncheck others."""
        button.blockSignals(True)
        btn2.blockSignals(True)
        btn3.blockSignals(True)
        
        button.setChecked(True)
        btn2.setChecked(False)
        btn3.setChecked(False)
        
        button.blockSignals(False)
        btn2.blockSignals(False)
        btn3.blockSignals(False)

        # Update app's edit mode based on scope
        self.app.edit_all_pages_mode = (scope_all_pages is True)

    def _target_button(self, target):
        return {
            "text": self.btn_text_color,
            "bg": self.btn_bg_color,
            "outline": self.btn_outline_color,
            "glow": self.btn_glow_color,
        }.get(target)

    def _remember_recent_color(self, color):
        hex_color = QColor(color).name().upper()
        if hex_color in self._recent_colors:
            self._recent_colors.remove(hex_color)
        self._recent_colors.insert(0, hex_color)
        self._recent_colors = self._recent_colors[:10]

    def _preview_color_for_selected(self, target, color):
        attr_map = {
            "text": "text_color",
            "bg": "background_color",
            "outline": "outline_color",
            "glow": "glow_color",
        }
        attr = attr_map.get(target)
        if not attr:
            return
        selected = self._get_selected_blocks()
        if not selected:
            return
        for block in selected:
            setattr(block, attr, QColor(color))
            if target == "bg":
                block.background_transparent = False
        button = self._target_button(target)
        if button:
            self._set_color_button_preview(button, color)
        self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
        self.app.update_display()

    def _commit_color_change(self, target, color):
        attr_map = {
            "text": "text_color",
            "bg": "background_color",
            "outline": "outline_color",
            "glow": "glow_color",
        }
        attr = attr_map.get(target)
        if not attr:
            return

        selected = self._get_selected_blocks()
        if selected:
            self.app.save_undo()
            self._preview_color_for_selected(target, color)
            self.update_from_selection()
        else:
            if target == "bg" and self.bg_combo.currentIndex() == 0:
                self.bg_combo.setCurrentIndex(2)
            self._apply_to_selected(lambda b: setattr(b, attr, QColor(color)))
            button = self._target_button(target)
            if button:
                self._set_color_button_preview(button, color)

        self._remember_recent_color(color)

    def _open_advanced_color_dialog(self, target):
        attr_map = {
            "text": "text_color",
            "bg": "background_color",
            "outline": "outline_color",
            "glow": "glow_color",
        }
        attr = attr_map.get(target)
        if not attr:
            return

        selected = self._get_selected_blocks()
        if selected:
            original_colors = [QColor(getattr(block, attr)) for block in selected]
            initial_color = QColor(getattr(selected[0], attr))

            dialog = QColorDialog(self)
            dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
            dialog.setCurrentColor(initial_color)
            dialog.currentColorChanged.connect(lambda c: self._preview_color_for_selected(target, c))

            accepted = dialog.exec() == QColorDialog.DialogCode.Accepted
            if accepted:
                chosen = dialog.currentColor()
                for block, original in zip(selected, original_colors):
                    setattr(block, attr, original)
                self._commit_color_change(target, chosen)
            else:
                for block, original in zip(selected, original_colors):
                    setattr(block, attr, original)
                self.update_from_selection()
                self.app.block_list_panel.update_blocks(self.app.ocr_blocks)
                self.app.update_display()
            return

        color = QColorDialog.getColor(parent=self)
        if color.isValid():
            self._commit_color_change(target, color)

    def _show_color_palette(self, target, anchor_button):
        menu = QMenu(self)
        container = QWidget(menu)
        root = QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Save originals so hover can be restored when palette closes without commit
        attr = {"text": "text_color", "bg": "background_color",
                "outline": "outline_color", "glow": "glow_color"}.get(target)
        sel_blocks = self._get_selected_blocks()
        originals = [QColor(getattr(b, attr)) for b in sel_blocks] if sel_blocks and attr else []
        _committed = [False]

        def _hover_preview(hex_color):
            if not sel_blocks or not attr:
                return
            for block in sel_blocks:
                setattr(block, attr, QColor(hex_color))
                if target == "bg":
                    block.background_transparent = False
            btn = self._target_button(target)
            if btn:
                self._set_color_button_preview(btn, QColor(hex_color))
            self.app.update_display()

        def _restore():
            if _committed[0] or not sel_blocks or not attr:
                return
            for block, orig in zip(sel_blocks, originals):
                setattr(block, attr, orig)
            if originals:
                btn = self._target_button(target)
                if btn:
                    self._set_color_button_preview(btn, originals[0])
            self.app.update_display()

        def _commit(hex_color):
            _committed[0] = True
            # Restore originals so undo captures original state, then commit new color
            for block, orig in zip(sel_blocks, originals):
                setattr(block, attr, orig)
            self._commit_color_change(target, QColor(hex_color))
            menu.close()

        menu.aboutToHide.connect(_restore)

        def _make_swatch(hex_color, border="#888"):
            btn = ColorSwatchButton()
            btn.setFixedSize(20, 20)
            btn.setToolTip(hex_color)
            btn.setStyleSheet(
                f"ColorSwatchButton {{ background-color: {hex_color}; border: 1px solid {border}; }}"
                f"ColorSwatchButton:hover {{ border: 2px solid #333; }}"
            )
            btn.hovered.connect(lambda c=hex_color: _hover_preview(c))
            btn.unhovered.connect(_restore)
            btn.clicked.connect(lambda _, c=hex_color: _commit(c))
            return btn

        root.addWidget(QLabel("<b>Theme Colors</b>"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(3)
        for i, hex_color in enumerate(self._palette_colors):
            grid.addWidget(_make_swatch(hex_color), i // 10, i % 10)
        root.addLayout(grid)

        if self._recent_colors:
            root.addWidget(QLabel("<b>Recent Colors</b>"))
            recent_row = QHBoxLayout()
            recent_row.setSpacing(3)
            for hex_color in self._recent_colors[:10]:
                recent_row.addWidget(_make_swatch(hex_color, border="#777"))
            root.addLayout(recent_row)

        more_btn = QPushButton("More Colors…")
        more_btn.clicked.connect(lambda: (menu.close(), self._open_advanced_color_dialog(target)))
        root.addWidget(more_btn)

        action = QWidgetAction(menu)
        action.setDefaultWidget(container)
        menu.addAction(action)
        menu.exec(anchor_button.mapToGlobal(anchor_button.rect().bottomLeft()))

    def _pick_color(self, target, anchor_button=None):
        button = anchor_button or self._target_button(target)
        if not button:
            return
        self._show_color_palette(target, button)

    def _set_color_button_preview(self, button, color):
        """Show color swatch icon so preview is always visible across styles/platforms."""
        if not isinstance(color, QColor):
            color = QColor(color)
        button.setText("")
        button.setToolTip(color.name().upper())
        swatch = QPixmap(16, 16)
        swatch.fill(color)
        button.setIcon(QIcon(swatch))
        button.setIconSize(QSize(16, 16))
        button.setStyleSheet(
            f"QPushButton {{ background-color: {color.name()}; border: 1px solid #666; border-radius: 2px; }}"
        )

    def _update_color_button_previews(self, block):
        self._set_color_button_preview(self.btn_text_color, block.text_color)
        self._set_color_button_preview(self.btn_bg_color, block.background_color)
        self._set_color_button_preview(self.btn_outline_color, block.outline_color)
        self._set_color_button_preview(self.btn_glow_color, block.glow_color)

    # ── Style presets ─────────────────────────────────────────────
    def _refresh_style_presets(self):
        self.style_preset_combo.blockSignals(True)
        current_text = self.style_preset_combo.currentText() if hasattr(self, "style_preset_combo") else ""
        self.style_preset_combo.clear()
        styles = self.app.settings.value("saved_styles", {}, type=dict)
        if styles:
            self.style_preset_combo.addItems(styles.keys())
        else:
            self.style_preset_combo.addItem("Chưa có style")
        if current_text == self.CUSTOM_STYLE_NAME and self.style_preset_combo.findText(self.CUSTOM_STYLE_NAME) == -1:
            self.style_preset_combo.addItem(self.CUSTOM_STYLE_NAME)
        if current_text and self.style_preset_combo.findText(current_text) != -1:
            self.style_preset_combo.setCurrentText(current_text)
        self.style_preset_combo.blockSignals(False)
        if hasattr(self, "btn_apply_style"):
            self._update_style_buttons_state()

    def _update_style_buttons_state(self):
        current = self.style_preset_combo.currentText()
        has_style = current not in ("Chưa có style", self.CUSTOM_STYLE_NAME)
        self.btn_apply_style.setEnabled(has_style)

    def _on_style_preset_changed(self, name):
        """Update style button state and sync controls when preset selection changes."""
        self._update_style_buttons_state()
        if name == self.CUSTOM_STYLE_NAME:
            return
        styles = self.app.settings.value("saved_styles", {}, type=dict)
        preset = styles.get(name)
        if preset:
            if self._get_selected_blocks():
                self._apply_selected_style_preset()
            else:
                self._sync_controls_from_style_preset(preset)

    def _set_style_combo_text(self, name):
        self.style_preset_combo.blockSignals(True)
        if self.style_preset_combo.findText(name) == -1:
            self.style_preset_combo.addItem(name)
        self.style_preset_combo.setCurrentText(name)
        self.style_preset_combo.blockSignals(False)
        self._update_style_buttons_state()

    def _block_style_data(self, block):
        return {
            "font_family": block.font_family,
            "font_size": int(block.font_size),
            "vertical_text": bool(getattr(block, "vertical_text", False)),
            "h_align": getattr(block, "h_align", "center"),
            "v_align": getattr(block, "v_align", "center"),
            "font_bold": bool(getattr(block, "font_bold", False)),
            "font_italic": bool(getattr(block, "font_italic", False)),
            "font_underline": bool(getattr(block, "font_underline", False)),
            "warp_type": getattr(block, "warp_type", "none"),
            "warp_amount": int(getattr(block, "warp_amount", 0)),
            "text_color": QColor(block.text_color).name(),
            "bg_transparent": bool(block.background_transparent),
            "background_color": QColor(block.background_color).name(),
            "background_opacity": float(block.background_opacity),
            "shape": block.shape,
            "corner_radius": int(block.corner_radius),
            "has_outline": bool(block.has_outline),
            "outline_color": QColor(block.outline_color).name(),
            "outline_thickness": int(block.outline_thickness),
            "has_glow": bool(block.has_glow),
            "glow_color": QColor(block.glow_color).name(),
            "glow_thickness": int(block.glow_thickness),
        }

    def _preset_style_data(self, preset):
        return {
            "font_family": preset.get("font_family", "Comic Sans MS"),
            "font_size": int(preset.get("font_size", 12)),
            "vertical_text": bool(preset.get("vertical_text", False)),
            "h_align": preset.get("h_align", "center"),
            "v_align": preset.get("v_align", "center"),
            "font_bold": bool(preset.get("font_bold", False)),
            "font_italic": bool(preset.get("font_italic", False)),
            "font_underline": bool(preset.get("font_underline", False)),
            "warp_type": preset.get("warp_type", "none"),
            "warp_amount": int(preset.get("warp_amount", 0)),
            "text_color": QColor(preset.get("text_color", "#000000")).name(),
            "bg_transparent": bool(preset.get("bg_transparent", True)),
            "background_color": QColor(preset.get("background_color", "#ffffff")).name(),
            "background_opacity": float(preset.get("background_opacity", 1.0)),
            "shape": preset.get("shape", "rectangle"),
            "corner_radius": int(preset.get("corner_radius", 10)),
            "has_outline": bool(preset.get("has_outline", True)),
            "outline_color": QColor(preset.get("outline_color", "#ffffff")).name(),
            "outline_thickness": int(preset.get("outline_thickness", 4)),
            "has_glow": bool(preset.get("has_glow", False)),
            "glow_color": QColor(preset.get("glow_color", "#ffffff")).name(),
            "glow_thickness": int(preset.get("glow_thickness", 10)),
        }

    def _sync_style_combo_to_block(self, block):
        styles = self.app.settings.value("saved_styles", {}, type=dict)
        block_data = self._block_style_data(block)
        matched_name = None
        for name, preset in styles.items():
            if self._preset_style_data(preset) == block_data:
                matched_name = name
                break
        if matched_name:
            self._set_style_combo_text(matched_name)
        else:
            self._set_style_combo_text(self.CUSTOM_STYLE_NAME)

    def _apply_selected_style_preset(self):
        name = self.style_preset_combo.currentText()
        styles = self.app.settings.value("saved_styles", {}, type=dict)
        preset = styles.get(name)
        if not preset:
            return
        def setter(b):
            b.font_family = preset.get("font_family", b.font_family)
            b.font_size = preset.get("font_size", b.font_size)
            b.vertical_text = bool(preset.get("vertical_text", getattr(b, "vertical_text", False)))
            b.h_align = preset.get("h_align", getattr(b, "h_align", "center"))
            b.v_align = preset.get("v_align", getattr(b, "v_align", "center"))
            b.font_bold = bool(preset.get("font_bold", getattr(b, "font_bold", False)))
            b.font_italic = bool(preset.get("font_italic", getattr(b, "font_italic", False)))
            b.font_underline = bool(preset.get("font_underline", getattr(b, "font_underline", False)))
            b.warp_type = preset.get("warp_type", getattr(b, "warp_type", "none"))
            b.warp_amount = int(preset.get("warp_amount", getattr(b, "warp_amount", 0)))
            b.text_color = QColor(preset.get("text_color", b.text_color.name()))
            b.has_outline = preset.get("has_outline", b.has_outline)
            b.outline_color = QColor(preset.get("outline_color", b.outline_color.name()))
            b.outline_thickness = preset.get("outline_thickness", b.outline_thickness)
            b.has_glow = preset.get("has_glow", b.has_glow)
            b.glow_color = QColor(preset.get("glow_color", b.glow_color.name()))
            b.glow_thickness = preset.get("glow_thickness", b.glow_thickness)
            b.background_transparent = preset.get("bg_transparent", b.background_transparent)
            b.background_color = QColor(preset.get("background_color", b.background_color.name()))
            b.background_opacity = preset.get("background_opacity", b.background_opacity)
            b.shape = preset.get("shape", b.shape)
            b.corner_radius = preset.get("corner_radius", b.corner_radius)
        self._apply_to_selected(setter)
        self._sync_controls_from_style_preset(preset)

    def _sync_controls_from_style_preset(self, preset):
        """Sync edit controls with a style preset, even when no block is selected."""
        if not preset:
            return

        self.font_combo.blockSignals(True)
        self.size_spin.blockSignals(True)
        self.vertical_text_check.blockSignals(True)
        self.bold_check.blockSignals(True)
        self.italic_check.blockSignals(True)
        self.underline_check.blockSignals(True)
        self.h_align_combo.blockSignals(True)
        self.v_align_combo.blockSignals(True)
        self.warp_type_combo.blockSignals(True)
        self.warp_amount_spin.blockSignals(True)
        self.check_outline.blockSignals(True)
        self.spin_outline.blockSignals(True)
        self.check_glow.blockSignals(True)
        self.spin_glow.blockSignals(True)
        self.bg_combo.blockSignals(True)
        self.bg_opacity_spin.blockSignals(True)
        self.shape_combo.blockSignals(True)
        self.corner_radius_spin.blockSignals(True)

        self.font_combo.setCurrentFont(QFont(preset.get("font_family", self.font_combo.currentFont().family())))
        self.size_spin.setValue(int(preset.get("font_size", self.size_spin.value())))
        self.vertical_text_check.setChecked(bool(preset.get("vertical_text", False)))
        self.bold_check.setChecked(bool(preset.get("font_bold", False)))
        self.italic_check.setChecked(bool(preset.get("font_italic", False)))
        self.underline_check.setChecked(bool(preset.get("font_underline", False)))
        h_map = {"left": 0, "center": 1, "right": 2, "justify": 3}
        v_map = {"top": 0, "center": 1, "bottom": 2}
        self.h_align_combo.setCurrentIndex(h_map.get(preset.get("h_align", "center"), 1))
        self.v_align_combo.setCurrentIndex(v_map.get(preset.get("v_align", "center"), 1))
        warp_map = {"none": 0, "arc": 1, "flag": 2, "bulge": 3, "twist": 4, "wave": 5}
        self.warp_type_combo.setCurrentIndex(warp_map.get(preset.get("warp_type", "none"), 0))
        self.warp_amount_spin.setValue(int(preset.get("warp_amount", 0)))
        self.check_outline.setChecked(bool(preset.get("has_outline", self.check_outline.isChecked())))
        self.spin_outline.setValue(int(preset.get("outline_thickness", self.spin_outline.value())))
        self.check_glow.setChecked(bool(preset.get("has_glow", self.check_glow.isChecked())))
        self.spin_glow.setValue(int(preset.get("glow_thickness", self.spin_glow.value())))

        bg_transparent = bool(preset.get("bg_transparent", True))
        bg_color = QColor(preset.get("background_color", "#ffffff"))
        if bg_transparent:
            self.bg_combo.setCurrentIndex(0)
        elif bg_color == QColor(255, 255, 255):
            self.bg_combo.setCurrentIndex(1)
        else:
            self.bg_combo.setCurrentIndex(2)
        self.bg_opacity_spin.setValue(int(round(float(preset.get("background_opacity", 1.0)) * 100)))

        shape_idx = {"rectangle": 0, "rounded_rectangle": 1, "ellipse": 2}.get(
            preset.get("shape", "rectangle"), 0
        )
        self.shape_combo.setCurrentIndex(shape_idx)
        self.corner_radius_spin.setValue(int(preset.get("corner_radius", 10)))

        self.font_combo.blockSignals(False)
        self.size_spin.blockSignals(False)
        self.vertical_text_check.blockSignals(False)
        self.bold_check.blockSignals(False)
        self.italic_check.blockSignals(False)
        self.underline_check.blockSignals(False)
        self.h_align_combo.blockSignals(False)
        self.v_align_combo.blockSignals(False)
        self.warp_type_combo.blockSignals(False)
        self.warp_amount_spin.blockSignals(False)
        self.check_outline.blockSignals(False)
        self.spin_outline.blockSignals(False)
        self.check_glow.blockSignals(False)
        self.spin_glow.blockSignals(False)
        self.bg_combo.blockSignals(False)
        self.bg_opacity_spin.blockSignals(False)
        self.shape_combo.blockSignals(False)
        self.corner_radius_spin.blockSignals(False)

        self._update_background_controls_enabled(None)
        self._update_color_button_previews(type("_Tmp", (), {
            "text_color": QColor(preset.get("text_color", "#000000")),
            "background_color": QColor(preset.get("background_color", "#ffffff")),
            "outline_color": QColor(preset.get("outline_color", "#000000")),
            "glow_color": QColor(preset.get("glow_color", "#ffffff")),
        })())

    def _save_style(self):
        from PyQt6.QtWidgets import QInputDialog, QLineEdit
        selected = self._get_selected_blocks()
        block = selected[0] if selected else None
        default_name = self.style_preset_combo.currentText() or ""
        if default_name in ("Chưa có style", self.CUSTOM_STYLE_NAME):
            default_name = self.CUSTOM_STYLE_NAME
        name, ok = QInputDialog.getText(
            self,
            "Lưu Style",
            "Tên Style:",
            QLineEdit.EchoMode.Normal,
            default_name,
        )
        if not ok or not name:
            return
        if block:
            style_data = {
                "font_family": block.font_family,
                "font_size": int(block.font_size),
                "vertical_text": bool(getattr(block, "vertical_text", False)),
                "h_align": getattr(block, "h_align", "center"),
                "v_align": getattr(block, "v_align", "center"),
                "font_bold": bool(getattr(block, "font_bold", False)),
                "font_italic": bool(getattr(block, "font_italic", False)),
                "font_underline": bool(getattr(block, "font_underline", False)),
                "warp_type": getattr(block, "warp_type", "none"),
                "warp_amount": int(getattr(block, "warp_amount", 0)),
                "text_color": block.text_color.name(),
                "bg_transparent": block.background_transparent,
                "background_color": block.background_color.name(),
                "background_opacity": block.background_opacity,
                "shape": block.shape,
                "corner_radius": block.corner_radius,
                "has_outline": block.has_outline,
                "outline_color": block.outline_color.name(),
                "outline_thickness": block.outline_thickness,
                "has_glow": block.has_glow,
                "glow_color": block.glow_color.name(),
                "glow_thickness": block.glow_thickness,
            }
        else:
            bg_idx = self.bg_combo.currentIndex()
            bg_transparent = bg_idx == 0
            bg_color = QColor("#ffffff") if bg_idx == 1 else QColor(self.btn_bg_color.toolTip() or "#ffffff")
            shape_map = {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}
            style_data = {
                "font_family": self.font_combo.currentFont().family(),
                "font_size": int(self.size_spin.value()),
                "vertical_text": self.vertical_text_check.isChecked(),
                "h_align": {0: "left", 1: "center", 2: "right", 3: "justify"}.get(self.h_align_combo.currentIndex(), "center"),
                "v_align": {0: "top", 1: "center", 2: "bottom"}.get(self.v_align_combo.currentIndex(), "center"),
                "font_bold": self.bold_check.isChecked(),
                "font_italic": self.italic_check.isChecked(),
                "font_underline": self.underline_check.isChecked(),
                "warp_type": {0: "none", 1: "arc", 2: "flag", 3: "bulge", 4: "twist", 5: "wave"}.get(self.warp_type_combo.currentIndex(), "none"),
                "warp_amount": int(self.warp_amount_spin.value()),
                "text_color": QColor(self.btn_text_color.toolTip() or "#000000").name(),
                "bg_transparent": bg_transparent,
                "background_color": bg_color.name(),
                "background_opacity": float(self.bg_opacity_spin.value()) / 100.0,
                "shape": shape_map.get(self.shape_combo.currentIndex(), "rectangle"),
                "corner_radius": int(self.corner_radius_spin.value()),
                "has_outline": self.check_outline.isChecked(),
                "outline_color": QColor(self.btn_outline_color.toolTip() or "#ffffff").name(),
                "outline_thickness": int(self.spin_outline.value()),
                "has_glow": self.check_glow.isChecked(),
                "glow_color": QColor(self.btn_glow_color.toolTip() or "#ffffff").name(),
                "glow_thickness": int(self.spin_glow.value()),
            }
        saved = self.app.settings.value("saved_styles", {}, type=dict)
        saved[name] = style_data
        self.app.settings.setValue("saved_styles", saved)
        self._refresh_style_presets()
        self.style_preset_combo.setCurrentText(name)
        self._update_style_buttons_state()
        self.app._refresh_trans_visual_styles()
        self.app.show_toast(f"Đã lưu style: {name}")

    def _delete_style(self):
        from PyQt6.QtWidgets import QMessageBox
        name = self.style_preset_combo.currentText()
        if name == "Chưa có style":
            return
        if QMessageBox.question(self, "Xóa Style", f"Xóa style '{name}'?") != QMessageBox.StandardButton.Yes:
            return
        saved = self.app.settings.value("saved_styles", {}, type=dict)
        saved.pop(name, None)
        self.app.settings.setValue("saved_styles", saved)
        self._refresh_style_presets()
        self.app._refresh_trans_visual_styles()
        self.app.show_toast(f"Đã xóa style: {name}", "#e67e22")

    # ── Mask tab callbacks ────────────────────────────────────────
    def _on_edit_scope_toggled(self, checked):
        self.app.toggle_edit_all_pages(checked)
        self.edit_scope_btn.setText("Chỉnh tất cả trang" if checked else "Chỉnh trang hiện tại")

    def _on_brush_size_changed(self, val):
        self.app.mask_brush_size = val

    def _on_brush_mode_toggled(self, checked):
        self.app.mask_brush_erase = checked
        self.brush_mode_btn.setText("Tẩy (RMB)" if checked else "Vẽ (LMB)")

    def _on_mask_tool_selected(self, tool_id):
        mode = "rect" if int(tool_id) == 1 else "brush"
        self.app.set_mask_tool_mode(mode)

    def _on_manual_tool_selected(self, tool_id):
        mode = "lasso" if int(tool_id) == 1 else "rect"
        self.app.set_manual_tool_mode(mode)

    def set_mask_tool_mode(self, mode):
        is_rect = str(mode).lower() == "rect"
        self.mask_tool_brush_btn.blockSignals(True)
        self.mask_tool_rect_btn.blockSignals(True)
        self.mask_tool_brush_btn.setChecked(not is_rect)
        self.mask_tool_rect_btn.setChecked(is_rect)
        self.mask_tool_brush_btn.blockSignals(False)
        self.mask_tool_rect_btn.blockSignals(False)

    def set_manual_tool_mode(self, mode):
        is_lasso = str(mode).lower() == "lasso"
        for key in ("edit", "ai"):
            rect_btn = getattr(self, f"manual_rect_btn_{key}", None)
            lasso_btn = getattr(self, f"manual_lasso_btn_{key}", None)
            if not rect_btn or not lasso_btn:
                continue
            rect_btn.blockSignals(True)
            lasso_btn.blockSignals(True)
            rect_btn.setChecked(not is_lasso)
            lasso_btn.setChecked(is_lasso)
            rect_btn.blockSignals(False)
            lasso_btn.blockSignals(False)

    # ── Translate tab callbacks ───────────────────────────────────
    def _on_provider_changed(self, provider_name):
        is_openai = (provider_name == "OpenAI Compatible")
        is_openai_cloud = (provider_name == "OpenAI (Cloud GPT)")
        is_hf = (provider_name == "Helsinki-NLP (HF)")

        provider_kind = {
            "Gemini": "Cloud",
            "OpenAI (Cloud GPT)": "Cloud",
            "OpenAI Compatible": "Offline/Local",
            "Google (Deep Translator)": "Cloud",
            "Bing (translators)": "Cloud",
            "Baidu (translators)": "Cloud",
            "Helsinki-NLP (HF)": "Offline/Local",
        }.get(provider_name, "Unknown")
        self.provider_kind_label.setText(f"Loại translator: {provider_kind}")
        # Update model list
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if is_openai:
            self.model_combo.addItems(["gemma3", "llama3", "qwen2.5", "mistral", "gpt-4o-mini", "gpt-4o"])
            self.model_combo.setEnabled(True)
        elif is_openai_cloud:
            self.model_combo.addItems(["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1", "gpt-5-mini"])
            self.model_combo.setEnabled(True)
        elif provider_name == "Gemini":
            from .translator import GEMINI_MODELS
            self.model_combo.addItems(GEMINI_MODELS)
            self.model_combo.setEnabled(True)
        elif is_hf:
            self.model_combo.addItems([
                "Helsinki-NLP/opus-mt-ja-en",
                "Helsinki-NLP/opus-mt-ja-vi",
                "Helsinki-NLP/opus-mt-en-vi",
                "Helsinki-NLP/opus-mt-vi-en",
            ])
            self.model_combo.setEnabled(True)
        else:
            self.model_combo.addItem("(Không cần model)")
            self.model_combo.setEnabled(False)
        self.model_combo.blockSignals(False)
        # Force re-create translator on next translate
        self.app.translator = None

    def _on_model_changed(self, model_name):
        """Reset translator when model selection changes."""
        self.app.translator = None

    def switch_to_edit_tab(self):
        self.setCurrentIndex(self.edit_tab_index)
