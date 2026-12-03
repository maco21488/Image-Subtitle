import contextlib
import os
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PIL import Image
from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.media_import import expand_media_paths
from manga_editor.models import TextBlock
from manga_editor.project_io import default_project_path, export_combined_project, load_mgt

APP = QApplication.instance() or QApplication([])

METHODS = ("_auto_load_project", "_save_to_project_file", "_write_project_file")


def make_window(paths, project_path, data, archive_sources=None, pdf_pages=None):
    window = SimpleNamespace(
        image_path=paths[0], image_paths=list(paths), ocr_blocks=data.get(paths[0], []),
        image_ocr_data=dict(data), _archive_page_sources=archive_sources or {},
        _pdf_page_data=pdf_pages or {}, _pdf_project_sources={}, project_path=project_path,
        _clean_unsaved=set(), statusBar=mock.Mock(), runtime_layout={},
        _normalize_block_fonts=mock.Mock(), _assign_all_page_ids=mock.Mock(),
        _is_blank_project_page=lambda _path: False, _save_context_memory=mock.Mock(),
        show_toast=mock.Mock(), save_project_as=mock.Mock(), _apply_mgt_layers=mock.Mock(),
        _busy=lambda *args, **kwargs: contextlib.nullcontext(), _busy_progress=mock.Mock(),
        _update_progress_popup=mock.Mock(), _run_background_call=lambda fn: fn(),
    )
    for name in METHODS:
        setattr(window, name, types.MethodType(getattr(MangaEditorPro, name), window))
    return window


def save(window):
    with mock.patch("manga_editor.main_window.QMessageBox.warning", side_effect=AssertionError), \
            mock.patch("manga_editor.main_window.QMessageBox.critical", side_effect=AssertionError):
        MangaEditorPro.auto_save_project(window)


class DefaultProjectPathTests(unittest.TestCase):
    def test_project_lives_beside_the_source(self):
        root = os.path.join("books", "Tap1")
        self.assertEqual(default_project_path([os.path.join("books", "Tap1.cbz")]), os.path.join("books", "Tap1.mgt"))
        self.assertEqual(default_project_path([os.path.join("books", "Tap1.PDF")]), os.path.join("books", "Tap1.mgt"))
        self.assertEqual(
            default_project_path([os.path.join(root, "a.png"), os.path.join(root, "b.jpg")]),
            os.path.join(root, "Tap1.mgt"),
        )

    def test_sources_without_one_place_have_no_project(self):
        self.assertIsNone(default_project_path([]))
        self.assertIsNone(default_project_path([os.path.join("a", "1.png"), os.path.join("b", "2.png")]))
        self.assertIsNone(default_project_path([os.path.join("a", "1.cbz"), os.path.join("a", "2.cbz")]))
        self.assertIsNone(default_project_path([os.path.join("a", "1.cbz"), os.path.join("a", "2.png")]))


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)

    def tearDown(self):
        self._temp.cleanup()

    def _image(self, path):
        Image.new("RGB", (120, 180), "white").save(path)

    def test_archive_saves_a_sidecar_mgt_and_leaves_the_archive_alone(self):
        image = self.root / "p.jpg"
        self._image(image)
        archive_path = self.root / "Tap1.cbz"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.write(image, "p.jpg")
        before = archive_path.read_bytes()
        sources = {}
        pages = expand_media_paths([str(archive_path)], self.root / "opened", sources)
        window = make_window(
            pages, default_project_path([str(archive_path)]),
            {pages[0]: [TextBlock(QRectF(1, 2, 30, 40), "hello")]}, sources,
        )

        save(window)

        mgt = self.root / "Tap1.mgt"
        self.assertTrue(mgt.is_file())
        self.assertEqual(archive_path.read_bytes(), before)
        self.assertEqual(sorted(path.name for path in self.root.iterdir() if path.is_file()), ["Tap1.cbz", "Tap1.mgt", "p.jpg"])

        reopened = expand_media_paths([str(archive_path)], self.root / "reopened", {})
        fresh = make_window(reopened, str(mgt), {})
        fresh._auto_load_project()
        self.assertEqual(fresh.image_ocr_data[reopened[0]][0].text, "hello")

    def test_pdf_saves_a_sidecar_mgt_without_txt_or_json(self):
        pdf_path = self.root / "chapter.pdf"
        document = pymupdf.open()
        document.new_page(width=120, height=180)
        document.save(pdf_path)
        document.close()
        pdf_pages = {}
        pages = expand_media_paths([str(pdf_path)], self.root / "opened", None, pdf_pages)
        window = make_window(
            pages, default_project_path([str(pdf_path)]),
            {pages[0]: [TextBlock(QRectF(1, 2, 30, 40), "pdf text")]}, None, pdf_pages,
        )

        save(window)

        self.assertTrue((self.root / "chapter.mgt").is_file())
        self.assertFalse((self.root / "chapter.txt").exists())
        self.assertFalse((self.root / "chapter.json").exists())
        blocks, _, _ = load_mgt(str(self.root / "chapter.mgt"), pages)
        self.assertEqual(blocks[pages[0]][0].text, "pdf text")

    def test_legacy_folder_json_loads_and_is_migrated_to_mgt_on_save(self):
        folder = self.root / "Tap1"
        folder.mkdir()
        pages = []
        for name in ("a.png", "b.png"):
            self._image(folder / name)
            pages.append(str(folder / name))
        legacy = folder / "Tap1.json"
        export_combined_project(pages, {pages[0]: [TextBlock(QRectF(1, 2, 30, 40), "legacy")], pages[1]: []}, str(legacy))
        legacy_bytes = legacy.read_bytes()
        window = make_window(pages, default_project_path(pages), {})

        window._auto_load_project()
        window.ocr_blocks = window.image_ocr_data[pages[0]]
        self.assertEqual(window.ocr_blocks[0].text, "legacy")
        window.ocr_blocks[0].text = "edited"
        save(window)

        self.assertEqual(legacy.read_bytes(), legacy_bytes)
        blocks, _, _ = load_mgt(str(folder / "Tap1.mgt"), pages)
        self.assertEqual(blocks[pages[0]][0].text, "edited")

    def test_ctrl_s_keeps_writing_to_the_remembered_project(self):
        folder = self.root / "Tap1"
        folder.mkdir()
        self._image(folder / "a.png")
        pages = [str(folder / "a.png")]
        chosen = self.root / "elsewhere.mgt"
        window = make_window(pages, str(chosen), {pages[0]: [TextBlock(QRectF(1, 2, 30, 40), "x")]})

        save(window)

        self.assertTrue(chosen.is_file())
        self.assertFalse((folder / "Tap1.mgt").exists())

    def test_unwritable_project_location_asks_where_to_save(self):
        folder = self.root / "Tap1"
        folder.mkdir()
        self._image(folder / "a.png")
        pages = [str(folder / "a.png")]
        window = make_window(pages, str(folder / "Tap1.mgt"), {pages[0]: []})
        window._write_project_file = mock.Mock(side_effect=PermissionError("read-only"))

        with mock.patch("manga_editor.main_window.QMessageBox.warning") as warning:
            MangaEditorPro.auto_save_project(window)

        warning.assert_called_once()
        window.save_project_as.assert_called_once()
        self.assertFalse((folder / "Tap1.mgt").exists())


if __name__ == "__main__":
    unittest.main()
