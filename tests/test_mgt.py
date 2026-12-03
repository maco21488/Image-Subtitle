import contextlib
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PIL import Image
from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from manga_editor import image_edit, image_io, mgt_format
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.project_io import default_project_path, export_cbz, export_mgt, load_mgt
from manga_editor.utils import load_cv_image

APP = QApplication.instance() or QApplication([])

import MangaReader  # noqa: E402


class _MemorySettings:
    store = {}

    def __init__(self, *_args):
        pass

    def value(self, key, default=None, *_args, **_kwargs):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


MangaReader.QSettings = _MemorySettings
from MangaReader import MangaWebtoonViewer  # noqa: E402

RED = QColor(255, 0, 0)


def make_layer(width, height, rect, color=RED):
    layer = QImage(width, height, QImage.Format.Format_ARGB32)
    layer.fill(Qt.GlobalColor.transparent)
    painter = QPainter(layer)
    painter.fillRect(QRect(*rect), color)
    painter.end()
    return layer


def make_pages(folder, names=("p1.png", "p2.png"), size=(60, 90)):
    paths = []
    for name in names:
        path = os.path.join(folder, name)
        Image.new("RGB", size, "white").save(path)
        paths.append(path)
    return paths


class _TempFolderCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Qt keeps registered font files open
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(image_io.clear_all_clean_layers)
        self.addCleanup(image_io.clear_edited_page, "virtual.png")
        self.folder = self._dir.name
        self.paths = make_pages(self.folder)

    def red_at(self, pixmap, x, y):
        color = pixmap.toImage().pixelColor(x, y)
        return (color.red(), color.green(), color.blue()) == (255, 0, 0)

    def file_bytes(self, path):
        with open(path, "rb") as handle:
            return handle.read()


class CleanLayerRegistryTests(_TempFolderCase):
    def test_loaders_show_the_layer_without_touching_the_file(self):
        before = self.file_bytes(self.paths[0])
        image_io.set_clean_layer(self.paths[0], make_layer(60, 90, (10, 10, 20, 20)))

        self.assertTrue(self.red_at(image_io.load_pixmap(self.paths[0]), 15, 15))
        self.assertFalse(self.red_at(image_io.load_pixmap(self.paths[0]), 40, 60))
        self.assertEqual(tuple(load_cv_image(self.paths[0])[15, 15]), (0, 0, 255))  # BGR red
        self.assertEqual(self.file_bytes(self.paths[0]), before)
        self.assertEqual(image_io.edited_pages(), {})

        image_io.clear_clean_layer(self.paths[0])
        self.assertFalse(self.red_at(image_io.load_pixmap(self.paths[0]), 15, 15))

    def test_layer_of_another_size_is_stretched_over_the_page(self):
        image_io.set_clean_layer(self.paths[0], make_layer(30, 45, (0, 0, 30, 45)))
        self.assertTrue(self.red_at(image_io.load_pixmap(self.paths[0]), 50, 80))

    def test_build_clean_layer_is_opaque_only_where_text_was_removed_and_accumulates(self):
        result = np.full((40, 40, 3), 77, np.uint8)
        mask = np.zeros((40, 40), np.uint8)
        mask[5:10, 5:10] = 255
        first = image_edit.build_clean_layer(None, result, mask, grow=0)
        self.assertEqual(tuple(first[7, 7]), (77, 77, 77, 255))
        self.assertEqual(first[30, 30, 3], 0)

        second_mask = np.zeros((40, 40), np.uint8)
        second_mask[25:30, 25:30] = 255
        both = image_edit.build_clean_layer(first, np.full((40, 40, 3), 9, np.uint8), second_mask, grow=0)
        self.assertEqual(tuple(both[7, 7]), (77, 77, 77, 255))
        self.assertEqual(tuple(both[27, 27]), (9, 9, 9, 255))


class MgtFileTests(_TempFolderCase):
    def _export(self, with_layer=True):
        block = TextBlock(QRectF(5, 6, 30, 12), "hello")
        data = {self.paths[0]: [block], self.paths[1]: []}
        layers = {self.paths[0]: make_layer(60, 90, (10, 10, 20, 20))} if with_layer else {}
        out = os.path.join(self.folder, "book.mgt")
        export_mgt(self.paths, data, out, layers)
        return out

    def test_mgt_is_a_zip_with_project_json_and_inpaint_folder(self):
        out = self._export()
        with zipfile.ZipFile(out) as archive:
            names = archive.namelist()
            project = json.loads(archive.read("project.json"))
        self.assertIn("project.json", names)
        self.assertIn("inpaint/p1.png.webp", names)
        self.assertNotIn("inpaint/p2.png.webp", names)
        self.assertEqual(project["type"], "combined_project")
        self.assertEqual(project["pages"][0]["clean_layer"], "inpaint/p1.png.webp")
        self.assertNotIn("clean_layer", project["pages"][1])
        self.assertTrue(mgt_format.is_mgt(out))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "book.txt")))

    def test_load_mgt_returns_blocks_and_layer_entries_by_page(self):
        out = self._export()
        blocks, entries, archive = load_mgt(out, self.paths)
        self.assertEqual(blocks[self.paths[0]][0].text, "hello")
        self.assertEqual(entries, {self.paths[0]: "inpaint/p1.png.webp"})
        layer = archive.layer_image(entries[self.paths[0]])
        self.assertEqual(layer.pixelColor(15, 15).red(), 255)
        self.assertEqual(layer.pixelColor(40, 60).alpha(), 0)

    def test_layers_are_stored_as_lossless_webp(self):
        layer = QImage(64, 48, QImage.Format.Format_ARGB32)
        layer.fill(Qt.GlobalColor.transparent)
        for y in range(10, 40):
            for x in range(8, 56):
                layer.setPixelColor(x, y, QColor((x * 7) % 256, (y * 13) % 256, (x * y) % 256, 255))
        out = os.path.join(self.folder, "noisy.mgt")
        export_mgt(self.paths, {}, out, {self.paths[0]: layer})

        with zipfile.ZipFile(out) as archive:
            data = archive.read("inpaint/p1.png.webp")
            self.assertEqual(archive.getinfo("inpaint/p1.png.webp").compress_type, zipfile.ZIP_STORED)
        self.assertEqual((data[:4], data[8:12]), (b"RIFF", b"WEBP"))
        back = mgt_format.MgtArchive(out).layer_image("inpaint/p1.png.webp")
        self.assertEqual((back.width(), back.height()), (64, 48))
        for y in range(48):
            for x in range(64):
                expected, actual = layer.pixelColor(x, y), back.pixelColor(x, y)
                self.assertEqual(expected.alpha(), actual.alpha())
                if expected.alpha():
                    self.assertEqual(expected.rgb(), actual.rgb(), (x, y))

    def test_layer_falls_back_to_png_when_webp_cannot_be_written(self):
        data, extension = mgt_format.encode_layer(
            make_layer(20, 20, (2, 2, 8, 8)), formats=(("NOT-A-FORMAT", 100, ".nope"), ("PNG", -1, ".png")),
        )
        self.assertEqual((extension, data[:4]), (".png", b"\x89PNG"))

    def test_png_layers_written_by_older_versions_still_load(self):
        png, extension = mgt_format.encode_layer(make_layer(60, 90, (10, 10, 20, 20)), formats=(("PNG", -1, ".png"),))
        entry = mgt_format.layer_entry("p1.png", extension)
        page = {"filename": "p1.png", "image_size": [60, 90], "blocks": [], "clean_layer": entry}
        out = os.path.join(self.folder, "old.mgt")
        mgt_format.write_mgt(out, {"type": "combined_project", "pages": [page]}, {entry: png})

        _, entries, archive = load_mgt(out, [self.paths[0]])

        self.assertEqual(entries, {self.paths[0]: "inpaint/p1.png.png"})
        self.assertEqual(archive.layer_image(entries[self.paths[0]]).pixelColor(15, 15).red(), 255)

    def test_project_without_layers_has_no_inpaint_folder(self):
        out = self._export(with_layer=False)
        with zipfile.ZipFile(out) as archive:
            self.assertFalse([name for name in archive.namelist() if name.startswith("inpaint/")])

    def _arial(self):
        source = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arial.ttf")
        if not os.path.isfile(source):
            self.skipTest("arial.ttf is not installed")
        fonts_dir = os.path.join(self.folder, "fonts")
        os.makedirs(fonts_dir)
        shutil.copy(source, os.path.join(fonts_dir, "arial.ttf"))
        return fonts_dir

    def test_used_fonts_are_packed_into_the_mgt_instead_of_copied_beside_it(self):
        fonts_dir = self._arial()
        block = TextBlock(QRectF(5, 6, 30, 12), "hello")
        block.font_family = "Arial"
        out = os.path.join(self.folder, "book.mgt")
        _, fonts = export_mgt(self.paths, {self.paths[0]: [block]}, out, {}, fonts_dir)

        with zipfile.ZipFile(out) as archive:
            self.assertEqual(archive.read("fonts/arial.ttf"), self.file_bytes(os.path.join(fonts_dir, "arial.ttf")))
        self.assertIn(os.path.join(out, "fonts", "arial.ttf"), fonts)
        self.assertEqual(sorted(os.listdir(self.folder)), ["book.mgt", "fonts", "p1.png", "p2.png"])

    def test_packed_fonts_are_registered_on_load_and_survive_a_resave(self):
        fonts_dir = self._arial()
        block = TextBlock(QRectF(5, 6, 30, 12), "hello")
        block.font_family = "Arial"
        first = os.path.join(self.folder, "first.mgt")
        export_mgt(self.paths, {self.paths[0]: [block]}, first, {}, fonts_dir)

        archive = mgt_format.MgtArchive(first)
        archive.register_fonts()
        self.assertIn("fonts/arial.ttf", mgt_format.library_fonts({"arial"}))
        second = os.path.join(self.folder, "second.mgt")
        export_mgt(self.paths, {self.paths[0]: [block]}, second, {}, os.path.join(self.folder, "no-fonts"))
        with zipfile.ZipFile(second) as packed:
            self.assertIn("fonts/arial.ttf", packed.namelist())

    def test_cbz_export_bakes_the_layer_into_the_page_image(self):
        image_io.set_clean_layer(self.paths[0], make_layer(60, 90, (10, 10, 20, 20)))
        out = os.path.join(self.folder, "book.cbz")
        export_cbz(self.paths, {}, out)
        with zipfile.ZipFile(out) as archive:
            names = [name for name in archive.namelist() if name.endswith(".png")]
            baked = QImage()
            baked.loadFromData(archive.read(sorted(names)[0]))
        self.assertEqual(baked.pixelColor(15, 15).red(), 255)
        self.assertEqual(baked.pixelColor(15, 15).green(), 0)
        self.assertEqual(baked.pixelColor(40, 60).green(), 255)


class EditorCleanTests(_TempFolderCase):
    def _stub(self):
        stub = SimpleNamespace(
            image_path=self.paths[0],
            image_paths=list(self.paths),
            pixmap=image_io.load_pixmap(self.paths[0]),
            _clean_unsaved=set(),
            _inpaint_cache=None,
            runtime_layout={},
            _page_is_editable=lambda: True,
            _get_lama_engine=lambda: None,
            _show_progress_popup=mock.Mock(),
            _close_progress_popup=mock.Mock(),
            _run_background_call=lambda fn: fn(),
            _busy=lambda *args, **kwargs: contextlib.nullcontext(),
            _busy_progress=mock.Mock(),
            _update_progress_popup=mock.Mock(),
            _push_image_history=mock.Mock(),
            show_toast=mock.Mock(),
            thumbnail_panel=mock.Mock(),
            update_display=mock.Mock(),
        )
        stub._refresh_page_pixmap = lambda: MangaEditorPro._refresh_page_pixmap(stub)
        return stub

    def test_cleaning_makes_a_layer_and_leaves_the_page_file_and_edit_registry_alone(self):
        before = self.file_bytes(self.paths[0])
        stub = self._stub()
        mask = np.zeros((90, 60), np.uint8)
        mask[20:30, 20:40] = 255

        with mock.patch.object(image_edit, "inpaint", return_value=np.full((90, 60, 3), (0, 0, 255), np.uint8)):
            MangaEditorPro._apply_clean_mask(stub, mask)

        layer = image_io.get_clean_layer(self.paths[0])
        self.assertEqual(layer.pixelColor(25, 25).alpha(), 255)
        self.assertEqual(layer.pixelColor(2, 2).alpha(), 0)
        self.assertTrue(self.red_at(stub.pixmap, 25, 25))
        self.assertFalse(self.red_at(stub.pixmap, 2, 2))
        self.assertEqual(self.file_bytes(self.paths[0]), before)
        self.assertEqual(image_io.edited_pages(), {})
        self.assertIn(self.paths[0], stub._clean_unsaved)
        stub._push_image_history.assert_called_once()

    def test_cleaning_a_page_whose_layer_came_from_a_smaller_image_keeps_the_old_area(self):
        image_io.set_clean_layer(self.paths[0], make_layer(30, 45, (0, 0, 15, 22)))  # half-size original
        stub = self._stub()
        mask = np.zeros((90, 60), np.uint8)
        mask[60:70, 40:50] = 255

        with mock.patch.object(image_edit, "inpaint", return_value=np.full((90, 60, 3), (0, 0, 255), np.uint8)):
            MangaEditorPro._apply_clean_mask(stub, mask)

        layer = image_io.get_clean_layer(self.paths[0])
        self.assertEqual((layer.width(), layer.height()), (60, 90))
        self.assertEqual(layer.pixelColor(20, 20).alpha(), 255)  # old area, scaled up x2
        self.assertEqual(layer.pixelColor(45, 65).alpha(), 255)  # new area

    def test_ctrl_s_saves_a_mgt_named_after_the_folder_even_without_inpaint(self):
        block = TextBlock(QRectF(5, 6, 30, 12), "hello")
        stub = self._stub()
        stub.image_ocr_data = {self.paths[0]: [block], self.paths[1]: []}
        stub.ocr_blocks = [block]
        stub._archive_page_sources = {}
        stub._pdf_page_data = {}
        stub.statusBar = mock.Mock()
        stub._normalize_block_fonts = mock.Mock()
        stub._assign_all_page_ids = mock.Mock()
        stub._is_blank_project_page = lambda path: False
        stub._save_context_memory = mock.Mock()
        stub._write_project_file = lambda *args: MangaEditorPro._write_project_file(stub, *args)
        stub._save_to_project_file = lambda targets: MangaEditorPro._save_to_project_file(stub, targets)
        stub.project_path = default_project_path(self.paths)

        with mock.patch("manga_editor.main_window.QMessageBox.warning", side_effect=AssertionError), \
                mock.patch("manga_editor.main_window.QMessageBox.critical", side_effect=AssertionError):
            MangaEditorPro.auto_save_project(stub)

        saved = os.path.join(self.folder, os.path.basename(self.folder) + ".mgt")
        self.assertEqual(stub.project_path, saved)
        self.assertTrue(mgt_format.is_mgt(saved))
        blocks, entries, _ = load_mgt(saved, self.paths)
        self.assertEqual(blocks[self.paths[0]][0].text, "hello")
        self.assertEqual(entries, {})
        self.assertFalse(os.path.exists(os.path.join(self.folder, os.path.basename(self.folder) + ".json")))

        image_io.set_clean_layer(self.paths[0], make_layer(60, 90, (10, 10, 20, 20)))
        stub._clean_unsaved.add(self.paths[0])
        with mock.patch("manga_editor.main_window.QMessageBox.warning", side_effect=AssertionError), \
                mock.patch("manga_editor.main_window.QMessageBox.critical", side_effect=AssertionError):
            MangaEditorPro.auto_save_project(stub)
        _, entries, archive = load_mgt(saved, self.paths)
        self.assertIn(self.paths[0], entries)
        self.assertEqual(stub._clean_unsaved, set())

    def test_layers_saved_by_older_versions_in_the_inpaint_folder_still_load(self):
        legacy = mgt_format.layer_file_path(self.paths[0])
        os.makedirs(os.path.dirname(legacy))
        self.assertTrue(make_layer(60, 90, (10, 10, 20, 20)).save(legacy, "PNG"))
        stub = self._stub()

        MangaEditorPro._load_clean_folder(stub, self.paths)

        self.assertTrue(self.red_at(image_io.load_pixmap(self.paths[0]), 15, 15))
        self.assertIsNone(image_io.get_clean_layer(self.paths[1]))

    def test_project_file_extension_decides_between_json_and_mgt(self):
        stub = self._stub()
        image_io.set_clean_layer(self.paths[0], make_layer(60, 90, (10, 10, 20, 20)))
        data = {path: [] for path in self.paths}

        _, dropped = MangaEditorPro._write_project_file(stub, os.path.join(self.folder, "a.json"), self.paths, data)
        self.assertTrue(dropped)  # JSON cannot hold the layer
        _, dropped = MangaEditorPro._write_project_file(stub, os.path.join(self.folder, "b.mgt"), self.paths, data)
        self.assertFalse(dropped)
        with zipfile.ZipFile(os.path.join(self.folder, "b.mgt")) as archive:
            self.assertIn("inpaint/p1.png.webp", archive.namelist())

    def test_loading_a_mgt_applies_its_layers_and_drops_stale_ones(self):
        out = os.path.join(self.folder, "book.mgt")
        export_mgt(self.paths, {}, out, {self.paths[0]: make_layer(60, 90, (10, 10, 20, 20))})
        image_io.clear_all_clean_layers()
        image_io.set_clean_layer(self.paths[1], make_layer(60, 90, (0, 0, 60, 90)))  # not in the file
        stub = self._stub()

        _, entries, archive = load_mgt(out, self.paths)
        applied = MangaEditorPro._apply_mgt_layers(stub, archive, entries)

        self.assertEqual(applied, 1)
        self.assertIsNotNone(image_io.get_clean_layer(self.paths[0]))
        self.assertIsNone(image_io.get_clean_layer(self.paths[1]))
        self.assertTrue(self.red_at(stub.pixmap, 15, 15))


class ReaderMgtTests(_TempFolderCase):
    def setUp(self):
        super().setUp()
        _MemorySettings.store.clear()
        self.viewer = MangaWebtoonViewer()
        self.addCleanup(self.viewer.close)
        self.addCleanup(self.viewer._release_archive_tempdir)
        export_mgt(
            self.paths,
            {self.paths[0]: [TextBlock(QRectF(5, 6, 30, 12), "hello")], self.paths[1]: []},
            os.path.join(self.folder, os.path.basename(self.folder) + ".mgt"),
            {self.paths[0]: make_layer(60, 90, (10, 10, 20, 20))},
        )
        self.combined = self.viewer._find_preferred_combined_json(self.folder)

    def _open(self):
        self.viewer._open_directory_core(self.folder, self.combined)
        APP.processEvents()
        return self.viewer.pages[0]

    def test_folder_with_a_mgt_opens_it_and_draws_the_layer(self):
        self.assertTrue(mgt_format.is_mgt_path(self.combined))
        page = self._open()
        self.assertEqual(page.blocks[0].text, "hello")
        self.viewer.display_mode = 1
        self.assertTrue(self.red_at(page._get_display_pixmap(), 15, 15))
        self.assertFalse(self.red_at(page._get_display_pixmap(), 40, 60))
        self.assertIsNone(self.viewer.pages[1]._get_clean_layer())

    def test_layer_follows_a_page_of_another_size_like_boxes_and_masks(self):
        make_pages(self.folder, size=(120, 180))  # twice the size the layer was made on
        page = self._open()
        self.viewer.display_mode = 1
        shown = page._get_display_pixmap()
        self.assertEqual((shown.width(), shown.height()), (120, 180))
        self.assertTrue(self.red_at(shown, 40, 40))  # layer rect (10,10,20,20) scaled to (20,20,40,40)
        self.assertFalse(self.red_at(shown, 10, 10))
        self.assertFalse(self.red_at(shown, 70, 70))
        self.assertEqual(page.blocks[0].rect.x(), 10)  # the text box is scaled by the same factor

    def test_original_view_hides_the_layer_like_text_boxes_and_masks(self):
        page = self._open()
        self.viewer.display_mode = 0
        self.assertFalse(self.red_at(page._get_display_pixmap(), 15, 15))
        self.viewer.display_mode = 1
        self.assertTrue(self.red_at(page._get_display_pixmap(), 15, 15))

    def test_replacing_a_font_drops_the_unused_old_one_and_never_packs_built_in_fonts(self):
        windows_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if not os.path.isfile(os.path.join(windows_fonts, "arial.ttf")):
            self.skipTest("arial.ttf is not installed")
        fonts_dir = os.path.join(self.folder, "fonts")
        os.makedirs(fonts_dir)
        shutil.copy(os.path.join(windows_fonts, "arial.ttf"), fonts_dir)
        block = TextBlock(QRectF(5, 6, 30, 12), "hello")
        block.font_family = "Arial"
        packed = os.path.join(self.folder, "fonts.mgt")
        export_mgt(self.paths, {self.paths[0]: [block]}, packed, {}, fonts_dir)
        with zipfile.ZipFile(packed) as archive:
            self.assertIn("fonts/arial.ttf", {name.lower() for name in archive.namelist()})

        self.viewer._open_directory_core(self.folder, packed)
        APP.processEvents()
        self.viewer.pages[0].replace_font("Arial", "HL-Comic1unicode")
        self.viewer._save_to_mgt(packed)

        with zipfile.ZipFile(packed) as archive:
            names = {name.lower() for name in archive.namelist()}
        self.assertFalse([name for name in names if name.startswith("fonts/")])

    def test_plain_json_still_loads_and_has_no_layer(self):
        json_path = os.path.join(self.folder, "plain.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"type": "combined_project", "pages": [
                {"filename": "p1.png", "image_size": [60, 90], "blocks": [TextBlock(QRectF(1, 2, 10, 10), "x").to_dict()]},
            ]}, f)
        page = self._open_json(json_path)
        self.assertEqual(page.blocks[0].text, "x")
        self.assertIsNone(page._get_clean_layer())

    def _open_json(self, json_path):
        self.viewer._open_directory_core(self.folder, json_path)
        APP.processEvents()
        return self.viewer.pages[0]

    def test_saving_a_project_opened_from_mgt_keeps_the_layers(self):
        page = self._open()
        page.set_blocks_direct([TextBlock(QRectF(1, 2, 30, 10), "edited")])
        self.viewer.mark_dirty()

        self.viewer.save_all_pages()

        self.assertFalse(self.viewer.is_dirty)
        blocks, entries, archive = load_mgt(self.combined, self.paths)
        self.assertEqual(blocks[self.paths[0]][0].text, "edited")
        self.assertEqual(archive.layer_image(entries[self.paths[0]]).pixelColor(15, 15).red(), 255)

    def test_older_mgt_loses_to_a_newer_json(self):
        json_path = os.path.join(self.folder, os.path.basename(self.folder) + ".json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"type": "combined_project", "pages": []}, f)
        os.utime(self.combined, (1_000_000, 1_000_000))
        self.assertEqual(self.viewer._find_preferred_combined_json(self.folder), json_path)


if __name__ == "__main__":
    unittest.main()
