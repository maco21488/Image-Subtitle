import os
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QFont, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication

from manga_editor import text_fx
from manga_editor.block_text import BlockTextRenderer, raster_scale
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])


def _fonts_work():
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setFont(QFont("Arial", 24))
    painter.drawText(2, 30, "H")
    painter.end()
    return bool(text_fx.alpha_channel(image).any())


def _editor(zoom=1.0, ratio=1.0, exact=False):
    editor = MangaEditorPro.__new__(MangaEditorPro)  # only the drawing methods are used, no window
    editor.display_lang_index, editor.zoom_factor, editor._vector_scale = 0, zoom, None
    editor._inline_editor, editor._fx_cache = None, {}
    editor._device_ratio, editor._exact_raster = ratio, exact
    editor.show_masking = True
    editor.ocr_blocks, editor.pixmap, editor.image_path, editor._inpaint_cache = [], None, None, None
    return editor


def _block():
    block = TextBlock(QRectF(40.3, 20.7, 440, 80), "Hiep si giay")
    block.font_size = 40
    block.background_transparent = True
    block.has_outline, block.outline_thickness = True, 3
    return block


def _gray(image):
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    ptr = image.constBits()
    ptr.setsize(image.sizeInBytes())
    rows = np.frombuffer(ptr, np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)
    return rows[:, : image.width(), :3].astype(float).mean(axis=2)


def _edge_energy(gray):
    return float((np.abs(np.diff(gray, axis=1)) ** 2).sum() + (np.abs(np.diff(gray, axis=0)) ** 2).sum())


class RasterScaleTests(unittest.TestCase):
    def test_exact_scale_follows_the_zoom_and_coarse_scale_steps(self):
        self.assertAlmostEqual(raster_scale(0.8, exact=True), 0.8)
        self.assertNotAlmostEqual(raster_scale(0.8), 0.8, places=3)
        self.assertEqual(raster_scale(9.0, exact=True), 4.0)
        self.assertEqual(raster_scale(0.1, exact=True), 0.25)

    def test_the_renderer_counts_the_display_scaling(self):
        renderer = _editor(zoom=0.8, ratio=1.25, exact=True)
        self.assertAlmostEqual(renderer._raster_scale(), 1.0)
        renderer._exact_raster = False
        self.assertEqual(renderer._raster_scale(), raster_scale(1.0))

    def test_printing_keeps_its_own_scale(self):
        renderer = _editor(zoom=0.5, ratio=2.0, exact=True)
        renderer._vector_scale = 3.0
        self.assertEqual(renderer._raster_scale(), raster_scale(3.0))


class SharpPreviewTests(unittest.TestCase):
    def setUp(self):
        if not _fonts_work():
            self.skipTest("no fonts available on this Qt platform")

    def _screen(self, zoom, ratio, exact):
        surface = QPixmap(int(np.ceil(520 * zoom * ratio)), int(np.ceil(120 * zoom * ratio)))
        surface.setDevicePixelRatio(ratio)
        surface.fill(0xFFFFFFFF)
        painter = QPainter(surface)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        painter.scale(zoom, zoom)
        _editor(zoom, ratio, exact)._draw_text_block(painter, _block(), show_selection=False)
        painter.end()
        return _gray(surface.toImage())

    def _ink_box(self, gray, ratio):
        ys, xs = np.where(gray < 100)
        return np.array([xs.min(), ys.min(), xs.max(), ys.max()]) / ratio

    def test_a_settled_preview_is_sharper_than_the_coarse_one(self):
        coarse = self._screen(1.7, 1.0, False)
        exact = self._screen(1.7, 1.0, True)
        self.assertGreater(_edge_energy(exact), _edge_energy(coarse) * 1.1)

    def test_a_scaled_display_gets_a_sharper_preview_with_the_same_layout(self):
        plain = self._screen(1.0, 1.0, True)
        scaled = self._screen(1.0, 1.5, True)
        self.assertTrue(np.allclose(self._ink_box(plain, 1.0), self._ink_box(scaled, 1.5), atol=2.0))
        self.assertGreater(_edge_energy(scaled), _edge_energy(plain))


class ExportMatchesTheScreenTests(unittest.TestCase):
    def setUp(self):
        if not _fonts_work():
            self.skipTest("no fonts available on this Qt platform")
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = os.path.join(self._dir.name, "page.png")
        image = QImage(520, 120, QImage.Format.Format_RGB32)
        image.fill(0xFFFFFFFF)
        image.save(self.path)

    def _export(self, zoom, ratio=1.0):
        editor = _editor(zoom, ratio, exact=False)
        flat = editor._render_flat_image(self.path, [_block()])
        return editor, _gray(flat.toImage())

    def test_the_exported_page_does_not_depend_on_the_window_zoom_or_display_scaling(self):
        _, reference = self._export(1.0)
        self.assertGreater(int((reference < 100).sum()), 100, "nothing was drawn")
        for zoom, ratio in ((0.4, 1.0), (0.8, 1.25), (3.0, 1.0)):
            _, other = self._export(zoom, ratio)
            self.assertTrue(np.array_equal(reference, other), f"zoom {zoom}, display scaling {ratio}")

    def test_the_window_state_is_restored_after_exporting(self):
        editor, _ = self._export(0.4, 1.25)
        self.assertEqual((editor.zoom_factor, editor._device_ratio, editor._exact_raster), (0.4, 1.25, False))

    def test_the_export_equals_the_screen_at_100_percent(self):
        _, exported = self._export(0.5)
        surface = QPixmap(520, 120)
        surface.fill(0xFFFFFFFF)
        painter = QPainter(surface)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        _editor(1.0, 1.0, True)._draw_text_block(painter, _block(), show_selection=False)
        painter.end()
        self.assertTrue(np.array_equal(exported, _gray(surface.toImage())))


class WheelTests(unittest.TestCase):
    def _event(self, delta, modifiers=Qt.KeyboardModifier.NoModifier):
        return SimpleNamespace(modifiers=lambda: modifiers, angleDelta=lambda: QPoint(0, delta))

    def _window(self, tool, editing=True):
        window = SimpleNamespace(
            zoom_factor=1.0, mask_edit_mode=editing, mask_tool_mode=tool, mask_brush_size=20,
        )
        window.update_display = lambda: None
        window.show_toast = lambda *args, **kwargs: None
        window.canvas = SimpleNamespace(update_brush_cursor=lambda: None)
        return window

    def test_ctrl_wheel_zooms_even_while_editing_masks(self):
        window = self._window("brush")
        MangaEditorPro.wheelEvent(window, self._event(120, Qt.KeyboardModifier.ControlModifier))
        self.assertAlmostEqual(window.zoom_factor, 1.1)
        self.assertEqual(window.mask_brush_size, 20)
        MangaEditorPro.wheelEvent(window, self._event(-120, Qt.KeyboardModifier.ControlModifier))
        self.assertAlmostEqual(window.zoom_factor, 0.99)

    def test_zoom_stays_within_its_limits(self):
        window = self._window("brush", editing=False)
        window.zoom_factor = 3.9
        MangaEditorPro.wheelEvent(window, self._event(120, Qt.KeyboardModifier.ControlModifier))
        self.assertEqual(window.zoom_factor, 4.0)
        window.zoom_factor = 0.21
        MangaEditorPro.wheelEvent(window, self._event(-120, Qt.KeyboardModifier.ControlModifier))
        self.assertEqual(window.zoom_factor, 0.2)

    def test_plain_wheel_resizes_the_brush_only_with_the_brush_tool(self):
        window = self._window("brush")
        MangaEditorPro.wheelEvent(window, self._event(120))
        self.assertEqual(window.mask_brush_size, 25)
        MangaEditorPro.wheelEvent(window, self._event(-120))
        MangaEditorPro.wheelEvent(window, self._event(-120))
        self.assertEqual(window.mask_brush_size, 15)
        for tool in ("rect", "pen", "fill", "move", "resize"):
            other = self._window(tool)
            MangaEditorPro.wheelEvent(other, self._event(120))
            self.assertEqual(other.mask_brush_size, 20, tool)
            self.assertEqual(other.zoom_factor, 1.0, tool)

    def test_the_window_only_takes_the_wheel_when_it_has_a_use_for_it(self):
        none, ctrl = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
        self.assertTrue(MangaEditorPro._wheel_is_ours(self._window("brush"), none))
        self.assertTrue(MangaEditorPro._wheel_is_ours(self._window("move"), ctrl))
        self.assertFalse(MangaEditorPro._wheel_is_ours(self._window("move"), none))  # scrolls the page
        self.assertFalse(MangaEditorPro._wheel_is_ours(self._window("brush", editing=False), none))

    def test_scrolling_does_not_turn_the_page_while_editing_masks(self):
        window = SimpleNamespace(mask_edit_mode=True, current_image_index=0, image_paths=["a", "b"])
        window.thumbnail_panel = SimpleNamespace(select_image=lambda index: self.fail("page turned"))
        MangaEditorPro._on_scroll_page_requested(window, 1)


class PreviewRatioTests(unittest.TestCase):
    def test_the_preview_uses_the_screen_ratio_but_not_beyond_the_memory_limit(self):
        window = SimpleNamespace(devicePixelRatioF=lambda: 1.5)
        self.assertEqual(MangaEditorPro._preview_device_ratio(window, 1000, 1500), 1.5)
        self.assertLess(MangaEditorPro._preview_device_ratio(window, 6000, 8000), 1.5)
        self.assertGreaterEqual(MangaEditorPro._preview_device_ratio(window, 6000, 8000), 1.0)
        window.devicePixelRatioF = lambda: 1.0
        self.assertEqual(MangaEditorPro._preview_device_ratio(window, 6000, 8000), 1.0)


if __name__ == "__main__":
    unittest.main()
