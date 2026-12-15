"""
Dialog for syncing text between two JSON project files with:
- 2-column page list (Origin vs Tool)
- Double-page detection & highlighting (width > height)
- Splitting double pages into 2 single pages with coordinate shifting
- Merging 2 single pages into 1 double page with coordinate shifting
- Adding, deleting, moving pages to equalize page counts
- Scaling Tool coordinates to Origin dimensions
- Top-to-bottom, left-to-right reading order sorting
- IoU / spatial overlap matching & text slot synchronization
"""

from .i18n import tr
import os
import copy
from PyQt6.QtWidgets import (
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QComboBox,
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QGroupBox,
    QMessageBox,
    QFileDialog,
    QSplitter,
)
from PyQt6.QtGui import QColor, QFont, QBrush, QIcon, QImageReader, QPixmap
from PyQt6.QtCore import QSize, Qt

from .image_io import load_pixmap
from .sync_json_engine import (
    PageItem,
    attach_image_sources,
    load_json_as_pages,
    render_page_thumbnail,
    save_pages_as_combined_json,
    split_double_page,
    merge_single_pages,
    scale_page_to_target_size,
    sort_blocks_reading_order,
    match_page_bubbles,
    get_slot_text,
    set_slot_text,
    sync_matched_bubbles,
)


class JsonSyncWizardDialog(QDialog):
    SLOT_NAMES = [tr("Nội dung Gốc"), tr("Bản Dịch 1"), tr("Bản Dịch 2")]
    PROJECT_FILTER = "Project (*.json *.mgt);;JSON Projects (*.json);;MangaText (*.mgt)"
    THUMB_HEIGHT = 120
    PAGE_COLUMNS = ["STT", tr("Ảnh"), tr("Tên Trang"), tr("Kích Thước"), "Box", tr("Loại Trang")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        self.setWindowTitle(tr("Đồng Bộ File JSON Dự Án (Sync Wizard)"))
        self.setModal(True)
        self.resize(1200, 860)

        self.origin_pages = []
        self.tool_pages = []
        self.preview_matches_map = {}
        self._source_images = {}
        self._thumb_cache = {}
        self._active_side = "origin"
        self._syncing_scroll = False

        self.init_ui()

    def init_ui(self):
        root_layout = QVBoxLayout(self)

        # Step 1: File Selection & Options
        file_group = QGroupBox(tr("1. Chọn File JSON Dự Án"))
        file_grid = QGridLayout(file_group)

        # File Origin
        file_grid.addWidget(QLabel(tr("File JSON Origin (Gốc / Đích):")), 0, 0)
        self.origin_file_edit = QLineEdit()
        self.origin_file_edit.setPlaceholderText(tr("File dự án gốc để nhận bản dịch (.json hoặc .mgt)"))
        btn_browse_origin = QPushButton(tr("Chọn File..."))
        btn_browse_origin.clicked.connect(lambda: self._browse_json("origin"))
        btn_use_current = QPushButton(tr("Dùng Dự Án Hiện Tại"))
        btn_use_current.clicked.connect(self._use_current_project)
        btn_images_origin = QPushButton(tr("Thư mục ảnh..."))
        btn_images_origin.setToolTip(tr("Thư mục chứa ảnh của các trang để hiện thumbnail (mặc định: cùng thư mục với file)"))
        btn_images_origin.clicked.connect(lambda: self._choose_image_folder("origin"))
        file_grid.addWidget(self.origin_file_edit, 0, 1)
        file_grid.addWidget(btn_browse_origin, 0, 2)
        file_grid.addWidget(btn_use_current, 0, 3)
        file_grid.addWidget(btn_images_origin, 0, 4)

        # File Tool
        file_grid.addWidget(QLabel(tr("File JSON Tool (Nguồn lấy chữ):")), 1, 0)
        self.tool_file_edit = QLineEdit()
        self.tool_file_edit.setPlaceholderText(tr("File dự án nguồn chứa chữ cần đồng bộ (.json hoặc .mgt)"))
        btn_browse_tool = QPushButton(tr("Chọn File..."))
        btn_browse_tool.clicked.connect(lambda: self._browse_json("tool"))
        btn_images_tool = QPushButton(tr("Thư mục ảnh..."))
        btn_images_tool.setToolTip(tr("Thư mục chứa ảnh của các trang để hiện thumbnail (mặc định: cùng thư mục với file)"))
        btn_images_tool.clicked.connect(lambda: self._choose_image_folder("tool"))
        file_grid.addWidget(self.tool_file_edit, 1, 1)
        file_grid.addWidget(btn_browse_tool, 1, 2)
        file_grid.addWidget(btn_images_tool, 1, 4)

        root_layout.addWidget(file_group)

        # ── Step 2: Page Alignment & Double-Page Operations (2 Columns) ──────
        page_group = QGroupBox(tr("2. Danh Sách Trang (2 Cột) & Đồng Bộ Trang Đôi / Trang Đơn"))
        page_lay = QVBoxLayout(page_group)

        # Operations Toolbar
        btn_bar = QHBoxLayout()
        self.btn_split_page = QPushButton(tr("✂️ Tách Trang Đôi"))
        self.btn_split_page.setToolTip(tr("Tách trang đôi đang chọn thành 2 trang đơn (nửa trái giữ nguyên x, nửa phải lùi x)"))
        self.btn_split_page.clicked.connect(self._split_selected_double_page)

        self.btn_merge_pages = QPushButton(tr("🔗 Gộp 2 Trang Đơn Thành Trang Đôi"))
        self.btn_merge_pages.setToolTip(tr("Gộp 2 trang đơn được chọn thành 1 trang đôi (trang sau đẩy x sang phải)"))
        self.btn_merge_pages.clicked.connect(self._merge_selected_single_pages)

        self.btn_add_blank = QPushButton(tr("➕ Thêm Trang Trống"))
        self.btn_add_blank.clicked.connect(self._add_blank_page)

        self.btn_delete_page = QPushButton(tr("🗑️ Xóa Trang"))
        self.btn_delete_page.clicked.connect(self._delete_page)

        self.btn_move_up = QPushButton(tr("▲ Lên"))
        self.btn_move_up.clicked.connect(lambda: self._move_page(-1))

        self.btn_move_down = QPushButton(tr("▼ Xuống"))
        self.btn_move_down.clicked.connect(lambda: self._move_page(1))

        self.btn_auto_pad = QPushButton(tr("⚖️ Tự Động Căn Đều Trang"))
        self.btn_auto_pad.clicked.connect(self._auto_pad_pages)

        btn_bar.addWidget(self.btn_split_page)
        btn_bar.addWidget(self.btn_merge_pages)
        btn_bar.addWidget(self.btn_add_blank)
        btn_bar.addWidget(self.btn_delete_page)
        btn_bar.addWidget(self.btn_move_up)
        btn_bar.addWidget(self.btn_move_down)
        btn_bar.addWidget(self.btn_auto_pad)
        btn_bar.addStretch()
        page_lay.addLayout(btn_bar)

        # Splitter with 2 Table Columns
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Column: Origin Pages
        left_box = QWidget()
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_origin_status = QLabel(tr("File Origin: (Chưa nạp)"))
        self.lbl_origin_status.setStyleSheet("font-weight: bold; color: #dcdcdc;")
        self.table_origin = self._make_page_table()
        left_lay.addWidget(self.lbl_origin_status)
        left_lay.addWidget(self.table_origin)

        # Right Column: Tool Pages
        right_box = QWidget()
        right_lay = QVBoxLayout(right_box)
        right_lay.setContentsMargins(0, 0, 0, 0)
        self.lbl_tool_status = QLabel(tr("File Tool: (Chưa nạp)"))
        self.lbl_tool_status.setStyleSheet("font-weight: bold; color: #dcdcdc;")
        self.table_tool = self._make_page_table()
        right_lay.addWidget(self.lbl_tool_status)
        right_lay.addWidget(self.table_tool)

        # Selecting in one column drops the other's selection, so add/delete/move act on the column last clicked.
        self.table_origin.itemSelectionChanged.connect(lambda: self._on_selection_changed("origin"))
        self.table_tool.itemSelectionChanged.connect(lambda: self._on_selection_changed("tool"))

        # Both columns scroll together, so a page that is off shows next to its partner.
        for table, other in ((self.table_origin, self.table_tool), (self.table_tool, self.table_origin)):
            table.verticalScrollBar().valueChanged.connect(lambda value, other=other: self._mirror_scroll(other, value))

        splitter.addWidget(left_box)
        splitter.addWidget(right_box)
        splitter.setSizes([500, 500])
        page_lay.addWidget(splitter)
        root_layout.addWidget(page_group, 3)

        # Step 3: Preview & Slot Mapping
        preview_group = QGroupBox(tr("3. Kiểm Tra Khớp Tọa Độ Bóng Thoại & Thiết Lập Ô Văn Bản Đồng Bộ"))
        preview_lay = QVBoxLayout(preview_group)

        # Slot options & Action bar
        sync_opts_lay = QHBoxLayout()
        sync_opts_lay.setContentsMargins(0, 0, 0, 0)
        self.source_slot_combo = QComboBox()
        self.source_slot_combo.addItems(self.SLOT_NAMES)
        self.source_slot_combo.setCurrentIndex(1)  # Default: Dịch 1
        self.source_slot_combo.currentIndexChanged.connect(self._on_slot_or_option_changed)

        self.target_slot_combo = QComboBox()
        self.target_slot_combo.addItems(self.SLOT_NAMES)
        self.target_slot_combo.setCurrentIndex(1)  # Default: Dịch 1
        self.target_slot_combo.currentIndexChanged.connect(self._on_slot_or_option_changed)

        self.check_add_unmatched = QCheckBox(tr("Thêm hộp thoại chưa khớp từ Tool vào Origin"))
        self.check_add_unmatched.toggled.connect(self._on_slot_or_option_changed)

        sync_opts_lay.addWidget(QLabel(tr("Nguồn (Tool):")))
        sync_opts_lay.addWidget(self.source_slot_combo)
        sync_opts_lay.addWidget(QLabel(tr("→  Đích (Origin):")))
        sync_opts_lay.addWidget(self.target_slot_combo)
        sync_opts_lay.addWidget(self.check_add_unmatched)
        sync_opts_lay.addStretch()

        preview_lay.addLayout(sync_opts_lay)

        prev_bar = QHBoxLayout()
        self.btn_preview = QPushButton(tr("🔍 Kiểm Tra Ghép Cặp Bóng Thoại (Preview)"))
        self.btn_preview.setStyleSheet("font-weight: bold; padding: 6px 12px;")
        self.btn_preview.clicked.connect(self._run_preview)
        self.lbl_preview_summary = QLabel(tr("Nhấn 'Kiểm Tra Ghép Cặp' sau khi đã căn khớp số trang."))
        self.lbl_preview_summary.setStyleSheet("color: #7f8c8d; font-weight: bold;")
        prev_bar.addWidget(self.btn_preview)
        prev_bar.addWidget(self.lbl_preview_summary)
        prev_bar.addStretch()
        preview_lay.addLayout(prev_bar)

        self.table_preview = QTableWidget()
        self.table_preview.setColumnCount(5)
        self.table_preview.setHorizontalHeaderLabels(["Trang", tr("Tọa Độ Box Origin"), tr("Text Nguồn (Tool)"), tr("Text Đích Cũ"), tr("Trạng Thái Khớp")])
        self.table_preview.horizontalHeader().setStretchLastSection(True)
        self.table_preview.setAlternatingRowColors(True)
        preview_lay.addWidget(self.table_preview)

        root_layout.addWidget(preview_group, 2)

        # ── Action Buttons ───────────────────────────────────────────────────
        action_bar = QHBoxLayout()
        self.btn_apply_app = QPushButton(tr("✨ Áp Dụng Trực Tiếp Vào Dự Án Đang Mở"))
        self.btn_apply_app.setEnabled(False)
        self.btn_apply_app.setStyleSheet("background: #27ae60; color: white; font-weight: bold; padding: 6px 14px;")
        self.btn_apply_app.clicked.connect(self._apply_to_current_app)

        self.btn_save_json = QPushButton(tr("💾 Lưu Thành File JSON Dự Án Mới..."))
        self.btn_save_json.setEnabled(False)
        self.btn_save_json.clicked.connect(self._save_to_new_json)

        btn_cancel = QPushButton(tr("Đóng"))
        btn_cancel.clicked.connect(self.reject)

        action_bar.addWidget(self.btn_apply_app)
        action_bar.addWidget(self.btn_save_json)
        action_bar.addStretch()
        action_bar.addWidget(btn_cancel)
        root_layout.addLayout(action_bar)

    # ── File Loading & Helpers ───────────────────────────────────────────────
    def _make_page_table(self):
        table = QTableWidget()
        table.setColumnCount(len(self.PAGE_COLUMNS))
        table.setHorizontalHeaderLabels(self.PAGE_COLUMNS)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        table.horizontalHeader().setStretchLastSection(True)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        # Same row height and per-pixel scrolling on both sides keep mirrored scroll positions on the same page.
        table.verticalHeader().setDefaultSectionSize(self.THUMB_HEIGHT + 8)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        table.setIconSize(QSize(2 * self.THUMB_HEIGHT, self.THUMB_HEIGHT))
        return table

    def _mirror_scroll(self, other, value):
        if self._syncing_scroll:
            return
        self._syncing_scroll = True
        try:
            other.verticalScrollBar().setValue(value)
        finally:
            self._syncing_scroll = False

    def _load_source_image(self, path):
        """Page picture reduced for thumbnails, read once per file."""
        if path not in self._source_images:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and size.height() > 2 * self.THUMB_HEIGHT:
                reader.setScaledSize(size.scaled(QSize(100000, 2 * self.THUMB_HEIGHT), Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            self._source_images[path] = None if image.isNull() else image
        return self._source_images[path]

    def _browse_json(self, target="origin"):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn file dự án ({0})").format(target.upper()), "", self.PROJECT_FILTER
        )
        if not path:
            return
        if target == "origin":
            self.origin_file_edit.setText(path)
            self._load_origin_pages(path)
        else:
            self.tool_file_edit.setText(path)
            self._load_tool_pages(path)

    def _choose_image_folder(self, target):
        pages = self.origin_pages if target == "origin" else self.tool_pages
        if not pages:
            QMessageBox.information(self, tr("Thư mục ảnh"), tr("Hãy chọn file dự án trước."))
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Chọn thư mục chứa ảnh các trang"))
        if not folder:
            return
        matched = attach_image_sources(pages, folder)
        self._refresh_tables()
        if not matched:
            QMessageBox.information(self, tr("Thư mục ảnh"), tr("Không có ảnh nào trùng tên với các trang trong thư mục này."))

    def _use_current_project(self):
        if not self.parent_window or not hasattr(self.parent_window, "image_paths"):
            QMessageBox.warning(self, tr("Chú ý"), tr("Không có dự án nào đang mở trong ứng dụng."))
            return

        if not self.parent_window.image_paths and not self.parent_window.image_path:
            QMessageBox.warning(self, tr("Chú ý"), tr("Chưa có trang ảnh nào trong dự án hiện tại."))
            return

        image_paths = self.parent_window.image_paths or [self.parent_window.image_path]
        pages = []
        for img_path in image_paths:
            blocks = self.parent_window.image_ocr_data.get(img_path, self.parent_window.ocr_blocks)
            if img_path == self.parent_window.image_path:
                blocks = self.parent_window.ocr_blocks
            pixmap = load_pixmap(img_path)
            size = [pixmap.width(), pixmap.height()] if not pixmap.isNull() else [1000, 1400]
            pages.append(PageItem(
                os.path.basename(img_path), size, blocks, [{"path": img_path, "x": 0.0, "w": float(size[0])}],
            ))

        self.origin_pages = pages
        self.origin_file_edit.setText(tr("[Dự Án Đang Mở Trong Ứng Dụng]"))
        self._refresh_tables()
        self.lbl_origin_status.setText(tr("File Origin: [Dự Án Hiện Tại] ({0} trang)").format(len(self.origin_pages)))

    def _load_origin_pages(self, path):
        try:
            self.origin_pages = load_json_as_pages(path)
            attach_image_sources(self.origin_pages, os.path.dirname(path))
            self.lbl_origin_status.setText(f"File Origin: {os.path.basename(path)} ({len(self.origin_pages)} trang)")
            self._refresh_tables()
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Nạp File Origin"), str(e))

    def _load_tool_pages(self, path):
        try:
            self.tool_pages = load_json_as_pages(path)
            attach_image_sources(self.tool_pages, os.path.dirname(path))
            self.lbl_tool_status.setText(f"File Tool: {os.path.basename(path)} ({len(self.tool_pages)} trang)")
            self._refresh_tables()
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Nạp File Tool"), str(e))

    # ── Table Refreshing & Highlighting ──────────────────────────────────────
    def _refresh_tables(self, sides=("origin", "tool")):
        if "origin" in sides:
            self._fill_page_table(self.table_origin, self.origin_pages)
        if "tool" in sides:
            self._fill_page_table(self.table_tool, self.tool_pages)
        live = {id(page) for page in self.origin_pages + self.tool_pages}
        self._thumb_cache = {key: entry for key, entry in self._thumb_cache.items() if key in live}
        self.btn_apply_app.setEnabled(False)
        self.btn_save_json.setEnabled(False)

    def _page_thumbnail(self, page):
        """Thumbnail drawn once per page and redrawn only when what it shows changes."""
        signature = (
            page.filename, tuple(page.image_size),
            tuple((source["path"], source["x"], source["w"]) for source in page.sources),
            tuple((b.rect.x(), b.rect.y(), b.rect.width(), b.rect.height()) for b in page.blocks),
        )
        cached = self._thumb_cache.get(id(page))
        if cached is None or cached[1] != signature:
            pixmap = render_page_thumbnail(page, self._load_source_image, self.THUMB_HEIGHT)
            cached = self._thumb_cache[id(page)] = (page, signature, pixmap)  # holds `page` so its id stays unique
        return cached[2]

    def _on_selection_changed(self, side):
        table, other = (self.table_origin, self.table_tool) if side == "origin" else (self.table_tool, self.table_origin)
        if not table.selectedItems():
            return
        self._active_side = side
        if other.selectedItems():
            other.clearSelection()

    def _fill_page_table(self, table: QTableWidget, pages: list[PageItem]):
        table.setUpdatesEnabled(False)
        try:
            self._fill_page_rows(table, pages)
            table.resizeColumnsToContents()
        finally:
            table.setUpdatesEnabled(True)

    def _fill_page_rows(self, table: QTableWidget, pages: list[PageItem]):
        table.setRowCount(len(pages))
        highlight_bg = QColor(74, 63, 26)    # Dark amber for double pages
        highlight_fg = QColor(240, 199, 94)  # Amber text

        for row, page in enumerate(pages):
            item_stt = QTableWidgetItem(str(row + 1))
            item_thumb = QTableWidgetItem()
            item_thumb.setIcon(QIcon(self._page_thumbnail(page)))
            item_name = QTableWidgetItem(page.filename)
            item_size = QTableWidgetItem(f"{int(page.width)} × {int(page.height)}")
            item_boxes = QTableWidgetItem(str(len(page.blocks)))

            if page.is_double_page:
                item_type = QTableWidgetItem(tr("⚡ TRANG ĐÔI"))
                for item in (item_stt, item_name, item_size, item_boxes, item_type):
                    item.setBackground(highlight_bg)
                    item.setForeground(highlight_fg)
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
            else:
                item_type = QTableWidgetItem(tr("Trang đơn"))

            for column, item in enumerate((item_stt, item_thumb, item_name, item_size, item_boxes, item_type)):
                table.setItem(row, column, item)

    def _active_table_target(self):
        """Determine whether user is interacting with Origin table or Tool table."""
        if self._active_side == "tool":
            return "tool", self.table_tool, self.tool_pages
        return "origin", self.table_origin, self.origin_pages

    # ── Double Page Operations ───────────────────────────────────────────────
    def _split_selected_double_page(self):
        target, table, pages = self._active_table_target()
        rows = sorted(set(idx.row() for idx in table.selectedIndexes()))
        if not rows:
            QMessageBox.information(self, tr("Tách Trang Đôi"), tr("Vui lòng chọn 1 trang đôi trong danh sách."))
            return

        row = rows[0]
        page = pages[row]
        if not page.is_double_page:
            QMessageBox.warning(self, tr("Tách Trang Đôi"), tr("Trang '{0}' không phải là trang đôi (Chiều rộng <= Chiều cao).").format(page.filename))
            return

        p1, p2 = split_double_page(page)
        pages.pop(row)
        pages.insert(row, p2)
        pages.insert(row, p1)

        self._refresh_tables((target,))
        QMessageBox.information(
            self,
            tr("Tách Trang Đôi"),
            tr("Đã tách trang đôi '{0}' thành 2 trang đơn:\n• {1}\n• {2}\nTọa độ bóng thoại nửa bên phải đã được đẩy sang trái bằng độ rộng trang đơn ({3}px).").format(page.filename, p1.filename, p2.filename, int(p1.width))
        )

    def _merge_selected_single_pages(self):
        target, table, pages = self._active_table_target()
        rows = sorted(set(idx.row() for idx in table.selectedIndexes()))
        if len(rows) != 2 or abs(rows[1] - rows[0]) != 1:
            QMessageBox.information(self, tr("Gộp Trang Đôi"), tr("Vui lòng chọn đúng 2 trang đơn LIÊN TIẾP để gộp thành trang đôi."))
            return

        r1, r2 = rows[0], rows[1]
        p_a, p_b = pages[r1], pages[r2]

        merged = merge_single_pages(p_a, p_b)
        pages.pop(r2)
        pages.pop(r1)
        pages.insert(r1, merged)

        self._refresh_tables((target,))
        QMessageBox.information(
            self,
            tr("Gộp Trang Đôi"),
            tr("Đã gộp 2 trang đơn ('{0}', '{1}') thành trang đôi mới:\n• {2} ({3} × {4})\nTọa độ bóng thoại trang 2 đã được dịch sang phải bằng độ rộng trang 1 ({5}px).").format(p_a.filename, p_b.filename, merged.filename, int(merged.width), int(merged.height), int(p_a.width))
        )

    # ── Page Count Management (Add / Delete / Shift / Auto-Pad) ─────────────
    def _add_blank_page(self):
        target, table, pages = self._active_table_target()
        rows = sorted(set(idx.row() for idx in table.selectedIndexes()))
        insert_idx = rows[0] if rows else len(pages)
        dummy_name = f"blank_page_{len(pages) + 1}.jpg"
        pages.insert(insert_idx, PageItem(dummy_name, [1000, 1400], []))
        self._refresh_tables((target,))

    def _delete_page(self):
        target, table, pages = self._active_table_target()
        rows = sorted(set(idx.row() for idx in table.selectedIndexes()), reverse=True)
        if not rows:
            return
        for r in rows:
            pages.pop(r)
        self._refresh_tables((target,))

    def _move_page(self, delta):
        target, table, pages = self._active_table_target()
        rows = sorted(set(idx.row() for idx in table.selectedIndexes()))
        if not rows:
            return
        r = rows[0]
        new_r = r + delta
        if 0 <= new_r < len(pages):
            pages[r], pages[new_r] = pages[new_r], pages[r]
            self._refresh_tables((target,))
            table.selectRow(new_r)

    def _auto_pad_pages(self):
        max_len = max(len(self.origin_pages), len(self.tool_pages))
        while len(self.origin_pages) < max_len:
            self.origin_pages.append(PageItem(f"origin_pad_{len(self.origin_pages)+1}.jpg", [1000, 1400], []))
        while len(self.tool_pages) < max_len:
            self.tool_pages.append(PageItem(f"tool_pad_{len(self.tool_pages)+1}.jpg", [1000, 1400], []))
        self._refresh_tables()
        QMessageBox.information(self, tr("Tự Động Căn Đều"), tr("Đã căn đều hai cột đạt số lượng {0} trang.").format(max_len))

    # ── Step 3 & 4: Preview Matching & Sync Execution ───────────────────────
    def _run_preview(self):
        if not self.origin_pages or not self.tool_pages:
            QMessageBox.warning(self, tr("Xem Trước"), tr("Vui lòng chọn cả File Origin và File Tool trước."))
            return

        if len(self.origin_pages) != len(self.tool_pages):
            QMessageBox.warning(
                self,
                tr("Lệch Số Trang"),
                tr("Số trang hai bên chưa bằng nhau ({0} trang Origin vs {1} trang Tool).\n\nVui lòng xử lý Trang đôi hoặc dùng các nút Tách / Gộp / Thêm / Xóa trang để căn khớp số lượng trang.").format(len(self.origin_pages), len(self.tool_pages))
            )
            return

        source_slot = self.source_slot_combo.currentIndex()
        target_slot = self.target_slot_combo.currentIndex()
        add_unmatched = self.check_add_unmatched.isChecked()

        self.preview_matches_map = {}
        table_rows = []
        total_matched = 0
        total_added = 0

        for page_idx in range(len(self.origin_pages)):
            orig_p = self.origin_pages[page_idx]
            # Deep copy Tool page so preview/matching scales Tool coordinates relative to Origin size
            tool_p = copy.deepcopy(self.tool_pages[page_idx])

            # Adjust tool page scale to match origin dimensions
            scale_page_to_target_size(tool_p, orig_p.width, orig_p.height)

            # Match bubbles spatially
            matches = match_page_bubbles(orig_p.blocks, tool_p.blocks)
            self.preview_matches_map[page_idx] = (orig_p, tool_p, matches)

            for orig_b, tool_b, score in matches:
                page_label = f"Trang {page_idx + 1} ({orig_p.filename})"
                if orig_b is not None and tool_b is not None:
                    total_matched += 1
                    loc = f"[{int(orig_b.rect.x())},{int(orig_b.rect.y())}]"
                    src_txt = get_slot_text(tool_b, source_slot)
                    old_target_txt = get_slot_text(orig_b, target_slot)
                    status = tr("Khớp (Score: {0})").format(int(score))
                    table_rows.append((page_label, loc, src_txt, old_target_txt, status))
                elif orig_b is None and tool_b is not None:
                    src_txt = get_slot_text(tool_b, source_slot)
                    loc = f"Tool [{int(tool_b.rect.x())},{int(tool_b.rect.y())}]"
                    if add_unmatched:
                        total_added += 1
                        table_rows.append((page_label, loc, src_txt, tr("(Chưa có)"), tr("Sẽ thêm mới vào Origin")))
                    else:
                        table_rows.append((page_label, loc, src_txt, tr("(Bỏ qua)"), tr("Không khớp (Bỏ qua)")))
                elif orig_b is not None and tool_b is None:
                    loc = f"Orig [{int(orig_b.rect.x())},{int(orig_b.rect.y())}]"
                    old_target_txt = get_slot_text(orig_b, target_slot)
                    table_rows.append((page_label, loc, tr("(Không có)"), old_target_txt, tr("Giữ nguyên text cũ")))

        self.table_preview.setRowCount(len(table_rows))
        for r, (page, loc, src, old_txt, st) in enumerate(table_rows):
            self.table_preview.setItem(r, 0, QTableWidgetItem(page))
            self.table_preview.setItem(r, 1, QTableWidgetItem(loc))
            self.table_preview.setItem(r, 2, QTableWidgetItem(src[:40]))
            self.table_preview.setItem(r, 3, QTableWidgetItem(old_txt[:40]))
            self.table_preview.setItem(r, 4, QTableWidgetItem(st))

        self.lbl_preview_summary.setText(
            tr("✅ Tìm thấy {0} bóng thoại ghép cặp | {1} bóng thoại mới từ Tool sẽ thêm").format(total_matched, total_added)
        )
        self.lbl_preview_summary.setStyleSheet("color: #27ae60; font-weight: bold;")
        self.btn_apply_app.setEnabled(True)
        self.btn_save_json.setEnabled(True)

    def _on_slot_or_option_changed(self):
        """Update the preview table dynamically when source/target slot or add_unmatched option changes."""
        if not self.preview_matches_map:
            return

        source_slot = self.source_slot_combo.currentIndex()
        target_slot = self.target_slot_combo.currentIndex()
        add_unmatched = self.check_add_unmatched.isChecked()

        table_rows = []
        total_matched = 0
        total_added = 0

        for page_idx, (orig_p, tool_p, matches) in self.preview_matches_map.items():
            for orig_b, tool_b, score in matches:
                page_label = f"Trang {page_idx + 1} ({orig_p.filename})"
                if orig_b is not None and tool_b is not None:
                    total_matched += 1
                    loc = f"[{int(orig_b.rect.x())},{int(orig_b.rect.y())}]"
                    src_txt = get_slot_text(tool_b, source_slot)
                    old_target_txt = get_slot_text(orig_b, target_slot)
                    status = tr("Khớp (Score: {0})").format(int(score))
                    table_rows.append((page_label, loc, src_txt, old_target_txt, status))
                elif orig_b is None and tool_b is not None:
                    src_txt = get_slot_text(tool_b, source_slot)
                    loc = f"Tool [{int(tool_b.rect.x())},{int(tool_b.rect.y())}]"
                    if add_unmatched:
                        total_added += 1
                        table_rows.append((page_label, loc, src_txt, tr("(Chưa có)"), tr("Sẽ thêm mới vào Origin")))
                    else:
                        table_rows.append((page_label, loc, src_txt, tr("(Bỏ qua)"), tr("Không khớp (Bỏ qua)")))
                elif orig_b is not None and tool_b is None:
                    loc = f"Orig [{int(orig_b.rect.x())},{int(orig_b.rect.y())}]"
                    old_target_txt = get_slot_text(orig_b, target_slot)
                    table_rows.append((page_label, loc, tr("(Không có)"), old_target_txt, tr("Giữ nguyên text cũ")))

        self.table_preview.setRowCount(len(table_rows))
        for r, (page, loc, src, old_txt, st) in enumerate(table_rows):
            self.table_preview.setItem(r, 0, QTableWidgetItem(page))
            self.table_preview.setItem(r, 1, QTableWidgetItem(loc))
            self.table_preview.setItem(r, 2, QTableWidgetItem(src[:40]))
            self.table_preview.setItem(r, 3, QTableWidgetItem(old_txt[:40]))
            self.table_preview.setItem(r, 4, QTableWidgetItem(st))

        self.lbl_preview_summary.setText(
            tr("✅ Tìm thấy {0} bóng thoại ghép cặp | {1} bóng thoại mới từ Tool sẽ thêm").format(total_matched, total_added)
        )
        self.lbl_preview_summary.setStyleSheet("color: #27ae60; font-weight: bold;")

    def _execute_sync_into_pages(self):
        source_slot = self.source_slot_combo.currentIndex()
        target_slot = self.target_slot_combo.currentIndex()
        add_unmatched = self.check_add_unmatched.isChecked()

        for page_idx, (orig_p, tool_p, matches) in self.preview_matches_map.items():
            for orig_b, tool_b, score in matches:
                if orig_b is not None and tool_b is not None:
                    src_txt = get_slot_text(tool_b, source_slot)
                    set_slot_text(orig_b, target_slot, src_txt)
                elif orig_b is None and tool_b is not None and add_unmatched:
                    new_b = copy.deepcopy(tool_b)
                    src_txt = get_slot_text(tool_b, source_slot)
                    set_slot_text(new_b, target_slot, src_txt)
                    orig_p.blocks.append(new_b)
            # Maintain reading order
            sort_blocks_reading_order(orig_p.blocks)

    def _apply_to_current_app(self):
        if not self.preview_matches_map:
            return

        self._execute_sync_into_pages()

        if hasattr(self.parent_window, "image_paths") and self.parent_window.image_paths:
            self.parent_window.save_undo()
            for i, page in enumerate(self.origin_pages):
                if i < len(self.parent_window.image_paths):
                    img_path = self.parent_window.image_paths[i]
                    self.parent_window.image_ocr_data[img_path] = page.blocks
            if self.parent_window.image_path:
                self.parent_window.ocr_blocks = self.parent_window.image_ocr_data.get(
                    self.parent_window.image_path, []
                )
                self.parent_window.block_list_panel.update_blocks(self.parent_window.ocr_blocks)
                self.parent_window.update_display()
            self.parent_window.show_toast(tr("✅ Đã đồng bộ văn bản vào dự án hiện tại!"), "#27ae60")
            self.accept()

    def _save_to_new_json(self):
        if not self.preview_matches_map:
            return

        out_path, _ = QFileDialog.getSaveFileName(
            self, tr("Lưu File JSON Dự Án Đã Đồng Bộ"), "synced_project.json", "JSON Projects (*.json)"
        )
        if not out_path:
            return

        self._execute_sync_into_pages()
        save_pages_as_combined_json(self.origin_pages, out_path)
        QMessageBox.information(self, tr("Thành Công"), tr("Đã lưu dự án đồng bộ thành công vào:\n• {0}").format(out_path))
        self.accept()
