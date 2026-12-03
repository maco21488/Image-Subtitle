import os
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QWidget

from manga_editor.main_window import MangaEditorPro

_app = QApplication.instance() or QApplication([])


class BackgroundCallTests(unittest.TestCase):
    def setUp(self):
        self.host = QWidget()

    def test_returns_result(self):
        self.assertEqual(MangaEditorPro._run_background_call(self.host, lambda: 42), 42)

    def test_reraises_error(self):
        def boom():
            raise ValueError("x")

        with self.assertRaises(ValueError):
            MangaEditorPro._run_background_call(self.host, boom)

    def test_runs_off_ui_thread_and_survives_many_calls(self):
        ui_thread = threading.get_ident()
        seen = []
        for i in range(200):
            seen.append(MangaEditorPro._run_background_call(self.host, lambda i=i: (i, threading.get_ident())))
        self.assertEqual([i for i, _ in seen], list(range(200)))
        self.assertTrue(all(tid != ui_thread for _, tid in seen))


if __name__ == "__main__":
    unittest.main()
