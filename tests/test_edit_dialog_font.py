import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QEvent
from PyQt6.QtGui import QFont, QPixmap, QKeyEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication, QWidget, QLabel

from manga_editor.dialogs import EditBlockDialog
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.canvas import MangaScrollArea
from manga_editor.thumbnail_panel import ThumbnailPanel

_APP = QApplication.instance() or QApplication([])


class _Settings:
    def __init__(self, styles=None):
        self.styles = styles or {}

    def value(self, key, default=None, type=None):
        if key == "saved_styles":
            return self.styles
        return default


class _Parent(QWidget):
    def __init__(self, styles=None):
        super().__init__()
        self.settings = _Settings(styles)

    def show_toast(self, *args, **kwargs):
        pass


def _block(family="Comic Sans MS", size=22):
    block = TextBlock(QRectF(0, 0, 100, 60), "Test text")
    block.font_family = family
    block.font_size = size
    return block


def test_plain_text_html_uses_block_font():
    dialog = EditBlockDialog(_block(), _Parent(), 0)

    dialog.accept()
    html = dialog.text_edit.toHtml().lower()

    assert dialog.block.font_family == "Comic Sans MS"
    assert dialog.block.font_size == 22
    assert "comic sans ms" in html
    assert "font-size:22pt" in html
    assert "segoe ui" not in html


def test_font_sizes_round_trip_per_language_slot_and_migrate_legacy_data():
    block = _block(size=19)
    block.set_font_size(1, 27)
    block.set_font_size(2, 34)

    restored = TextBlock.from_dict(block.to_dict())
    assert [restored.get_font_size(slot) for slot in range(3)] == [19, 27, 34]

    legacy = TextBlock.from_dict({"rect": [0, 0, 100, 60], "text": "old", "font_size": 23})
    assert [legacy.get_font_size(slot) for slot in range(3)] == [23, 23, 23]


def test_dialog_updates_only_active_translation_font_size():
    block = _block(size=19)
    block.set_font_size(1, 27)
    block.set_font_size(2, 34)
    block.translations = ["Translation one", "Translation two"]

    dialog = EditBlockDialog(block, _Parent(), 1)
    assert dialog.size_spin.value() == 27
    dialog.size_spin.setValue(30)
    dialog.accept()

    assert [dialog.block.get_font_size(slot) for slot in range(3)] == [19, 30, 34]


def test_fit_font_size_is_largest_size_that_fits_wrapped_text():
    app = QApplication.instance() or QApplication([])
    fake_window = type(
        "FitWindow",
        (),
        {
            "_effective_font_family": lambda self, family: family,
            "_fit_text_document": MangaEditorPro._fit_text_document,
        },
    )()
    block = TextBlock(QRectF(0, 0, 84, 34), "This is a long translated sentence")
    fitted_size = MangaEditorPro._largest_fitting_font_size(fake_window, block, 0)

    fitted_doc = MangaEditorPro._fit_text_document(fake_window, block, 0, fitted_size)
    next_doc = MangaEditorPro._fit_text_document(fake_window, block, 0, fitted_size + 1)
    assert fitted_doc.size().height() <= block.rect.height()
    assert next_doc.size().height() > block.rect.height()


def test_rendering_and_fit_keep_long_words_intact_even_across_html_runs():
    window = SimpleNamespace(
        _make_block_font=lambda block: QFont("Arial", 12),
        _effective_font_family=lambda family: family,
    )
    window._fit_text_document = lambda block, slot, size: MangaEditorPro._fit_text_document(window, block, slot, size)
    block = TextBlock(QRectF(0, 0, 30, 100), "unbreakableword")
    html = "<p><b>unbreakable</b><i>word</i></p>"
    plain_doc = MangaEditorPro._build_plain_text_doc(window, block, block.text)
    rich_doc = MangaEditorPro._build_rich_text_doc(window, block, html)
    for doc in (plain_doc, rich_doc):
        doc.size()
        assert doc.begin().layout().lineCount() == 1
        assert doc.idealWidth() > block.rect.width()
    block.html_text[0] = html
    fitted_size = MangaEditorPro._largest_fitting_font_size(window, block, 0, block.rect)
    fitted_doc = window._fit_text_document(block, 0, fitted_size)
    next_doc = window._fit_text_document(block, 0, fitted_size + 1)
    assert fitted_doc.size().width() <= block.rect.width()
    assert fitted_doc.size().height() <= block.rect.height()
    assert next_doc.size().width() > block.rect.width() or next_doc.size().height() > block.rect.height()


def test_text_wraps_between_words_and_preserves_explicit_line_breaks():
    window = SimpleNamespace(_make_block_font=lambda block: QFont("Arial", 12))
    block = TextBlock(QRectF(0, 0, 50, 200), "hello world\nagain")
    doc = MangaEditorPro._build_plain_text_doc(window, block, block.text)
    doc.size()
    paragraph = doc.begin()
    layout = paragraph.layout()
    lines = [paragraph.text()[layout.lineAt(index).textStart():
             layout.lineAt(index).textStart() + layout.lineAt(index).textLength()].strip()
             for index in range(layout.lineCount())]
    assert lines == ["hello", "world"]
    assert paragraph.next().text() == "again"


def test_page_navigation_preserves_current_zoom():
    paths = ["page1.jpg", "page2.jpg"]
    previous_blocks = [_block()]
    next_blocks = [_block()]
    window = SimpleNamespace(
        image_paths=paths, image_path=paths[0], mask_edit_mode=False,
        zoom_factor=1.75, ocr_blocks=previous_blocks,
        image_ocr_data={paths[0]: [], paths[1]: next_blocks},
        _is_blank_project_page=lambda path: False,
        block_list_panel=SimpleNamespace(update_blocks=Mock()),
        show_toast=Mock(), update_display=Mock(),
    )
    MangaEditorPro.on_image_selected(window, 1)
    assert window.zoom_factor == 1.75
    assert window.image_path == paths[1]
    assert window.ocr_blocks is next_blocks
    assert window.image_ocr_data[paths[0]] is previous_blocks
    MangaEditorPro.on_image_selected(window, 0)
    assert window.zoom_factor == 1.75


def test_zoom_status_updates_on_ctrl_wheel_and_display_refresh():
    window = SimpleNamespace(
        zoom_factor=1.0, mask_edit_mode=False, pixmap=None,
        zoom_status_label=QLabel(),
    )
    window.update_display = lambda: MangaEditorPro.update_display(window)
    event = SimpleNamespace(
        modifiers=lambda: Qt.KeyboardModifier.ControlModifier,
        angleDelta=lambda: QPoint(0, 120),
    )
    MangaEditorPro.wheelEvent(window, event)
    assert window.zoom_status_label.text() == "Zoom: 110%"
    window.zoom_factor = 1.75
    window.update_display()
    assert window.zoom_status_label.text() == "Zoom: 175%"


def _page_scroll_area():
    scroll = MangaScrollArea()
    content = QWidget()
    content.resize(200, 1000)
    scroll.setWidget(content)
    scroll.resize(300, 200)
    scroll.show()
    _APP.processEvents()
    return scroll


def _send_page_wheel(scroll, delta, modifiers=Qt.KeyboardModifier.NoModifier):
    event = QWheelEvent(
        QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, delta),
        Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(scroll.viewport(), event)


def test_scroll_stops_at_both_edges_before_requesting_another_page():
    scroll = _page_scroll_area()
    requested = []
    scroll.page_requested.connect(requested.append)
    bar = scroll.verticalScrollBar()
    try:
        bar.setValue(bar.maximum() - 10)
        _send_page_wheel(scroll, -120)
        assert bar.value() == bar.maximum()
        assert requested == []
        _send_page_wheel(scroll, -120)
        assert requested == [1]
        bar.setValue(bar.minimum() + 10)
        _send_page_wheel(scroll, 120)
        assert bar.value() == bar.minimum()
        assert requested == [1]
        _send_page_wheel(scroll, 120)
        assert requested == [1, -1]
    finally:
        scroll.close()


def test_modified_wheel_resets_boundary_navigation():
    scroll = _page_scroll_area()
    requested = []
    scroll.page_requested.connect(requested.append)
    try:
        scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
        _send_page_wheel(scroll, -120)
        _send_page_wheel(scroll, -120, Qt.KeyboardModifier.ControlModifier)
        assert requested == []
        _send_page_wheel(scroll, -120)
        assert requested == []
        _send_page_wheel(scroll, -120)
        assert requested == [1]
    finally:
        scroll.close()


def test_wheel_navigation_enters_correct_page_edge_and_preserves_zoom():
    scroll = _page_scroll_area()
    selected = []
    window = SimpleNamespace(
        current_image_index=1, image_paths=["a", "b", "c"],
        zoom_factor=1.75, scroll=scroll,
    )
    def select_image(index):
        selected.append(index)
        window.current_image_index = index
    window.thumbnail_panel = SimpleNamespace(select_image=select_image)
    scroll.page_requested.connect(lambda direction: MangaEditorPro._on_scroll_page_requested(window, direction))
    bar = scroll.verticalScrollBar()
    try:
        bar.setValue(bar.maximum())
        _send_page_wheel(scroll, -120)
        _send_page_wheel(scroll, -120)
        assert selected == [2]
        assert bar.value() == bar.minimum()
        assert window.zoom_factor == 1.75
        _send_page_wheel(scroll, 120)
        assert selected == [2]
        _send_page_wheel(scroll, 120)
        assert selected == [2, 1]
        assert bar.value() == bar.maximum()
        MangaEditorPro._on_scroll_page_requested(window, -1)
        MangaEditorPro._on_scroll_page_requested(window, -1)
        assert selected == [2, 1, 0]
        assert window.zoom_factor == 1.75
    finally:
        scroll.close()


def test_thumbnail_navigation_keys_select_one_page_without_wrapping():
    panel = ThumbnailPanel()
    pixmap = QPixmap(30, 40)
    pixmap.fill(Qt.GlobalColor.white)
    for index in range(3):
        panel.add_image(f"page{index}.jpg", pixmap)
    selected = []
    panel.image_selected.connect(selected.append)
    panel.select_image(0)
    try:
        for target, key, expected in (
            (panel, Qt.Key.Key_Down, 1),
            (panel.scroll_area, Qt.Key.Key_PageDown, 2),
            (panel.scroll_area.viewport(), Qt.Key.Key_Up, 1),
            (panel, Qt.Key.Key_PageUp, 0),
            (panel, Qt.Key.Key_Up, 0),
        ):
            QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            assert panel.selected_index == expected
        assert selected == [0, 1, 2, 1, 0]
    finally:
        panel.close()


def test_preset_replaces_accidental_segoe_font_in_existing_html():
    styles = {
        "Manga": {
            "font_family": "Arial",
            "font_size": 28,
            "has_outline": False,
            "outline_thickness": 1,
            "has_glow": False,
            "glow_thickness": 1,
            "text_color": "#000000",
            "outline_color": "#000000",
            "glow_color": "#000000",
        }
    }
    block = _block()
    block.html_text[0] = (
        "<html><body><p><span style=\"font-family:'Segoe UI'; "
        "font-size:9pt; font-weight:700;\">Old text</span></p></body></html>"
    )
    dialog = EditBlockDialog(block, _Parent(styles), 0)

    dialog.style_combo.setCurrentText("Manga")
    dialog.on_style_preset_changed()
    dialog.accept()
    html = dialog.text_edit.toHtml().lower()

    assert dialog.block.font_family == "Arial"
    assert dialog.block.font_size == 28
    assert "font-family:'arial'" in html
    assert "font-size:28pt" in html
    assert "segoe ui" not in html


def test_unmatched_block_opens_as_custom_and_matching_block_shows_style():
    parent = _Parent({"Different": {"font_family": "Arial", "font_size": 40}})
    dialog = EditBlockDialog(_block(), parent, 0)
    assert dialog.style_combo.currentText() == "Custom"

    matching_style = dialog._control_style_data()
    matching_dialog = EditBlockDialog(_block(), _Parent({"Matching": matching_style}), 0)
    assert matching_dialog.style_combo.currentText() == "Matching"


def test_style_updates_all_controls_and_apply_commits_control_state():
    preset = {
        "font_family": "Arial",
        "font_size": 31,
        "vertical_text": True,
        "h_align": "center",
        "v_align": "bottom",
        "font_bold": True,
        "font_italic": True,
        "font_underline": True,
        "warp_type": "wave",
        "warp_amount": 37,
        "text_color": "#123456",
        "bg_transparent": False,
        "background_color": "#abcdef",
        "background_opacity": 0.65,
        "mask_fill_color": "#fedcba",
        "text_render_mode": 2,
        "shape": "ellipse",
        "corner_radius": 23,
        "has_outline": True,
        "outline_color": "#112233",
        "outline_thickness": 6,
        "has_glow": True,
        "glow_color": "#445566",
        "glow_thickness": 8,
    }
    dialog = EditBlockDialog(_block(), _Parent({"Complete": preset}), 0)

    dialog.style_combo.setCurrentText("Complete")
    dialog.on_style_preset_changed()

    assert dialog.font_combo.currentFont().family() == "Arial"
    assert dialog.size_spin.value() == 31
    assert dialog.vertical_text_check.isChecked()
    assert dialog.bold_check.isChecked()
    assert dialog.italic_check.isChecked()
    assert dialog.underline_check.isChecked()
    assert dialog.h_align_combo.currentData() == "center"
    assert dialog.v_align_combo.currentData() == "bottom"
    assert dialog.warp_type_combo.currentData() == "wave"
    assert dialog.warp_amount_spin.value() == 37
    assert dialog.text_render_mode_combo.currentIndex() == 2
    assert dialog.bg_combo.currentIndex() == 2
    assert dialog.bg_opacity_spin.value() == 65
    assert dialog.shape_combo.currentIndex() == 2
    assert dialog.corner_radius_spin.value() == 23
    assert dialog.check_out.isChecked()
    assert dialog.spin_out.value() == 6
    assert dialog.check_glow.isChecked()
    assert dialog.spin_glow_t.value() == 8

    dialog.accept()

    assert dialog.block.font_family == "Arial"
    assert dialog.block.font_size == 31
    assert dialog.block.get_vertical_text(0)
    assert dialog.block.font_bold
    assert dialog.block.font_italic
    assert dialog.block.font_underline
    assert dialog.block.h_align == "center"
    assert dialog.block.v_align == "bottom"
    assert dialog.block.warp_type == "wave"
    assert dialog.block.warp_amount == 37
    assert dialog.block.text_color.name() == "#123456"
    assert dialog.block.background_color.name() == "#abcdef"
    assert dialog.block.background_opacity == 0.65
    assert dialog.block.mask_fill_color == "#fedcba"
    assert dialog.block.text_render_mode == 2
    assert dialog.block.shape == "ellipse"
    assert dialog.block.corner_radius == 23
    assert dialog.block.outline_color.name() == "#112233"
    assert dialog.block.glow_color.name() == "#445566"
    assert dialog.text_edit.document().firstBlock().blockFormat().alignment() == Qt.AlignmentFlag.AlignCenter

    dialog.size_spin.setValue(32)
    assert dialog.style_combo.currentText() == "Custom"


@patch(
    "manga_editor.dialogs.QColorDialog.getColor",
    return_value=__import__("PyQt6.QtGui", fromlist=["QColor"]).QColor(0, 0, 0, 0),
)
def test_mask_color_picker_preserves_transparent_in_block_and_style(_get_color):
    dialog = EditBlockDialog(_block(), _Parent(), 0)

    dialog.pick_mask_color()

    assert dialog._staged_mask_fill_color == "transparent"
    assert dialog.mask_color_btn.text() == "Transparent"
    assert dialog._control_style_data()["mask_fill_color"] == "transparent"
    dialog.accept()
    assert dialog.block.mask_fill_color == "transparent"
