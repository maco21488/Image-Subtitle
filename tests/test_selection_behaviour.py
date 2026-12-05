import os
import types
import unittest
from types import SimpleNamespace
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
