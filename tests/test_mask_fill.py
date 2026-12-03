import unittest

import cv2
import numpy as np

from manga_editor.mask_fill import find_closed_region


def bubble_page(size=1000, gap=0, text=True):
    """White page with a black elliptical outline (3 px at 1000 px), an optional gap in it and letters inside."""
    scale = size / 1000.0
    page = np.full((size, size, 3), 255, np.uint8)
    center, axes = (int(500 * scale), int(500 * scale)), (int(200 * scale), int(150 * scale))
    cv2.ellipse(page, center, axes, 0, 0, 360, (0, 0, 0), max(1, int(round(3 * scale))))
    if gap:
        cx, cy = center
        page[cy - gap // 2:cy - gap // 2 + gap, cx + axes[0] - 8:cx + axes[0] + 8] = 255
    if text:
        for index in range(3):
            y = int((457 + index * 30) * scale)
            cv2.line(page, (int(420 * scale), y), (int(580 * scale), y), (0, 0, 0), max(1, int(round(3 * scale))))
    return page, center, axes


class ClosedRegionTests(unittest.TestCase):
    def interior(self, size, axes_shrink=0):
        scale = size / 1000.0
        mask = np.zeros((size, size), np.uint8)
        cv2.ellipse(mask, (int(500 * scale), int(500 * scale)),
                    (int(200 * scale) - axes_shrink, int(150 * scale) - axes_shrink), 0, 0, 360, 1, -1)
        return mask.astype(bool)

    def test_fills_the_whole_bubble_including_the_letters(self):
        page, _, _ = bubble_page()
        region = find_closed_region(page, (500, 500))
        self.assertIsNotNone(region)
        inside = self.interior(1000, axes_shrink=8)
        self.assertTrue(region[inside].all())  # text rows included
        self.assertFalse(region[~self.interior(1000)].any())  # nothing outside the outline

    def test_the_mask_is_pulled_in_from_the_outline(self):
        page, center, axes = bubble_page(text=False)
        region = find_closed_region(page, (500, 500))
        row = region[center[1]]
        right_edge = int(np.nonzero(row)[0].max())
        outline_inner_edge = center[0] + axes[0] - 2  # the 3 px outline starts about here
        self.assertLessEqual(right_edge, outline_inner_edge - 1)
        self.assertGreaterEqual(right_edge, outline_inner_edge - 4)

    def test_click_on_a_letter_still_gives_the_bubble(self):
        page, _, _ = bubble_page()
        region = find_closed_region(page, (500, 457))  # on a letter stroke
        self.assertIsNotNone(region)
        self.assertTrue(region[self.interior(1000, axes_shrink=8)].all())

    def test_a_gap_of_3_px_is_closed(self):
        page, _, _ = bubble_page(gap=3)
        region = find_closed_region(page, (500, 500))
        self.assertIsNotNone(region)
        self.assertFalse(region[~self.interior(1000, axes_shrink=-3)].any())

    def test_a_wide_gap_means_no_closed_region(self):
        page, _, _ = bubble_page(gap=14)
        self.assertIsNone(find_closed_region(page, (500, 500)))

    def test_tolerance_scales_with_the_page_size(self):
        page, _, _ = bubble_page(size=2000, gap=6)
        region = find_closed_region(page, (1000, 1000))
        self.assertIsNotNone(region)
        self.assertFalse(region[~self.interior(2000, axes_shrink=-6)].any())

    def test_the_open_page_is_not_a_region(self):
        page, _, _ = bubble_page()
        self.assertIsNone(find_closed_region(page, (50, 50)))
        self.assertIsNone(find_closed_region(page, (-5, 10)))


if __name__ == "__main__":
    unittest.main()
