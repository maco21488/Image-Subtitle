"""Right-hand panel: Excel-like 'Format Shape' properties plus the textbox list."""
from .i18n import tr
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QBoxLayout, QButtonGroup, QFrame, QLabel, QScrollArea, QSizePolicy, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from .icons import icon
from .ribbon_widgets import CollapsibleSection, set_tip
from .theme import LINE, panel_qss

EXPANDED_MIN_WIDTH = 300
RAIL_WIDTH = 44
_QWIDGETSIZE_MAX = 16777215


class SidePanel(QWidget):
    collapsedChanged = pyqtSignal(bool)

    PAGE_PROPERTIES = 0
    PAGE_LIST = 1

    def __init__(self, scope_widget, sections, block_list_panel, settings=None):
        super().__init__()
        self._settings = settings
        self._collapsed = False
        self.setObjectName("SidePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(panel_qss())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget()
        header.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._header_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, header)
        self._header_layout.setContentsMargins(6, 4, 6, 4)
        self._header_layout.setSpacing(4)

        self.collapse_btn = QToolButton()
        self.collapse_btn.setAutoRaise(True)
        self.collapse_btn.clicked.connect(self.toggle_collapsed)
        self.properties_btn = self._make_tab_button("properties", tr("Thuộc tính"), tr("Định dạng chi tiết của textbox"))
        self.list_btn = self._make_tab_button("list", tr("Danh sách textbox"), tr("Xem và sửa nội dung từng textbox"))
        self._tabs = QButtonGroup(self)
        self._tabs.addButton(self.properties_btn, self.PAGE_PROPERTIES)
        self._tabs.addButton(self.list_btn, self.PAGE_LIST)
        self._tabs.idClicked.connect(self._on_tab_clicked)
        self.title_label = QLabel()
        self.title_label.setStyleSheet("font-weight: 600; font-size: 13px;")

        self._header_layout.addWidget(self.collapse_btn)
        self._header_layout.addWidget(self.properties_btn)
        self._header_layout.addWidget(self.list_btn)
        self._header_layout.addWidget(self.title_label, 1)
        self._header_layout.addStretch(1)
        outer.addWidget(header, 0, Qt.AlignmentFlag.AlignTop)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {LINE};")
        outer.addWidget(line)
        self._separator = line

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_properties_page(scope_widget, sections))
        self._stack.addWidget(block_list_panel)
        outer.addWidget(self._stack, 1)

        page = 0
        if settings is not None:
            page = int(settings.value("side_panel_page", self.PAGE_PROPERTIES))
        self.show_page(page if page in (self.PAGE_PROPERTIES, self.PAGE_LIST) else self.PAGE_PROPERTIES)
        self.set_collapsed(bool(settings.value("side_panel_collapsed", False, type=bool)) if settings else False)

    def _make_tab_button(self, icon_name, title, desc):
        btn = QToolButton()
        btn.setProperty("role", "panelTab")
        btn.setCheckable(True)
        btn.setIcon(icon(icon_name, 18))
        set_tip(btn, title, desc=desc)
        return btn

    def _build_properties_page(self, scope_widget, sections):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        scope_box = QWidget()
        scope_lay = QVBoxLayout(scope_box)
        scope_lay.setContentsMargins(10, 8, 10, 8)
        scope_lay.setSpacing(4)
        scope_lay.addWidget(QLabel(tr("Áp dụng cho")))
        scope_lay.addWidget(scope_widget)
        lay.addWidget(scope_box)

        self.sections = []
        for index, (title, content) in enumerate(sections):
            section = CollapsibleSection(
                title, content, expanded=index < 3, settings=self._settings, key=title,
            )
            self.sections.append(section)
            lay.addWidget(section)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    # ── Pages ─────────────────────────────────────────────────────
    def show_page(self, page):
        self._stack.setCurrentIndex(page)
        button = self._tabs.button(page)
        if button is not None:
            button.setChecked(True)
        self.title_label.setText(tr("Thuộc tính") if page == self.PAGE_PROPERTIES else tr("Danh sách textbox"))
        if self._settings is not None:
            self._settings.setValue("side_panel_page", page)

    def current_page(self):
        return self._stack.currentIndex()

    def _on_tab_clicked(self, page):
        if self._collapsed:
            self.set_collapsed(False)
        self.show_page(page)

    # ── Collapse to an icon rail ──────────────────────────────────
    def is_collapsed(self):
        return self._collapsed

    def toggle_collapsed(self):
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed):
        self._collapsed = bool(collapsed)
        self._stack.setVisible(not self._collapsed)
        self._separator.setVisible(not self._collapsed)
        self.title_label.setVisible(not self._collapsed)
        self._header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if self._collapsed else QBoxLayout.Direction.LeftToRight
        )
        if self._collapsed:
            self.setMinimumWidth(RAIL_WIDTH)
            self.setMaximumWidth(RAIL_WIDTH)
        else:
            self.setMinimumWidth(EXPANDED_MIN_WIDTH)
            self.setMaximumWidth(_QWIDGETSIZE_MAX)
        self.collapse_btn.setIcon(icon("chevron_left" if self._collapsed else "chevron_right", 18))
        set_tip(
            self.collapse_btn,
            tr("Mở rộng panel") if self._collapsed else tr("Thu gọn panel"),
            desc=tr("Thu gọn để có thêm chỗ cho ảnh"),
        )
        if self._settings is not None:
            self._settings.setValue("side_panel_collapsed", self._collapsed)
        self.collapsedChanged.emit(self._collapsed)
