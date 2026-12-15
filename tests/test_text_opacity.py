import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage, QPainter
from PyQt6.QtWidgets import QApplication

from manga_editor import text_fx, text_layout
from manga_editor.models import TextBlock
from test_print_export import make_app

APP = QApplication.instance() or QApplication([])


class TextOpacityDataTests(unittest.TestCase):
    def test_justify_alignment_reaches_the_document(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QFont, QTextDocument

        expected = {
            "left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignCenter,
            "right": Qt.AlignmentFlag.AlignRight, "justify": Qt.AlignmentFlag.AlignJustify,
        }
        for h_align, flag in expected.items():
            block = TextBlock(QRectF(0, 0, 160, 90), "one two three four five six")
            block.h_align = h_align
            doc = QTextDocument()
            text_layout.configure_document(doc, block, QFont("Arial", 18))
            self.assertEqual(doc.defaultTextOption().alignment(), flag, h_align)

    def test_opacity_is_saved_and_read_back(self):
        block = TextBlock(QRectF(0, 0, 50, 20), "x")
        self.assertEqual(block.to_dict()["text_opacity"], 1.0)
        block.text_opacity = 0.25
        data = block.to_dict()
        self.assertEqual(data["text_color"], "#000000")  # old readers still get a colour
        self.assertEqual(TextBlock.from_dict(data).text_opacity, 0.25)

    def test_missing_or_bad_values_mean_solid(self):
        data = TextBlock(QRectF(0, 0, 50, 20), "x").to_dict()
        del data["text_opacity"]
        self.assertEqual(TextBlock.from_dict(data).text_opacity, 1.0)
        for bad in ("abc", None, [1]):
            data["text_opacity"] = bad
            self.assertEqual(TextBlock.from_dict(data).text_opacity, 1.0)
        data["text_opacity"] = 7
        self.assertEqual(TextBlock.from_dict(data).text_opacity, 1.0)
        data["text_opacity"] = -3
        self.assertEqual(TextBlock.from_dict(data).text_opacity, 0.0)


class EffectLayerTests(unittest.TestCase):
    def _letters(self):
        image = QImage(60, 60, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        painter.fillRect(20, 20, 20, 20, QColor(0, 0, 0))
        painter.end()
        return image

    def _alpha(self, image):
        return text_fx.alpha_channel(image)

    def test_see_through_letters_keep_the_outline_around_them_only(self):
        solid = self._alpha(text_fx.effect_layers(self._letters(), 0, 6, QColor("white"), QColor("red")))
        hollow = self._alpha(text_fx.effect_layers(
            self._letters(), 0, 6, QColor("white"), QColor("red"), True, 0.0,
        ))
        self.assertGreater(hollow[30, 17], 200)  # the ring just outside the letter
        self.assertEqual(int(hollow[30, 30]), 0)  # inside the letter: nothing, the picture shows through
        self.assertGreater(solid[30, 30], 200)

    def test_the_glow_also_stops_at_the_letters(self):
        hollow = self._alpha(text_fx.effect_layers(self._letters(), 10, 0, QColor("white"), QColor("red"), True, 0.0))
        self.assertEqual(int(hollow[30, 30]), 0)
        self.assertGreater(hollow[30, 14], 0)
        only_glow = self._alpha(text_fx.glow_layer(self._letters(), 10, 0, QColor("white"), 0.0))
        self.assertEqual(int(only_glow[30, 30]), 0)

    def test_half_opaque_letters_show_the_picture_through_them(self):
        half = self._alpha(text_fx.effect_layers(self._letters(), 0, 0, QColor("white"), QColor("red"), True, 0.5))
        self.assertAlmostEqual(int(half[30, 30]), 128, delta=3)


def fonts_work():
    """The offscreen platform lists fonts it cannot render, so draw a glyph to find out."""
    from PyQt6.QtGui import QFont

    if not QFontDatabase.families():
        return False
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    painter.setFont(QFont("Arial", 24))
    painter.drawText(2, 30, "H")
    painter.end()
    return bool(text_fx.alpha_channel(image).any())


class TransparentTextRenderTests(unittest.TestCase):
    def setUp(self):
        # The offscreen platform has no fonts; run on a real platform (QT_QPA_PLATFORM=windows) for these.
        make_app()
        if not fonts_work():
            self.skipTest("no fonts available on this Qt platform")

    def _block(self, opacity, **attrs):
        block = TextBlock(QRectF(10, 10, 180, 80), "HHH")
        block.font_size = 40
        block.background_transparent = True
        block.has_outline = True
        block.outline_thickness = 6
        block.outline_color = QColor(255, 0, 0)
        block.text_color = QColor(0, 0, 0)
        block.text_opacity = opacity
        for name, value in attrs.items():
            setattr(block, name, value)
        return block

    def _render(self, block, vector=None):
        app = make_app()
        app._vector_scale = vector
        image = QImage(200, 100, QImage.Format.Format_RGB32)
        image.fill(QColor(255, 255, 255))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        try:
            app._draw_text_block(painter, block, show_selection=False)
        finally:
            painter.end()
        return image

    @staticmethod
    def _pixels(image):
        ptr = image.constBits()
        ptr.setsize(image.sizeInBytes())
        rows = np.frombuffer(ptr, np.uint8).reshape(image.height(), image.bytesPerLine())
        return rows[:, : image.width() * 4].reshape(image.height(), image.width(), 4)[:, :, [2, 1, 0]].astype(int)

    def _interior(self, rgb):
        dark = (rgb.sum(axis=2) < 120)
        inner = dark.copy()
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                inner &= np.roll(np.roll(dark, dy, axis=0), dx, axis=1)
        return inner

    def _check(self, attrs, vector):
        solid = self._pixels(self._render(self._block(1.0, **attrs), vector))
        inside = self._interior(solid)
        self.assertGreater(int(inside.sum()), 30)

        gone = self._pixels(self._render(self._block(0.0, **attrs), vector))
        self.assertTrue((gone[inside].min(axis=1) > 235).all())  # letters are gone: the picture shows, no outline colour
        red = (gone[:, :, 0] > 200) & (gone[:, :, 1] < 80) & (gone[:, :, 2] < 80)
        self.assertGreater(int(red.sum()), 80)  # the outline is still there

        half = self._pixels(self._render(self._block(0.5, **attrs), vector))
        values = half[inside]
        self.assertTrue(((values > 90) & (values < 170)).all())
        self.assertLess(int(np.abs(values[:, 0] - values[:, 1]).max()), 30)  # grey, not tinted by the outline

    def test_plain_text_raster(self):
        self._check({}, None)

    def test_plain_text_vector(self):
        self._check({}, 1.0)

    def test_path_text_raster(self):
        self._check({"warp_type": "arc", "warp_amount": 10}, None)

    def test_path_text_vector(self):
        self._check({"warp_type": "arc", "warp_amount": 10}, 1.0)

    def test_text_without_outline_just_fades(self):
        attrs = {"has_outline": False}
        solid = self._pixels(self._render(self._block(1.0, **attrs)))
        faded = self._pixels(self._render(self._block(0.5, **attrs)))
        inside = self._interior(solid)
        self.assertTrue(((faded[inside] > 90) & (faded[inside] < 170)).all())


class DocumentPathTests(unittest.TestCase):
    def setUp(self):
        make_app()
        # Fonts other tests register on the offscreen platform are hinted differently from their outlines.
        if QGuiApplication.platformName() == "offscreen" or not fonts_work():
            self.skipTest("no usable fonts on this Qt platform")

    def test_glyph_outlines_cover_the_same_pixels_as_the_drawn_text(self):
        from PyQt6.QtGui import QFont, QTextDocument

        for text, align in (("Hello world", "center"), ("Hello\nwrapped lines of text", "left")):
            block = TextBlock(QRectF(0, 0, 160, 90), text)
            block.h_align = align
            doc = QTextDocument()
            doc.setPlainText(text)
            text_layout.configure_document(doc, block, QFont("Arial", 18))

            drawn = QImage(200, 120, QImage.Format.Format_ARGB32_Premultiplied)
            drawn.fill(0)
            painter = QPainter(drawn)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(10, 10)
            text_layout.paint_document(painter, doc, block, QColor(0, 0, 0))
            painter.end()

            outlined = QImage(200, 120, QImage.Format.Format_ARGB32_Premultiplied)
            outlined.fill(0)
            painter = QPainter(outlined)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(10, 10)
            painter.fillPath(text_layout.document_path(doc, block, True), QColor(0, 0, 0))
            painter.end()

            a, b = text_fx.alpha_channel(drawn) > 100, text_fx.alpha_channel(outlined) > 100
            self.assertGreater(int(a.sum()), 200)
            overlap = (a & b).sum() / float((a | b).sum())
            self.assertGreater(overlap, 0.85, text)


if __name__ == "__main__":
    unittest.main()
