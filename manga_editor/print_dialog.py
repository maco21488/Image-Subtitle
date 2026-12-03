"""Print / PDF dialog: every layout and printer option on the right, a live preview of the sheets on the left."""

import json
import os

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QPageSize
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo, QPrintPreviewWidget
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QProgressDialog, QPushButton, QRadioButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .print_export import OutputOptions, configure_printer, export_pdf, print_pages, run_job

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
        self.setWindowTitle("In / Xuất PDF vector")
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
            ("−", "Thu nhỏ", self.preview.zoomOut), ("+", "Phóng to", self.preview.zoomIn),
            ("Vừa trang", "Xem cả tờ giấy", self.preview.fitInView), ("Vừa ngang", "Vừa chiều ngang", self.preview.fitToWidth),
        ):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, slot=slot: slot())
            bar.addWidget(button)
        self.view_combo = QComboBox()
        self.view_combo.addItems(["Một tờ", "Hai tờ", "Tất cả các tờ"])
        self.view_combo.currentIndexChanged.connect(self._on_view_mode)
        bar.addWidget(self.view_combo)
        bar.addStretch()
        self.sheet_spin = QSpinBox()
        self.sheet_spin.setRange(1, 1)
        self.sheet_spin.setKeyboardTracking(False)
        self.sheet_spin.valueChanged.connect(self.preview.setCurrentPage)
        self.sheet_label = QLabel("/ 0")
        bar.addWidget(QLabel("Tờ"))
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
        box = QGroupBox("Đích")
        form = QFormLayout(box)
        self.dest_combo = QComboBox()
        form.addRow(self.dest_combo)
        layout.addWidget(box)

        # Paper
        box = QGroupBox("Giấy")
        form = QFormLayout(box)
        self.paper_combo = QComboBox()
        self.orientation_combo = QComboBox()
        self.orientation_combo.addItems(["Tự động theo trang", "Dọc", "Ngang"])
        self.margin_spin = QDoubleSpinBox()
        self.margin_spin.setRange(0, 50)
        self.margin_spin.setValue(5)
        self.margin_spin.setSuffix(" mm")
        form.addRow("Khổ giấy", self.paper_combo)
        form.addRow("Hướng giấy", self.orientation_combo)
        form.addRow("Lề", self.margin_spin)
        layout.addWidget(box)

        # Layout
        box = QGroupBox("Bố cục")
        form = QFormLayout(box)
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("Vừa trang", "fit")
        self.scale_combo.addItem("Lấp đầy trang (cắt phần thừa)", "fill")
        self.scale_combo.addItem("Kích thước thật (theo DPI)", "actual")
        self.scale_combo.addItem("Tỉ lệ tuỳ chỉnh (% kích thước thật)", "percent")
        self.percent_spin = QSpinBox()
        self.percent_spin.setRange(10, 400)
        self.percent_spin.setValue(100)
        self.percent_spin.setSuffix(" %")
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(50, 1200)
        self.dpi_spin.setValue(150)
        self.dpi_spin.setSingleStep(25)
        self.dpi_spin.setSuffix(" dpi")
        self.dpi_spin.setToolTip(
            "Độ phân giải của ảnh trên giấy: quyết định kích thước thật khi in, và kích thước trang PDF khi để "
            "'Theo kích thước ảnh'."
        )
        self.align_combo = QComboBox()
        self.align_combo.addItems(["Giữa", "Góc trên trái"])
        self.nup_combo = QComboBox()
        for count in (1, 2, 4):
            self.nup_combo.addItem(f"{count} trang / tờ" if count > 1 else "1 trang / tờ", count)
        self.rtl_check = QCheckBox("Đọc từ phải sang trái")
        self.rtl_check.setChecked(bool(getattr(self._app, "read_right_to_left", False)))
        form.addRow("Tỉ lệ", self.scale_combo)
        form.addRow("", self.percent_spin)
        form.addRow("DPI ảnh", self.dpi_spin)
        form.addRow("Căn", self.align_combo)
        form.addRow("Số trang trên tờ", self.nup_combo)
        form.addRow("", self.rtl_check)
        layout.addWidget(box)

        # Pages
        box = QGroupBox("Trang")
        column = QVBoxLayout(box)
        self.current_radio = QRadioButton(f"Trang đang xem ({self._current + 1})")
        self.all_radio = QRadioButton(f"Tất cả {len(self._pages)} trang")
        self.range_radio = QRadioButton("Từ trang")
        self.current_radio.setChecked(True)
        self.from_spin, self.to_spin = QSpinBox(), QSpinBox()
        for spin, value in ((self.from_spin, 1), (self.to_spin, max(1, len(self._pages)))):
            spin.setRange(1, max(1, len(self._pages)))
            spin.setValue(value)
            spin.setKeyboardTracking(False)
        range_row = QHBoxLayout()
        range_row.addWidget(self.range_radio)
        range_row.addWidget(self.from_spin)
        range_row.addWidget(QLabel("đến"))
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
        self.printer_box = QGroupBox("Chất lượng và máy in")
        form = QFormLayout(self.printer_box)
        self.image_dpi_combo = QComboBox()
        self.image_dpi_combo.addItem("Giữ nguyên độ phân giải ảnh", 0)
        for dpi in (150, 200, 300, 600):
            self.image_dpi_combo.addItem(f"Giảm ảnh xuống tối đa {dpi} dpi", dpi)
        self.color_combo = QComboBox()
        self.color_combo.addItems(["Màu", "Đen trắng"])
        self.copies_spin = QSpinBox()
        self.copies_spin.setRange(1, 99)
        self.collate_check = QCheckBox("Sắp xếp từng bộ")
        self.collate_check.setChecked(True)
        self.duplex_combo = QComboBox()
        self.duplex_combo.addItems(["In một mặt", "In hai mặt (lật cạnh dài)", "In hai mặt (lật cạnh ngắn)"])
        self.advanced_btn = QPushButton("Tuỳ chọn riêng của máy in…")
        self.advanced_btn.setAutoDefault(False)
        self.advanced_btn.setToolTip("Mở hộp thoại in của hệ thống: khay giấy, chất lượng, loại giấy…")
        self.advanced_btn.clicked.connect(self._open_system_dialog)
        form.addRow("Ảnh", self.image_dpi_combo)
        form.addRow("Màu", self.color_combo)
        form.addRow("Số bản", self.copies_spin)
        form.addRow("", self.collate_check)
        form.addRow("Hai mặt", self.duplex_combo)
        form.addRow(self.advanced_btn)
        layout.addWidget(self.printer_box)
        layout.addStretch()

        buttons = QHBoxLayout()
        self.run_btn = QPushButton("In")
        self.run_btn.setAutoDefault(False)  # Enter in a spin box must not start printing
        self.run_btn.clicked.connect(self._run)
        close_btn = QPushButton("Đóng")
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
            self.image_dpi_combo, self.color_combo, self.duplex_combo,
        ):
            combo.currentIndexChanged.connect(self._schedule_preview)
        for spin in (self.margin_spin, self.percent_spin, self.dpi_spin, self.from_spin, self.to_spin, self.copies_spin):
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
        self.dest_combo.addItem("Xuất file PDF vector", None)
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
        self.paper_combo.addItem("Mặc định của máy in" if printer_name else "Theo kích thước ảnh", None)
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
        self.run_btn.setText("Xuất PDF…" if name is None else "In")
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

    # ── Preview ──────────────────────────────────────────────────────────
    def _schedule_preview(self, *_):
        self._refresh.start()

    def _update_preview(self):
        opts = self._options()
        pages = self.selected_pages()
        limit = PREVIEW_SHEETS * (1 if self._by_image() else opts.per_sheet)
        self.preview_note.setText(
            f"Xem trước {limit} trang đầu trong {len(pages)} trang; khi in/xuất sẽ làm đủ."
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
            QMessageBox.warning(self, "In / Xuất PDF", "Không có trang nào để xử lý.")
            return
        opts = self._options()
        to_pdf = self._destination() is None
        out_path = ""
        if to_pdf:
            out_path, _ = QFileDialog.getSaveFileName(self, "Xuất PDF vector", self._default_pdf_name(), "PDF (*.pdf)")
            if not out_path:
                return
            if not out_path.lower().endswith(".pdf"):
                out_path += ".pdf"
        progress = QProgressDialog("Đang xử lý các trang...", "Dừng", 0, len(pages), self)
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
                message = f"Đã xuất {count} trang PDF vector: {os.path.basename(out_path)}"
            else:
                count = print_pages(self._app, pages, self._printer, opts, step)
                message = f"Đã gửi {count} trang tới máy in {self._destination()}"
        except Exception as exc:
            QMessageBox.critical(self, "In / Xuất PDF", str(exc))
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
