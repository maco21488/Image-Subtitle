import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from manga_editor import image_edit, image_io
from manga_editor.main_window import MangaEditorPro
from manga_editor.models import TextBlock
from manga_editor.utils import bgr_to_qimage, load_cv_image, qimage_to_bgr

_app = QApplication.instance() or QApplication([])


class ImageOpTests(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((20, 30, 3), np.uint8)  # 30 wide, 20 high
        self.image[2, 5] = (10, 20, 30)

    def test_rotation_swaps_the_axes_and_moves_pixels(self):
        cw = image_edit.apply_op(self.image, image_edit.ROT_CW)
        self.assertEqual(cw.shape[:2], (30, 20))
        self.assertEqual(tuple(cw[5, 20 - 1 - 2]), (10, 20, 30))
        ccw = image_edit.apply_op(self.image, image_edit.ROT_CCW)
        self.assertEqual(tuple(ccw[30 - 1 - 5, 2]), (10, 20, 30))
        self.assertEqual(tuple(image_edit.apply_op(self.image, image_edit.FLIP_H)[2, 30 - 1 - 5]), (10, 20, 30))
        self.assertEqual(tuple(image_edit.apply_op(self.image, image_edit.FLIP_V)[20 - 1 - 2, 5]), (10, 20, 30))

    def test_blocks_follow_the_page(self):
        block = TextBlock(QRectF(5, 2, 10, 4), "a")
        block.mask_rects = [[5, 2, 10, 4]]
        block.mask_polygons = [[[5, 2], [15, 2], [15, 6]]]
        image_edit.transform_blocks([block], image_edit.ROT_CW, 30, 20)
        self.assertEqual((block.rect.x(), block.rect.y(), block.rect.width(), block.rect.height()), (14, 5, 4, 10))
        self.assertEqual(block.mask_rects, [[14, 5, 4, 10]])
        self.assertEqual(block.mask_polygons[0][0], [18, 5])

    def test_rotating_back_restores_the_block(self):
        block = TextBlock(QRectF(5, 2, 10, 4), "a")
        image_edit.transform_blocks([block], image_edit.ROT_CW, 30, 20)
        image_edit.transform_blocks([block], image_edit.ROT_CCW, 20, 30)
        self.assertEqual((block.rect.x(), block.rect.y(), block.rect.width(), block.rect.height()), (5, 2, 10, 4))

    def test_flip_mirrors_angle_and_perspective(self):
        block = TextBlock(QRectF(0, 0, 10, 10), "a")
        block.angle = 20.0
        block.perspective_corners = [[0.1, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
        image_edit.transform_blocks([block], image_edit.FLIP_H, 30, 20)
        self.assertEqual(block.angle, -20.0)
        self.assertEqual(block.perspective_corners[1], [0.9, 0.0])
        self.assertEqual(block.perspective_corners[0], [0.0, 0.0])


class InpaintTests(unittest.TestCase):
    def _page(self):
        image = np.full((60, 60, 3), 200, np.uint8)
        image[20:30, 20:40] = 0
        mask = np.zeros((60, 60), np.uint8)
        mask[18:32, 18:42] = 255
        return image, mask

    def test_opencv_fallback_removes_the_marked_text(self):
        image, mask = self._page()
        result = image_edit.inpaint(image, mask, lama=None)
        self.assertGreater(int(result[25, 30].mean()), 150)
        self.assertEqual(tuple(result[5, 5]), (200, 200, 200))

    def test_lama_tiles_only_replace_masked_pixels(self):
        image, mask = self._page()
        lama = mock.Mock()
        lama.available.return_value = True
        lama.run_tile.side_effect = lambda tile, tile_mask: np.full_like(tile, 77)
        result = image_edit.inpaint(image, mask, lama=lama, tile=32)
        self.assertEqual(tuple(result[25, 30]), (77, 77, 77))
        self.assertEqual(tuple(result[2, 2]), (200, 200, 200))
        self.assertEqual(lama.run_tile.call_count, 1)

    def test_lama_failure_falls_back_to_opencv(self):
        image, mask = self._page()
        lama = mock.Mock()
        lama.available.return_value = True
        lama.run_tile.side_effect = RuntimeError("bad model")
        result = image_edit.inpaint(image, mask, lama=lama)
        self.assertGreater(int(result[25, 30].mean()), 150)

    def test_empty_mask_returns_the_image_unchanged(self):
        image, _ = self._page()
        self.assertTrue(np.array_equal(image_edit.inpaint(image, np.zeros((60, 60), np.uint8)), image))


class EditedPageTests(unittest.TestCase):
    def tearDown(self):
        image_io.clear_edited_page("virtual.png")

    def test_loaders_honour_the_edited_image(self):
        array = np.zeros((12, 7, 3), np.uint8)
        array[:, :] = (30, 60, 90)
        image_io.set_edited_page("virtual.png", bgr_to_qimage(array))
        self.assertEqual(image_io.load_pixmap("virtual.png").size().width(), 7)
        self.assertEqual(image_io.oriented_image_size("virtual.png").height(), 12)
        back = load_cv_image("virtual.png")
        self.assertEqual(back.shape, (12, 7, 3))
        self.assertEqual(tuple(back[0, 0]), (30, 60, 90))
        image_io.clear_edited_page("virtual.png")
        self.assertIsNone(image_io.get_edited_page("virtual.png"))


class MaskWithoutTextBoxTests(unittest.TestCase):
    def test_mask_drawn_on_a_page_without_boxes_is_kept(self):
        bitmap = np.zeros((50, 50), np.uint8)
        bitmap[10:30, 10:30] = 255
        stub = SimpleNamespace(
            mask_bitmap=bitmap, ocr_blocks=[], image_path="p.png", image_ocr_data={}, _inpaint_cache="stale",
            _assign_page_ids=mock.Mock(), block_list_panel=mock.Mock(), pixmap=None,
        )
        MangaEditorPro._apply_mask_bitmap(stub)
        self.assertEqual(len(stub.ocr_blocks), 1)
        holder = stub.ocr_blocks[0]
        self.assertEqual(holder.text, "")
        self.assertTrue(holder.mask_polygons)
        self.assertIs(stub.image_ocr_data["p.png"], stub.ocr_blocks)


if __name__ == "__main__":
    unittest.main()
