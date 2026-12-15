"""Print / PDF dialog: every layout and printer option on the right, a live preview of the sheets on the left."""

from .i18n import tr
import json
import os

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QPageSize
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo, QPrintPreviewWidget
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QProgressDialog, QPushButton, QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .print_export import GRIDS, OutputOptions, configure_printer, export_pdf, page_size, print_pages, printed_size, run_job

PREVIEW_SHEETS = 12  # the preview draws at most this many sheets; printing and exporting always do every page
SETTINGS_KEY = "print_dialog_state"
SIZE_IDS = QPageSize.PageSizeId
STANDARD_PAPERS = (
    ("A3", SIZE_IDS.A3), ("A4", SIZE_IDS.A4), ("A5", SIZE_IDS.A5), ("A6", SIZE_IDS.A6),
    ("B4 (JIS)", SIZE_IDS.JisB4), ("B5 (JIS)", SIZE_IDS.JisB5), ("B6 (JIS)", SIZE_IDS.JisB6),
    ("Letter", SIZE_IDS.Letter), ("Legal", SIZE_IDS.Legal), ("Tabloid", SIZE_IDS.Tabloid),
)
DUPLEX_NAMES = ("none", "long", "short")


class PrintDialog(QDialog):
    def __init__(self, app, pages, current_index, show_masks=True, show_text=True, parent=None, printer=None):
        super().__init__(parent)
        self.setWindowTitle(tr("In / Xuất PDF vector"))
        self.resize(1180, 760)
        self._app = app
        self._pages = list(pages)
        self._current = max(0, min(len(self._pages) - 1, current_index))
        self._printer = printer or QPrinter(QPrinter.PrinterMode.HighResolution)
        self._paper_sizes = []
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(250)
        self._refresh.timeout.connect(self._update_preview)

        root = QHBoxLayout(self)
        root.addLayout(self._build_preview_side(), 1)
        root.addWidget(self._build_options_side(show_masks, show_text))
        self._fill_destinations()
        self._restore_state()
        self._on_destination_changed()
        self._connect_change_signals()
        self._schedule_preview()

    # ── Layout ───────────────────────────────────────────────────────────
    def _build_preview_side(self):
        side = QVBoxLayout()
        self.preview = QPrintPreviewWidget(self._printer, self)
        self.preview.paintRequested.connect(self._paint_preview)
        self.preview.previewChanged.connect(self._on_preview_changed)

        bar = QHBoxLayout()
        for text, tip, slot in (
            ("−", tr("Thu nhỏ"), self.preview.zoomOut), ("+", tr("Phóng to"), self.preview.zoomIn),
            (tr("Vừa trang"), tr("Xem cả tờ giấy"), self.preview.fitInView), (tr("Vừa ngang"), tr("Vừa chiều ngang"), self.preview.fitToWidth),
        ):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, slot=slot: slot())
            bar.addWidget(button)
        self.view_combo = QComboBox()
        self.view_combo.addItems([tr("Một tờ"), tr("Hai tờ"), tr("Tất cả các tờ")])
        self.view_combo.currentIndexChanged.connect(self._on_view_mode)
        bar.addWidget(self.view_combo)
        bar.addStretch()
        self.sheet_spin = QSpinBox()
        self.sheet_spin.setRange(1, 1)
        self.sheet_spin.setKeyboardTracking(False)
        self.sheet_spin.valueChanged.connect(self.preview.setCurrentPage)
        self.sheet_label = QLabel("/ 0")
        bar.addWidget(QLabel(tr("Tờ")))
        bar.addWidget(self.sheet_spin)
        bar.addWidget(self.sheet_label)
        side.addLayout(bar)
        side.addWidget(self.preview, 1)
        self.preview_note = QLabel()
        self.preview_note.setStyleSheet("color: #8a8a8a;")
        side.addWidget(self.preview_note)
        self.preview.setSinglePageViewMode()
        return side

    def _build_options_side(self, show_masks, show_text):
        panel = QWidget()
        layout = QVBoxLayout(panel)

        # Destination
        box = QGroupBox(tr("Đích"))
        form = QFormLayout(box)
        self.dest_combo = QComboBox()
        form.addRow(self.dest_combo)
        layout.addWidget(box)

        # Paper
        box = QGroupBox(tr("Giấy"))
        form = QFormLayout(box)
        self.paper_combo = QComboBox()
        self.orientation_combo = QComboBox()
        self.orientation_combo.addItems([tr("Tự động theo trang"), tr("Dọc"), "Ngang"])
        self.margin_spin = QDoubleSpinBox()
        self.margin_spin.setRange(0, 50)
        self.margin_spin.setValue(5)
        self.margin_spin.setSuffix(" mm")
        form.addRow(tr("Khổ giấy"), self.paper_combo)
        form.addRow(tr("Hướng giấy"), self.orientation_combo)
        form.addRow(tr("Lề"), self.margin_spin)
        layout.addWidget(box)

        # Layout
        box = QGroupBox(tr("Bố cục"))
        form = QFormLayout(box)
        self.scale_combo = QComboBox()
        self.scale_combo.addItem(tr("Vừa trang"), "fit")
        self.scale_combo.addItem(tr("Lấp đầy trang (cắt phần thừa)"), "fill")
        self.scale_combo.addItem(tr("Kích thước thật (theo DPI)"), "actual")
        self.scale_combo.addItem(tr("Tỉ lệ tuỳ chỉnh (% kích thước thật)"), "percent")
        self.scale_combo.addItem(tr("Kích thước in theo mm"), "size")
        self.percent_spin = QSpinBox()
        self.percent_spin.setRange(10, 400)
        self.percent_spin.setValue(100)
        self.percent_spin.setSuffix(" %")
        self.width_spin = self._size_spin(tr("Chiều rộng của ảnh in ra; Để 'Tự động' thì tính theo chiều cao và tỉ lệ gốc."))
        self.height_spin = self._size_spin(tr("Chiều cao của ảnh in ra; Để 'Tự động' thì tính theo chiều rộng và tỉ lệ gốc."))
        self.size_fit_combo = QComboBox()
        self.size_fit_combo.addItems([tr("Vừa khung (giữ tỉ lệ gốc)"), tr("Kéo giãn cho khớp cả hai chiều")])
        self.size_info = QLabel()
        self.size_info.setWordWrap(True)
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(50, 1200)
        self.dpi_spin.setValue(150)
        self.dpi_spin.setSingleStep(25)
        self.dpi_spin.setSuffix(" dpi")
        self.dpi_spin.setToolTip(
            tr("Độ phân giải của ảnh trên giấy: quyết định kích thước thật khi in, và kích thước trang PDF khi để 'Theo kích thước ảnh'.")
        )
        self.align_combo = QComboBox()
        self.align_combo.addItems([tr("Giữa"), tr("Góc trên trái")])
        self.nup_combo = QComboBox()
        for count in (1, 2, 4):
            self.nup_combo.addItem(tr("{0} trang / tờ").format(count) if count > 1 else tr("1 trang / tờ"), count)
        self.rtl_check = QCheckBox(tr("Đọc từ phải sang trái"))
        self.rtl_check.setChecked(bool(getattr(self._app, "read_right_to_left", False)))
        form.addRow(tr("Tỉ lệ"), self.scale_combo)
        form.addRow("", self.percent_spin)
        form.addRow(tr("Rộng"), self.width_spin)
        form.addRow("Cao", self.height_spin)
        form.addRow(tr("Khi nhập cả hai"), self.size_fit_combo)
        form.addRow(self.size_info)
        form.addRow(tr("DPI ảnh"), self.dpi_spin)
        form.addRow(tr("Căn"), self.align_combo)
        form.addRow(tr("Số trang trên tờ"), self.nup_combo)
        form.addRow("", self.rtl_check)
        layout.addWidget(box)

        # Pages
        box = QGroupBox("Trang")
        column = QVBoxLayout(box)
        self.current_radio = QRadioButton(tr("Trang đang xem ({0})").format(self._current + 1))
        self.all_radio = QRadioButton(tr("Tất cả {0} trang").format(len(self._pages)))
        self.range_radio = QRadioButton(tr("Từ trang"))
        self.current_radio.setChecked(True)
        self.from_spin, self.to_spin = QSpinBox(), QSpinBox()
        for spin, value in ((self.from_spin, 1), (self.to_spin, max(1, len(self._pages)))):
            spin.setRange(1, max(1, len(self._pages)))
            spin.setValue(value)
            spin.setKeyboardTracking(False)
        range_row = QHBoxLayout()
        range_row.addWidget(self.range_radio)
        range_row.addWidget(self.from_spin)
        range_row.addWidget(QLabel(tr("đến")))
        range_row.addWidget(self.to_spin)
        range_row.addStretch()
        self.masks_check = QCheckBox("In mask")
        self.masks_check.setChecked(show_masks)
        self.text_check = QCheckBox("In text")
        self.text_check.setChecked(show_text)
        column.addWidget(self.current_radio)
        column.addWidget(self.all_radio)
        column.addLayout(range_row)
        column.addWidget(self.masks_check)
        column.addWidget(self.text_check)
        layout.addWidget(box)

        # Printer
        self.printer_box = QGroupBox(tr("Chất lượng và máy in"))
        form = QFormLayout(self.printer_box)
        self.image_dpi_combo = QComboBox()
        self.image_dpi_combo.addItem(tr("Giữ nguyên độ phân giải ảnh"), 0)
        for dpi in (150, 200, 300, 600):
            self.image_dpi_combo.addItem(tr("Giảm ảnh xuống tối đa {0} dpi").format(dpi), dpi)
        self.color_combo = QComboBox()
        self.color_combo.addItems([tr("Màu"), tr("Đen trắng")])
        self.copies_spin = QSpinBox()
        self.copies_spin.setRange(1, 99)
        self.collate_check = QCheckBox(tr("Sắp xếp từng bộ"))
        self.collate_check.setChecked(True)
        self.duplex_combo = QComboBox()
        self.duplex_combo.addItems([tr("In một mặt"), tr("In hai mặt (lật cạnh dài)"), tr("In hai mặt (lật cạnh ngắn)")])
        self.advanced_btn = QPushButton(tr("Tuỳ chọn riêng của máy in…"))
        self.advanced_btn.setAutoDefault(False)
        self.advanced_btn.setToolTip(tr("Mở hộp thoại in của hệ thống: khay giấy, chất lượng, loại giấy…"))
        self.advanced_btn.clicked.connect(self._open_system_dialog)
        form.addRow(tr("Ảnh"), self.image_dpi_combo)
        form.addRow(tr("Màu"), self.color_combo)
        form.addRow(tr("Số bản"), self.copies_spin)
        form.addRow("", self.collate_check)
        form.addRow(tr("Hai mặt"), self.duplex_combo)
        form.addRow(self.advanced_btn)
        layout.addWidget(self.printer_box)
        layout.addStretch()

        buttons = QHBoxLayout()
        self.run_btn = QPushButton("In")
        self.run_btn.setAutoDefault(False)  # Enter in a spin box must not start printing
        self.run_btn.clicked.connect(self._run)
        close_btn = QPushButton(tr("Đóng"))
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)
        buttons.addStretch()
        buttons.addWidget(self.run_btn)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(400)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        return scroll

    def _connect_change_signals(self):
        for combo in (
            self.paper_combo, self.orientation_combo, self.scale_combo, self.align_combo, self.nup_combo,
            self.image_dpi_combo, self.color_combo, self.duplex_combo, self.size_fit_combo,
        ):
            combo.currentIndexChanged.connect(self._schedule_preview)
        for spin in (
            self.margin_spin, self.percent_spin, self.dpi_spin, self.from_spin, self.to_spin, self.copies_spin,
            self.width_spin, self.height_spin,
        ):
            spin.valueChanged.connect(self._schedule_preview)
        for check in (self.rtl_check, self.masks_check, self.text_check, self.collate_check):
            check.toggled.connect(self._schedule_preview)
        for radio in (self.current_radio, self.all_radio, self.range_radio):
            radio.toggled.connect(self._schedule_preview)
        self.scale_combo.currentIndexChanged.connect(self._sync_enabled)
        self.paper_combo.currentIndexChanged.connect(self._sync_enabled)
        self.dest_combo.currentIndexChanged.connect(self._on_destination_changed)

    # ── Destination and paper ────────────────────────────────────────────
    def _fill_destinations(self):
        self.dest_combo.blockSignals(True)
        self.dest_combo.addItem(tr("Xuất file PDF vector"), None)
        default = QPrinterInfo.defaultPrinterName()
        for name in QPrinterInfo.availablePrinterNames():
            self.dest_combo.addItem(name, name)
            if name == default:
                self.dest_combo.setCurrentIndex(self.dest_combo.count() - 1)
        self.dest_combo.blockSignals(False)

    def _destination(self):
        """Printer name, or None when the pages go to a PDF file."""
        return self.dest_combo.currentData()

    def _fill_paper(self, printer_name):
        self.paper_combo.blockSignals(True)
        previous = self.paper_combo.currentText()
        self.paper_combo.clear()
        self._paper_sizes = []
        self.paper_combo.addItem(tr("Mặc định của máy in") if printer_name else tr("Theo kích thước ảnh"), None)
        sizes = []
        if printer_name:
            info = QPrinterInfo.printerInfo(printer_name)
            sizes = [(size.name(), size) for size in info.supportedPageSizes()]
        if not sizes:
            sizes = [(name, QPageSize(size_id)) for name, size_id in STANDARD_PAPERS]
        for index, (name, size) in enumerate(sizes):
            self._paper_sizes.append(size)
            self.paper_combo.addItem(name, index)
        found = self.paper_combo.findText(previous)
        if found >= 0:
            self.paper_combo.setCurrentIndex(found)
        elif printer_name is None:
            self.paper_combo.setCurrentIndex(0)
        self.paper_combo.blockSignals(False)

    def _on_destination_changed(self):
        name = self._destination()
        if name is None:
            self._printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        else:
            self._printer.setOutputFormat(QPrinter.OutputFormat.NativeFormat)
            self._printer.setPrinterName(name)
        self._fill_paper(name)
        self.run_btn.setText(tr("Xuất PDF…") if name is None else "In")
        self._sync_enabled()
        self._schedule_preview()

    def _by_image(self):
        return self._destination() is None and self.paper_combo.currentData() is None

    def _sync_enabled(self):
        to_pdf = self._destination() is None
        by_image = self._by_image()
        for widget in (self.color_combo, self.copies_spin, self.collate_check, self.duplex_combo, self.advanced_btn):
            widget.setEnabled(not to_pdf)
        for widget in (
            self.orientation_combo, self.margin_spin, self.scale_combo, self.align_combo, self.nup_combo, self.rtl_check,
        ):
            widget.setEnabled(not by_image)
        mode = self.scale_combo.currentData()
        self.percent_spin.setEnabled(not by_image and mode == "percent")
        sized = not by_image and mode == "size"
        self.width_spin.setEnabled(sized)
        self.height_spin.setEnabled(sized)
        self.size_fit_combo.setEnabled(sized and self.width_spin.value() > 0 and self.height_spin.value() > 0)
        self.dpi_spin.setEnabled(by_image or mode in ("actual", "percent"))
        self.rtl_check.setEnabled(not by_image and self.nup_combo.currentData() > 1)

    # ── Options ──────────────────────────────────────────────────────────
    def _options(self):
        index = self.paper_combo.currentData()
        return OutputOptions(
            show_masks=self.masks_check.isChecked(),
            show_text=self.text_check.isChecked(),
            paper=None if index is None else self._paper_sizes[index],
            orientation=("auto", "portrait", "landscape")[self.orientation_combo.currentIndex()],
            margin_mm=self.margin_spin.value(),
            scale_mode=self.scale_combo.currentData(),
            percent=float(self.percent_spin.value()),
            width_mm=self.width_spin.value(),
            height_mm=self.height_spin.value(),
            size_fit=("fit", "stretch")[self.size_fit_combo.currentIndex()],
            dpi=self.dpi_spin.value(),
            max_image_dpi=int(self.image_dpi_combo.currentData()),
            align=("center", "topleft")[self.align_combo.currentIndex()],
            per_sheet=int(self.nup_combo.currentData()),
            rtl=self.rtl_check.isChecked(),
            copies=self.copies_spin.value(),
            collate=self.collate_check.isChecked(),
            duplex=DUPLEX_NAMES[self.duplex_combo.currentIndex()],
            grayscale=self.color_combo.currentIndex() == 1,
        )

    def selected_pages(self):
        if self.all_radio.isChecked():
            return self._pages
        if self.range_radio.isChecked():
            first, last = sorted((self.from_spin.value(), self.to_spin.value()))
            return self._pages[first - 1:last]
        return self._pages[self._current:self._current + 1]

    @staticmethod
    def _size_spin(tip):
        spin = QDoubleSpinBox()
        spin.setRange(0, 5000)
        spin.setDecimals(1)
        spin.setSingleStep(5)
        spin.setSuffix(" mm")
        spin.setSpecialValueText(tr("Tự động"))
        spin.setKeyboardTracking(False)
        spin.setToolTip(tip)
        return spin

    def _update_size_info(self):
        """Printed size and the DPI it gives, from the first selected page; warns when it does not fit the paper."""
        opts = self._options()
        pages = self.selected_pages()
        self._sync_enabled()
        if opts.scale_mode != "size" or self._by_image() or not pages:
            self.size_info.clear()
            return
        size = page_size(self._app, pages[0][0])
        result = printed_size(size, opts) if size.isValid() else None
        if result is None:
            self.size_info.setStyleSheet("color: #8a8a8a;")
            self.size_info.setText(tr("Nhập chiều rộng và/hoặc chiều cao để tính DPI."))
            return
        (width, height), (dpi_x, dpi_y) = result
        dpi = f"{dpi_x:.0f}" if abs(dpi_x - dpi_y) < 0.5 else f"{dpi_x:.0f} × {dpi_y:.0f}"
        lines = [tr("In ra {0:.1f} × {1:.1f} mm = {2} DPI (ảnh gốc {3} × {4} px).").format(width, height, dpi, size.width(), size.height())]
        warn = False
        if min(dpi_x, dpi_y) < 150:
            lines.append(tr("DPI thấp: ảnh in ra có thể bị vỡ hạt."))
            warn = True
        if self._exceeds_paper(opts, width, height):
            lines.append(tr("Vượt quá vùng in của khổ giấy; phần thừa sẽ bị cắt."))
            warn = True
        if len(pages) > 1:
            lines.append(tr("Tính theo trang đầu trong phạm vi đã chọn."))
        self.size_info.setStyleSheet("color: #e67e22;" if warn else "color: #8a8a8a;")
        self.size_info.setText("\n".join(lines))

    @staticmethod
    def _exceeds_paper(opts, width, height):
        """True when a picture of width x height mm fits no cell of the sheet in any allowed orientation."""
        if opts.paper is None:
            return False
        paper = opts.paper.size(QPageSize.Unit.Millimeter)
        portrait, landscape = (paper.width(), paper.height()), (paper.height(), paper.width())
        sheets = {"portrait": [portrait], "landscape": [landscape]}.get(opts.orientation, [portrait, landscape])
        cols, rows = GRIDS[opts.per_sheet]
        for sheet_w, sheet_h in sheets:
            room_w = (sheet_w - 2 * opts.margin_mm - opts.gap_mm * (cols - 1)) / cols
            room_h = (sheet_h - 2 * opts.margin_mm - opts.gap_mm * (rows - 1)) / rows
            if width <= room_w + 0.5 and height <= room_h + 0.5:
                return False
        return True

    # ── Preview ────────────────────────────────────────────────────────────────────
    def _schedule_preview(self, *_):
        self._update_size_info()
        self._refresh.start()

    def _update_preview(self):
        opts = self._options()
        pages = self.selected_pages()
        limit = PREVIEW_SHEETS * (1 if self._by_image() else opts.per_sheet)
        self.preview_note.setText(
            tr("Xem trước {0} trang đầu trong {1} trang; khi in/xuất sẽ làm đủ.").format(limit, len(pages))
            if len(pages) > limit else ""
        )
        configure_printer(self._printer, opts)
        self.preview.updatePreview()

    def _paint_preview(self, printer):
        opts = self._options()
        pages = self.selected_pages()
        limit = PREVIEW_SHEETS * (1 if self._by_image() else opts.per_sheet)
        run_job(self._app, pages[:limit], printer, opts, by_image=self._by_image())

    def _on_preview_changed(self):
        count = max(1, self.preview.pageCount())
        self.sheet_spin.blockSignals(True)
        self.sheet_spin.setRange(1, count)
        self.sheet_spin.setValue(max(1, min(count, self.preview.currentPage())))
        self.sheet_spin.blockSignals(False)
        self.sheet_label.setText(f"/ {self.preview.pageCount()}")

    def _on_view_mode(self, index):
        (self.preview.setSinglePageViewMode, self.preview.setFacingPagesViewMode, self.preview.setAllPagesViewMode)[index]()

    # ── Printer dialog of the system ─────────────────────────────────────
    def _open_system_dialog(self):
        configure_printer(self._printer, self._options())
        if QPrintDialog(self._printer, self).exec() != QDialog.DialogCode.Accepted:
            return
        self.copies_spin.setValue(self._printer.copyCount())
        self.collate_check.setChecked(self._printer.collateCopies())
        self.color_combo.setCurrentIndex(1 if self._printer.colorMode() == QPrinter.ColorMode.GrayScale else 0)
        duplex = {QPrinter.DuplexMode.DuplexLongSide: 1, QPrinter.DuplexMode.DuplexShortSide: 2}
        self.duplex_combo.setCurrentIndex(duplex.get(self._printer.duplex(), 0))
        index = self.dest_combo.findData(self._printer.printerName())
        if index >= 0:
            self.dest_combo.setCurrentIndex(index)

    # ── Run ──────────────────────────────────────────────────────────────
    def _run(self):
        pages = self.selected_pages()
        if not pages:
            QMessageBox.warning(self, tr("In / Xuất PDF"), tr("Không có trang nào để xử lý."))
            return
        opts = self._options()
        to_pdf = self._destination() is None
        out_path = ""
        if to_pdf:
            out_path, _ = QFileDialog.getSaveFileName(self, tr("Xuất PDF vector"), self._default_pdf_name(), "PDF (*.pdf)")
            if not out_path:
                return
            if not out_path.lower().endswith(".pdf"):
                out_path += ".pdf"
        progress = QProgressDialog(tr("Đang xử lý các trang..."), tr("Dừng"), 0, len(pages), self)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(400)

        def step(done, total):
            progress.setMaximum(max(1, total))
            progress.setValue(done)
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            if to_pdf:
                count = export_pdf(self._app, pages, out_path, opts, step)
                message = tr("Đã xuất {0} trang PDF vector: {1}").format(count, os.path.basename(out_path))
            else:
                count = print_pages(self._app, pages, self._printer, opts, step)
                message = tr("Đã gửi {0} trang tới máy in {1}").format(count, self._destination())
        except Exception as exc:
            QMessageBox.critical(self, tr("In / Xuất PDF"), str(exc))
            return
        finally:
            progress.close()
        self._save_state()
        show_toast = getattr(self._app, "show_toast", None)
        if callable(show_toast):
            show_toast(message, "#2ecc71" if count else "#e67e22")
        self.accept()

    def _default_pdf_name(self):
        sources = getattr(self._app, "_opened_media_source_paths", None)
        path = sources[0] if sources else self._pages[0][0]
        return os.path.splitext(path)[0] + ".pdf"

    # ── Remembered choices ───────────────────────────────────────────────
    def _controls(self):
        return {
            "orientation": (self.orientation_combo.currentIndex, self.orientation_combo.setCurrentIndex),
            "margin": (self.margin_spin.value, self.margin_spin.setValue),
            "scale": (self.scale_combo.currentIndex, self.scale_combo.setCurrentIndex),
            "percent": (self.percent_spin.value, self.percent_spin.setValue),
            "width_mm": (self.width_spin.value, self.width_spin.setValue),
            "height_mm": (self.height_spin.value, self.height_spin.setValue),
            "size_fit": (self.size_fit_combo.currentIndex, self.size_fit_combo.setCurrentIndex),
            "dpi": (self.dpi_spin.value, self.dpi_spin.setValue),
            "align": (self.align_combo.currentIndex, self.align_combo.setCurrentIndex),
            "nup": (self.nup_combo.currentIndex, self.nup_combo.setCurrentIndex),
            "rtl": (self.rtl_check.isChecked, self.rtl_check.setChecked),
            "image_dpi": (self.image_dpi_combo.currentIndex, self.image_dpi_combo.setCurrentIndex),
            "color": (self.color_combo.currentIndex, self.color_combo.setCurrentIndex),
            "duplex": (self.duplex_combo.currentIndex, self.duplex_combo.setCurrentIndex),
            "collate": (self.collate_check.isChecked, self.collate_check.setChecked),
        }

    def _settings(self):
        return getattr(self._app, "settings", None)

    def _save_state(self):
        settings = self._settings()
        if settings is None:
            return
        state = {key: get() for key, (get, _set) in self._controls().items()}
        state["dest"] = self._destination() or ""
        state["paper"] = self.paper_combo.currentText()
        settings.setValue(SETTINGS_KEY, json.dumps(state))

    def _restore_state(self):
        settings = self._settings()
        try:
            state = json.loads(str(settings.value(SETTINGS_KEY, "") or "{}")) if settings is not None else {}
        except (TypeError, ValueError):
            state = {}
        for key, (_get, put) in self._controls().items():
            if key in state:
                put(state[key])
        wanted = state.get("dest") or None
        index = self.dest_combo.findData(wanted) if wanted else 0
        if state and index >= 0:
            self.dest_combo.setCurrentIndex(index)
        self._fill_paper(self._destination())
        found = self.paper_combo.findText(state.get("paper", ""))
        if found >= 0:
            self.paper_combo.setCurrentIndex(found)
