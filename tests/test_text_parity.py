import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from manga_editor import text_fx
from manga_editor.block_text import BlockTextRenderer, raster_scale
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])

from manga_editor.main_window import MangaEditorPro  # noqa: E402
from MangaReader import MangaPage  # noqa: E402


class _Renderer(BlockTextRenderer):
    display_lang_index = 0
    zoom_factor = 1.0
    _vector_scale = None

    def _display_text_for_block(self, block):
        return block.text


class _Viewer:
    zoom_factor = 1.0
    edit_mode = False
    text_orientation = "horizontal"

    def get_text_slot(self):
        return 0

    def get_block_display_text(self, block):
        return block.text


def _fonts_work():
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setFont(QFont("Arial", 24))
    painter.drawText(2, 30, "H")
    painter.end()
    return bool(text_fx.alpha_channel(image).any())


def _block(text="alpha beta gamma\ndelta epsilon zeta eta theta", **attrs):
    block = TextBlock(QRectF(10, 10, 150, 100), text)
    block.font_size = 14
    block.background_transparent = True
    for name, value in attrs.items():
        setattr(block, name, value)
    return block


class RasterScaleTests(unittest.TestCase):
    def test_follows_the_zoom_in_small_steps_within_limits(self):
        self.assertEqual(raster_scale(1.0), 1.0)
        self.assertEqual(raster_scale(4.0), 4.0)
        self.assertEqual(raster_scale(0.1), 0.25)
        self.assertEqual(raster_scale(9.0), 4.0)
        for zoom in (0.3, 0.7, 1.3, 2.9):
            self.assertAlmostEqual(raster_scale(zoom) / zoom, 1.0, delta=0.05)

    def test_a_raster_is_not_resampled_by_a_whole_zoom_step(self):
        self.assertNotEqual(raster_scale(0.7), 1.0)  # no longer the old "round up to 1"


class CacheTests(unittest.TestCase):
    def test_a_box_is_laid_out_once_until_its_text_font_or_width_changes(self):
        renderer = _Renderer()
        block = _block()
        first = renderer._cached_document("plain", block.text, block)
        self.assertIs(renderer._cached_document("plain", block.text, block), first)
        block.rect.translate(30, 5)  # moving it changes nothing about the layout
        self.assertIs(renderer._cached_document("plain", block.text, block), first)
        self.assertIsNot(renderer._cached_document("plain", "other", block), first)
        block.font_size = 20
        self.assertIsNot(renderer._cached_document("plain", block.text, block), first)
        block.font_size = 14
        block.rect.setWidth(90)
        self.assertIsNot(renderer._cached_document("plain", block.text, block), first)

    def test_a_new_raster_scale_drops_the_rasters_of_the_old_one(self):
        renderer = _Renderer()
        renderer._fx_cache_get("a", lambda: "one", 1.0)
        renderer._fx_cache_get("b", lambda: "two", 1.0)
        self.assertEqual(renderer._fx_cache_get("a", lambda: "never built", 1.0), "one")
        renderer._fx_cache_get("c", lambda: "three", 2.0)
        self.assertEqual(sorted(renderer._fx_cache), ["c"])

    def test_every_page_of_the_reader_shares_one_cache(self):
        viewer = _Viewer()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "p.png")
            Image.new("RGB", (60, 90), "white").save(path)
            pages = [MangaPage(path, "", viewer, auto_load_json=False) for _ in range(2)]
            pages[0]._fx_cache_get("k", lambda: "built", 1.0)
            self.assertEqual(pages[1]._fx_cache_get("k", lambda: "rebuilt", 1.0), "built")
            for page in pages:
                page.deleteLater()


class SameBoxSameLookTests(unittest.TestCase):
    def setUp(self):
        if not _fonts_work():
            self.skipTest("no fonts available on this Qt platform")
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        path = os.path.join(self._dir.name, "p.png")
        Image.new("RGB", (240, 160), "white").save(path)
        self.page = MangaPage(path, "", _Viewer(), auto_load_json=False)
        self.addCleanup(self.page.deleteLater)

    def _editor(self):
        app = MangaEditorPro.__new__(MangaEditorPro)  # only the drawing methods are used, no window
        app.display_lang_index, app.zoom_factor, app._vector_scale = 0, 1.0, None
        app._inline_editor, app._fx_cache = None, {}
        return app

    def _paint(self, draw):
        image = QImage(240, 160, QImage.Format.Format_RGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        try:
            draw(painter)
        finally:
            painter.end()
        ptr = image.constBits()
        ptr.setsize(image.sizeInBytes())
        return np.frombuffer(ptr, np.uint8).copy()

    def _same(self, block):
        editor = self._editor()
        in_editor = self._paint(lambda p: editor._draw_text_block(p, block, show_selection=False))
        in_reader = self._paint(lambda p: self.page.draw_block(p, block, 1.0))
        self.assertTrue(in_editor.any() and (in_editor != 0xFF).any(), "nothing was drawn")
        self.assertTrue(np.array_equal(in_editor, in_reader))

    def test_plain_text_wraps_and_breaks_lines_the_same(self):
        self._same(_block())

    def test_outline_and_glow_look_the_same(self):
        self._same(_block(has_outline=True, outline_thickness=3, has_glow=True, glow_thickness=6))

    def test_vertical_and_warped_text_look_the_same(self):
        self._same(_block("abc def", vertical_text=True))
        self._same(_block(warp_type="arc", warp_amount=30))

    def test_rotated_box_with_a_mask_clip_looks_the_same(self):
        block = _block(angle=20.0, text_render_mode=2)
        block.mask_polygons = [[[20, 20], [140, 20], [140, 90], [20, 90]]]
        self._same(block)

    def test_the_reader_zoomed_out_still_draws_the_text(self):
        block = _block(has_outline=True, outline_thickness=3)
        viewer = self.page.viewer
        viewer.zoom_factor = 0.5
        try:
            drawn = self._paint(lambda p: self.page.draw_block(p, block, 0.5))
        finally:
            viewer.zoom_factor = 1.0
        self.assertTrue((drawn != 0xFF).any())


if __name__ == "__main__":
    unittest.main()
