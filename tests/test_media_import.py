import contextlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PIL import Image
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QStatusBar

from manga_editor.dialogs import CbzCoverDialog
from manga_editor.media_import import (
    ArchiveStream,
    expand_media_paths,
    extract_pdf_text_pages,
    pdf_page_to_text_blocks,
    pdf_regions_to_text_boxes,
    save_archive_project,
)
from manga_editor.models import TextBlock
from manga_editor.project_io import export_cbz, export_combined_project, load_combined_project


APP = QApplication.instance() or QApplication([])


class MediaImportTests(unittest.TestCase):
    def _make_image(self, path, color, size=(120, 180)):
        Image.new("RGB", size, color).save(path)

    def test_zip_pages_are_naturally_sorted_and_project_json_is_mapped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "comic.cbz"
            block = TextBlock(QRectF(10, 20, 30, 40), "hello")
            project = {
                "type": "combined_project",
                "pages": [
                    {"filename": "page10.jpg", "image_size": [120, 180], "blocks": [block.to_dict()]},
                    {"filename": "page2.jpg", "image_size": [120, 180], "blocks": [block.to_dict()]},
                ],
            }
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name, color in (("page10.jpg", "red"), ("page2.jpg", "blue")):
                    image_path = Path(temp_dir) / name
                    self._make_image(image_path, color)
                    archive.write(image_path, name)
                archive.writestr("comic.json", json.dumps(project))

            pages = expand_media_paths([str(archive_path)], Path(temp_dir) / "extracted")

            self.assertEqual([Path(page).name for page in pages], ["0001.jpg", "0002.jpg"])
            for page_path in pages:
                sidecar = Path(page_path).with_suffix(".json")
                self.assertTrue(sidecar.exists())
                self.assertEqual(json.loads(sidecar.read_text(encoding="utf-8"))["blocks"][0]["text"], "hello")

    def test_archive_stream_lists_first_and_extracts_pages_one_at_a_time(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "comic.cbz"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name in ("p10.png", "p2.png", "p1.png"):
                    image_path = Path(temp_dir) / name
                    self._make_image(image_path, "red")
                    archive.write(image_path, name)
            output = Path(temp_dir) / "out"

            with ArchiveStream(archive_path, output) as stream:
                self.assertEqual(stream.prepare(), 3)
                self.assertEqual(list(output.glob("*.png")), [])
                self.assertEqual(stream.names, ["p1.png", "p2.png", "p10.png"])
                first = stream.extract(0)
                self.assertEqual(Path(first).name, "0001.png")
                self.assertEqual([p.name for p in output.glob("*.png")], ["0001.png"])
                self.assertEqual(stream.sources[first]["image_entry"], "p1.png")

    def test_pdf_is_rendered_as_ordered_png_pages(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "sample.pdf"
            document = pymupdf.open()
            document.new_page(width=120, height=180)
            document.new_page(width=140, height=200)
            document.save(pdf_path)
            document.close()

            pages = expand_media_paths([str(pdf_path)], Path(temp_dir) / "rendered")

            self.assertEqual(len(pages), 2)
            self.assertEqual([Path(page).name for page in pages], ["0001.png", "0002.png"])
            for page in pages:
                with Image.open(page) as rendered:
                    self.assertGreater(rendered.size[0], 0)

    def test_pdf_render_retains_text_layer_boxes_and_marks_pages_without_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / "ocr.pdf"
            document = pymupdf.open()
            page = document.new_page(width=200, height=300)
            page.insert_text((20, 40), "OCR hidden text", fontsize=12)
            rotated = document.new_page(width=200, height=300)
            rotated.insert_text((30, 50), "Rotated page text", fontsize=12)
            rotated.set_rotation(90)
            document.new_page(width=200, height=300)
            document.save(pdf_path)
            document.close()

            page_data = {}
            pages = expand_media_paths(
                [str(pdf_path)], Path(temp_dir) / "rendered", pdf_page_data=page_data,
            )

            first = page_data[pages[0]]
            second = page_data[pages[1]]
            third = page_data[pages[2]]
            self.assertTrue(first["has_text_layer"])
            self.assertEqual(first["regions"][0]["text"], "OCR hidden text")
            self.assertAlmostEqual(first["regions"][0]["bbox"][0], 40, delta=1)
            self.assertEqual(second["rotation"], 90)
            self.assertTrue(second["has_text_layer"])
            self.assertEqual(second["render_size"], [600, 400])
            self.assertFalse(third["has_text_layer"])
            self.assertEqual(third["regions"], [])

    def test_pdf_render_uses_embedded_scan_resolution_and_defaults_to_2x_without_images(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "scan.png"
            self._make_image(image_path, "white", size=(1200, 1800))
            document = pymupdf.open()
            scan_page = document.new_page(width=300, height=450)  # 1200px over 300pt = 4 px/pt
            scan_page.insert_image(scan_page.rect, filename=str(image_path))
            document.new_page(width=300, height=450)
            pdf_path = Path(temp_dir) / "mixed.pdf"
            document.save(pdf_path)
            document.close()

            pages = extract_pdf_text_pages(str(pdf_path))

            self.assertEqual(pages[0]["render_size"], [1200, 1800])
            self.assertEqual(pages[1]["render_size"], [600, 900])

    def test_pdf_text_lines_group_into_blocks_and_union_their_boxes(self):
        boxes = pdf_regions_to_text_boxes({"regions": [
            {"block_no": 0, "line_no": 1, "text": "line two", "bbox": [10, 30, 50, 40]},
            {"block_no": 1, "line_no": 0, "text": "other", "bbox": [100, 5, 120, 15]},
            {"block_no": 0, "line_no": 0, "text": "line one", "bbox": [10, 10, 60, 20]},
        ]})

        self.assertEqual([box["text"] for box in boxes], ["line one\nline two", "other"])
        self.assertEqual(boxes[0]["bbox"], [10, 10, 60, 40])

    def test_pdf_text_layer_becomes_unmasked_text_blocks(self):
        blocks = pdf_page_to_text_blocks({"regions": [
            {"block_no": 0, "line_no": 0, "text": "line one", "bbox": [10, 10, 60, 20]},
            {"block_no": 0, "line_no": 1, "text": "line two", "bbox": [10, 30, 50, 40]},
        ]})

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].text, "line one\nline two")
        self.assertEqual(blocks[0].rect, QRectF(10, 10, 50, 30))
        self.assertEqual(blocks[0].mask_rects, [])
        self.assertEqual(blocks[0].mask_polygons, [])

    def test_pdf_project_sidecar_reopens_against_regenerated_pages(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            pdf_path = root / "ocr.pdf"
            document = pymupdf.open()
            page = document.new_page(width=120, height=180)
            page.insert_text((20, 40), "Persisted OCR text", fontsize=12)
            document.new_page(width=140, height=200)
            document.save(pdf_path)
            document.close()

            first_pages = expand_media_paths([str(pdf_path)], root / "first")
            blocks = [pdf_page_to_text_blocks(extract_pdf_text_pages(str(pdf_path))[0])]
            image_data = {first_pages[0]: blocks[0], first_pages[1]: []}
            sidecar = root / "ocr.json"
            export_combined_project(first_pages, image_data, str(sidecar))

            reopened_pages = expand_media_paths([str(pdf_path)], root / "reopened")
            loaded = load_combined_project(str(sidecar), reopened_pages)

            self.assertEqual(loaded[reopened_pages[0]][0].text, "Persisted OCR text")
            self.assertEqual(loaded[reopened_pages[1]], [])

    def test_ctrl_s_saves_pdf_project_beside_source_and_reopens_on_regenerated_pages(self):
        from manga_editor.main_window import MangaEditorPro

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            pdf_path = root / "chapter.pdf"
            document = pymupdf.open()
            page = document.new_page(width=120, height=180)
            page.insert_text((20, 40), "Persisted PDF text", fontsize=12)
            document.new_page(width=120, height=180)
            document.save(pdf_path)
            document.close()

            first_pages = expand_media_paths([str(pdf_path)], root / "opened")
            first_blocks = pdf_page_to_text_blocks(extract_pdf_text_pages(str(pdf_path))[0])
            first_blocks[0].mask_rects = [[1, 2, 3, 4]]
            page_data = {
                path: {"pdf_path": str(pdf_path), "page_index": index, "page_count": 2}
                for index, path in enumerate(first_pages, start=1)
            }
            window = SimpleNamespace(
                image_path=first_pages[0], image_paths=first_pages,
                ocr_blocks=first_blocks,
                image_ocr_data={first_pages[0]: first_blocks, first_pages[1]: []},
                _pdf_page_data=page_data, _pdf_project_sources={}, _archive_page_sources={}, project_path=None,
                statusBar=QStatusBar(), _assign_all_page_ids=Mock(),
                _is_blank_project_page=lambda _path: False,
                _save_context_memory=Mock(), show_toast=Mock(),
                _busy=lambda *args, **kwargs: contextlib.nullcontext(), _run_background_call=lambda fn: fn(),
            )
            with patch("manga_editor.main_window.QMessageBox.warning", side_effect=AssertionError), patch(
                "manga_editor.main_window.QMessageBox.critical", side_effect=AssertionError,
            ):
                MangaEditorPro.auto_save_project(window)

            sidecar = root / "chapter.json"
            self.assertTrue(sidecar.exists())
            self.assertFalse((root / "chapter.txt").exists())
            regenerated = expand_media_paths([str(pdf_path)], root / "reopened")
            loaded = load_combined_project(str(sidecar), regenerated)
            self.assertEqual(loaded[regenerated[0]][0].text, "Persisted PDF text")
            self.assertEqual(loaded[regenerated[0]][0].mask_rects, [[1, 2, 3, 4]])
            self.assertEqual(loaded[regenerated[1]], [])

    def test_archive_json_add_overwrite_and_reopen_preserves_entries(self):
        for suffix in ("zip", "cbz"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                image_path = root / "page.jpg"
                self._make_image(image_path, "red")
                original_image = image_path.read_bytes()
                archive_path = root / f"comic.{suffix}"
                with zipfile.ZipFile(archive_path, "w") as archive:
                    archive.write(image_path, "chapter/page.jpg")
                    archive.writestr("notes.txt", "keep me")
                    archive.comment = b"original comment"
                sources = {}
                paths = expand_media_paths([str(archive_path)], root / "opened", sources)
                source = sources[paths[0]]
                self.assertEqual(source["image_entry"], "chapter/page.jpg")
                self.assertIsNone(source["project_entry"])
                block = TextBlock(QRectF(1, 2, 30, 40), "first")
                project = {"type": "combined_project", "pages": [
                    {"filename": source["image_entry"], "image_size": [120, 180], "blocks": [block.to_dict()]}
                ]}
                entry = save_archive_project(str(archive_path), project)
                self.assertEqual(entry, "comic.json")
                project["pages"][0]["blocks"][0]["text"] = "updated"
                save_archive_project(str(archive_path), project, entry)
                with zipfile.ZipFile(archive_path) as archive:
                    self.assertEqual(archive.namelist().count(entry), 1)
                    self.assertEqual(archive.read("chapter/page.jpg"), original_image)
                    self.assertEqual(archive.read("notes.txt"), b"keep me")
                    self.assertEqual(archive.comment, b"original comment")
                reopened_sources = {}
                reopened = expand_media_paths([str(archive_path)], root / "reopened", reopened_sources)
                restored = json.loads(Path(reopened[0]).with_suffix(".json").read_text(encoding="utf-8"))
                self.assertEqual(restored["blocks"][0]["text"], "updated")
                self.assertEqual(reopened_sources[reopened[0]]["project_entry"], entry)

    def test_existing_nested_archive_json_is_overwritten_in_place(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "comic.zip"
            project = {"type": "combined_project", "pages": []}
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("metadata/project.json", json.dumps(project))
                archive.writestr("unrelated.json", '{"keep": true}')
            save_archive_project(str(archive_path), project, "metadata/project.json")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.namelist().count("metadata/project.json"), 1)
                self.assertNotIn("comic.json", archive.namelist())
                self.assertEqual(archive.read("unrelated.json"), b'{"keep": true}')

    def test_ctrl_s_saves_current_blocks_back_to_source_archive(self):
        from manga_editor.main_window import MangaEditorPro

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_path = root / "original.jpg"
            self._make_image(image_path, "red")
            archive_path = root / "comic.cbz"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.write(image_path, "chapter/original.jpg")
            sources = {}
            paths = expand_media_paths([str(archive_path)], root / "opened", sources)
            block = TextBlock(QRectF(0, 0, 30, 40), "edited current page")
            block.set_font_size(1, 18)
            window = SimpleNamespace(
                image_path=paths[0], image_paths=paths, ocr_blocks=[block],
                image_ocr_data={paths[0]: []}, _archive_page_sources=sources, project_path=None,
                statusBar=QStatusBar(), _is_blank_project_page=lambda path: False,
                _assign_all_page_ids=Mock(),
                _save_context_memory=Mock(), show_toast=Mock(),
                _busy=lambda *args, **kwargs: contextlib.nullcontext(), _run_background_call=lambda fn: fn(),
            )
            with patch("manga_editor.main_window.QMessageBox.warning", side_effect=AssertionError), patch(
                "manga_editor.main_window.QMessageBox.critical", side_effect=AssertionError,
            ):
                MangaEditorPro.auto_save_project(window)
                block.text = "second save"
                MangaEditorPro.auto_save_project(window)
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(archive.namelist().count("comic.json"), 1)
                project = json.loads(archive.read("comic.json"))
                page = project["pages"][0]
                self.assertEqual(page["filename"], "chapter/original.jpg")
                self.assertEqual(page["blocks"][0]["text"], "second save")
                self.assertEqual(page["blocks"][0]["font_sizes"]["1"], 18)
            self.assertEqual(sources[paths[0]]["project_entry"], "comic.json")

    def test_failed_archive_write_leaves_original_unchanged(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_path = Path(temp_dir) / "comic.rar"
            original_bytes = b"original archive contents"
            archive_path.write_bytes(original_bytes)
            project = {"type": "combined_project", "pages": []}
            with patch("manga_editor.media_import.shutil.which", return_value=__file__), patch(
                "manga_editor.media_import.subprocess.run",
                return_value=SimpleNamespace(returncode=2, stderr=b"write failed"),
            ):
                with self.assertRaisesRegex(RuntimeError, "write failed"):
                    save_archive_project(str(archive_path), project)
            self.assertEqual(archive_path.read_bytes(), original_bytes)

    def test_cover_dialog_shows_thumbnails_and_external_cover_first(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            paths = []
            for index in range(12):
                image_path = root / f"page{index}.jpg"
                self._make_image(image_path, "blue")
                paths.append(str(image_path))
            cover_path = root / "external.png"
            self._make_image(cover_path, "red")
            dialog = CbzCoverDialog(paths)
            try:
                dialog.show()
                APP.processEvents()
                self.assertEqual(dialog.page_list.count(), 12)
                self.assertFalse(dialog.page_list.item(0).icon().isNull())
                dialog.page_list.setCurrentRow(5)
                self.assertEqual(dialog.values()["cover_page_index"], 5)
                dialog.page_list.scrollToBottom()
                dialog.set_external_cover(str(cover_path))
                APP.processEvents()
                self.assertEqual(dialog.page_list.currentRow(), 0)
                self.assertEqual(dialog.page_list.verticalScrollBar().value(), 0)
                self.assertEqual(dialog.values()["cover_image_path"], str(cover_path))
                self.assertIsNone(dialog.values()["cover_page_index"])
                dialog.set_external_cover(paths[0])
                self.assertEqual(dialog.page_list.count(), 13)
                self.assertEqual(dialog.values()["cover_image_path"], paths[0])
                dialog.page_list.setCurrentRow(6)
                self.assertEqual(dialog.values()["cover_page_index"], 5)
            finally:
                dialog.close()

    @unittest.skipUnless(
        Path(r"C:\Program Files\WinRAR\Rar.exe").is_file()
        and Path(r"C:\Program Files\7-Zip\7z.exe").is_file(),
        "WinRAR and 7-Zip are required for the real RAR round-trip test",
    )
    def test_real_rar_project_is_added_overwritten_and_reopened(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_path = root / "page.jpg"
            self._make_image(image_path, "blue")
            archive_path = root / "comic.rar"
            subprocess.run(
                [r"C:\Program Files\WinRAR\Rar.exe", "a", "-idq", str(archive_path), "page.jpg"],
                cwd=root, check=True, capture_output=True,
            )
            block = TextBlock(QRectF(1, 2, 30, 40), "first")
            project = {"type": "combined_project", "pages": [
                {"filename": "page.jpg", "image_size": [120, 180], "blocks": [block.to_dict()]}
            ]}
            entry = save_archive_project(str(archive_path), project, "metadata/project.json")
            project["pages"][0]["blocks"][0]["text"] = "second"
            save_archive_project(str(archive_path), project, entry)
            reopened = expand_media_paths([str(archive_path)], root / "reopened")
            self.assertEqual(Path(reopened[0]).read_bytes(), image_path.read_bytes())
            restored = json.loads(Path(reopened[0]).with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(restored["blocks"][0]["text"], "second")
            cbr_path = root / "comic.cbr"
            archive_path.rename(cbr_path)
            project["pages"][0]["blocks"][0]["text"] = "CBR updated"
            save_archive_project(str(cbr_path), project, entry)
            cbr_pages = expand_media_paths([str(cbr_path)], root / "cbr_reopened")
            cbr_project = json.loads(Path(cbr_pages[0]).with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(cbr_project["blocks"][0]["text"], "CBR updated")

    @unittest.skipUnless(
        shutil.which("7z") or Path(r"C:\Program Files\7-Zip\7z.exe").is_file(),
        "7-Zip is required for the RAR/CBR extraction test",
    )
    def test_cbr_extension_is_extracted_through_7zip(self):
        executable = shutil.which("7z") or r"C:\Program Files\7-Zip\7z.exe"
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image_path = root / "page01.jpg"
            self._make_image(image_path, "white")
            archive_path = root / "test.cbr"
            subprocess.run(
                [executable, "a", "-t7z", str(archive_path), str(image_path)],
                check=True,
                capture_output=True,
            )

            pages = expand_media_paths([str(archive_path)], root / "extracted")
            self.assertEqual(len(pages), 1)
            self.assertTrue(Path(pages[0]).is_file())

    def test_cbz_cover_and_manifest_round_trip(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            paths = []
            blocks_by_path = {}
            for name, color, text in (("a.jpg", "red", "first"), ("b.jpg", "blue", "second")):
                image_path = Path(temp_dir) / name
                self._make_image(image_path, color)
                paths.append(str(image_path))
                blocks_by_path[str(image_path)] = [TextBlock(QRectF(5, 6, 30, 20), text)]

            external_cover = Path(temp_dir) / "cover.png"
            self._make_image(external_cover, "green")
            cbz_path = Path(temp_dir) / "output.cbz"
            export_cbz(
                paths,
                blocks_by_path,
                str(cbz_path),
                cover_image_path=str(external_cover),
            )

            with zipfile.ZipFile(cbz_path) as archive:
                names = archive.namelist()
                self.assertEqual(names[0], "0001_cover.png")
                json_name = next(name for name in names if name.endswith(".json"))
                data = json.loads(archive.read(json_name))
                self.assertEqual(len(data["pages"]), 3)
                self.assertEqual(data["pages"][0]["blocks"], [])
                self.assertEqual(data["pages"][1]["blocks"][0]["text"], "first")

            extracted = expand_media_paths([str(cbz_path)], Path(temp_dir) / "reopened")
            self.assertEqual(len(extracted), 3)
            self.assertTrue(Path(extracted[0]).name.startswith("0001"))
            self.assertTrue(Path(extracted[0]).with_suffix(".json").exists())

            reordered_path = Path(temp_dir) / "reordered.cbz"
            export_cbz(paths, blocks_by_path, str(reordered_path), cover_page_index=1)
            with zipfile.ZipFile(reordered_path) as archive:
                reordered_project = json.loads(
                    archive.read(next(name for name in archive.namelist() if name.endswith(".json")))
                )
                self.assertTrue(reordered_project["pages"][0]["filename"].endswith("b.jpg"))

    def test_cbz_of_rendered_pages_has_no_json_and_keeps_untouched_pages_as_they_are(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            texted, plain, tiff = root / "a.jpg", root / "b.png", root / "c.tif"
            for path in (texted, plain, tiff):
                self._make_image(path, "white")
            blocks = {str(texted): [TextBlock(QRectF(5, 6, 30, 20), "x")], str(tiff): [TextBlock(QRectF(5, 6, 30, 20), "y")]}
            cover = root / "cover.png"
            self._make_image(cover, "green")
            rendered, progress = [], []

            def render(path, page_blocks):
                rendered.append((Path(path).name, len(page_blocks)))
                image = QImage(120, 180, QImage.Format.Format_RGB32)
                image.fill(0xFFFF0000)
                return image

            out = root / "rendered.cbz"
            export_cbz(
                [str(texted), str(plain), str(tiff)], blocks, str(out), cover_image_path=str(cover),
                render_page=render, progress=lambda done, total: progress.append((done, total)),
            )

            self.assertEqual(rendered, [("a.jpg", 1), ("c.tif", 1)])  # the page without boxes is not rendered
            self.assertEqual(progress[-1], (4, 4))
            with zipfile.ZipFile(out) as archive:
                self.assertEqual(archive.namelist(), ["0001_cover.png", "0002_a.jpg", "0003_b.png", "0004_c.png"])
                self.assertFalse(any(name.endswith(".json") for name in archive.namelist()))
                red = Image.open(__import__("io").BytesIO(archive.read("0002_a.jpg"))).convert("RGB").getpixel((60, 90))
                self.assertGreater(red[0], 240)
                self.assertLess(red[1], 20)
                self.assertEqual(archive.read("0003_b.png"), plain.read_bytes())
                self.assertEqual(archive.read("0001_cover.png"), cover.read_bytes())

    def test_cbz_dialog_offers_the_rendered_option(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "page.jpg"
            self._make_image(path, "blue")
            dialog = CbzCoverDialog([str(path)])
            try:
                self.assertFalse(dialog.values()["render_images"])
                dialog.mode_combo.setCurrentIndex(1)
                self.assertTrue(dialog.values()["render_images"])
                self.assertEqual(dialog.values()["cover_page_index"], 0)
            finally:
                dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()