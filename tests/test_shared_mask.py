import unittest

from PyQt6.QtCore import QRectF

from manga_editor.mask_geometry import fit_rect_inside_mask, mask_neighbors
from manga_editor.models import (
    TextBlock,
    assign_mask_ids,
    blocks_sharing_mask,
    sync_shared_masks,
    unify_shared_masks,
)

BUBBLE = [[375, 954], [717, 954], [717, 1201], [375, 1201]]
BUBBLE_RECT = [375, 954, 342, 247]


def make_block(rect, mask=BUBBLE_RECT, polygon=BUBBLE, text="x"):
    block = TextBlock(QRectF(*rect), text)
    block.mask_rects = [list(mask)] if mask else []
    block.mask_polygons = [[list(point) for point in polygon]] if polygon else []
    return block


class MaskIdTests(unittest.TestCase):
    def test_ids_follow_page_mask_textbox_pattern(self):
        right = make_block((568, 963, 145, 144))
        left = make_block((386, 1027, 142, 171))
        other = make_block((10, 10, 40, 40), mask=[0, 0, 80, 80], polygon=[[0, 0], [80, 0], [80, 80]])

        assign_mask_ids([right, left, other], page_no=7)

        self.assertEqual(right.mask_id, "7_1")
        self.assertEqual(left.mask_id, "7_1")
        self.assertEqual(other.mask_id, "7_2")
        self.assertEqual(right.textbox_id, "7_1_1")
        self.assertEqual(left.textbox_id, "7_1_2")
        self.assertEqual(other.textbox_id, "7_2_1")

    def test_ids_are_stable_when_blocks_are_reordered_or_added(self):
        first = make_block((0, 0, 30, 30))
        second = make_block((100, 0, 30, 30))
        assign_mask_ids([first, second], page_no=1)
        added = make_block((200, 0, 30, 30))

        assign_mask_ids([added, second, first], page_no=1)

        self.assertEqual((first.textbox_id, second.textbox_id), ("1_1_1", "1_1_2"))
        self.assertEqual(added.mask_id, "1_1")
        self.assertEqual(added.textbox_id, "1_1_3")

    def test_page_prefix_is_refreshed_without_renumbering(self):
        block = make_block((0, 0, 30, 30))
        assign_mask_ids([block], page_no=3)

        assign_mask_ids([block], page_no=9)

        self.assertEqual((block.mask_id, block.textbox_id), ("9_1", "9_1_1"))

    def test_different_masks_with_a_colliding_id_are_not_merged(self):
        first = make_block((0, 0, 30, 30))
        second = make_block((300, 0, 30, 30), mask=[300, 0, 50, 50], polygon=[[300, 0], [350, 0], [350, 50]])
        first.mask_id = second.mask_id = "1_1"

        assign_mask_ids([first, second], page_no=1)

        self.assertNotEqual(first.mask_id, second.mask_id)

    def test_unmasked_text_boxes_use_mask_number_zero(self):
        block = make_block((0, 0, 30, 30), mask=None, polygon=None)

        assign_mask_ids([block], page_no=2)

        self.assertEqual((block.mask_id, block.textbox_id), ("", "2_0_1"))

    def test_ids_survive_serialisation(self):
        block = make_block((0, 0, 30, 30))
        assign_mask_ids([block], page_no=4)

        restored = TextBlock.from_dict(block.to_dict())

        self.assertEqual((restored.mask_id, restored.textbox_id), ("4_1", "4_1_1"))

    def test_legacy_project_without_ids_loads_with_empty_ids(self):
        data = make_block((0, 0, 30, 30)).to_dict()
        del data["mask_id"], data["textbox_id"]

        restored = TextBlock.from_dict(data)

        self.assertEqual((restored.mask_id, restored.textbox_id), ("", ""))


class SharedMaskSyncTests(unittest.TestCase):
    def setUp(self):
        self.right = make_block((568, 963, 145, 144))
        self.left = make_block((386, 1027, 142, 171))
        self.alone = make_block((10, 10, 40, 40), mask=[0, 0, 80, 80], polygon=[[0, 0], [80, 0], [80, 80]])
        self.blocks = [self.right, self.left, self.alone]
        assign_mask_ids(self.blocks, page_no=1)

    def test_blocks_sharing_mask_finds_peers_only(self):
        self.assertEqual(blocks_sharing_mask(self.right, self.blocks), [self.left])
        self.assertEqual(blocks_sharing_mask(self.alone, self.blocks), [])

    def test_editing_one_mask_updates_the_other_text_box(self):
        self.right.mask_polygons[0][0][0] += 25
        self.right.mask_rects = [[400, 954, 317, 247]]
        self.right.mask_fill_color = "#FF0000"

        sync_shared_masks(self.blocks, [self.right])

        self.assertEqual(self.left.mask_rects, [[400, 954, 317, 247]])
        self.assertEqual(self.left.mask_polygons, self.right.mask_polygons)
        self.assertEqual(self.left.mask_fill_color, "#FF0000")
        self.assertIsNot(self.left.mask_polygons, self.right.mask_polygons)
        self.assertEqual(self.alone.mask_rects, [[0, 0, 80, 80]])

    def test_unify_gives_each_text_box_the_union_of_painted_pieces(self):
        self.right.mask_rects, self.right.mask_polygons = [[0, 0, 10, 10]], []
        self.left.mask_rects, self.left.mask_polygons = [[20, 0, 10, 10]], []

        unify_shared_masks(self.blocks)

        self.assertEqual(self.right.mask_rects, [[0, 0, 10, 10], [20, 0, 10, 10]])
        self.assertEqual(self.left.mask_rects, self.right.mask_rects)


class SharedMaskFitTests(unittest.TestCase):
    def test_shared_mask_is_split_so_text_boxes_do_not_overlap(self):
        right = make_block((568, 963, 145, 144))
        left = make_block((386, 1027, 142, 171))

        whole = fit_rect_inside_mask(right, font_size=20)
        right_share = fit_rect_inside_mask(right, font_size=20, sibling_rects=[QRectF(left.rect)])
        left_share = fit_rect_inside_mask(left, font_size=20, sibling_rects=[QRectF(right.rect)])

        self.assertEqual(whole.toRect(), QRectF(*BUBBLE_RECT).toRect())
        self.assertTrue(right_share.intersected(left_share).isEmpty())
        self.assertGreater(right_share.left(), left_share.right())

    def test_each_share_stays_on_the_side_of_its_own_text_box(self):
        right = make_block((568, 963, 145, 144))
        left = make_block((386, 1027, 142, 171))

        right_share = fit_rect_inside_mask(right, font_size=20, sibling_rects=[QRectF(left.rect)])
        left_share = fit_rect_inside_mask(left, font_size=20, sibling_rects=[QRectF(right.rect)])

        self.assertGreater(right_share.center().x(), QRectF(*BUBBLE_RECT).center().x())
        self.assertLess(left_share.center().x(), QRectF(*BUBBLE_RECT).center().x())

    def test_three_text_boxes_get_three_disjoint_shares(self):
        boxes = [make_block((380 + index * 110, 960, 100, 230)) for index in range(3)]
        shares = []
        for index, block in enumerate(boxes):
            siblings = [QRectF(other.rect) for other in boxes if other is not block]
            shares.append(fit_rect_inside_mask(block, font_size=20, sibling_rects=siblings))

        for first in range(3):
            for second in range(first + 1, 3):
                self.assertTrue(shares[first].intersected(shares[second]).isEmpty())

    def test_without_siblings_the_whole_mask_is_used(self):
        block = make_block((568, 963, 145, 144))

        self.assertEqual(
            fit_rect_inside_mask(block, font_size=20),
            fit_rect_inside_mask(block, font_size=20, sibling_rects=()),
        )


class FitStaysNearOldPositionTests(unittest.TestCase):
    # Hourglass: a small upper lobe, a narrow neck, and a much larger lower lobe.
    LOBES = [
        [0, 0], [200, 0], [200, 120], [120, 120], [120, 200], [360, 200],
        [360, 460], [0, 460], [0, 200], [80, 200], [80, 120], [0, 120],
    ]
    MASK = [0, 0, 360, 460]

    def block(self, rect, polygon=None, mask=None):
        return make_block(rect, mask=mask or self.MASK, polygon=polygon or self.LOBES)

    def test_box_in_the_small_lobe_is_not_pulled_into_the_large_lobe(self):
        upper = self.block((40, 20, 120, 80))

        fitted = fit_rect_inside_mask(upper, font_size=12)

        self.assertTrue(fitted.contains(upper.rect.center()))
        self.assertLess(fitted.bottom(), 200)

    def test_without_the_anchor_the_largest_lobe_would_win(self):
        upper = self.block((40, 20, 120, 80))

        unanchored = fit_rect_inside_mask(upper, font_size=12, anchor_to_block=False)

        self.assertFalse(unanchored.contains(upper.rect.center()))
        self.assertGreaterEqual(unanchored.top(), 199)

    def test_overlapping_masks_of_different_shape_still_split_between_boxes(self):
        upper = self.block((40, 20, 120, 80))
        lower = self.block((60, 300, 200, 100), polygon=[[0, 200], [360, 200], [360, 460], [0, 460]], mask=[0, 200, 360, 260])
        blocks = [upper, lower]

        self.assertEqual(mask_neighbors(upper, blocks), [lower])
        self.assertEqual(mask_neighbors(lower, blocks), [upper])
        upper_fit = fit_rect_inside_mask(upper, font_size=12, sibling_rects=[QRectF(lower.rect)])
        lower_fit = fit_rect_inside_mask(lower, font_size=12, sibling_rects=[QRectF(upper.rect)])
        self.assertTrue(upper_fit.intersected(lower_fit).isEmpty())
        self.assertTrue(upper_fit.contains(upper.rect.center()))
        self.assertTrue(lower_fit.contains(lower.rect.center()))

    def test_unrelated_text_boxes_are_not_neighbors(self):
        first = self.block((40, 20, 120, 80))
        far = make_block((900, 900, 50, 50), mask=[880, 880, 100, 100], polygon=[[880, 880], [980, 880], [980, 980], [880, 980]])

        self.assertEqual(mask_neighbors(first, [first, far]), [])

    def test_text_box_without_a_mask_inside_the_bubble_counts_as_a_neighbor(self):
        bubble = self.block((40, 20, 120, 80))
        loose = TextBlock(QRectF(300, 300, 40, 40), "loose")

        self.assertEqual(mask_neighbors(bubble, [bubble, loose]), [loose])

    def test_anchor_outside_the_mask_falls_back_to_the_nearest_mask_pixel(self):
        outside = self.block((380, 0, 40, 40))

        fitted = fit_rect_inside_mask(outside, font_size=12)

        self.assertIsNotNone(fitted)
        self.assertLessEqual(fitted.right(), 361)

    def test_fit_that_already_fills_the_mask_is_unchanged_by_the_anchor(self):
        block = make_block((568, 963, 145, 144))

        self.assertEqual(
            fit_rect_inside_mask(block, font_size=20),
            fit_rect_inside_mask(block, font_size=20, anchor_to_block=False),
        )


if __name__ == "__main__":
    unittest.main()
