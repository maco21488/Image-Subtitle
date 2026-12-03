import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QMessageBox

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock, clear_block_slot, move_block_slot


class TextSlotOperationTests(unittest.TestCase):
    def _block(self):
        block = TextBlock(QRectF(0, 0, 100, 40), "original")
        block.translations = ["translation one", "translation two"]
        block.html_text = {
            0: "<b>original</b>",
            1: "<i>translation one</i>",
            2: "<u>translation two</u>",
        }
        return block

    def test_clear_translation_removes_plain_and_rich_text(self):
        block = self._block()

        clear_block_slot(block, 1)

        self.assertEqual(block.translations, ["", "translation two"])
        self.assertNotIn(1, block.html_text)
        self.assertEqual(block.text, "original")

    def test_move_original_to_translation_overwrites_target_and_clears_source(self):
        block = self._block()

        move_block_slot(block, 0, 2)

        self.assertEqual(block.text, "")
        self.assertEqual(block.translations, ["translation one", "original"])
        self.assertNotIn(0, block.html_text)
        self.assertEqual(block.html_text[2], "<b>original</b>")

    def test_move_missing_translation_clears_destination(self):
        block = TextBlock(QRectF(0, 0, 100, 40), "original")

        move_block_slot(block, 2, 1)

        self.assertEqual(block.translations, ["", ""])
        self.assertEqual(block.text, "original")

    def _window_with_two_pages(self):
        current = self._block()
        other = self._block()
        window = SimpleNamespace(
            image_paths=["page-1.png", "page-2.png"],
            image_path="page-1.png",
            ocr_blocks=[current],
            image_ocr_data={"page-1.png": [current], "page-2.png": [other]},
            display_lang_index=1,
            save_undo=Mock(),
            save_undo_pages=Mock(),
            show_toast=Mock(),
            _refresh_after_text_slot_operation=Mock(),
            _set_display_language=Mock(),
            block_list_panel=Mock(),
            update_display=Mock(),
        )
        window._project_text_pages = lambda: MangaEditorPro._project_text_pages(window)
        return window, current, other

    @patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes)
    def test_clear_command_updates_every_page_in_one_undo_step(self, _question):
        window, current, other = self._window_with_two_pages()

        MangaEditorPro.clear_all_text_slot(window, 1)

        self.assertEqual(current.translations[0], "")
        self.assertEqual(other.translations[0], "")
        window.save_undo_pages.assert_called_once_with(["page-1.png", "page-2.png"])
        window._refresh_after_text_slot_operation.assert_called_once_with()

    @patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes)
    def test_move_command_updates_every_page_and_displays_target(self, _question):
        window, current, other = self._window_with_two_pages()

        MangaEditorPro.move_all_text_slot(window, 1, 2)

        for block in (current, other):
            self.assertEqual(block.translations, ["", "translation one"])
            self.assertNotIn(1, block.html_text)
            self.assertEqual(block.html_text[2], "<i>translation one</i>")
        window.save_undo_pages.assert_called_once_with(["page-1.png", "page-2.png"])
        window._set_display_language.assert_called_once_with(2)

    def test_upper_case_selected_changes_only_the_displayed_slot(self):
        window, current, other = self._window_with_two_pages()
        current.selected = True

        MangaEditorPro.change_text_case(window, "upper", "selected")

        self.assertEqual(current.translations, ["TRANSLATION ONE", "translation two"])
        self.assertEqual(current.text, "original")
        self.assertEqual(other.translations, ["translation one", "translation two"])
        self.assertNotIn(1, current.html_text)
        window.save_undo.assert_called_once()
        window.save_undo_pages.assert_not_called()
        window.update_display.assert_called_once()

    def test_lower_case_current_page_leaves_other_pages_unchanged(self):
        window, current, other = self._window_with_two_pages()
        current.translations[0] = "TRANSLATION ONE"
        other.translations[0] = "OTHER PAGE"

        MangaEditorPro.change_text_case(window, "lower", "page")

        self.assertEqual(current.translations[0], "translation one")
        self.assertEqual(other.translations[0], "OTHER PAGE")
        window.save_undo.assert_called_once()
        window.save_undo_pages.assert_not_called()

    @patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes)
    def test_proper_case_all_pages_uses_one_atomic_undo(self, _question):
        window, current, other = self._window_with_two_pages()
        current.translations[0] = "xin chào việt nam"
        other.translations[0] = "một ngày mới"

        MangaEditorPro.change_text_case(window, "proper", "all")

        self.assertEqual(current.translations[0], "Xin Chào Việt Nam")
        self.assertEqual(other.translations[0], "Một Ngày Mới")
        self.assertEqual(current.translations[1], "translation two")
        window.save_undo_pages.assert_called_once_with(["page-1.png", "page-2.png"])
        window.save_undo.assert_not_called()

    def test_case_conversion_with_no_changes_does_not_create_undo(self):
        window, current, _ = self._window_with_two_pages()
        current.translations[0] = "ALREADY UPPER"

        MangaEditorPro.change_text_case(window, "upper", "page")

        window.save_undo.assert_not_called()
        window.save_undo_pages.assert_not_called()


if __name__ == "__main__":
    unittest.main()