import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from manga_editor.block_list_panel import BlockListPanel
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])


class BlockListEditingTests(unittest.TestCase):
    def make_window_stub(self, blocks):
        window = type("WindowStub", (), {})()
        window.ocr_blocks = blocks
        window.image_path = "page.png"
        window.image_ocr_data = {"page.png": blocks}
        window.save_undo = Mock()
        window._set_display_language = Mock()
        window.on_block_text_changed = MangaEditorPro.on_block_text_changed.__get__(window)
        return window

    def test_editing_original_updates_model_undo_and_visible_canvas_slot(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "old original")
        block.translations = ["translation one", "translation two"]
        block.html_text = {0: "<p>stale original HTML</p>"}
        window = self.make_window_stub([block])
        panel = BlockListPanel()
        panel.update_blocks([block])
        panel.text_changed.connect(window.on_block_text_changed)

        panel.tree.topLevelItem(0).setText(1, "new original")

        self.assertEqual(block.text, "new original")
        self.assertEqual(block.translations, ["translation one", "translation two"])
        self.assertNotIn(0, block.html_text)
        window.save_undo.assert_called_once()
        window._set_display_language.assert_called_once_with(0, update_ui=True)
        self.assertIs(window.image_ocr_data["page.png"][0], block)

    def test_editing_translation_two_updates_the_correct_slot_and_view(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "original")
        block.translations = ["translation one", "old translation two"]
        window = self.make_window_stub([block])
        panel = BlockListPanel()
        panel.update_blocks([block])
        panel.translation_index = 1
        panel.text_changed.connect(window.on_block_text_changed)

        panel.tree.topLevelItem(0).setText(2, "new translation two")

        self.assertEqual(block.text, "original")
        self.assertEqual(block.translations, ["translation one", "new translation two"])
        window._set_display_language.assert_called_once_with(2, update_ui=True)

    def test_bulk_paste_uses_the_same_model_update_path(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "original")
        block.translations = [""]
        window = self.make_window_stub([block])
        panel = BlockListPanel()
        panel.update_blocks([block])
        panel.text_changed.connect(window.on_block_text_changed)
        APP.clipboard().setText("pasted translation")

        panel.paste_all_texts()

        self.assertEqual(block.translations[0], "pasted translation")
        self.assertEqual(panel.tree.topLevelItem(0).text(2), "pasted translation")
        window.save_undo.assert_called_once()

    def test_rows_grow_to_show_wrapped_text_and_while_typing(self):
        short = TextBlock(QRectF(0, 0, 80, 40), "short")
        long_text = TextBlock(QRectF(0, 0, 80, 40), "word " * 120)
        panel = BlockListPanel()
        panel.resize(420, 600)
        panel.show()
        panel.update_blocks([short, long_text])
        APP.processEvents()

        tree = panel.tree
        short_height = tree.rowHeight(tree.indexFromItem(tree.topLevelItem(0)))
        long_height = tree.rowHeight(tree.indexFromItem(tree.topLevelItem(1)))
        self.assertGreater(long_height, short_height * 4)

        index = tree.indexFromItem(tree.topLevelItem(0), 2)
        tree.edit(index)
        editor = tree.itemDelegate()._editors[(0, 2)]
        editor.setPlainText("word " * 120)
        APP.processEvents()
        self.assertGreater(tree.rowHeight(tree.indexFromItem(tree.topLevelItem(0))), short_height * 4)
        self.assertGreaterEqual(editor.height(), editor.document().size().height())
        panel.close()

    def test_canvas_skips_the_block_being_edited_inline(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "text")
        visible_editor = type("EditorStub", (), {
            "block": block, "isVisible": lambda self: True, "is_closed": lambda self: False,
        })()
        other_editor = type("EditorStub", (), {
            "block": TextBlock(QRectF(0, 0, 80, 40), "other"),
            "isVisible": lambda self: True,
            "is_closed": lambda self: False,
        })()
        window = type("WindowStub", (), {"_inline_editor": visible_editor})()
        predicate = MangaEditorPro._is_inline_editing_block.__get__(window)

        self.assertTrue(predicate(block))
        window._inline_editor = other_editor
        self.assertFalse(predicate(block))
        window._inline_editor = None
        self.assertFalse(predicate(block))

    def test_plain_box_drops_its_html_on_commit_and_a_rich_one_keeps_it(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "original")
        block.html_text = {0: "<p>stale</p>"}

        def finish(rich):
            editor = type("EditorStub", (), {
                "display_lang_index": 0,
                "toPlainText": lambda self: "edited",
                "uses_rich_text": lambda self: rich,
            })()
            window = type("WindowStub", (), {})()
            window._inline_editor = editor
            window.display_lang_index = 0
            window.ocr_blocks = [block]
            window.save_undo = Mock()
            window.image_path = None
            window.update_display = Mock()
            window.block_list_panel = Mock()
            MangaEditorPro._on_inline_editing_finished(window, block, "<p>edited</p>")

        finish(True)
        self.assertEqual(block.html_text[0], "<p>edited</p>")
        finish(False)
        self.assertNotIn(0, block.html_text)

    def test_canvas_draws_the_block_being_edited_from_the_editor_document(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "text")
        document = object()
        editor = type("EditorStub", (), {
            "block": block, "display_lang_index": 0, "is_closed": lambda self: False,
            "render_document": lambda self: document, "uses_rich_text": lambda self: False,
            "render_key": lambda self: (3, "", 0),
        })()
        window = type("WindowStub", (), {})()
        window._inline_editor = editor
        window.display_lang_index = 0
        window._is_inline_editing_block = lambda b: MangaEditorPro._is_inline_editing_block(window, b)

        self.assertEqual(MangaEditorPro._inline_document(window, block), (document, False, (3, "", 0)))
        self.assertIsNone(MangaEditorPro._inline_document(window, TextBlock(QRectF(0, 0, 80, 40), "other")))
        window.display_lang_index = 1  # editing another language column than the one shown
        self.assertIsNone(MangaEditorPro._inline_document(window, block))

    def test_rich_text_follows_the_box_alignment_like_the_editor(self):
        block = TextBlock(QRectF(0, 0, 200, 80), "x")
        block.h_align = "center"
        window = type("WindowStub", (), {})()
        window._make_block_font = lambda b: QFont("Arial", 12)

        doc = MangaEditorPro._build_rich_text_doc(window, block, "<p>one</p><p>two</p>")
        self.assertEqual(doc.defaultTextOption().alignment(), Qt.AlignmentFlag.AlignCenter)

        block.h_align = "right"
        doc = MangaEditorPro._build_rich_text_doc(window, block, "<p>one</p>")
        self.assertEqual(doc.defaultTextOption().alignment(), Qt.AlignmentFlag.AlignRight)

    def test_inline_commit_uses_the_slot_the_editor_opened_for(self):
        block = TextBlock(QRectF(0, 0, 80, 40), "original")
        block.translations = ["translation one", "old translation two"]
        editor = type("EditorStub", (), {
            "display_lang_index": 2,
            "toPlainText": lambda self: "new translation two",
        })()
        window = type("WindowStub", (), {})()
        window._inline_editor = editor
        window.display_lang_index = 0
        window.ocr_blocks = [block]
        window.save_undo = Mock()
        window.image_path = None
        window.update_display = Mock()
        window.block_list_panel = Mock()

        MangaEditorPro._on_inline_editing_finished(window, block, "<p>new translation two</p>")

        self.assertEqual(block.text, "original")
        self.assertEqual(block.translations, ["translation one", "new translation two"])
        self.assertEqual(block.html_text[2], "<p>new translation two</p>")
        self.assertIsNone(window._inline_editor)
        window.save_undo.assert_called_once()


if __name__ == "__main__":
    unittest.main()
