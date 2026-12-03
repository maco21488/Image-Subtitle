import unittest

from PyQt6.QtCore import QPointF, QRectF

from manga_editor.canvas import resize_handle_points, resized_rect


class ResizedRectTests(unittest.TestCase):
    def setUp(self):
        self.rect = QRectF(100, 100, 200, 100)  # 2:1

    def test_eight_handles_with_edge_midpoints(self):
        points = resize_handle_points(self.rect)
        self.assertEqual(len(points), 8)
        self.assertEqual(points[4], (200.0, 100.0))
        self.assertEqual(points[5], (300.0, 150.0))
        self.assertEqual(points[6], (200.0, 200.0))
        self.assertEqual(points[7], (100.0, 150.0))

    def test_corner_drag_anchors_the_opposite_corner(self):
        new = resized_rect(self.rect, 2, QPointF(400, 260))
        self.assertEqual((new.left(), new.top(), new.width(), new.height()), (100, 100, 300, 160))

    def test_edge_drag_changes_one_dimension_only(self):
        right = resized_rect(self.rect, 5, QPointF(350, 999))
        self.assertEqual((right.left(), right.top(), right.width(), right.height()), (100, 100, 250, 100))
        top = resized_rect(self.rect, 4, QPointF(-5, 60))
        self.assertEqual((top.left(), top.top(), top.width(), top.height()), (100, 60, 200, 140))

    def test_shift_keeps_the_ratio_from_a_corner(self):
        new = resized_rect(self.rect, 2, QPointF(500, 250), keep_ratio=True)
        self.assertAlmostEqual(new.width() / new.height(), 2.0)
        self.assertEqual((new.left(), new.top()), (100, 100))
        self.assertAlmostEqual(new.width(), 400)

    def test_shift_on_an_edge_scales_the_other_side_around_the_center(self):
        new = resized_rect(self.rect, 5, QPointF(400, 0), keep_ratio=True)
        self.assertAlmostEqual(new.width(), 300)
        self.assertAlmostEqual(new.height(), 150)
        self.assertAlmostEqual(new.center().y(), 150)
        self.assertAlmostEqual(new.left(), 100)

    def test_ctrl_resizes_from_the_center(self):
        new = resized_rect(self.rect, 2, QPointF(350, 225), from_center=True)
        self.assertEqual(new.center(), self.rect.center())
        self.assertEqual((new.width(), new.height()), (300, 150))

    def test_ctrl_shift_combine(self):
        new = resized_rect(self.rect, 2, QPointF(400, 200), keep_ratio=True, from_center=True)
        self.assertEqual(new.center(), self.rect.center())
        self.assertAlmostEqual(new.width() / new.height(), 2.0)

    def test_minimum_size_is_kept(self):
        new = resized_rect(self.rect, 2, QPointF(101, 101), keep_ratio=True)
        self.assertGreaterEqual(new.width(), 10)
        self.assertGreaterEqual(new.height(), 10)
        self.assertAlmostEqual(new.width() / new.height(), 2.0)


if __name__ == "__main__":
    unittest.main()
