import unittest

import cv2
import numpy as np
from PyQt6.QtCore import QRectF

from manga_editor.mask_geometry import fit_rect_inside_mask
from manga_editor.models import TextBlock


class MaskGeometryTests(unittest.TestCase):
    def test_fitted_rect_stays_inside_bubble_and_avoids_narrow_tail(self):
        polygon = [
            [10, 10], [130, 10], [130, 75], [82, 75],
            [70, 125], [58, 75], [10, 75],
        ]
        block = TextBlock(QRectF(10, 10, 120, 115), "Long dialogue line")
        block.mask_rects = [[10, 10, 120, 115]]
        block.mask_polygons = [polygon]

        fitted = fit_rect_inside_mask(block, font_size=12)

        self.assertIsNotNone(fitted)
        self.assertLessEqual(fitted.bottom(), 75)
        self.assertGreater(fitted.width(), fitted.height())

        mask = np.zeros((140, 145), dtype=np.uint8)
        cv2.fillPoly(mask, [np.asarray(polygon, dtype=np.int32)], 255)
        for y in np.arange(fitted.top() + 0.5, fitted.bottom(), 1.0):
            for x in np.arange(fitted.left() + 0.5, fitted.right(), 1.0):
                self.assertGreater(mask[int(y), int(x)], 0, f"outside mask at {(x, y)}")

    def test_polygon_takes_precedence_over_broad_bbox(self):
        block = TextBlock(QRectF(0, 0, 200, 180), "Text")
        block.mask_rects = [[0, 0, 200, 180]]
        block.mask_polygons = [[
            [20, 20], [100, 20], [100, 100], [20, 100],
        ]]

        fitted = fit_rect_inside_mask(block, font_size=12)

        self.assertIsNotNone(fitted)
        self.assertGreaterEqual(fitted.left(), 20)
        self.assertGreaterEqual(fitted.top(), 20)
        self.assertLessEqual(fitted.right(), 100)
        self.assertLessEqual(fitted.bottom(), 100)

    def test_missing_mask_returns_none(self):
        self.assertIsNone(fit_rect_inside_mask(TextBlock(QRectF(0, 0, 50, 40), "Text")))


if __name__ == "__main__":
    unittest.main()
