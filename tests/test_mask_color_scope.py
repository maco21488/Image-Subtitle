import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock


class MaskColorScopeTests(unittest.TestCase):
    def _block(self, has_mask=True):
        block = TextBlock(QRectF(0, 0, 20, 20), "text")
        block.mask_rects = [[0, 0, 20, 20]] if has_mask else []
        return block

    def _window(self):
        current_mask = self._block()
        current_unmasked = self._block(has_mask=False)
        other_mask = self._block()
        window = SimpleNamespace(
            image_path="page-1.png",
            image_paths=["page-1.png", "page-2.png"],
            ocr_blocks=[current_mask, current_unmasked],
            image_ocr_data={
                "page-1.png": [current_mask, current_unmasked],
                "page-2.png": [other_mask],
            },
            selected_mask_blocks=[current_mask],
            _inpaint_cache=("stale",),
            save_undo=Mock(),
            save_undo_pages=Mock(),
            update_display=Mock(),
            show_toast=Mock(),
        )
        window._block_has_mask = lambda block: MangaEditorPro._block_has_mask(window, block)
        window._project_text_pages = lambda: MangaEditorPro._project_text_pages(window)
        return window, current_mask, current_unmasked, other_mask

    @patch("manga_editor.main_window.QColorDialog.getColor", return_value=QColor("#123456"))
    def test_selected_scope_only_updates_selected_mask(self, _get_color):
        window, current_mask, current_unmasked, other_mask = self._window()

        MangaEditorPro.apply_mask_color_scope(window, "selected")

        self.assertEqual(current_mask.mask_fill_color, "#123456")
        self.assertEqual(current_unmasked.mask_fill_color, "#FFFFFF")
        self.assertEqual(other_mask.mask_fill_color, "#FFFFFF")
        window.save_undo.assert_called_once_with()
        self.assertIsNone(window._inpaint_cache)
        window.update_display.assert_called_once_with()

    @patch("manga_editor.main_window.QColorDialog.getColor", return_value=QColor("#abcdef"))
    def test_page_scope_updates_only_masks_on_current_page(self, _get_color):
        window, current_mask, current_unmasked, other_mask = self._window()

        MangaEditorPro.apply_mask_color_scope(window, "page")

        self.assertEqual(current_mask.mask_fill_color, "#abcdef")
        self.assertEqual(current_unmasked.mask_fill_color, "#FFFFFF")
        self.assertEqual(other_mask.mask_fill_color, "#FFFFFF")
        window.save_undo.assert_called_once_with()

    @patch("manga_editor.main_window.QColorDialog.getColor", return_value=QColor("#fedcba"))
    def test_all_scope_updates_masks_on_every_page_with_atomic_undo(self, _get_color):
        window, current_mask, current_unmasked, other_mask = self._window()

        MangaEditorPro.apply_mask_color_scope(window, "all")

        self.assertEqual(current_mask.mask_fill_color, "#fedcba")
        self.assertEqual(current_unmasked.mask_fill_color, "#FFFFFF")
        self.assertEqual(other_mask.mask_fill_color, "#fedcba")
        window.save_undo_pages.assert_called_once_with(["page-1.png", "page-2.png"])
        window.save_undo.assert_not_called()

    @patch("manga_editor.main_window.QColorDialog.getColor", return_value=QColor())
    def test_cancel_does_not_change_data_or_create_undo(self, _get_color):
        window, current_mask, _, _ = self._window()

        MangaEditorPro.apply_mask_color_scope(window, "selected")

        self.assertEqual(current_mask.mask_fill_color, "#FFFFFF")
        window.save_undo.assert_not_called()
        window.save_undo_pages.assert_not_called()
        window.update_display.assert_not_called()

    @patch(
        "manga_editor.main_window.QColorDialog.getColor",
        return_value=QColor(0, 0, 0, 0),
    )
    def test_zero_alpha_selection_sets_transparent_mask(self, _get_color):
        window, current_mask, _, _ = self._window()

        MangaEditorPro.apply_mask_color_scope(window, "selected")

        self.assertEqual(current_mask.mask_fill_color, "transparent")
        window.save_undo.assert_called_once_with()

    def test_transparent_mask_survives_project_round_trip(self):
        block = self._block()
        block.mask_fill_color = "transparent"

        restored = TextBlock.from_dict(block.to_dict())

        self.assertEqual(restored.mask_fill_color, "transparent")


if __name__ == "__main__":
    unittest.main()