"""Review dialog for AI proofreading suggestions before committing them."""

from .i18n import tr
import math
import time

from PyQt6.QtCore import QEventLoop, Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .review_pacing import RequestPacer, run_paced_batches

DEFAULT_RPM = 5


class _PacedReviewMixin:
    """RPM / batch-size controls, Stop button and the paced batch loop shared by both review dialogs."""

    BATCH_SETTING = "review_batch_size"
    DEFAULT_BATCH = 12

    def _init_pacing(self, settings):
        self._pacing_settings = settings
        self._stop_requested = False
        self._pacer = None

    def _build_pacing_row(self, layout):
        settings = self._pacing_settings
        rpm = DEFAULT_RPM
        batch = self.DEFAULT_BATCH
        if settings is not None:
            rpm = self._read_int(settings.value("review_rpm", DEFAULT_RPM), DEFAULT_RPM)
            batch = self._read_int(settings.value(self.BATCH_SETTING, batch), batch)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Giới hạn API:")))
        self.rpm_spin = QSpinBox()
        self.rpm_spin.setRange(0, 1000)
        self.rpm_spin.setSpecialValueText(tr("Không giới hạn"))
        self.rpm_spin.setSuffix(tr(" request/phút"))
        self.rpm_spin.setValue(max(0, rpm))
        self.rpm_spin.setToolTip(tr("Số request/phút tối đa của API key (Gemini free thường là 5-15)."))
        row.addWidget(self.rpm_spin)
        row.addWidget(QLabel(tr("Gộp")))
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 1_000_000)
        self.batch_spin.setSuffix(" box/request")
        self.batch_spin.setValue(max(1, batch))
        self.batch_spin.setToolTip(tr("Gộp nhiều box vào một request để dùng ít request hơn. Không giới hạn số box."))
        row.addWidget(self.batch_spin)
        self.request_estimate_label = QLabel()
        row.addWidget(self.request_estimate_label)
        self.batch_spin.valueChanged.connect(self._update_request_estimate)
        self._update_request_estimate()
        self.auto_apply_check = QCheckBox(tr("Tự động áp dụng khi AI soát xong"))
        self.auto_apply_check.setToolTip(tr("Áp dụng ngay các dòng đang được chọn khi phân tích hoàn tất không lỗi."))
        if settings is not None:
            self.auto_apply_check.setChecked(str(settings.value("review_auto_apply", False)).lower() in ("true", "1"))
        self.auto_apply_check.toggled.connect(self._save_auto_apply)
        row.addWidget(self.auto_apply_check)
        row.addStretch()
        layout.addLayout(row)

    def _save_auto_apply(self, checked):
        if self._pacing_settings is not None:
            self._pacing_settings.setValue("review_auto_apply", bool(checked))

    def _auto_apply(self, run):
        """Accept the dialog right after a clean run when the box is ticked; True if it did."""
        if not self.auto_apply_check.isChecked() or run.error is not None or run.stopped:
            return False
        if not self.values():
            self.status_label.setText(self.status_label.text() + tr(" Không có dòng nào để tự áp dụng."))
            return False
        self.accept()
        return True

    def _boxes_to_send(self):
        """Boxes the next run sends: those without a result yet, or all of them for a fresh run."""
        records = getattr(self, "records", None) or []
        results = getattr(self, "results", None) or {}
        pending = [record for record in records if record["id"] not in results]
        return len(pending) or len(records)

    def _update_request_estimate(self, *_):
        boxes = self._boxes_to_send()
        requests = math.ceil(boxes / max(1, self.batch_spin.value())) if boxes else 0
        self.request_estimate_label.setText(f"→ {boxes} box = {requests} request")

    @staticmethod
    def _read_int(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _disable_default_buttons(self):
        # A spin box passes Enter on to the dialog's default button, which would reset the page range just typed.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _build_stop_button(self):
        self.stop_btn = QPushButton(tr("Dừng"))
        self.stop_btn.setEnabled(False)
        self.stop_btn.setToolTip(tr("Dừng sau request hiện tại và giữ lại kết quả đã có."))
        self.stop_btn.clicked.connect(self._request_stop)
        return self.stop_btn

    def _request_stop(self):
        self._stop_requested = True
        self.stop_btn.setEnabled(False)
        self.status_label.setText(tr("Đang dừng..."))

    def _save_pacing(self):
        if self._pacing_settings is not None:
            self._pacing_settings.setValue("review_rpm", self.rpm_spin.value())
            self._pacing_settings.setValue(self.BATCH_SETTING, self.batch_spin.value())

    def _pace_wait(self, seconds, template):
        deadline = time.monotonic() + seconds
        while not self._stop_requested:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.status_label.setText(template.format(s=math.ceil(remaining)))
            loop = QEventLoop(self)
            QTimer.singleShot(min(250, int(remaining * 1000) + 1), loop.quit)
            loop.exec()

    def _begin_run(self):
        self._stop_requested = False
        self._save_pacing()
        self.analyze_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.rpm_spin.setEnabled(False)
        self.batch_spin.setEnabled(False)
        self.setCursor(Qt.CursorShape.WaitCursor)

    def _end_run(self):
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.analyze_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.rpm_spin.setEnabled(True)
        self.batch_spin.setEnabled(True)
        self._update_request_estimate()

    def _run_review(self, records, run_batch):
        # One pacer per dialog so the gap also holds between separate "Phân tích" clicks.
        if self._pacer is None or self._pacer.rpm != self.rpm_spin.value():
            self._pacer = RequestPacer(self.rpm_spin.value())
        return run_paced_batches(
            records,
            self.batch_spin.value(),
            run_batch,
            self._pacer,
            self._pace_wait,
            self.status_label.setText,
            lambda: self._stop_requested,
        )


class ProofreadingDialog(_PacedReviewMixin, QDialog):
    BATCH_SETTING = "review_batch_proofread"
    DEFAULT_BATCH = 12
    HEADERS = [tr("Dùng"), "#", tr("Gốc OCR"), tr("Dịch 1"), tr("Dịch 2"), tr("AI sửa Gốc"), tr("AI đề xuất bản dịch"), tr("Ghi chú")]

    def __init__(
        self,
        records,
        analyze_batch,
        source_language,
        target_language,
        parent=None,
        provider_options=None,
        models_for_provider=None,
        initial_provider="Gemini",
        initial_model="",
        page_count=1,
        initial_page=1,
        settings=None,
    ):
        super().__init__(parent)
        self._init_pacing(settings)
        self.setWindowTitle(tr("AI Proofreading - Soát OCR & Bản Dịch"))
        self.resize(1250, 680)
        self.all_records = list(records)
        self.records = []
        self.page_count = max(1, int(page_count))
        self.analyze_batch = analyze_batch
        self.source_language = source_language
        self.target_language = target_language
        self.results = {}
        self.models_for_provider = models_for_provider or (lambda _provider: [])

        has_translation_1 = any(record.get("translation_1", "").strip() for record in self.all_records)
        has_translation_2 = any(record.get("translation_2", "").strip() for record in self.all_records)
        available_labels = []
        if has_translation_1:
            available_labels.append(tr("Dịch 1"))
        if has_translation_2:
            available_labels.append(tr("Dịch 2"))
        available_text = " và ".join(available_labels) if available_labels else tr("chưa có bản dịch")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("Đối chiếu OCR gốc với {0} ({1} → {2}). Chỉ những dòng được chọn mới được áp dụng.").format(available_text, source_language, target_language)
        ))

        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("AI:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(provider_options or ["Gemini"])
        self.provider_combo.setCurrentText(initial_provider)
        provider_row.addWidget(self.provider_combo)
        provider_row.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        provider_row.addWidget(self.model_combo)
        provider_row.addStretch()
        layout.addLayout(provider_row)
        self._build_pacing_row(layout)
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)
        self._on_provider_changed(self.provider_combo.currentText(), initial_model)

        initial_page = min(self.page_count, max(1, int(initial_page)))
        self.from_spin = QSpinBox()
        self.to_spin = QSpinBox()
        self.range_label = QLabel()
        if self.page_count > 1:
            range_row = QHBoxLayout()
            range_row.addWidget(QLabel(tr("Soát từ trang")))
            for spin in (self.from_spin, self.to_spin):
                spin.setRange(1, self.page_count)
                spin.setValue(initial_page)
                # Commit typed numbers on Enter/focus-out so "20" isn't read as "2" first.
                spin.setKeyboardTracking(False)
            range_row.addWidget(self.from_spin)
            range_row.addWidget(QLabel(tr("đến trang")))
            range_row.addWidget(self.to_spin)
            range_row.addWidget(QLabel(tr("(tổng {0} trang)").format(self.page_count)))
            current_btn = QPushButton(tr("Trang đang xem"))
            current_btn.clicked.connect(lambda: self._set_range(initial_page, initial_page))
            all_btn = QPushButton(tr("Tất cả trang"))
            all_btn.clicked.connect(lambda: self._set_range(1, self.page_count))
            range_row.addWidget(current_btn)
            range_row.addWidget(all_btn)
            range_row.addWidget(self.range_label)
            range_row.addStretch()
            layout.addLayout(range_row)

        options = QHBoxLayout()
        self.fix_original_check = QCheckBox(tr("Áp dụng sửa OCR vào text Gốc"))
        self.fix_original_check.setChecked(True)
        options.addWidget(self.fix_original_check)
        options.addWidget(QLabel(tr("Ghi bản dịch tốt nhất vào:")))
        self.target_slot_combo = QComboBox()
        self.target_slot_combo.addItems([tr("Dịch 1"), tr("Dịch 2")])
        if has_translation_2 and not has_translation_1:
            self.target_slot_combo.setCurrentIndex(1)
        options.addWidget(self.target_slot_combo)
        options.addStretch()
        layout.addLayout(options)

        action_row = QHBoxLayout()
        self.analyze_btn = QPushButton(tr("Phân tích bằng AI"))
        self.analyze_btn.clicked.connect(self._analyze)
        action_row.addWidget(self._build_stop_button())
        action_row.addWidget(self.analyze_btn)
        self.status_label = QLabel(tr("Chưa phân tích"))
        action_row.addWidget(self.status_label)
        action_row.addStretch()
        layout.addLayout(action_row)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((48, 56, 190, 190, 190, 210, 250)):
            self.table.setColumnWidth(col, width)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        self.apply_btn = QPushButton(tr("Áp dụng các dòng đã chọn"))
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton(tr("Hủy"))
        cancel_btn.clicked.connect(self.reject)
        buttons.addStretch()
        buttons.addWidget(self.apply_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)
        self._apply_range()
        if self.page_count > 1:
            self.from_spin.valueChanged.connect(lambda _: self._on_range_changed(self.from_spin))
            self.to_spin.valueChanged.connect(lambda _: self._on_range_changed(self.to_spin))
        self._disable_default_buttons()

    def _set_range(self, first, last):
        for spin, value in ((self.from_spin, first), (self.to_spin, last)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        self._apply_range()

    def _on_range_changed(self, changed):
        # Keep from <= to by dragging the other end along.
        other = self.to_spin if changed is self.from_spin else self.from_spin
        if self.from_spin.value() > self.to_spin.value():
            other.blockSignals(True)
            other.setValue(changed.value())
            other.blockSignals(False)
        self._apply_range()

    def _apply_range(self):
        if self.page_count > 1:
            first, last = self.from_spin.value(), self.to_spin.value()
            self.records = [r for r in self.all_records if first <= r.get("page_number", 1) <= last]
        else:
            self.records = list(self.all_records)
        self.results = {}
        self.apply_btn.setEnabled(False)
        self.analyze_btn.setEnabled(bool(self.records))
        self.status_label.setText(tr("Chưa phân tích") if self.records else tr("Khoảng trang này chưa có text box"))
        self.range_label.setText(f"→ {len(self.records)} box")
        self._populate_source_rows()
        self._update_request_estimate()

    def _on_provider_changed(self, provider, preferred_model=""):
        models = list(self.models_for_provider(str(provider)) or [])
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if preferred_model:
            if self.model_combo.findText(preferred_model) < 0:
                self.model_combo.addItem(preferred_model)
            self.model_combo.setCurrentText(preferred_model)
        self.model_combo.blockSignals(False)

    def _populate_source_rows(self):
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            check = QTableWidgetItem()
            check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, check)
            label = f"{record['page_number']}.{record.get('block_number', row + 1)}" if self.page_count > 1 else str(row + 1)
            self._set_item(row, 1, label, editable=False)
            self._set_item(row, 2, record.get("original", ""), editable=False)
            self._set_item(row, 3, record.get("translation_1", ""), editable=False)
            self._set_item(row, 4, record.get("translation_2", ""), editable=False)
            self._set_item(row, 5, "", editable=True)
            self._set_item(row, 6, "", editable=True)
            self._set_item(row, 7, "", editable=True)
            self.table.setRowHeight(row, 58)

    def _set_item(self, row, column, text, editable=False):
        item = QTableWidgetItem(str(text or ""))
        if not editable:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, column, item)

    def _analyze(self):
        self._begin_run()
        self.status_label.setText(tr("Đang gửi batch tới AI..."))
        try:
            provider = self.provider_combo.currentText().strip()
            model = self.model_combo.currentText().strip()
            # After a stop/error only the boxes without a result are sent again.
            pending = [r for r in self.records if r["id"] not in self.results] or list(self.records)
            if len(pending) == len(self.records):
                self.results = {}
            run = self._run_review(
                pending,
                lambda batch: self.analyze_batch(
                    batch, self.source_language, self.target_language, provider, model
                ),
            )
            self.results.update(run.results)
            for row, record in enumerate(self.records):
                result = run.results.get(record["id"])
                if result is None:
                    if record["id"] not in self.results:
                        self.table.item(row, 0).setCheckState(Qt.CheckState.Unchecked)
                    continue
                self.table.item(row, 0).setCheckState(Qt.CheckState.Checked)
                self._set_item(row, 5, result["corrected_original"], editable=True)
                self._set_item(row, 6, result["best_translation"], editable=True)
                self._set_item(row, 7, result["note"], editable=True)
            self.apply_btn.setEnabled(bool(self.results))
            kept = tr("đã giữ {0}/{1} box").format(len(self.results), len(self.records))
            if run.error is not None:
                self.status_label.setText(tr("Phân tích dừng do lỗi, {0}").format(kept))
                QMessageBox.critical(
                    self, "AI Proofreading", tr("{0}\n\nKết quả đã có ({1}) vẫn được giữ lại.").format(run.error, kept)
                )
            elif run.stopped:
                self.status_label.setText(tr("Đã dừng, {0}. Có thể chạy lại để soát phần còn lại.").format(kept))
            else:
                self.status_label.setText(
                    tr("AI đã soát {0} box. Kiểm tra và chỉnh đề xuất trước khi áp dụng.").format(len(self.records))
                )
            self._auto_apply(run)
        except Exception as exc:
            self.status_label.setText(tr("Phân tích thất bại"))
            QMessageBox.critical(self, "AI Proofreading", str(exc))
        finally:
            self._end_run()

    def values(self):
        changes = []
        target_translation_index = self.target_slot_combo.currentIndex()
        for row, record in enumerate(self.records):
            if self.table.item(row, 0).checkState() != Qt.CheckState.Checked:
                continue
            changes.append({
                "block": record["block"],
                "page_path": record["page_path"],
                "fix_original": self.fix_original_check.isChecked(),
                "corrected_original": self.table.item(row, 5).text(),
                "target_translation_index": target_translation_index,
                "best_translation": self.table.item(row, 6).text(),
            })
        return changes

    def accept(self):
        if not self.results:
            QMessageBox.information(self, "AI Proofreading", tr("Hãy chạy phân tích trước khi áp dụng."))
            return
        if not self.values():
            QMessageBox.information(self, "AI Proofreading", tr("Chọn ít nhất một dòng để áp dụng."))
            return
        super().accept()


class TranslationSpellcheckDialog(_PacedReviewMixin, QDialog):
    BATCH_SETTING = "review_batch_spellcheck"
    DEFAULT_BATCH = 20
    HEADERS = [tr("Dùng"), "Trang", "#", tr("Trước"), "Sau", tr("Tin cậy"), tr("Ghi chú")]

    def __init__(
        self,
        records,
        analyze_batch,
        slot_label,
        target_language,
        parent=None,
        provider_options=None,
        models_for_provider=None,
        initial_provider="Gemini",
        initial_model="",
        settings=None,
    ):
        super().__init__(parent)
        self._init_pacing(settings)
        self.setWindowTitle(tr("AI sửa chính tả - {0}").format(slot_label))
        self.resize(1180, 680)
        self.records = records
        self.analyze_batch = analyze_batch
        self.slot_label = slot_label
        self.target_language = target_language
        self.results = {}
        self.models_for_provider = models_for_provider or (lambda _provider: [])

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            tr("Kiểm tra toàn bộ {0} ({1}). Chỉ các dòng được chọn mới được áp dụng.").format(slot_label, target_language)
        ))

        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("AI:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(provider_options or ["Gemini"])
        self.provider_combo.setCurrentText(initial_provider)
        provider_row.addWidget(self.provider_combo)
        provider_row.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        provider_row.addWidget(self.model_combo)
        provider_row.addStretch()
        layout.addLayout(provider_row)
        self.provider_combo.currentTextChanged.connect(self._on_provider_changed)
        self._on_provider_changed(self.provider_combo.currentText(), initial_model)
        self._build_pacing_row(layout)

        action_row = QHBoxLayout()
        self.analyze_btn = QPushButton(tr("Phân tích bằng AI"))
        self.analyze_btn.clicked.connect(self._analyze)
        action_row.addWidget(self.analyze_btn)
        action_row.addWidget(self._build_stop_button())
        self.status_label = QLabel(tr("Chưa phân tích"))
        action_row.addWidget(self.status_label)
        action_row.addStretch()
        layout.addLayout(action_row)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate((48, 130, 42, 280, 280, 80, 220)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        self.apply_btn = QPushButton(tr("Áp dụng các dòng đã chọn"))
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton(tr("Hủy"))
        cancel_btn.clicked.connect(self.reject)
        buttons.addStretch()
        buttons.addWidget(self.apply_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)
        self._populate_source_rows()
        self._disable_default_buttons()

    def _on_provider_changed(self, provider, preferred_model=""):
        models = list(self.models_for_provider(str(provider)) or [])
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItems(models)
        if preferred_model:
            if self.model_combo.findText(preferred_model) < 0:
                self.model_combo.addItem(preferred_model)
            self.model_combo.setCurrentText(preferred_model)
        self.model_combo.blockSignals(False)

    def _set_item(self, row, column, text, editable=False):
        item = QTableWidgetItem(str(text or ""))
        if not editable:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, column, item)

    def _populate_source_rows(self):
        self.table.setRowCount(len(self.records))
        for row, record in enumerate(self.records):
            check = QTableWidgetItem()
            check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, check)
            self._set_item(row, 1, record.get("page_label", ""))
            self._set_item(row, 2, record.get("block_number", row + 1))
            self._set_item(row, 3, record.get("before", ""))
            self._set_item(row, 4, "", editable=True)
            self._set_item(row, 5, "")
            self._set_item(row, 6, "")
            self.table.setRowHeight(row, 58)
        self._update_request_estimate()

    def _analyze(self):
        self._begin_run()
        self.status_label.setText(tr("Đang kiểm tra chính tả..."))
        try:
            provider = self.provider_combo.currentText().strip()
            model = self.model_combo.currentText().strip()
            # After a stop/error only the rows without a result are sent again.
            pending = [r for r in self.records if r["id"] not in self.results] or list(self.records)
            if len(pending) == len(self.records):
                self.results = {}
            run = self._run_review(
                pending,
                lambda batch: self.analyze_batch(batch, self.target_language, provider, model),
            )
            self.results.update(run.results)

            for row, record in enumerate(self.records):
                result = run.results.get(record["id"])
                if result is None:
                    continue
                corrected = result["corrected"] or record["before"]
                changed = corrected.strip() != record["before"].strip()
                self.table.item(row, 0).setCheckState(
                    Qt.CheckState.Checked if changed else Qt.CheckState.Unchecked
                )
                self._set_item(row, 4, corrected, editable=True)
                self._set_item(row, 5, f'{result["confidence"] * 100:.0f}%')
                self._set_item(row, 6, result["note"])
            changed_count = sum(
                1 for record in self.records
                if record["id"] in self.results
                and (self.results[record["id"]]["corrected"] or record["before"]).strip() != record["before"].strip()
            )
            self.apply_btn.setEnabled(changed_count > 0)
            kept = tr("đã giữ {0}/{1} dòng").format(len(self.results), len(self.records))
            if run.error is not None:
                self.status_label.setText(tr("Kiểm tra dừng do lỗi, {0}").format(kept))
                QMessageBox.critical(
                    self, tr("AI sửa chính tả"), tr("{0}\n\nKết quả đã có ({1}) vẫn được giữ lại.").format(run.error, kept)
                )
            elif run.stopped:
                self.status_label.setText(tr("Đã dừng, {0}. Có thể chạy lại để kiểm tra phần còn lại.").format(kept))
            else:
                self.status_label.setText(
                    tr("Đã kiểm tra {0} dòng, đề xuất sửa {1} dòng.").format(len(self.records), changed_count)
                )
            self._auto_apply(run)
        except Exception as exc:
            self.status_label.setText(tr("Kiểm tra thất bại"))
            QMessageBox.critical(self, tr("AI sửa chính tả"), str(exc))
        finally:
            self._end_run()

    def values(self):
        changes = []
        for row, record in enumerate(self.records):
            if self.table.item(row, 0).checkState() != Qt.CheckState.Checked:
                continue
            corrected = self.table.item(row, 4).text().strip()
            if not corrected or corrected == record["before"].strip():
                continue
            changes.append({
                "block": record["block"],
                "page_path": record["page_path"],
                "translation_index": record["translation_index"],
                "before": record["before"],
                "corrected": corrected,
                "confidence": self.results[record["id"]]["confidence"],
            })
        return changes

    def accept(self):
        if not self.results:
            QMessageBox.information(self, tr("AI sửa chính tả"), tr("Hãy chạy phân tích trước khi áp dụng."))
            return
        if not self.values():
            QMessageBox.information(self, tr("AI sửa chính tả"), tr("Không có thay đổi nào được chọn."))
            return
        super().accept()