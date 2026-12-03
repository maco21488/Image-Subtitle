import json
import os
import tempfile
import time
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QTabBar, QToolButton

from manga_editor.models import TextBlock
from manga_editor.theme import apply_app_theme

APP = QApplication.instance() or QApplication([])
apply_app_theme(APP)

import MangaReader  # noqa: E402


class _MemorySettings:
    """Keeps reading positions out of the real registry while the tests run."""

    store = {}

    def __init__(self, *_args):
        pass

    def value(self, key, default=None, *_args, **_kwargs):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value


MangaReader.QSettings = _MemorySettings
from MangaReader import MangaWebtoonViewer  # noqa: E402


class ResumeReadingTests(unittest.TestCase):
    def setUp(self):
        _MemorySettings.store.clear()
        self.viewer = MangaWebtoonViewer()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        for index in range(1, 5):
            Image.new("RGB", (60, 90), "white").save(os.path.join(self._dir.name, f"p{index}.png"))

    def _reopen(self):
        self.viewer.set_view_mode("single")  # the offscreen window has no scroll range to jump within
        self.viewer._open_directory_core(self._dir.name)
        APP.processEvents()

    def test_reopening_a_folder_returns_to_the_page_left_open(self):
        self._reopen()
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.goto_page(2)
        self.viewer._save_reading_position()
        self.viewer._clear_pages()

        self._reopen()
        self.assertEqual(self.viewer.current_index, 2)

    def test_opening_another_comic_saves_the_position_of_the_previous_one(self):
        self._reopen()
        self.viewer.goto_page(3)
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        Image.new("RGB", (60, 90), "white").save(os.path.join(other.name, "x.png"))

        self.viewer._open_directory_core(other.name)
        self._reopen()
        self.assertEqual(self.viewer.current_index, 3)

    def test_arrow_keys_in_the_thumbnail_list_change_page(self):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent

        self._reopen()
        self.addCleanup(self.viewer.close)  # stops the thumbnail loader that still holds the page files
        self.viewer.set_thumbnails_visible(True)
        self.viewer.goto_page(1)
        thumbs = self.viewer.thumb_list
        self.assertEqual(thumbs.currentRow(), 1)
        for key, expected in ((Qt.Key.Key_Down, 2), (Qt.Key.Key_Down, 3), (Qt.Key.Key_Up, 2)):
            QApplication.sendEvent(thumbs, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
            APP.processEvents()
            self.assertEqual(self.viewer.current_index, expected)
            self.assertEqual(thumbs.currentRow(), expected)

    def test_recent_menu_lists_comics_with_their_page_and_opens_one(self):
        self._reopen()
        self.viewer.goto_page(1)
        self.viewer._save_reading_position()
        self.viewer._clear_pages()

        menu = QMenu()
        self.viewer.populate_recent_menu(menu)
        actions = menu.actions()
        self.assertEqual(len(actions), 1)
        self.assertIn("trang 2/4", actions[0].text())
        actions[0].trigger()
        APP.processEvents()
        self.assertEqual(len(self.viewer.pages), 4)

    def test_resume_last_reading_reopens_the_most_recent_comic(self):
        self._reopen()
        self.viewer.goto_page(1)
        self.viewer._save_reading_position()
        self.viewer._clear_pages()
        self.assertEqual(self.viewer.pages, [])

        self.viewer.resume_last_reading()
        APP.processEvents()
        self.assertEqual(len(self.viewer.pages), 4)
        self.assertEqual(self.viewer.current_index, 1)


class ReaderUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.viewer = MangaWebtoonViewer()

    @classmethod
    def tearDownClass(cls):
        cls.viewer.deleteLater()

    def test_ribbon_replaces_menu_and_button_rows(self):
        ribbon = self.viewer.ribbon
        titles = [ribbon.tabText(i) for i in range(ribbon.count())]
        self.assertEqual(titles, ["Xem", "Chỉnh sửa"])
        self.assertEqual(ribbon.currentIndex(), ribbon.view_tab_index)
        self.assertFalse(self.viewer.menuBar().actions())

    def test_file_actions_are_icon_buttons_beside_save_in_the_top_left_corner(self):
        corner = self.viewer.ribbon.cornerWidget(Qt.Corner.TopLeftCorner)
        for button in (
            self.viewer.btn_open, self.viewer.btn_open_archive, self.viewer.btn_load_json, self.viewer.btn_save,
        ):
            self.assertTrue(corner.isAncestorOf(button))
            self.assertEqual(button.text(), "")
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.toolTip())

    def test_unsaved_changes_are_shown_in_the_title_and_save_tooltip(self):
        self.viewer.is_dirty = False
        self.viewer.update_ui_state()
        self.assertNotIn("*", self.viewer.windowTitle())
        self.viewer.mark_dirty()
        self.assertTrue(self.viewer.windowTitle().endswith("*"))
        self.assertIn("chưa lưu", self.viewer.btn_save.toolTip())
        self.viewer.is_dirty = False
        self.viewer.update_ui_state()
        self.assertNotIn("*", self.viewer.windowTitle())

    def test_ribbon_has_expected_tabs_and_no_scroll_area_placeholder(self):
        self.assertEqual(self.viewer.ribbon.count(), 2)

    def test_icon_only_buttons_have_tooltips(self):
        for button in self.viewer.ribbon.findChildren(QToolButton):
            if isinstance(button.parentWidget(), QTabBar):
                continue
            if not button.text():
                self.assertTrue(button.toolTip())

    def test_display_mode_and_orientation_controls_still_drive_the_viewer(self):
        self.assertFalse(self.viewer.btn_layout_vertical.isEnabled())  # no pages open yet
        self.viewer.display_buttons[2].click()
        self.assertEqual(self.viewer.display_mode, 2)
        self.viewer.btn_layout_vertical.setEnabled(True)
        self.viewer.btn_layout_vertical.click()
        self.assertEqual(self.viewer.text_orientation, "vertical")
        self.viewer.btn_edit_mode.click()
        self.assertTrue(self.viewer.edit_mode)

    def test_ribbon_is_one_compact_row_without_group_captions(self):
        ribbon = self.viewer.ribbon
        self.assertLess(ribbon.height(), 80)
        labels = [label.text() for label in ribbon.findChildren(QLabel)]
        self.assertEqual(labels, [])

    def test_display_switch_lives_in_the_top_right_corner(self):
        corner = self.viewer.ribbon.cornerWidget(Qt.Corner.TopRightCorner)
        for button in self.viewer.display_buttons:
            self.assertTrue(corner.isAncestorOf(button))

    def test_font_buttons_change_every_textbox_of_the_displayed_column_by_one(self):
        first = TextBlock(QRectF(0, 0, 50, 20), "a")
        second = TextBlock(QRectF(0, 0, 50, 20), "b")
        first.font_size = 20
        second.font_size = 8
        second.set_font_size(1, 30)
        second.html_text = {1: "<p><span style=\" font-size:30pt;\">b</span></p>"}
        pages = [
            SimpleNamespace(blocks=[first], selected_set=set(), update=Mock()),
            SimpleNamespace(blocks=[second], selected_set=set(), update=Mock()),
        ]
        self.viewer.pages = pages
        self.viewer.update_ui_state()
        try:
            self.viewer.display_mode = 1
            self.viewer.btn_font_up.click()
            self.assertEqual((first.get_font_size(0), second.get_font_size(0)), (21, 9))
            self.assertEqual(second.get_font_size(1), 30)
            self.viewer.display_mode = 2
            self.viewer.btn_font_down.click()
            self.assertEqual(second.get_font_size(1), 29)
            self.assertIn("font-size:29pt", second.html_text[1])
        finally:
            self.viewer.pages = []
            self.viewer.display_mode = 1

    def test_arrow_keys_nudge_the_selected_block_in_edit_mode_and_scroll_otherwise(self):
        block = TextBlock(QRectF(10, 10, 50, 20), "a")
        page = SimpleNamespace(
            blocks=[block], get_selected_block=lambda: block, selected_set={0}, img_path="p.png",
            move_selected=Mock(return_value=True), update=Mock(),
        )
        self.viewer.active_page = page
        self.viewer.pages = [page]
        self.viewer.edit_mode = True
        try:
            self.viewer._on_arrow_key(1, 0, fine=False)
            page.move_selected.assert_called_with(5, 0, target=self.viewer.move_target)
            self.viewer._on_arrow_key(0, -1, fine=True)
            page.move_selected.assert_called_with(0, -1, target=self.viewer.move_target)
            self.viewer.edit_mode = False
            page.move_selected.reset_mock()
            self.viewer._on_arrow_key(0, 1, fine=False)
            page.move_selected.assert_not_called()
        finally:
            self.viewer.active_page = None
            self.viewer.pages = []
            self.viewer._undo_stack = []
            self.viewer.edit_mode = False
            self.viewer.update_ui_state()

    def test_zoom_reset_returns_to_100_percent(self):
        self.viewer.zoom_reset()
        self.assertAlmostEqual(self.viewer.zoom_factor, 1.0)
        self.assertEqual(self.viewer.zoom_status_label.text(), "Zoom: 100%")


class ReaderModesTests(unittest.TestCase):
    def setUp(self):
        self.viewer = MangaWebtoonViewer()
        self.viewer.resize(900, 700)
        self.viewer.show()
        APP.processEvents()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self.viewer.close)
        sizes = [(600, 900), (600, 900), (600, 900), (1200, 800), (600, 900)]  # page 4 is a wide double-page spread
        for index, size in enumerate(sizes, start=1):
            Image.new("RGB", size, "white").save(os.path.join(self._dir.name, f"p{index}.png"))
        self.viewer._open_directory_core(self._dir.name)
        APP.processEvents()

    def _shown_indices(self):
        shown = self.viewer.scroll_content.shown_pages()
        return sorted(self.viewer.pages.index(page) for page in shown)

    def test_manga_single_shows_one_page_fitted_to_the_window(self):
        self.viewer.btn_mode_single.click()
        self.assertEqual(self._shown_indices(), [0])
        page = self.viewer.pages[0]
        viewport = self.viewer.scroll.viewport().size()
        self.assertLessEqual(page.width(), viewport.width())
        self.assertLessEqual(page.height(), viewport.height())
        self.assertTrue(page.height() >= viewport.height() - 6 or page.width() >= viewport.width() - 6)

    def test_left_right_arrows_turn_pages_by_reading_direction(self):
        self.viewer.btn_mode_single.click()
        self.assertTrue(self.viewer.reading_rtl)
        self.viewer._on_arrow_key(-1, 0, fine=False)  # right-to-left: left arrow = next page
        self.assertEqual(self.viewer.current_index, 1)
        self.viewer._on_arrow_key(1, 0, fine=False)
        self.assertEqual(self.viewer.current_index, 0)

        self.viewer.btn_direction.click()  # left-to-right
        self.assertFalse(self.viewer.reading_rtl)
        self.viewer._on_arrow_key(1, 0, fine=False)
        self.assertEqual(self.viewer.current_index, 1)
        self.viewer._on_arrow_key(-1, 0, fine=False)
        self.assertEqual(self.viewer.current_index, 0)

    def test_double_page_pairs_pages_and_puts_the_first_one_on_the_reading_side(self):
        self.viewer.btn_mode_double.click()
        self.assertEqual(self._shown_indices(), [0, 1])
        first, second = self.viewer.pages[0], self.viewer.pages[1]
        self.assertGreater(first.x(), second.x())  # right-to-left: page 1 on the right
        self.viewer.btn_direction.click()
        self.assertLess(first.x(), second.x())

    def test_double_page_keeps_wide_pages_alone_and_arrows_move_a_whole_spread(self):
        self.viewer.btn_mode_double.click()
        self.viewer._on_arrow_key(-1, 0, fine=False)  # next spread: pages 3 and 4 (4 is wide, so 3 stays alone)
        self.assertEqual(self.viewer.current_index, 2)
        self.assertEqual(self._shown_indices(), [2])
        self.viewer._on_arrow_key(-1, 0, fine=False)
        self.assertEqual(self.viewer.current_index, 3)
        self.assertEqual(self._shown_indices(), [3])
        self.viewer._on_arrow_key(1, 0, fine=False)
        self.assertEqual(self.viewer.current_index, 2)

    def test_page_up_page_down_move_one_page_in_every_mode(self):
        for mode_button in (self.viewer.btn_mode_webtoon, self.viewer.btn_mode_single, self.viewer.btn_mode_double):
            mode_button.click()
            self.viewer.goto_page(0)
            self.viewer.page_step(1)
            self.assertEqual(self.viewer.current_index, 1, self.viewer.view_mode)
            self.viewer.page_step(-1)
            self.assertEqual(self.viewer.current_index, 0, self.viewer.view_mode)
            self.viewer.page_step(-1)
            self.assertEqual(self.viewer.current_index, 0)

    def test_webtoon_arrows_scroll_instead_of_turning_pages(self):
        self.assertEqual(self.viewer.view_mode, "webtoon")
        bar = self.viewer.scroll.verticalScrollBar()
        self.viewer.zoom_factor = 4.0
        self.viewer.update_all_pages()
        APP.processEvents()
        self.viewer._on_arrow_key(0, 1, fine=False)
        self.assertGreater(bar.value(), 0)
        self.assertEqual(self.viewer.current_index, 0)

    def test_go_to_any_page_from_the_spin_box_and_thumbnails(self):
        self.viewer.zoom_factor = 2.0  # tall enough content for the scroll bar to reach every page
        self.viewer.update_all_pages()
        APP.processEvents()
        self.viewer.page_spin.setValue(4)
        self.assertEqual(self.viewer.current_index, 3)
        self.assertEqual(
            self.viewer.scroll.verticalScrollBar().value(),
            min(self.viewer.pages[3].y(), self.viewer.scroll.verticalScrollBar().maximum()),
        )

        self.viewer.btn_thumbs.click()
        self.assertFalse(self.viewer.thumb_list.isHidden())
        self.assertEqual(self.viewer.thumb_list.count(), 5)
        self.viewer._on_thumbnail_clicked(self.viewer.thumb_list.item(1))
        self.assertEqual(self.viewer.current_index, 1)
        self.assertEqual(self.viewer.page_spin.value(), 2)
        self.viewer.btn_thumbs.click()
        self.assertTrue(self.viewer.thumb_list.isHidden())

    def test_thumbnails_are_decoded_in_the_background(self):
        self.viewer.btn_thumbs.click()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(
            self.viewer.thumb_list.item(i).icon().isNull() for i in range(self.viewer.thumb_list.count())
        ):
            APP.processEvents()
            time.sleep(0.01)
        self.assertTrue(all(not self.viewer.thumb_list.item(i).icon().isNull() for i in range(5)))

    def test_reading_mode_controls_are_icon_only_and_sit_beside_the_language_switch(self):
        corner = self.viewer.ribbon.cornerWidget(Qt.Corner.TopRightCorner)
        buttons = (
            self.viewer.btn_mode_webtoon, self.viewer.btn_mode_single, self.viewer.btn_mode_double,
            self.viewer.btn_direction,
        )
        for button in buttons:
            self.assertTrue(corner.isAncestorOf(button))
            self.assertEqual(button.text(), "")
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.toolTip())
        for button in (
            self.viewer.btn_prev_page, self.viewer.btn_next_page, self.viewer.btn_rotate_left,
            self.viewer.btn_rotate_right, self.viewer.btn_rotate_all, self.viewer.btn_rotate_all_left,
            self.viewer.btn_reset_rotate,
        ):
            self.assertEqual(button.text(), "")
            self.assertTrue(button.toolTip())

    def test_direction_icon_and_tooltip_follow_the_reading_direction(self):
        rtl_tip = self.viewer.btn_direction.toolTip()
        self.viewer.btn_direction.click()
        self.assertFalse(self.viewer.reading_rtl)
        self.assertNotEqual(self.viewer.btn_direction.toolTip(), rtl_tip)
        self.assertIn("Trái → Phải", self.viewer.btn_direction.toolTip())

    def test_fit_width_and_fit_height_in_manga_and_webtoon(self):
        self.viewer.btn_mode_single.click()
        page = self.viewer.pages[0]
        viewport = self.viewer.scroll.viewport().size()
        self.viewer.fit_width()
        self.assertAlmostEqual(page.width(), viewport.width() - 2, delta=2)
        self.viewer.fit_height()
        self.assertAlmostEqual(page.height(), viewport.height() - 2, delta=2)
        self.assertEqual(self.viewer._fit_kind, "height")
        self.viewer.fit_to_window()
        self.assertEqual(self.viewer._fit_kind, "window")

        self.viewer.btn_mode_webtoon.click()
        self.viewer.goto_page(1)
        self.viewer.fit_width()
        self.assertAlmostEqual(self.viewer.pages[1].width(), viewport.width() - 16, delta=2)
        self.viewer.fit_height()
        self.assertAlmostEqual(self.viewer.pages[1].height(), viewport.height() - 16, delta=2)
        self.assertEqual(self.viewer.current_index, 1)

    def test_fit_is_a_mode_that_follows_the_reader_to_the_next_page(self):
        self.viewer.btn_mode_single.click()
        viewport = self.viewer.scroll.viewport().size()
        self.viewer.fit_width()
        self.assertTrue(self.viewer.btn_fit_width.isChecked())
        self.assertFalse(self.viewer.btn_fit.isChecked())
        self.viewer.goto_page(1)
        self.assertAlmostEqual(self.viewer.pages[1].width(), viewport.width() - 2, delta=2)
        self.viewer._apply_zoom(1.1)  # zooming by hand ends the mode
        self.assertIsNone(self.viewer._fit_kind)
        self.assertFalse(self.viewer.btn_fit_width.isChecked())

    def test_webtoon_fit_width_centres_the_page_although_a_wider_page_widens_the_strip(self):
        self.viewer.btn_mode_webtoon.click()
        self.viewer.goto_page(0)
        self.viewer.fit_width()
        APP.processEvents()
        page, viewport = self.viewer.pages[0], self.viewer.scroll.viewport()
        self.assertGreater(self.viewer.scroll_content.width(), viewport.width())  # the double page is wider
        bar = self.viewer.scroll.horizontalScrollBar()
        centre = page.x() + page.width() / 2 - bar.value()
        self.assertAlmostEqual(centre, viewport.width() / 2, delta=3)

    def _wheel(self, delta):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QWheelEvent

        return QWheelEvent(
            QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, delta),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        )

    def test_wheel_pauses_at_the_end_of_a_page_before_turning(self):
        self.viewer.btn_mode_single.click()
        self.viewer.EDGE_PAUSE = 0.0
        self.assertTrue(self.viewer._wheel_turns_page(self._wheel(-120)))  # first notch at the end only stops
        self.assertEqual(self.viewer.current_index, 0)
        self.assertTrue(self.viewer._wheel_turns_page(self._wheel(-120)))  # carrying on turns the page
        self.assertEqual(self.viewer.current_index, 1)
        self.viewer._wheel_turns_page(self._wheel(120))
        self.viewer._wheel_turns_page(self._wheel(120))
        self.assertEqual(self.viewer.current_index, 0)

    def test_wheel_does_not_turn_within_the_pause_or_in_webtoon(self):
        self.viewer.btn_mode_single.click()
        self.viewer._wheel_turns_page(self._wheel(-120))
        self.viewer._wheel_turns_page(self._wheel(-120))
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.btn_mode_webtoon.click()
        self.assertFalse(self.viewer._wheel_turns_page(self._wheel(-120)))

    def test_click_on_a_side_or_drag_sideways_turns_the_page(self):
        from PyQt6.QtCore import QPoint

        self.viewer.btn_mode_single.click()
        viewport = self.viewer.scroll.viewport()
        left = QPointF(viewport.mapToGlobal(QPoint(10, 100)))
        right = QPointF(viewport.mapToGlobal(QPoint(viewport.width() - 10, 100)))
        middle = QPointF(viewport.mapToGlobal(QPoint(viewport.width() // 2, 100)))
        self.viewer.nav_press(left, False)
        self.viewer.nav_release(left)
        self.assertEqual(self.viewer.current_index, 1)  # right-to-left: the left side is forward
        self.viewer.nav_press(right, False)
        self.viewer.nav_release(right)
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.nav_press(middle, False)
        self.viewer.nav_release(middle)
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.nav_press(left, True)  # a click on text copies it instead
        self.viewer.nav_release(left)
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.nav_press(middle, False)
        self.viewer.nav_release(middle + QPointF(-120, 5))  # dragged left: next in left-to-right, previous here
        self.assertEqual(self.viewer.current_index, 0)
        self.viewer.nav_press(middle, False)
        self.viewer.nav_release(middle + QPointF(120, 5))
        self.assertEqual(self.viewer.current_index, 1)

    def test_rotate_one_page_all_pages_and_reset(self):
        page = self.viewer.pages[0]
        before = (page.width(), page.height())
        self.viewer.btn_rotate_right.click()
        self.assertEqual(page.rotation, 90)
        self.assertEqual((page.width(), page.height()), (before[1], before[0]))
        self.assertEqual(self.viewer.pages[1].rotation, 0)

        self.viewer.btn_rotate_all.click()
        self.assertEqual([p.rotation for p in self.viewer.pages], [180, 90, 90, 90, 90])
        self.viewer.btn_rotate_all_left.click()
        self.assertEqual([p.rotation for p in self.viewer.pages], [90, 0, 0, 0, 0])
        self.viewer.btn_rotate_all_left.click()
        self.assertEqual([p.rotation for p in self.viewer.pages], [0, 270, 270, 270, 270])
        self.viewer.btn_rotate_all.click()
        self.assertEqual([p.rotation for p in self.viewer.pages], [90, 0, 0, 0, 0])
        self.viewer.btn_rotate_left.click()
        self.assertEqual(page.rotation, 0)

        self.viewer.btn_reset_rotate.click()
        self.assertEqual({p.rotation for p in self.viewer.pages}, {0})
        self.assertEqual((page.width(), page.height()), before)

    def test_clicks_on_a_rotated_page_map_back_to_page_coordinates(self):
        from PyQt6.QtCore import QPointF

        page = self.viewer.pages[0]
        page.set_rotation(90)
        content_w, content_h = page._content_size(self.viewer.zoom_factor)
        self.assertEqual(page._content_pos(QPointF(content_h, 0)), QPointF(0, 0))  # top-right corner = page origin
        page.set_rotation(180)
        self.assertEqual(page._content_pos(QPointF(content_w, content_h)), QPointF(0, 0))
        page.set_rotation(270)
        self.assertEqual(page._content_pos(QPointF(0, content_w)), QPointF(0, 0))

    def test_mode_switch_keeps_the_current_page_and_restores_webtoon_zoom(self):
        webtoon_zoom = self.viewer.zoom_factor
        self.viewer.goto_page(2)
        self.viewer.btn_mode_single.click()
        self.assertEqual(self._shown_indices(), [2])
        self.assertNotAlmostEqual(self.viewer.zoom_factor, webtoon_zoom)
        self.viewer.btn_mode_webtoon.click()
        self.assertAlmostEqual(self.viewer.zoom_factor, webtoon_zoom)
        self.assertEqual(self.viewer.current_index, 2)
        self.assertEqual(len(self.viewer.scroll_content.shown_pages()), 5)


class ReaderEditTests(unittest.TestCase):
    def setUp(self):
        self.viewer = MangaWebtoonViewer()
        self.viewer.resize(1300, 800)
        self.viewer.show()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self.viewer.close)
        for index in range(1, 4):
            Image.new("RGB", (600, 900), "white").save(os.path.join(self._dir.name, f"p{index}.png"))
        self.viewer._open_directory_core(self._dir.name)
        APP.processEvents()
        self.page = self.viewer.pages[0]
        self.first = TextBlock(QRectF(100, 100, 100, 50), "one")
        self.second = TextBlock(QRectF(300, 300, 100, 50), "two")
        self.first.mask_rects = [[90, 90, 120, 70]]
        self.page.blocks = [self.first, self.second]
        self.viewer.edit_mode = True

    def _resize(self, target, dx, dy):
        self.viewer.move_target = target
        self.page._begin_resize(QPointF(0, 0))
        self.page._apply_resize(dx, dy)
        self.page.resizing = False

    def test_resize_honours_the_text_mask_and_both_modes(self):
        self.page.select_only(0)
        self._resize("text", 20, 10)
        first = self.page.blocks[0]
        self.assertEqual((first.rect.width(), first.rect.height()), (120, 60))
        self.assertEqual(first.mask_rects, [[90, 90, 120, 70]])
        self.viewer.undo()
        self.page.select_only(0)
        self._resize("mask", 20, 10)
        first = self.page.blocks[0]
        self.assertEqual(first.rect.width(), 100)
        self.assertEqual(first.mask_rects, [[90, 90, 140, 80]])
        self.viewer.undo()
        self.page.select_only(0)
        self._resize("both", 20, 10)
        first = self.page.blocks[0]
        self.assertEqual(first.rect.width(), 120)
        self.assertEqual(first.mask_rects[0][2], 140)

    def test_any_corner_resizes_and_keeps_the_opposite_corner_fixed(self):
        self.viewer.move_target = "text"
        self.page.select_only(0)
        self.page.blocks[0].angle = 0.0
        self.page._begin_resize(QPointF(0, 0), "tl")
        self.page._apply_resize(-20, -10)
        self.page.resizing = False
        rect = self.page.blocks[0].rect
        self.assertEqual((rect.left(), rect.top(), rect.right(), rect.bottom()), (80, 90, 200, 150))
        self.viewer.undo()

        self.page.select_only(0)
        self.page._begin_resize(QPointF(0, 0), "tr")
        self.page._apply_resize(20, -10)
        self.page.resizing = False
        rect = self.page.blocks[0].rect
        self.assertEqual((rect.left(), rect.top(), rect.right(), rect.bottom()), (100, 90, 220, 150))
        self.viewer.undo()

        # a box turned 90 degrees: its right edge now faces down, so dragging down on "br" grows the width
        block = self.page.blocks[0]
        block.angle = 90.0
        self.page.select_only(0)
        before = QRectF(block.rect)
        self.page._begin_resize(QPointF(0, 0), "br")
        self.page._apply_resize(0, 20)
        self.page.resizing = False
        self.assertAlmostEqual(self.page.blocks[0].rect.width(), before.width() + 20)
        self.assertAlmostEqual(self.page.blocks[0].rect.height(), before.height())

    def test_corner_and_rotation_handles_are_hit_on_the_selected_block(self):
        self.viewer.zoom_factor = 1.0
        self.viewer.move_target = "text"
        self.page.select_only(0)
        block = self.page.blocks[0]
        self.assertEqual(self.page._hit_handle(block, QPointF(100, 100)), "tl")
        self.assertEqual(self.page._hit_handle(block, QPointF(200, 100)), "tr")
        self.assertEqual(self.page._hit_handle(block, QPointF(100, 150)), "bl")
        self.assertEqual(self.page._hit_handle(block, QPointF(200, 150)), "br")
        self.assertEqual(self.page._hit_handle(block, QPointF(150, 100 - self.page.ROTATE_STEM)), "rot")
        self.assertIsNone(self.page._hit_handle(block, QPointF(150, 125)))

    def test_rotation_turns_the_textbox_and_turns_the_mask_into_polygons(self):
        self.viewer.zoom_factor = 1.0
        self.page.select_only(0)
        centre = self.page.blocks[0].rect.center()
        self.viewer.move_target = "text"
        self.page._begin_resize(QPointF(centre.x() + 50, centre.y()), "rot")
        self.page._apply_rotation(QPointF(centre.x(), centre.y() + 50))  # a quarter turn clockwise
        self.page.resizing = False
        self.assertAlmostEqual(self.page.blocks[0].angle, 90.0)
        self.assertEqual(self.page.blocks[0].mask_rects, [[90, 90, 120, 70]])
        self.viewer.undo()

        self.page.select_only(0)
        self.viewer.move_target = "mask"
        self.page._begin_resize(QPointF(centre.x() + 50, centre.y()), "rot")
        self.page._apply_rotation(QPointF(centre.x(), centre.y() + 50))
        self.page.resizing = False
        block = self.page.blocks[0]
        self.assertEqual((block.angle, block.mask_rects), (0.0, []))
        bounds = self.page._mask_bounds(block)
        self.assertAlmostEqual(bounds.width(), 70)
        self.assertAlmostEqual(bounds.height(), 120)

    def test_resize_and_move_apply_to_every_selected_block(self):
        self.page.select_all()
        self._resize("text", 10, 10)
        self.assertEqual([b.rect.width() for b in self.page.blocks], [110, 110])
        self.viewer.move_target = "text"
        self.viewer.move_selected_block(5, 0)
        self.assertEqual([b.rect.x() for b in self.page.blocks], [105, 305])

    def test_ctrl_click_and_ctrl_a_select_several_blocks(self):
        self.page.select_only(0)
        self.page.toggle_selected(1)
        self.assertEqual(self.page.selected_set, {0, 1})
        self.page.clear_selection()
        self.viewer.select_all_blocks()
        self.assertEqual(self.page.selected_set, {0, 1})
        self.assertEqual(self.viewer.pages[2].selected_set, set())
        self.viewer.edit_mode = False
        self.page.clear_selection()
        self.viewer.select_all_blocks()
        self.assertEqual(self.page.selected_set, set())

    def test_undo_restores_nudges_and_resizes_and_is_cleared_with_the_pages(self):
        self.assertFalse(self.viewer.btn_undo.isEnabled())
        self.page.select_only(0)
        self.viewer.move_selected_block(5, 0)
        self.assertTrue(self.viewer.btn_undo.isEnabled())
        self.assertEqual(self.page.blocks[0].rect.x(), 105)
        self.viewer.undo()
        self.assertEqual(self.page.blocks[0].rect.x(), 100)
        self.assertFalse(self.viewer.btn_undo.isEnabled())
        self.viewer._clear_pages()
        self.assertEqual(self.viewer._undo_stack, [])

    def test_double_click_opens_the_side_pane_with_live_preview_and_undo(self):
        panel = self.viewer.edit_panel
        self.assertFalse(panel.isVisible())
        self.page.select_only(0)
        self.viewer.open_edit_pane(self.page, 0)
        self.assertTrue(panel.isVisible())
        panel.text_edit.setPlainText("changed")
        self.assertEqual(self.page.blocks[0].text, "changed")
        panel.size_spin.setValue(30)
        panel.bold_btn.setChecked(True)
        panel.h_align_btns["left"].click()
        block = self.page.blocks[0]
        self.assertEqual((block.get_font_size(0), block.font_bold, block.h_align), (30, True, "left"))
        self.viewer.undo()
        self.assertTrue(panel.isVisible())  # undo keeps the pane open on the restored block
        self.assertIs(panel.block, self.page.blocks[0])
        self.assertEqual(self.page.blocks[0].h_align, "center")
        self.assertEqual(panel.text_edit.toPlainText(), "changed")

    def test_pane_edits_every_selected_block_and_follows_the_selection(self):
        panel = self.viewer.edit_panel
        self.page.select_all()
        self.viewer.open_edit_pane(self.page, 0)
        self.assertFalse(panel.text_edit.isEnabled())
        panel.outline_spin.setValue(9)
        panel.shape_combo.setCurrentIndex(2)
        self.assertEqual([b.outline_thickness for b in self.page.blocks], [9, 9])
        self.assertEqual([b.shape for b in self.page.blocks], ["ellipse", "ellipse"])
        self.page.select_only(1)
        self.viewer.on_selection_changed()
        self.assertTrue(panel.text_edit.isEnabled())
        self.assertEqual(panel.text_edit.toPlainText(), "two")
        self.page.clear_selection()
        self.viewer.on_selection_changed()
        self.assertFalse(panel.isVisible())

    def test_delete_follows_the_move_mode_for_textbox_mask_or_both(self):
        self.second.mask_rects = [[290, 290, 120, 70]]
        self.page.select_all()
        self.viewer.move_target = "text"
        self.viewer.delete_selected()
        self.assertEqual(len(self.page.blocks), 2)  # both blocks carry a mask, so they stay as mask holders
        self.assertEqual([b.text for b in self.page.blocks], ["", ""])
        self.assertTrue(all(b.rect.isEmpty() for b in self.page.blocks))
        self.viewer.undo()
        self.assertEqual([b.text for b in self.page.blocks], ["one", "two"])

        self.page.select_all()
        self.viewer.move_target = "mask"
        self.viewer.delete_selected()
        self.assertEqual([b.text for b in self.page.blocks], ["one", "two"])
        self.assertEqual([b.mask_rects for b in self.page.blocks], [[], []])
        self.viewer.undo()

        self.page.select_only(0)
        self.viewer.move_target = "both"
        self.viewer.delete_selected()
        self.assertEqual([b.text for b in self.page.blocks], ["two"])

    def test_pane_vertical_toggle_changes_how_the_block_is_drawn(self):
        self.page.select_only(0)
        self.viewer.open_edit_pane(self.page, 0)
        block = self.page.blocks[0]
        self.assertFalse(self.page._block_is_vertical(block))
        self.viewer.edit_panel.vertical_btn.click()
        self.assertTrue(self.page._block_is_vertical(block))
        self.viewer.text_orientation = "vertical"
        self.viewer.edit_panel.vertical_btn.click()  # turning it off must not stay hidden by the forced view
        self.assertEqual(self.viewer.text_orientation, "horizontal")
        self.assertFalse(self.page._block_is_vertical(block))

    def test_underline_is_part_of_the_text_path_and_follows_the_warp(self):
        from PyQt6.QtGui import QFont, QFontMetrics

        block = self.page.blocks[0]
        font = QFont("Arial", 20)
        metrics = QFontMetrics(font)

        def bounds(underline, warp):
            block.font_underline, block.warp_type, block.warp_amount = underline, warp, 60
            return self.page._build_text_path(block, font, metrics, "Hello").boundingRect()

        self.assertGreater(bounds(True, "none").bottom(), bounds(False, "none").bottom())
        self.assertNotEqual(bounds(True, "arc"), bounds(True, "none"))
        self.assertGreater(bounds(True, "flag").height(), bounds(True, "none").height())

    def test_effect_sliders_are_disabled_until_their_effect_is_on(self):
        block = self.page.blocks[0]
        block.has_outline, block.has_glow, block.warp_type = False, False, "none"
        self.page.select_only(0)
        self.viewer.open_edit_pane(self.page, 0)
        panel = self.viewer.edit_panel
        self.assertFalse(panel.outline_spin.isEnabled() or panel.glow_spin.isEnabled() or panel.warp_spin.isEnabled())
        panel.outline_btn.setChecked(True)
        panel.glow_btn.setChecked(True)
        panel.warp_combo.setCurrentIndex(1)
        self.assertTrue(panel.outline_spin.isEnabled() and panel.glow_spin.isEnabled() and panel.warp_spin.isEnabled())

    def test_background_follows_the_chosen_shape(self):
        from PyQt6.QtGui import QImage, QPainter

        block = self.page.blocks[0]
        block.background_transparent, block.background_opacity = False, 1.0
        block.rect = QRectF(20, 20, 100, 60)
        block.text = "x"
        self.viewer.edit_mode = False
        self.viewer.zoom_factor = 1.0

        def corner_alpha(shape):
            block.shape, block.corner_radius = shape, 30
            image = QImage(160, 100, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            self.page.draw_block(painter, block, 1.0)
            painter.end()
            return image.pixelColor(22, 22).alpha()

        self.assertEqual(corner_alpha("rectangle"), 255)
        self.assertEqual(corner_alpha("rounded_rectangle"), 0)
        self.assertEqual(corner_alpha("ellipse"), 0)

    def test_transparent_text_keeps_its_outline_colour(self):
        from PyQt6.QtGui import QImage, QPainter

        block = self.page.blocks[0]
        block.background_transparent = True
        block.rect = QRectF(10, 10, 140, 80)
        block.text, block.font_family = "HH", "Arial"
        block.warp_type, block.html_text = "none", {}
        block.has_glow, block.has_outline, block.outline_thickness = False, True, 3
        block.text_color, block.outline_color = "#ff0000", "#0000ff"
        for slot in range(3):
            block.set_font_size(slot, 60)
        self.viewer.edit_mode = False
        self.viewer.zoom_factor = 1.0

        def colours(opacity):
            block.text_opacity = opacity
            image = QImage(160, 100, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            self.page.draw_block(painter, block, 1.0)
            painter.end()
            pixels = [image.pixelColor(x, y) for x in range(160) for y in range(100)]
            red = sum(1 for c in pixels if c.alpha() > 200 and c.red() > 200 and c.blue() < 60)
            blue = sum(1 for c in pixels if c.alpha() > 200 and c.blue() > 200 and c.red() < 60)
            return red, blue

        red, blue = colours(1.0)
        if not red:
            self.skipTest("no fonts available on this platform")
        self.assertGreater(blue, 0)
        red, blue = colours(0.0)
        self.assertEqual(red, 0)
        self.assertGreater(blue, 0)

    def test_alignment_buttons_show_only_the_chosen_option(self):
        self.page.select_only(0)
        self.viewer.open_edit_pane(self.page, 0)
        panel = self.viewer.edit_panel
        panel.h_align_btns["left"].click()
        panel.v_align_btns["top"].click()
        self.assertEqual([k for k, b in panel.h_align_btns.items() if b.isChecked()], ["left"])
        self.assertEqual([k for k, b in panel.v_align_btns.items() if b.isChecked()], ["top"])
        panel.h_align_btns["right"].click()
        self.assertEqual([k for k, b in panel.h_align_btns.items() if b.isChecked()], ["right"])
        self.assertEqual(self.page.blocks[0].h_align, "right")

    def test_delete_without_mask_removes_the_whole_block_and_needs_edit_mode(self):
        self.page.select_only(1)
        self.viewer.move_target = "text"
        self.viewer.edit_mode = False
        self.viewer.delete_selected()
        self.assertEqual(len(self.page.blocks), 2)
        self.viewer.edit_mode = True
        self.viewer.delete_selected()
        self.assertEqual([b.text for b in self.page.blocks], ["one"])
        self.assertEqual(self.page.selected_set, set())


class PageStripSpreadTests(unittest.TestCase):
    def test_spread_centres_only_the_chosen_pages(self):
        from PyQt6.QtCore import QSize
        from PyQt6.QtWidgets import QWidget
        from MangaReader import PageStrip

        strip = PageStrip()
        strip.set_viewport_size(QSize(1000, 600))
        pages = []
        for _ in range(3):
            page = QWidget()
            page.setFixedSize(300, 500)
            pages.append(page)
            strip.add_page(page)
        strip.show_spread([pages[1], pages[0]])

        self.assertEqual(strip.size(), QSize(1000, 600))
        self.assertEqual(pages[1].x(), (1000 - 604) // 2)
        self.assertEqual(pages[0].x(), pages[1].x() + 300 + PageStrip.SPREAD_GAP)
        self.assertEqual({pages[0].y(), pages[1].y()}, {50})
        self.assertTrue(pages[2].isHidden())


class PageStripTests(unittest.TestCase):
    def test_gap_between_pages_never_changes_while_pages_are_added(self):
        from PyQt6.QtCore import QSize
        from PyQt6.QtWidgets import QWidget
        from MangaReader import PageStrip

        strip = PageStrip()
        strip.set_viewport_size(QSize(900, 700))
        pages = []
        for height in (400, 1500, 900, 2200):
            page = QWidget()
            page.setFixedSize(500, height)
            pages.append(page)
            strip.add_page(page)
            gaps = [b.y() - (a.y() + a.height()) for a, b in zip(pages, pages[1:])]
            self.assertEqual(set(gaps), {PageStrip.GAP} if gaps else set())
        self.assertEqual(strip.height(), sum(p.height() for p in pages) + PageStrip.GAP * 3)
        self.assertEqual({p.x() for p in pages}, {200})  # centred in the 900px viewport

        strip.set_viewport_size(QSize(1100, 700))
        self.assertEqual({p.x() for p in pages}, {300})


class ReaderArchiveTests(unittest.TestCase):
    def setUp(self):
        self.viewer = MangaWebtoonViewer()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self.viewer._release_archive_tempdir)

    def _make_cbz(self, with_project):
        path = os.path.join(self._dir.name, "comic.cbz")
        block = TextBlock(QRectF(5, 6, 40, 20), "hello")
        project = {
            "type": "combined_project",
            "pages": [
                {"filename": name, "image_size": [60, 90], "blocks": [block.to_dict()] if name == "p2.png" else []}
                for name in ("p10.png", "p2.png")
            ],
        }
        with zipfile.ZipFile(path, "w") as archive:
            for name in ("p10.png", "p2.png"):
                image_path = os.path.join(self._dir.name, name)
                Image.new("RGB", (60, 90), "white").save(image_path)
                archive.write(image_path, name)
            if with_project:
                archive.writestr("comic.json", json.dumps(project))
        return path

    def test_cbz_pages_open_in_natural_order_with_their_project_json(self):
        path = self._make_cbz(with_project=True)
        self.viewer.open_archive_path(path)
        self.viewer.wait_for_archive_load()

        self.assertEqual(len(self.viewer.pages), 2)
        self.assertEqual([len(page.blocks) for page in self.viewer.pages], [1, 0])  # p2 sorts before p10
        self.assertTrue(self.viewer.archive_sources)

    def test_saving_writes_a_mgt_beside_the_archive_and_it_reopens(self):
        path = self._make_cbz(with_project=False)
        with open(path, "rb") as file:
            before = file.read()
        self.viewer.open_archive_path(path)
        self.viewer.wait_for_archive_load()
        self.viewer.pages[0].set_blocks_direct([TextBlock(QRectF(1, 2, 30, 10), "saved")])
        self.viewer.mark_dirty()

        self.viewer.save_all_pages()

        self.assertFalse(self.viewer.is_dirty)
        with open(path, "rb") as file:
            self.assertEqual(file.read(), before)
        self.assertTrue(os.path.isfile(os.path.join(self._dir.name, "comic.mgt")))
        self.viewer.open_archive_path(path)
        self.viewer.wait_for_archive_load()
        self.assertEqual([page.blocks[0].text if page.blocks else "" for page in self.viewer.pages], ["saved", ""])

    def test_archive_without_images_reports_an_error_and_keeps_current_pages(self):
        path = os.path.join(self._dir.name, "empty.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("readme.txt", "x")
        with patch("MangaReader.QMessageBox.critical") as critical:
            self.viewer.open_archive_path(path)
            self.viewer.wait_for_archive_load()
        critical.assert_called_once()
        self.assertEqual(self.viewer.pages, [])

    def test_cbz_opened_in_manga_mode_shows_its_first_page_as_it_arrives(self):
        self.viewer.resize(900, 700)
        self.viewer.show()
        self.viewer.btn_mode_single.click()
        self.viewer.open_archive_path(self._make_cbz(with_project=False))
        self.viewer.wait_for_archive_load()

        self.assertEqual(len(self.viewer.pages), 2)
        self.assertEqual(self.viewer.scroll_content.shown_pages(), [self.viewer.pages[0]])
        self.assertEqual(self.viewer.page_spin.suffix(), " / 2")

    def test_pages_decode_pixels_lazily_and_release_them_when_far_from_the_viewport(self):
        path = self._make_cbz(with_project=False)
        self.viewer.open_archive_path(path)
        self.viewer.wait_for_archive_load()

        page = self.viewer.pages[0]
        self.assertIsNone(page._pixmap)  # only the header was read
        self.assertEqual((page.image_size.width(), page.image_size.height()), (60, 90))
        self.assertFalse(page.base_pixmap.isNull())
        self.assertIsNotNone(page._pixmap)

        self.viewer.scroll.viewport().resize(100, 50)
        page.move(0, 10_000)  # pretend it is far below the visible area
        self.viewer._trim_offscreen_pages()
        self.assertIsNone(page._pixmap)

    def test_saving_is_blocked_until_every_page_has_been_extracted(self):
        self.viewer.pages = [SimpleNamespace(img_path="a.png")]
        self.viewer.archive_sources = {"a.png": {"archive_path": "x.cbz", "image_entry": "a.png"}}
        self.viewer._archive_loading = True
        try:
            with patch.object(self.viewer, "_save_to_mgt") as save:
                self.viewer.save_all_pages()
            save.assert_not_called()
        finally:
            self.viewer._archive_loading = False
            self.viewer.pages = []
            self.viewer.archive_sources = {}


if __name__ == "__main__":
    unittest.main()
