import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtWidgets import QApplication

from manga_editor import mgt_format
from manga_editor.busy import busy_dialog, run_blocking
from manga_editor.main_window import MangaEditorPro
from manga_editor.project_io import export_mgt
from manga_editor.splash import LoadingSplash

APP = QApplication.instance() or QApplication([])


class SplashTests(unittest.TestCase):
    def test_progress_only_moves_forward_and_the_screen_paints(self):
        splash = LoadingSplash()
        splash.set_step("Đang nạp OCR", 0.5)
        splash.set_step("Đang dựng giao diện", 0.2)
        self.assertEqual(splash._progress, 0.5)
        self.assertEqual(splash._message, "Đang dựng giao diện")
        splash.showMessage("Cũ vẫn chạy")  # the QSplashScreen API still works
        self.assertEqual(splash._message, "Cũ vẫn chạy")
        self.assertFalse(splash.grab().isNull())
        splash.set_step("Xong", 1.0)
        self.assertEqual(splash._progress, 1.0)


class BusyTests(unittest.TestCase):
    def test_dialog_is_shown_during_the_step_and_closed_after(self):
        with busy_dialog(None, "Đang lưu", "Đang ghi...", 3) as dialog:
            dialog.setValue(1)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(dialog.labelText(), "Đang ghi...")
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(APP.overrideCursor())

    def test_run_blocking_returns_the_result_and_reraises_errors(self):
        self.assertEqual(run_blocking(None, lambda: 5), 5)
        with self.assertRaises(ValueError):
            run_blocking(None, lambda: (_ for _ in ()).throw(ValueError("boom")))

    def test_a_task_inside_another_only_retitles_the_open_progress(self):
        stub = SimpleNamespace(
            progress_dialog=None, _show_progress_popup=mock.Mock(), _update_progress_popup=mock.Mock(),
            _close_progress_popup=mock.Mock(),
        )
        with MangaEditorPro._busy(stub, "Đang lưu", "ngoài"):
            stub._show_progress_popup.assert_called_once()
            stub.progress_dialog = object()
            with MangaEditorPro._busy(stub, "Đang lưu", "trong"):
                stub._update_progress_popup.assert_called_once_with(label="trong")
            stub._close_progress_popup.assert_not_called()
        stub._close_progress_popup.assert_called_once()
        self.assertIsNone(APP.overrideCursor())


class ExportProgressTests(unittest.TestCase):
    def test_export_mgt_reports_each_page_and_writes_through_the_runner(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for index in range(2):
                path = os.path.join(folder, f"p{index}.png")
                Image.new("RGB", (20, 30), "white").save(path)
                paths.append(path)
            steps, ran = [], []

            def runner(fn):
                ran.append(fn)
                return fn()

            out = os.path.join(folder, "book.mgt")
            export_mgt(paths, {p: [] for p in paths}, out, {}, progress=lambda *a: steps.append(a), run=runner)

            self.assertEqual([s[:2] for s in steps], [(0, 2), (1, 2), (2, 2)])
            self.assertIn("Đang ghi", steps[-1][2])
            self.assertEqual(len(ran), 1)
            self.assertTrue(mgt_format.is_mgt(out))


if __name__ == "__main__":
    unittest.main()
