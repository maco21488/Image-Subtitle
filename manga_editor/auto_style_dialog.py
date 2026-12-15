"""Auto style: pick which saved style goes to which kind of speech bubble, for this page or every page."""

from .i18n import tr
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QGridLayout, QLabel, QRadioButton, QVBoxLayout, QWidget,
)

from . import style_presets
from .auto_style import BUBBLE_HINTS, BUBBLE_LABELS, BUBBLE_TYPES

NO_STYLE = tr("(Không áp dụng)")
SCOPE_PAGE, SCOPE_ALL = "page", "all"
SETTINGS_KEY = "auto_style"


def load_choice(settings):
    """({bubble type: style name}, scope) as last used."""
    saved = settings.value(SETTINGS_KEY, {}, type=dict) or {}
    mapping = {kind: str(saved.get(kind) or "") for kind in BUBBLE_TYPES}
    return mapping, saved.get("scope") if saved.get("scope") in (SCOPE_PAGE, SCOPE_ALL) else SCOPE_PAGE


def save_choice(settings, mapping, scope):
    settings.setValue(SETTINGS_KEY, {**mapping, "scope": scope})


class AutoStyleDialog(QDialog):
    def __init__(self, styles, mapping, scope, count_for_scope, parent=None):
        """`count_for_scope(scope)` gives {bubble type: number of boxes, None: boxes that cannot be classified}."""
        super().__init__(parent)
        self.setWindowTitle("Auto style")
        self.setMinimumWidth(560)
        self._count_for_scope = count_for_scope

        intro = QLabel(tr("Chọn style cho từng loại bóng thoại. Loại để “(Không áp dụng)” sẽ được giữ nguyên."))
        intro.setWordWrap(True)

        self.page_radio = QRadioButton(tr("Trang hiện tại"))
        self.all_radio = QRadioButton(tr("Toàn bộ trang"))
        (self.all_radio if scope == SCOPE_ALL else self.page_radio).setChecked(True)
        scope_row = QWidget()
        scope_layout = QGridLayout(scope_row)
        scope_layout.setContentsMargins(0, 0, 0, 0)
        scope_layout.addWidget(QLabel(tr("Phạm vi:")), 0, 0)
        scope_layout.addWidget(self.page_radio, 0, 1)
        scope_layout.addWidget(self.all_radio, 0, 2)
        scope_layout.setColumnStretch(3, 1)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.combos, self.count_labels = {}, {}
        names = style_presets.ordered_names(styles)
        for row, kind in enumerate(BUBBLE_TYPES):
            title = QLabel(f"<b>{BUBBLE_LABELS[kind]}</b><br><small>{BUBBLE_HINTS[kind]}</small>")
            title.setTextFormat(Qt.TextFormat.RichText)
            combo = QComboBox()
            combo.addItem(NO_STYLE, "")
            for name in names:
                combo.addItem(name, name)
            combo.setCurrentIndex(max(0, combo.findData(mapping.get(kind) or "")))
            combo.setMinimumWidth(190)
            count = QLabel("")
            count.setMinimumWidth(80)
            grid.addWidget(title, row, 0)
            grid.addWidget(combo, row, 1)
            grid.addWidget(count, row, 2)
            self.combos[kind], self.count_labels[kind] = combo, count
            combo.currentIndexChanged.connect(self._refresh_counts)
        grid.setColumnStretch(0, 1)

        self.unknown_label = QLabel("")
        self.unknown_label.setWordWrap(True)
        self.unknown_label.setStyleSheet("color: #9a9a9a;")
        self.summary_label = QLabel("")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(tr("Áp dụng"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(scope_row)
        layout.addLayout(grid)
        layout.addWidget(self.unknown_label)
        layout.addWidget(self.summary_label)
        layout.addWidget(buttons)

        self.page_radio.toggled.connect(self._refresh_counts)
        self._refresh_counts()

    def scope(self):
        return SCOPE_ALL if self.all_radio.isChecked() else SCOPE_PAGE

    def mapping(self):
        return {kind: combo.currentData() or "" for kind, combo in self.combos.items()}

    def _refresh_counts(self, *_):
        counts = self._count_for_scope(self.scope())
        chosen = self.mapping()
        styled = 0
        for kind in BUBBLE_TYPES:
            number = counts.get(kind, 0)
            self.count_labels[kind].setText(f"{number} textbox")
            styled += number if chosen[kind] else 0
        unknown = counts.get(None, 0)
        self.unknown_label.setText(
            tr("{0} textbox không phân loại được (không có mask, hoặc mask hình chữ nhật bị nghiêng) — giữ nguyên.").format(unknown)
            if unknown else ""
        )
        self.summary_label.setText(tr("Sẽ áp style cho {0} textbox.").format(styled))
        self.ok_button.setEnabled(styled > 0)
