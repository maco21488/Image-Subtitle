import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint

from manga_editor import ribbon
from manga_editor.ribbon import RibbonWidget


class FontPopupHoverTests(unittest.TestCase):
    def _stub(self, anchor):
        stub = SimpleNamespace(_font_popup_anchor=anchor, previewed=[])
        stub._font_hover_allowed = lambda: RibbonWidget._font_hover_allowed(stub)
        stub._preview_font_family = stub.previewed.append
        return stub

    def test_hover_ignored_while_cursor_is_stationary(self):
        stub = self._stub(QPoint(10, 10))
        with mock.patch.object(ribbon.QCursor, "pos", return_value=QPoint(10, 10)):
            RibbonWidget._on_font_highlighted(stub, "Arial")
        self.assertEqual(stub.previewed, [])
        self.assertIsNotNone(stub._font_popup_anchor)

    def test_hover_allowed_after_cursor_moves(self):
        stub = self._stub(QPoint(10, 10))
        with mock.patch.object(ribbon.QCursor, "pos", return_value=QPoint(30, 12)):
            RibbonWidget._on_font_highlighted(stub, "Arial")
        self.assertEqual(stub.previewed, ["Arial"])
        self.assertEqual(stub._font_popup_anchor, QPoint(30, 12))

    def test_stationary_cursor_stays_blocked_after_a_move(self):
        stub = self._stub(QPoint(10, 10))
        with mock.patch.object(ribbon.QCursor, "pos", return_value=QPoint(30, 12)):
            RibbonWidget._on_font_highlighted(stub, "Arial")
            RibbonWidget._on_font_highlighted(stub, "Verdana")
        self.assertEqual(stub.previewed, ["Arial"])


class FontPopupCommitTests(unittest.TestCase):
    def _stub(self, activated):
        applied = []
        stub = SimpleNamespace(
            _font_activated_family=activated,
            _font_preview_active=True,
            _font_preview_originals=[(SimpleNamespace(), "Comic Sans MS")],
            _font_popup_original_family=None,
            applied=applied,
        )
        stub._apply_to_selected = lambda fn: applied.append(fn)
        return stub

    def test_dismissed_popup_does_not_apply(self):
        stub = self._stub(None)
        RibbonWidget._finish_font_popup(stub)
        self.assertEqual(stub.applied, [])
        self.assertFalse(stub._font_preview_active)

    def test_activated_font_is_applied(self):
        stub = self._stub("Arial")
        RibbonWidget._finish_font_popup(stub)
        self.assertEqual(len(stub.applied), 1)
        block = SimpleNamespace(font_family="")
        stub.applied[0](block)
        self.assertEqual(block.font_family, "Arial")


if __name__ == "__main__":
    unittest.main()
