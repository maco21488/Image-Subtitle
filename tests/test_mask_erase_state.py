import os
import tempfile
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.ribbon import RibbonWidget
from test_ribbon_layout import _make_app

APP = QApplication.instance() or QApplication([])


class EraseStateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = _make_app(QSettings(os.path.join(folder.name, "ui.ini"), QSettings.Format.IniFormat))
        self.app.mask_brush_erase = False
        self.app.set_mask_erase = lambda enabled: MangaEditorPro.set_mask_erase(self.app, enabled)
        self.app.canvas = Mock()
        self.ribbon = RibbonWidget(self.app, "Tiếng Nhật")
        self.addCleanup(self.ribbon.deleteLater)
        self.app.ribbon = self.ribbon

    def test_every_erase_button_follows_the_state(self):
        self.ribbon.brush_mode_btn.click()
        self.assertTrue(self.app.mask_brush_erase)
        self.assertTrue(self.ribbon.clean_erase_btn.isChecked())
        self.app.set_mask_erase(False)
        self.assertFalse(self.ribbon.brush_mode_btn.isChecked())
        self.assertFalse(self.ribbon.clean_erase_btn.isChecked())
        self.ribbon.clean_erase_btn.click()
        self.assertTrue(self.app.mask_brush_erase)
        self.assertTrue(self.ribbon.brush_mode_btn.isChecked())

    def test_the_cursor_is_refreshed_when_the_mode_changes(self):
        self.app.set_mask_erase(True)
        self.app.canvas.update_brush_cursor.assert_called_once()

    def test_resetting_to_draw_unchecks_a_button_left_checked(self):
        self.ribbon.brush_mode_btn.click()  # erase, as before leaving mask edit mode
        self.app.set_mask_erase(False)  # what entering mask edit mode does
        self.assertFalse(self.app.mask_brush_erase)
        self.assertFalse(self.ribbon.brush_mode_btn.isChecked())


if __name__ == "__main__":
    unittest.main()
