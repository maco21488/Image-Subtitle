import unittest
from unittest import mock

import numpy as np

from manga_editor import text_fx


def _shape():
    alpha = np.zeros((70, 110), np.uint8)
    alpha[20:50, 30:40] = 255
    alpha[30:36, 30:80] = 255
    return alpha


class OpenCvFreeEffectsTests(unittest.TestCase):
    def setUp(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV not installed")

    def _both(self, function, *args):
        with_cv2 = function(*args)
        with mock.patch.object(text_fx, "_cv2", return_value=None):
            without = function(*args)
        return with_cv2.astype(np.int32), without.astype(np.int32)

    def test_blur_matches_opencv_closely(self):
        for sigma in (1.0, 3.0, 8.0):
            expected, got = self._both(text_fx.blur, _shape(), sigma)
            self.assertLess(np.abs(expected - got).mean(), 1.5, sigma)

    def test_dilate_matches_opencv_closely(self):
        for half in (1, 3, 7):
            expected, got = self._both(text_fx.dilate, _shape(), half)
            self.assertLess(np.abs(expected - got).mean(), 1.0, half)
            self.assertEqual(expected.shape, got.shape)

    def test_dilate_grows_the_shape_by_the_radius(self):
        with mock.patch.object(text_fx, "_cv2", return_value=None):
            grown = text_fx.dilate(_shape(), 4)
        self.assertEqual(grown[35, 26], 255)  # 4 px left of the stem
        self.assertEqual(grown[35, 24], 0)


if __name__ == "__main__":
    unittest.main()
