import os
import tempfile
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QScrollArea, QTabBar, QToolButton

from manga_editor import icons
from manga_editor.ribbon import RibbonWidget
from manga_editor.side_panel import SidePanel

APP = QApplication.instance() or QApplication([])

REQUIRED_ATTRIBUTES = (
    "lang_combo", "direction_combo", "ocr_method_combo", "detect_method_combo",
    "manual_btn", "manual_rect_btn", "manual_lasso_btn", "mask_btn", "textbox_btn",
    "mask_btn_edit", "textbox_btn_edit", "mask_edit_btn", "translate_style_combo",
    "provider_combo", "model_combo", "trans_source_combo", "trans_target_combo",
    "_lang_items", "_target_items", "btn_translate_prompt", "btn_context_file",
    "bold_check", "italic_check", "underline_check", "vertical_text_check",
    "font_combo", "size_spin", "h_align_combo", "v_align_combo", "bg_combo", "shape_combo",
    "check_outline", "check_glow", "warp_type_combo", "warp_amount_spin",
    "scope_current_btn", "scope_all_btn", "scope_selected_btn", "style_preset_combo",
    "display_group", "move_scope_group", "scope_widget", "property_sections",
    "panel_size_spin", "panel_text_color_btn", "btn_group_boxes", "btn_delete_boxes",
)


def _make_app(settings):
    app = Mock()
    app.settings = settings
    app.read_right_to_left = True
    app.display_lang_index = 1
    app.ocr_blocks = []
    app.image_ocr_data = {}
    app.image_paths = []
    app.image_path = None
    return app


class RibbonLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        cls.settings = QSettings(os.path.join(cls._dir.name, "ui.ini"), QSettings.Format.IniFormat)
        cls.app = _make_app(cls.settings)
        cls.ribbon = RibbonWidget(cls.app, "Tiếng Nhật")

    @classmethod
    def tearDownClass(cls):
        cls.ribbon.deleteLater()
        cls.settings.sync()
        cls._dir.cleanup()

    def test_all_icons_render(self):
        for name in icons.icon_names():
            pixmap = icons.icon(name, 18).pixmap(18, 18)
            self.assertFalse(pixmap.isNull(), name)

    def test_ribbon_has_expected_tabs_and_no_scroll_area(self):
        titles = [self.ribbon.tabText(i) for i in range(self.ribbon.count())]
        self.assertEqual(
            titles,
            ["Tệp", "Trang chủ", "OCR", "Dịch", "Văn bản", "Mask", "Biên tập ảnh", "Chỉnh sửa", "Công cụ"],
        )
        self.assertEqual(self.ribbon.currentIndex(), self.ribbon.home_tab_index)
        self.assertEqual(self.ribbon.findChildren(QScrollArea), [])

    def test_attribute_contract_used_by_main_window(self):
        missing = [name for name in REQUIRED_ATTRIBUTES if not hasattr(self.ribbon, name)]
        self.assertEqual(missing, [])

    def test_icon_only_buttons_have_tooltips(self):
        for button in self.ribbon.findChildren(QToolButton):
            if isinstance(button.parentWidget(), QTabBar):
                continue
            if not button.text():
                self.assertTrue(button.toolTip(), button.objectName() or str(button.icon().isNull()))

    def test_file_edit_tools_tabs_replace_the_menus(self):
        def click(tab_index, text):
            buttons = [b for b in self.ribbon.widget(tab_index).findChildren(QToolButton) if b.text() == text]
            self.assertEqual(len(buttons), 1, text)
            buttons[0].click()

        click(self.ribbon.file_tab_index, "Lưu thành")
        self.app.save_project_as.assert_called()
        click(self.ribbon.edit_menu_tab_index, "Tìm")
        self.app.find_text.assert_called()
        click(self.ribbon.tools_tab_index, "API Keys")
        self.app.open_api_key_manager.assert_called()
        click(self.ribbon.tools_tab_index, "Text từ PDF")
        self.app.import_pdf_text.assert_called()

    def test_tabs_fit_without_horizontal_scrolling(self):
        # Offscreen Qt has no fonts, which inflates widths about 1.6x; real-font widths are under 1250.
        for index in range(self.ribbon.count()):
            width = self.ribbon.widget(index).sizeHint().width()
            self.assertLessEqual(width, 2000, self.ribbon.tabText(index))

    def test_collapse_and_expand(self):
        full_height = self.ribbon.height()
        self.ribbon.set_collapsed(True)
        self.assertLess(self.ribbon.height(), full_height)
        self.ribbon.set_collapsed(False)
        self.assertEqual(self.ribbon.height(), full_height)

    def test_align_buttons_follow_combos(self):
        self.ribbon.h_align_combo.setCurrentIndex(2)
        self.assertTrue(self.ribbon._h_align_buttons[2].isChecked())
        self.ribbon._h_align_buttons[0].click()
        self.assertEqual(self.ribbon.h_align_combo.currentIndex(), 0)

    def test_side_panel_collapse_and_page_switch(self):
        panel = SidePanel(
            self.ribbon.scope_widget, self.ribbon.property_sections, Mock_widget(), self.settings,
        )
        events = []
        panel.collapsedChanged.connect(events.append)
        panel.set_collapsed(True)
        self.assertEqual(panel.maximumWidth(), panel.minimumWidth())
        panel.list_btn.click()
        self.assertFalse(panel.is_collapsed())
        self.assertEqual(panel.current_page(), SidePanel.PAGE_LIST)
        self.assertEqual(events, [True, False])


def Mock_widget():
    from PyQt6.QtWidgets import QWidget
    return QWidget()


if __name__ == "__main__":
    unittest.main()
