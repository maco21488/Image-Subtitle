import math
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, QSettings
from PyQt6.QtWidgets import QApplication

from manga_editor import auto_style, style_presets
from manga_editor.auto_style import CONVERSATION, NARRATE, SCREAM
from manga_editor.auto_style_dialog import SCOPE_ALL, SCOPE_PAGE, AutoStyleDialog, load_choice, save_choice
from manga_editor.models import TextBlock

APP = QApplication.instance() or QApplication([])

from manga_editor.main_window import MangaEditorPro  # noqa: E402

RECT = [[0, 0], [260, 0], [260, 120], [0, 120]]
OVAL = [[150 + 120 * math.cos(a / 40 * 2 * math.pi), 100 + 80 * math.sin(a / 40 * 2 * math.pi)] for a in range(40)]
SPIKY = [
    [300 + (150 if i % 2 == 0 else 80) * math.cos(math.pi * i / 8),
     300 + (150 if i % 2 == 0 else 80) * math.sin(math.pi * i / 8)]
    for i in range(16)
]


def block(outline, text="t"):
    result = TextBlock(QRectF(10, 10, 100, 50), text)
    result.mask_polygons = [outline]
    return result


class ChoiceTests(unittest.TestCase):
    def test_choice_round_trips_and_defaults_to_this_page(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(os.path.join(folder, "ui.ini"), QSettings.Format.IniFormat)
            self.assertEqual(load_choice(settings), ({NARRATE: "", CONVERSATION: "", SCREAM: ""}, SCOPE_PAGE))
            save_choice(settings, {NARRATE: "Caption", CONVERSATION: "Talk", SCREAM: ""}, SCOPE_ALL)
            settings.sync()
            mapping, scope = load_choice(settings)
            self.assertEqual((mapping[NARRATE], mapping[CONVERSATION], mapping[SCREAM], scope), ("Caption", "Talk", "", SCOPE_ALL))


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.counts = {
            SCOPE_PAGE: {NARRATE: 2, CONVERSATION: 5, SCREAM: 1, None: 3},
            SCOPE_ALL: {NARRATE: 20, CONVERSATION: 50, SCREAM: 10, None: 0},
        }

        def count_for_scope(scope):
            self.asked.append(scope)
            return self.counts[scope]

        self.styles = {"Caption": {}, "Talk": {}, "Shout": {}}
        self.dialog = AutoStyleDialog(self.styles, {NARRATE: "Caption", CONVERSATION: "", SCREAM: ""}, SCOPE_PAGE, count_for_scope)

    def test_shows_how_many_boxes_each_type_has_in_the_chosen_scope(self):
        self.assertEqual(self.dialog.count_labels[CONVERSATION].text(), "5 textbox")
        self.assertIn("3 textbox không phân loại", self.dialog.unknown_label.text())
        self.dialog.all_radio.setChecked(True)
        self.assertEqual(self.dialog.scope(), SCOPE_ALL)
        self.assertEqual(self.dialog.count_labels[CONVERSATION].text(), "50 textbox")
        self.assertEqual(self.dialog.unknown_label.text(), "")

    def test_apply_needs_at_least_one_style_and_reports_the_total(self):
        self.assertTrue(self.dialog.ok_button.isEnabled())
        self.assertIn("2 textbox", self.dialog.summary_label.text())
        self.dialog.combos[NARRATE].setCurrentIndex(0)
        self.assertFalse(self.dialog.ok_button.isEnabled())
        self.dialog.combos[SCREAM].setCurrentIndex(self.dialog.combos[SCREAM].findData("Shout"))
        self.assertTrue(self.dialog.ok_button.isEnabled())
        self.assertEqual(self.dialog.mapping(), {NARRATE: "", CONVERSATION: "", SCREAM: "Shout"})


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.settings = QSettings(os.path.join(self._dir.name, "ui.ini"), QSettings.Format.IniFormat)
        style_presets.save_styles(self.settings, {
            "Caption": {"font_family": "Arial", "text_color": "#112233"},
            "Shout": {"font_family": "Impact", "text_color": "#ff0000"},
        })
        self.page_a = [block(RECT), block(OVAL), block(SPIKY)]
        self.page_b = [block(OVAL), block(OVAL)]
        self.page_c = [block(RECT)]
        self.window = SimpleNamespace(
            settings=self.settings, image_path="a.png", ocr_blocks=self.page_a,
            image_paths=["a.png", "b.png", "c.png"],
            image_ocr_data={"a.png": self.page_a, "b.png": self.page_b, "c.png": self.page_c},
            display_lang_index=0, save_undo=Mock(), save_undo_pages=Mock(), update_display=Mock(),
            block_list_panel=Mock(), show_toast=Mock(),
        )
        self.window._project_text_pages = lambda: MangaEditorPro._project_text_pages(self.window)
        self.window._auto_style_pages = lambda scope: MangaEditorPro._auto_style_pages(self.window, scope)
        self.mapping = {NARRATE: "Caption", CONVERSATION: "", SCREAM: "Shout"}

    def test_this_page_only_styles_its_own_boxes_with_one_undo_step(self):
        done = MangaEditorPro.apply_auto_style(self.window, self.mapping, SCOPE_PAGE)
        self.assertEqual(done, 2)
        self.assertEqual([b.font_family for b in self.page_a], ["Arial", self.page_a[1].font_family, "Impact"])
        self.assertNotEqual(self.page_a[1].font_family, "Arial")  # the oval had no style chosen
        self.assertNotEqual(self.page_c[0].font_family, "Arial")  # another page is left alone
        self.window.save_undo.assert_called_once()
        self.window.save_undo_pages.assert_not_called()
        self.window.update_display.assert_called_once()

    def test_all_pages_styles_every_page_and_undoes_only_the_pages_that_change(self):
        done = MangaEditorPro.apply_auto_style(self.window, self.mapping, SCOPE_ALL)
        self.assertEqual(done, 3)
        self.assertEqual(self.page_c[0].font_family, "Arial")
        self.window.save_undo.assert_not_called()
        self.assertEqual(self.window.save_undo_pages.call_args.args[0], ["a.png", "c.png"])  # page b has only ovals

    def test_nothing_matching_changes_nothing(self):
        done = MangaEditorPro.apply_auto_style(self.window, {NARRATE: "", CONVERSATION: "", SCREAM: "Missing"}, SCOPE_ALL)
        self.assertEqual(done, 0)
        self.window.save_undo.assert_not_called()
        self.window.save_undo_pages.assert_not_called()
        self.window.show_toast.assert_called_once()

    def test_classification_matches_the_helper(self):
        groups = auto_style.classify_blocks(self.page_a)
        self.assertEqual([len(groups[NARRATE]), len(groups[CONVERSATION]), len(groups[SCREAM])], [1, 1, 1])


if __name__ == "__main__":
    unittest.main()
