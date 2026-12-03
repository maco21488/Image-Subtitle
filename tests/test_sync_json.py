import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

from manga_editor import mgt_format
from manga_editor.models import TextBlock
from manga_editor.sync_json_dialog import JsonSyncWizardDialog
from manga_editor.sync_json_engine import (
    PageItem,
    attach_image_sources,
    load_json_as_pages,
    merge_single_pages,
    render_page_thumbnail,
    split_double_page,
)

APP = QApplication.instance() or QApplication([])


def _block(x, y, w, h, text="t"):
    return TextBlock(QRectF(x, y, w, h), text)


class SyncJsonEngineTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._dir.cleanup)
        self.folder = self._dir.name

    def test_a_mgt_loads_like_a_combined_json(self):
        project = {"type": "combined_project", "format": "mgt", "pages": [
            {"filename": "a.png", "image_size": [100, 150], "blocks": [_block(1, 2, 30, 20, "hi").to_dict()]},
            {"filename": "b.png", "image_size": [100, 150], "blocks": []},
        ]}
        path = os.path.join(self.folder, "book.mgt")
        mgt_format.write_mgt(path, project, {})

        pages = load_json_as_pages(path)

        self.assertEqual([page.filename for page in pages], ["a.png", "b.png"])
        self.assertEqual(pages[0].blocks[0].text, "hi")
        self.assertEqual(pages[1].blocks, [])

    def test_pictures_are_found_by_name_or_stem_in_the_folder(self):
        Image.new("RGB", (20, 30), "red").save(os.path.join(self.folder, "a.jpg"))
        pages = [PageItem("a.png", [20, 30]), PageItem("missing.png", [20, 30])]

        self.assertEqual(attach_image_sources(pages, self.folder), 1)
        self.assertEqual(pages[0].sources[0]["path"], os.path.join(self.folder, "a.jpg"))
        self.assertEqual(pages[1].sources, [])

    def test_split_and_merge_keep_each_half_pointing_at_its_part_of_the_picture(self):
        double = PageItem("d.jpg", [200, 100], [_block(10, 10, 20, 20), _block(150, 10, 20, 20)],
                          [{"path": "d.jpg", "x": 0.0, "w": 200.0}])

        left, right = split_double_page(double)
        self.assertEqual((left.sources[0]["x"], right.sources[0]["x"]), (0.0, -100.0))

        merged = merge_single_pages(left, right)
        self.assertEqual([source["x"] for source in merged.sources], [0.0, 0.0])  # both halves back on the same picture

    def test_thumbnail_shows_the_picture_and_outlines_the_boxes(self):
        path = os.path.join(self.folder, "p.png")
        Image.new("RGB", (100, 200), (0, 0, 255)).save(path)
        page = PageItem("p.png", [100, 200], [_block(20, 40, 40, 40)], [{"path": path, "x": 0.0, "w": 100.0}])
        from PyQt6.QtGui import QImage

        pixmap = render_page_thumbnail(page, lambda p: QImage(p), height=100)
        image = pixmap.toImage()

        self.assertEqual((pixmap.width(), pixmap.height()), (50, 100))
        self.assertEqual(image.pixelColor(5, 5).blue(), 255)  # the picture
        self.assertGreater(image.pixelColor(10, 20).red(), 150)  # the outline of the box at (20,40)

    def test_thumbnail_of_an_unknown_picture_is_white_with_the_boxes(self):
        page = PageItem("x.png", [100, 100], [_block(0, 0, 50, 50)])
        image = render_page_thumbnail(page, lambda p: None, height=100).toImage()
        self.assertEqual(image.pixelColor(90, 90).getRgb()[:3], (255, 255, 255))


class SyncJsonDialogTests(unittest.TestCase):
    def test_both_page_columns_have_thumbnails_and_scroll_together(self):
        dialog = JsonSyncWizardDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.origin_pages = [PageItem(f"o{i}.png", [100, 150], [_block(5, 5, 20, 10)]) for i in range(40)]
        dialog.tool_pages = [PageItem(f"t{i}.png", [100, 150], []) for i in range(40)]
        dialog._refresh_tables()
        dialog.show()
        APP.processEvents()

        self.assertFalse(dialog.table_origin.item(0, 1).icon().isNull())
        self.assertFalse(dialog.table_tool.item(39, 1).icon().isNull())
        dialog.table_origin.verticalScrollBar().setValue(300)
        self.assertEqual(dialog.table_tool.verticalScrollBar().value(), 300)
        dialog.table_tool.verticalScrollBar().setValue(120)
        self.assertEqual(dialog.table_origin.verticalScrollBar().value(), 120)
        dialog.close()

    def test_file_dialog_offers_mgt(self):
        self.assertIn("*.mgt", JsonSyncWizardDialog.PROJECT_FILTER)

    def _loaded_dialog(self):
        dialog = JsonSyncWizardDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.origin_pages = [PageItem(f"o{i}.png", [100, 150], []) for i in range(4)]
        dialog.tool_pages = [PageItem(f"t{i}.png", [100, 150], []) for i in range(4)]
        dialog._refresh_tables()
        return dialog

    def test_delete_and_add_act_on_the_column_last_clicked(self):
        dialog = self._loaded_dialog()
        dialog.table_tool.selectRow(1)
        dialog.table_origin.selectRow(2)

        self.assertFalse(dialog.table_tool.selectedItems())
        dialog._delete_page()
        self.assertEqual([p.filename for p in dialog.origin_pages], ["o0.png", "o1.png", "o3.png"])
        self.assertEqual(len(dialog.tool_pages), 4)

        dialog.table_tool.selectRow(0)
        dialog._add_blank_page()
        self.assertEqual(len(dialog.tool_pages), 5)
        self.assertEqual(len(dialog.origin_pages), 3)

    def test_thumbnails_are_drawn_once_until_the_page_changes(self):
        dialog = self._loaded_dialog()
        with mock.patch(
            "manga_editor.sync_json_dialog.render_page_thumbnail", wraps=render_page_thumbnail,
        ) as render:
            dialog.table_origin.selectRow(0)
            dialog._add_blank_page()
            self.assertEqual(render.call_count, 1)  # only the new blank page
            dialog.origin_pages[1].blocks.append(_block(1, 2, 3, 4))
            dialog._refresh_tables()
            self.assertEqual(render.call_count, 2)  # the edited page, nothing else


if __name__ == "__main__":
    unittest.main()
