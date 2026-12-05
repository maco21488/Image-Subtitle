import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

_app = QApplication.instance() or QApplication([])


def _window(bitmap):
    stub = SimpleNamespace(
        mask_bitmap=bitmap, image_path="page.png", undo_stack=[], redo_stack=[],
        mask_edit_mode=True, _mask_session_dirty=False, update_display=mock.Mock(),
        ocr_blocks=[], image_ocr_data={}, image_paths=[],
    )
    stub._encode_mask_snapshot = lambda: MangaEditorPro._encode_mask_snapshot(stub)
    return stub


class MaskUndoTests(unittest.TestCase):
    def test_undo_and_redo_restore_the_bitmap(self):
        stub = _window(np.zeros((20, 30), np.uint8))
        MangaEditorPro.save_mask_undo(stub)
        stub.mask_bitmap[5:10, 5:10] = 255

        MangaEditorPro._restore_history(stub, stub.undo_stack, stub.redo_stack)
        self.assertEqual(int(stub.mask_bitmap.sum()), 0)
        self.assertEqual(len(stub.redo_stack), 1)

        MangaEditorPro._restore_history(stub, stub.redo_stack, stub.undo_stack)
        self.assertEqual(int(stub.mask_bitmap.sum()), 25 * 255)

    def test_purge_drops_bitmap_snapshots_only(self):
        stub = _window(np.zeros((8, 8), np.uint8))
        MangaEditorPro.save_mask_undo(stub)
        stub.undo_stack.append({"image_path": "page.png", "blocks": []})
        MangaEditorPro._purge_mask_history(stub)
        self.assertEqual(stub.undo_stack, [{"image_path": "page.png", "blocks": []}])
        self.assertFalse(stub._mask_session_dirty)


class WarpRoutingTests(unittest.TestCase):
    def _draw(self, editing=None, **attrs):
        block = TextBlock(QRectF(0, 0, 100, 50), "abc")
        block.background_transparent = True
        for name, value in attrs.items():
            setattr(block, name, value)
        stub = SimpleNamespace(
            display_lang_index=0,
            perspective_warp_mode=False,
            _display_text_for_block=lambda b: b.text,
            _inline_document=lambda b: editing,
            _block_is_vertical=lambda b: b.get_vertical_text(0),
            _draw_plain_text_content=mock.Mock(),
            _draw_rich_text_content=mock.Mock(),
            _draw_effect_text=mock.Mock(),
            _draw_document_text=mock.Mock(),
        )
        image = QImage(120, 70, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        try:
            MangaEditorPro._draw_text_block(stub, painter, block)
        finally:
            painter.end()  # a QPainter left open on a freed image aborts the whole test process
        return stub

    def test_plain_text_uses_the_document_renderer(self):
        stub = self._draw()
        stub._draw_plain_text_content.assert_called_once()
        stub._draw_effect_text.assert_not_called()

    def test_perspective_forces_the_path_renderer_even_with_rich_text(self):
        stub = self._draw(perspective_enabled=True, html_text={0: "<p>abc</p>"})
        stub._draw_effect_text.assert_called_once()
        stub._draw_rich_text_content.assert_not_called()

    def test_warp_type_forces_the_path_renderer_even_with_rich_text(self):
        stub = self._draw(warp_type="arc", html_text={0: "<p>abc</p>"})
        stub._draw_effect_text.assert_called_once()
        stub._draw_rich_text_content.assert_not_called()

    def test_warped_perspective_and_vertical_boxes_are_drawn_plainly_while_edited(self):
        for attrs in ({"warp_type": "arc"}, {"perspective_enabled": True}, {"vertical_text": True}):
            document = object()
            stub = self._draw(editing=(document, True, (1, "", 0)), **attrs)
            stub._draw_document_text.assert_called_once()
            self.assertIs(stub._draw_document_text.call_args.args[2], document)
            stub._draw_effect_text.assert_not_called()


class PerspectiveToggleTests(unittest.TestCase):
    def _stub(self, selected):
        block = TextBlock(QRectF(0, 0, 10, 10), "a")
        block.selected = selected
        return SimpleNamespace(
            perspective_warp_mode=False, mask_edit_mode=False, ocr_blocks=[block],
            show_toast=mock.Mock(), update_display=mock.Mock(), save_undo=mock.Mock(),
            _sync_perspective_mode_to_selection=mock.Mock(),
            ribbon=SimpleNamespace(perspective_btn=mock.Mock()),
        ), block

    def test_enabling_needs_a_selected_textbox(self):
        stub, _ = self._stub(selected=False)
        MangaEditorPro.set_perspective_warp_mode(stub, True)
        self.assertFalse(stub.perspective_warp_mode)
        stub.ribbon.perspective_btn.setChecked.assert_called_with(False)

    def test_enable_then_reset(self):
        stub, block = self._stub(selected=True)
        MangaEditorPro.set_perspective_warp_mode(stub, True)
        self.assertTrue(stub.perspective_warp_mode)
        block.perspective_enabled = True
        block.perspective_corners = [[0.1, 0.1], [1, 0], [1, 1], [0, 1]]
        MangaEditorPro.reset_perspective_selected(stub)
        self.assertFalse(block.perspective_enabled)
        self.assertEqual(block.perspective_corners[0], [0.0, 0.0])


class PerspectiveEdgeHandleTests(unittest.TestCase):
    def _stub(self):
        block = TextBlock(QRectF(100, 100, 200, 100), "a")
        block.selected = True
        stub = SimpleNamespace(perspective_warp_mode=True, ocr_blocks=[block], boxes_interactive=lambda: True)
        stub._block_transform = lambda b: MangaEditorPro._block_transform(stub, b)
        stub._block_perspective_quad = lambda b, apply_rotation=False: MangaEditorPro._block_perspective_quad(
            stub, b, apply_rotation)
        stub._perspective_handle_points = lambda b, apply_rotation=True: MangaEditorPro._perspective_handle_points(
            stub, b, apply_rotation)
        return stub, block

    def test_edge_midpoint_is_hit_and_drags_both_corners(self):
        from PyQt6.QtCore import QPointF

        stub, block = self._stub()
        hit, index = MangaEditorPro.hit_test_perspective_handle(stub, QPointF(200, 100), radius=6)
        self.assertIs(hit, block)
        self.assertEqual(index, 4)  # top edge

        MangaEditorPro._drag_block_perspective_handle(
            stub, block, 4, UNIT, QPointF(200, 100), QPointF(220, 70),
        )
        self.assertEqual(block.perspective_corners[0], [0.1, -0.3])
        self.assertEqual(block.perspective_corners[1], [1.1, -0.3])
        self.assertEqual(block.perspective_corners[2], [1, 1])
        self.assertTrue(block.perspective_enabled)

    def test_corner_wins_over_edge_handle(self):
        from PyQt6.QtCore import QPointF

        stub, block = self._stub()
        _, index = MangaEditorPro.hit_test_perspective_handle(stub, QPointF(100, 100), radius=6)
        self.assertEqual(index, 0)

    def _drag(self, handle, to, **modifiers):
        from PyQt6.QtCore import QPointF

        stub, block = self._stub()
        start = {0: (100, 100), 2: (300, 200), 4: (200, 100)}[handle]
        MangaEditorPro._drag_block_perspective_handle(
            stub, block, handle, UNIT, QPointF(*start), QPointF(*to), **modifiers,
        )
        return block.perspective_corners

    def test_shift_locks_to_the_dominant_axis(self):
        corners = self._drag(0, (130, 110), shift=True)
        self.assertAlmostEqual(corners[0][0], 0.15)
        self.assertAlmostEqual(corners[0][1], 0.0)

    def test_ctrl_scales_from_the_centre(self):
        corners = self._drag(0, (80, 90), ctrl=True)
        # Top-left moved by (-0.1, -0.1): every corner grows by the same factor about the centre.
        self.assertAlmostEqual(corners[0][0], -0.1)
        self.assertAlmostEqual(corners[2][0], 1.1)
        self.assertAlmostEqual(corners[2][1], 1.1)

    def test_ctrl_shift_scales_from_the_centre_on_one_axis(self):
        corners = self._drag(0, (80, 95), ctrl=True, shift=True)
        self.assertAlmostEqual(corners[0][0], -0.1)
        self.assertAlmostEqual(corners[2][0], 1.1)
        self.assertAlmostEqual(corners[0][1], 0.0)
        self.assertAlmostEqual(corners[2][1], 1.0)

    def test_ctrl_on_an_edge_moves_the_opposite_edge_the_other_way(self):
        corners = self._drag(4, (200, 80), ctrl=True)
        self.assertAlmostEqual(corners[0][1], -0.2)
        self.assertAlmostEqual(corners[2][1], 1.2)


class PerspectiveBilinearTests(unittest.TestCase):
    def test_horizontal_pull_never_moves_text_vertically(self):
        block = TextBlock(QRectF(0, 0, 40, 400), "a")
        block.perspective_enabled = True
        block.perspective_corners = [[0, 0], [2.0, 0], [1, 1], [0, 1]]
        stub = SimpleNamespace(warp_type="none")
        stub._block_perspective_quad = lambda b, apply_rotation=False: MangaEditorPro._block_perspective_quad(
            stub, b, apply_rotation)
        from PyQt6.QtGui import QPainterPath

        path = QPainterPath()
        path.moveTo(20, 200)
        path.lineTo(10, 300)
        warped = MangaEditorPro._apply_text_warp(stub, path, block)
        self.assertAlmostEqual(warped.elementAt(0).y, 200.0)
        self.assertAlmostEqual(warped.elementAt(1).y, 300.0)


class WrapTextTests(unittest.TestCase):
    def test_words_wider_than_the_box_do_not_add_a_blank_first_line(self):
        metrics = SimpleNamespace(horizontalAdvance=lambda text: 10 * len(text))
        self.assertEqual(MangaEditorPro._wrap_text(None, "HIEP SI GIAY I", metrics, 30), ["HIEP", "SI", "GIAY", "I"])


class LayerRenderingTests(unittest.TestCase):
    def _block(self, rect, color):
        block = TextBlock(QRectF(*rect), "a")
        block.mask_rects = [[rect[0], rect[1], rect[2], rect[3]]]
        block.mask_polygons = []
        block.mask_fill_color = color
        return block

    def _paint(self, blocks):
        image = QImage(40, 40, QImage.Format.Format_ARGB32)
        image.fill(0xFF000000)
        painter = QPainter(image)
        drawn = set()
        for block in blocks:
            MangaEditorPro._draw_block_mask(None, painter, block, drawn)
        painter.end()
        return image

    def test_later_mask_covers_the_earlier_one(self):
        lower = self._block((0, 0, 30, 30), "#FF0000")
        upper = self._block((10, 10, 30, 30), "#00FF00")
        image = self._paint([lower, upper])
        self.assertEqual(image.pixelColor(5, 5).name(), "#ff0000")
        self.assertEqual(image.pixelColor(20, 20).name(), "#00ff00")
        image = self._paint([upper, lower])
        self.assertEqual(image.pixelColor(20, 20).name(), "#ff0000")

    def test_transparent_mask_paints_nothing(self):
        block = self._block((0, 0, 30, 30), "transparent")
        self.assertEqual(self._paint([block]).pixelColor(5, 5).name(), "#000000")


class TabRestoreTests(unittest.TestCase):
    def _ribbon(self):
        from PyQt6.QtWidgets import QTabWidget, QWidget
        from manga_editor.ribbon import RibbonWidget

        tabs = QTabWidget()
        for name in ("home", "text", "mask"):
            tabs.addTab(QWidget(), name)
        tabs.edit_tab_index = 1
        tabs._tab_before_selection = None
        tabs._auto_switching = False
        tabs.currentChanged.connect(lambda i: RibbonWidget._on_current_tab_changed(tabs, i))
        return tabs, RibbonWidget

    def test_deselect_returns_to_the_previous_tab(self):
        tabs, Ribbon = self._ribbon()
        tabs.setCurrentIndex(2)
        Ribbon.switch_to_edit_tab(tabs)
        Ribbon.switch_to_edit_tab(tabs)  # a second click must not overwrite the saved tab
        self.assertEqual(tabs.currentIndex(), 1)
        Ribbon.restore_tab_after_deselect(tabs)
        self.assertEqual(tabs.currentIndex(), 2)

    def test_manual_tab_change_cancels_the_return(self):
        tabs, Ribbon = self._ribbon()
        tabs.setCurrentIndex(2)
        Ribbon.switch_to_edit_tab(tabs)
        tabs.setCurrentIndex(0)
        Ribbon.restore_tab_after_deselect(tabs)
        self.assertEqual(tabs.currentIndex(), 0)


UNIT = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]


if __name__ == "__main__":
    unittest.main()
