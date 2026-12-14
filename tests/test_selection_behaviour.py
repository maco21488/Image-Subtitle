import os
import types
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])


def window(blocks):
    win = SimpleNamespace(
        ocr_blocks=blocks, mask_edit_mode=False, perspective_warp_mode=False, _perspective_auto=False,
        show_toast=mock.Mock(), update_display=mock.Mock(), block_list_panel=mock.Mock(),
        ribbon=mock.Mock(), selected_mask_blocks=[],
    )
    for name in (
        "select_all_textboxes", "on_canvas_selection_changed", "_sync_perspective_mode_to_selection",
        "set_perspective_warp_mode", "reset_perspective_selected", "_block_has_mask",
    ):
        setattr(win, name, types.MethodType(getattr(MangaEditorPro, name), win))
    win.save_undo = mock.Mock()
    return win


def block(perspective=False, selected=False):
    result = TextBlock(QRectF(0, 0, 50, 20), "t")
    result.perspective_enabled = perspective
    result.selected = selected
    return result


class SelectAllTests(unittest.TestCase):
    def test_ctrl_a_selects_every_box_and_switches_to_the_text_tab(self):
        blocks = [block(), block()]
        win = window(blocks)
        win.select_all_textboxes()
        self.assertTrue(all(b.selected for b in blocks))
        win.ribbon.update_from_selection.assert_called_once()  # font size shows blank when the sizes differ
        win.ribbon.switch_to_edit_tab.assert_called_once()

    def test_deselecting_everything_goes_back_to_the_previous_tab(self):
        blocks = [block(selected=True)]
        win = window(blocks)
        blocks[0].selected = False
        win.on_canvas_selection_changed(switch_to_edit=False)
        win.ribbon.restore_tab_after_deselect.assert_called_once()

    def test_in_mask_mode_ctrl_a_picks_masks_and_leaves_the_tab_alone(self):
        win = window([block()])
        win.mask_edit_mode = True
        win.select_all_textboxes()
        win.ribbon.switch_to_edit_tab.assert_not_called()


class PerspectiveIndicatorTests(unittest.TestCase):
    def test_picking_a_box_with_a_perspective_lights_the_button_without_a_toast(self):
        warped, plain = block(perspective=True), block()
        win = window([warped, plain])
        warped.selected = True
        win.on_canvas_selection_changed()
        self.assertTrue(win.perspective_warp_mode)
        win.show_toast.assert_not_called()

    def test_picking_a_plain_box_turns_a_button_that_lit_up_by_itself_off(self):
        warped, plain = block(perspective=True), block()
        win = window([warped, plain])
        warped.selected = True
        win.on_canvas_selection_changed()
        warped.selected, plain.selected = False, True
        win.on_canvas_selection_changed()
        self.assertFalse(win.perspective_warp_mode)

    def test_a_button_the_user_turned_on_stays_on_for_other_boxes(self):
        plain, other = block(selected=True), block()
        win = window([plain, other])
        win.set_perspective_warp_mode(True)  # Ctrl+T or the button
        plain.selected, other.selected = False, True
        win.on_canvas_selection_changed()
        self.assertTrue(win.perspective_warp_mode)

    def test_applying_turns_the_button_off_and_reselecting_the_box_lights_it_again(self):
        target = block(selected=True)
        win = window([target])
        win.set_perspective_warp_mode(True)
        target.perspective_enabled = True  # the drag applied it
        win.set_perspective_warp_mode(False, auto=True)  # what releasing the handle does
        self.assertFalse(win.perspective_warp_mode)
        win.on_canvas_selection_changed()
        self.assertTrue(win.perspective_warp_mode)

    def test_resetting_the_perspective_turns_an_automatic_button_off(self):
        target = block(perspective=True, selected=True)
        win = window([target])
        win.on_canvas_selection_changed()
        self.assertTrue(win.perspective_warp_mode)
        win.reset_perspective_selected()
        self.assertFalse(win.perspective_warp_mode)


class MaskToolSwitchTests(unittest.TestCase):
    def _stub(self, blocks):
        stub = SimpleNamespace(
            mask_bitmap=np.zeros((200, 300), np.uint8), ocr_blocks=blocks, image_path="p.png", image_ocr_data={},
            _inpaint_cache=None, _assign_page_ids=mock.Mock(), block_list_panel=mock.Mock(), pixmap=None,
            ocr_manager=mock.Mock(), _mask_target="text", _mask_session_dirty=False, undo_stack=[], redo_stack=[],
            save_undo=mock.Mock(), zoom_factor=1.0, show_masking=True, image_only_mode=False,
        )
        for name in (
            "_commit_mask_bitmap_edits", "_apply_mask_bitmap", "_purge_mask_history", "hit_test_mask_region",
            "masks_interactive", "_block_has_mask", "_mask_region_bounds", "resize_mask_by",
        ):
            setattr(stub, name, types.MethodType(getattr(MangaEditorPro, name), stub))
        stub.mask_edit_mode, stub.mask_tool_mode, stub.selected_mask_blocks = True, "brush", []
        stub.show_toast, stub.update_display = mock.Mock(), mock.Mock()
        stub.save_mask_undo = mock.Mock()
        return stub

    def test_a_stroke_just_painted_can_be_picked_once_the_move_tool_is_chosen(self):
        from PyQt6.QtCore import QPointF

        stub = self._stub([TextBlock(QRectF(10, 10, 40, 40), "a")])
        stub.mask_bitmap[100:140, 150:230] = 255
        stub._mask_session_dirty = True
        self.assertEqual(stub.hit_test_mask_region(QPointF(190, 120))[0], None)

        stub._commit_mask_bitmap_edits()

        block, corner = stub.hit_test_mask_region(QPointF(190, 120))
        self.assertIsNotNone(block)
        self.assertEqual(corner, -1)
        stub.save_undo.assert_called_once()
        self.assertFalse(stub._mask_session_dirty)

    def test_nothing_is_applied_when_no_stroke_was_painted(self):
        stub = self._stub([TextBlock(QRectF(10, 10, 40, 40), "a")])
        stub._commit_mask_bitmap_edits()
        stub.save_undo.assert_not_called()

    def test_expanding_and_shrinking_the_page_mask_by_pixels(self):
        stub = self._stub([])
        stub.mask_bitmap[80:120, 100:200] = 255
        before = int(stub.mask_bitmap.sum())

        stub.resize_mask_by(5)
        self.assertTrue(stub.mask_bitmap[76, 150] and not stub.mask_bitmap[70, 150])
        self.assertGreater(int(stub.mask_bitmap.sum()), before)
        self.assertTrue(stub._mask_session_dirty)
        stub.save_mask_undo.assert_called_once()

        stub.resize_mask_by(-5)
        self.assertEqual(int(stub.mask_bitmap.sum()), before)
        stub.resize_mask_by(-30)  # thicker than the stroke: it vanishes
        self.assertEqual(int(stub.mask_bitmap.sum()), 0)

    def test_the_selected_mask_alone_changes_with_the_move_tool(self):
        picked = TextBlock(QRectF(100, 80, 100, 40), "a")
        picked.mask_rects = [[100, 80, 100, 40]]
        picked.mask_polygons = [[[100, 80], [200, 80], [200, 120], [100, 120]]]
        other = TextBlock(QRectF(10, 150, 40, 30), "b")
        other.mask_rects = [[10, 150, 40, 30]]
        other.mask_polygons = [[[10, 150], [50, 150], [50, 180], [10, 180]]]
        stub = self._stub([picked, other])
        stub.mask_bitmap[80:120, 100:200] = 255
        stub.mask_bitmap[150:180, 10:50] = 255
        stub.mask_tool_mode = "move"
        stub.selected_mask_blocks = [picked]

        stub.resize_mask_by(4)

        self.assertTrue(stub.mask_bitmap[77, 150])
        self.assertFalse(stub.mask_bitmap[146, 30])  # the other mask is untouched
        self.assertEqual(max(p[1] for poly in picked.mask_polygons for p in poly), 123)  # applied to the block too
        self.assertEqual(max(p[1] for poly in other.mask_polygons for p in poly), 179)

    def test_nothing_happens_outside_the_mask_edit_mode(self):
        stub = self._stub([])
        stub.mask_bitmap[80:120, 100:200] = 255
        stub.mask_edit_mode = False
        stub.resize_mask_by(5)
        self.assertEqual(int(stub.mask_bitmap.sum()), 255 * 40 * 100)


if __name__ == "__main__":
    unittest.main()
