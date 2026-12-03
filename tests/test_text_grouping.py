import time
import unittest

import numpy as np

from manga_editor import text_grouping


def box(x, y, w, h):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def rows(x, y, widths, height=20, pitch=26):
    """Horizontal lines stacked downwards, each centred on x + 50."""
    return [box(x + 50 - w / 2, y + i * pitch, w, height) for i, w in enumerate(widths)]


def columns(right, y, heights, width=20, pitch=26):
    """Vertical lines placed from `right` towards the left."""
    return [box(right - i * pitch - width, y, width, h) for i, h in enumerate(heights)]


def as_sets(groups):
    return sorted(sorted(group.indices) for group in groups)


class GroupLinesTests(unittest.TestCase):
    def test_stacked_rows_become_one_group_even_when_their_lengths_differ(self):
        groups = text_grouping.group_lines(rows(0, 0, [90, 60, 80, 30]))
        self.assertEqual(as_sets(groups), [[0, 1, 2, 3]])
        self.assertFalse(groups[0].vertical)
        self.assertEqual(groups[0].indices, [0, 1, 2, 3])

    def test_neighbouring_columns_become_one_group_read_right_to_left(self):
        groups = text_grouping.group_lines(columns(200, 0, [100, 90, 100, 60]))
        self.assertEqual(as_sets(groups), [[0, 1, 2, 3]])
        self.assertTrue(groups[0].vertical)
        self.assertEqual(groups[0].indices, [0, 1, 2, 3])

    def test_two_column_sets_with_a_wide_gap_stay_separate(self):
        right = columns(300, 0, [100, 100, 100])
        left = columns(120, 0, [100, 100])
        groups = text_grouping.group_lines(right + left)
        self.assertEqual(as_sets(groups), [[0, 1, 2], [3, 4]])

    def test_two_row_blocks_with_a_big_vertical_gap_stay_separate(self):
        top = rows(0, 0, [80, 80, 80])
        bottom = rows(0, 140, [80, 80])
        self.assertEqual(as_sets(text_grouping.group_lines(top + bottom)), [[0, 1, 2], [3, 4]])

    def test_staggered_blocks_are_not_merged_into_one_paragraph(self):
        first = rows(0, 0, [80, 80])
        second = [box(110, 36, 70, 20), box(110, 62, 70, 20)]
        self.assertEqual(as_sets(text_grouping.group_lines(first + second)), [[0, 1], [2, 3]])

    def test_lines_of_different_size_do_not_merge(self):
        small = box(0, 0, 80, 14)
        large = box(0, 20, 80, 30)
        self.assertEqual(as_sets(text_grouping.group_lines([small, large])), [[0], [1]])

    def test_horizontal_and_vertical_lines_do_not_merge(self):
        self.assertEqual(as_sets(text_grouping.group_lines([box(0, 0, 100, 20), box(110, 0, 20, 100)])), [[0], [1]])

    def test_two_pieces_of_one_row_merge(self):
        groups = text_grouping.group_lines([box(0, 0, 40, 20), box(50, 0, 40, 20)])
        self.assertEqual(as_sets(groups), [[0, 1]])
        self.assertEqual(groups[0].indices, [0, 1])

    def test_slightly_rotated_rows_still_merge(self):
        angle = np.radians(6)
        rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
        tilted = [(np.array(poly, float) @ rotation.T).tolist() for poly in rows(0, 0, [90, 70, 80])]
        self.assertEqual(as_sets(text_grouping.group_lines(tilted)), [[0, 1, 2]])

    def test_empty_input(self):
        self.assertEqual(text_grouping.group_lines([]), [])


class BubbleAssignmentTests(unittest.TestCase):
    def test_lines_are_assigned_to_the_bubble_that_holds_them(self):
        bubbles = [box(0, 0, 120, 120), box(200, 0, 120, 120)]
        polygons = [box(20, 20, 60, 14), box(220, 30, 60, 14), box(130, 300, 60, 14)]
        self.assertEqual(text_grouping.assign_to_bubbles(polygons, bubbles), [0, 1, -1])

    def test_text_poking_slightly_out_of_a_bubble_still_belongs_to_it(self):
        self.assertEqual(text_grouping.assign_to_bubbles([box(-4, 20, 60, 14)], [box(0, 0, 120, 120)]), [0])

    def test_the_inner_bubble_wins_when_bubbles_overlap(self):
        outer, inner = box(0, 0, 300, 300), box(100, 100, 100, 100)
        self.assertEqual(text_grouping.assign_to_bubbles([box(120, 130, 60, 14)], [outer, inner]), [1])

    def test_no_bubbles_means_every_line_is_free(self):
        self.assertEqual(text_grouping.assign_to_bubbles([box(0, 0, 10, 10)], []), [-1])


class ShapeHelperTests(unittest.TestCase):
    def test_outline_closes_the_gap_between_rows_and_grows_slightly(self):
        polygon = text_grouping.outline(rows(0, 50, [80, 80, 80]), (300, 300), close=8, grow=4)
        xs, ys = [p[0] for p in polygon], [p[1] for p in polygon]
        self.assertLessEqual(min(xs), 10 - 3)
        self.assertLessEqual(min(ys), 50 - 3)
        self.assertGreaterEqual(max(ys), 50 + 2 * 26 + 20 + 3)

    def test_outline_of_huge_lettering_stays_fast(self):
        # A kernel as wide as the font once made cv2.morphologyEx run for minutes on big titles and sound effects.
        began = time.perf_counter()
        polygon = text_grouping.outline([box(300, 200, 2200, 700), box(300, 950, 1800, 700)], (3000, 2000), close=300, grow=150)
        self.assertLess(time.perf_counter() - began, 3.0)
        xs = [p[0] for p in polygon]
        self.assertLessEqual(min(xs), 300)
        self.assertGreaterEqual(max(xs), 2500)

    def test_dilate_mask_grows_by_the_radius(self):
        mask = np.zeros((60, 60), np.uint8)
        mask[30, 30] = 255
        grown = text_grouping.dilate_mask(mask, 10)
        self.assertEqual(grown[30, 40], 255)
        self.assertEqual(grown[30, 45], 0)
        self.assertEqual(grown[30, 20], 255)
        self.assertIs(text_grouping.dilate_mask(mask, 0), mask)

    def test_outline_stays_inside_the_image(self):
        polygon = text_grouping.outline([box(0, 0, 50, 20)], (60, 30), close=5, grow=10)
        self.assertTrue(all(0 <= x <= 60 and 0 <= y <= 30 for x, y in polygon))

    def test_font_size_is_the_line_thickness(self):
        self.assertAlmostEqual(text_grouping.font_size([box(0, 0, 100, 20), box(0, 30, 80, 20)]), 20.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
