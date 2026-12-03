import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication, QComboBox, QDialog

from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.pdf_text_import import aggregate_pdf_text_import, build_pdf_text_import_records
from manga_editor.dialogs import PdfTextImportDialog

APP = QApplication.instance() or QApplication([])


def block(rect, text="existing"):
    return SimpleNamespace(rect=QRectF(*rect), text=text, textbox_id="1_1_1")


def page(regions, size=(400, 600)):
    return {"render_size": list(size), "regions": regions}


def region(text, bbox, index=0):
    return {"text": text, "bbox": bbox, "block_no": index, "line_no": 0}


class PdfTextMatchingTests(unittest.TestCase):
    def test_text_bbox_scales_from_pdf_render_to_image_and_matches_by_position(self):
        pdf = [page([region("PDF text", [20, 20, 100, 50])])]
        images = [{"path": "page.png", "width": 200, "height": 300}]
        blocks = [[block((5, 5, 50, 30))]]

        records = build_pdf_text_import_records(pdf, images, blocks)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["target_index"], 0)
        self.assertEqual(records[0]["status"], "Khớp")
        self.assertEqual(records[0]["pdf_rect"], QRectF(10, 10, 40, 15))
        self.assertTrue(records[0]["automatic_match"])

    def test_page_count_mismatch_fails_before_mapping(self):
        with self.assertRaisesRegex(ValueError, "Số trang không khớp"):
            build_pdf_text_import_records(
                [page([]), page([])],
                [{"path": "page.png", "width": 400, "height": 600}],
                [[block((0, 0, 100, 100))]],
            )

    def test_unmatched_pdf_text_is_kept_for_preview(self):
        records = build_pdf_text_import_records(
            [page([region("orphan text", [300, 500, 350, 530])])],
            [{"path": "page.png", "width": 400, "height": 600}],
            [[block((0, 0, 100, 100))]],
        )

        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0]["target_index"])
        self.assertEqual(records[0]["status"], "Không khớp")
        self.assertFalse(records[0]["automatic_match"])

    def test_overlapping_candidates_are_marked_ambiguous_without_auto_target(self):
        records = build_pdf_text_import_records(
            [page([region("ambiguous", [20, 20, 100, 50])])],
            [{"path": "page.png", "width": 400, "height": 600}],
            [[block((0, 0, 100, 100)), block((5, 0, 100, 100))]],
        )

        self.assertEqual(records[0]["status"], "Mơ hồ")
        self.assertIsNone(records[0]["target_index"])
        self.assertFalse(records[0]["automatic_match"])

    def test_material_aspect_ratio_difference_is_flagged_and_not_auto_selected(self):
        records = build_pdf_text_import_records(
            [page([region("text", [20, 20, 100, 50])], size=(400, 600))],
            [{"path": "wide.png", "width": 800, "height": 600}],
            [[block((0, 0, 300, 100))]],
        )

        self.assertIn("lệch tỉ lệ", records[0]["status"])
        self.assertFalse(records[0]["automatic_match"])


class PdfTextAggregationTests(unittest.TestCase):
    def test_selected_regions_for_same_box_are_joined_in_pdf_order(self):
        changes = aggregate_pdf_text_import([
            {"use": True, "target_index": 2, "page_path": "p.png", "region_index": 1, "text": "line two"},
            {"use": True, "target_index": 2, "page_path": "p.png", "region_index": 0, "text": "line one"},
            {"use": False, "target_index": 3, "page_path": "p.png", "region_index": 2, "text": "skip"},
        ])

        self.assertEqual(changes, [{
            "page_path": "p.png", "target_index": 2, "text": "line one\nline two",
        }])

    def test_unmatched_rows_are_not_applied(self):
        self.assertEqual(aggregate_pdf_text_import([
            {"use": True, "target_index": None, "page_path": "p.png", "region_index": 0, "text": "orphan"},
        ]), [])

class PdfTextImportControllerTests(unittest.TestCase):
    def test_import_changes_only_selected_slot_and_keeps_masks_and_geometry(self):
        path = "page.png"
        block = TextBlock(QRectF(10, 20, 80, 40), "Original OCR")
        block.translations = ["old translation 1", "old translation 2"]
        block.mask_rects = [[5, 15, 100, 60]]
        block.mask_polygons = [[[5, 15], [105, 15], [105, 75], [5, 75]]]
        original_geometry = (QRectF(block.rect), block.mask_rects[:], block.mask_polygons[:])
        window = SimpleNamespace(
            _pdf_page_data={},
            image_paths=[path], image_path=path, image_ocr_data={path: [block]},
            ocr_blocks=[block], pixmap=SimpleNamespace(isNull=lambda: False, width=lambda: 200, height=lambda: 100),
            save_undo_pages=Mock(), block_list_panel=Mock(), _set_display_language=Mock(),
            update_display=Mock(), show_toast=Mock(),
        )
        fake_dialog = Mock()
        fake_dialog.exec.return_value = QDialog.DialogCode.Accepted
        fake_dialog.values.return_value = {"slot": 2, "rows": [{
            "use": True, "target_index": 0, "page_path": path,
            "region_index": 0, "text": "PDF translation",
        }]}
        page_data = [{
            "render_size": [400, 200],
            "regions": [{"text": "PDF translation", "bbox": [20, 40, 100, 60]}],
        }]

        with patch("manga_editor.main_window.QFileDialog.getOpenFileName", return_value=("source.pdf", "")), \
             patch("manga_editor.main_window.extract_pdf_text_pages", return_value=page_data), \
             patch("manga_editor.main_window.PdfTextImportDialog", return_value=fake_dialog):
            MangaEditorPro.import_pdf_text(window)

        self.assertEqual(block.text, "Original OCR")
        self.assertEqual(block.translations, ["old translation 1", "PDF translation"])
        self.assertEqual(block.rect, original_geometry[0])
        self.assertEqual(block.mask_rects, original_geometry[1])
        self.assertEqual(block.mask_polygons, original_geometry[2])
        window.save_undo_pages.assert_called_once_with([path])
        window._set_display_language.assert_called_once_with(2)


class PdfTextImportDialogTests(unittest.TestCase):
    def test_ambiguous_row_requires_manual_target_and_shows_selected_slot(self):
        blocks = [
            TextBlock(QRectF(0, 0, 100, 100), "left"),
            TextBlock(QRectF(100, 0, 100, 100), "right"),
        ]
        records = [{
            "page_index": 0, "page_label": "Trang 1", "page_path": "page.png",
            "region_index": 0, "text": "PDF text", "target_index": None,
            "candidates": [0, 1], "status": "Mơ hồ", "automatic_match": False,
        }]
        dialog = PdfTextImportDialog(records, [blocks])

        self.assertIsNone(dialog.table.cellWidget(0, 3).currentData())
        self.assertEqual(dialog.table.item(0, 5).text(), "Mơ hồ")
        dialog.table.cellWidget(0, 3).setCurrentIndex(3)
        dialog.slot_combo.setCurrentIndex(2)
        values = dialog.values()
        self.assertEqual(values["slot"], 2)
        self.assertEqual(values["rows"][0]["target_index"], 1)
        self.assertFalse(values["rows"][0]["use"])


if __name__ == "__main__":
    unittest.main()