import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.recent_sources import RecentSources, label_for
from manga_editor.reading_position import ReadingPositions

_app = QApplication.instance() or QApplication([])


class _Store:
    def __init__(self):
        self.data = {}

    def value(self, key, default=None):
        return self.data.get(key, default)

    def setValue(self, key, value):
        self.data[key] = value


class RecentSourcesTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def _file(self, name):
        path = os.path.join(self._dir.name, name)
        open(path, "w").close()
        return path

    def test_newest_first_without_duplicates_and_capped_at_ten(self):
        recent = RecentSources(_Store())
        files = [self._file(f"c{index}.cbz") for index in range(12)]
        for path in files:
            recent.add([path])
        recent.add([files[5]])
        labels = [entry["label"] for entry in recent.items()]
        self.assertEqual(len(labels), 10)
        self.assertEqual(labels[0], "c5.cbz")
        self.assertEqual(labels.count("c5.cbz"), 1)
        self.assertNotIn("c0.cbz", labels)

    def test_missing_files_are_left_out(self):
        recent = RecentSources(_Store())
        keep, gone = self._file("keep.cbz"), self._file("gone.cbz")
        recent.add([gone])
        recent.add([keep])
        os.remove(gone)
        self.assertEqual([entry["label"] for entry in recent.items()], ["keep.cbz"])

    def test_several_pages_are_labelled_by_their_folder(self):
        folder = os.path.join(self._dir.name, "Chapter 1")
        os.makedirs(folder)
        self.assertEqual(label_for([os.path.join(folder, "1.png"), os.path.join(folder, "2.png")]), "Chapter 1  (+1 file)")

    def test_reader_recent_lists_every_comic_newest_first(self):
        positions = ReadingPositions(_Store())
        for name in ("a", "b", "c"):
            positions.save("dir", name, 1)
        positions.save("dir", "a", 4)
        self.assertEqual([entry["path"] for entry in positions.recent()], ["a", "c", "b"])


class EditorRecentMenuTests(unittest.TestCase):
    def test_menu_lists_recent_sources_and_opens_the_chosen_one(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "book.cbz")
            open(path, "w").close()
            recent = RecentSources(_Store())
            recent.add([path])
            stub = SimpleNamespace(recent_sources=recent, _open_media_paths=mock.Mock())
            menu = QMenu()
            MangaEditorPro.populate_recent_menu(stub, menu)
            self.assertEqual([action.text() for action in menu.actions()], ["book.cbz"])
            menu.actions()[0].trigger()
            stub._open_media_paths.assert_called_once_with([path])

    def test_empty_history_shows_a_disabled_placeholder(self):
        stub = SimpleNamespace(recent_sources=RecentSources(_Store()))
        menu = QMenu()
        MangaEditorPro.populate_recent_menu(stub, menu)
        self.assertEqual(len(menu.actions()), 1)
        self.assertFalse(menu.actions()[0].isEnabled())


class UnloadJsonTests(unittest.TestCase):
    def _stub(self):
        current = [TextBlock(QRectF(0, 0, 10, 10), "a")]
        other = [TextBlock(QRectF(0, 0, 10, 10), "b")]
        return SimpleNamespace(
            image_paths=["p1.png", "p2.png", "p3.png"], image_path="p1.png", ocr_blocks=current,
            image_ocr_data={"p1.png": current, "p2.png": other, "p3.png": []}, mask_edit_mode=False,
            save_undo_pages=mock.Mock(), leading_overflow_pages=[1], trailing_overflow_pages=[2],
            _pdf_project_sources={"x": "y"}, block_list_panel=mock.Mock(), update_display=mock.Mock(),
            show_toast=mock.Mock(),
        )

    def test_confirming_clears_every_page_and_saves_one_undo_step(self):
        stub = self._stub()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            MangaEditorPro.unload_loaded_json(stub)
        stub.save_undo_pages.assert_called_once_with(["p1.png", "p2.png"])
        self.assertEqual(stub.ocr_blocks, [])
        self.assertTrue(all(not blocks for blocks in stub.image_ocr_data.values()))
        self.assertEqual(stub.leading_overflow_pages, [])

    def test_declining_keeps_everything(self):
        stub = self._stub()
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            MangaEditorPro.unload_loaded_json(stub)
        stub.save_undo_pages.assert_not_called()
        self.assertEqual(len(stub.ocr_blocks), 1)

    def test_nothing_loaded_just_says_so(self):
        stub = self._stub()
        stub.ocr_blocks = []
        stub.image_ocr_data = {path: [] for path in stub.image_paths}
        MangaEditorPro.unload_loaded_json(stub)
        stub.save_undo_pages.assert_not_called()
        stub.show_toast.assert_called_once()


if __name__ == "__main__":
    unittest.main()
