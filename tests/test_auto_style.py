import math
import unittest

import numpy as np

from manga_editor import auto_style
from manga_editor.auto_style import CONVERSATION, NARRATE, SCREAM, classify_outline


def ellipse(rx, ry, count=200, cx=300, cy=300, noise=0.0, seed=1):
    rng = np.random.default_rng(seed)
    angles = np.linspace(0, 2 * math.pi, count, endpoint=False)
    return [(cx + rx * math.cos(a) + rng.normal(0, noise), cy + ry * math.sin(a) + rng.normal(0, noise)) for a in angles]


def star(points, outer=150, inner=80, cx=300, cy=300, turn=0.0):
    result = []
    for index in range(points * 2):
        radius = outer if index % 2 == 0 else inner
        angle = math.pi * index / points + turn
        result.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return result


def rotated_rect(width, height, degrees, cx=300, cy=300):
    a = math.radians(degrees)
    corners = [(-width / 2, -height / 2), (width / 2, -height / 2), (width / 2, height / 2), (-width / 2, height / 2)]
    return [(cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a)) for x, y in corners]


def rounded_rect(width, height, radius, count=24):
    points = []
    for corner, (cx, cy) in enumerate((
        (width - radius, radius), (width - radius, height - radius), (radius, height - radius), (radius, radius),
    )):
        for step in range(count):
            angle = math.radians(corner * 90 - 90 + step * 90 / (count - 1))
            points.append((100 + cx + radius * math.cos(angle), 100 + cy + radius * math.sin(angle)))
    return points


def cloud(lumps=9, base=120, bump=28):
    points = []
    for index in range(720):
        angle = 2 * math.pi * index / 720
        points.append((300 + (base + bump * abs(math.sin(lumps * angle / 2))) * math.cos(angle),
                       300 + (base + bump * abs(math.sin(lumps * angle / 2))) * math.sin(angle) * 0.8))
    return points


def with_tail(points):
    tip = (points[0][0] + 90, points[0][1] + 70)
    return points[:6] + [tip] + points[6:]


class ClassifyOutlineTests(unittest.TestCase):
    def test_upright_rectangles_are_narrate(self):
        self.assertEqual(classify_outline(rotated_rect(260, 120, 0)), NARRATE)
        self.assertEqual(classify_outline(rotated_rect(120, 260, 90)), NARRATE)
        self.assertEqual(classify_outline(rotated_rect(260, 120, 3)), NARRATE)

    def test_a_rectangle_with_rounded_corners_is_still_narrate(self):
        self.assertEqual(classify_outline(rounded_rect(260, 120, 14)), NARRATE)

    def test_a_tilted_rectangle_is_not_classified(self):
        self.assertIsNone(classify_outline(rotated_rect(260, 120, 25)))

    def test_circles_ellipses_and_noisy_ellipses_are_conversation(self):
        self.assertEqual(classify_outline(ellipse(120, 120)), CONVERSATION)
        self.assertEqual(classify_outline(ellipse(160, 90)), CONVERSATION)
        self.assertEqual(classify_outline(ellipse(160, 90, count=400, noise=0.8)), CONVERSATION)
        self.assertEqual(classify_outline(ellipse(140, 100, count=24)), CONVERSATION)

    def test_a_bubble_with_a_tail_and_a_cloud_are_conversation(self):
        self.assertEqual(classify_outline(with_tail(ellipse(140, 100))), CONVERSATION)
        self.assertEqual(classify_outline(cloud()), CONVERSATION)

    def test_stars_and_jagged_bursts_are_scream(self):
        for tips in (5, 8, 12, 16):
            self.assertEqual(classify_outline(star(tips)), SCREAM, tips)
        self.assertEqual(classify_outline(star(10, outer=140, inner=105)), SCREAM)

    def test_a_tilted_star_and_an_uneven_burst_are_scream(self):
        self.assertEqual(classify_outline(star(7, turn=0.4)), SCREAM)
        rng = np.random.default_rng(3)
        burst = [(300 + r * math.cos(a), 300 + r * math.sin(a)) for a, r in (
            (2 * math.pi * i / 28, (150 if i % 2 == 0 else 85) + rng.normal(0, 8)) for i in range(28)
        )]
        self.assertEqual(classify_outline(burst), SCREAM)

    def test_noise_is_not_classified(self):
        self.assertIsNone(classify_outline([(0, 0), (3, 0), (3, 3), (0, 3)]))


def rasterised(points, size=640, scale=1.0):
    """The outline a mask bitmap gives: drawn in pixels, then traced again like the mask tools do."""
    import cv2

    canvas = np.zeros((size, size), np.uint8)
    cv2.fillPoly(canvas, [np.round(np.array(points) * scale).astype(np.int32)], 255)
    contours, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return max(contours, key=cv2.contourArea).reshape(-1, 2)


class TracedMaskTests(unittest.TestCase):
    def test_pixel_traced_shapes_keep_their_type(self):
        self.assertEqual(classify_outline(rasterised(rotated_rect(260, 120, 0))), NARRATE)
        self.assertEqual(classify_outline(rasterised(ellipse(150, 100))), CONVERSATION)
        self.assertEqual(classify_outline(rasterised(ellipse(40, 28), scale=1.0)), CONVERSATION)
        self.assertEqual(classify_outline(rasterised(star(9))), SCREAM)
        self.assertEqual(classify_outline(rasterised(star(12, outer=120, inner=70))), SCREAM)
        self.assertIsNone(classify_outline(rasterised(rotated_rect(260, 120, 30))))


class BlockApplyTests(unittest.TestCase):
    def _block(self, outline):
        from PyQt6.QtCore import QRectF

        from manga_editor.models import TextBlock

        block = TextBlock(QRectF(250, 250, 100, 60), "text")
        block.mask_polygons = [[list(point) for point in outline]]
        return block

    def test_blocks_without_a_mask_are_left_alone_and_rect_masks_are_narrate(self):
        from PyQt6.QtCore import QRectF

        from manga_editor.models import TextBlock

        plain = TextBlock(QRectF(0, 0, 50, 20), "none")
        boxed = TextBlock(QRectF(0, 0, 50, 20), "boxed")
        boxed.mask_rects = [[10, 10, 120, 60], [20, 70, 100, 40]]
        groups = auto_style.classify_blocks([plain, boxed])
        self.assertEqual(groups[None], [plain])
        self.assertEqual(groups[NARRATE], [boxed])

    def test_the_largest_polygon_decides(self):
        block = self._block(ellipse(150, 100))
        block.mask_polygons.append([list(point) for point in rotated_rect(20, 20, 0, cx=50, cy=50)])
        self.assertEqual(auto_style.classify_block(block), CONVERSATION)

    def test_mapping_styles_each_type_and_skips_unmapped_ones(self):
        lang = 0
        blocks = [
            self._block(rotated_rect(260, 120, 0)), self._block(ellipse(150, 100)), self._block(star(8)),
            self._block(rotated_rect(260, 120, 30)),
        ]
        for block in blocks:
            block.html_text = {lang: "<p>rich</p>"}
        styles = {
            "Caption": {"font_family": "Arial", "font_bold": True, "text_color": "#112233"},
            "Shout": {"font_family": "Impact", "font_size": 40, "text_color": "#ff0000"},
        }
        done = auto_style.apply_auto_style(
            blocks, {NARRATE: "Caption", SCREAM: "Shout", CONVERSATION: ""}, styles, lang,
        )
        self.assertEqual(done, {NARRATE: 1, CONVERSATION: 0, SCREAM: 1})
        narrate, talk, scream, tilted = blocks
        self.assertEqual((narrate.font_family, narrate.font_bold), ("Arial", True))
        self.assertEqual((scream.font_family, scream.get_font_size(lang)), ("Impact", 40))
        self.assertNotIn(lang, narrate.html_text)
        self.assertIn(lang, talk.html_text)
        self.assertIn(lang, tilted.html_text)
        self.assertNotEqual(talk.font_family, "Arial")


if __name__ == "__main__":
    unittest.main()

