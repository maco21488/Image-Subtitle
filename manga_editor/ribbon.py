"""
Excel-style ribbon for MangaEditorPro.
Tabs: Tệp, Trang chủ, OCR, Dịch, Văn bản, Mask, Chỉnh sửa, Công cụ. Detailed text-box properties live in the side panel.
"""
from .i18n import tr, untr
import os
import time

from PyQt6.QtWidgets import (
    QWidget, QTabWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QLabel,
    QPushButton, QComboBox, QSpinBox, QFontComboBox, QCheckBox, QToolButton,
    QColorDialog, QFrame, QSizePolicy, QSlider, QLineEdit, QFormLayout,
    QWidgetAction, QMenu, QButtonGroup, QStackedWidget,
)
from PyQt6.QtGui import QFont, QColor, QIntValidator, QPixmap, QIcon, QCursor, QPainter, QKeySequence, QShortcut
from PyQt6.QtCore import Qt, pyqtSignal, QSize, QEvent, QTimer, QItemSelectionModel

from .icons import ICON_COLOR, ICON_COLOR_CHECKED, align_icon, icon, text_color_icon
from .builtin_fonts import DEFAULT_FONT_FAMILY
from .style_gallery import StyleCombo, StyleEditDialog, StyleGalleryPopup
from . import style_presets
from . import translation_prompt
from .ribbon_widgets import (
    RibbonGroup, SliderSpin, build_ribbon_page, hbox, set_tip, tool_button, vbox,
)
from .theme import ribbon_qss

_V_ALIGN_SPEC = (
    ("top", tr("Căn trên")), ("middle", tr("Căn giữa theo chiều dọc")), ("bottom", tr("Căn dưới")),
)
_H_ALIGN_SPEC = (
    ("left", tr("Căn trái")), ("center", tr("Căn giữa")), ("right", tr("Căn phải")), ("justify", tr("Căn đều")),
)
_ALIGN_LABELS = {
    "top": tr("Trên"), "middle": tr("Giữa"), "bottom": tr("Dưới"),
    "left": tr("Trái"), "center": tr("Giữa"), "right": tr("Phải"), "justify": tr("Đều"),
}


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
        self._mixed = False  # several values at once: the button shows nothing
        self.setText(str(init_val))
        self.setFixedWidth(46)
        self.clicked.connect(self._show_popup)

    # ── Drop-in API matching QSpinBox ──────────────────────────
    def value(self):
        return self._value

    def isMixed(self):
        return self._mixed

    def setMixed(self, mixed):
        self._mixed = bool(mixed)
        self.setText("" if self._mixed else str(self._value))

    def setValue(self, v):
        v = max(self._min, min(self._max, int(v)))
        if v != self._value or self._mixed:
            self._value = v
            self._mixed = False
            self.setText(str(v))
            self.valueChanged.emit(v)

    # blockSignals is inherited from QObject – no need to override

    # ── Popup ──────────────────────────────────────────────────
    def _show_popup(self):
        menu = QMenu(self)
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
            self._mixed = False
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
        self._font_popup_anchor = None
        self._font_activated_family = None
        self._font_popup_original_family = None
        self._font_hover_timer = QTimer(self)
        self._font_hover_timer.setInterval(30)
        self._font_hover_timer.timeout.connect(self._poll_font_hover)
        self._palette_colors = [
            "#000000", "#434343", "#666666", "#999999", "#B7B7B7", "#CCCCCC", "#D9D9D9", "#EFEFEF", "#F3F3F3", "#FFFFFF",
            "#980000", "#FF0000", "#FF9900", "#FFFF00", "#00FF00", "#00FFFF", "#4A86E8", "#0000FF", "#9900FF", "#FF00FF",
            "#E6B8AF", "#F4CCCC", "#FCE5CD", "#FFF2CC", "#D9EAD3", "#D0E0E3", "#C9DAF8", "#CFE2F3", "#D9D2E9", "#EAD1DC",
        ]
        self._collapsed = False
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(lambda: self.app.populate_recent_menu(self.recent_menu))
        self._tab_before_selection = None
        self._auto_switching = False
        self._coalesce_key = None
        self._coalesce_time = 0.0
        self._expanded_height = 138
        self.setFixedHeight(self._expanded_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(ribbon_qss())
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._build_property_widgets()
        self.file_tab_index = self.addTab(self._build_file_tab(), tr("Tệp"))
        self.home_tab_index = self.addTab(self._build_home_tab(), tr("Trang chủ"))
        self.ai_tab_index = self.addTab(self._build_ai_tab(last_lang), "OCR")
        self.translate_tab_index = self.addTab(self._build_translate_tab(), tr("Dịch"))
        self.edit_tab_index = self.addTab(self._build_text_tab(), tr("Văn bản"))
        self.mask_tab_index = self.addTab(self._build_mask_tab(), "Mask")
        self.image_tab_index = self.addTab(self._build_image_tab(), tr("Biên tập ảnh"))
        self.edit_menu_tab_index = self.addTab(self._build_edit_tab(), tr("Chỉnh sửa"))
        self.tools_tab_index = self.addTab(self._build_tools_tab(), tr("Công cụ"))
        self.setCurrentIndex(self.home_tab_index)
        self._build_corner_widgets()

        self.tabBarClicked.connect(self._on_tab_clicked)
        self.currentChanged.connect(self._on_current_tab_changed)
        self.tabBar().tabBarDoubleClicked.connect(lambda _index: self.toggle_collapsed())
        QShortcut(QKeySequence("Ctrl+F1"), self, activated=self.toggle_collapsed)
        if self.app.settings.value("ribbon_collapsed", False, type=bool):
            self.set_collapsed(True)

    # ── Collapse (double-click a tab or Ctrl+F1, like Excel) ─────────
    def toggle_collapsed(self):
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed):
        self._collapsed = bool(collapsed)
        stack = self.findChild(QStackedWidget)
        if stack is not None:
            stack.setVisible(not self._collapsed)
        self.setFixedHeight(self.tabBar().sizeHint().height() + 6 if self._collapsed else self._expanded_height)
        self.collapse_btn.setIcon(icon("chevron_down" if self._collapsed else "chevron_up", 18))
        set_tip(
            self.collapse_btn,
            tr("Mở rộng ribbon") if self._collapsed else tr("Thu gọn ribbon"),
            "Ctrl+F1",
            tr("Hoặc nhấp đúp vào tên tab"),
        )
        self.app.settings.setValue("ribbon_collapsed", self._collapsed)

    def _on_tab_clicked(self, _index):
        if self._collapsed:
            self.set_collapsed(False)

    def _build_corner_widgets(self):
        app = self.app
        quick = QWidget()
        quick.setObjectName("ribbonCorner")
        quick_lay = hbox(
            tool_button(
                "open", tr("Mở ảnh / PDF / CBZ"), app.open_image, shortcut="Ctrl+O",
                desc=tr("Mở ảnh, PDF hoặc truyện nén (CBZ, ZIP, RAR). Mũi tên để chọn trong 10 mục mở gần đây."),
                menu=self.recent_menu, split=True,
            ),
            tool_button(
                "import", tr("Nhập text từ file..."), app.load_project, shortcut="Ctrl+Shift+O",
                desc=tr("Nhập text từ file .mgt/.json vào các trang đang mở (không đổi file project đang dùng)"),
            ),
            tool_button(
                "delete_page", tr("Bỏ nạp JSON"), app.unload_loaded_json,
                desc=tr("Gỡ toàn bộ text box và mask đang nạp, chỉ giữ ảnh. File JSON trên đĩa không bị xóa."),
            ),
            tool_button("save", tr("Lưu project (.mgt)"), app.auto_save_project, shortcut="Ctrl+S"),
            tool_button("undo", tr("Hoàn tác"), app.undo_action, shortcut="Ctrl+Z"),
            tool_button("redo", tr("Làm lại"), app.redo_action, shortcut="Ctrl+Y"),
            spacing=1,
        )
        quick_lay.setContentsMargins(4, 0, 8, 0)
        quick.setLayout(quick_lay)
        self.setCornerWidget(quick, Qt.Corner.TopLeftCorner)

        right = QWidget()
        right.setObjectName("ribbonCorner")
        self.collapse_btn = tool_button("chevron_up", tr("Thu gọn ribbon"), self.toggle_collapsed, shortcut="Ctrl+F1")
        right_lay = hbox(
            self._build_display_group("edit"),
            tool_button("help", tr("Phím tắt"), app.show_shortcuts, desc=tr("Xem danh sách phím tắt")),
            tool_button(
                "sync", tr("Kiểm tra cập nhật"), app.check_for_updates,
                desc=tr("Tìm bản mới trên GitHub và cài đặt ngay trong ứng dụng"),
            ),
            tool_button(
                "translate", tr("Ngôn ngữ giao diện"), app.change_language,
                desc=tr("Đổi ngôn ngữ giao diện (cần khởi động lại ứng dụng)"),
            ),
            self.collapse_btn,
            spacing=6,
        )
        right_lay.setContentsMargins(4, 0, 4, 0)
        right.setLayout(right_lay)
        self.setCornerWidget(right, Qt.Corner.TopRightCorner)

    # ── Tab: Tệp (was the File menu) ──────────────────────────────
    def _build_file_tab(self):
        app = self.app

        def big(icon_name, text, title, slot, shortcut="", desc=""):
            return tool_button(icon_name, title, slot, text=text, large=True, shortcut=shortcut, desc=desc)

        open_group = RibbonGroup(tr("Mở"), hbox(
            big("open", tr("Mở ảnh"), tr("Mở ảnh / PDF / CBZ"), app.open_image, "Ctrl+O",
                tr("Mở ảnh, PDF hoặc truyện nén (CBZ, ZIP, RAR)")),
            big("layers", tr("Nhập text"), tr("Nhập text từ file .mgt/.json"), app.load_project, "Ctrl+Shift+O",
                tr("Nhập text từ file .mgt/.json vào các trang đang mở (không đổi file project đang dùng)")),
            big("delete_page", tr("Bỏ nạp JSON"), tr("Bỏ nạp JSON"), app.unload_loaded_json,
                desc=tr("Gỡ toàn bộ text box và mask đang nạp, chỉ giữ ảnh. File JSON trên đĩa không bị xóa.")),
            tool_button(
                "rotate_reset", tr("Truyện gần đây"), text=tr("Gần đây"), large=True, menu=self.recent_menu,
                desc=tr("10 mục đã mở gần nhất"),
            ),
        ))
        save_group = RibbonGroup(tr("Lưu"), hbox(
            big("save", tr("Lưu"), tr("Lưu project (.mgt: text box, mask và lớp inpaint)"), app.auto_save_project, "Ctrl+S"),
            big("save_as", tr("Lưu thành"), tr("Lưu thành (Save As)"), app.save_project_as),
        ))
        export_group = RibbonGroup(tr("Xuất"), hbox(
            big("export_image", tr("Xuất ảnh"), tr("Xuất ảnh đã dịch"), app.export_flatten,
                desc=tr("Xuất toàn bộ trang đã chỉnh sửa thành ảnh")),
            big("export_archive", tr("Xuất CBZ"), tr("Xuất manga thành CBZ"), app.export_cbz_action),
            big("export_image", "In / PDF", tr("In hoặc xuất PDF vector"), app.open_print_dialog, "Ctrl+P",
                tr("In ảnh đang hiển thị ra máy in hoặc xuất PDF: ảnh giữ nguyên, mask và chữ là vector nên luôn nét")),
            big("layers", tr("Project tổng hợp"), tr("Xuất project tổng hợp"), app.export_combined_project_action,
                "Ctrl+Shift+S"),
        ))
        import_group = RibbonGroup(tr("Nhập"), hbox(
            big("import", tr("Nhập bản dịch"), tr("Nhập bản dịch"), app.import_translation),
            big("sync", tr("Đồng bộ JSON"), tr("Đồng bộ file JSON dự án"), app.open_json_sync_dialog),
        ))
        exit_group = RibbonGroup(tr("Ứng dụng"), hbox(
            big("exit", tr("Thoát"), tr("Thoát ứng dụng"), lambda: app.close()),
        ))
        return build_ribbon_page([open_group, save_group, export_group, import_group, exit_group])

    def _build_image_tab(self):
        app = self.app

        def big(icon_name, text, title, slot, desc="", shortcut=""):
            return tool_button(icon_name, title, slot, text=text, large=True, desc=desc, shortcut=shortcut)

        transform_group = RibbonGroup(tr("Biến đổi"), hbox(
            big("rotate_ccw", tr("Xoay trái"), tr("Xoay trái 90°"), lambda _c=False: app.transform_page_image("rot_ccw"),
                tr("Text box và mask của trang đi theo ảnh")),
            big("rotate_cw", tr("Xoay phải"), tr("Xoay phải 90°"), lambda _c=False: app.transform_page_image("rot_cw"),
                tr("Text box và mask của trang đi theo ảnh")),
            big("mirror", tr("Lật ngang"), tr("Lật ảnh theo chiều ngang"), lambda _c=False: app.transform_page_image("flip_h")),
            big("flip_v", tr("Lật dọc"), tr("Lật ảnh theo chiều dọc"), lambda _c=False: app.transform_page_image("flip_v")),
            big("undo", tr("Hoàn tác ảnh"), tr("Hoàn tác thay đổi ảnh"), app.undo_image_edit,
                tr("Quay lại trước lần xoay, lật hoặc xoá gần nhất của trang này")),
        ))

        self.clean_draw_btn = big(
            "brush", tr("Vẽ vùng"), tr("Vẽ vùng cần xoá"), self._on_clean_draw_clicked,
            tr("Vẽ lên chữ/SFX cần xoá (màu đỏ), rồi bấm Xoá hoặc Enter"),
        )
        self.clean_draw_btn.setCheckable(True)
        self.clean_tool_buttons = {}
        for mode, icon_name, title in (
            ("brush", "brush", tr("Cọ")), ("rect", "rect", tr("Vùng chữ nhật")), ("pen", "pen", tr("Pen (đường cong Bezier)")),
            ("fill", "bucket", tr("Fill vùng kín")),
        ):
            btn = tool_button(icon_name, title, lambda _c=False, m=mode: app.set_mask_tool_mode(m), checkable=True)
            self.clean_tool_buttons[mode] = btn
        self.clean_tool_buttons["brush"].setChecked(True)
        self.clean_erase_btn = tool_button(
            "eraser", tr("Tẩy vùng đã vẽ"), checkable=True, shortcut="X", desc=tr("Bật để cọ/pen xóa bớt vùng cần xoá"),
        )
        self.clean_erase_btn.clicked.connect(lambda checked=False: app.set_mask_erase(bool(checked)))
        self.clean_brush_spin = QSpinBox()
        self.clean_brush_spin.setRange(3, 200)
        self.clean_brush_spin.setValue(20)
        self.clean_brush_spin.setSuffix(" px")
        set_tip(self.clean_brush_spin, tr("Cỡ cọ"))
        self.clean_brush_spin.valueChanged.connect(lambda value: setattr(app, "mask_brush_size", value))
        area_group = RibbonGroup(tr("Vùng cần xoá"), hbox(
            self.clean_draw_btn,
            vbox(
                hbox(*self.clean_tool_buttons.values(), self.clean_erase_btn),
                hbox(QLabel(tr("Cỡ")), self.clean_brush_spin),
            ),
        ))

        self.clean_engine_combo = QComboBox()
        self.clean_engine_combo.addItem("LaMa (AI)", "lama")
        self.clean_engine_combo.addItem("OpenCV (nhanh)", "opencv")
        set_tip(self.clean_engine_combo, tr("Công cụ inpaint"), desc=tr("LaMa cho kết quả tốt hơn nhưng cần tải model một lần"))
        self.clean_engine_combo.currentIndexChanged.connect(
            lambda _i: setattr(app, "clean_engine", self.clean_engine_combo.currentData())
        )
        self.lama_download_btn = tool_button(
            "import", tr("Tải model LaMa"), app.download_lama_model, text=tr("Tải LaMa"),
            desc=tr("Tải lama.onnx từ Hugging Face (manga-cleaner-dev/manga-cleaner-models)"),
        )
        inpaint_group = RibbonGroup("Inpaint", hbox(
            big("ocr", tr("Tự tìm chữ"), tr("Tự tìm chữ/SFX"), app.clean_detect_text,
                tr("Thêm các vùng chữ do Comic Text Detector tìm được vào vùng cần xoá")),
            big("apply", tr("Xoá"), tr("Xoá vùng đã vẽ (Inpaint)"), app.apply_clean_session, shortcut="Enter"),
            big("exit", tr("Hủy vùng"), tr("Hủy vùng đang vẽ"), app.cancel_clean_session),
            vbox(self.clean_engine_combo, self.lama_download_btn),
        ))
        save_group = RibbonGroup(tr("Lưu ảnh"), hbox(
            big("save", tr("Lưu ảnh"), tr("Lưu ảnh trang này"), lambda _c=False: app.save_edited_images(False),
                tr("Ghi đè file ảnh, bản gốc được giữ trong thư mục _original")),
            big("save_as", tr("Lưu tất cả"), tr("Lưu tất cả ảnh đã sửa"), lambda _c=False: app.save_edited_images(True),
                tr("Ghi đè mọi ảnh đã xoay/lật/xoá trong project")),
        ))
        return build_ribbon_page([transform_group, area_group, inpaint_group, save_group])

    def _on_clean_draw_clicked(self, checked=False):
        if checked:
            if not self.app.start_clean_session():
                self.clean_draw_btn.setChecked(False)
        else:
            self.app.cancel_clean_session()

    # ── Tab: Chỉnh sửa (was the Edit menu) ────────────────────────
    def _build_edit_tab(self):
        app = self.app

        def big(icon_name, text, title, slot, shortcut="", desc="", menu=None):
            return tool_button(
                icon_name, title, slot, text=text, large=True, shortcut=shortcut, desc=desc, menu=menu,
            )

        history_group = RibbonGroup(tr("Lịch sử"), hbox(
            big("undo", tr("Hoàn tác"), tr("Hoàn tác"), app.undo_action, "Ctrl+Z"),
            big("redo", tr("Làm lại"), tr("Làm lại"), app.redo_action, "Ctrl+Y"),
            big("select_all", tr("Chọn tất cả"), tr("Chọn tất cả textbox"), app.select_all_textboxes, "Ctrl+A"),
        ))
        find_group = RibbonGroup(tr("Tìm và thay"), hbox(
            big("search", tr("Tìm"), tr("Tìm"), app.find_text, "Ctrl+F"),
            big("replace", tr("Thay thế"), tr("Thay thế"), app.replace_text, "Ctrl+H"),
            big("font", "Thay font", tr("Thay font trên nhiều trang"), app.replace_font_across_pages),
            big("palette", "Thay style", tr("Thay style trên nhiều trang"), app.replace_style_across_pages),
        ))
        ai_group = RibbonGroup(tr("Soát lỗi AI"), hbox(
            big("check", tr("Soát OCR"), "AI Proofreading", app.open_proofreading,
                desc=tr("Soát lỗi OCR và bản dịch")),
            big("spellcheck", tr("Chính tả"), tr("AI sửa chính tả toàn bộ bản dịch"), app.open_translation_spellcheck),
        ))

        fit_menu = QMenu(self)
        fit_menu.addAction(tr("Đang chọn"), lambda: app.fit_textboxes_to_mask("selected"))
        fit_menu.addAction(tr("Trang hiện tại"), lambda: app.fit_textboxes_to_mask("current"))
        fit_menu.addAction(tr("Tất cả các trang"), lambda: app.fit_textboxes_to_mask("all"))
        self.btn_fit_to_mask = big(
            "contour", "Fit theo mask", "Fit textbox theo mask", None,
            desc=tr("Chọn phạm vi: đang chọn, trang hiện tại hoặc tất cả"), menu=fit_menu,
        )
        textbox_group = RibbonGroup("Textbox", hbox(
            self.btn_fit_to_mask,
            big("mirror", "Mirror", tr("Mirror textbox (đối xứng vị trí)"), app.mirror_textboxes_current_page),
        ))
        shift_group = RibbonGroup(tr("Dữ liệu trang"), hbox(
            big("shift_next", tr("Đẩy tiến lên"), tr("Đẩy dữ liệu từ trang hiện tại tiến lên"),
                app.shift_page_data_forward),
            big("shift_prev", tr("Đẩy lùi về"), tr("Đẩy dữ liệu từ trang hiện tại lùi về"),
                app.shift_page_data_backward),
        ))
        return build_ribbon_page([history_group, find_group, ai_group, textbox_group, shift_group])

    # ── Tab: Công cụ (was the Tools menu) ─────────────────────────
    def _build_tools_tab(self):
        app = self.app

        def big(icon_name, text, title, slot, desc=""):
            return tool_button(icon_name, title, slot, text=text, large=True, desc=desc)

        ai_group = RibbonGroup("AI", hbox(
            big("computer", tr("Môi trường AI"), tr("Kiểm tra / Cài môi trường AI"), app.check_and_setup_ai_runtime),
            big("key", "API Keys", tr("Quản lý API Keys"), app.open_api_key_manager),
        ))
        project_group = RibbonGroup(tr("Dự án"), hbox(
            big("sync", tr("Đồng bộ JSON"), tr("Đồng bộ file JSON dự án"), app.open_json_sync_dialog),
            big("pdf", tr("Text từ PDF"), tr("Nhập text OCR từ PDF"), app.import_pdf_text,
                tr("Đọc text layer từ PDF và ghép vào textbox của project ảnh")),
        ))
        font_group = RibbonGroup("Font", hbox(
            big("font", tr("Nhập font"), tr("Nhập font của bạn"), app.import_fonts_action,
                tr("Chép font vào thư mục font cá nhân và dùng ngay. Dự án chỉ lưu tên font, không chứa file font")),
        ))
        return build_ribbon_page([ai_group, project_group, font_group])

    # ── Tab: Trang chủ ────────────────────────────────────────────
    def _build_home_tab(self):
        app = self.app

        self.btn_add_page = tool_button(
            "add_page", tr("Chèn trang trống"), app.insert_blank_page_at_current, text=tr("Chèn trang"),
            desc=tr("Chèn một trang trống trước trang hiện tại"),
        )
        self.btn_remove_page = tool_button(
            "delete_page", tr("Xóa trang khỏi project"),
            lambda: app.remove_page_at_index(app.current_image_index), text=tr("Xóa trang"),
            desc=tr("Không xóa file ảnh gốc trên ổ đĩa"),
        )
        self.btn_shift_back = tool_button(
            "shift_prev", tr("Đẩy dữ liệu lùi về"), app.shift_page_data_backward, text=tr("Đẩy lùi"),
            shortcut="Ctrl+Shift+PageUp",
            desc=tr("Trang hiện tại nhận dữ liệu từ trang sau, các trang dưới tiến lên 1 bậc"),
        )
        self.btn_shift_forward = tool_button(
            "shift_next", tr("Đẩy dữ liệu tiến lên"), app.shift_page_data_forward, text=tr("Đẩy tiến"),
            shortcut="Ctrl+Shift+PageDown",
            desc=tr("Trang hiện tại thành rỗng, các trang sau lùi về 1 bậc"),
        )
        self.mirror_btn_edit = tool_button(
            "mirror", "Mirror textbox", app.mirror_textboxes_current_page, text="Mirror",
            desc=tr("Đối xứng vị trí textbox/mask theo trục dọc của ảnh hiện tại"),
        )
        page_group = RibbonGroup("Trang", vbox(
            hbox(self.btn_add_page, self.btn_remove_page),
            hbox(self.btn_shift_back, self.btn_shift_forward),
            hbox(self.mirror_btn_edit),
        ))

        self.textbox_btn_edit = tool_button(
            "textbox", tr("Hiện textbox"), app.toggle_textboxes, shortcut="T", checkable=True, text="Textbox",
        )
        self.textbox_btn_edit.setChecked(True)
        self.mask_btn_edit = tool_button(
            "mask", tr("Hiện mask (che chữ gốc)"), app.toggle_masking, checkable=True, text="Mask",
        )
        self.mask_btn_edit.setChecked(True)
        self.textbox_btn = self.textbox_btn_edit
        self.mask_btn = self.mask_btn_edit
        zoom_out = tool_button(
            "zoom_out", tr("Thu nhỏ"), lambda: app.zoom_by(1 / 1.25), shortcut="Ctrl+Wheel", text=tr("Thu nhỏ"),
        )
        zoom_fit = tool_button("zoom_fit", "Zoom 100%", app.zoom_reset, text="100%")
        zoom_in = tool_button(
            "zoom_in", tr("Phóng to"), lambda: app.zoom_by(1.25), shortcut="Ctrl+Wheel", text=tr("Phóng to"),
        )
        view_group = RibbonGroup(tr("Hiển thị"), vbox(
            hbox(self.textbox_btn_edit, self.mask_btn_edit),
            hbox(zoom_out, zoom_fit, zoom_in),
        ))

        return build_ribbon_page([
            page_group, view_group, self._build_move_scope_group("edit"),
        ])

    # ── Tab: OCR ──────────────────────────────────────────────────
    def _build_ai_tab(self, last_lang):
        app = self.app
        self.lang_combo = QComboBox()
        self.lang_combo.addItems([
            tr("Tiếng Nhật"), tr("Tiếng Anh"), tr("Tiếng Việt"),
            tr("Tiếng Trung (ngang)"), tr("Tiếng Trung (dọc phải→trái)"),
        ])
        set_tip(
            self.lang_combo, tr("Ngôn ngữ trong ảnh"),
            desc=tr("Tiếng Trung: ngang trái→phải hoặc dọc theo cột phải→trái; Auto/PaddleOCR dùng PP-OCRv5 server."),
        )
        self.lang_combo.setMinimumWidth(170)
        self.lang_combo.setCurrentText(tr("Tiếng Trung (ngang)" if last_lang == "Tiếng Trung" else last_lang))
        self.lang_combo.currentTextChanged.connect(app.on_lang_changed)
        self.direction_combo = QComboBox()
        self.direction_combo.addItems([tr("Trái→Phải"), tr("Phải→Trái")])
        self.direction_combo.setCurrentIndex(1 if app.read_right_to_left else 0)
        set_tip(self.direction_combo, tr("Hướng đọc"), desc=tr("Thứ tự sắp xếp textbox sau OCR"))
        self.direction_combo.currentIndexChanged.connect(app.on_direction_changed)
        lang_group = RibbonGroup(tr("Ngôn ngữ"), vbox(hbox(self.lang_combo), hbox(self.direction_combo)))

        self.ocr_method_combo = QComboBox()
        self.ocr_method_combo.addItems([
            tr("OCR: Tự động theo ngôn ngữ"),
            "OCR: EasyOCR",
            tr("OCR: MangaOCR (Tiếng Nhật)"),
            "OCR: PaddleOCR",
            tr("OCR: Vintern (Tiếng Việt)"),
            tr("OCR: VietOCR (Tiếng Việt)"),
            tr("OCR: VietOCR Fine-tune HL Comic (Tiếng Việt)"),
        ])
        set_tip(self.ocr_method_combo, tr("Bộ nhận dạng chữ (OCR)"))
        self.ocr_method_combo.currentTextChanged.connect(app.on_ocr_method_changed)
        self.detect_method_combo = QComboBox()
        self.detect_method_combo.addItems([
            tr("Detect: Kết hợp (Comic + YOLO)"),
            "Detect: YOLO Bubble Seg",
            "Detect: Comic Text Detector",
            tr("Detect: Không detect (toàn ảnh)"),
        ])
        set_tip(
            self.detect_method_combo, tr("Cách phát hiện vùng chữ / bong bóng thoại"),
            desc=tr("Kết hợp: tìm chữ bằng Comic Text Detector, dùng mask bóng thoại (YOLO) nếu có, và gom các hàng / cột liền nhau thành một đoạn"),
        )
        self.detect_method_combo.currentTextChanged.connect(app.on_detect_method_changed)
        for combo in (self.ocr_method_combo, self.detect_method_combo):
            combo.setMinimumWidth(215)
        engine_group = RibbonGroup(tr("Bộ nhận dạng"), vbox(
            hbox(self.ocr_method_combo), hbox(self.detect_method_combo),
        ))

        self.btn_ocr = tool_button(
            "ocr", tr("OCR trang này"), app.run_ocr, text="OCR", large=True,
            desc=tr("Phát hiện vùng chữ và nhận dạng cho trang hiện tại"),
        )
        self.btn_ocr_all = tool_button(
            "ocr_all", tr("OCR tất cả các trang"), app.run_ocr_all, text=tr("OCR tất cả"), large=True,
        )
        self.btn_ocr_all.setMinimumWidth(66)
        self.btn_import_pdf_text = tool_button(
            "pdf", tr("Nhập text OCR từ PDF"), app.import_pdf_text, text=tr("Text từ PDF"),
            desc=tr("Đọc text layer từ PDF và ghép vào textbox của project ảnh"),
        )
        run_group = RibbonGroup(tr("Chạy OCR"), hbox(self.btn_ocr, self.btn_ocr_all, vbox(self.btn_import_pdf_text)))

        return build_ribbon_page([lang_group, engine_group, run_group, self._build_manual_group("edit")])

    # ── Properties (side panel): background / outline / glow / warp / scope ──
    def _make_color_button(self, target, title):
        btn = QPushButton()
        btn.setFixedSize(34, 22)
        btn.setProperty("tip_title", title)
        btn.clicked.connect(lambda: self._pick_color(target, btn))
        return btn

    def _make_segment(self, text):
        btn = QToolButton()
        btn.setText(text)
        btn.setCheckable(True)
        btn.setProperty("role", "segment")
        return btn

    @staticmethod
    def _property_form(rows):
        panel = QWidget()
        form = QFormLayout(panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for label, field in rows:
            if label:
                form.addRow(label, field)
            else:
                form.addRow(field)
        return panel

    def _build_property_widgets(self):
        # Background
        self.bg_combo = QComboBox()
        self.bg_combo.addItems([tr("Trong suốt"), tr("Có màu nền")])
        set_tip(self.bg_combo, tr("Kiểu nền của textbox"), desc=tr("Chọn 'Có màu nền' rồi bấm ô màu bên cạnh để đổi màu"))
        self.bg_combo.currentIndexChanged.connect(self._on_bg_changed)
        self.btn_bg_color = self._make_color_button("bg", tr("Màu nền"))
        self.btn_bg_color.setEnabled(False)
        self.shape_combo = QComboBox()
        self.shape_combo.addItems([tr("Chữ nhật"), tr("Bo góc"), "Elip"])
        set_tip(self.shape_combo, tr("Hình dạng nền"))
        self.shape_combo.currentIndexChanged.connect(self._on_shape_changed)
        self.bg_opacity_spin = SliderSpin(100, 0, 100, "%")
        set_tip(self.bg_opacity_spin, tr("Độ mờ nền"))
        self.bg_opacity_spin.valueChanged.connect(self._on_bg_opacity_changed)
        self.corner_radius_spin = SliderSpin(10, 0, 100, " px")
        set_tip(self.corner_radius_spin, tr("Bán kính bo góc"))
        self.corner_radius_spin.valueChanged.connect(self._on_corner_radius_changed)
        bg_panel = self._property_form([
            (tr("Kiểu nền"), hbox(self.bg_combo, self.btn_bg_color)),
            (tr("Hình dạng"), self.shape_combo),
            (tr("Độ mờ"), self.bg_opacity_spin),
            (tr("Bo góc"), self.corner_radius_spin),
        ])

        # Outline
        self.check_outline = QCheckBox(tr("Bật viền"))
        self.check_outline.setChecked(True)
        self.check_outline.toggled.connect(self._on_outline_toggled)
        self.btn_outline_color = self._make_color_button("outline", tr("Màu viền"))
        self.spin_outline = SliderSpin(4, 1, 50, " px")
        set_tip(self.spin_outline, tr("Độ dày viền"))
        self.spin_outline.valueChanged.connect(self._on_outline_thickness_changed)
        outline_panel = self._property_form([
            (None, self.check_outline),
            (tr("Màu"), hbox(self.btn_outline_color, stretch=True)),
            (tr("Độ dày"), self.spin_outline),
        ])

        # Glow
        self.check_glow = QCheckBox(tr("Bật glow"))
        self.check_glow.toggled.connect(self._on_glow_toggled)
        self.btn_glow_color = self._make_color_button("glow", tr("Màu glow"))
        self.spin_glow = SliderSpin(10, 1, 100, " px")
        set_tip(self.spin_glow, tr("Độ lan của glow"))
        self.spin_glow.valueChanged.connect(self._on_glow_thickness_changed)
        glow_panel = self._property_form([
            (None, self.check_glow),
            (tr("Màu"), hbox(self.btn_glow_color, stretch=True)),
            (tr("Độ lan"), self.spin_glow),
        ])

        # Warp
        self.warp_type_combo = QComboBox()
        self.warp_type_combo.addItems(["None", "Arc", "Flag", "Bulge", "Twist", "Wave"])
        set_tip(self.warp_type_combo, tr("Kiểu biến dạng chữ"))
        self.warp_type_combo.currentIndexChanged.connect(self._on_warp_type_changed)
        self.warp_amount_spin = SliderSpin(0, -100, 100, "%")
        set_tip(self.warp_amount_spin, tr("Mức biến dạng"))
        self.warp_amount_spin.valueChanged.connect(self._on_warp_amount_changed)
        self.perspective_btn = QToolButton()
        self.perspective_btn.setText("Perspective")
        self.perspective_btn.setCheckable(True)
        set_tip(
            self.perspective_btn, "Perspective Warp", "Ctrl+T",
            desc=tr("Chọn textbox rồi kéo 4 góc xanh trên ảnh để bóp méo chữ theo phối cảnh"),
        )
        self.perspective_btn.toggled.connect(self.app.set_perspective_warp_mode)
        self.perspective_reset_btn = QToolButton()
        self.perspective_reset_btn.setText(tr("Đặt lại"))
        set_tip(self.perspective_reset_btn, tr("Đặt lại Perspective"), desc=tr("Đưa 4 góc về hình chữ nhật ban đầu"))
        self.perspective_reset_btn.clicked.connect(self.app.reset_perspective_selected)
        warp_panel = self._property_form([
            (tr("Kiểu"), self.warp_type_combo),
            (tr("Mức"), self.warp_amount_spin),
            (None, hbox(self.perspective_btn, self.perspective_reset_btn)),
        ])

        # Scope (applies when no textbox is selected)
        self.scope_current_btn = self._make_segment(tr("Trang này"))
        self.scope_current_btn.setChecked(True)
        self.scope_current_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_current_btn, self.scope_all_btn, self.scope_selected_btn, False))
        
        self.scope_all_btn = self._make_segment(tr("Toàn bộ trang"))
        self.scope_all_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_all_btn, self.scope_current_btn, self.scope_selected_btn, True))
        
        self.scope_selected_btn = self._make_segment(tr("Đang chọn"))
        self.scope_selected_btn.clicked.connect(lambda: self._on_scope_button_clicked(
            self.scope_selected_btn, self.scope_current_btn, self.scope_all_btn, None))
        set_tip(self.scope_selected_btn, tr("Chỉ áp dụng cho textbox đang chọn"))
        set_tip(self.scope_current_btn, tr("Áp dụng cho mọi textbox của trang này"), desc=tr("Dùng khi chưa chọn textbox nào"))
        set_tip(self.scope_all_btn, tr("Áp dụng cho mọi textbox của mọi trang"), desc=tr("Dùng khi chưa chọn textbox nào"))
        self.scope_widget = QWidget()
        self.scope_widget.setLayout(hbox(
            self.scope_selected_btn, self.scope_current_btn, self.scope_all_btn, spacing=0,
        ))
        # Selecting textboxes always wins over scope, so "Đang chọn" is just an explicit hint.
        self.property_sections = [
            (tr("Nền"), bg_panel),
            (tr("Viền"), outline_panel),
            ("Glow", glow_panel),
            (tr("Biến dạng chữ"), warp_panel),
        ]
        self._set_color_button_preview(self.btn_bg_color, QColor("#ffffff"))
        self._set_color_button_preview(self.btn_outline_color, QColor("#000000"))
        self._set_color_button_preview(self.btn_glow_color, QColor("#ffffff"))
        self._update_effect_controls_enabled()

    # ── Tab: Văn bản ──────────────────────────────────────────────
    def _make_format_toggle(self, glyph, title, shortcut, slot, *, bold=False, italic=False, underline=False):
        btn = QToolButton()
        btn.setAutoRaise(True)
        btn.setText(glyph)
        btn.setCheckable(True)
        btn.setFixedSize(26, 26)
        font = btn.font()
        font.setBold(bold)
        font.setItalic(italic)
        font.setUnderline(underline)
        btn.setFont(font)
        set_tip(btn, title, shortcut)
        btn.toggled.connect(slot)
        return btn

    def _make_align_buttons(self, combo, spec, labels=False):
        group = QButtonGroup(self)
        buttons = []
        for index, (kind, title) in enumerate(spec):
            btn = QToolButton()
            btn.setAutoRaise(True)
            btn.setCheckable(True)
            if labels:
                btn.setText(_ALIGN_LABELS[kind])
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                btn.setMinimumHeight(26)
            else:
                btn.setFixedSize(26, 26)
            btn.setIcon(self._make_align_icon(kind))
            btn.setIconSize(QSize(16, 16))
            set_tip(btn, title)
            btn.clicked.connect(lambda _checked=False, i=index: combo.setCurrentIndex(i))
            group.addButton(btn, index)
            buttons.append(btn)
        self._align_groups.append(group)
        self._align_sets.append((buttons, combo))
        return buttons

    def _build_text_tab(self):
        app = self.app

        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        self.font_combo.setCurrentFont(QFont(DEFAULT_FONT_FAMILY))
        self.font_combo.setMinimumWidth(150)
        self.font_combo.setMaximumWidth(170)
        set_tip(self.font_combo, tr("Phông chữ"), desc=tr("Rê chuột để xem trước, nhấp để áp dụng"))
        self.font_combo.activated.connect(self._on_font_activated)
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
            self.font_combo.textHighlighted.connect(self._on_font_highlighted)
        except Exception:
            pass

        self.size_spin = ThicknessButton(12, 1, 500)
        set_tip(self.size_spin, tr("Cỡ chữ"), "[ / ]", tr("Nhấp để nhập số hoặc kéo thanh trượt"))
        self.size_spin.valueChanged.connect(self._on_size_changed)

        self.bold_check = self._make_format_toggle("B", tr("In đậm"), "Ctrl+B", self._on_bold_toggled, bold=True)
        self.italic_check = self._make_format_toggle("I", tr("In nghiêng"), "Ctrl+I", self._on_italic_toggled, italic=True)
        self.underline_check = self._make_format_toggle(
            "U", tr("Gạch chân"), "Ctrl+U", self._on_underline_toggled, underline=True,
        )
        self.btn_text_color = QToolButton()
        self.btn_text_color.setAutoRaise(True)
        self.btn_text_color.setFixedSize(80, 26)
        self.btn_text_color.setText(tr("Màu chữ"))
        self.btn_text_color.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_text_color.setProperty("tip_title", tr("Màu chữ"))
        self.btn_text_color.clicked.connect(lambda: self._pick_color("text", self.btn_text_color))
        self.vertical_text_check = tool_button("vertical_text", tr("Chữ dọc"), checkable=True, text=tr("Chữ dọc"))
        self.vertical_text_check.toggled.connect(self._on_vertical_text_toggled)
        font_group = RibbonGroup(tr("Phông chữ"), vbox(
            hbox(self.font_combo, self.size_spin),
            hbox(
                self.bold_check, self.italic_check, self.underline_check,
                self.btn_text_color, self.vertical_text_check,
            ),
        ))

        # Combos stay hidden as the backing state for existing logic and style presets.
        self._align_groups = []
        self._align_sets = []
        self.h_align_combo = QComboBox(self)
        self.h_align_combo.addItems([tr("Trái"), tr("Giữa"), tr("Phải"), tr("Đều hai bên")])
        self.h_align_combo.currentIndexChanged.connect(self._on_h_align_changed)
        self.h_align_combo.currentIndexChanged.connect(lambda _: self._refresh_align_buttons())
        self.v_align_combo = QComboBox(self)
        self.v_align_combo.addItems([tr("Trên"), tr("Giữa"), tr("Dưới")])
        self.v_align_combo.currentIndexChanged.connect(self._on_v_align_changed)
        self.v_align_combo.currentIndexChanged.connect(lambda _: self._refresh_align_buttons())
        self.h_align_combo.hide()
        self.v_align_combo.hide()
        self._v_align_buttons = self._make_align_buttons(self.v_align_combo, _V_ALIGN_SPEC, labels=True)
        self._h_align_buttons = self._make_align_buttons(self.h_align_combo, _H_ALIGN_SPEC, labels=True)
        align_group = RibbonGroup(tr("Căn lề"), vbox(
            hbox(*self._v_align_buttons), hbox(*self._h_align_buttons),
        ))

        self.btn_group_boxes = tool_button(
            "merge", tr("Gộp textbox đang chọn"), app.group_selected, shortcut="G", text=tr("Gộp"),
            desc=tr("Gộp các textbox đã chọn thành một"),
        )
        self.split_btn_edit = tool_button(
            "split", tr("Tách textbox"), app.split_selected, shortcut="Shift+G", text=tr("Tách"),
            desc=tr("Tách textbox đang chọn thành hai, vẫn dùng chung một mask"),
        )
        self.btn_delete_boxes = tool_button(
            "trash", tr("Xóa textbox đang chọn"), app.delete_selected_action, shortcut="Delete", text=tr("Xóa"),
        )
        box_group = RibbonGroup("Textbox", vbox(
            hbox(self.btn_group_boxes), hbox(self.split_btn_edit), hbox(self.btn_delete_boxes),
        ))

        text_columns_menu = QMenu(self)
        clear_menu = text_columns_menu.addMenu(tr("Xóa toàn bộ"))
        for slot_index, label in enumerate((tr("Văn bản gốc"), tr("Bản dịch 1"), tr("Bản dịch 2"))):
            clear_menu.addAction(label).triggered.connect(
                lambda checked=False, s=slot_index: app.clear_all_text_slot(s)
            )
        move_menu = text_columns_menu.addMenu(tr("Di chuyển toàn bộ"))
        labels = (tr("Gốc"), tr("Dịch 1"), tr("Dịch 2"))
        for source_slot, target_slot in ((0, 1), (0, 2), (1, 0), (1, 2), (2, 0), (2, 1)):
            move_menu.addAction(f"{labels[source_slot]} → {labels[target_slot]}").triggered.connect(
                lambda checked=False, source=source_slot, target=target_slot:
                app.move_all_text_slot(source, target)
            )
        self.text_columns_btn = tool_button(
            "columns", tr("Quản lý cột"), menu=text_columns_menu, text=tr("Quản lý cột"),
            desc=tr("Xóa hoặc di chuyển toàn bộ nội dung giữa các cột Gốc / Dịch 1 / Dịch 2"),
        )

        text_case_menu = QMenu(self)
        scopes = (("selected", tr("Textbox đang chọn")), ("page", tr("Trang này")), ("all", tr("Toàn bộ trang")))
        for mode, mode_label in (("upper", "UPPER CASE"), ("lower", "lower case"), ("proper", "Proper Case")):
            mode_menu = text_case_menu.addMenu(mode_label)
            for scope, scope_label in scopes:
                mode_menu.addAction(scope_label).triggered.connect(
                    lambda checked=False, m=mode, sc=scope: app.change_text_case(m, sc)
                )
        self.text_case_btn = tool_button(
            "case", tr("Đổi kiểu chữ"), menu=text_case_menu, text=tr("Kiểu chữ"),
            desc=tr("UPPER CASE, lower case hoặc Proper Case cho cột đang hiển thị"),
        )
        convert_group = RibbonGroup(tr("Chuyển đổi"), vbox(hbox(self.text_case_btn), hbox(self.text_columns_btn)))

        self.style_preset_combo = StyleCombo()
        self.style_preset_combo.setMinimumWidth(150)
        set_tip(
            self.style_preset_combo, tr("Thư viện style"),
            desc=tr("Bấm để xem mọi style, bấm một style để áp dụng; chuột phải để sửa, đổi tên, xóa"),
        )
        self.style_preset_combo.popup_requested.connect(self._show_style_gallery)
        self._refresh_style_presets()
        self.style_preset_combo.currentTextChanged.connect(self._on_style_preset_changed)
        btn_new_style = tool_button(
            "save", tr("Tạo style…"), self.create_style_from_selection, text=tr("Tạo style"),
            desc=tr("Lưu định dạng của textbox đang chọn thành style mới (đặt tên, phím tắt, có áp dụng cỡ chữ hay không)"),
        )
        btn_auto_style = tool_button(
            "auto_style", "Auto style…", lambda *_: self.app.show_auto_style_dialog(), text="Auto style",
            desc=tr("Tự chọn style theo loại bóng thoại (Narrate / Conversation / Scream) dựa trên hình dạng mask, cho trang này hoặc toàn bộ trang"),
        )
        style_group = RibbonGroup("Style", vbox(hbox(self.style_preset_combo), hbox(btn_new_style, btn_auto_style)))

        arrange_group = self._build_arrange_group()
        self._build_panel_text_sections()
        self._set_color_button_preview(self.btn_text_color, QColor("#000000"))
        self._refresh_align_buttons()
        return build_ribbon_page([font_group, align_group, box_group, arrange_group, convert_group, style_group])

    def _make_arrange_buttons(self, labels=False):
        """Fresh buttons each call: one set for the ribbon, one for the side panel."""
        app = self.app
        align_specs = (
            ("align_left", tr("Căn trái"), "left", tr("Trái")),
            ("align_hcenter", tr("Căn giữa theo chiều ngang"), "hcenter", tr("Giữa")),
            ("align_right", tr("Căn phải"), "right", tr("Phải")),
            ("align_top", tr("Căn trên"), "top", tr("Trên")),
            ("align_vcenter", tr("Căn giữa theo chiều dọc"), "vcenter", tr("Giữa")),
            ("align_bottom", tr("Căn dưới"), "bottom", tr("Dưới")),
        )
        desc = tr("Chọn 1 textbox: căn theo trang. Chọn nhiều textbox: căn theo nhau.")
        align = [
            tool_button(
                icon_name, title, lambda _checked=False, m=mode: app.align_selected_blocks(m), desc=desc,
                text=label if labels else "",
            )
            for icon_name, title, mode, label in align_specs
        ]
        distribute = [
            tool_button(
                "distribute_h", tr("Phân bố đều theo chiều ngang"),
                lambda _checked=False: app.distribute_selected_blocks("h"), desc=tr("Cần chọn từ 3 textbox"),
                text=tr("Đều ngang") if labels else "",
            ),
            tool_button(
                "distribute_v", tr("Phân bố đều theo chiều dọc"),
                lambda _checked=False: app.distribute_selected_blocks("v"), desc=tr("Cần chọn từ 3 textbox"),
                text=tr("Đều dọc") if labels else "",
            ),
        ]
        order_specs = (
            ("bring_front", tr("Đưa lên trên cùng"), "front", tr("Đầu")),
            ("bring_forward", tr("Đưa lên một lớp"), "forward", tr("Lên")),
            ("send_backward", tr("Đưa xuống một lớp"), "backward", tr("Xuống")),
            ("send_back", tr("Đưa xuống dưới cùng"), "back", tr("Cuối")),
        )
        order = [
            tool_button(
                icon_name, title, lambda _checked=False, m=mode: app.reorder_selected_blocks(m),
                desc=tr("Thứ tự lớp của textbox và mask đang chọn: lớp ở dưới bị lớp ở trên che"), text=label if labels else "",
            )
            for icon_name, title, mode, label in order_specs
        ]
        return align, distribute, order

    def _build_arrange_group(self):
        align, distribute, order = self._make_arrange_buttons()
        return RibbonGroup(tr("Sắp xếp"), vbox(
            hbox(*align[:3], distribute[0]), hbox(*align[3:], distribute[1]), hbox(*order),
        ))

    def _build_panel_text_sections(self):
        """Side-panel twins of the font size, text color and alignment controls."""
        self.panel_size_spin = SliderSpin(self.size_spin.value(), 1, 500, " pt")
        set_tip(self.panel_size_spin, tr("Cỡ chữ"), "[ / ]")
        self.panel_size_spin.valueChanged.connect(self.size_spin.setValue)
        self.size_spin.valueChanged.connect(self._sync_panel_text_controls)

        self.panel_text_color_btn = self._make_color_button("text", tr("Màu chữ"))
        self.text_opacity_spin = SliderSpin(0, 0, 100, "%")
        set_tip(
            self.text_opacity_spin, tr("Độ trong suốt của chữ"),
            desc=tr("Chữ trong suốt để lộ ảnh bên dưới; viền và glow vẫn giữ màu ở quanh chữ"),
        )
        self.text_opacity_spin.valueChanged.connect(self._on_text_opacity_changed)
        h_buttons = self._make_align_buttons(self.h_align_combo, _H_ALIGN_SPEC)
        v_buttons = self._make_align_buttons(self.v_align_combo, _V_ALIGN_SPEC)
        text_panel = self._property_form([
            (tr("Cỡ chữ"), self.panel_size_spin),
            (tr("Màu chữ"), hbox(self.panel_text_color_btn, stretch=True)),
            (tr("Trong suốt"), self.text_opacity_spin),
            (tr("Căn ngang"), hbox(*h_buttons, stretch=True)),
            (tr("Căn dọc"), hbox(*v_buttons, stretch=True)),
        ])

        align, distribute, order = self._make_arrange_buttons()
        arrange_panel = self._property_form([
            (tr("Căn lề"), hbox(*align, stretch=True)),
            (tr("Phân bố"), hbox(*distribute, stretch=True)),
            (tr("Thứ tự lớp"), hbox(*order, stretch=True)),
        ])
        self.property_sections[:0] = [(tr("Văn bản"), text_panel), (tr("Sắp xếp textbox"), arrange_panel)]

    def _sync_panel_text_controls(self, *_args):
        panel = getattr(self, "panel_size_spin", None)
        if panel is None:
            return
        panel.blockSignals(True)
        panel.setValue(self.size_spin.value())
        panel.setMixed(self.size_spin.isMixed())
        panel.blockSignals(False)

    def _build_mask_tab(self):
        return build_ribbon_page([
            self._build_mask_mode_group(),
            self._build_mask_tool_group(),
            self._build_mask_settings_group(),
            self._build_mask_actions_group(),
            self._build_mask_contour_group(),
        ])

    def _build_display_group(self, key):
        """Segmented Gốc / Dịch 1 / Dịch 2 switch shown in the tab-bar corner."""
        display_group = QButtonGroup(self)
        buttons = []
        for i, (text, tip, keys) in enumerate((
            (tr("Gốc"), tr("Hiển thị văn bản gốc"), "Ctrl+~"),
            (tr("Dịch 1"), tr("Hiển thị bản dịch 1"), "Ctrl+Shift+1"),
            (tr("Dịch 2"), tr("Hiển thị bản dịch 2"), "Ctrl+Shift+2"),
        )):
            btn = self._make_segment(text)
            set_tip(btn, tip, keys, tr("Bấm lại lần nữa để ẩn mask và textbox, chỉ xem ảnh gốc"))
            display_group.addButton(btn, i)
            buttons.append(btn)
        display_group.idClicked.connect(self.app.on_display_lang_changed)

        setattr(self, f"display_group_{key}", display_group)
        setattr(self, f"display_btn_orig_{key}", buttons[0])
        setattr(self, f"display_btn_trans1_{key}", buttons[1])
        setattr(self, f"display_btn_trans2_{key}", buttons[2])
        if key == "edit":
            self.display_group = display_group

        self.set_display_index(self.app.display_lang_index)

        strip = QWidget()
        strip.setLayout(hbox(*buttons, spacing=0))
        return strip

    def _build_move_scope_group(self, key):
        """Toggle whether dragging/nudging moves the textbox, its mask, or both."""
        group = QButtonGroup(self)
        specs = (
            ("move_both", tr("Di chuyển cả textbox và mask"), tr("Cả hai")),
            ("move_mask", tr("Chỉ di chuyển mask"), "Mask"),
            ("move_textbox", tr("Chỉ di chuyển textbox"), "Textbox"),
        )
        buttons = []
        for i, (icon_name, title, label) in enumerate(specs):
            btn = tool_button(
                icon_name, title, checkable=True, text=label,
                desc=tr("Áp dụng khi kéo chuột, phím mũi tên và copy (Ctrl+C/V, Ctrl+kéo thả)"),
            )
            group.addButton(btn, i)
            buttons.append(btn)
        buttons[2].setChecked(True)  # moving the text box alone is the default
        group.idClicked.connect(self._on_move_scope_selected)

        setattr(self, f"move_scope_group_{key}", group)
        setattr(self, f"move_scope_both_btn_{key}", buttons[0])
        setattr(self, f"move_scope_mask_btn_{key}", buttons[1])
        setattr(self, f"move_scope_textbox_btn_{key}", buttons[2])

        if key == "edit":
            self.move_scope_group = group

        return RibbonGroup(tr("Di chuyển"), vbox(hbox(*buttons)))

    def _on_move_scope_selected(self, mode_id):
        modes = {0: "both", 1: "mask", 2: "textbox"}
        self.app.set_move_scope_mode(modes.get(int(mode_id), "both"))

    def set_move_scope_mode(self, mode):
        idx = {"both": 0, "mask": 1, "textbox": 2}.get(str(mode).lower(), 0)
        for key in ("edit", "ai"):
            group = getattr(self, f"move_scope_group_{key}", None)
            if not group:
                continue
            btn = group.button(idx)
            if not btn:
                continue
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def set_display_index(self, index):
        for key in ("edit", "ai"):
            group = getattr(self, f"display_group_{key}", None)
            if not group:
                continue
            if index is None:
                # Image-only view: no column button is active.
                group.setExclusive(False)
                for btn in group.buttons():
                    btn.blockSignals(True)
                    btn.setChecked(False)
                    btn.blockSignals(False)
                group.setExclusive(True)
                continue
            btn = group.button(max(0, min(2, int(index))))
            if not btn:
                continue
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)

    def _build_manual_group(self, key):
        manual_btn = tool_button(
            "select_region", tr("Chọn vùng OCR thủ công"), self.app.toggle_manual_mode,
            shortcut=tr("Giữ M"), text=tr("Chọn vùng"), large=True, checkable=True,
            desc=tr("Kéo trên ảnh để chọn vùng chữ rồi OCR riêng vùng đó"),
        )
        manual_btn.setMinimumWidth(62)
        tool_group = QButtonGroup(self)
        rect_btn = tool_button("rect", tr("Chọn vùng hình chữ nhật"), checkable=True, text=tr("Chữ nhật"))
        lasso_btn = tool_button("lasso", tr("Chọn vùng tự do (Lasso)"), checkable=True, text=tr("Tự do"))
        tool_group.addButton(rect_btn, 0)
        tool_group.addButton(lasso_btn, 1)
        tool_group.idClicked.connect(self._on_manual_tool_selected)
        rect_btn.setChecked(True)

        setattr(self, f"manual_btn_{key}", manual_btn)
        setattr(self, f"manual_tool_group_{key}", tool_group)
        setattr(self, f"manual_rect_btn_{key}", rect_btn)
        setattr(self, f"manual_lasso_btn_{key}", lasso_btn)

        if key == "edit":
            self.manual_btn = manual_btn
            self.manual_rect_btn = rect_btn
            self.manual_lasso_btn = lasso_btn

        return RibbonGroup(tr("Vùng thủ công"), hbox(manual_btn, vbox(rect_btn, lasso_btn)))

    def _make_align_icon(self, kind):
        return align_icon(kind)

    def _refresh_align_buttons(self):
        for buttons, combo in getattr(self, "_align_sets", ()):
            index = combo.currentIndex()
            if 0 <= index < len(buttons):
                buttons[index].setChecked(True)

    # ── Tab: Dịch ─────────────────────────────────────────────────
    def _build_translate_tab(self):
        from .translator import STYLE_PRESETS, GEMINI_MODELS, PROVIDERS
        app = self.app

        self._lang_items = [
            (tr("Tự động (theo OCR)"), None),
            ("Japanese", "ja"), ("English", "en"), ("Vietnamese", "vi"),
            ("Chinese", "zh"), ("Korean", "ko"), ("Thai", "th"),
            ("Indonesian", "id"), ("French", "fr"), ("German", "de"),
            ("Spanish", "es"), ("Russian", "ru"),
        ]
        self._target_items = [
            ("Vietnamese", "vi"), ("English", "en"), ("Japanese", "ja"),
            ("Chinese", "zh"), ("Korean", "ko"), ("Thai", "th"),
            ("Indonesian", "id"), ("French", "fr"), ("German", "de"),
            ("Spanish", "es"), ("Russian", "ru"),
        ]
        self.trans_source_combo = QComboBox()
        for label, _ in self._lang_items:
            self.trans_source_combo.addItem(label)
        set_tip(self.trans_source_combo, tr("Dịch từ ngôn ngữ"))
        self.trans_target_combo = QComboBox()
        for label, _ in self._target_items:
            self.trans_target_combo.addItem(label)
        set_tip(self.trans_target_combo, tr("Dịch sang ngôn ngữ"))
        for combo in (self.trans_source_combo, self.trans_target_combo):
            combo.setMinimumWidth(150)

        def _caption(text):
            label = QLabel(text)
            label.setFixedWidth(34)
            return label

        lang_group = RibbonGroup(tr("Ngôn ngữ dịch"), vbox(
            hbox(_caption(tr("Từ")), self.trans_source_combo),
            hbox(_caption("Sang"), self.trans_target_combo),
        ))

        self.provider_combo = QComboBox()
        self.provider_combo.addItems(list(PROVIDERS.keys()))
        set_tip(self.provider_combo, tr("Dịch vụ dịch"), desc=tr("Cloud cần internet / API key; Offline/Local chạy trên máy"))
        self.provider_combo.setMinimumWidth(170)
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)
        self.provider_kind_label = QLabel()
        self.provider_kind_label.setFixedSize(22, 22)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(GEMINI_MODELS)
        set_tip(self.model_combo, "Model")
        self.model_combo.setMinimumWidth(190)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        provider_group = RibbonGroup(tr("Dịch vụ AI"), vbox(
            hbox(self.provider_combo, self.provider_kind_label), hbox(self.model_combo),
        ))

        self.translate_style_combo = QComboBox()
        self.translate_style_combo.addItems(list(STYLE_PRESETS.keys()))
        set_tip(self.translate_style_combo, tr("Style dịch (giọng văn)"), desc=tr("Giọng văn của bản dịch gửi cho AI; không liên quan đến style chữ"))
        self.translate_style_combo.setMinimumWidth(170)
        self.btn_translate_prompt = tool_button(
            "properties", tr("Prompt dịch riêng"), self.edit_translation_prompt, text=tr("Prompt riêng…"),
            desc=tr("Thêm hướng dẫn dịch của bạn; được gửi kèm style dịch ở mọi lần dịch"),
        )
        style_group = RibbonGroup(tr("Style dịch (giọng văn)"), vbox(
            hbox(self.translate_style_combo),
            hbox(self.btn_translate_prompt),
        ))

        self.btn_context_file = tool_button(
            "list", tr("Chọn file ngữ cảnh"), self.choose_translation_context_file, text=tr("File ngữ cảnh…"),
            desc=tr("File .txt chứa ngữ cảnh truyện, tên nhân vật, thuật ngữ; gửi kèm để bản dịch đồng bộ"),
        )
        self.btn_context_clear = tool_button("trash", tr("Bỏ file ngữ cảnh"), self.clear_translation_context_file, text=tr("Bỏ"))
        self.context_file_label = QLabel()
        self.context_file_label.setMaximumWidth(190)
        context_group = RibbonGroup(tr("Ngữ cảnh dịch"), vbox(
            hbox(self.btn_context_file, self.btn_context_clear),
            hbox(self.context_file_label),
        ))
        self._refresh_context_label()

        self.btn_translate = tool_button(
            "translate", tr("Dịch trang hiện tại"), app.translate_current, text=tr("Trang này"), large=True,
        )
        self.btn_translate_range = tool_button(
            "pages", tr("Dịch một khoảng trang"), app.translate_range, text=tr("Từ…đến"), large=True,
        )
        self.btn_translate_all = tool_button(
            "layers", tr("Dịch tất cả các trang"), app.translate_all, text=tr("Tất cả"), large=True,
        )
        run_group = RibbonGroup(tr("Dịch"), hbox(self.btn_translate, self.btn_translate_range, self.btn_translate_all))

        self._on_provider_changed(self.provider_combo.currentText())
        return build_ribbon_page([lang_group, provider_group, style_group, context_group, run_group])

    def get_current_cloud_api_key(self):
        return ""

    def _build_mask_mode_group(self):
        """Mode section: live Masking view and Sửa Mask (edit) mode."""
        self.mask_btn = tool_button(
            "mask", tr("Hiện mask (che chữ gốc)"), self.app.toggle_masking, text="Masking", large=True, checkable=True,
            desc=tr("Bật/tắt che chữ gốc bằng mask"),
        )
        self.mask_btn.setChecked(True)
        self.mask_edit_btn = tool_button(
            "edit_mask", tr("Chế độ chỉnh sửa mask"), self.app.toggle_mask_edit_mode, shortcut="E",
            text=tr("Sửa mask"), large=True, checkable=True,
        )
        for btn in (self.mask_btn, self.mask_edit_btn):
            btn.setMinimumWidth(64)
        return RibbonGroup(tr("Chế độ"), hbox(self.mask_btn, self.mask_edit_btn))

    def _build_mask_tool_group(self):
        """Tool section: the drawing/editing tool active while Sửa Mask is on."""
        self.mask_tool_group = QButtonGroup(self)
        self.mask_tool_brush_btn = tool_button(
            "brush", "Brush", checkable=True, text=tr("Cọ"), desc=tr("Vẽ hoặc tẩy mask bằng cọ"),
        )
        self.mask_tool_rect_btn = tool_button(
            "rect", tr("Vùng chữ nhật"), checkable=True, text=tr("Chữ nhật"), desc=tr("Kéo để vẽ mask hình chữ nhật"),
        )
        self.mask_tool_move_btn = tool_button(
            "move_both", tr("Di chuyển mask"), checkable=True, text=tr("Di chuyển"),
            desc=tr("Chọn và kéo mask để dời vị trí (trong chế độ Sửa mask)"),
        )
        self.mask_tool_resize_btn = tool_button(
            "resize", tr("Co giãn mask"), checkable=True, text=tr("Co giãn"),
            desc=tr("Chọn mask rồi kéo 4 góc để co giãn (trong chế độ Sửa mask)"),
        )
        self.mask_tool_pen_btn = tool_button(
            "pen", "Pen", checkable=True, text="Pen",
            desc=tr("Click đặt điểm, kéo để uốn cong. Click điểm đầu hoặc Enter để chốt vùng, Backspace/chuột phải xóa điểm cuối, Esc hủy. X để chuyển sang tẩy."),
        )
        self.mask_tool_fill_btn = tool_button(
            "bucket", tr("Fill vùng kín"), checkable=True, text="Fill",
            desc=tr("Click vào vùng kín (bóng thoại...) để tô mask; outline hở tối đa 3px vẫn tính là kín. Chuột phải hoặc X để tẩy."),
        )
        buttons = (
            self.mask_tool_brush_btn, self.mask_tool_rect_btn,
            self.mask_tool_move_btn, self.mask_tool_resize_btn, self.mask_tool_pen_btn,
            self.mask_tool_fill_btn,
        )
        for index, btn in enumerate(buttons):
            self.mask_tool_group.addButton(btn, index)
        self.mask_tool_group.idClicked.connect(self._on_mask_tool_selected)
        self.mask_tool_brush_btn.setChecked(True)
        return RibbonGroup(tr("Công cụ"), vbox(
            hbox(self.mask_tool_brush_btn, self.mask_tool_rect_btn, self.mask_tool_pen_btn),
            hbox(self.mask_tool_fill_btn, self.mask_tool_move_btn, self.mask_tool_resize_btn),
        ))

    def _build_mask_settings_group(self):
        """Tool settings: brush size and mask color (scope + picker)."""
        self.brush_size_spin = QSpinBox()
        self.brush_size_spin.setRange(3, 200)
        self.brush_size_spin.setValue(20)
        self.brush_size_spin.setSuffix(" px")
        self.brush_size_spin.setMinimumWidth(76)
        set_tip(self.brush_size_spin, tr("Cỡ cọ"), desc=tr("Cuộn chuột khi dùng công cụ Brush để đổi nhanh; Ctrl+cuộn để zoom"))
        self.brush_size_spin.valueChanged.connect(self._on_brush_size_changed)
        brush_icon = QLabel()
        brush_icon.setPixmap(icon("brush", 18).pixmap(18, 18))

        self.mask_color_scope_combo = QComboBox()
        self.mask_color_scope_combo.addItem(tr("Mask đang chọn"), "selected")
        self.mask_color_scope_combo.addItem(tr("Trang hiện tại"), "page")
        self.mask_color_scope_combo.addItem(tr("Tất cả các trang"), "all")
        self.mask_color_scope_combo.setMinimumWidth(130)
        set_tip(self.mask_color_scope_combo, tr("Phạm vi đổi màu mask"))
        self.mask_color_apply_btn = tool_button(
            "palette", tr("Chọn màu mask"), lambda: self.app.apply_mask_color_scope(
                self.mask_color_scope_combo.currentData()
            ), text=tr("Chọn màu"),
            desc=tr("Chọn màu mask theo phạm vi bên cạnh"),
        )
        self.mask_color_recompute_btn = tool_button(
            "droplet", tr("Tính lại màu mask"), lambda: self.app.recompute_mask_colors(
                self.mask_color_scope_combo.currentData()
            ), text=tr("Tính lại"),
            desc=tr("Ước lượng lại màu mask từ vùng nền quanh từng mask theo phạm vi bên cạnh (dùng khi ảnh có màu khác với project đã nạp)"),
        )
        return RibbonGroup(tr("Thiết lập"), vbox(
            hbox(brush_icon, QLabel(tr("Cỡ cọ")), self.brush_size_spin),
            hbox(self.mask_color_scope_combo, self.mask_color_apply_btn, self.mask_color_recompute_btn),
        ))

    def _build_mask_actions_group(self):
        """Actions section: primary apply, secondary brush draw/erase toggle."""
        self.mask_apply_btn = tool_button(
            "apply", tr("Áp dụng mask"), lambda: self.app.toggle_mask_edit_mode(False) if self.app.mask_edit_mode else None,
            shortcut="Enter", text=tr("Áp dụng"), large=True, desc=tr("Xác nhận và thoát chế độ Sửa mask"),
        )
        self.mask_apply_btn.setMinimumWidth(62)
        self.brush_mode_btn = tool_button("eraser", tr("Chuyển cọ sang tẩy"), checkable=True, shortcut="X", text=tr("Tẩy"))
        self.brush_mode_btn.clicked.connect(self._on_brush_mode_toggled)
        self.mask_delete_btn = tool_button(
            "trash", tr("Xóa mask đang chọn"), self.app.delete_selected_masks, shortcut="Delete", text=tr("Xóa mask"),
            desc=tr("Chỉ xóa mask, textbox đi kèm được giữ lại. Chọn mask bằng công cụ Di chuyển/Resize."),
        )
        return RibbonGroup(tr("Hành động"), hbox(self.mask_apply_btn, vbox(self.brush_mode_btn, self.mask_delete_btn)))

    def _build_mask_contour_group(self):
        """Contour section: refine-contour action and grow/shrink by a number of pixels."""
        self.mask_refine_btn = tool_button(
            "contour", tr("Làm mịn contour"), self.app.refine_mask_contours_current_page, text=tr("Làm mịn"), large=True,
            desc=tr("Làm mịn/khít contour mask theo bóng thoại của ảnh hiện tại"),
        )
        self.mask_refine_btn.setMinimumWidth(62)
        self.mask_grow_spin = QSpinBox()
        self.mask_grow_spin.setRange(1, 200)
        self.mask_grow_spin.setValue(3)
        self.mask_grow_spin.setSuffix(" px")
        self.mask_grow_spin.setMinimumWidth(76)
        set_tip(self.mask_grow_spin, tr("Số pixel thu/nở mask"))
        desc = tr("Mask đang chọn (công cụ Di chuyển/Resize); các công cụ khác áp dụng cho toàn bộ mask của trang")
        self.mask_shrink_btn = tool_button(
            "minus", tr("Thu nhỏ mask"), lambda: self.app.resize_mask_by(-self.mask_grow_spin.value()),
            text="Thu", desc=desc,
        )
        self.mask_expand_btn = tool_button(
            "plus", tr("Nở rộng mask"), lambda: self.app.resize_mask_by(self.mask_grow_spin.value()),
            text=tr("Nở"), desc=desc,
        )
        return RibbonGroup("Contour", hbox(
            self.mask_refine_btn,
            vbox(self.mask_grow_spin, hbox(self.mask_shrink_btn, self.mask_expand_btn)),
        ))

    # ── Text tab callbacks ────────────────────────────────────────
    def _get_selected_blocks(self):
        return [b for b in self.app.ocr_blocks if b.selected]

    def eventFilter(self, obj, event):
        if obj is self.font_combo.view() and event.type() == QEvent.Type.Show:
            self._font_popup_anchor = QCursor.pos()
            self._font_hover_timer.start()
            self._font_activated_family = None
            self._font_popup_original_family = self.font_combo.currentFont().family()
        elif obj is self.font_combo.view() and event.type() == QEvent.Type.Hide:
            self._font_hover_timer.stop()
            self._font_popup_anchor = None
            # Revert the live preview now; commit only if the user activated a font.
            if self._font_preview_active:
                for block, orig_family in self._font_preview_originals:
                    block.font_family = orig_family
                self.app.update_display()
            # `activated` may be emitted after Hide, so decide on the next loop turn.
            QTimer.singleShot(0, self._finish_font_popup)
        elif obj is self.font_combo.view().viewport():
            if event.type() == QEvent.Type.MouseMove:
                if self._font_hover_allowed():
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

    def _on_font_activated(self, index):
        self._font_activated_family = self.font_combo.itemText(index)

    def _finish_font_popup(self):
        chosen = self._font_activated_family
        originals = list(self._font_preview_originals)
        self._font_activated_family = None
        self._font_preview_active = False
        self._font_preview_originals = []
        if chosen:
            if originals and any(orig != chosen for _, orig in originals):
                self._apply_to_selected(lambda b: setattr(b, "font_family", chosen))
            return
        # Dismissed without choosing: put the combo back on the font it had before opening.
        original = self._font_popup_original_family
        if original and self.font_combo.currentFont().family() != original:
            self.font_combo.blockSignals(True)
            self.font_combo.setCurrentFont(QFont(original))
            self.font_combo.blockSignals(False)

    def _poll_font_hover(self):
        # Mouse events are unreliable inside the popup, so poll; only act when the cursor moved.
        if self._font_hover_allowed():
            self._preview_font_under_cursor()

    def _font_hover_allowed(self):
        # Scrolling under a stationary cursor must not count as hover; only a real cursor move does.
        pos = QCursor.pos()
        if self._font_popup_anchor is not None and pos == self._font_popup_anchor:
            return False
        self._font_popup_anchor = pos
        return True

    def _on_font_highlighted(self, family_text):
        if self._font_hover_allowed():
            self._preview_font_family(family_text)

    def _on_font_item_entered(self, index):
        if index.isValid() and self._font_hover_allowed():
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
            opacity_tip = tr("Chọn Text Box trước.")
            corner_tip = tr("Chọn Text Box trước.")
        else:
            opacity_tip = tr("Nền trong suốt: không chỉnh Opacity.")
            corner_tip = tr("Chỉ chỉnh khi dạng Bo góc.")

        self._set_dimmed_control_state(self.bg_opacity_spin, has_background, opacity_tip)
        self._set_dimmed_control_state(self.corner_radius_spin, is_rounded, corner_tip)
        self.btn_bg_color.setEnabled(self.bg_combo.currentIndex() == 1)
        self._update_effect_controls_enabled()

    def _update_effect_controls_enabled(self):
        for control, enabled, tip in (
            (self.spin_outline, self.check_outline.isChecked(), tr("Bật viền để chỉnh độ dày.")),
            (self.spin_glow, self.check_glow.isChecked(), tr("Bật glow để chỉnh độ lan.")),
            (self.warp_amount_spin, self.warp_type_combo.currentIndex() != 0, tr("Chọn kiểu biến dạng để chỉnh mức.")),
        ):
            self._set_dimmed_control_state(control, enabled, tip)

    def _set_dimmed_control_state(self, control, enabled, disabled_tooltip):
        base_tip = control.property("base_tip")
        if base_tip is None:
            base_tip = control.toolTip()
            control.setProperty("base_tip", base_tip)
        control.setEnabled(bool(enabled))
        control.setToolTip(base_tip if enabled else disabled_tooltip)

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
        self.size_spin.setValue(int(block.get_font_size(self.app.display_lang_index)))
        sizes = {int(b.get_font_size(self.app.display_lang_index)) for b in selected}
        self.size_spin.setMixed(len(sizes) > 1)  # no number unless every selected box has the same size
        self.vertical_text_check.setChecked(bool(block.get_vertical_text(self.app.display_lang_index)))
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

        self.bg_combo.setCurrentIndex(0 if block.background_transparent else 1)
        self.bg_opacity_spin.setValue(int(round(float(block.background_opacity) * 100)))

        text_opacity_spin = getattr(self, "text_opacity_spin", None)
        if text_opacity_spin is not None:
            text_opacity_spin.blockSignals(True)
            text_opacity_spin.setValue(int(round((1.0 - float(getattr(block, "text_opacity", 1.0))) * 100)))
            text_opacity_spin.blockSignals(False)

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
        self._refresh_align_buttons()
        self._sync_panel_text_controls()
        self._sync_style_combo_to_block(block)

    def _apply_to_selected(self, setter, clear_rich_text=True, coalesce=None):
        # Slider drags fire many changes; one undo step per burst of the same control.
        now = time.monotonic()
        if not (coalesce and coalesce == self._coalesce_key and now - self._coalesce_time < 1.0):
            self.app.save_undo()
        self._coalesce_key = coalesce
        self._coalesce_time = now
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
        self._apply_to_selected(lambda b: b.set_font_size(self.app.display_lang_index, val), coalesce="size")

    def _on_vertical_text_toggled(self, checked):
        self._apply_to_selected(lambda b: b.set_vertical_text(self.app.display_lang_index, bool(checked)))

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
        self._update_effect_controls_enabled()

    def _on_warp_amount_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'warp_amount', int(val)), coalesce="warp")

    def _on_bg_changed(self, idx):
        self._apply_to_selected(lambda b: setattr(b, 'background_transparent', idx == 0))
        self._update_background_controls_enabled()

    def _on_shape_changed(self, idx):
        shape_map = {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}
        self._apply_to_selected(lambda b: setattr(b, 'shape', shape_map.get(idx, "rectangle")))
        self._update_background_controls_enabled()

    def _on_text_opacity_changed(self, val):
        opacity = 1.0 - float(val) / 100.0
        self._apply_to_selected(
            lambda b: setattr(b, 'text_opacity', opacity), clear_rich_text=False, coalesce="text_opacity"
        )

    def _on_bg_opacity_changed(self, val):
        opacity = max(0.0, min(1.0, float(val) / 100.0))
        self._apply_to_selected(lambda b: setattr(b, 'background_opacity', opacity), coalesce="bg_opacity")

    def _on_corner_radius_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'corner_radius', int(val)), coalesce="radius")

    def _on_outline_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'has_outline', checked))
        self._update_effect_controls_enabled()

    def _on_outline_thickness_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'outline_thickness', val), coalesce="outline")

    def _on_glow_toggled(self, checked):
        self._apply_to_selected(lambda b: setattr(b, 'has_glow', checked))
        self._update_effect_controls_enabled()

    def _on_glow_thickness_changed(self, val):
        self._apply_to_selected(lambda b: setattr(b, 'glow_thickness', val), coalesce="glow")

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
                self.bg_combo.setCurrentIndex(1)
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
        """Show the color on the button; the hex value is kept in a property for style saving."""
        if not isinstance(color, QColor):
            color = QColor(color)
        button.setProperty("color_hex", color.name())
        set_tip(button, button.property("tip_title") or tr("Màu"), desc=color.name().upper())
        if button is getattr(self, "btn_text_color", None):
            button.setIcon(text_color_icon(color))
            button.setIconSize(QSize(20, 20))
            mirror = getattr(self, "panel_text_color_btn", None)
            if mirror is not None:
                self._set_color_button_preview(mirror, color)
            return
        swatch = QPixmap(16, 16)
        swatch.fill(color)
        button.setIcon(QIcon(swatch))
        button.setIconSize(QSize(16, 16))
        button.setStyleSheet(
            f"QPushButton {{ background-color: {color.name()}; border: 1px solid #666; border-radius: 2px; }}"
        )

    @staticmethod
    def _button_color_hex(button, default):
        return QColor(button.property("color_hex") or default).name()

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
        styles = style_presets.load_styles(self.app.settings)
        if styles:
            self.style_preset_combo.addItems(style_presets.ordered_names(styles))
        else:
            self.style_preset_combo.addItem(tr("Chưa có style"))
        if current_text == self.CUSTOM_STYLE_NAME and self.style_preset_combo.findText(self.CUSTOM_STYLE_NAME) == -1:
            self.style_preset_combo.addItem(self.CUSTOM_STYLE_NAME)
        if current_text and self.style_preset_combo.findText(current_text) != -1:
            self.style_preset_combo.setCurrentText(current_text)
        self.style_preset_combo.blockSignals(False)

    def _on_style_preset_changed(self, name):
        """The combo was changed from the keyboard: apply that style like a click in the gallery."""
        if untr(name) in (self.CUSTOM_STYLE_NAME, "Chưa có style"):
            return
        preset = style_presets.load_styles(self.app.settings).get(name)
        if preset:
            if self._get_selected_blocks():
                self.apply_style_named(name)
            else:
                self._sync_controls_from_style_preset(preset)

    def _set_style_combo_text(self, name):
        self.style_preset_combo.blockSignals(True)
        if self.style_preset_combo.findText(name) == -1:
            self.style_preset_combo.addItem(name)
        self.style_preset_combo.setCurrentText(name)
        self.style_preset_combo.blockSignals(False)

    def _block_style_data(self, block):
        return style_presets.block_style_data(block, self.app.display_lang_index)

    def _sync_style_combo_to_block(self, block):
        lang = self.app.display_lang_index
        styles = style_presets.load_styles(self.app.settings)
        matched = next(
            (name for name in style_presets.ordered_names(styles)
             if style_presets.style_matches_block(styles[name], block, lang)),
            None,
        )
        self._set_style_combo_text(matched or self.CUSTOM_STYLE_NAME)

    def apply_style_named(self, name):
        """Apply a saved style to the selected text boxes (or the chosen scope)."""
        preset = style_presets.load_styles(self.app.settings).get(name)
        if not preset:
            return False
        self._set_style_combo_text(name)
        lang = self.app.display_lang_index
        self._apply_to_selected(lambda b: style_presets.apply_style_to_block(b, preset, lang))
        self._sync_controls_from_style_preset(preset)
        return True

    def apply_style_hotkey(self, digit):
        name = style_presets.style_for_hotkey(style_presets.load_styles(self.app.settings), digit)
        if name is None:
            self.app.show_toast(tr("Chưa có style nào gán {0}").format(style_presets.hotkey_text(digit)), "#e67e22")
            return
        if self.apply_style_named(name):
            self.app.show_toast(tr("Áp style: {0}").format(name), "#3498db")

    def has_selection(self):
        return bool(self._get_selected_blocks())

    def _show_style_gallery(self):
        styles = style_presets.load_styles(self.app.settings)
        popup = StyleGalleryPopup(self, styles, self.style_preset_combo.currentText(), self)
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popup.adjustSize()
        self._style_popup = popup
        popup.move(self.style_preset_combo.mapToGlobal(self.style_preset_combo.rect().bottomLeft()))
        popup.show()

    def _save_styles(self, styles, current=None):
        style_presets.save_styles(self.app.settings, styles)
        self._refresh_style_presets()
        if current:
            self._set_style_combo_text(current)

    def create_style_from_selection(self):
        """New style from the selected text box (or the controls), named and configured in the style dialog."""
        selected = self._get_selected_blocks()
        if selected:
            data = self._block_style_data(selected[0])
        else:
            data = self._control_style_data()
        data[style_presets.APPLY_SIZE_KEY] = False  # new styles leave the size to the auto-fit unless asked
        styles = style_presets.load_styles(self.app.settings)
        dialog = StyleEditDialog("", data, styles, self, title=tr("Tạo style mới"))
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        name = dialog.style_name()
        styles[name] = dialog.result_style()
        style_presets.assign_hotkey(styles, name, style_presets.hotkey_of(styles[name]))
        self._save_styles(styles, name)
        self.app.show_toast(tr("Đã lưu style: {0}").format(name))

    def modify_style(self, name):
        styles = style_presets.load_styles(self.app.settings)
        if name not in styles:
            return
        dialog = StyleEditDialog(name, styles[name], styles, self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        new_name = dialog.style_name()
        result = dialog.result_style()
        styles.pop(name)
        styles[new_name] = result
        style_presets.assign_hotkey(styles, new_name, style_presets.hotkey_of(result))
        self._save_styles(styles, new_name)
        self.app.show_toast(tr("Đã sửa style: {0}").format(new_name))

    def update_style_from_selection(self, name):
        styles = style_presets.load_styles(self.app.settings)
        selected = self._get_selected_blocks()
        if name not in styles or not selected:
            return
        styles[name] = style_presets.updated_from_block(styles[name], selected[0], self.app.display_lang_index)
        self._save_styles(styles, name)
        self.app.show_toast(tr("Đã cập nhật style {0} theo textbox đang chọn").format(name))

    def rename_style(self, name):
        from PyQt6.QtWidgets import QInputDialog
        styles = style_presets.load_styles(self.app.settings)
        if name not in styles:
            return
        new_name, ok = QInputDialog.getText(self, tr("Đổi tên style"), tr("Tên mới:"), QLineEdit.EchoMode.Normal, name)
        new_name = new_name.strip()
        if not ok or not new_name or new_name == name:
            return
        if new_name in styles:
            self.app.show_toast(tr("Đã có style tên {0}").format(new_name), "#e67e22")
            return
        styles = {(new_name if key == name else key): value for key, value in styles.items()}
        self._save_styles(styles, new_name)
        self.app.show_toast(tr("Đã đổi tên style thành {0}").format(new_name))

    def remove_style(self, name):
        from PyQt6.QtWidgets import QMessageBox
        styles = style_presets.load_styles(self.app.settings)
        if name not in styles:
            return
        if QMessageBox.question(self, tr("Xóa style"), tr("Xóa style '{0}'?").format(name)) != QMessageBox.StandardButton.Yes:
            return
        styles.pop(name)
        self._save_styles(styles)
        self.app.show_toast(tr("Đã xóa style: {0}").format(name), "#e67e22")

    def select_blocks_with_style(self, name):
        preset = style_presets.load_styles(self.app.settings).get(name)
        if not preset:
            return
        lang = self.app.display_lang_index
        count = 0
        for block in self.app.ocr_blocks:
            block.selected = style_presets.style_matches_block(preset, block, lang)
            count += block.selected
        self.app.on_canvas_selection_changed(switch_to_edit=bool(count))
        self.app.show_toast(tr("Đã chọn {0} textbox dùng style {1}").format(count, name), "#3498db")

    def _control_style_data(self):
        """Style read from the edit controls, for when no text box is selected."""
        shape_map = {0: "rectangle", 1: "rounded_rectangle", 2: "ellipse"}
        return {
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
            "text_color": self._button_color_hex(self.btn_text_color, "#000000"),
            "bg_transparent": self.bg_combo.currentIndex() == 0,
            "background_color": QColor(self._button_color_hex(self.btn_bg_color, "#ffffff")).name(),
            "background_opacity": float(self.bg_opacity_spin.value()) / 100.0,
            "shape": shape_map.get(self.shape_combo.currentIndex(), "rectangle"),
            "corner_radius": int(self.corner_radius_spin.value()),
            "has_outline": self.check_outline.isChecked(),
            "outline_color": self._button_color_hex(self.btn_outline_color, "#ffffff"),
            "outline_thickness": int(self.spin_outline.value()),
            "has_glow": self.check_glow.isChecked(),
            "glow_color": self._button_color_hex(self.btn_glow_color, "#ffffff"),
            "glow_thickness": int(self.spin_glow.value()),
        }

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
        if style_presets.applies_font_size(preset):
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
        self.bg_combo.setCurrentIndex(0 if bg_transparent else 1)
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
        self._refresh_align_buttons()
        self._sync_panel_text_controls()
        self._update_color_button_previews(type("_Tmp", (), {
            "text_color": QColor(preset.get("text_color", "#000000")),
            "background_color": QColor(preset.get("background_color", "#ffffff")),
            "outline_color": QColor(preset.get("outline_color", "#000000")),
            "glow_color": QColor(preset.get("glow_color", "#ffffff")),
        })())

    # ── Mask tab callbacks ────────────────────────────────────────
    def _on_edit_scope_toggled(self, checked):
        self.app.toggle_edit_all_pages(checked)
        self.edit_scope_btn.setText(tr("Chỉnh tất cả trang") if checked else tr("Chỉnh trang hiện tại"))

    def _on_brush_size_changed(self, val):
        self.app.mask_brush_size = val

    def _on_brush_mode_toggled(self, checked):
        self.app.set_mask_erase(checked)

    def sync_mask_erase(self, erasing):
        """Show the erase state on both erase buttons (Mask tab and Clean tab) without re-triggering them."""
        for btn in (self.brush_mode_btn, self.clean_erase_btn):
            btn.blockSignals(True)
            btn.setChecked(bool(erasing))
            btn.blockSignals(False)
        self.brush_mode_btn.setIcon(icon("eraser" if erasing else "brush", 18))
        set_tip(
            self.brush_mode_btn,
            tr("Đang tẩy mask") if erasing else tr("Chuyển cọ sang tẩy"),
            "X",
            tr("Nhấp để chuyển giữa vẽ và tẩy"),
        )

    def _on_mask_tool_selected(self, tool_id):
        modes = {0: "brush", 1: "rect", 2: "move", 3: "resize", 4: "pen", 5: "fill"}
        self.app.set_mask_tool_mode(modes.get(int(tool_id), "brush"))

    def _on_manual_tool_selected(self, tool_id):
        mode = "lasso" if int(tool_id) == 1 else "rect"
        self.app.set_manual_tool_mode(mode)

    def set_mask_tool_mode(self, mode):
        buttons = {
            "brush": self.mask_tool_brush_btn,
            "rect": self.mask_tool_rect_btn,
            "move": getattr(self, "mask_tool_move_btn", None),
            "resize": getattr(self, "mask_tool_resize_btn", None),
            "pen": getattr(self, "mask_tool_pen_btn", None),
            "fill": getattr(self, "mask_tool_fill_btn", None),
        }
        active = buttons.get(str(mode).lower(), self.mask_tool_brush_btn)
        for btn in buttons.values():
            if not btn:
                continue
            btn.blockSignals(True)
            btn.setChecked(btn is active)
            btn.blockSignals(False)
        for key, btn in getattr(self, "clean_tool_buttons", {}).items():
            btn.blockSignals(True)
            btn.setChecked(key == str(mode).lower())
            btn.blockSignals(False)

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
    def edit_translation_prompt(self):
        from PyQt6.QtWidgets import QInputDialog
        current = str(self.app.settings.value(translation_prompt.CUSTOM_PROMPT_KEY, "", type=str) or "")
        text, ok = QInputDialog.getMultiLineText(
            self, tr("Prompt dịch riêng"),
            tr("Hướng dẫn thêm cho AI (ví dụ: xưng hô anh/em, giữ nguyên tên chiêu thức...).\nĐược gửi kèm style dịch ở mọi lần dịch:"),
            current,
        )
        if ok:
            self.app.settings.setValue(translation_prompt.CUSTOM_PROMPT_KEY, text.strip())
            self.app.show_toast(tr("Đã lưu prompt dịch riêng") if text.strip() else tr("Đã xóa prompt dịch riêng"))

    def choose_translation_context_file(self):
        from PyQt6.QtWidgets import QFileDialog
        current = str(self.app.settings.value(translation_prompt.CONTEXT_FILE_KEY, "", type=str) or "")
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn file ngữ cảnh / tên nhân vật"), current, tr("Văn bản (*.txt *.md);;Tất cả (*)"),
        )
        if not path:
            return
        self.app.settings.setValue(translation_prompt.CONTEXT_FILE_KEY, path)
        self._refresh_context_label()
        text, truncated = translation_prompt.read_context_file(path)
        if not text:
            self.app.show_toast(tr("File ngữ cảnh trống hoặc không đọc được"), "#e67e22")
        elif truncated:
            self.app.show_toast(
                tr("File dài quá, chỉ gửi {0} ký tự đầu tiên").format(translation_prompt.MAX_CONTEXT_CHARS), "#e67e22",
            )

    def clear_translation_context_file(self):
        self.app.settings.setValue(translation_prompt.CONTEXT_FILE_KEY, "")
        self._refresh_context_label()

    def _refresh_context_label(self):
        path = str(self.app.settings.value(translation_prompt.CONTEXT_FILE_KEY, "", type=str) or "")
        self.context_file_label.setText(os.path.basename(path) if path else tr("Chưa chọn file"))
        self.context_file_label.setToolTip(path)
        self.btn_context_clear.setEnabled(bool(path))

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
        is_cloud = provider_kind == "Cloud"
        self.provider_kind_label.setPixmap(icon("cloud" if is_cloud else "computer", 18).pixmap(18, 18))
        set_tip(
            self.provider_kind_label,
            tr("Dịch qua Internet (Cloud)") if is_cloud else tr("Chạy trên máy (Offline/Local)"),
        )
        # Update model list
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if is_openai:
            local_models = self.app._list_ollama_models()
            if local_models:
                self.model_combo.addItems(local_models)
            else:
                self.model_combo.addItem("gemma3")
            self.model_combo.setEnabled(True)
        elif is_openai_cloud:
            self.model_combo.addItems(["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1", "gpt-5-mini"])
            self.model_combo.setEnabled(True)
        elif provider_name == "Gemini":
            from .translator import GEMINI_MODELS
            self.model_combo.addItems(GEMINI_MODELS)
            self.model_combo.setEnabled(True)
            self.app.request_gemini_models()
        elif is_hf:
            self.model_combo.addItems([
                "Helsinki-NLP/opus-mt-ja-en",
                "Helsinki-NLP/opus-mt-ja-vi",
                "Helsinki-NLP/opus-mt-en-vi",
                "Helsinki-NLP/opus-mt-vi-en",
            ])
            self.model_combo.setEnabled(True)
        else:
            self.model_combo.addItem(tr("(Không cần model)"))
            self.model_combo.setEnabled(False)
        self.model_combo.blockSignals(False)
        # Force re-create translator on next translate
        self.app.translator = None

    def _on_model_changed(self, model_name):
        """Reset translator when model selection changes."""
        self.app.translator = None

    def switch_to_edit_tab(self):
        current = self.currentIndex()
        if current != self.edit_tab_index:
            self._tab_before_selection = current
            self._auto_switching = True
            try:
                self.setCurrentIndex(self.edit_tab_index)
            finally:
                self._auto_switching = False

    def restore_tab_after_deselect(self):
        previous = self._tab_before_selection
        self._tab_before_selection = None
        if previous is not None and self.currentIndex() == self.edit_tab_index:
            self.setCurrentIndex(previous)

    def _on_current_tab_changed(self, _index):
        # A tab picked by the user (or another feature) replaces the one to go back to.
        if not self._auto_switching:
            self._tab_before_selection = None
