import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF, QSettings, QSize
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

from manga_editor import style_presets, translation_prompt
from manga_editor.models import TextBlock
from manga_editor.ribbon import RibbonWidget
from manga_editor.style_gallery import StyleEditDialog, StyleGalleryPopup, StyleTile
from test_ribbon_layout import _make_app

APP = QApplication.instance() or QApplication([])

LOUD = {
    "font_family": "HL-Comic1unicode", "font_size": 40, "font_bold": True, "text_color": "#ff0000",
    "has_outline": True, "outline_color": "#ffffff", "outline_thickness": 6, "apply_font_size": True, "hotkey": 2,
}
QUIET = {"font_family": "Arial", "font_size": 18, "text_color": "#222222", "apply_font_size": False, "hotkey": 1}
OLD = {"font_family": "Arial", "font_size": 22}  # saved before the options existed


def block():
    result = TextBlock(QRectF(0, 0, 100, 50), "text")
    result.set_font_size(1, 30)
    return result


class StylePresetLogicTests(unittest.TestCase):
    def test_a_style_sets_the_size_only_when_it_says_so(self):
        target = block()
        style_presets.apply_style_to_block(target, QUIET, 1)
        self.assertEqual((target.font_family, target.get_font_size(1)), ("Arial", 30))
        style_presets.apply_style_to_block(target, LOUD, 1)
        self.assertEqual((target.font_bold, target.get_font_size(1)), (True, 40))
        style_presets.apply_style_to_block(target, OLD, 1)
        self.assertEqual(target.get_font_size(1), 22)  # old styles keep setting the size

    def test_matching_ignores_the_size_of_styles_that_do_not_set_it(self):
        target = block()
        style_presets.apply_style_to_block(target, QUIET, 1)
        self.assertTrue(style_presets.style_matches_block(QUIET, target, 1))
        target.set_font_size(1, 99)
        self.assertTrue(style_presets.style_matches_block(QUIET, target, 1))
        style_presets.apply_style_to_block(target, LOUD, 1)
        target.set_font_size(1, 99)
        self.assertFalse(style_presets.style_matches_block(LOUD, target, 1))

    def test_hotkeys_are_unique_and_order_the_gallery(self):
        styles = {"zeta": dict(LOUD), "alpha": dict(OLD), "mid": dict(QUIET)}
        self.assertEqual(style_presets.ordered_names(styles), ["mid", "zeta", "alpha"])
        self.assertEqual(style_presets.style_for_hotkey(styles, 2), "zeta")
        style_presets.assign_hotkey(styles, "alpha", 2)
        self.assertEqual(style_presets.style_for_hotkey(styles, 2), "alpha")
        self.assertNotIn("hotkey", styles["zeta"])
        style_presets.assign_hotkey(styles, "alpha", None)
        self.assertIsNone(style_presets.style_for_hotkey(styles, 2))

    def test_update_from_selection_keeps_the_options(self):
        target = block()
        target.font_family, target.text_color = "Verdana", QColor("#00ff00")
        target.set_font_size(1, 55)
        updated = style_presets.updated_from_block(QUIET, target, 1)
        self.assertEqual((updated["font_family"], updated["text_color"]), ("Verdana", "#00ff00"))
        self.assertEqual((updated["apply_font_size"], updated["hotkey"], updated["font_size"]), (False, 1, 18))

    def test_description_lists_what_the_style_sets(self):
        text = "\n".join(style_presets.describe_style("Loud", LOUD))
        for expected in ("HL-Comic1unicode", "đậm", "40 pt", "#FF0000", "6 px", "Ctrl+2"):
            self.assertIn(expected, text)
        self.assertIn("tự động", "\n".join(style_presets.describe_style("Quiet", QUIET)))


class TranslationPromptTests(unittest.TestCase):
    def test_prompt_joins_tone_own_prompt_and_context(self):
        text = translation_prompt.compose_prompt("Use casual language.", "Call the hero 'anh'.", "Tanaka = Tanaka")
        self.assertIn("Use casual language.", text)
        self.assertIn("Call the hero 'anh'.", text)
        self.assertIn("Tanaka = Tanaka", text)
        self.assertEqual(translation_prompt.compose_prompt("", "", ""), "")

    def test_context_file_is_read_and_limited(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "names.txt")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("Nhân vật: Tanaka\n" + "x" * 20000)
            text, truncated = translation_prompt.read_context_file(path)
            self.assertTrue(text.startswith("Nhân vật: Tanaka"))
            self.assertEqual((len(text), truncated), (translation_prompt.MAX_CONTEXT_CHARS, True))
            self.assertEqual(translation_prompt.read_context_file(os.path.join(folder, "none.txt")), ("", False))


class GalleryTests(unittest.TestCase):
    def test_tiles_render_and_the_popup_lists_every_style(self):
        styles = {"Loud": dict(LOUD), "Quiet": dict(QUIET), "Old": dict(OLD)}
        popup = StyleGalleryPopup(SimpleNamespace(), styles, "Quiet")
        tiles = popup.findChildren(StyleTile)
        self.assertEqual([t.name for t in tiles], ["Quiet", "Loud", "Old"])
        self.assertEqual([t.current for t in tiles], [True, False, False])
        image = QImage(160, 58, QImage.Format.Format_ARGB32)
        tiles[1].render(image)
        self.assertFalse(image.isNull())
        self.assertIn("40 pt", tiles[1].toolTip())

    def test_edit_dialog_round_trips_and_keeps_unshown_fields(self):
        preset = dict(LOUD, warp_type="arc", shape="ellipse")
        dialog = StyleEditDialog("Loud", preset, {"Loud": preset})
        dialog.apply_size_check.setChecked(False)
        dialog.hotkey_combo.setCurrentIndex(dialog.hotkey_combo.findData(5))
        dialog.italic_check.setChecked(True)
        result = dialog.result_style()
        self.assertEqual((result["apply_font_size"], result["hotkey"], result["font_italic"]), (False, 5, True))
        self.assertEqual((result["warp_type"], result["shape"]), ("arc", "ellipse"))
        dialog.hotkey_combo.setCurrentIndex(0)
        self.assertNotIn("hotkey", dialog.result_style())


class HotkeyTests(unittest.TestCase):
    def test_hotkey_map_and_dialog_show_which_style_owns_each_key(self):
        from manga_editor.style_gallery import hotkey_map_text

        styles = {"Loud": dict(LOUD), "Quiet": dict(QUIET), "Old": dict(OLD, hotkey=0)}
        self.assertEqual(style_presets.hotkey_owners(styles), {2: "Loud", 1: "Quiet", 0: "Old"})
        lines = hotkey_map_text(styles).splitlines()
        self.assertEqual(lines[0], "Ctrl+1: Quiet")
        self.assertEqual(lines[1], "Ctrl+2: Loud")
        self.assertEqual(lines[2], "Ctrl+3: (trống)")
        self.assertEqual(lines[9], "Ctrl+0: Old")
        self.assertEqual(len(lines), 10)
        dialog = StyleEditDialog("Quiet", styles["Quiet"], styles)
        labels = [dialog.hotkey_combo.itemText(i) for i in range(dialog.hotkey_combo.count())]
        self.assertIn("Ctrl+1", labels)  # its own key is not shown as taken
        self.assertIn("Ctrl+2  (đang gán: Loud)", labels)
        self.assertEqual(len(labels), 11)


class HotkeyKeyTests(unittest.TestCase):
    def event(self, key, modifiers, virtual=0):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent

        return QKeyEvent(QEvent.Type.KeyPress, key, modifiers, 0, virtual, 0)

    def test_every_digit_is_found_however_the_layout_reports_it(self):
        from PyQt6.QtCore import Qt
        from manga_editor.style_gallery import hotkey_digit

        ctrl = Qt.KeyboardModifier.ControlModifier
        both = ctrl | Qt.KeyboardModifier.ShiftModifier
        # Style hotkeys: Ctrl+digit, Shift must not be down
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_1, ctrl)), 1)
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_0, ctrl)), 0)
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_unknown, ctrl, virtual=0x39)), 9)
        self.assertIsNone(hotkey_digit(self.event(Qt.Key.Key_1, both)))
        self.assertIsNone(hotkey_digit(self.event(Qt.Key.Key_A, ctrl)))
        self.assertIsNone(hotkey_digit(self.event(Qt.Key.Key_1, Qt.KeyboardModifier.NoModifier)))
        # Display language: Ctrl+Shift+digit, however the layout reports the shifted digit
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_Exclam, both), shift=True), 1)
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_ParenRight, both), shift=True), 0)
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_At, both), shift=True), 2)
        self.assertEqual(hotkey_digit(self.event(Qt.Key.Key_2, both), shift=True), 2)
        self.assertIsNone(hotkey_digit(self.event(Qt.Key.Key_Exclam, ctrl), shift=True))

    def test_backtick_hotkey_accepts_ctrl_with_or_without_shift(self):
        from PyQt6.QtCore import Qt
        from manga_editor.style_gallery import is_backtick_hotkey

        ctrl = Qt.KeyboardModifier.ControlModifier
        both = ctrl | Qt.KeyboardModifier.ShiftModifier
        self.assertTrue(is_backtick_hotkey(self.event(Qt.Key.Key_QuoteLeft, ctrl)))
        self.assertTrue(is_backtick_hotkey(self.event(Qt.Key.Key_AsciiTilde, both)))
        self.assertTrue(is_backtick_hotkey(self.event(Qt.Key.Key_unknown, ctrl, virtual=0xC0)))
        self.assertFalse(is_backtick_hotkey(self.event(Qt.Key.Key_QuoteLeft, Qt.KeyboardModifier.NoModifier)))
        self.assertFalse(is_backtick_hotkey(self.event(Qt.Key.Key_A, ctrl)))

    def test_filter_calls_back_only_in_the_active_window(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QWidget
        from manga_editor.style_gallery import StyleHotkeyFilter

        window, seen = QWidget(), []
        window.isActiveWindow = lambda: True
        hotkeys = StyleHotkeyFilter(window, seen.append)
        ctrl = Qt.KeyboardModifier.ControlModifier
        self.assertTrue(hotkeys.eventFilter(window, self.event(Qt.Key.Key_1, ctrl)))
        window.isActiveWindow = lambda: False
        self.assertFalse(hotkeys.eventFilter(window, self.event(Qt.Key.Key_1, ctrl)))
        self.assertEqual(seen, [1])


class RibbonStyleTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.settings = QSettings(os.path.join(self.dir.name, "ui.ini"), QSettings.Format.IniFormat)
        style_presets.save_styles(self.settings, {"Loud": dict(LOUD), "Quiet": dict(QUIET)})
        self.app = _make_app(self.settings)
        self.app.show_toast = Mock()
        self.ribbon = RibbonWidget(self.app, "Tiếng Nhật")
        self.target = block()
        self.target.selected = True
        self.app.ocr_blocks = [self.target]

    def tearDown(self):
        self.ribbon.deleteLater()
        self.settings.sync()
        self.dir.cleanup()

    def test_hotkey_applies_the_style_and_keeps_the_size_when_asked(self):
        self.ribbon.apply_style_hotkey(1)  # Quiet: no font size
        self.assertEqual((self.target.font_family, self.target.get_font_size(1)), ("Arial", 30))
        self.ribbon.apply_style_hotkey(2)  # Loud: 40 pt
        self.assertEqual(self.target.get_font_size(1), 40)
        self.assertEqual(self.ribbon.style_preset_combo.currentText(), "Loud")

    def test_unassigned_hotkey_only_tells_so(self):
        self.ribbon.apply_style_hotkey(7)
        self.app.show_toast.assert_called()
        self.assertEqual(self.target.get_font_size(1), 30)

    def test_combo_lists_hotkey_styles_first(self):
        combo = self.ribbon.style_preset_combo
        self.assertEqual([combo.itemText(i) for i in range(combo.count())][:2], ["Quiet", "Loud"])

    def test_rename_remove_and_update_keep_the_library_consistent(self):
        with patch("PyQt6.QtWidgets.QInputDialog.getText", return_value=("Calm", True)):
            self.ribbon.rename_style("Quiet")
        self.assertEqual(sorted(style_presets.load_styles(self.settings)), ["Calm", "Loud"])
        self.assertEqual(style_presets.load_styles(self.settings)["Calm"]["hotkey"], 1)
        self.target.font_family = "Verdana"
        self.ribbon.update_style_from_selection("Calm")
        self.assertEqual(style_presets.load_styles(self.settings)["Calm"]["font_family"], "Verdana")
        from PyQt6.QtWidgets import QMessageBox
        with patch("PyQt6.QtWidgets.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.ribbon.remove_style("Loud")
        self.assertEqual(list(style_presets.load_styles(self.settings)), ["Calm"])

    def test_select_all_picks_the_blocks_using_a_style(self):
        other = block()
        other.font_family = "Verdana"
        self.target.selected = False
        style_presets.apply_style_to_block(self.target, LOUD, 1)
        self.app.ocr_blocks = [self.target, other]
        self.ribbon.select_blocks_with_style("Loud")
        self.assertEqual([self.target.selected, other.selected], [True, False])

    def test_font_size_shows_only_when_every_selected_box_agrees(self):
        other = block()
        other.set_font_size(1, 44)
        other.selected = True
        self.app.ocr_blocks = [self.target, other]
        self.ribbon.update_from_selection()
        self.assertTrue(self.ribbon.size_spin.isMixed())
        self.assertEqual(self.ribbon.size_spin.text(), "")
        self.assertTrue(self.ribbon.panel_size_spin.isMixed())
        self.assertEqual(self.ribbon.panel_size_spin._spin.text().strip(), "")

        other.set_font_size(1, 30)
        self.ribbon.update_from_selection()
        self.assertFalse(self.ribbon.size_spin.isMixed())
        self.assertEqual(self.ribbon.size_spin.text(), "30")
        self.assertFalse(self.ribbon.panel_size_spin.isMixed())
        self.assertEqual(self.ribbon.panel_size_spin.value(), 30)
        self.assertIn("30", self.ribbon.panel_size_spin._spin.text())

    def test_typing_a_size_while_mixed_sets_every_selected_box(self):
        other = block()
        other.set_font_size(1, 44)
        other.selected = True
        self.app.ocr_blocks = [self.target, other]
        self.ribbon.update_from_selection()
        self.ribbon.panel_size_spin.setValue(30)  # the size of the first box, hidden while mixed
        self.assertEqual([b.get_font_size(1) for b in (self.target, other)], [30, 30])
        self.assertFalse(self.ribbon.size_spin.isMixed())

    def test_translate_tab_separates_translation_style_from_text_style(self):
        self.assertTrue(hasattr(self.ribbon, "translate_style_combo"))
        self.assertFalse(hasattr(self.ribbon, "trans_visual_style_combo"))
        self.ribbon.app.settings.setValue(translation_prompt.CONTEXT_FILE_KEY, "C:/story/names.txt")
        self.ribbon._refresh_context_label()
        self.assertEqual(self.ribbon.context_file_label.text(), "names.txt")
        self.assertTrue(self.ribbon.btn_context_clear.isEnabled())


if __name__ == "__main__":
    unittest.main()
