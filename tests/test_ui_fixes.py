import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, QSettings, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.media_import import pdf_page_to_text_blocks
from manga_editor.models import TextBlock
from manga_editor.ribbon import RibbonWidget
from manga_editor.thumbnail_panel import ThumbnailPanel
from manga_editor import translator

APP = QApplication.instance() or QApplication([])


def _block(x=0, y=0, w=100, h=40, selected=False):
    block = TextBlock(QRectF(x, y, w, h), "text")
    block.selected = selected
    return block


class ArrangeTests(unittest.TestCase):
    def _window(self, blocks, pixmap=None):
        window = SimpleNamespace(
            ocr_blocks=blocks, image_path=None, image_ocr_data={}, pixmap=pixmap,
            save_undo=Mock(), show_toast=Mock(), update_display=Mock(),
            block_list_panel=Mock(),
        )
        window._finish_arrange = lambda message: MangaEditorPro._finish_arrange(window, message)
        return window

    def test_reorder_keeps_list_identity_and_relative_order(self):
        a, b, c, d = (_block(selected=s) for s in (False, True, False, True))
        blocks = [a, b, c, d]
        window = self._window(blocks)
        MangaEditorPro.reorder_selected_blocks(window, "front")
        self.assertIs(window.ocr_blocks, blocks)
        self.assertEqual(blocks, [a, c, b, d])
        MangaEditorPro.reorder_selected_blocks(window, "back")
        self.assertEqual(blocks, [b, d, a, c])
        MangaEditorPro.reorder_selected_blocks(window, "forward")
        self.assertEqual(blocks, [a, b, d, c])

    def test_one_layer_step_jumps_to_the_next_layer_that_actually_overlaps(self):
        covered = _block(0, 0, 100, 40, True)
        far = _block(500, 500, 50, 20)
        cover = _block(300, 300, 10, 10)
        cover.mask_rects = [[0, 0, 120, 60]]  # its mask sits over `covered`
        blocks = [covered, far, cover]
        window = self._window(blocks)

        MangaEditorPro.reorder_selected_blocks(window, "forward")
        self.assertEqual(blocks, [far, cover, covered])  # one click passes the mask, not just `far`

        MangaEditorPro.reorder_selected_blocks(window, "backward")
        self.assertEqual(blocks, [far, covered, cover])

    def test_one_layer_step_with_nothing_overlapping_changes_nothing(self):
        alone = _block(0, 0, 50, 20, True)
        elsewhere = _block(400, 400, 50, 20)
        blocks = [alone, elsewhere]
        window = self._window(blocks)

        MangaEditorPro.reorder_selected_blocks(window, "forward")

        self.assertEqual(blocks, [alone, elsewhere])
        window.save_undo.assert_not_called()
        window.show_toast.assert_called_once()

    def test_align_to_each_other_and_to_page(self):
        left = _block(10, 10, 50, 20, True)
        right = _block(200, 100, 80, 40, True)
        window = self._window([left, right])
        MangaEditorPro.align_selected_blocks(window, "left")
        self.assertEqual((left.rect.x(), right.rect.x()), (10, 10))
        MangaEditorPro.align_selected_blocks(window, "bottom")
        self.assertEqual(left.rect.bottom(), right.rect.bottom())

        single = _block(5, 5, 100, 40, True)
        pixmap = QPixmap(400, 300)
        window = self._window([single], pixmap)
        MangaEditorPro.align_selected_blocks(window, "hcenter")
        self.assertEqual(single.rect.center().x(), 200)
        MangaEditorPro.align_selected_blocks(window, "vcenter")
        self.assertEqual(single.rect.center().y(), 150)

    def test_distribute_spaces_evenly(self):
        blocks = [_block(0, 0, 10, 10, True), _block(15, 0, 10, 10, True), _block(90, 0, 10, 10, True)]
        window = self._window(blocks)
        MangaEditorPro.distribute_selected_blocks(window, "h")
        self.assertEqual([round(b.rect.x()) for b in blocks], [0, 45, 90])


class MaskColorRecomputeTests(unittest.TestCase):
    def _window(self, path, blocks):
        from manga_editor.ocr_engine import OcrManager

        window = SimpleNamespace(
            image_path=path, image_paths=[path], ocr_blocks=blocks, image_ocr_data={path: blocks},
            selected_mask_blocks=list(blocks), ocr_manager=OcrManager(), _inpaint_cache=None,
            save_undo=Mock(), save_undo_pages=Mock(), show_toast=Mock(), update_display=Mock(),
        )
        window._block_has_mask = lambda block: MangaEditorPro._block_has_mask(window, block)
        window._project_text_pages = lambda: [(path, blocks)]
        window._mask_color_polygon = MangaEditorPro._mask_color_polygon
        return window

    def test_mask_colour_follows_the_background_around_it(self):
        import cv2

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "page.png")
            image = np.full((200, 200, 3), (200, 120, 30), np.uint8)  # BGR: a blue-ish page
            cv2.imwrite(path, image)
            block = _block(80, 80, 40, 40)
            block.mask_rects = [[80, 80, 40, 40]]
            block.mask_fill_color = "#FFFFFF"
            skipped = _block(10, 10, 20, 20)
            skipped.mask_rects = [[10, 10, 20, 20]]
            skipped.mask_fill_color = "transparent"
            window = self._window(path, [block, skipped])

            MangaEditorPro.recompute_mask_colors(window, "page")

            self.assertEqual(block.mask_fill_color, "#1E78C8")
            self.assertEqual(skipped.mask_fill_color, "transparent")
            window.save_undo.assert_called_once()

    def test_nothing_to_recompute_is_reported_without_an_undo_step(self):
        window = self._window("p.png", [_block()])
        MangaEditorPro.recompute_mask_colors(window, "page")
        window.save_undo.assert_not_called()
        window.show_toast.assert_called_once()


class TextEffectTests(unittest.TestCase):
    def test_glow_and_outline_are_rendered_once_and_cached(self):
        path = QPainterPath()
        path.addRect(20, 20, 40, 10)
        stub = SimpleNamespace(
            display_lang_index=0, zoom_factor=1.0, _effective_font_family=lambda family: family,
            _build_text_path=Mock(return_value=path), _vector_scale=None,
        )
        stub._make_block_font = lambda block: MangaEditorPro._make_block_font(stub, block)
        stub._cache_holder = lambda: stub
        stub._fx_cache_get = lambda *args, **kwargs: MangaEditorPro._fx_cache_get(stub, *args, **kwargs)
        stub._raster_scale = lambda: MangaEditorPro._raster_scale(stub)
        stub._draw_raster = MangaEditorPro._draw_raster
        stub._alpha_channel = MangaEditorPro._alpha_channel
        stub._alpha_to_image = MangaEditorPro._alpha_to_image
        stub._glow_alpha = MangaEditorPro._glow_alpha
        block = _block(10, 10, 80, 30)
        block.has_glow = True
        block.glow_thickness = 20

        canvas = QImage(120, 80, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(QColor(0, 0, 0))
        painter = QPainter(canvas)
        MangaEditorPro._draw_effect_text(stub, painter, block, "text", False)
        block.rect.translate(5, 0)  # moving the box must not rebuild the raster
        MangaEditorPro._draw_effect_text(stub, painter, block, "text", False)
        painter.end()
        self.assertEqual(stub._build_text_path.call_count, 1)
        self.assertEqual(len(stub._fx_cache), 1)
        self.assertGreater(QColor(canvas.pixel(40, 35)).red(), 0)

    def test_glow_alpha_spreads_beyond_the_mask(self):
        mask = np.zeros((60, 60), np.uint8)
        mask[28:32, 28:32] = 255
        glow = MangaEditorPro._glow_alpha(mask, 10)
        self.assertGreater(int(glow[20, 30]), 0)
        self.assertEqual(int(glow[0, 0]), 0)


class PdfFontSizeTests(unittest.TestCase):
    def test_font_size_color_and_style_come_from_the_pdf(self):
        page = {"regions": [{
            "text": "Hello", "bbox": [10, 10, 110, 50], "block_no": 0, "line_no": 0,
            "font_px": 28.0, "color": 0xFF0000, "flags": 16,
        }]}
        block = pdf_page_to_text_blocks(page)[0]
        self.assertEqual(block.font_size, 21)
        self.assertEqual(block.text_color.name(), "#ff0000")
        self.assertTrue(block.font_bold)
        self.assertFalse(block.font_italic)


class OcrFontFitTests(unittest.TestCase):
    def test_font_size_fits_the_textbox_rect(self):
        window = SimpleNamespace(_effective_font_family=lambda family: family)
        window._fit_text_document = lambda *a: MangaEditorPro._fit_text_document(window, *a)
        window._largest_fitting_font_size = lambda *a: MangaEditorPro._largest_fitting_font_size(window, *a)
        small = TextBlock(QRectF(0, 0, 60, 30), "Hello world")
        large = TextBlock(QRectF(0, 0, 300, 150), "Hello world")

        MangaEditorPro._fit_font_to_textbox(window, [small, large])

        self.assertGreater(small.font_size, 1)
        self.assertGreater(large.font_size, small.font_size)
        self.assertEqual(large.get_font_size(1), large.font_size)
        doc = window._fit_text_document(small, 0, small.font_size)
        self.assertLessEqual(doc.size().height(), small.rect.height())


class ThumbnailInsertTests(unittest.TestCase):
    def test_inserting_before_selection_keeps_selection_on_the_same_page(self):
        panel = ThumbnailPanel()
        pixmap = QPixmap(40, 60)
        for name in ("a", "b", "c"):
            panel.add_image(name, pixmap)
        panel.select_image(1)
        panel.insert_image(1, "blank", pixmap)
        self.assertEqual(panel.selected_index, 2)
        self.assertTrue(panel.thumbnail_labels[2].selected)
        panel.select_image(1)
        self.assertFalse(panel.thumbnail_labels[2].selected)
        self.assertTrue(panel.thumbnail_labels[1].selected)


class GeminiModelListTests(unittest.TestCase):
    def test_lists_text_generation_models_only(self):
        payload = {"models": [
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemini-2.5-pro", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/gemini-2.0-flash-preview-image-generation", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/gemma-3-27b-it", "supportedGenerationMethods": ["generateContent"]},
        ]}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                import json
                return json.dumps(payload).encode("utf-8")

        with mock.patch.object(translator.urllib.request, "urlopen", return_value=Response()):
            models = translator.fetch_gemini_models("key")
        self.assertEqual(models, ["gemini-2.5-pro", "gemini-2.5-flash", "gemma-3-27b-it"])


class ReviewGeminiModelsTests(unittest.TestCase):
    def _window(self, api_key="key"):
        window = SimpleNamespace(
            settings=SimpleNamespace(value=lambda name, default="": api_key),
            _show_progress_popup=Mock(), _close_progress_popup=Mock(),
            _run_background_call=lambda fn: fn(),
        )
        window._gemini_models_for_api_key = lambda: MangaEditorPro._gemini_models_for_api_key(window)
        return window

    def test_review_dialogs_list_every_model_of_the_api_key_once(self):
        window = self._window()
        with mock.patch("manga_editor.main_window.fetch_gemini_models", return_value=["gemini-3-pro", "gemini-2.5-flash"]) as fetch:
            first = MangaEditorPro._review_models_for_provider(window, "Gemini")
            second = MangaEditorPro._review_models_for_provider(window, "Gemini")
        self.assertEqual(first, ["gemini-3-pro", "gemini-2.5-flash"])
        self.assertEqual(second, first)
        self.assertEqual(fetch.call_count, 1)

    def test_falls_back_to_the_static_list_when_the_fetch_fails_or_key_is_missing(self):
        from manga_editor.translator import GEMINI_MODELS
        with mock.patch("manga_editor.main_window.fetch_gemini_models", side_effect=OSError("offline")):
            self.assertEqual(MangaEditorPro._review_models_for_provider(self._window(), "Gemini"), GEMINI_MODELS)
        self.assertEqual(MangaEditorPro._review_models_for_provider(self._window(api_key=""), "Gemini"), GEMINI_MODELS)


class MaskBrushAndColorTests(unittest.TestCase):
    def test_undo_keeps_the_mask_selection_on_the_restored_blocks(self):
        moved, other = TextBlock(QRectF(0, 0, 10, 10), "a"), TextBlock(QRectF(20, 0, 10, 10), "b")
        restored = [TextBlock(QRectF(0, 0, 10, 10), "a"), TextBlock(QRectF(20, 0, 10, 10), "b")]
        stub = SimpleNamespace(selected_mask_blocks=[moved])

        MangaEditorPro._remap_mask_selection(stub, [moved, other], restored)

        self.assertEqual(len(stub.selected_mask_blocks), 1)
        self.assertIs(stub.selected_mask_blocks[0], restored[0])

        MangaEditorPro._remap_mask_selection(stub, restored, [])
        self.assertEqual(stub.selected_mask_blocks, [])

    def test_brush_cursor_is_a_ring_as_big_as_the_brush_on_screen(self):
        from PyQt6.QtWidgets import QWidget
        from manga_editor.canvas import MangaCanvas

        app = QWidget()
        app.mask_edit_mode, app.mask_tool_mode, app.mask_brush_size = True, "brush", 40
        app.zoom_factor, app.mask_brush_erase = 1.5, False
        canvas = MangaCanvas(app)
        canvas.update_brush_cursor()
        cursor = canvas.cursor()
        self.assertEqual(cursor.pixmap().width(), 60 + 4)

        app.mask_tool_mode = "rect"
        canvas.setCursor(Qt.CursorShape.ArrowCursor)
        canvas.update_brush_cursor()
        self.assertEqual(canvas.cursor().shape(), Qt.CursorShape.ArrowCursor)

    def test_a_fast_stroke_is_joined_into_a_continuous_line(self):
        stub = SimpleNamespace(
            mask_bitmap=np.zeros((100, 100), np.uint8), mask_brush_size=10, _schedule_mask_repaint=Mock(),
        )
        MangaEditorPro.paint_mask(stub, 10, 50)
        MangaEditorPro.paint_mask(stub, 90, 50, from_pos=(10, 50))

        self.assertTrue(stub.mask_bitmap[50, 10:91].all())  # no gaps between the two events
        self.assertEqual(int(stub.mask_bitmap[20, 50]), 0)
        MangaEditorPro.paint_mask(stub, 50, 50, erase=True, from_pos=(10, 50))
        self.assertEqual(int(stub.mask_bitmap[50, 30]), 0)

    def _color_stub(self, blocks):
        from manga_editor.ocr_engine import OcrManager

        image = QImage(200, 200, QImage.Format.Format_RGB32)
        image.fill(QColor(200, 160, 90))
        stub = SimpleNamespace(
            mask_bitmap=np.zeros((200, 200), np.uint8), ocr_blocks=blocks, image_path="p.png", image_ocr_data={},
            _inpaint_cache=None, _assign_page_ids=Mock(), block_list_panel=Mock(), pixmap=QPixmap.fromImage(image),
            ocr_manager=OcrManager(),
        )
        stub._block_has_mask = lambda block: MangaEditorPro._block_has_mask(stub, block)
        return stub

    def test_a_mask_drawn_on_a_page_without_boxes_takes_the_background_colour(self):
        stub = self._color_stub([])
        stub.mask_bitmap[50:80, 60:120] = 255

        MangaEditorPro._apply_mask_bitmap(stub)

        self.assertEqual(len(stub.ocr_blocks), 1)
        self.assertEqual(stub.ocr_blocks[0].mask_fill_color.upper(), "#C8A05A")

    def test_a_mask_drawn_for_a_box_without_one_takes_the_background_but_keeps_an_existing_colour(self):
        bare = TextBlock(QRectF(60, 50, 60, 30), "a")
        painted = TextBlock(QRectF(10, 150, 40, 30), "b")
        painted.mask_rects = [[10, 150, 40, 30]]
        painted.mask_fill_color = "#FF0000"
        stub = self._color_stub([bare, painted])
        stub.mask_bitmap[50:80, 60:120] = 255
        stub.mask_bitmap[150:180, 10:50] = 255

        MangaEditorPro._apply_mask_bitmap(stub)

        self.assertEqual(bare.mask_fill_color.upper(), "#C8A05A")
        self.assertEqual(painted.mask_fill_color, "#FF0000")


class ImageOnlyToggleTests(unittest.TestCase):
    def test_reclicking_the_active_column_toggles_image_only_view(self):
        ribbon = Mock()
        window = SimpleNamespace(
            image_only_mode=False, display_lang_index=1, ribbon=ribbon,
            show_toast=Mock(), update_display=Mock(), settings=Mock(),
            show_textboxes=True, show_masking=True, ocr_blocks=[], selected_mask_blocks=[],
        )
        window._set_display_language = lambda index, update_ui=True: MangaEditorPro._set_display_language(
            window, index, update_ui
        )
        MangaEditorPro.on_display_lang_changed(window, 1)
        self.assertTrue(window.image_only_mode)
        ribbon.set_display_index.assert_called_with(None)

        MangaEditorPro.on_display_lang_changed(window, 1)
        self.assertFalse(window.image_only_mode)
        ribbon.set_display_index.assert_called_with(1)

        MangaEditorPro.on_display_lang_changed(window, 2)
        self.assertEqual(window.display_lang_index, 2)
        self.assertFalse(window.image_only_mode)

    def test_hidden_boxes_and_masks_cannot_be_touched_or_stay_selected(self):
        selected, other = TextBlock(QRectF(0, 0, 10, 10), "a"), TextBlock(QRectF(20, 0, 10, 10), "b")
        selected.selected = True
        window = SimpleNamespace(
            image_only_mode=False, show_textboxes=True, show_masking=True, ocr_blocks=[selected, other],
            selected_mask_blocks=[selected], on_canvas_selection_changed=Mock(),
        )
        self.assertTrue(MangaEditorPro.boxes_interactive(window) and MangaEditorPro.masks_interactive(window))

        window.image_only_mode = True
        MangaEditorPro._clear_hidden_selection(window)
        self.assertFalse(MangaEditorPro.boxes_interactive(window) or MangaEditorPro.masks_interactive(window))
        self.assertFalse(selected.selected)
        self.assertEqual(window.selected_mask_blocks, [])
        window.on_canvas_selection_changed.assert_called_once()

    def test_mask_hit_test_finds_nothing_while_masks_are_hidden(self):
        block = TextBlock(QRectF(0, 0, 50, 50), "a")
        block.mask_rects = [[0, 0, 50, 50]]
        window = SimpleNamespace(
            image_only_mode=False, show_masking=True, zoom_factor=1.0, ocr_blocks=[block],
            masks_interactive=lambda: MangaEditorPro.masks_interactive(window),
            _block_has_mask=lambda b: True,
            _mask_region_bounds=lambda b: QRectF(0, 0, 50, 50),
        )
        self.assertIs(MangaEditorPro.hit_test_mask_region(window, QPointF(10, 10))[0], block)
        window.show_masking = False
        self.assertEqual(MangaEditorPro.hit_test_mask_region(window, QPointF(10, 10)), (None, -1))

    def test_ribbon_can_clear_all_column_buttons(self):
        settings = QSettings(os.path.join(tempfile.mkdtemp(), "ui.ini"), QSettings.Format.IniFormat)
        app = Mock()
        app.settings = settings
        app.read_right_to_left = True
        app.display_lang_index = 1
        ribbon = RibbonWidget(app, "Tiếng Nhật")
        ribbon.set_display_index(None)
        self.assertFalse(any(b.isChecked() for b in ribbon.display_group.buttons()))
        ribbon.set_display_index(2)
        self.assertEqual(ribbon.display_group.checkedId(), 2)
        ribbon.deleteLater()


class GroupTextboxTests(unittest.TestCase):
    def test_grouping_keeps_translations_and_styling(self):
        first, second = _block(0, 0, 50, 20, True), _block(60, 0, 50, 20, True)
        first.text, second.text = "one", "two"
        first.translations = ["mot", ""]
        second.translations = ["hai", "dos"]
        first.font_size = 30
        window = SimpleNamespace(
            ocr_blocks=[first, second], image_path=None, save_undo=Mock(),
            update_display=Mock(), _assign_page_ids=Mock(),
        )
        MangaEditorPro.group_selected(window)
        (merged,) = window.ocr_blocks
        self.assertEqual(merged.text, "one two")
        self.assertEqual(merged.translations, ["mot hai", "one dos"])
        self.assertEqual(merged.font_size, 30)
        self.assertEqual(merged.rect.width(), 110)


class DeleteMaskTests(unittest.TestCase):
    def _window(self, blocks, selected):
        window = SimpleNamespace(
            ocr_blocks=blocks, image_path=None, image_ocr_data={}, mask_edit_mode=False,
            selected_mask_blocks=selected, save_undo=Mock(), show_toast=Mock(), update_display=Mock(),
            block_list_panel=Mock(), _assign_page_ids=Mock(), _inpaint_cache="stale",
        )
        window._block_has_mask = lambda block: MangaEditorPro._block_has_mask(window, block)
        return window

    def test_deleting_a_mask_keeps_the_textboxes(self):
        first, second, other = _block(), _block(), _block()
        for block in (first, second):
            block.mask_rects = [[0, 0, 10, 10]]
            block.mask_id = "1_1"
        other.mask_rects = [[50, 50, 10, 10]]
        other.mask_id = "1_2"
        window = self._window([first, second, other], [first])
        MangaEditorPro.delete_selected_masks(window)
        self.assertEqual(window.ocr_blocks, [first, second, other])
        self.assertEqual(first.mask_rects, [])
        self.assertEqual(second.mask_rects, [])
        self.assertEqual(second.mask_id, "")
        self.assertEqual(other.mask_rects, [[50, 50, 10, 10]])
        self.assertIsNone(window._inpaint_cache)
        self.assertEqual(window.selected_mask_blocks, [])

    def test_without_selected_mask_nothing_changes(self):
        block = _block()
        window = self._window([block], [])
        MangaEditorPro.delete_selected_masks(window)
        window.save_undo.assert_not_called()


class PdfImportNewTextboxTests(unittest.TestCase):
    def test_unmatched_rows_become_new_boxes_grouped_by_pdf_block(self):
        from manga_editor.pdf_text_import import NEW_TEXTBOX, aggregate_pdf_text_import

        def row(index, text, rect, block_no, target=NEW_TEXTBOX):
            return {
                "use": True, "target_index": target, "page_path": "p1", "region_index": index,
                "text": text, "pdf_rect": rect, "block_no": block_no,
                "font_px": 30.0, "color": 0x112233, "flags": 0,
            }

        rows = [
            row(0, "line one", QRectF(10, 10, 100, 20), 4),
            row(1, "line two", QRectF(10, 30, 120, 20), 4),
            row(2, "other", QRectF(200, 200, 50, 20), 5),
            row(3, "existing", QRectF(0, 0, 5, 5), 1, target=0),
        ]
        changes = aggregate_pdf_text_import(rows)
        new = [c for c in changes if c.get("new_rect") is not None]
        self.assertEqual(len(changes), 3)
        self.assertEqual(len(new), 2)
        merged = next(c for c in new if "line one" in c["text"])
        self.assertEqual(merged["text"], "line one\nline two")
        self.assertEqual((merged["new_rect"].x(), merged["new_rect"].width()), (10, 120))
        self.assertEqual(merged["font_px"], 30.0)


class RibbonBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        settings = QSettings(os.path.join(cls._dir.name, "ui.ini"), QSettings.Format.IniFormat)
        cls.block = _block(selected=True)
        app = Mock()
        app.settings = settings
        app.read_right_to_left = True
        app.display_lang_index = 0
        app.ocr_blocks = [cls.block]
        app.image_ocr_data = {}
        app.image_paths = []
        app.image_path = None
        cls.app = app
        cls.ribbon = RibbonWidget(app, "Tiếng Nhật")

    @classmethod
    def tearDownClass(cls):
        cls.ribbon.deleteLater()
        cls._dir.cleanup()

    def test_custom_background_color_survives_refresh(self):
        self.block.background_color = QColor("#336699")
        self.ribbon._on_bg_changed(1)
        self.ribbon.update_from_selection()
        self.assertFalse(self.block.background_transparent)
        self.assertEqual(self.ribbon.bg_combo.currentIndex(), 1)
        self.assertEqual(self.block.background_color.name(), "#336699")

    def test_panel_font_size_drives_the_block(self):
        self.ribbon.panel_size_spin.setValue(33)
        self.assertEqual(self.ribbon.size_spin.value(), 33)
        self.assertEqual(self.block.get_font_size(0), 33)

    def test_panel_align_buttons_set_the_block_alignment(self):
        panel_h_buttons = self.ribbon._align_sets[2][0]
        panel_h_buttons[2].click()
        self.assertEqual(self.block.h_align, "right")
        self.assertTrue(self.ribbon._h_align_buttons[2].isChecked())

    def test_slider_burst_creates_one_undo_step(self):
        self.app.save_undo.reset_mock()
        self.ribbon._coalesce_key = None
        for value in (20, 21, 22, 23):
            self.ribbon.panel_size_spin.setValue(value)
        self.assertEqual(self.app.save_undo.call_count, 1)


if __name__ == "__main__":
    unittest.main()
