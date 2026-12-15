from .i18n import tr
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .api_keys import PROVIDERS, mask_key


class ApiKeyManagerDialog(QDialog):
    HEADERS = ["", tr("Tên key"), "Project", "Key", tr("Hôm nay"), tr("Tổng request"), "Token", tr("Lỗi 429"), tr("Dùng lần cuối")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        self.store = parent.api_keys
        self.setWindowTitle(tr("Quản Lý API Keys"))
        self.setModal(True)
        self.resize(900, 520)
        self._keys = []

        layout = QVBoxLayout(self)

        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("Provider:"))
        self.provider_combo = QComboBox()
        self.provider_combo.addItems(list(PROVIDERS.keys()))
        self.provider_combo.currentTextChanged.connect(lambda _: self._reload_keys())
        provider_row.addWidget(self.provider_combo)
        provider_row.addStretch()
        layout.addLayout(provider_row)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        layout.addWidget(self.table, 1)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("Ví dụ: Key chính, Key dự phòng 2"))
        form.addRow(tr("Tên key:"), self.name_edit)
        self.project_edit = QLineEdit()
        self.project_edit.setPlaceholderText(tr("Tên project Google Cloud / AI Studio chứa key này"))
        form.addRow("Project:", self.project_edit)

        key_row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText(tr("Dán API key tại đây"))
        key_row.addWidget(self.key_edit, 1)
        self.show_key_check = QCheckBox(tr("Hiện"))
        self.show_key_check.toggled.connect(
            lambda shown: self.key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.show_key_check)
        form.addRow("API Key:", key_row)

        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 1_000_000)
        self.limit_spin.setSpecialValueText(tr("Chưa rõ"))
        self.limit_spin.setSuffix(tr(" request/ngày"))
        self.limit_spin.setToolTip(tr("Hạn mức theo bảng quota của project; chỉ dùng để hiển thị còn bao nhiêu."))
        form.addRow(tr("Hạn mức:"), self.limit_spin)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        self.btn_save = QPushButton(tr("Lưu / Thêm key"))
        self.btn_set_active = QPushButton(tr("Đặt làm key hiện tại"))
        self.btn_reset = QPushButton(tr("Reset thống kê"))
        self.btn_remove = QPushButton(tr("Xóa key"))
        self.btn_remove.setStyleSheet("color: #e74c3c;")
        for button in (self.btn_save, self.btn_set_active, self.btn_reset, self.btn_remove):
            btn_row.addWidget(button)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        note = QLabel(
            tr("Số liệu là số request ứng dụng này đã gửi bằng từng key (Google không có API xem quota). Quota ngày của Gemini reset lúc 0h giờ Thái Bình Dương (khoảng 14h-15h giờ Việt Nam).")
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #9aa0a6;")
        layout.addWidget(note)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

        close_row = QHBoxLayout()
        close_row.addStretch()
        self.btn_close = QPushButton(tr("Đóng"))
        close_row.addWidget(self.btn_close)
        layout.addLayout(close_row)

        self.btn_save.clicked.connect(self._save_key)
        self.btn_set_active.clicked.connect(self._set_active)
        self.btn_reset.clicked.connect(self._reset_usage)
        self.btn_remove.clicked.connect(self._remove_key)
        self.btn_close.clicked.connect(self.accept)

        self._reload_keys()

    def _provider(self):
        return self.provider_combo.currentText()

    def _set_status(self, text, color="#dcdcdc"):
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {color};")

    def _reload_keys(self, select_key=None):
        provider = self._provider()
        self.store.flush()
        self._keys = self.store.keys(provider)
        active = self.store.active(provider)
        if active and active not in self._keys:
            self._keys.append(active)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._keys))
        for row, key in enumerate(self._keys):
            info = self.store.info(provider, key)
            today = f"{info['today_requests']}/{info['daily_limit']}" if info["daily_limit"] else str(info["today_requests"])
            cells = [
                "●" if key == active else "",
                info["name"] or tr("(chưa đặt tên)"),
                info["project"],
                mask_key(key),
                today,
                str(info["total_requests"]),
                f"{info['total_tokens']:,}",
                str(info["rate_limited"]),
                info["last_used"] or tr("chưa dùng"),
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setForeground(QColor("#2ecc71"))
                    item.setToolTip(tr("Key đang dùng"))
                if column == 4 and info["daily_limit"] and info["today_requests"] >= info["daily_limit"]:
                    item.setForeground(QColor("#e74c3c"))
                if column == 7 and info["last_error"]:
                    item.setToolTip(info["last_error"])
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)

        target = select_key if select_key in self._keys else (active if active in self._keys else None)
        if target is not None:
            self.table.selectRow(self._keys.index(target))
        else:
            self._fill_form(None)
        self._set_status(tr("Đang có {0} key đã lưu").format(len(self._keys)))

    def _on_row_selected(self):
        rows = self.table.selectionModel().selectedRows()
        self._fill_form(self._keys[rows[0].row()] if rows else None)

    def _fill_form(self, key):
        if key is None:
            self.name_edit.clear()
            self.project_edit.clear()
            self.key_edit.clear()
            self.limit_spin.setValue(0)
            return
        info = self.store.info(self._provider(), key)
        self.name_edit.setText(info["name"])
        self.project_edit.setText(info["project"])
        self.key_edit.setText(key)
        self.limit_spin.setValue(info["daily_limit"])

    def _selected_key(self):
        rows = self.table.selectionModel().selectedRows()
        return self._keys[rows[0].row()] if rows else ""

    def _save_key(self):
        provider = self._provider()
        key = self.key_edit.text().strip()
        if not key:
            self._set_status(tr("API key trống"), "#e67e22")
            return
        is_new = key not in self.store.keys(provider)
        self.store.save(
            provider, key,
            name=self.name_edit.text(),
            project=self.project_edit.text(),
            daily_limit=self.limit_spin.value(),
            make_active=is_new or not self.store.active(provider),
        )
        self._reload_keys(select_key=key)
        self._set_status(
            tr("Đã thêm key và đặt làm key hiện tại") if is_new else tr("Đã cập nhật thông tin key"), "#2ecc71"
        )

    def _set_active(self):
        key = self._selected_key() or self.key_edit.text().strip()
        if not key:
            self._set_status(tr("Chưa chọn key"), "#e67e22")
            return
        provider = self._provider()
        if key not in self.store.keys(provider):
            self.store.save(provider, key, self.name_edit.text(), self.project_edit.text(), self.limit_spin.value())
        self.store.set_active(provider, key)
        self._reload_keys(select_key=key)
        self._set_status(tr("Đã đổi key hiện tại"), "#2ecc71")

    def _reset_usage(self):
        key = self._selected_key()
        if not key:
            return
        self.store.reset_usage(self._provider(), key)
        self._reload_keys(select_key=key)
        self._set_status(tr("Đã reset thống kê của key"), "#e67e22")

    def _remove_key(self):
        key = self._selected_key()
        if not key:
            return
        label = self.store.label(self._provider(), key)
        reply = QMessageBox.question(
            self, tr("Xóa key"), tr("Xóa key '{0}' cùng thống kê của nó?").format(label),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.store.remove(self._provider(), key)
        self._reload_keys()
        self._set_status(tr("Đã xóa key"), "#e67e22")
