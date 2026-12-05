import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication

from manga_editor import builtin_fonts, font_library
from manga_editor.block_text import BlockTextRenderer, refresh_installed_families
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])


def fake_window():
    window = SimpleNamespace(
        display_lang_index=0,
        ocr_blocks=[],
        _effective_font_family=lambda family: family,
        _resize_html_text=lambda *args: "",
    )
    window._fit_text_document = lambda *a: MangaEditorPro._fit_text_document(window, *a)
    window._largest_fitting_font_size = lambda *a: MangaEditorPro._largest_fitting_font_size(window, *a)
    window._plan_mask_fit = lambda *a, **k: MangaEditorPro._plan_mask_fit(window, *a, **k)
    return window


class BuiltinFontTests(unittest.TestCase):
    def test_the_hl_comic_set_is_bundled_and_comic1_is_the_default(self):
        families = builtin_fonts.register_builtin_fonts()

        self.assertTrue({"hl-comic1unicode", "hl-comic2bnew", "hl-comic9-unicode", "hl-comicboom-unicode"} <= families)
        self.assertEqual(builtin_fonts.default_font_family(), "HL-Comic1unicode")
        self.assertEqual(TextBlock(QRectF(0, 0, 10, 10), "x").font_family, "HL-Comic1unicode")

    def test_only_the_comic_set_is_bundled(self):
        names = [n for n in os.listdir(builtin_fonts.builtin_fonts_dir()) if n.lower().endswith(builtin_fonts.FONT_EXTENSIONS)]

        self.assertTrue(names)
        self.assertTrue(all(n.lower().startswith(("hl-comic", "hlcomic")) for n in names), names)

    def test_a_missing_font_is_drawn_with_comic1_but_keeps_its_name(self):
        builtin_fonts.register_builtin_fonts()
        refresh_installed_families()
        block = TextBlock(QRectF(0, 0, 10, 10), "x")
        block.font_family = "Font Nobody Installed"

        self.assertEqual(BlockTextRenderer._effective_font_family(None, block.font_family), "HL-Comic1unicode")
        self.assertEqual(block.font_family, "Font Nobody Installed")

    def test_no_bundled_font_uses_fallback(self):
        with tempfile.TemporaryDirectory() as fonts_dir, \
                patch.object(builtin_fonts, "builtin_fonts_dir", return_value=fonts_dir), \
                patch.object(builtin_fonts, "_families", None), \
                patch.object(QFontDatabase, "families", return_value=["Arial"]):
            self.assertEqual(builtin_fonts.register_builtin_fonts(), set())
            self.assertEqual(builtin_fonts.default_font_family(), builtin_fonts.FALLBACK_FONT_FAMILY)

    def test_default_font_is_used_once_the_user_has_it(self):
        with patch.object(QFontDatabase, "families", return_value=[builtin_fonts.DEFAULT_FONT_FAMILY]):
            self.assertEqual(builtin_fonts.default_font_family(), builtin_fonts.DEFAULT_FONT_FAMILY)


class UserFontTests(unittest.TestCase):
    def setUp(self):
        windows_arial = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf")
        if not os.path.isfile(windows_arial):
            self.skipTest("arial.ttf not available")
        self.source = tempfile.mkdtemp()
        self.folder = os.path.join(tempfile.mkdtemp(), "user fonts")
        shutil.copy(windows_arial, self.source)
        self.arial = os.path.join(self.source, "arial.ttf")
        self.addCleanup(shutil.rmtree, self.source, ignore_errors=True)
        self.addCleanup(shutil.rmtree, os.path.dirname(self.folder), ignore_errors=True)

    def test_an_imported_font_is_copied_once_and_loaded_at_the_next_start(self):
        families, rejected = font_library.import_fonts([self.arial, self.arial], self.folder)

        self.assertEqual(rejected, [])
        self.assertIn("Arial", families)
        self.assertEqual(os.listdir(self.folder), ["arial.ttf"])
        self.assertIn("Arial", font_library.load_user_fonts(self.folder))

    def test_files_that_are_not_fonts_are_rejected_and_never_stored(self):
        notes = os.path.join(self.source, "notes.ttf")
        with open(notes, "w", encoding="utf-8") as handle:
            handle.write("not a font")
        other = os.path.join(self.source, "readme.txt")
        shutil.copy(self.arial, other)

        families, rejected = font_library.import_fonts([notes, other, os.path.join(self.source, "missing.ttf")], self.folder)

        self.assertEqual(families, [])
        self.assertEqual(rejected, ["notes.ttf", "readme.txt", "missing.ttf"])
        self.assertEqual(os.listdir(self.folder), [])

    def test_another_font_with_the_same_file_name_does_not_replace_the_first(self):
        font_library.import_fonts([self.arial], self.folder)
        with open(self.arial, "ab") as handle:
            handle.write(b"\0")  # still loads, but no longer identical

        font_library.import_fonts([self.arial], self.folder)

        self.assertEqual(len(os.listdir(self.folder)), 2)


class MissingFontTests(unittest.TestCase):
    def test_only_fonts_this_computer_lacks_are_reported(self):
        blocks = []
        for family in ("Arial", "arial", "HL-Comic1unicode", "", "Not A Font"):
            block = TextBlock(QRectF(0, 0, 10, 10), "x")
            block.font_family = family
            blocks.append(block)

        with patch.object(QFontDatabase, "families", return_value=["Arial", "Segoe UI"]):
            self.assertEqual(font_library.missing_font_families(blocks), ["HL-Comic1unicode", "Not A Font"])


class FitToMaskTests(unittest.TestCase):
    def _block(self, rect=(60, 40, 20, 10)):
        block = TextBlock(QRectF(*rect), "Hello world, this is a long line of text")
        block.mask_polygons = [[[0, 0], [200, 0], [200, 120], [0, 120]]]
        return block

    def test_ocr_result_is_sized_to_its_mask_in_every_slot(self):
        window = fake_window()
        block = self._block()
        MangaEditorPro._fit_blocks_to_mask(window, [block], (0,), all_slots=True)
        self.assertGreater(block.rect.width(), 100)
        self.assertGreater(block.get_font_size(0), 12)
        self.assertEqual([block.get_font_size(slot) for slot in range(3)], [block.get_font_size(0)] * 3)

    def test_translation_only_resizes_its_own_slot(self):
        window = fake_window()
        block = self._block()
        block.translations = ["Xin chao"]
        MangaEditorPro._fit_blocks_to_mask(window, [block], (1,))
        self.assertGreater(block.get_font_size(1), 12)
        self.assertEqual(block.get_font_size(0), 12)

    def test_without_a_mask_the_text_fits_the_textbox(self):
        window = fake_window()
        block = TextBlock(QRectF(0, 0, 300, 150), "Hello world")
        MangaEditorPro._fit_blocks_to_mask(window, [block], (0,), all_slots=True)
        self.assertEqual(block.rect, QRectF(0, 0, 300, 150))
        self.assertGreater(block.font_size, 12)


if __name__ == "__main__":
    unittest.main()
