import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QApplication

from manga_editor.main_window import MangaEditorPro
from manga_editor.pen_path import flatten, mirrored_handle

_app = QApplication.instance() or QApplication([])


class PenPathTests(unittest.TestCase):
    def test_corner_nodes_give_straight_edges(self):
        nodes = [[0, 0, 0, 0], [10, 0, 10, 0], [10, 10, 10, 10]]
        points = flatten(nodes, closed=True)
        self.assertEqual(points[0], [0.0, 0.0])
        self.assertTrue(all(-1e-9 <= p[0] <= 10 + 1e-9 and -1e-9 <= p[1] <= 10 + 1e-9 for p in points))
        self.assertIn([10.0, 0.0], [[round(x, 6), round(y, 6)] for x, y in points])

    def test_dragged_handle_bends_the_segment(self):
        straight = flatten([[0, 0, 0, 0], [20, 0, 20, 0]], closed=False)
        curved = flatten([[0, 0, 0, -15], [20, 0, 20, 0]], closed=False)
        self.assertTrue(all(abs(y) < 1e-9 for _, y in straight))
        self.assertLess(min(y for _, y in curved), -3)
        self.assertEqual(curved[-1], [20.0, 0.0])

    def test_incoming_handle_mirrors_the_outgoing_one(self):
        self.assertEqual(mirrored_handle((5, 5, 8, 9)), (2, 1))


class PenToolTests(unittest.TestCase):
    def _stub(self, erase=False):
        stub = SimpleNamespace(
            mask_bitmap=np.zeros((40, 40), np.uint8), mask_brush_erase=erase, _pen_nodes=[], _pen_hover=QPointF(1, 1),
            zoom_factor=1.0, update_display=mock.Mock(), show_toast=mock.Mock(), save_mask_undo=mock.Mock(),
        )
        return stub

    def test_commit_fills_the_closed_path(self):
        stub = self._stub()
        for x, y in ((5, 5), (30, 5), (30, 30), (5, 30)):
            MangaEditorPro.pen_add_node(stub, QPointF(x, y))
        MangaEditorPro.pen_commit(stub)
        self.assertEqual(stub.mask_bitmap[15, 15], 255)
        self.assertEqual(stub.mask_bitmap[35, 35], 0)
        self.assertEqual(stub._pen_nodes, [])
        stub.save_mask_undo.assert_called_once()

    def test_commit_in_erase_mode_clears_pixels(self):
        stub = self._stub(erase=True)
        stub.mask_bitmap[:] = 255
        for x, y in ((5, 5), (30, 5), (30, 30)):
            MangaEditorPro.pen_add_node(stub, QPointF(x, y))
        MangaEditorPro.pen_commit(stub)
        self.assertEqual(stub.mask_bitmap[10, 20], 0)
        self.assertEqual(stub.mask_bitmap[35, 5], 255)

    def test_commit_needs_three_points(self):
        stub = self._stub()
        MangaEditorPro.pen_add_node(stub, QPointF(5, 5))
        MangaEditorPro.pen_add_node(stub, QPointF(20, 5))
        MangaEditorPro.pen_commit(stub)
        self.assertEqual(int(stub.mask_bitmap.sum()), 0)
        stub.show_toast.assert_called_once()
        self.assertEqual(len(stub._pen_nodes), 2)

    def test_clicking_the_first_anchor_closes_the_path(self):
        stub = self._stub()
        for x, y in ((5, 5), (30, 5), (30, 30)):
            MangaEditorPro.pen_add_node(stub, QPointF(x, y))
        self.assertTrue(MangaEditorPro.pen_close_hit(stub, QPointF(6, 6)))
        self.assertFalse(MangaEditorPro.pen_close_hit(stub, QPointF(20, 20)))

    def test_drag_sets_the_outgoing_handle_of_the_last_node(self):
        stub = self._stub()
        MangaEditorPro.pen_add_node(stub, QPointF(10, 10))
        MangaEditorPro.pen_set_last_handle(stub, QPointF(20, 4))
        self.assertEqual(stub._pen_nodes[-1], [10.0, 10.0, 20.0, 4.0])


if __name__ == "__main__":
    unittest.main()
