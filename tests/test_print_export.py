import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf
from PIL import Image
from PyQt6.QtCore import QRectF, QSize
from PyQt6.QtGui import QColor, QFontDatabase, QPageLayout, QPageSize
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.print_dialog import PrintDialog
from manga_editor.print_export import (
    OutputOptions, cell_rects, export_pdf, paint_page, placement, placement_xy, print_pages, printed_size, sheet_orientation,
)

APP = QApplication.instance() or QApplication([])
A4 = QPageSize(QPageSize.PageSizeId.A4)


def make_app():
    app = MangaEditorPro.__new__(MangaEditorPro)  # only the drawing methods are used, no window
    app.display_lang_index = 0
    app.zoom_factor = 1.0
    app._vector_scale = None
    app._inline_editor = None
    app.ocr_blocks = []
    app.pixmap = None
    app.image_path = None
    app._inpaint_cache = None
    app.perspective_warp_mode = False
    app._fx_cache = {}
    app.read_right_to_left = False
    app.settings = None
    app._opened_media_source_paths = []
    app._is_blank_project_page = lambda path: False
    return app


def make_block(text="Hello vector", rect=QRectF(40, 60, 240, 120)):
    block = TextBlock(rect, text)
    block.font_size = 24
    block.background_transparent = True
    return block


class _Files(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.addCleanup(self._temp.cleanup)
        self.app = make_app()

    def _image(self, name="page.png", size=(400, 600), color=(255, 255, 255)):
        path = self.root / name
        Image.new("RGB", size, color).save(path)
        return str(path)

    def _open(self, path):
        pdf = pymupdf.open(str(path))
        self.addCleanup(pdf.close)
        return pdf


class PdfExportTests(_Files):
    def setUp(self):
        super().setUp()
        # The offscreen platform has no fonts, so no text can be told apart there; run these on a real platform.
        self.has_fonts = bool(QFontDatabase.families())

    def _export(self, pages, **options):
        out = self.root / "out.pdf"
        written = export_pdf(self.app, pages, str(out), OutputOptions(**options))
        return written, self._open(out)

    def test_text_is_vector_and_the_picture_is_the_only_image(self):
        if not self.has_fonts:
            self.skipTest("no fonts available on this Qt platform")
        written, pdf = self._export([(self._image(), [make_block()])])
        page = pdf[0]
        self.assertEqual(written, 1)
        self.assertIn("Hello vector", page.get_text())
        self.assertEqual(len(page.get_images()), 1)
        self.assertAlmostEqual(page.rect.width, 400 / 150 * 72, delta=1.0)
        self.assertAlmostEqual(page.rect.height, 600 / 150 * 72, delta=1.0)

    def test_rich_text_and_rotated_boxes_stay_vector(self):
        if not self.has_fonts:
            self.skipTest("no fonts available on this Qt platform")
        rich = make_block("x")
        rich.html_text = {0: "<p>Hello <b>rich</b> text</p>"}
        turned = make_block("Turned box", QRectF(40, 300, 240, 100))
        turned.angle = 20
        _, pdf = self._export([(self._image(), [rich, turned])])
        text = pdf[0].get_text()
        self.assertIn("rich", text)
        self.assertIn("Turned", text)
        self.assertEqual(len(pdf[0].get_images()), 1)

    def test_outline_is_vector_and_only_the_glow_is_a_picture(self):
        if not self.has_fonts:
            self.skipTest("no fonts available on this Qt platform")
        outlined = make_block()
        outlined.has_outline = True
        outlined.outline_color = QColor(255, 0, 0)
        outlined.outline_thickness = 4
        _, pdf = self._export([(self._image(), [outlined])])
        page = pdf[0]
        self.assertEqual(len(page.get_images()), 1)
        pixmap = page.get_pixmap(dpi=150)
        red = sum(
            1 for x in range(0, pixmap.width, 2) for y in range(0, pixmap.height, 2)
            if pixmap.pixel(x, y)[0] > 200 and pixmap.pixel(x, y)[1] < 80 and pixmap.pixel(x, y)[2] < 80
        )
        self.assertGreater(red, 20)

        glowing = make_block()
        glowing.has_glow = True
        glowing.glow_thickness = 8
        _, pdf = self._export([(self._image(), [glowing])])
        self.assertEqual(len(pdf[0].get_images()), 2)  # picture + the raster glow
        self.assertIn("Hello vector", pdf[0].get_text())

    def test_warped_text_is_drawn_as_vector_paths(self):
        warped = make_block("Warped")
        warped.warp_type = "arc"
        warped.warp_amount = 40
        warped.has_outline = True
        _, pdf = self._export([(self._image(), [warped])])
        self.assertEqual(len(pdf[0].get_images()), 1)
        self.assertGreater(len(pdf[0].get_drawings()), 0)

    def test_pages_sized_by_the_picture_follow_the_chosen_dpi(self):
        pages = [(self._image("a.png", (400, 600)), []), (self._image("b.png", (800, 500)), [])]
        written, pdf = self._export(pages, dpi=96)
        self.assertEqual((written, pdf.page_count), (2, 2))
        self.assertAlmostEqual(pdf[0].rect.width, 300, delta=1.0)
        self.assertAlmostEqual(pdf[1].rect.width, 600, delta=1.0)
        self.assertAlmostEqual(pdf[1].rect.height, 375, delta=1.0)

        _, pdf = self._export(pages[:1], dpi=300)
        self.assertAlmostEqual(pdf[0].rect.width, 400 / 300 * 72, delta=1.0)

    def test_a_fixed_paper_is_used_for_every_page(self):
        pages = [(self._image("a.png", (400, 600)), []), (self._image("b.png", (800, 500)), [])]
        _, pdf = self._export(pages, paper=A4, orientation="portrait")
        for page in pdf:
            self.assertAlmostEqual(page.rect.width, 595.3, delta=1.5)
            self.assertAlmostEqual(page.rect.height, 841.9, delta=1.5)

    def test_text_and_masks_can_be_left_out(self):
        _, pdf = self._export([(self._image(), [make_block()])], show_text=False)
        self.assertNotIn("Hello", pdf[0].get_text())

    def test_painting_a_page_leaves_the_editor_state_alone(self):
        from PyQt6.QtGui import QImage, QPainter

        marker = ["kept"]
        self.app.ocr_blocks = marker
        canvas = QImage(400, 600, QImage.Format.Format_ARGB32)
        painter = QPainter(canvas)
        try:
            self.assertTrue(paint_page(self.app, painter, self._image(), [make_block()], 1.0))
        finally:
            painter.end()
        self.assertIs(self.app.ocr_blocks, marker)
        self.assertIsNone(self.app._vector_scale)
        self.assertIsNone(self.app.pixmap)

    def test_progress_can_stop_the_export(self):
        pages = [(self._image("a.png"), []), (self._image("b.png"), [])]
        out = self.root / "stopped.pdf"
        written = export_pdf(self.app, pages, str(out), OutputOptions(), lambda done, total: done < 1)
        self.assertEqual(written, 1)


class SheetLayoutTests(unittest.TestCase):
    def test_cells_follow_the_reading_direction(self):
        sheet = QRectF(0, 0, 210, 100)
        left_to_right = cell_rects(sheet, 2, False, 10)
        right_to_left = cell_rects(sheet, 2, True, 10)
        self.assertEqual(left_to_right[0].x(), 0)
        self.assertEqual(left_to_right[1].x(), 110)
        self.assertEqual(right_to_left[0].x(), 110)
        self.assertEqual(right_to_left[1].x(), 0)
        grid = cell_rects(QRectF(0, 0, 200, 200), 4, False, 0)
        self.assertEqual([(c.x(), c.y()) for c in grid], [(0, 0), (100, 0), (0, 100), (100, 100)])

    def test_scale_modes(self):
        size, cell = QSize(400, 600), QRectF(0, 0, 800, 800)
        opts = OutputOptions(dpi=100)
        self.assertAlmostEqual(placement(size, cell, opts, 600)[0], 800 / 600)
        self.assertAlmostEqual(placement(size, cell, OutputOptions(scale_mode="fill"), 600)[0], 2.0)
        self.assertAlmostEqual(placement(size, cell, OutputOptions(scale_mode="actual", dpi=100), 600)[0], 6.0)
        self.assertAlmostEqual(placement(size, cell, OutputOptions(scale_mode="percent", dpi=100, percent=50), 600)[0], 3.0)
        scale, origin = placement(size, cell, opts, 600)
        self.assertAlmostEqual(origin.x(), (800 - 400 * scale) / 2)
        _, corner = placement(size, cell, OutputOptions(align="topleft"), 600)
        self.assertEqual((corner.x(), corner.y()), (0, 0))

    def test_size_mode_fixes_one_side_and_the_other_follows_the_ratio(self):
        size, cell = QSize(400, 600), QRectF(0, 0, 2000, 2000)
        width_only = OutputOptions(scale_mode="size", width_mm=50.8)  # 2 in = 1200 dots at 600 dpi = 3 dots per pixel
        self.assertEqual([round(v, 6) for v in placement_xy(size, cell, width_only, 600)[:2]], [3.0, 3.0])
        height_only = OutputOptions(scale_mode="size", height_mm=76.2)  # 3 in = 1800 dots over 600 px
        self.assertEqual([round(v, 6) for v in placement_xy(size, cell, height_only, 600)[:2]], [3.0, 3.0])
        self.assertAlmostEqual(placement(size, cell, width_only, 600)[0], 3.0)

    def test_size_mode_with_both_sides_fits_or_stretches(self):
        size, cell = QSize(400, 600), QRectF(0, 0, 2000, 2000)
        both = dict(scale_mode="size", width_mm=50.8, height_mm=152.4)  # 3 and 6 dots per pixel
        self.assertEqual([round(v, 6) for v in placement_xy(size, cell, OutputOptions(**both), 600)[:2]], [3.0, 3.0])
        stretched = placement_xy(size, cell, OutputOptions(size_fit="stretch", **both), 600)[:2]
        self.assertEqual([round(v, 6) for v in stretched], [3.0, 6.0])

    def test_size_mode_without_a_size_falls_back_to_fit(self):
        size, cell = QSize(400, 600), QRectF(0, 0, 2000, 2000)
        scale = placement_xy(size, cell, OutputOptions(scale_mode="size"), 600)[0]
        self.assertAlmostEqual(scale, 2000 / 600)

    def test_printed_size_reports_the_dpi(self):
        size = QSize(400, 600)
        self.assertIsNone(printed_size(size, OutputOptions(scale_mode="size")))
        (width, height), (dpi_x, dpi_y) = printed_size(size, OutputOptions(width_mm=101.6))
        self.assertAlmostEqual(width, 101.6)
        self.assertAlmostEqual(height, 152.4)
        self.assertAlmostEqual(dpi_x, 100)
        self.assertAlmostEqual(dpi_y, 100)
        _, (dpi_x, dpi_y) = printed_size(size, OutputOptions(width_mm=101.6, height_mm=100, size_fit="stretch"))
        self.assertAlmostEqual(dpi_x, 100)
        self.assertAlmostEqual(dpi_y, 152.4)

    def test_auto_orientation_follows_the_pages_on_the_sheet(self):
        portrait, landscape = QSize(400, 600), QSize(800, 500)
        auto = OutputOptions()
        self.assertEqual(sheet_orientation(auto, [portrait]), QPageLayout.Orientation.Portrait)
        self.assertEqual(sheet_orientation(auto, [landscape]), QPageLayout.Orientation.Landscape)
        two_up = OutputOptions(per_sheet=2)
        self.assertEqual(sheet_orientation(two_up, [portrait, portrait]), QPageLayout.Orientation.Landscape)
        self.assertEqual(sheet_orientation(OutputOptions(orientation="portrait"), [landscape]), QPageLayout.Orientation.Portrait)


class PrinterJobTests(_Files):
    """Prints through a QPrinter that writes a PDF, then reads where every picture ended up."""

    def _print(self, pages, **options):
        self._jobs = getattr(self, "_jobs", 0) + 1
        out = self.root / f"printed{self._jobs}.pdf"
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(out))
        options.setdefault("paper", A4)
        count = print_pages(self.app, pages, printer, OutputOptions(**options))
        return count, self._open(out)

    def test_two_pages_per_sheet_share_a_landscape_sheet_in_reading_order(self):
        tall = self._image("a.png", (400, 600))
        slim = self._image("b.png", (300, 600))
        third = self._image("c.png", (400, 600))
        count, pdf = self._print([(tall, []), (slim, []), (third, [])], per_sheet=2)
        self.assertEqual((count, pdf.page_count), (3, 2))
        self.assertGreater(pdf[0].rect.width, pdf[0].rect.height)
        first, second = sorted(pdf[0].get_image_info(), key=lambda info: info["bbox"][0])
        self.assertAlmostEqual(first["bbox"][2] - first["bbox"][0], 2 / 3 * (first["bbox"][3] - first["bbox"][1]), delta=2)

        _, rtl = self._print([(tall, []), (slim, [])], per_sheet=2, rtl=True)
        right_most = max(rtl[0].get_image_info(), key=lambda info: info["bbox"][0])
        self.assertAlmostEqual(right_most["bbox"][2] - right_most["bbox"][0], 2 / 3 * (right_most["bbox"][3] - right_most["bbox"][1]), delta=2)

    def test_each_sheet_takes_the_orientation_of_its_pages(self):
        portrait = self._image("a.png", (400, 600))
        landscape = self._image("b.png", (800, 500))
        _, pdf = self._print([(portrait, []), (landscape, [])])
        self.assertGreater(pdf[0].rect.height, pdf[0].rect.width)
        self.assertGreater(pdf[1].rect.width, pdf[1].rect.height)

    def test_margins_keep_the_picture_off_the_edge(self):
        _, pdf = self._print([(self._image("a.png", (400, 600)), [])], margin_mm=20)
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        margin = 20 / 25.4 * 72
        self.assertGreaterEqual(x0, margin - 1)
        self.assertGreaterEqual(y0, margin - 1)
        self.assertLessEqual(x1, pdf[0].rect.width - margin + 1)
        self.assertLessEqual(y1, pdf[0].rect.height - margin + 1)

    def test_actual_size_follows_the_dpi_and_fill_covers_the_sheet(self):
        image = self._image("a.png", (400, 600))
        _, pdf = self._print([(image, [])], scale_mode="actual", dpi=100)
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        self.assertAlmostEqual(x1 - x0, 4 * 72, delta=1.5)
        self.assertAlmostEqual(y1 - y0, 6 * 72, delta=1.5)

        _, pdf = self._print([(image, [])], scale_mode="fill", margin_mm=0)
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        self.assertGreaterEqual(x1 - x0, pdf[0].rect.width - 1)
        self.assertGreaterEqual(y1 - y0, pdf[0].rect.height - 1)

    def test_a_size_in_mm_is_printed_at_that_size_and_can_stretch(self):
        image = self._image("a.png", (400, 600))
        _, pdf = self._print([(image, [])], scale_mode="size", width_mm=50.8, height_mm=50.8)
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        self.assertAlmostEqual(y1 - y0, 144, delta=1.5)  # the height limits it: 2 in, the width keeps the ratio
        self.assertAlmostEqual(x1 - x0, 96, delta=1.5)

        _, pdf = self._print([(image, [])], scale_mode="size", width_mm=50.8, height_mm=50.8, size_fit="stretch")
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        self.assertAlmostEqual(x1 - x0, 144, delta=1.5)
        self.assertAlmostEqual(y1 - y0, 144, delta=1.5)

        _, pdf = self._print([(image, [])], scale_mode="size", width_mm=50.8)
        x0, y0, x1, y1 = pdf[0].get_image_info()[0]["bbox"]
        self.assertAlmostEqual(x1 - x0, 144, delta=1.5)
        self.assertAlmostEqual(y1 - y0, 216, delta=1.5)

    def test_big_pictures_can_be_reduced_to_a_dpi(self):
        image = self._image("big.png", (2000, 3000))
        _, full = self._print([(image, [])])
        _, reduced = self._print([(image, [])], max_image_dpi=100)
        self.assertGreater(full[0].get_image_info()[0]["width"], 1500)
        self.assertLess(reduced[0].get_image_info()[0]["width"], 1000)


class PrintDialogTests(_Files):
    def _dialog(self, count=3, **kwargs):
        pages = [(self._image(f"p{i}.png", (400, 600)), []) for i in range(count)]
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        dialog = PrintDialog(self.app, pages, 1, printer=printer, **kwargs)
        self.addCleanup(dialog.deleteLater)
        dialog.dest_combo.setCurrentIndex(0)  # the PDF file, whatever printers this machine has
        return dialog

    def test_page_scope_and_options_come_from_the_controls(self):
        dialog = self._dialog(10)
        self.assertEqual(len(dialog.selected_pages()), 1)
        dialog.all_radio.setChecked(True)
        self.assertEqual(len(dialog.selected_pages()), 10)
        dialog.range_radio.setChecked(True)
        dialog.from_spin.setValue(8)
        dialog.to_spin.setValue(5)
        self.assertEqual([path for path, _ in dialog.selected_pages()], [dialog._pages[i][0] for i in range(4, 8)])

        dialog.dpi_spin.setValue(300)
        dialog.nup_combo.setCurrentIndex(2)
        dialog.margin_spin.setValue(12)
        opts = dialog._options()
        self.assertEqual((opts.dpi, opts.per_sheet, opts.margin_mm), (300, 4, 12))

    def test_pdf_destination_sizes_pages_by_the_picture_until_a_paper_is_picked(self):
        dialog = self._dialog()
        self.assertTrue(dialog._by_image())
        self.assertIsNone(dialog._options().paper)
        dialog.paper_combo.setCurrentIndex(dialog.paper_combo.findText("A4"))
        self.assertFalse(dialog._by_image())
        self.assertEqual(dialog._options().paper.id(), QPageSize.PageSizeId.A4)

    def test_the_preview_shows_one_sheet_per_group_of_pages(self):
        dialog = self._dialog(5)
        dialog.paper_combo.setCurrentIndex(dialog.paper_combo.findText("A4"))
        dialog.all_radio.setChecked(True)
        dialog._update_preview()
        self.assertEqual(dialog.preview.pageCount(), 5)
        dialog.nup_combo.setCurrentIndex(1)
        dialog._update_preview()
        self.assertEqual(dialog.preview.pageCount(), 3)

    def test_the_preview_of_a_pdf_sized_by_its_pictures_has_a_sheet_per_page(self):
        pages = [
            (self._image("a.png", (400, 600)), []), (self._image("b.png", (800, 500)), []), (self._image("c.png", (400, 600)), []),
        ]
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        dialog = PrintDialog(self.app, pages, 0, printer=printer)
        self.addCleanup(dialog.deleteLater)
        dialog.dest_combo.setCurrentIndex(0)
        dialog.all_radio.setChecked(True)
        dialog.nup_combo.setCurrentIndex(2)  # ignored while the pages follow their pictures
        dialog._update_preview()
        self.assertEqual(dialog.preview.pageCount(), 3)

    def test_the_preview_is_limited_but_says_so(self):
        dialog = self._dialog(20)
        dialog.paper_combo.setCurrentIndex(dialog.paper_combo.findText("A4"))
        dialog.all_radio.setChecked(True)
        dialog._update_preview()
        self.assertEqual(dialog.preview.pageCount(), 12)
        self.assertIn("20", dialog.preview_note.text())

    def test_the_size_in_mm_shows_the_dpi_and_warns_when_it_does_not_fit(self):
        dialog = self._dialog()
        dialog.paper_combo.setCurrentIndex(dialog.paper_combo.findText("A4"))
        dialog.scale_combo.setCurrentIndex(dialog.scale_combo.findData("size"))
        self.assertTrue(dialog.width_spin.isEnabled())
        self.assertFalse(dialog.size_fit_combo.isEnabled())
        self.assertIn("DPI", dialog.size_info.text())  # asks for a size first

        dialog.width_spin.setValue(101.6)  # 400 px over 4 in
        self.assertIn("100 DPI", dialog.size_info.text())
        self.assertIn("152.4", dialog.size_info.text())
        self.assertIn("thấp", dialog.size_info.text())
        self.assertNotIn("Vượt", dialog.size_info.text())

        dialog.height_spin.setValue(100)
        self.assertTrue(dialog.size_fit_combo.isEnabled())
        dialog.size_fit_combo.setCurrentIndex(1)
        self.assertIn("100 × 152 DPI", dialog.size_info.text())
        opts = dialog._options()
        self.assertEqual((opts.scale_mode, opts.width_mm, opts.height_mm, opts.size_fit), ("size", 101.6, 100, "stretch"))

        dialog.height_spin.setValue(0)
        dialog.width_spin.setValue(400)  # 600 mm tall on an A4 sheet
        self.assertIn("Vượt", dialog.size_info.text())

    def test_printer_only_options_are_disabled_for_a_pdf(self):
        dialog = self._dialog()
        self.assertFalse(dialog.copies_spin.isEnabled())
        self.assertFalse(dialog.duplex_combo.isEnabled())
        self.assertTrue(dialog.dpi_spin.isEnabled())  # sets the PDF page size
        self.assertFalse(dialog.margin_spin.isEnabled())


if __name__ == "__main__":
    unittest.main()
