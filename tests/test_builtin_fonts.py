import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

from manga_editor import builtin_fonts
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.project_io import _is_default_windows_font, find_used_font_files, fonts_to_pack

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
    def test_every_hl_font_is_registered_and_comic1_is_the_default(self):
        families = builtin_fonts.register_builtin_fonts()
        files = [n for n in os.listdir(builtin_fonts.builtin_fonts_dir()) if n.lower().endswith(builtin_fonts.FONT_EXTENSIONS)]
        self.assertGreaterEqual(len(families), len(files) - 10)
        self.assertIn("hl-comic1unicode", families)
        self.assertEqual(TextBlock(QRectF(0, 0, 10, 10), "x").font_family, "HL-Comic1unicode")
        self.assertEqual(TextBlock.from_dict({"rect": [0, 0, 10, 10], "text": "x"}).font_family, "HL-Comic1unicode")
        self.assertEqual(builtin_fonts.default_font_family(), "HL-Comic1unicode")

    def test_built_in_fonts_are_never_packed_into_a_project(self):
        fonts_dir = tempfile.mkdtemp()
        try:
            source = os.path.join(builtin_fonts.builtin_fonts_dir(), "HL-Comic1_normal.ttf")
            shutil.copy(source, fonts_dir)
            block = TextBlock(QRectF(0, 0, 10, 10), "x")
            self.assertEqual(find_used_font_files([block], fonts_dir), [])
            self.assertEqual(fonts_to_pack([block], fonts_dir), {})
        finally:
            shutil.rmtree(fonts_dir, ignore_errors=True)

    def test_fonts_the_app_does_not_ship_are_still_packed(self):
        windows_arial = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf")
        if not os.path.isfile(windows_arial):
            self.skipTest("arial.ttf not available")
        fonts_dir = tempfile.mkdtemp()
        try:
            shutil.copy(windows_arial, fonts_dir)
            block = TextBlock(QRectF(0, 0, 10, 10), "x")
            block.font_family = "Arial"
            self.assertEqual([os.path.basename(p) for p in find_used_font_files([block], fonts_dir)], ["arial.ttf"])
        finally:
            shutil.rmtree(fonts_dir, ignore_errors=True)

    def test_only_the_windows_fonts_folder_counts_as_default(self):
        system = os.path.join("C:\\", "Windows", "Fonts")
        self.assertTrue(_is_default_windows_font(os.path.join(system, "arial.ttf"), system))
        self.assertFalse(_is_default_windows_font(os.path.join("C:\\", "Users", "x", "Fonts", "a.ttf"), system))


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
