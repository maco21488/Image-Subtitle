import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QPixmap, QShortcut
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMainWindow

from manga_editor.main_window import MangaEditorPro
from manga_editor.reading_position import ReadingPositions
from manga_editor.thumbnail_panel import ThumbnailPanel

_app = QApplication.instance() or QApplication([])


class _MemoryStore:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


def make_editor_stub(store, page_count=5, folder="chapter"):
    return SimpleNamespace(
        reading_positions=ReadingPositions(store),
        image_paths=[f"d:/comics/{folder}/p{index}.png" for index in range(page_count)],
        current_image_index=0,
        _resume_source=None,
    )


class ResumeTests(unittest.TestCase):
    def test_reopening_the_same_pages_returns_to_the_page_left_open(self):
        store = _MemoryStore()
        first = make_editor_stub(store)
        self.assertEqual(MangaEditorPro._begin_resume(first, first.image_paths), 0)
        first.current_image_index = 3
        MangaEditorPro._remember_reading_position(first)

        again = make_editor_stub(store)
        self.assertEqual(MangaEditorPro._begin_resume(again, again.image_paths), 3)

    def test_other_folders_are_remembered_separately(self):
        store = _MemoryStore()
        first = make_editor_stub(store)
        MangaEditorPro._begin_resume(first, first.image_paths)
        first.current_image_index = 2
        MangaEditorPro._remember_reading_position(first)

        other = make_editor_stub(store, folder="other")
        self.assertEqual(MangaEditorPro._begin_resume(other, other.image_paths), 0)

    def test_a_saved_page_beyond_the_new_page_count_is_clamped(self):
        store = _MemoryStore()
        long = make_editor_stub(store, page_count=9)
        MangaEditorPro._begin_resume(long, long.image_paths)
        long.current_image_index = 8
        MangaEditorPro._remember_reading_position(long)

        short = make_editor_stub(store, page_count=4)
        self.assertEqual(MangaEditorPro._begin_resume(short, long.image_paths), 3)

    def test_nothing_is_saved_before_a_source_is_opened(self):
        store = _MemoryStore()
        stub = make_editor_stub(store)
        MangaEditorPro._remember_reading_position(stub)
        self.assertEqual(store.data, {})


class ThumbnailArrowKeyTests(unittest.TestCase):
    def test_arrow_keys_reach_the_panel_even_when_the_window_binds_them_as_shortcuts(self):
        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        panel = ThumbnailPanel()
        window.setCentralWidget(panel)
        nudged = []
        for key in ("Up", "Down"):
            QShortcut(QKeySequence(key), window, activated=lambda key=key: nudged.append(key))
        for _ in range(5):
            pixmap = QPixmap(50, 80)
            pixmap.fill(Qt.GlobalColor.white)
            panel.add_image("p.png", pixmap)
        window.show()
        _app.processEvents()

        QTest.mouseClick(panel.thumbnail_labels[1], Qt.MouseButton.LeftButton)
        QTest.keyClick(_app.focusWidget(), Qt.Key.Key_Down)
        self.assertEqual(panel.selected_index, 2)
        QTest.keyClick(_app.focusWidget(), Qt.Key.Key_Up)
        QTest.keyClick(_app.focusWidget(), Qt.Key.Key_Up)
        self.assertEqual(panel.selected_index, 0)
        self.assertEqual(nudged, [])


if __name__ == "__main__":
    unittest.main()
