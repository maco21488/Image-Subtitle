import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QStatusBar

from manga_editor.main_window import MangaEditorPro

_app = QApplication.instance() or QApplication([])


def make_window(page_count):
    window = SimpleNamespace(
        statusBar=QStatusBar(),
        image_paths=[f"p{index}.png" for index in range(page_count)],
        current_image_index=-1,
        thumbnail_panel=mock.Mock(),
    )

    def select_image(index):  # the real panel emits image_selected, which lands in on_image_selected
        window.current_image_index = index
        MangaEditorPro._sync_page_spin(window)

    window.thumbnail_panel.select_image.side_effect = select_image
    window._on_page_spin_changed = lambda value: MangaEditorPro._on_page_spin_changed(window, value)
    window.goto_page = lambda index: MangaEditorPro.goto_page(window, index)
    window._sync_page_spin = lambda: MangaEditorPro._sync_page_spin(window)
    MangaEditorPro._build_page_status_widgets(window)
    return window


class GotoPageTests(unittest.TestCase):
    def test_box_is_disabled_until_pages_are_open_then_shows_position_and_total(self):
        window = make_window(0)
        self.assertFalse(window.page_spin.isEnabled())

        window.image_paths = [f"p{index}.png" for index in range(12)]
        window.current_image_index = 3
        window._sync_page_spin()
        self.assertTrue(window.page_spin.isEnabled())
        self.assertEqual((window.page_spin.minimum(), window.page_spin.maximum()), (1, 12))
        self.assertEqual(window.page_spin.value(), 4)
        self.assertEqual(window.page_total_label.text(), "/ 12")

    def test_typing_a_page_selects_that_thumbnail(self):
        window = make_window(12)
        window.current_image_index = 0
        window._sync_page_spin()

        window.page_spin.setValue(9)

        window.thumbnail_panel.select_image.assert_called_once_with(8)
        self.assertEqual(window.current_image_index, 8)

    def test_syncing_the_box_does_not_trigger_a_jump(self):
        window = make_window(5)
        window.current_image_index = 2
        window._sync_page_spin()
        window.thumbnail_panel.select_image.assert_not_called()

    def test_goto_page_clamps_to_the_first_and_last_page(self):
        window = make_window(5)
        window.current_image_index = 2
        MangaEditorPro.goto_page(window, 99)
        self.assertEqual(window.current_image_index, 4)
        MangaEditorPro.goto_page(window, -3)
        self.assertEqual(window.current_image_index, 0)

    def test_widgets_sit_in_the_status_bar(self):
        window = make_window(3)
        self.assertTrue(window.statusBar.isAncestorOf(window.page_spin))
        self.assertTrue(window.statusBar.isAncestorOf(window.page_total_label))


if __name__ == "__main__":
    unittest.main()
