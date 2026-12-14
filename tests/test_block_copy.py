import os
import types
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])

METHODS = (
    "_copy_source", "_clone_for_scope", "_clone_blocks", "_insert_clones", "copy_selection", "paste_selection",
    "duplicate_selection", "_block_has_mask", "_mask_region_bounds", "_translate_block_mask", "fill_mask_at",
    "get_selected_blocks", "_nudge_selected_blocks", "_sync_masks_from", "_apply_group_translate",
)


def masked_block(x=100, y=100, text="hello", mask=(80, 80, 120, 80)):
    block = TextBlock(QRectF(x, y, 60, 30), text)
    block.translations = ["xin chao"]
    mx, my, mw, mh = mask
    block.mask_rects = [[mx, my, mw, mh]]
    block.mask_polygons = [[[mx, my], [mx + mw, my], [mx + mw, my + mh], [mx, my + mh]]]
    return block


def window(blocks, scope="both", path="page1.png"):
    win = SimpleNamespace(
        ocr_blocks=blocks, image_path=path, image_ocr_data={path: blocks}, image_paths=[path, "page2.png"],
        pixmap=SimpleNamespace(width=lambda: 1000, height=lambda: 1000), move_scope_mode=scope,
        mask_edit_mode=False, selected_mask_blocks=[], mask_bitmap=None, _inpaint_cache=None, _block_clipboard=None,
        save_undo=mock.Mock(), show_toast=mock.Mock(), update_display=mock.Mock(),
        block_list_panel=mock.Mock(), on_canvas_selection_changed=mock.Mock(),
        _assign_page_ids=mock.Mock(), _build_mask_bitmap=mock.Mock(),
    )
    for name in METHODS:
        setattr(win, name, types.MethodType(getattr(MangaEditorPro, name), win))
    return win


class CopyPasteTests(unittest.TestCase):
    def test_both_copies_text_and_mask_a_little_down_and_right(self):
        original = masked_block()
        original.selected = True
        win = window([original], "both")
        win.copy_selection()
        win.paste_selection()

        self.assertEqual(len(win.ocr_blocks), 2)
        pasted = win.ocr_blocks[1]
        self.assertEqual((pasted.text, pasted.translations), ("hello", ["xin chao"]))
        self.assertEqual((pasted.rect.x(), pasted.rect.y()), (120, 120))
        self.assertEqual(pasted.mask_rects, [[100, 100, 120, 80]])
        self.assertEqual(pasted.mask_polygons[0][0], [100, 100])
        self.assertEqual(original.mask_rects, [[80, 80, 120, 80]])  # the source is untouched
        self.assertTrue(pasted.selected and not original.selected)
        win.save_undo.assert_called_once()

    def test_each_paste_moves_further_and_another_page_starts_in_place(self):
        original = masked_block()
        original.selected = True
        win = window([original], "textbox")
        win.copy_selection()
        win.paste_selection()
        win.paste_selection()
        self.assertEqual([b.rect.x() for b in win.ocr_blocks], [100, 120, 140])

        other = window([], "textbox", path="page2.png")
        other._block_clipboard = win._block_clipboard
        other.paste_selection()
        self.assertEqual(other.ocr_blocks[0].rect.x(), 100)

    def test_textbox_scope_leaves_the_mask_behind(self):
        original = masked_block()
        original.selected = True
        win = window([original], "textbox")
        win.copy_selection()
        win.paste_selection()
        pasted = win.ocr_blocks[1]
        self.assertEqual(pasted.text, "hello")
        self.assertEqual((pasted.mask_rects, pasted.mask_polygons), ([], []))

    def test_mask_scope_copies_only_the_mask_once_per_shared_mask(self):
        first, second = masked_block(text="a"), masked_block(text="b")
        first.selected = second.selected = True
        win = window([first, second], "mask")
        win.copy_selection()
        win.paste_selection()
        self.assertEqual(len(win.ocr_blocks), 3)
        pasted = win.ocr_blocks[2]
        self.assertEqual((pasted.text, pasted.translations), ("", []))
        self.assertEqual(pasted.mask_rects, [[100, 100, 120, 80]])
        self.assertEqual(pasted.rect, QRectF(100, 100, 120, 80))

    def test_mask_scope_skips_boxes_without_a_mask(self):
        plain = TextBlock(QRectF(0, 0, 50, 20), "no mask")
        plain.selected = True
        win = window([plain], "mask")
        win.copy_selection()
        win.paste_selection()
        self.assertEqual(len(win.ocr_blocks), 1)
        win.show_toast.assert_called()

    def test_copy_needs_a_selection(self):
        win = window([masked_block()], "both")
        self.assertFalse(win.copy_selection())
        self.assertFalse(win.paste_selection())

    def test_editing_masks_always_copies_masks_only(self):
        original = masked_block()
        win = window([original], "textbox")
        win.mask_edit_mode = True
        win.mask_bitmap = np.zeros((10, 10), np.uint8)
        win.selected_mask_blocks = [original]
        win.copy_selection()
        win.paste_selection()
        pasted = win.ocr_blocks[1]
        self.assertEqual(pasted.text, "")
        self.assertEqual(win.selected_mask_blocks, [pasted])
        win._build_mask_bitmap.assert_called()

    def test_ctrl_drag_duplicates_in_place_and_selects_the_copies(self):
        first, second = masked_block(text="a"), masked_block(x=300, text="b", mask=(280, 80, 100, 80))
        first.selected = second.selected = True
        win = window([first, second], "both")
        by_source = win.duplicate_selection()
        self.assertEqual(len(win.ocr_blocks), 4)
        clone = by_source[id(first)]
        self.assertEqual((clone.rect, clone.text), (first.rect, "a"))
        self.assertTrue(clone.selected and not first.selected and not second.selected)

    def test_nothing_to_duplicate_returns_nothing(self):
        win = window([masked_block()], "both")
        self.assertEqual(win.duplicate_selection(), {})
        self.assertEqual(len(win.ocr_blocks), 1)


class MaskModeSelectionTests(unittest.TestCase):
    def test_bracket_keys_step_the_size_and_refresh_the_ribbon_at_once(self):
        first, second = masked_block(), masked_block(x=300)
        first.selected = second.selected = True
        first.set_font_size(1, 20)
        second.set_font_size(1, 30)
        win = SimpleNamespace(
            ocr_blocks=[first, second, masked_block(x=600)], display_lang_index=1, save_undo=mock.Mock(),
            ribbon=mock.Mock(), update_display=mock.Mock(),
        )
        MangaEditorPro._step_selected_font_size(win, 1)
        self.assertEqual([first.get_font_size(1), second.get_font_size(1)], [21, 31])
        self.assertEqual(win.ocr_blocks[2].get_font_size(1), 12)  # unselected boxes keep their size
        win.ribbon.update_from_selection.assert_called_once()
        MangaEditorPro._step_selected_font_size(win, -1)
        self.assertEqual([first.get_font_size(1), second.get_font_size(1)], [20, 30])

    def test_only_masks_count_while_editing_masks(self):
        text_selected, mask_selected = masked_block(), masked_block(x=300, mask=(280, 80, 100, 80))
        text_selected.selected = True
        win = window([text_selected, mask_selected])
        win.selected_mask_blocks = [mask_selected]
        win.mask_edit_mode = True
        self.assertEqual(win.get_selected_blocks(), [mask_selected])
        win.mask_edit_mode = False
        self.assertEqual(win.get_selected_blocks(), [text_selected, mask_selected])

    def test_picking_masks_does_not_jump_to_the_text_tab(self):
        selected = masked_block()
        selected.selected = True
        ribbon = mock.Mock()
        win = SimpleNamespace(
            ribbon=ribbon, ocr_blocks=[selected], mask_edit_mode=True, block_list_panel=mock.Mock(),
            update_display=mock.Mock(), _sync_perspective_mode_to_selection=mock.Mock(),
        )
        MangaEditorPro.on_canvas_selection_changed(win, switch_to_edit=True)
        ribbon.switch_to_edit_tab.assert_not_called()
        ribbon.restore_tab_after_deselect.assert_not_called()
        win.mask_edit_mode = False
        MangaEditorPro.on_canvas_selection_changed(win, switch_to_edit=True)
        ribbon.switch_to_edit_tab.assert_called_once()

    def test_arrow_keys_nudge_the_masks_only_while_editing_masks(self):
        block = masked_block()
        block.selected = True
        win = window([block], "textbox")
        win._nudge_selected_blocks(1, 2)
        self.assertEqual((block.rect.x(), block.mask_rects), (101, [[80, 80, 120, 80]]))
        win.mask_edit_mode = True
        win.selected_mask_blocks = [block]
        win._nudge_selected_blocks(1, 2)
        self.assertEqual((block.rect.x(), block.mask_rects), (101, [[81, 82, 120, 80]]))


class CtrlDragTests(unittest.TestCase):
    def setUp(self):
        from PyQt6.QtWidgets import QWidget
        from manga_editor.canvas import MangaCanvas

        host = QWidget()
        win = window([], "both")
        for name in ("get_selected_blocks", "_apply_group_translate", "_sync_masks_from"):
            setattr(host, name, types.MethodType(getattr(MangaEditorPro, name), host))
        for name, value in vars(win).items():
            setattr(host, name, value)
        for name in METHODS:
            setattr(host, name, types.MethodType(getattr(MangaEditorPro, name), host))
        host.pixmap = SimpleNamespace(width=lambda: 1000, height=lambda: 1000)
        host.perspective_warp_mode = False
        host.manual_btn = SimpleNamespace(isChecked=lambda: False)
        host.boxes_interactive = lambda: True
        host.zoom_factor = 1.0
        host._mask_painting = False
        host.mask_tool_mode = "brush"
        from PyQt6.QtCore import QPointF as Point
        host.canvas_preview_offset = Point(0, 0)
        self.host = host
        self.canvas = MangaCanvas(host)
        self.block = masked_block()
        self.block.selected = True
        host.ocr_blocks = [self.block]
        host.image_ocr_data = {"page1.png": host.ocr_blocks}

    def event(self, kind, x, y, ctrl):
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent

        modifiers = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
        buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
        return QMouseEvent(kind, QPointF(x, y), QPointF(x, y), Qt.MouseButton.LeftButton, buttons, modifiers)

    def drag(self, ctrl, dx=100, dy=100):
        from PyQt6.QtCore import QEvent

        self.canvas.mousePressEvent(self.event(QEvent.Type.MouseButtonPress, 130, 115, ctrl))
        self.canvas.mouseMoveEvent(self.event(QEvent.Type.MouseMove, 130 + dx // 2, 115 + dy // 2, ctrl))
        self.canvas.mouseMoveEvent(self.event(QEvent.Type.MouseMove, 130 + dx, 115 + dy, ctrl))
        self.canvas.mouseReleaseEvent(self.event(QEvent.Type.MouseButtonRelease, 130 + dx, 115 + dy, ctrl))

    def test_plain_drag_moves_without_copying(self):
        self.drag(ctrl=False)
        self.assertEqual(len(self.host.ocr_blocks), 1)
        self.assertEqual((self.block.rect.x(), self.block.rect.y()), (200, 200))

    def test_ctrl_drag_leaves_the_original_and_drops_a_copy_under_the_mouse(self):
        self.drag(ctrl=True)
        self.assertEqual(len(self.host.ocr_blocks), 2)
        copy_block = self.host.ocr_blocks[1]
        self.assertEqual((self.block.rect.x(), self.block.rect.y()), (100, 100))
        self.assertEqual((copy_block.rect.x(), copy_block.rect.y()), (200, 200))
        self.assertEqual(copy_block.mask_rects, [[180, 180, 120, 80]])
        self.assertTrue(copy_block.selected and not self.block.selected)

    def test_ctrl_click_without_dragging_still_deselects(self):
        self.drag(ctrl=True, dx=0, dy=0)
        self.assertEqual(len(self.host.ocr_blocks), 1)
        self.assertFalse(self.block.selected)

    def test_the_first_press_on_an_unselected_box_selects_it_and_a_long_drag_moves_it(self):
        self.block.selected = False
        self.drag(ctrl=False)
        self.assertTrue(self.block.selected)
        self.assertEqual((self.block.rect.x(), self.block.rect.y()), (200, 200))

    def test_a_click_on_an_unselected_box_selects_it_without_moving_it(self):
        self.block.selected = False
        self.drag(ctrl=False, dx=2, dy=2)
        self.assertTrue(self.block.selected)
        self.assertEqual((self.block.rect.x(), self.block.rect.y()), (100, 100))
    def test_a_click_with_a_little_jitter_does_not_move_the_box(self):
        self.drag(ctrl=False, dx=1, dy=1)
        self.assertEqual((self.block.rect.x(), self.block.rect.y()), (100, 100))

    def test_a_real_drag_keeps_the_distance_it_covered_before_the_threshold(self):
        self.drag(ctrl=False, dx=60, dy=0)
        self.assertEqual(self.block.rect.x(), 160)

    def test_right_click_menu_is_off_while_editing_masks(self):
        from PyQt6.QtCore import QPoint

        with mock.patch("manga_editor.canvas.QMenu") as menu:
            self.canvas.show_context_menu(QPoint(130, 115))
            menu.assert_called_once()
            menu.reset_mock()
            self.host.mask_edit_mode = True
            self.canvas.show_context_menu(QPoint(130, 115))
            menu.assert_not_called()

class FillToolTests(unittest.TestCase):
    def test_click_fills_the_closed_area_and_right_click_erases_it(self):
        import cv2

        page = np.full((300, 300, 3), 255, np.uint8)
        cv2.rectangle(page, (100, 100), (200, 200), (0, 0, 0), 3)
        win = window([], "both")
        win.pixmap = SimpleNamespace(cacheKey=lambda: 1, toImage=lambda: page)
        win.mask_bitmap = np.zeros((300, 300), np.uint8)
        win._fill_source = None
        win.save_mask_undo = mock.Mock()
        with mock.patch("manga_editor.main_window.qimage_to_bgr", lambda image: image):
            win.fill_mask_at(150, 150)
            self.assertEqual(win.mask_bitmap[150, 150], 255)
            self.assertEqual(win.mask_bitmap[20, 20], 0)
            self.assertEqual(win.mask_bitmap[102, 150], 0)  # pulled in from the outline
            win.fill_mask_at(150, 150, erase=True)
            self.assertEqual(int(win.mask_bitmap.sum()), 0)
            win.fill_mask_at(20, 20)  # the open page is not a closed area
            self.assertEqual(int(win.mask_bitmap.sum()), 0)
            win.show_toast.assert_called()


if __name__ == "__main__":
    unittest.main()
