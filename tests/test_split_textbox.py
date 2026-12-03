import unittest

from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication, QDialog

from manga_editor.dialogs import SplitTextBoxDialog
from manga_editor.models import (
    TextBlock,
    assign_mask_ids,
    split_block_rects,
    split_text_block,
    text_index_from_qt,
)

APP = QApplication.instance() or QApplication([])

BUBBLE = [[375, 954], [717, 954], [717, 1201], [375, 1201]]


def make_block(text="c\u1ed9t m\u1ed9t c\u1ed9t hai", rect=(100, 100, 200, 100)):
    block = TextBlock(QRectF(*rect), text)
    block.mask_rects = [[375, 954, 342, 247]]
    block.mask_polygons = [[list(point) for point in BUBBLE]]
    block.font_family = "Arial"
    block.text_color.setNamedColor("#aa0000")
    return block


class SplitRectTests(unittest.TestCase):
    def test_vertical_cut_with_first_part_on_the_right_tiles_the_rect(self):
        first, second = split_block_rects(QRectF(0, 0, 200, 100), 0, "vertical", "right", 0.4)

        self.assertEqual(first, QRectF(120, 0, 80, 100))
        self.assertEqual(second, QRectF(0, 0, 120, 100))

    def test_vertical_cut_with_first_part_on_the_left(self):
        first, second = split_block_rects(QRectF(0, 0, 200, 100), 0, "vertical", "left", 0.5)

        self.assertEqual((first, second), (QRectF(0, 0, 100, 100), QRectF(100, 0, 100, 100)))

    def test_horizontal_cut_both_directions(self):
        top_first, bottom_second = split_block_rects(QRectF(0, 0, 200, 100), 0, "horizontal", "top", 0.25)
        bottom_first, top_second = split_block_rects(QRectF(0, 0, 200, 100), 0, "horizontal", "bottom", 0.25)

        self.assertEqual((top_first, bottom_second), (QRectF(0, 0, 200, 25), QRectF(0, 25, 200, 75)))
        self.assertEqual((bottom_first, top_second), (QRectF(0, 75, 200, 25), QRectF(0, 0, 200, 75)))

    def test_extreme_ratio_is_clamped_so_no_part_vanishes(self):
        first, second = split_block_rects(QRectF(0, 0, 100, 100), 0, "vertical", "left", 1.0)

        self.assertGreater(second.width(), 0)
        self.assertLess(first.width(), 100)

    def test_rotated_box_keeps_both_parts_where_they_were_drawn(self):
        whole = QRectF(0, 0, 200, 100)
        first, second = split_block_rects(whole, 90, "vertical", "left", 0.5)

        # Rotating by 90 degrees about the centre sends the left half to the top.
        self.assertAlmostEqual(first.center().x(), 100, places=5)
        self.assertAlmostEqual(first.center().y(), 50 - 50, places=5)
        self.assertAlmostEqual(second.center().y(), 50 + 50, places=5)

    def test_unknown_orientation_is_rejected(self):
        with self.assertRaises(ValueError):
            split_block_rects(QRectF(0, 0, 10, 10), 0, "vertical", "top", 0.5)


class SplitTextBlockTests(unittest.TestCase):
    def test_text_is_cut_at_the_chosen_position_and_split_across_two_boxes(self):
        block = make_block("c\u1ed9t m\u1ed9t c\u1ed9t hai")
        block.translations = ["part one part two", ""]

        second = split_text_block(
            block, "vertical", "right", 0.5,
            {0: {"text": block.text, "cut": 7}, 1: {"text": block.translations[0], "cut": 9}},
        )

        self.assertEqual((block.text, second.text), ("c\u1ed9t m\u1ed9t", "c\u1ed9t hai"))
        self.assertEqual((block.translations[0], second.translations[0]), ("part one", "part two"))

    def test_second_box_inherits_style_and_shares_the_mask_without_aliasing(self):
        block = make_block()
        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": block.text, "cut": 7}})

        self.assertEqual(second.font_family, "Arial")
        self.assertEqual(second.text_color.name(), "#aa0000")
        self.assertEqual(second.mask_rects, block.mask_rects)
        self.assertEqual(second.mask_polygons, block.mask_polygons)
        self.assertIsNot(second.mask_polygons, block.mask_polygons)
        self.assertIsNot(second.rect, block.rect)

    def test_slots_without_a_cut_are_not_duplicated_into_the_new_box(self):
        block = make_block()
        block.translations = ["only first box keeps this"]

        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": block.text, "cut": 7}})

        self.assertEqual(block.translations[0], "only first box keeps this")
        self.assertEqual(second.translations[0], "")

    def test_rich_text_is_cut_along_with_the_plain_text(self):
        block = make_block("AAAA BBBB")
        block.html_text[0] = "<p><b>AAAA</b> <i>BBBB</i></p>"

        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": "AAAA BBBB", "cut": 5}})

        self.assertIn("AAAA", block.html_text[0])
        self.assertNotIn("BBBB", block.html_text[0])
        self.assertIn("BBBB", second.html_text[0])
        self.assertNotIn("AAAA", second.html_text[0])
        self.assertEqual((block.text, second.text), ("AAAA", "BBBB"))

    def test_stale_rich_text_is_dropped_instead_of_split_wrongly(self):
        block = make_block("AAAA BBBB")
        block.html_text[0] = "<p>something else entirely</p>"

        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": "AAAA BBBB", "cut": 5}})

        self.assertNotIn(0, block.html_text)
        self.assertNotIn(0, second.html_text)

    def test_rich_text_cut_survives_characters_outside_the_bmp(self):
        text = "\U0001F600 AAAA BBBB"
        block = make_block(text)
        block.html_text[0] = f"<p>{text}</p>"

        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": text, "cut": 7}})

        self.assertEqual((block.text, second.text), ("\U0001F600 AAAA", "BBBB"))
        self.assertIn("BBBB", second.html_text[0])
        self.assertNotIn("BBBB", block.html_text[0])

    def test_text_index_from_qt_counts_utf16_units(self):
        self.assertEqual(text_index_from_qt("\U0001F600AB", 2), 1)
        self.assertEqual(text_index_from_qt("abc", 2), 2)

    def test_new_text_box_gets_the_next_id_in_the_same_mask(self):
        block = make_block()
        other = make_block(rect=(500, 100, 50, 50))
        assign_mask_ids([block, other], page_no=5)
        second = split_text_block(block, "vertical", "right", 0.5, {0: {"text": block.text, "cut": 7}})

        assign_mask_ids([block, second, other], page_no=5)

        self.assertEqual((block.textbox_id, other.textbox_id), ("5_1_1", "5_1_2"))
        self.assertEqual((second.mask_id, second.textbox_id), ("5_1", "5_1_3"))


class SplitDialogTests(unittest.TestCase):
    def test_dialog_lists_only_filled_columns_and_defaults_to_a_word_boundary(self):
        block = make_block("alpha beta gamma delta")
        block.translations = ["", "m\u1ed9t hai"]

        dialog = SplitTextBoxDialog(block, read_right_to_left=True)

        self.assertEqual(sorted(dialog.editors), [0, 2])
        values = dialog.values()
        self.assertEqual(values["slots"][0]["text"][:values["slots"][0]["cut"]].strip(), "alpha beta")
        self.assertEqual((values["orientation"], values["first_side"]), ("vertical", "right"))

    def test_dialog_defaults_for_left_to_right_and_tall_boxes(self):
        wide = SplitTextBoxDialog(make_block(rect=(0, 0, 200, 100)), read_right_to_left=False).values()
        tall = SplitTextBoxDialog(make_block(rect=(0, 0, 60, 200)), read_right_to_left=True).values()

        self.assertEqual((wide["orientation"], wide["first_side"]), ("vertical", "left"))
        self.assertEqual((tall["orientation"], tall["first_side"]), ("horizontal", "top"))

    def test_dialog_rejects_a_cut_that_leaves_one_box_empty(self):
        dialog = SplitTextBoxDialog(make_block("alpha beta"))
        cursor = dialog.editors[0].textCursor()
        cursor.setPosition(0)
        dialog.editors[0].setTextCursor(cursor)

        from unittest.mock import patch
        with patch("manga_editor.dialogs.QMessageBox.information") as warning:
            dialog.accept()

        warning.assert_called_once()
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)


if __name__ == "__main__":
    unittest.main()
