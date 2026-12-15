"""Excel-style ribbon for the desktop Manga Reader, matching the Manga Editor look."""
from .i18n import tr
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup, QMenu, QSizePolicy, QSpinBox, QStackedWidget, QTabWidget, QToolButton, QWidget,
)

from .icons import icon
from .ribbon_widgets import SMALL_BUTTON, build_ribbon_page, hbox, set_tip, tool_button
from .theme import ribbon_qss


def _row(*items):
    """One ribbon group: a single row of controls, no caption."""
    widget = QWidget()
    widget.setLayout(hbox(*items))
    return widget


class ReaderRibbon(QTabWidget):
    """Tabs: Tệp, Xem, Chỉnh sửa. One row per tab to leave the screen to the pages."""

    EXPORTED_CONTROLS = (
        "btn_open", "btn_open_archive", "btn_load_json", "btn_save", "display_group", "display_buttons",
        "btn_layout_vertical", "btn_layout_horizontal", "btn_edit_mode", "btn_undo", "btn_delete",
        "btn_move_both", "btn_move_text", "btn_move_mask", "btn_mirror",
        "btn_replace_text", "btn_replace_font", "btn_font_up", "btn_font_down",
        "btn_shift_all_back", "btn_shift_all_fwd", "btn_shift_here_back", "btn_shift_here_fwd",
        "btn_mode_webtoon", "btn_mode_single", "btn_mode_double", "btn_direction", "btn_thumbs", "btn_fit",
        "btn_fit_width", "btn_fit_height", "btn_prev_page", "btn_next_page", "page_spin",
        "btn_rotate_left", "btn_rotate_right", "btn_rotate_all", "btn_rotate_all_left", "btn_reset_rotate",
    )

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self._collapsed = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(ribbon_qss())
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.view_tab_index = self.addTab(self._build_view_tab(), "Xem")
        self.edit_tab_index = self.addTab(self._build_edit_tab(), tr("Chỉnh sửa"))
        self.setCurrentIndex(self.view_tab_index)
        self._build_corner_widgets()
        self._expanded_height = self.tabBar().sizeHint().height() + SMALL_BUTTON + 8
        self.setFixedHeight(self._expanded_height)

        self.tabBarClicked.connect(self._on_tab_clicked)
        self.tabBar().tabBarDoubleClicked.connect(lambda _index: self.toggle_collapsed())
        QShortcut(QKeySequence("Ctrl+F1"), self, activated=self.toggle_collapsed)

    # ── Collapse (double-click a tab or Ctrl+F1, like the editor) ────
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

    def _on_tab_clicked(self, _index):
        if self._collapsed:
            self.set_collapsed(False)

    def _build_corner_widgets(self):
        viewer = self.viewer
        quick = QWidget()
        quick.setObjectName("ribbonCorner")
        self.btn_open = tool_button(
            "open", tr("Mở thư mục manga"), viewer.open_directory,
            desc=tr("Mở thư mục ảnh; tự nạp JSON tổng hợp nếu có"),
        )
        self.btn_open_archive = tool_button(
            "export_archive", tr("Mở file nén"), viewer.open_archive,
            desc=tr("Mở ZIP, CBZ, RAR hoặc CBR (RAR/CBR cần 7-Zip). Ctrl+S lưu project (.mgt) cạnh file nén, không ghi vào file nén."),
        )
        self.btn_load_json = tool_button(
            "import", tr("Nạp JSON"), viewer.load_combined_json,
            desc=tr("Nạp text từ file JSON vào các trang đang mở"),
        )
        self.btn_save = tool_button("save", tr("Lưu project (.mgt)"), viewer.save_all_pages, shortcut="Ctrl+S")
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(lambda: viewer.populate_recent_menu(self.recent_menu))
        self.btn_resume = tool_button(
            "rotate_reset", tr("Đọc tiếp"), viewer.resume_last_reading, menu=self.recent_menu, split=True,
            desc=tr("Mở lại truyện đọc gần nhất tại đúng vị trí đang đọc dở. Mũi tên để chọn trong 10 truyện gần đây."),
        )
        quick_lay = hbox(
            self.btn_open, self.btn_open_archive, self.btn_resume, self.btn_load_json, self.btn_save, spacing=1,
        )
        quick_lay.setContentsMargins(4, 0, 8, 0)
        quick.setLayout(quick_lay)
        self.setCornerWidget(quick, Qt.Corner.TopLeftCorner)

        right = QWidget()
        right.setObjectName("ribbonCorner")
        self.collapse_btn = tool_button("chevron_up", tr("Thu gọn ribbon"), self.toggle_collapsed, shortcut="Ctrl+F1")
        right_lay = hbox(
            self._build_mode_strip(),
            self._build_display_strip(),
            tool_button("help", tr("Phím tắt"), viewer.show_shortcuts, desc=tr("Xem danh sách phím tắt")),
            tool_button(
                "sync", tr("Kiểm tra cập nhật"), viewer.check_for_updates,
                desc=tr("Tìm bản mới trên GitHub và cài đặt ngay trong ứng dụng"),
            ),
            tool_button(
                "translate", tr("Ngôn ngữ giao diện"), viewer.change_language,
                desc=tr("Đổi ngôn ngữ giao diện (cần khởi động lại ứng dụng)"),
            ),
            self.collapse_btn,
            spacing=8,
        )
        right_lay.setContentsMargins(4, 0, 4, 0)
        right.setLayout(right_lay)
        self.setCornerWidget(right, Qt.Corner.TopRightCorner)

    def _build_mode_strip(self):
        """Icon-only reading mode (webtoon / manga 1 page / manga 2 pages) and reading direction."""
        viewer = self.viewer
        self.mode_group = QButtonGroup(self)
        self.btn_mode_webtoon = tool_button(
            "view_webtoon", "Webtoon", None, checkable=True, desc=tr("Cuộn dọc liên tục tất cả các trang"),
        )
        self.btn_mode_single = tool_button(
            "view_single", "Manga 1 trang", None, checkable=True, desc=tr("Mỗi lần một trang, vừa khung hình"),
        )
        self.btn_mode_double = tool_button(
            "view_double", "Manga 2 trang", None, checkable=True,
            desc=tr("Hai trang cạnh nhau, vừa khung hình (trang ảnh ngang đứng một mình)"),
        )
        self.btn_mode_webtoon.setChecked(True)
        buttons = []
        for btn, mode in (
            (self.btn_mode_webtoon, "webtoon"), (self.btn_mode_single, "single"), (self.btn_mode_double, "double"),
        ):
            self.mode_group.addButton(btn)
            btn.clicked.connect(lambda _checked=False, m=mode: viewer.set_view_mode(m))
            buttons.append(btn)

        self.btn_direction = tool_button(
            "read_rtl", tr("Hướng đọc: Phải → Trái"), None, checkable=True,
            desc=tr("Đổi hướng đọc của chế độ Manga: phím mũi tên và thứ tự hai trang theo hướng này"),
        )
        self.btn_direction.setChecked(True)
        self.btn_direction.toggled.connect(viewer.set_reading_rtl)
        buttons.append(self.btn_direction)

        strip = QWidget()
        strip.setLayout(hbox(*buttons, spacing=1))
        return strip

    def _build_display_strip(self):
        """Segmented Ảnh gốc / Ngôn ngữ 1-3 switch in the tab-bar corner, like the editor."""
        viewer = self.viewer
        self.display_group = QButtonGroup(self)
        self.display_buttons = []
        for index, label in enumerate(viewer.DISPLAY_LABELS):
            btn = self._segment(label, viewer.DISPLAY_TOOLTIPS[index])
            btn.setChecked(index == viewer.display_mode)
            self.display_group.addButton(btn, index)
            self.display_buttons.append(btn)
        self.display_group.idClicked.connect(viewer.set_display_mode)
        strip = QWidget()
        strip.setLayout(hbox(*self.display_buttons, spacing=0))
        return strip

    @staticmethod
    def _segment(text, tip, checkable=True):
        btn = QToolButton()
        btn.setText(text)
        btn.setCheckable(checkable)
        btn.setProperty("role", "segment")
        set_tip(btn, tip)
        return btn

    # ── Tab: Xem ─────────────────────────────────────────────────
    def _build_view_tab(self):
        viewer = self.viewer

        self.btn_thumbs = tool_button(
            "pages", tr("Hiện / ẩn thumbnail"), None, text="Thumbnail", checkable=True,
            desc=tr("Danh sách trang thu nhỏ bên trái, bấm để nhảy tới trang"),
        )
        self.btn_thumbs.toggled.connect(viewer.set_thumbnails_visible)

        self.btn_prev_page = tool_button(
            "chevron_up", tr("Trang trước"), viewer.goto_prev_image, shortcut="PageUp",
            desc=tr("Về đúng một trang ở mọi chế độ"),
        )
        self.btn_next_page = tool_button(
            "chevron_down", "Trang sau", viewer.goto_next_image, shortcut="PageDown",
            desc=tr("Sang đúng một trang ở mọi chế độ"),
        )
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setMinimumWidth(96)
        set_tip(self.page_spin, tr("Đi tới trang"), "Ctrl+G", tr("Nhập số trang rồi nhấn Enter"))
        self.page_spin.valueChanged.connect(lambda value: viewer.goto_page(value - 1))

        self.btn_rotate_left = tool_button(
            "rotate_ccw", tr("Xoay trái 90°"), lambda: viewer.rotate_current_page(-90),
            desc=tr("Xoay trang đang xem (chỉ khi đọc, không lưu vào JSON)"),
        )
        self.btn_rotate_right = tool_button(
            "rotate_cw", tr("Xoay phải 90°"), lambda: viewer.rotate_current_page(90),
            desc=tr("Xoay trang đang xem (chỉ khi đọc, không lưu vào JSON)"),
        )
        self.btn_rotate_all = tool_button(
            "rotate_all", tr("Xoay tất cả các trang 90° sang phải"), lambda: viewer.rotate_all_pages(90),
        )
        self.btn_rotate_all_left = tool_button(
            "rotate_all_ccw", tr("Xoay tất cả các trang 90° sang trái"), lambda: viewer.rotate_all_pages(-90),
        )
        self.btn_reset_rotate = tool_button(
            "rotate_reset", tr("Đặt lại xoay"), viewer.reset_rotation,
            desc=tr("Đưa tất cả các trang về góc gốc"),
        )

        self.layout_group = QButtonGroup(self)
        self.btn_layout_vertical = self._segment(tr("Chữ dọc"), tr("Ép mọi hộp văn bản hiển thị theo hướng dọc"))
        self.btn_layout_horizontal = self._segment(tr("Chữ ngang"), tr("Theo thiết lập chữ dọc / ngang của từng hộp"))
        self.btn_layout_horizontal.setChecked(True)
        self.layout_group.addButton(self.btn_layout_vertical)
        self.layout_group.addButton(self.btn_layout_horizontal)
        self.btn_layout_vertical.clicked.connect(lambda: viewer.set_text_orientation("vertical"))
        self.btn_layout_horizontal.clicked.connect(lambda: viewer.set_text_orientation("horizontal"))
        orientation = QWidget()
        orientation.setLayout(hbox(self.btn_layout_vertical, self.btn_layout_horizontal, spacing=0))

        zoom_out = tool_button(
            "zoom_out", tr("Thu nhỏ"), lambda: viewer._apply_zoom(1 / 1.25), text=tr("Thu nhỏ"), shortcut="Ctrl+Wheel",
        )
        zoom_in = tool_button(
            "zoom_in", tr("Phóng to"), lambda: viewer._apply_zoom(1.25), text=tr("Phóng to"), shortcut="Ctrl+Wheel",
        )
        zoom_100 = tool_button("zoom_fit", "Zoom 100%", viewer.zoom_reset, text="100%")
        self.btn_fit = tool_button(
            "resize", tr("Vừa khung"), viewer.fit_to_window, text=tr("Vừa khung"), checkable=True,
            desc=tr("Luôn thu phóng để thấy trọn cả trang (hai trang ở chế độ Manga 2 trang) cho tới khi zoom tay"),
        )
        self.btn_fit_width = tool_button(
            "fit_width", tr("Vừa chiều rộng"), viewer.fit_width, text=tr("Vừa rộng"), checkable=True,
            desc=tr("Luôn thu phóng để chiều rộng trang bằng chiều rộng khung xem, cả khi sang trang khác"),
        )
        self.btn_fit_height = tool_button(
            "fit_height", tr("Vừa chiều cao"), viewer.fit_height, text=tr("Vừa cao"), checkable=True,
            desc=tr("Luôn thu phóng để chiều cao trang bằng chiều cao khung xem, cả khi sang trang khác"),
        )
        return build_ribbon_page([
            _row(self.btn_thumbs, self.btn_prev_page, self.btn_next_page, self.page_spin),
            _row(
                self.btn_rotate_left, self.btn_rotate_right,
                self.btn_rotate_all_left, self.btn_rotate_all, self.btn_reset_rotate,
            ),
            _row(zoom_out, zoom_in, zoom_100, self.btn_fit, self.btn_fit_width, self.btn_fit_height),
            _row(orientation),
        ])

    # ── Tab: Chỉnh sửa ─────────────────────────────────────────
    def _build_edit_tab(self):
        viewer = self.viewer

        self.btn_edit_mode = tool_button(
            "edit_mask", tr("Chế độ chỉnh sửa"), viewer.toggle_edit_mode, text="Edit mode", checkable=True,
            desc=tr("Kéo để di chuyển / co giãn khối theo chế độ bên cạnh, nhấp đúp để sửa text. Ctrl/Shift+click hoặc kéo khung để chọn nhiều khối, Ctrl+A chọn tất cả trong trang đang hiển thị. Phím mũi tên nhích khối đang chọn 5px (giữ Shift: 1px)."),
        )
        self.btn_undo = tool_button(
            "undo", tr("Hoàn tác"), viewer.undo,
            desc=tr("Hoàn tác thao tác chỉnh sửa gần nhất (Ctrl+Z)"),
        )
        self.btn_delete = tool_button(
            "trash", tr("Xoá khối đang chọn"), lambda: viewer.delete_selected(), shortcut="Delete",
            desc=tr("Xoá textbox, mask hoặc cả hai theo chế độ Cả hai / Chỉ text / Chỉ mask"),
        )

        self.move_target_group = QButtonGroup(self)
        self.btn_move_both = self._segment(tr("Cả hai"), tr("Di chuyển cả text và mask cùng lúc"))
        self.btn_move_text = self._segment(tr("Chỉ text"), tr("Chỉ di chuyển vùng text, giữ nguyên mask"))
        self.btn_move_mask = self._segment(tr("Chỉ mask"), tr("Chỉ di chuyển mask, giữ nguyên vị trí text"))
        self.btn_move_both.setChecked(True)
        for btn, target in (
            (self.btn_move_both, "both"), (self.btn_move_text, "text"), (self.btn_move_mask, "mask"),
        ):
            self.move_target_group.addButton(btn)
            btn.clicked.connect(lambda _checked=False, t=target: viewer.set_move_target(t))
        targets = QWidget()
        targets.setLayout(hbox(self.btn_move_both, self.btn_move_text, self.btn_move_mask, spacing=0))

        self.btn_mirror = tool_button(
            "mirror", tr("Mirror tất cả"), viewer.mirror_all_pages, text=tr("Mirror tất cả"),
            desc=tr("Mirror vị trí các khối trên TẤT CẢ trang"),
        )
        self.btn_replace_text = tool_button(
            "replace", tr("Thay thế chữ"), viewer.replace_text_globally, text=tr("Thay chữ"),
        )
        self.btn_replace_font = tool_button(
            "font", tr("Thay thế font"), viewer.replace_font_globally, text="Thay font",
        )
        self.btn_font_up = tool_button(
            "plus", tr("Tăng cỡ chữ"), lambda: viewer.adjust_all_font_sizes(1), text=tr("Cỡ chữ +"),
            desc=tr("Tăng 1 cỡ chữ cho toàn bộ textbox của cột đang hiển thị"),
        )
        self.btn_font_down = tool_button(
            "minus", tr("Giảm cỡ chữ"), lambda: viewer.adjust_all_font_sizes(-1), text=tr("Cỡ chữ −"),
            desc=tr("Giảm 1 cỡ chữ cho toàn bộ textbox của cột đang hiển thị"),
        )

        self.btn_shift_all_back = tool_button(
            "shift_prev", tr("Tất cả về trước"), lambda: viewer.shift_pages("backward", "all"),
            text=tr("Tất cả về trước"), shortcut="Ctrl+PageUp",
            desc=tr("Dịch khối của TẤT CẢ trang lên trang trước (trang đầu mất khối)"),
        )
        self.btn_shift_all_fwd = tool_button(
            "shift_next", tr("Tất cả về sau"), lambda: viewer.shift_pages("forward", "all"),
            text=tr("Tất cả về sau"), shortcut="Ctrl+PageDown",
            desc=tr("Dịch khối của TẤT CẢ trang xuống trang sau (trang cuối mất khối)"),
        )
        self.btn_shift_here_back = tool_button(
            "chevron_left", tr("Từ đây về trước"), lambda: viewer.shift_pages("backward", "from_here_backward"),
            text=tr("Từ đây về trước"), shortcut="Ctrl+Shift+PageUp",
            desc=tr("Dịch khối từ trang active và các trang sau lên một trang"),
        )
        self.btn_shift_here_fwd = tool_button(
            "chevron_right", tr("Từ đây về sau"), lambda: viewer.shift_pages("forward", "from_here_forward"),
            text=tr("Từ đây về sau"), shortcut="Ctrl+Shift+PageDown",
            desc=tr("Dịch khối từ trang active và các trang sau xuống một trang"),
        )
        return build_ribbon_page([
            _row(self.btn_edit_mode, targets, self.btn_undo, self.btn_delete),
            _row(self.btn_mirror, self.btn_replace_text, self.btn_replace_font),
            _row(self.btn_font_up, self.btn_font_down),
            _row(
                self.btn_shift_all_back, self.btn_shift_all_fwd,
                self.btn_shift_here_back, self.btn_shift_here_fwd,
            ),
        ])
