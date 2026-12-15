"""Right-hand edit pane for the reader, laid out like the editor's properties panel, with live preview."""
from .i18n import tr
from PyQt6.QtCore import QSettings, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPixmap, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument
from PyQt6.QtWidgets import (
    QButtonGroup, QColorDialog, QComboBox, QFontComboBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
    QPushButton, QScrollArea, QTextEdit, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from .icons import align_icon
from .models import TRANSPARENT_MASK_COLOR, normalize_mask_fill_color
from .ribbon_widgets import CollapsibleSection, SliderSpin, hbox, set_tip, tool_button
from .theme import LINE, panel_qss

PALETTE = (
    "#000000", "#434343", "#666666", "#999999", "#B7B7B7", "#CCCCCC", "#D9D9D9", "#EFEFEF", "#F3F3F3", "#FFFFFF",
    "#980000", "#FF0000", "#FF9900", "#FFFF00", "#00FF00", "#00FFFF", "#4A86E8", "#0000FF", "#9900FF", "#FF00FF",
    "#E6B8AF", "#F4CCCC", "#FCE5CD", "#FFF2CC", "#D9EAD3", "#D0E0E3", "#C9DAF8", "#CFE2F3", "#D9D2E9", "#EAD1DC",
)
H_ALIGNS = (("left", tr("Căn trái")), ("center", tr("Căn giữa")), ("right", tr("Căn phải")), ("justify", tr("Căn đều")))
V_ALIGNS = (("top", tr("Căn trên")), ("center", tr("Căn giữa theo chiều dọc")), ("bottom", tr("Căn dưới")))
SHAPES = ("rectangle", "rounded_rectangle", "ellipse")
WARPS = ("none", "arc", "flag", "bulge", "twist", "wave")
SLOT_NAMES = (tr("Gốc"), tr("Dịch 1"), tr("Dịch 2"))
_QT_ALIGN = {
    "left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignCenter,
    "right": Qt.AlignmentFlag.AlignRight, "justify": Qt.AlignmentFlag.AlignJustify,
}
# (style preset key, block attribute, converter) for presets saved by the editor
_PRESET_FIELDS = (
    ("font_family", "font_family", str), ("h_align", "h_align", str), ("v_align", "v_align", str),
    ("font_bold", "font_bold", bool), ("font_italic", "font_italic", bool), ("font_underline", "font_underline", bool),
    ("warp_type", "warp_type", str), ("warp_amount", "warp_amount", int), ("text_color", "text_color", QColor),
    ("background_color", "background_color", QColor), ("background_opacity", "background_opacity", float),
    ("text_render_mode", "text_render_mode", int), ("shape", "shape", str), ("corner_radius", "corner_radius", int),
    ("has_outline", "has_outline", bool), ("outline_color", "outline_color", QColor),
    ("outline_thickness", "outline_thickness", int), ("has_glow", "has_glow", bool),
    ("glow_color", "glow_color", QColor), ("glow_thickness", "glow_thickness", int),
)


def restyle_html(html, family, size, bold, italic, underline, h_align):
    """Rewrite the font and alignment of a whole rich-text document."""
    doc = QTextDocument()
    doc.setHtml(html)
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    char_format = QTextCharFormat()
    char_format.setFontFamilies([family])
    char_format.setFontPointSize(float(size))
    char_format.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    char_format.setFontItalic(bool(italic))
    char_format.setFontUnderline(bool(underline))
    cursor.mergeCharFormat(char_format)
    block_format = QTextBlockFormat()
    block_format.setAlignment(_QT_ALIGN.get(h_align, Qt.AlignmentFlag.AlignCenter))
    cursor.mergeBlockFormat(block_format)
    return doc.toHtml()


class ColorButton(QPushButton):
    """Swatch button; click opens a palette. Emits the chosen color as '#rrggbb' (or 'transparent')."""

    colorPicked = pyqtSignal(str)

    def __init__(self, title, allow_transparent=False):
        super().__init__()
        self._title = title
        self._allow_transparent = allow_transparent
        self._value = "#ffffff"
        self.setFixedSize(34, 22)
        set_tip(self, title)
        self.clicked.connect(self._open_palette)

    def set_color(self, value):
        value = value.name() if isinstance(value, QColor) else str(value)
        self._value = value
        if value == TRANSPARENT_MASK_COLOR:
            self.setIcon(QIcon())
            self.setText("∅")
            self.setStyleSheet("QPushButton { border: 1px dashed #888; border-radius: 2px; }")
            set_tip(self, self._title, desc=tr("Trong suốt"))
            return
        swatch = QPixmap(16, 16)
        swatch.fill(QColor(value))
        self.setText("")
        self.setIcon(QIcon(swatch))
        self.setStyleSheet(
            f"QPushButton {{ background-color: {value}; border: 1px solid #666; border-radius: 2px; }}"
        )
        set_tip(self, self._title, desc=value.upper())

    def _open_palette(self):
        menu = QMenu(self)
        body = QWidget(menu)
        root = QVBoxLayout(body)
        root.setContentsMargins(8, 8, 8, 8)
        grid = QGridLayout()
        grid.setSpacing(3)
        for index, hex_color in enumerate(PALETTE):
            swatch = QPushButton()
            swatch.setFixedSize(20, 20)
            swatch.setToolTip(hex_color)
            swatch.setStyleSheet(f"QPushButton {{ background-color: {hex_color}; border: 1px solid #888; }}")
            swatch.clicked.connect(lambda _=False, c=hex_color: self._pick(menu, c))
            grid.addWidget(swatch, index // 10, index % 10)
        root.addLayout(grid)
        more = QPushButton(tr("Thêm màu…"))
        more.clicked.connect(lambda: self._pick_custom(menu))
        root.addWidget(more)
        if self._allow_transparent:
            clear = QPushButton(tr("Trong suốt"))
            clear.clicked.connect(lambda: self._pick(menu, TRANSPARENT_MASK_COLOR))
            root.addWidget(clear)
        action = QWidgetAction(menu)
        action.setDefaultWidget(body)
        menu.addAction(action)
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _pick(self, menu, value):
        menu.close()
        self.set_color(value)
        self.colorPicked.emit(value)

    def _pick_custom(self, menu):
        menu.close()
        start = QColor(0, 0, 0, 0) if self._value == TRANSPARENT_MASK_COLOR else QColor(self._value)
        if self._allow_transparent:
            color = QColorDialog.getColor(
                start, self, self._title, QColorDialog.ColorDialogOption.ShowAlphaChannel,
            )
        else:
            color = QColorDialog.getColor(start, self, self._title)
        if not color.isValid():
            return
        value = TRANSPARENT_MASK_COLOR if (self._allow_transparent and color.alpha() == 0) else color.name()
        self.set_color(value)
        self.colorPicked.emit(value)


def _toggle(glyph, title, *, bold=False, italic=False, underline=False):
    btn = QToolButton()
    btn.setAutoRaise(True)
    btn.setCheckable(True)
    btn.setText(glyph)
    btn.setFixedSize(26, 26)
    font = btn.font()
    font.setBold(bold)
    font.setItalic(italic)
    font.setUnderline(underline)
    btn.setFont(font)
    set_tip(btn, title)
    return btn


def _align_button(kind, icon_kind, title):
    btn = QToolButton()
    btn.setAutoRaise(True)
    btn.setCheckable(True)
    btn.setFixedSize(26, 26)
    btn.setIcon(align_icon(icon_kind))
    set_tip(btn, title)
    return btn


def _form(rows):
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


class ReaderEditPanel(QFrame):
    """Properties of the selected textboxes. Every change is applied at once to all of them."""

    WIDTH = 360

    def __init__(self, viewer):
        super().__init__()
        self.viewer = viewer
        self.targets = []  # [(page, block)]; the first one fills the controls
        self.slot = 0
        self._loading = False
        self.setObjectName("ReaderEditPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(panel_qss() + "ReaderEditPanel { background: #323232; }")
        self.setFixedWidth(self.WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(self._build_header())
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {LINE};")
        outer.addWidget(line)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        sections = (
            (tr("Nội dung"), self._build_content(), True),
            (tr("Văn bản"), self._build_text(), True),
            (tr("Nền"), self._build_background(), True),
            (tr("Viền"), self._build_outline(), False),
            ("Glow", self._build_glow(), False),
            (tr("Biến dạng chữ"), self._build_warp(), False),
            ("Mask", self._build_mask(), False),
            (tr("Style đã lưu"), self._build_presets(), False),
        )
        for title, content, expanded in sections:
            lay.addWidget(CollapsibleSection(title, content, expanded=expanded))
        lay.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        self.hide()

    # ── construction ──────────────────────────────────────────────────────────

    def _build_header(self):
        header = QHBoxLayout()
        header.setContentsMargins(8, 4, 4, 4)
        header.setSpacing(2)
        self.title_label = QLabel(tr("Thuộc tính textbox"))
        self.title_label.setStyleSheet("font-weight: 600; font-size: 13px;")
        header.addWidget(self.title_label, 1)
        for icon_name, title, target in (
            ("delete_textbox", tr("Xoá textbox"), "text"),
            ("delete_mask", tr("Xoá mask"), "mask"),
            ("trash", tr("Xoá cả hai"), "both"),
        ):
            header.addWidget(tool_button(
                icon_name, title, lambda _=False, t=target: self.viewer.delete_selected(t),
                desc=tr("Textbox / mask của các khối đang chọn") if target != "both" else tr("Xoá hẳn khối đang chọn"),
            ))
        header.addWidget(tool_button("chevron_right", tr("Đóng"), self.close_pane, desc=tr("Ẩn bảng thuộc tính")))
        return header

    def _build_content(self):
        self.text_edit = QTextEdit()
        self.text_edit.setAcceptRichText(True)
        self.text_edit.setMinimumHeight(110)
        self.text_edit.textChanged.connect(self._on_text_changed)
        return _form([(None, self.text_edit)])

    def _prop(self, signal, key, setter, restyle=False):
        """Run `setter(block, value)` on every target whenever `signal` fires."""
        signal.connect(lambda value=None, k=key, s=setter, r=restyle: self._apply(k, lambda b: s(b, value), r))

    def _build_text(self):
        self.font_combo = QFontComboBox()
        self.font_combo.setFontFilters(QFontComboBox.FontFilter.ScalableFonts)
        set_tip(self.font_combo, tr("Phông chữ"))
        self._prop(self.font_combo.currentFontChanged, "font", lambda b, v: setattr(b, "font_family", v.family()), True)
        self.size_spin = SliderSpin(12, 1, 500, " pt")
        set_tip(self.size_spin, tr("Cỡ chữ"))
        self._prop(self.size_spin.valueChanged, "size", lambda b, v: b.set_font_size(self.slot, v), True)

        self.bold_btn = _toggle("B", tr("In đậm"), bold=True)
        self.italic_btn = _toggle("I", tr("In nghiêng"), italic=True)
        self.underline_btn = _toggle("U", tr("Gạch chân"), underline=True)
        self._prop(self.bold_btn.toggled, "bold", lambda b, v: setattr(b, "font_bold", bool(v)), True)
        self._prop(self.italic_btn.toggled, "italic", lambda b, v: setattr(b, "font_italic", bool(v)), True)
        self._prop(self.underline_btn.toggled, "underline", lambda b, v: setattr(b, "font_underline", bool(v)), True)
        self.vertical_btn = tool_button("vertical_text", tr("Chữ dọc"), checkable=True)
        self._prop(self.vertical_btn.toggled, "vertical", self._set_vertical)
        self.text_color_btn = ColorButton(tr("Màu chữ"))
        self._prop(self.text_color_btn.colorPicked, "text_color", lambda b, v: setattr(b, "text_color", QColor(v)))
        style_row = hbox(self.bold_btn, self.italic_btn, self.underline_btn, self.vertical_btn, self.text_color_btn, stretch=True)

        self.h_align_btns = {}
        self._h_align_group = QButtonGroup(self)
        for kind, title in H_ALIGNS:
            btn = _align_button(kind, kind, title)
            btn.clicked.connect(lambda _=False, k=kind: self._apply("h_align", lambda b: setattr(b, "h_align", k), True))
            self._h_align_group.addButton(btn)
            self.h_align_btns[kind] = btn
        self.v_align_btns = {}
        self._v_align_group = QButtonGroup(self)
        for kind, title in V_ALIGNS:
            btn = _align_button(kind, "middle" if kind == "center" else kind, title)
            btn.clicked.connect(lambda _=False, k=kind: self._apply("v_align", lambda b: setattr(b, "v_align", k)))
            self._v_align_group.addButton(btn)
            self.v_align_btns[kind] = btn
        return _form([
            (tr("Phông"), self.font_combo),
            (tr("Cỡ chữ"), self.size_spin),
            (tr("Kiểu"), style_row),
            (tr("Căn ngang"), hbox(*self.h_align_btns.values(), stretch=True)),
            (tr("Căn dọc"), hbox(*self.v_align_btns.values(), stretch=True)),
        ])

    def _build_background(self):
        self.bg_combo = QComboBox()
        self.bg_combo.addItems([tr("Trong suốt"), tr("Có màu nền")])
        self._prop(self.bg_combo.currentIndexChanged, "bg", lambda b, v: setattr(b, "background_transparent", v == 0))
        self.bg_combo.currentIndexChanged.connect(lambda _: self._update_enabled())
        self.bg_color_btn = ColorButton(tr("Màu nền"))
        self.bg_color_btn.colorPicked.connect(self._on_bg_color)
        self.shape_combo = QComboBox()
        self.shape_combo.addItems([tr("Chữ nhật"), tr("Bo góc"), "Elip"])
        self._prop(self.shape_combo.currentIndexChanged, "shape", lambda b, v: setattr(b, "shape", SHAPES[v]))
        self.shape_combo.currentIndexChanged.connect(lambda _: self._update_enabled())
        self.opacity_spin = SliderSpin(100, 0, 100, "%")
        self._prop(self.opacity_spin.valueChanged, "opacity", lambda b, v: setattr(b, "background_opacity", v / 100.0))
        self.radius_spin = SliderSpin(10, 0, 100, " px")
        self._prop(self.radius_spin.valueChanged, "radius", lambda b, v: setattr(b, "corner_radius", int(v)))
        return _form([
            (tr("Kiểu nền"), hbox(self.bg_combo, self.bg_color_btn)),
            (tr("Hình dạng"), self.shape_combo),
            (tr("Độ mờ"), self.opacity_spin),
            (tr("Bo góc"), self.radius_spin),
        ])

    def _build_outline(self):
        self.outline_btn = tool_button("check", tr("Bật viền"), checkable=True, text=tr("Bật viền"))
        self._prop(self.outline_btn.toggled, "outline", lambda b, v: setattr(b, "has_outline", bool(v)))
        self.outline_btn.toggled.connect(lambda _: self._update_enabled())
        self.outline_color_btn = ColorButton(tr("Màu viền"))
        self._prop(self.outline_color_btn.colorPicked, "outline_color", lambda b, v: setattr(b, "outline_color", QColor(v)))
        self.outline_spin = SliderSpin(4, 1, 50, " px")
        self._prop(self.outline_spin.valueChanged, "outline_w", lambda b, v: setattr(b, "outline_thickness", int(v)))
        return _form([
            (None, hbox(self.outline_btn, self.outline_color_btn, stretch=True)),
            (tr("Độ dày"), self.outline_spin),
        ])

    def _build_glow(self):
        self.glow_btn = tool_button("check", tr("Bật glow"), checkable=True, text=tr("Bật glow"))
        self._prop(self.glow_btn.toggled, "glow", lambda b, v: setattr(b, "has_glow", bool(v)))
        self.glow_btn.toggled.connect(lambda _: self._update_enabled())
        self.glow_color_btn = ColorButton(tr("Màu glow"))
        self._prop(self.glow_color_btn.colorPicked, "glow_color", lambda b, v: setattr(b, "glow_color", QColor(v)))
        self.glow_spin = SliderSpin(10, 1, 100, " px")
        self._prop(self.glow_spin.valueChanged, "glow_w", lambda b, v: setattr(b, "glow_thickness", int(v)))
        return _form([
            (None, hbox(self.glow_btn, self.glow_color_btn, stretch=True)),
            (tr("Độ lan"), self.glow_spin),
        ])

    def _build_warp(self):
        self.warp_combo = QComboBox()
        self.warp_combo.addItems([tr("Không"), "Arc", "Flag", "Bulge", "Twist", "Wave"])
        self._prop(self.warp_combo.currentIndexChanged, "warp", lambda b, v: setattr(b, "warp_type", WARPS[v]))
        self.warp_combo.currentIndexChanged.connect(lambda _: self._update_enabled())
        self.warp_spin = SliderSpin(0, -100, 100, "%")
        self._prop(self.warp_spin.valueChanged, "warp_amount", lambda b, v: setattr(b, "warp_amount", int(v)))
        return _form([(tr("Kiểu"), self.warp_combo), (tr("Mức"), self.warp_spin)])

    def _build_mask(self):
        self.mask_color_btn = ColorButton(tr("Màu mask"), allow_transparent=True)
        self._prop(
            self.mask_color_btn.colorPicked, "mask_color",
            lambda b, v: setattr(b, "mask_fill_color", normalize_mask_fill_color(v)),
        )
        self.render_combo = QComboBox()
        self.render_combo.addItems([tr("Luôn hiển thị"), tr("Chỉ ngoài mask"), tr("Chỉ trong mask")])
        set_tip(self.render_combo, tr("Cách hiển thị chữ so với mask"))
        self._prop(self.render_combo.currentIndexChanged, "render", lambda b, v: setattr(b, "text_render_mode", int(v)))
        return _form([(tr("Màu mask"), hbox(self.mask_color_btn, stretch=True)), (tr("Hiển thị"), self.render_combo)])

    def _build_presets(self):
        self.preset_combo = QComboBox()
        set_tip(self.preset_combo, tr("Style đã lưu từ Manga Editor"), desc=tr("Chọn để áp dụng cho các textbox đang chọn"))
        self.preset_combo.activated.connect(self._on_preset_activated)
        return _form([(None, self.preset_combo)])

    # ── binding ───────────────────────────────────────────────────────────────

    @property
    def block(self):
        return self.targets[0][1] if self.targets else None

    @property
    def page(self):
        return self.targets[0][0] if self.targets else None

    def is_bound(self) -> bool:
        return bool(self.targets)

    def bind(self, targets, slot: int):
        """Show the properties of `targets` ([(page, block)]) for the language column `slot`."""
        self.targets = list(targets)
        self.slot = int(slot)
        if not self.targets:
            self.close_pane()
            return
        self._load()
        self.show()

    def close_pane(self):
        self.targets = []
        self.hide()

    def _load(self):
        block = self.block
        self._loading = True
        try:
            count = len(self.targets)
            name = SLOT_NAMES[self.slot] if 0 <= self.slot < len(SLOT_NAMES) else ""
            self.title_label.setText(
                tr("Thuộc tính textbox ({0})").format(name) if count == 1 else tr("Thuộc tính {0} textbox ({1})").format(count, name)
            )
            self._load_text(block, count == 1)
            self.font_combo.setCurrentFont(QFont(block.font_family))
            self.size_spin.setValue(block.get_font_size(self.slot))
            self.bold_btn.setChecked(bool(block.font_bold))
            self.italic_btn.setChecked(bool(block.font_italic))
            self.underline_btn.setChecked(bool(block.font_underline))
            self.vertical_btn.setChecked(block.get_vertical_text(self.slot))
            self.text_color_btn.set_color(block.text_color)
            for kind, btn in self.h_align_btns.items():
                btn.setChecked(block.h_align == kind)
            for kind, btn in self.v_align_btns.items():
                btn.setChecked(block.v_align == kind)
            self.bg_combo.setCurrentIndex(0 if block.background_transparent else 1)
            self.bg_color_btn.set_color(block.background_color)
            self.shape_combo.setCurrentIndex(SHAPES.index(block.shape) if block.shape in SHAPES else 0)
            self.opacity_spin.setValue(int(round(block.background_opacity * 100)))
            self.radius_spin.setValue(int(block.corner_radius))
            self.outline_btn.setChecked(bool(block.has_outline))
            self.outline_color_btn.set_color(block.outline_color)
            self.outline_spin.setValue(int(block.outline_thickness))
            self.glow_btn.setChecked(bool(block.has_glow))
            self.glow_color_btn.set_color(block.glow_color)
            self.glow_spin.setValue(int(block.glow_thickness))
            self.warp_combo.setCurrentIndex(WARPS.index(block.warp_type) if block.warp_type in WARPS else 0)
            self.warp_spin.setValue(int(block.warp_amount))
            self.mask_color_btn.set_color(normalize_mask_fill_color(getattr(block, "mask_fill_color", "#FFFFFF")))
            self.render_combo.setCurrentIndex(int(getattr(block, "text_render_mode", 0)))
            self._reload_presets()
        finally:
            self._loading = False
        self._update_enabled()

    def _load_text(self, block, editable):
        self.text_edit.setEnabled(editable)
        if not editable:
            self.text_edit.setPlainText("")
            self.text_edit.setPlaceholderText(tr("Chọn một textbox để sửa nội dung"))
            return
        self.text_edit.setPlaceholderText("")
        html = block.html_text.get(self.slot) if isinstance(block.html_text, dict) else None
        translations = block.translations
        if html:
            self.text_edit.setHtml(html)
        elif self.slot == 0 or not translations:
            self.text_edit.setPlainText(block.text)
        else:
            index = self.slot - 1
            self.text_edit.setPlainText(translations[index] if index < len(translations) else "")
        self._sync_text_font(block)

    def _sync_text_font(self, block):
        font = QFont(block.font_family, block.get_font_size(self.slot))
        font.setBold(bool(block.font_bold))
        font.setItalic(bool(block.font_italic))
        font.setUnderline(bool(block.font_underline))
        self.text_edit.setFont(font)
        self.text_edit.document().setDefaultFont(font)

    def _update_enabled(self):
        colored = self.bg_combo.currentIndex() == 1
        self.bg_color_btn.setEnabled(colored)
        self.opacity_spin.setEnabled(colored)
        self.radius_spin.setEnabled(self.shape_combo.currentIndex() == 1)
        self.outline_spin.setEnabled(self.outline_btn.isChecked())
        self.glow_spin.setEnabled(self.glow_btn.isChecked())
        self.warp_spin.setEnabled(self.warp_combo.currentIndex() != 0)

    def _reload_presets(self):
        self.preset_combo.clear()
        self.preset_combo.addItem(tr("Chọn style…"))
        settings = QSettings("MyMangaTool", "MangaEditor")
        self.preset_combo.addItems(list(settings.value("saved_styles", {}, type=dict).keys()))

    # ── editing ───────────────────────────────────────────────────────────────

    def _pages(self):
        return list({id(page): page for page, _ in self.targets}.values())

    def _apply(self, key, setter, restyle=False):
        if self._loading or not self.targets:
            return
        self.viewer.push_undo(self._pages(), key=f"pane:{key}")
        for _page, block in self.targets:
            setter(block)
            if restyle:
                self._restyle_html(block)
        if len(self.targets) == 1 and restyle:
            self._loading = True
            try:
                self._sync_text_font(self.block)
            finally:
                self._loading = False
        self._refresh_pages()

    def _refresh_pages(self):
        for page in self._pages():
            page.invalidate_cache()
            page.update()
        self.viewer.mark_dirty()

    def _restyle_html(self, block):
        html = block.html_text.get(self.slot) if isinstance(block.html_text, dict) else None
        if not html:
            return
        block.html_text[self.slot] = restyle_html(
            html, block.font_family, block.get_font_size(self.slot), block.font_bold,
            block.font_italic, block.font_underline, block.h_align,
        )
        if len(self.targets) == 1:
            cursor = self.text_edit.textCursor()
            position = cursor.position()
            self.text_edit.setHtml(block.html_text[self.slot])
            cursor.setPosition(min(position, len(self.text_edit.toPlainText())))
            self.text_edit.setTextCursor(cursor)

    def _on_text_changed(self):
        if self._loading or len(self.targets) != 1:
            return
        self.viewer.push_undo(self._pages(), key="pane:text")
        block = self.block
        text = self.text_edit.toPlainText()
        if self.slot == 0:
            block.text = text
        else:
            while len(block.translations) < self.slot:
                block.translations.append("")
            block.translations[self.slot - 1] = text
        if isinstance(block.html_text, dict) and block.html_text.get(self.slot):
            block.html_text[self.slot] = self.text_edit.toHtml()
        self._refresh_pages()

    def _set_vertical(self, block, value):
        block.set_vertical_text(self.slot, bool(value))
        if not value and self.viewer.text_orientation == "vertical":
            self.viewer.set_text_orientation("horizontal")  # the forced-vertical view would hide this change

    def _on_bg_color(self, value):
        def setter(block):
            block.background_color = QColor(value)
            block.background_transparent = False
        self._apply("bg_color", setter)
        self._loading = True
        self.bg_combo.setCurrentIndex(1)
        self._loading = False
        self._update_enabled()

    def _on_preset_activated(self, index):
        if index <= 0:
            return
        settings = QSettings("MyMangaTool", "MangaEditor")
        preset = settings.value("saved_styles", {}, type=dict).get(self.preset_combo.itemText(index))
        if preset:
            self._apply("preset", lambda b: self._apply_preset(b, preset), True)
            self._load()

    def _apply_preset(self, block, preset):
        for key, attr, convert in _PRESET_FIELDS:
            if key in preset:
                setattr(block, attr, convert(preset[key]))
        if "font_size" in preset and preset.get("apply_font_size", True):
            block.set_font_size(self.slot, int(preset["font_size"]))
        if "vertical_text" in preset:
            block.set_vertical_text(self.slot, bool(preset["vertical_text"]))
        if "bg_transparent" in preset:
            block.background_transparent = bool(preset["bg_transparent"])
        if "mask_fill_color" in preset:
            block.mask_fill_color = normalize_mask_fill_color(preset["mask_fill_color"])
