import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from manga_editor.inline_editor import FormatToolbar, InlineTextEditor
from manga_editor.models import TextBlock

_app = QApplication.instance() or QApplication([])


class _App:
    zoom_factor = 0.5
    canvas_preview_offset = QPointF(0, 0)


class InlineEditorDeleteTests(unittest.TestCase):
    def setUp(self):
        self.canvas = QWidget()
        self.canvas.resize(800, 800)
        self.addCleanup(self.canvas.close)
        block = TextBlock(QRectF(10, 10, 300, 400), "gốc")
        block.font_family = "Comic Sans MS"
        block.translations = ["CHÚ Ý:\n1. một\n2. hai", ""]
        self.editor = InlineTextEditor(self.canvas, block, _App(), 1)
        self.editor.begin_editing()
        self.editor.attach_toolbar(FormatToolbar())

    def _select(self, start, end):
        cursor = self.editor.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cursor)

    def test_emptying_the_first_line_of_a_multi_line_box_does_not_crash(self):
        # Crashed natively (access violation) when the toolbar read the font family of the emptied paragraph.
        self._select(6, 0)
        QTest.keyClick(self.editor, Qt.Key.Key_Delete)
        self.assertEqual(self.editor.toPlainText(), "\n1. một\n2. hai")

    def test_backspace_on_a_whole_middle_line_does_not_crash(self):
        self._select(7, 13)
        QTest.keyClick(self.editor, Qt.Key.Key_Backspace)
        self.assertEqual(self.editor.toPlainText(), "CHÚ Ý:\n\n2. hai")


class _Event:
    def __init__(self, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier):
        self._button, self._modifiers = button, modifiers

    def button(self):
        return self._button

    def buttons(self):
        return self._button

    def modifiers(self):
        return self._modifiers


class _ZoomApp:
    def __init__(self, zoom=1.0, offset=QPointF(0, 0)):
        self.zoom_factor = zoom
        self.canvas_preview_offset = offset


class InlineEditorLayoutTests(unittest.TestCase):
    TEXT = "một hai ba bốn năm sáu bảy tám chín mười mười một mười hai"

    def _editor(self, text, rect=QRectF(10, 10, 120, 40), html=None, zoom=1.0, angle=0.0, lang=0):
        canvas = QWidget()
        canvas.resize(800, 800)
        self.addCleanup(canvas.close)
        block = TextBlock(rect, text)
        block.font_size = 20
        block.h_align = "center"
        block.angle = angle
        if html is not None:
            block.html_text = {0: html}
        editor = InlineTextEditor(canvas, block, _ZoomApp(zoom, QPointF(7, 3)), lang)
        editor.begin_editing()
        return editor, block

    def test_editor_covers_the_canvas_and_keeps_image_units_at_any_zoom(self):
        for zoom in (0.5, 1.0, 2.7):
            editor, _ = self._editor("Hello", zoom=zoom)
            self.assertEqual(editor.geometry(), editor.parentWidget().rect())
            self.assertEqual(editor.document().defaultFont().pointSizeF(), 20.0)
            self.assertEqual(editor.currentCharFormat().fontPointSize(), 20.0)

        editor, _ = self._editor("Hello")
        editor.parentWidget().resize(1000, 700)
        editor.sync_view()
        self.assertEqual(editor.geometry(), editor.parentWidget().rect())

    def test_commit_returns_the_html_in_image_units(self):
        editor, _ = self._editor("Hello", zoom=0.5)
        committed = []
        editor.editing_finished.connect(lambda _block, html: committed.append(html))
        editor.commit()
        self.assertIn("font-size:20pt", committed[0])

    def test_text_column_is_the_one_the_canvas_draws(self):
        from types import SimpleNamespace
        from PyQt6.QtGui import QFont
        from manga_editor.main_window import MangaEditorPro
        from manga_editor import text_layout

        for text in (self.TEXT, "ok", "một\nhai ba\n\nbốn"):
            editor, block = self._editor(text, rect=QRectF(10, 10, 121.4, 60))
            window = SimpleNamespace(_make_block_font=lambda b: QFont(editor._base_family, int(b.get_font_size(0))))
            drawn = MangaEditorPro._build_plain_text_doc(window, block, text)
            shown = editor.render_document()
            self.assertEqual(shown.size(), drawn.size())
            self.assertEqual(shown.textWidth(), drawn.textWidth())
            for position in range(len(text) + 1):
                self.assertEqual(
                    text_layout.caret_rect(shown, block, position, True),
                    text_layout.caret_rect(drawn, block, position, True),
                )

    def test_a_click_on_a_character_puts_the_caret_on_it_at_any_zoom_and_rotation(self):
        from manga_editor import text_layout

        for zoom, angle in ((0.5, 0.0), (1.0, 0.0), (2.7, 0.0), (1.0, 25.0), (1.7, -40.0)):
            editor, block = self._editor(self.TEXT, rect=QRectF(10, 10, 120, 90), zoom=zoom, angle=angle)
            doc = editor.document()
            to_image = text_layout.block_transform(block)
            origin = editor.doc_origin()
            for position in range(0, len(self.TEXT) + 1):
                caret = text_layout.caret_rect(doc, block, position, True)
                image_pos = to_image.map(QPointF(origin.x() + caret.x(), origin.y() + caret.y() + caret.height() / 2))
                self.assertEqual(editor.position_at(image_pos), position, (zoom, angle, position))

    def test_press_places_the_caret_and_drag_selects(self):
        from manga_editor import text_layout

        editor, block = self._editor("hello world")
        origin = editor.doc_origin()

        def point(position):
            rect = text_layout.caret_rect(editor.document(), block, position, True)
            return QPointF(origin.x() + rect.x(), origin.y() + rect.y() + rect.height() / 2)

        self.assertTrue(editor.handle_mouse("press", point(3), _Event()))
        self.assertEqual(editor.textCursor().position(), 3)
        self.assertTrue(editor.handle_mouse("move", point(8), _Event()))
        self.assertEqual((editor.textCursor().selectionStart(), editor.textCursor().selectionEnd()), (3, 8))
        self.assertTrue(editor.handle_mouse("release", point(8), _Event()))

    def test_double_click_selects_a_word_and_a_click_outside_commits(self):
        from manga_editor import text_layout

        editor, block = self._editor("hello world")
        origin = editor.doc_origin()
        rect = text_layout.caret_rect(editor.document(), block, 8, True)
        inside = QPointF(origin.x() + rect.x(), origin.y() + rect.y() + rect.height() / 2)

        self.assertTrue(editor.handle_mouse("double", inside, _Event()))
        self.assertEqual(editor.textCursor().selectedText(), "world")

        committed = []
        editor.editing_finished.connect(lambda *_: committed.append(True))
        self.assertFalse(editor.handle_mouse("press", QPointF(700, 700), _Event()))
        self.assertEqual(committed, [True])
        self.assertTrue(editor.is_closed())

    def test_plain_boxes_stay_plain_until_formatted(self):
        editor, _ = self._editor("xin chào")
        self.assertFalse(editor.uses_rich_text())

        cursor = editor.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = cursor.charFormat()
        fmt.setFontItalic(True)
        cursor.mergeCharFormat(fmt)
        self.assertTrue(editor.uses_rich_text())

    def test_a_box_that_already_has_html_stays_rich(self):
        editor, _ = self._editor("x", html="<p>x</p>")
        self.assertTrue(editor.uses_rich_text())

    def test_text_being_composed_is_part_of_the_drawn_document(self):
        editor, _ = self._editor("ab")
        cursor = editor.textCursor()
        cursor.setPosition(1)
        editor.setTextCursor(cursor)
        self.assertIs(editor.render_document(), editor.document())
        editor._preedit = "ê"
        self.assertEqual(editor.render_document().toPlainText(), "aêb")
        self.assertEqual(editor.toPlainText(), "ab")

    def test_selection_rectangles_line_up_with_the_caret_positions(self):
        from manga_editor import text_layout

        editor, block = self._editor("hello world")
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        rects = editor.selection_rects()
        self.assertEqual(len(rects), 1)
        start = text_layout.caret_rect(editor.document(), block, 0, True)
        end = text_layout.caret_rect(editor.document(), block, 5, True)
        self.assertAlmostEqual(rects[0].left(), start.x(), delta=0.01)
        self.assertAlmostEqual(rects[0].right(), end.x(), delta=0.01)

    def test_the_editor_paints_no_text_of_its_own(self):
        from PyQt6.QtGui import QImage

        editor, _ = self._editor("XXXXXXXX")
        editor.clearFocus()
        image = QImage(editor.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        editor.viewport().render(image)
        self.assertTrue(all(image.pixelColor(x, y).alpha() == 0 for x in range(0, image.width(), 7) for y in range(0, image.height(), 7)))


if __name__ == "__main__":
    unittest.main()


