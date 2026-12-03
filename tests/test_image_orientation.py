import os
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtCore import QSize
from PyQt6.QtGui import QImageReader, QPixmap
from PyQt6.QtWidgets import QApplication

from manga_editor.image_io import load_pixmap, oriented_image_size, swaps_axes
from manga_editor.utils import load_cv_image

APP = QApplication.instance() or QApplication(sys.argv)


def save_jpeg(path, size, orientation):
    image = Image.new("RGB", size, (200, 30, 30))
    exif = Image.Exif()
    exif[274] = orientation
    image.save(path, exif=exif)


class ImageOrientationTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def _path(self, name, size, orientation):
        path = os.path.join(self._dir.name, name)
        save_jpeg(path, size, orientation)
        return path

    def test_a_photo_stored_sideways_is_shown_upright_like_other_viewers_and_opencv(self):
        path = self._path("turned.jpg", (100, 50), 6)  # stored 100x50, shown 50x100

        self.assertEqual((QPixmap(path).width(), QPixmap(path).height()), (100, 50))  # what Qt does on its own
        pixmap = load_pixmap(path)
        self.assertEqual((pixmap.width(), pixmap.height()), (50, 100))
        self.assertEqual(oriented_image_size(path), QSize(50, 100))
        self.assertEqual(load_cv_image(path).shape[:2], (100, 50))

    def test_images_without_a_rotation_keep_their_size(self):
        path = self._path("plain.jpg", (100, 50), 1)
        self.assertEqual(oriented_image_size(path), QSize(100, 50))
        self.assertEqual((load_pixmap(path).width(), load_pixmap(path).height()), (100, 50))

    def test_every_quarter_turn_orientation_swaps_width_and_height(self):
        for orientation, swapped in ((1, False), (3, False), (6, True), (8, True)):
            with self.subTest(orientation=orientation):
                path = self._path(f"o{orientation}.jpg", (120, 40), orientation)
                reader = QImageReader(path)
                reader.setAutoTransform(True)
                self.assertEqual(swaps_axes(reader), swapped)
                self.assertEqual(oriented_image_size(path), QSize(40, 120) if swapped else QSize(120, 40))

    def test_unreadable_files_give_an_invalid_size_and_a_null_pixmap(self):
        path = os.path.join(self._dir.name, "missing.jpg")
        self.assertFalse(oriented_image_size(path).isValid())
        self.assertTrue(load_pixmap(path).isNull())


if __name__ == "__main__":
    unittest.main()
