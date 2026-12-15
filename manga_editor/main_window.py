from .i18n import tr, untr
import os
import json
import re
import copy
import contextlib
import math
import sys
import subprocess
import importlib.util
import shutil
import tempfile
import threading
import platform
import urllib.request
import urllib.error
import cv2
import numpy as np
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QDialog,
    QLabel,
    QComboBox,
    QSpinBox,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QPushButton,
    QFileDialog,
    QScrollArea,
    QStatusBar,
    QMessageBox,
    QSplitter,
    QToolBar,
    QToolButton,
    QMenu,
    QInputDialog,
    QDialogButtonBox,
    QProgressDialog,
    QColorDialog,
)
from PyQt6.QtGui import (
    QAction,
    QPixmap,
    QPainter,
    QPen,
    QBrush,
    QFont,
    QColor,
    QPainterPath,
    QPolygonF,
    QImage,
    QTransform,
    QShortcut,
    QKeySequence,
    QTextDocument,
    QTextCursor,
    QAbstractTextDocumentLayout,
    QTextOption,
    QPalette,
    QFontMetrics,
)
from PyQt6.QtCore import Qt, QRectF, QSize, QEvent, QPointF, QRect, QSizeF

from PyQt6.QtCore import QObject, QEventLoop, QTimer, pyqtSignal
from .pen_path import flatten as flatten_pen_path, mirrored_handle as mirrored_pen_handle
from .recent_sources import RecentSources
from .reading_position import ReadingPositions
from .models import (
    TEXT_SLOT_LABELS,
    TRANSPARENT_MASK_COLOR,
    TextBlock,
    assign_mask_ids,
    block_visual_bounds,
    set_block_slot_text,
    blocks_sharing_mask,
    clear_block_slot,
    get_block_slot_text,
    mask_geometry_key,
    move_block_slot,
    normalize_mask_fill_color,
    split_text_block,
    sync_shared_masks,
    transform_text_case,
    unify_shared_masks,
)
from .dialogs import (
    CbzCoverDialog,
    EditBlockDialog,
    ShortcutsDialog,
    FindReplaceDialog,
    ReplaceFontDialog,
    ReplaceStyleDialog,
    ApiKeyManagerDialog,
    JsonSyncWizardDialog,
    SplitTextBoxDialog,
    PdfTextImportDialog,
)
from .proofreading_dialog import ProofreadingDialog, TranslationSpellcheckDialog
from .api_keys import ApiKeyStore
from .review_pacing import is_rate_limit_error
from .proofreading import (
    build_proofreading_prompt,
    build_translation_spellcheck_prompt,
    parse_proofreading_response,
    parse_translation_spellcheck_response,
)
from .canvas import MangaCanvas, MangaScrollArea, resize_handle_points
from .inline_editor import InlineTextEditor, FormatToolbar
from .ocr_engine import OcrManager
from .project_io import (
    save_project, load_project as load_project_file, load_json_if_exists,
    is_combined_project, export_combined_project, load_combined_project, export_cbz,
    export_mgt, load_mgt, default_project_path,
)
from . import mgt_format
from . import style_presets, translation_prompt
from . import auto_style
from .auto_style_dialog import AutoStyleDialog, SCOPE_ALL, load_choice, save_choice
from .style_gallery import StyleHotkeyFilter, hotkey_digit, is_backtick_hotkey
from .builtin_fonts import default_font_family, register_builtin_fonts
from .font_library import FONT_EXTENSIONS as USER_FONT_EXTENSIONS, import_fonts, load_user_fonts, missing_font_families
from .media_import import (
    expand_media_paths,
    extract_pdf_text_pages,
    pdf_page_to_text_blocks,
    save_archive_project,
    style_block_from_pdf,
)
from .pdf_text_import import aggregate_pdf_text_import, build_pdf_text_import_records
from .mask_geometry import fit_rect_inside_mask, mask_neighbors
from .mask_fill import find_closed_region
from .thumbnail_panel import ThumbnailPanel
from .block_list_panel import BlockListPanel
from .translator import (
    fetch_gemini_models,
    GeminiTranslator,
    OpenAICompatibleTranslator,
    ExternalSimpleTranslator,
    QuotaExceededError,
    PartialTranslationsError,
    LANG_NAMES,
    STYLE_PRESETS,
    GEMINI_MODELS,
    PROVIDERS,
    DEFAULT_MAX_PROMPT_TOKENS,
    TOKEN_OVERFLOW_HINTS,
    _estimate_prompt_tokens,
)
from .context_memory import ContextMemory
from .ribbon import RibbonWidget
from .side_panel import SidePanel
from . import text_fx
from . import text_layout
from .block_text import BlockTextRenderer, refresh_installed_families
from .print_dialog import PrintDialog
from .image_io import (
    load_pixmap, oriented_image_size, set_edited_page, get_edited_page, clear_edited_page, edited_pages,
    set_clean_layer, get_clean_layer, clear_clean_layer, clear_all_clean_layers, clean_layers,
)
from .utils import qimage_to_bgr, bgr_to_qimage, qimage_to_bgra, bgra_to_qimage, load_cv_image
from . import image_edit
from .runtime_paths import ensure_runtime_directories


class MangaEditorPro(BlockTextRenderer, QMainWindow):
    BLANK_PAGE_PREFIX = "__blank_page__::"
    gemini_models_ready = pyqtSignal(list)

    def __init__(self, splash=None):
        super().__init__()
        self.splash = splash
        self.setWindowTitle("AI Manga Editor - Pro Edition")
        self.setGeometry(100, 100, 1300, 850)
        self.settings = self._create_settings()
        self.recent_sources = RecentSources(self.settings)
        self.reading_positions = ReadingPositions(self.settings)
        self._resume_source = None  # (kind, path) of the opened source whose last page is remembered
        self.api_keys = ApiKeyStore(self.settings)
        self._api_usage_timer = QTimer(self)
        self._api_usage_timer.setInterval(3000)
        self._api_usage_timer.timeout.connect(self.api_keys.flush)
        self._api_usage_timer.start()
        self.runtime_layout = ensure_runtime_directories()

        self.ocr_blocks = []
        self.undo_stack = []
        self.redo_stack = []
        self.pixmap = None
        self.zoom_factor = 1.0
        self.canvas_preview_offset = QPointF(0.0, 0.0)
        self._center_image_on_next_display = True
        self._base_center_pad_x = 0.0
        self._base_center_pad_y = 0.0
        self.image_path = None
        self.image_paths = []
        self._media_tempdir = None
        self._archive_page_sources = {}
        self._opened_media_source_paths = []
        self.project_path = None  # the .mgt Ctrl+S writes to; None when the pages share no single source
        self._pdf_page_data = {}
        self._pdf_project_sources = {}
        self.current_image_index = -1
        self._blank_page_counter = 0
        self.image_ocr_data = {}
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []
        self.progress_dialog = None
        self.read_right_to_left = self.settings.value("rtl_mode", False, type=bool)
        self.display_lang_index = self.settings.value("display_lang", 0, type=int)
        self.ocr_method = self.settings.value("ocr_method", "auto")
        self.detect_method = self.settings.value("detect_method", "hybrid")
        self.show_masking = True
        self._inpaint_cache = None  # (image_path, mask_key, QPixmap)
        self.translator = None
        self.context_memory = ContextMemory()
        self.show_textboxes = True
        self.image_only_mode = False  # original image only: masks and text boxes hidden
        self.edit_all_pages_mode = False
        self.mask_edit_mode = False
        self.mask_bitmap = None  # np.ndarray H×W uint8 for current image
        self.mask_brush_size = 20
        self.mask_brush_erase = False  # False=draw, True=erase
        self.mask_tool_mode = "brush"  # brush | rect | pen | fill | move | resize
        self._pen_nodes = []  # [anchor_x, anchor_y, out_handle_x, out_handle_y] of the path being drawn
        self._pen_hover = None
        self._mask_target = "text"  # "text": masks of text boxes, "clean": area to inpaint out of the image
        self.clean_engine = "lama"
        self._lama = None
        self._image_history = {}  # page path -> snapshots taken before rotate/flip/clean
        self._clean_unsaved = set()  # pages whose inpaint layer is not yet saved into a .mgt
        self.manual_tool_mode = "rect"  # rect | lasso
        self._mask_painting = False  # Track active brush stroke
        self._mask_repaint_pending = False
        self._inline_preview_pending = False
        self._vector_scale = None  # device dots per image pixel while painting a PDF/printer page, else None
        self._device_ratio = 1.0  # device pixels per canvas pixel of the current preview
        self._exact_raster = False  # True once the zoom has settled: text rasters are then built at the screen's exact scale
        self._raster_key = None
        self._raster_timer = QTimer(self)
        self._raster_timer.setSingleShot(True)
        self._raster_timer.setInterval(180)
        self._raster_timer.timeout.connect(self._settle_raster)
        self._mask_session_dirty = False  # brush/rect edits not yet applied to the blocks
        self._selected_mask_blocks = []  # blocks whose masks are selected in move/resize tool
        self.move_scope_mode = "textbox"  # both | mask | textbox
        self._block_clipboard = None  # {"scope", "blocks", "path", "pastes": {page: count}} of the last Ctrl+C
        self._fill_source = None  # (pixmap cache key, BGR page) the fill tool reads
        self.perspective_warp_mode = False
        self.find_replace_dialog = None
        self._fr_matches = []
        self._fr_cursor = -1
        self._fr_signature = None

        self.show_splash_message(tr("Đang nạp OCR và khởi tạo AI..."), 0.45)
        self.ocr_manager = OcrManager()

        last_lang = self.settings.value("last_language", "Tiếng Anh")
        self.show_splash_message(tr("Đang nạp ngôn ngữ OCR: {0}...").format(last_lang), 0.65)
        self.ocr_manager.load_ocr_by_lang(last_lang)

        self.show_splash_message(tr("Đang nạp font tích hợp..."), 0.8)
        register_builtin_fonts()  # before init_ui so the font pickers list them
        self.show_splash_message(tr("Đang dựng giao diện..."), 0.88)
        self.init_ui(last_lang)
        self.show_splash_message(tr("Đang nạp font tùy chọn..."), 0.97)
        self._load_custom_fonts_from_resources()

    @property
    def selected_mask_blocks(self):
        if not hasattr(self, "_selected_mask_blocks"):
            self._selected_mask_blocks = []
        return self._selected_mask_blocks

    @selected_mask_blocks.setter
    def selected_mask_blocks(self, blocks):
        if blocks is None:
            self._selected_mask_blocks = []
        elif isinstance(blocks, (list, set, tuple)):
            self._selected_mask_blocks = list(blocks)
        else:
            self._selected_mask_blocks = [blocks]

    @property
    def selected_mask_block(self):
        blocks = self.selected_mask_blocks
        return blocks[-1] if blocks else None

    @selected_mask_block.setter
    def selected_mask_block(self, block):
        if block is None:
            self._selected_mask_blocks = []
        else:
            self._selected_mask_blocks = [block]

    def show_splash_message(self, message, progress=None):
        if self.splash:
            if hasattr(self.splash, "set_step"):
                self.splash.set_step(message, progress)
                return
            self.splash.showMessage(
                message,
                Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom,
                QColor("#333333"),
            )
            QApplication.processEvents()

    def _create_settings(self):
        from PyQt6.QtCore import QSettings

        settings = QSettings("MyMangaTool", "MangaEditor")
        return settings

    def show_toast(self, message, color="#2ecc71", duration=3000):
        self.statusBar.showMessage(message, duration)
        self.statusBar.setStyleSheet(f"color: {color}; font-weight: bold;")

    def _show_progress_popup(self, title, label, maximum=0):
        self._close_progress_popup()
        dialog = QProgressDialog(label, None, 0, max(0, int(maximum)), self)
        dialog.setWindowTitle(title)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setCancelButton(None)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setValue(0)
        dialog.setLabelText(label)
        self.progress_dialog = dialog
        dialog.show()
        QApplication.processEvents()

    def _update_progress_popup(self, value=None, label=None, maximum=None):
        if not self.progress_dialog:
            return
        if maximum is not None:
            self.progress_dialog.setMaximum(max(0, int(maximum)))
        if label is not None:
            self.progress_dialog.setLabelText(label)
        if value is not None:
            self.progress_dialog.setValue(int(value))
        QApplication.processEvents()

    def _close_progress_popup(self):
        if self.progress_dialog is not None:
            self.progress_dialog.close()
            self.progress_dialog.deleteLater()
            self.progress_dialog = None
            QApplication.processEvents()

    @contextlib.contextmanager
    def _busy(self, title, label, maximum=0):
        """Progress window plus wait cursor around a long step, so the app never looks frozen (maximum 0 = no known total)."""
        nested = self.progress_dialog is not None  # a bigger task already shows one: only retitle it
        if nested:
            self._update_progress_popup(label=label)
        else:
            self._show_progress_popup(title, label, maximum)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            yield
        finally:
            QApplication.restoreOverrideCursor()
            if not nested:
                self._close_progress_popup()

    def _busy_progress(self, done, total, label):
        self._update_progress_popup(done, label, total)

    def _run_background_call(self, fn):
        """Run a blocking callable off the UI thread while keeping the window responsive."""
        # A plain Python thread is used on purpose: no QObject ever lives in or
        # is destroyed from the worker thread. Destroying a PyQt QObject there
        # (deleteLater on a worker/QThread) needs the GIL while holding Qt's
        # signal-slot mutex, which deadlocks against the UI thread.
        result_box = {"value": None, "error": None}

        def _target():
            try:
                result_box["value"] = fn()
            except BaseException as exc:  # noqa: BLE001 - re-raised on the UI thread
                result_box["error"] = exc

        thread = threading.Thread(target=_target, name="background-call", daemon=True)
        loop = QEventLoop(self)
        poll = QTimer(loop)
        poll.setInterval(20)

        def _check():
            if not thread.is_alive():
                poll.stop()
                loop.quit()

        poll.timeout.connect(_check)
        thread.start()
        poll.start()
        if thread.is_alive():
            loop.exec()
        poll.stop()
        thread.join()

        if result_box["error"] is not None:
            raise result_box["error"]
        return result_box["value"]

    def on_lang_changed(self, lang):
        lang = untr(lang)  # the OCR engines are keyed by the Vietnamese language names
        self.settings.setValue("last_language", lang)
        self.ocr_manager.load_ocr_by_lang(lang)
        if "Trung" in str(lang):
            self.direction_combo.setCurrentIndex(1 if "dọc" in str(lang).lower() else 0)

    def on_direction_changed(self, index):
        self.read_right_to_left = index == 1
        self.settings.setValue("rtl_mode", self.read_right_to_left)
        if self.ocr_blocks:
            self.sort_blocks()
            self.update_display()
            self.block_list_panel.update_blocks(self.ocr_blocks)

    def on_ocr_method_changed(self, text):
        mapping = {
            "OCR: Tự động theo ngôn ngữ": "auto",
            "OCR: EasyOCR": "easyocr",
            "OCR: MangaOCR (Tiếng Nhật)": "mangaocr",
            "OCR: PaddleOCR": "paddleocr",
            "OCR: Vintern (Tiếng Việt)": "vintern",
            "OCR: VietOCR (Tiếng Việt)": "vietocr",
            "OCR: VietOCR Fine-tune HL Comic (Tiếng Việt)": "vietocr_ft",
        }
        self.ocr_method = mapping.get(untr(str(text)), "auto")
        self.settings.setValue("ocr_method", self.ocr_method)

    def on_detect_method_changed(self, text):
        mapping = {
            "Detect: Kết hợp (Comic + YOLO)": "hybrid",
            "Detect: YOLO Bubble Seg": "yolo",
            "Detect: Comic Text Detector": "comic",
            "Detect: Không detect (toàn ảnh)": "none",
        }
        self.detect_method = mapping.get(untr(str(text)), "hybrid")
        self.settings.setValue("detect_method", self.detect_method)

    def toggle_read_direction(self):
        """Toggle OCR reading direction through combo so all UI remains in sync."""
        if not hasattr(self, "direction_combo") or self.direction_combo is None:
            return
        current = int(self.direction_combo.currentIndex())
        self.direction_combo.setCurrentIndex(0 if current == 1 else 1)

    def on_display_lang_changed(self, index):
        """Column buttons: clicking the active one again toggles an image-only view."""
        index = int(index)
        if self.image_only_mode:
            self._set_display_language(index)
        elif index == self.display_lang_index:
            self.image_only_mode = True
            if hasattr(self, "ribbon"):
                self.ribbon.set_display_index(None)
            MangaEditorPro._clear_hidden_selection(self)
            self.show_toast(tr("Chỉ hiển thị ảnh gốc (bấm lại nút cột để hiện mask và textbox)"), "#3498db")
            self.update_display()
        else:
            self._set_display_language(index)

    def boxes_interactive(self):
        return self.show_textboxes and not self.image_only_mode

    def masks_interactive(self):
        return self.show_masking and not self.image_only_mode

    def _clear_hidden_selection(self):
        """Hidden text boxes and masks stay unselected, so no click or key can still act on them."""
        changed = False
        if not MangaEditorPro.boxes_interactive(self):
            for block in self.ocr_blocks:
                if block.selected:
                    block.selected = False
                    changed = True
        if not MangaEditorPro.masks_interactive(self) and self.selected_mask_blocks:
            self.selected_mask_blocks = []
            changed = True
        if changed:
            self.on_canvas_selection_changed(switch_to_edit=False)

    def _set_display_language(self, index, update_ui=True):
        """Set display language and synchronize all display controls."""
        index = int(index)
        self.image_only_mode = False
        self.display_lang_index = index
        self.settings.setValue("display_lang", index)

        if update_ui:
            if hasattr(self, "ribbon"):
                self.ribbon.set_display_index(index)

        self.update_display()

    def toggle_manual_mode(self, checked):
        if hasattr(self, "ribbon"):
            for name in ("manual_btn_edit", "manual_btn_ai", "manual_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(bool(checked))
                    btn.blockSignals(False)
        self.canvas.setCursor(Qt.CursorShape.CrossCursor if checked else Qt.CursorShape.ArrowCursor)
        status = tr("BẬT") if checked else tr("TẮT")
        label = "Lasso" if self.manual_tool_mode == "lasso" else "Rectangle"
        self.show_toast(tr("Chế độ chọn vùng OCR thủ công: {0} | Tool={1}").format(status, label))

    def set_manual_tool_mode(self, mode):
        mode = "lasso" if str(mode).lower() == "lasso" else "rect"
        self.manual_tool_mode = mode
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_manual_tool_mode"):
            self.ribbon.set_manual_tool_mode(mode)
        if self.manual_btn.isChecked():
            label = "Lasso" if mode == "lasso" else "Rectangle"
            self.show_toast(tr("Tool OCR thủ công: {0}").format(label), "#3498db")

    def toggle_masking(self, checked):
        self.show_masking = checked
        if hasattr(self, "ribbon"):
            for name in ("mask_btn_edit", "mask_btn_ai", "mask_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(bool(checked))
                    btn.blockSignals(False)
        self._inpaint_cache = None  # Invalidate cache
        status = tr("BẬT") if checked else tr("TẮT")
        self.show_toast(tr("Masking che chữ gốc: {0}").format(status))
        self._clear_hidden_selection()
        self.update_display()

    def toggle_textboxes(self, checked):
        self.show_textboxes = checked
        if hasattr(self, "ribbon"):
            for name in ("textbox_btn_edit", "textbox_btn_ai", "textbox_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(bool(checked))
                    btn.blockSignals(False)
        if hasattr(self, "quick_textbox_btn"):
            self.quick_textbox_btn.blockSignals(True)
            self.quick_textbox_btn.setChecked(bool(checked))
            self.quick_textbox_btn.blockSignals(False)
        status = tr("BẬT") if checked else tr("TẮT")
        self.show_toast(tr("Hiển thị Text Box: {0}").format(status))
        self._clear_hidden_selection()
        self.update_display()

    def toggle_edit_all_pages(self, checked):
        self.edit_all_pages_mode = bool(checked)
        scope = tr("TẤT CẢ TRANG") if self.edit_all_pages_mode else tr("TRANG HIỆN TẠI")
        self.show_toast(tr("Phạm vi chỉnh sửa: {0}").format(scope), "#3498db")

    def set_mask_erase(self, enabled):
        """Switch the mask brush between draw and erase; every erase button and the cursor follow."""
        self.mask_brush_erase = bool(enabled)
        ribbon = getattr(self, "ribbon", None)
        if ribbon is not None:
            ribbon.sync_mask_erase(self.mask_brush_erase)
        canvas = getattr(self, "canvas", None)
        if canvas is not None:
            canvas.update_brush_cursor()

    def toggle_mask_edit_mode(self, checked):
        dirty = self._mask_session_dirty
        self.mask_edit_mode = checked
        cleaning = self._mask_target == "clean"
        if hasattr(self, "ribbon"):
            for name in ("mask_edit_btn_edit", "mask_edit_btn_ai", "mask_edit_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(bool(checked) and not cleaning)
                    btn.blockSignals(False)
            draw_btn = getattr(self.ribbon, "clean_draw_btn", None)
            if draw_btn:
                draw_btn.blockSignals(True)
                draw_btn.setChecked(bool(checked) and cleaning)
                draw_btn.blockSignals(False)
        if checked:
            self._build_mask_bitmap()
            self.set_mask_erase(False)
            self.canvas.setCursor(
                Qt.CursorShape.CrossCursor
                if self.mask_tool_mode in ("brush", "rect", "pen", "fill")
                else Qt.CursorShape.ArrowCursor
            )
            self.canvas.update_brush_cursor()
            tool_labels = {"rect": "Rect", "brush": "Brush", "pen": "Pen", "fill": "Fill", "move": tr("Di chuyển"), "resize": "Resize"}
            tool_label = tool_labels.get(self.mask_tool_mode, "Brush")
            if self.mask_tool_mode == "move":
                hint = tr("kéo mask để dời vị trí")
            elif self.mask_tool_mode == "resize":
                hint = tr("kéo 4 góc mask để co giãn")
            elif self.mask_tool_mode == "fill":
                hint = tr("click vào vùng kín để tô mask, chuột phải/X để tẩy")
            elif self.mask_tool_mode == "pen":
                hint = tr("click đặt điểm, kéo để uốn cong, click điểm đầu/Enter để chốt")
            else:
                hint = tr("LMB vẽ, RMB/X tẩy, Scroll cỡ brush")
            self.show_toast(
                tr("Chế độ sửa Mask: BẬT | Tool={0} ({1}, Enter áp dụng)").format(tool_label, hint),
                "#e67e22",
            )
            if cleaning:
                self.show_toast(
                    tr("Vẽ vùng cần xoá (màu đỏ) | Tool={0} ({1}). Enter hoặc nút Xoá để inpaint").format(tool_label, hint),
                    "#e74c3c",
                )
        else:
            clean_mask = self.mask_bitmap if cleaning else None
            self._mask_target = "text"
            self._purge_mask_history()
            self._pen_nodes = []
            self._pen_hover = None
            if not cleaning:
                if dirty:
                    self.save_undo()
                self._apply_mask_bitmap()
            self.selected_mask_block = None
            if hasattr(self, "canvas"):
                self.canvas._mask_op_block = None
                self.canvas._mask_op_mode = None
                self.canvas._mask_op_corner = -1
                self.canvas._mask_op_bounds = None
                self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
            if cleaning:
                self._apply_clean_mask(clean_mask)
            else:
                self.show_toast(tr("Chế độ sửa Mask: TẮT - đã áp dụng thay đổi"))
        self.update_display()

    def _discard_mask_edit_session(self, notify=False):
        """Force-exit mask edit mode and discard in-progress bitmap edits."""
        had_state = bool(self.mask_edit_mode or self.mask_bitmap is not None or self._mask_painting)
        self.mask_edit_mode = False
        self.mask_bitmap = None
        self._mask_painting = False
        self._purge_mask_history()
        self._pen_nodes = []
        self._pen_hover = None
        self._mask_target = "text"
        self.selected_mask_block = None
        if hasattr(self, "canvas"):
            if hasattr(self.canvas, "rubber_band"):
                self.canvas.rubber_band.hide()
            self.canvas._mask_op_block = None
            self.canvas._mask_op_mode = None
            self.canvas._mask_op_corner = -1
            self.canvas._mask_op_bounds = None
            self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
        if hasattr(self, "ribbon"):
            for name in ("mask_edit_btn_edit", "mask_edit_btn_ai", "mask_edit_btn", "clean_draw_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(False)
                    btn.blockSignals(False)
        if notify and had_state:
            self.show_toast(tr("Đã hủy sửa Mask tạm thời trước khi chuyển ảnh"), "#e67e22")

    def set_mask_tool_mode(self, mode):
        mode = str(mode).lower()
        if mode not in ("brush", "rect", "pen", "fill", "move", "resize"):
            mode = "brush"
        if mode in ("move", "resize") and self.mask_edit_mode:
            self._commit_mask_bitmap_edits()
        self.mask_tool_mode = mode
        self._pen_nodes = []
        self._pen_hover = None
        if hasattr(self, "canvas"):
            self.canvas._mask_op_block = None
            self.canvas._mask_op_mode = None
            self.canvas._mask_op_corner = -1
            self.canvas._mask_op_bounds = None
            if self.mask_edit_mode:
                self.canvas.setCursor(
                    Qt.CursorShape.CrossCursor if mode in ("brush", "rect", "pen", "fill") else Qt.CursorShape.ArrowCursor
                )
                self.canvas.update_brush_cursor()
        if mode in ("move", "resize"):
            self.selected_mask_block = None
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_mask_tool_mode"):
            self.ribbon.set_mask_tool_mode(mode)
        tool_labels = {"rect": "Rect", "brush": "Brush", "pen": "Pen", "fill": "Fill", "move": tr("Di chuyển"), "resize": "Resize"}
        self.show_toast(f"Mask tool: {tool_labels.get(mode, mode)}", "#e67e22")
        self.update_display()

    def _commit_mask_bitmap_edits(self):
        """Brush/pen/rect/fill only paint the bitmap; move/resize act on blocks, so hand the strokes to the blocks first."""
        if self.mask_bitmap is None or self._mask_target == "clean" or not self._mask_session_dirty:
            return
        self._purge_mask_history()
        self.save_undo()
        self._apply_mask_bitmap()

    def resize_mask_by(self, pixels):
        """Grow (pixels > 0) or shrink (< 0) the mask: the selected masks with the move/resize tool, else the whole page."""
        pixels = int(pixels)
        if not self.mask_edit_mode or self.mask_bitmap is None:
            self.show_toast(tr("Bật chế độ sửa Mask để thu/nở mask."), "#e67e22")
            return
        if pixels == 0:
            return
        by_selection = self.mask_tool_mode in ("move", "resize") and self._mask_target != "clean"
        selected = [b for b in self.selected_mask_blocks if self._block_has_mask(b)] if by_selection else []
        if by_selection and not selected:
            self.show_toast(tr("Chọn mask bằng công cụ Di chuyển/Resize để thu/nở."), "#e67e22")
            return
        if selected:
            self._commit_mask_bitmap_edits()
            region = np.zeros_like(self.mask_bitmap)
            for block in selected:
                for poly in getattr(block, "mask_polygons", []) or []:
                    if len(poly) >= 3:
                        cv2.fillPoly(region, [np.array(poly, dtype=np.int32).reshape(-1, 1, 2)], 255)
                for x, y, w, h in block.mask_rects:
                    cv2.rectangle(region, (int(x), int(y)), (int(x + w), int(y + h)), 255, -1)
            _, labels = cv2.connectedComponents(self.mask_bitmap)
            touched = np.unique(labels[(region > 0) & (self.mask_bitmap > 0)])
            part = np.where(np.isin(labels, touched[touched > 0]), 255, 0).astype(np.uint8)
        else:
            part = self.mask_bitmap.copy()
        if not part.any():
            self.show_toast(tr("Không có mask để thu/nở."), "#e67e22")
            return
        size = 2 * abs(pixels) + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        changed = cv2.dilate(part, kernel) if pixels > 0 else cv2.erode(part, kernel)
        if not by_selection:
            self.save_mask_undo()
        self.mask_bitmap = np.where(part > 0, 0, self.mask_bitmap).astype(np.uint8)
        self.mask_bitmap = np.maximum(self.mask_bitmap, changed)
        self._mask_session_dirty = True
        if by_selection:
            self._commit_mask_bitmap_edits()
        self.update_display()
        self.show_toast(f"Mask {tr("nở") if pixels > 0 else 'thu'} {abs(pixels)} px", "#e67e22")

    def pen_close_hit(self, pos):
        """True when `pos` is on the first anchor of a path that already has enough points to close."""
        if len(self._pen_nodes) < 3:
            return False
        radius = 9.0 / max(0.2, float(self.zoom_factor))
        return math.hypot(pos.x() - self._pen_nodes[0][0], pos.y() - self._pen_nodes[0][1]) <= radius

    def pen_add_node(self, pos):
        self._pen_nodes.append([float(pos.x()), float(pos.y()), float(pos.x()), float(pos.y())])

    def pen_set_last_handle(self, pos):
        if self._pen_nodes:
            self._pen_nodes[-1][2:] = [float(pos.x()), float(pos.y())]

    def pen_remove_last_node(self):
        if self._pen_nodes:
            self._pen_nodes.pop()
            self.update_display()

    def pen_cancel(self):
        self._pen_nodes = []
        self._pen_hover = None
        self.update_display()

    def pen_commit(self):
        """Close the pen path and paint (or erase, with X) its area into the mask bitmap."""
        if self.mask_bitmap is None:
            return
        if len(self._pen_nodes) < 3:
            self.show_toast(tr("Pen cần ít nhất 3 điểm để chốt vùng."), "#e67e22")
            return
        points = np.round(np.asarray(flatten_pen_path(self._pen_nodes, closed=True))).astype(np.int32)
        self.save_mask_undo()
        cv2.fillPoly(self.mask_bitmap, [points.reshape(-1, 1, 2)], 0 if self.mask_brush_erase else 255)
        self._pen_nodes = []
        self._pen_hover = None
        self.update_display()

    def _draw_pen_preview(self, painter):
        """Outline, anchors and handles of the pen path being drawn (painter is in image coordinates)."""
        nodes = self._pen_nodes
        if self.mask_tool_mode != "pen" or not nodes:
            return
        zoom = max(0.2, float(self.zoom_factor))
        accent = QColor(231, 76, 60) if self.mask_brush_erase else QColor(255, 140, 0)
        path = QPainterPath(QPointF(nodes[0][0], nodes[0][1]))
        for previous, current in zip(nodes, nodes[1:]):
            inx, iny = mirrored_pen_handle(current)
            path.cubicTo(QPointF(previous[2], previous[3]), QPointF(inx, iny), QPointF(current[0], current[1]))
        hover = self._pen_hover
        if hover is not None:
            last = nodes[-1]
            path.cubicTo(QPointF(last[2], last[3]), hover, hover)
        painter.save()
        painter.setPen(QPen(accent, 1.5 / zoom))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        handle_pen = QPen(accent, 1.0 / zoom)
        for index, node in enumerate(nodes):
            anchor = QPointF(node[0], node[1])
            if (node[2], node[3]) != (node[0], node[1]) and (index == len(nodes) - 1 or len(nodes) < 4):
                out = QPointF(node[2], node[3])
                inn = QPointF(*mirrored_pen_handle(node))
                painter.setPen(handle_pen)
                painter.drawLine(inn, out)
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                for end in (inn, out):
                    painter.drawEllipse(end, 3.0 / zoom, 3.0 / zoom)
            half = 3.5 / zoom
            painter.setPen(handle_pen)
            painter.setBrush(QBrush(accent if index == 0 else QColor(255, 255, 255)))
            painter.drawRect(QRectF(anchor.x() - half, anchor.y() - half, 2 * half, 2 * half))
        if hover is not None and self.pen_close_hit(hover):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(nodes[0][0], nodes[0][1]), 8.0 / zoom, 8.0 / zoom)
        painter.restore()

    def _build_mask_bitmap(self):
        """Build a binary mask bitmap from block mask polygons (fallback to rects)."""
        if not self.pixmap:
            self.mask_bitmap = None
            return
        h, w = self.pixmap.height(), self.pixmap.width()
        self.mask_bitmap = np.zeros((h, w), dtype=np.uint8)
        if self._mask_target == "clean":
            return
        for block in self.ocr_blocks:
            drew_polygon = False
            for poly in getattr(block, "mask_polygons", []) or []:
                if len(poly) < 3:
                    continue
                pts = np.array([[int(p[0]), int(p[1])] for p in poly], dtype=np.int32).reshape((-1, 1, 2))
                cv2.fillPoly(self.mask_bitmap, [pts], 255)
                drew_polygon = True
            if drew_polygon:
                continue
            for mr in block.mask_rects:
                bx, by, bw, bh = int(mr[0]), int(mr[1]), int(mr[2]), int(mr[3])
                x1 = max(0, bx)
                y1 = max(0, by)
                x2 = min(w, bx + bw)
                y2 = min(h, by + bh)
                self.mask_bitmap[y1:y2, x1:x2] = 255

    def _apply_mask_bitmap(self):
        """Convert edited bitmap into per-block vector polygons (and bbox fallback rects)."""
        if self.mask_bitmap is None:
            return
        self._inpaint_cache = None
        page_cache = {}

        def background_color(polygons):
            """Fill colour for a new mask region, taken from the page around it (None when it cannot be read)."""
            if self.pixmap is None or not polygons:
                return None
            if "image" not in page_cache:
                page_cache["image"] = qimage_to_bgr(self.pixmap.toImage())
            polygon = max(polygons, key=lambda points: cv2.contourArea(np.array(points, dtype=np.float32)))
            return self.ocr_manager._estimate_manual_fill_color(page_cache["image"], polygon)

        had_mask = [self._block_has_mask(block) for block in self.ocr_blocks]
        old_mask_rects = [[list(rect) for rect in block.mask_rects] for block in self.ocr_blocks]
        new_colors = {}
        # Find connected components in the mask
        num_labels, labels = cv2.connectedComponents(self.mask_bitmap)
        new_rects_by_block = {}
        new_polygons_by_block = {}
        orphans = []  # components with no text box to own them (page without any box)
        # For each block, collect mask regions that overlap with original block rect
        for idx, block in enumerate(self.ocr_blocks):
            new_rects_by_block[idx] = []
            new_polygons_by_block[idx] = []
        # Assign each component to the nearest block based on overlap
        for label_id in range(1, num_labels):
            component_mask = (labels == label_id).astype(np.uint8) * 255
            ys, xs = np.where(component_mask)
            if len(xs) == 0:
                continue
            cx, cy = int(np.mean(xs)), int(np.mean(ys))
            bx, by, bw, bh = cv2.boundingRect(component_mask)

            contour_polygons = []
            contours, _ = cv2.findContours(component_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for contour in contours:
                if cv2.contourArea(contour) < 4:
                    continue
                epsilon = max(1.0, 0.005 * cv2.arcLength(contour, True))
                simplified = cv2.approxPolyDP(contour, epsilon, True)
                polygon = [[int(p[0][0]), int(p[0][1])] for p in simplified]
                if len(polygon) >= 3:
                    contour_polygons.append(polygon)
            if not contour_polygons:
                contour_polygons = [[[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]]]

            # Find best matching block
            best_idx = -1
            best_overlap = 0
            for idx, block in enumerate(self.ocr_blocks):
                br = block.rect
                # Check overlap between component bbox and block rect
                ox1 = max(bx, int(br.x()))
                oy1 = max(by, int(br.y()))
                ox2 = min(bx + bw, int(br.x() + br.width()))
                oy2 = min(by + bh, int(br.y() + br.height()))
                overlap = max(0, ox2 - ox1) * max(0, oy2 - oy1)
                if overlap > best_overlap:
                    best_overlap = overlap
                    best_idx = idx
            if best_idx == -1:
                # Outside every text box: it extends the mask it touches, else it is a new mask of its own.
                best_touch = 0
                for idx, rects in enumerate(old_mask_rects):
                    for rx, ry, rw, rh in rects:
                        touch = max(0, min(bx + bw, rx + rw) - max(bx, rx)) * max(0, min(by + bh, ry + rh) - max(by, ry))
                        if touch > best_touch:
                            best_touch = touch
                            best_idx = idx
            if best_idx >= 0:
                new_rects_by_block[best_idx].append([bx, by, bw, bh])
                new_polygons_by_block[best_idx].extend(contour_polygons)
                if not had_mask[best_idx] and best_idx not in new_colors:
                    new_colors[best_idx] = background_color(contour_polygons)
            else:
                orphans.append(([bx, by, bw, bh], contour_polygons, background_color(contour_polygons)))
        # Update blocks
        self._assign_page_ids()
        for idx, block in enumerate(self.ocr_blocks):
            block.mask_rects = new_rects_by_block.get(idx, [])
            block.mask_polygons = new_polygons_by_block.get(idx, [])
        for idx, color in new_colors.items():
            if color:
                self.ocr_blocks[idx].mask_fill_color = color
        for rect, polygons, color in orphans:
            holder = TextBlock(QRectF(*rect), "")
            holder.mask_rects = [list(rect)]
            holder.mask_polygons = polygons
            if color:
                holder.mask_fill_color = color
            self.ocr_blocks.append(holder)
        if orphans:
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self._assign_page_ids()
            self.block_list_panel.update_blocks(self.ocr_blocks)
        # Components go to one block each; text boxes of one mask_id all get the whole mask.
        unify_shared_masks(self.ocr_blocks)

    def refine_mask_contours_current_page(self):
        """Refine mask contours on current page to better match bubble boundaries."""
        if not self.image_path or not self.ocr_blocks:
            self.show_toast(tr("Không có dữ liệu để refine mask"), "#e67e22")
            return
        try:
            changed = self.ocr_manager.refine_mask_contours(self.image_path, self.ocr_blocks)
            if changed <= 0:
                self.show_toast(tr("Không có mask hợp lệ để refine"), "#e67e22")
                return

            self._inpaint_cache = None
            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.block_list_panel.update_blocks(self.ocr_blocks)
            if self.mask_edit_mode:
                # Rebuild editable mask overlay so user sees new contour immediately.
                self._build_mask_bitmap()
            self.update_display()
            self.show_toast(tr("Đã refine contour cho {0} block").format(changed), "#2ecc71")
        except Exception as exc:
            QMessageBox.critical(self, "Refine Mask", str(exc))

    def paint_mask(self, x, y, erase=False, from_pos=None):
        """Paint or erase on the mask bitmap at image coordinates, joined to `from_pos` so fast strokes leave no gaps."""
        if self.mask_bitmap is None:
            return
        ix, iy = int(x), int(y)
        r = max(1, self.mask_brush_size // 2)
        value = 0 if erase else 255
        if from_pos is not None:
            cv2.line(self.mask_bitmap, (int(from_pos[0]), int(from_pos[1])), (ix, iy), int(value), 2 * r)
        cv2.circle(self.mask_bitmap, (ix, iy), r, int(value), -1)
        self._schedule_mask_repaint()

    def _schedule_mask_repaint(self):
        """Redraw at most once per frame while brushing; the bitmap itself is already up to date."""
        if self._mask_repaint_pending:
            return
        self._mask_repaint_pending = True
        QTimer.singleShot(16, self._flush_mask_repaint)

    def _flush_mask_repaint(self):
        self._mask_repaint_pending = False
        if self.mask_bitmap is not None:
            self.update_display()

    def paint_mask_rect(self, x1, y1, x2, y2, erase=False):
        """Fill or clear a rectangle on the mask bitmap at image coordinates."""
        if self.mask_bitmap is None:
            return
        h, w = self.mask_bitmap.shape
        ax = max(0, min(w, int(min(x1, x2))))
        bx = max(0, min(w, int(max(x1, x2))))
        ay = max(0, min(h, int(min(y1, y2))))
        by = max(0, min(h, int(max(y1, y2))))
        if bx - ax < 1 or by - ay < 1:
            return
        self.mask_bitmap[ay:by, ax:bx] = 0 if erase else 255
        self.update_display()

    def fill_mask_at(self, x, y, erase=False):
        """Paint bucket: add (or erase) the closed area around image point (x, y) to the mask bitmap."""
        if self.mask_bitmap is None or self.pixmap is None:
            return
        key = self.pixmap.cacheKey()
        if self._fill_source is None or self._fill_source[0] != key:
            self._fill_source = (key, qimage_to_bgr(self.pixmap.toImage()))
        region = find_closed_region(self._fill_source[1], (x, y))
        if region is None:
            self.show_toast(tr("Không tìm thấy vùng kín tại đây (outline hở quá 3px hoặc vùng quá lớn)."), "#e67e22")
            return
        self.save_mask_undo()
        self.mask_bitmap[region] = 0 if erase else 255
        self.update_display()

    # ── Copy / paste / duplicate of text boxes and masks ────────────────────────────────

    def _copy_source(self):
        """(blocks, scope) the copy commands act on: masks while editing masks, else the selected text boxes by move scope."""
        if self.mask_edit_mode:
            return [b for b in self.selected_mask_blocks if self._block_has_mask(b)], "mask"
        return [b for b in self.ocr_blocks if b.selected], self.move_scope_mode

    def _clone_for_scope(self, block, scope, dx=0.0, dy=0.0):
        """Copy of `block` holding only what `scope` names (text box, mask or both), moved by (dx, dy); None when it has nothing to copy."""
        if scope == "mask" and not self._block_has_mask(block):
            return None
        clone = TextBlock.from_dict(copy.deepcopy(block.to_dict()))
        clone.mask_id = clone.textbox_id = ""
        if scope == "textbox":
            clone.mask_rects, clone.mask_polygons = [], []
        elif scope == "mask":
            clone.text, clone.translations, clone.html_text = "", [], {}
            clone.rect = QRectF(self._mask_region_bounds(clone))
        clone.rect.translate(dx, dy)
        self._translate_block_mask(clone, dx, dy)
        return clone

    def _clone_blocks(self, sources, scope, dx=0.0, dy=0.0):
        """({id(source): clone}, clones). Sources that share one mask share one clone when only masks are copied."""
        by_source, by_mask = {}, {}
        for block in sources:
            key = mask_geometry_key(block) if scope == "mask" else None
            clone = by_mask.get(key) if key is not None else None
            if clone is None:
                clone = self._clone_for_scope(block, scope, dx, dy)
                if clone is None:
                    continue
                if key is not None:
                    by_mask[key] = clone
            by_source[id(block)] = clone
        return by_source, list({id(c): c for c in by_source.values()}.values())

    def _insert_clones(self, clones, scope):
        """Add the clones to the page on top, selected instead of whatever was selected before."""
        for block in self.ocr_blocks:
            block.selected = False
        self.ocr_blocks.extend(clones)
        self._inpaint_cache = None
        if self.mask_edit_mode:
            self.selected_mask_blocks = list(clones)
        else:
            for clone in clones:
                clone.selected = True
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self._assign_page_ids()
        if self.mask_edit_mode and self.mask_bitmap is not None:
            self._build_mask_bitmap()

    def copy_selection(self):
        blocks, scope = self._copy_source()
        if not blocks:
            return False
        entries = [copy.deepcopy(block.to_dict()) for block in blocks]
        self._block_clipboard = {"scope": scope, "blocks": entries, "path": self.image_path, "pastes": {}}
        labels = {"both": tr("textbox và mask"), "textbox": "textbox", "mask": "mask"}
        self.show_toast(tr("Đã copy {0} {1}").format(len(entries), labels[scope]), "#3498db")
        return True

    def paste_selection(self):
        """Paste the copied text boxes/masks a little down and to the right of where they were."""
        clip = self._block_clipboard
        if not clip or not self.image_path:
            return False
        pasted = clip["pastes"].get(self.image_path, 0)
        clip["pastes"][self.image_path] = pasted + 1
        side = max(self.pixmap.width(), self.pixmap.height()) if self.pixmap else 1000
        step = max(10, int(round(side * 0.02)))
        steps = pasted + (1 if clip["path"] == self.image_path else 0)
        sources = [TextBlock.from_dict(copy.deepcopy(entry)) for entry in clip["blocks"]]
        _, clones = self._clone_blocks(sources, clip["scope"], step * steps, step * steps)
        if not clones:
            self.show_toast(tr("Không có gì để dán (phạm vi copy không khớp nội dung đã chọn)"), "#e67e22")
            return False
        self.save_undo()
        self._insert_clones(clones, clip["scope"])
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.on_canvas_selection_changed(switch_to_edit=False)
        return True

    def duplicate_selection(self):
        """Ctrl+drag: clone the selection in place and select the clones; returns {id(source): clone} (empty when nothing copies)."""
        blocks, scope = self._copy_source()
        by_source, clones = self._clone_blocks(blocks, scope)
        if not clones:
            return {}
        self._insert_clones(clones, scope)
        self.block_list_panel.update_blocks(self.ocr_blocks)
        return by_source

    # ── Mask region move / resize tools ──────────────────────────

    def _block_has_mask(self, block):
        return bool(block.mask_rects or getattr(block, "mask_polygons", []))

    def apply_mask_color_scope(self, scope):
        scope = str(scope or "selected").lower()
        pages = self._project_text_pages()

        if scope == "selected":
            targets = [block for block in self.selected_mask_blocks if self._block_has_mask(block)]
            page_paths = [self.image_path] if self.image_path else []
            scope_label = tr("mask đang chọn")
        elif scope == "page":
            targets = [block for block in self.ocr_blocks if self._block_has_mask(block)]
            page_paths = [self.image_path] if self.image_path else []
            scope_label = tr("trang hiện tại")
        elif scope == "all":
            targets = [
                block
                for _, blocks in pages
                for block in blocks
                if self._block_has_mask(block)
            ]
            page_paths = [
                path for path, blocks in pages
                if any(self._block_has_mask(block) for block in blocks)
            ]
            scope_label = tr("tất cả các trang")
        else:
            raise ValueError(tr("Phạm vi màu mask không hợp lệ: {0}").format(scope))

        if not targets:
            self.show_toast(tr("Không có mask trong phạm vi {0}").format(scope_label), "#e67e22")
            return

        current_color = normalize_mask_fill_color(
            getattr(targets[0], "mask_fill_color", "#FFFFFF")
        )
        initial_color = (
            QColor(0, 0, 0, 0)
            if current_color == TRANSPARENT_MASK_COLOR
            else QColor(current_color)
        )
        color = QColorDialog.getColor(
            initial_color,
            self,
            tr("Chọn màu mask (Alpha 0 = transparent)"),
            QColorDialog.ColorDialogOption.ShowAlphaChannel,
        )
        if not color.isValid():
            return

        if scope == "all":
            self.save_undo_pages(page_paths)
        else:
            self.save_undo()
        color_name = TRANSPARENT_MASK_COLOR if color.alpha() == 0 else color.name()
        for block in targets:
            block.mask_fill_color = color_name
        if scope == "all":
            for _, page_blocks in pages:
                sync_shared_masks(page_blocks, targets)
        else:
            sync_shared_masks(self.ocr_blocks, targets)

        self._inpaint_cache = None
        self.update_display()
        self.show_toast(
            tr("Đã đổi màu {0} mask ({1}) thành {2}").format(len(targets), scope_label, color_name),
            "#2ecc71",
        )

    @staticmethod
    def _mask_color_polygon(block):
        """Largest mask shape of a block, the one whose surroundings decide its fill colour."""
        polygons = [poly for poly in (getattr(block, "mask_polygons", None) or []) if len(poly) >= 3]
        if polygons:
            return max(polygons, key=lambda pts: cv2.contourArea(np.array(pts, dtype=np.float32)))
        rects = [rect for rect in (block.mask_rects or []) if len(rect) == 4]
        if rects:
            x, y, w, h = max(rects, key=lambda rect: rect[2] * rect[3])
            return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
        return None

    def recompute_mask_colors(self, scope):
        """Re-estimate each mask's fill colour from the page around it (for masks loaded from a project with other image colours)."""
        scope = str(scope or "selected").lower()
        if scope == "selected":
            chosen = [(self.image_path, self.selected_mask_blocks)] if self.image_path else []
            scope_label = tr("mask đang chọn")
        elif scope == "page":
            chosen = [(self.image_path, self.ocr_blocks)] if self.image_path else []
            scope_label = tr("trang hiện tại")
        elif scope == "all":
            chosen = self._project_text_pages()
            scope_label = tr("tất cả các trang")
        else:
            raise ValueError(tr("Phạm vi màu mask không hợp lệ: {0}").format(scope))

        # A mask the user made transparent on purpose stays transparent.
        work = []
        for path, blocks in chosen:
            usable = [
                block for block in blocks if self._block_has_mask(block)
                and normalize_mask_fill_color(getattr(block, "mask_fill_color", "#FFFFFF")) != TRANSPARENT_MASK_COLOR
            ]
            if usable:
                work.append((path, usable))
        if not work:
            self.show_toast(tr("Không có mask nào để tính lại màu ({0})").format(scope_label), "#e67e22")
            return

        if scope == "all":
            self.save_undo_pages([path for path, _ in work])
        else:
            self.save_undo()
        changed = failed = 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for path, blocks in work:
                try:
                    image = load_cv_image(path, with_clean_layer=False)
                except Exception:
                    failed += len(blocks)
                    continue
                recolored = []
                for block in blocks:
                    polygon = self._mask_color_polygon(block)
                    color = self.ocr_manager._estimate_manual_fill_color(image, polygon) if polygon else None
                    if color and color.upper() != normalize_mask_fill_color(block.mask_fill_color).upper():
                        block.mask_fill_color = color
                        recolored.append(block)
                if recolored:
                    sync_shared_masks(self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, []), recolored)
                changed += len(recolored)
        finally:
            QApplication.restoreOverrideCursor()

        self._inpaint_cache = None
        self.update_display()
        message = tr("Đã tính lại màu {0} mask ({1})").format(changed, scope_label)
        if failed:
            message += tr("; không đọc được ảnh cho {0} mask").format(failed)
        self.show_toast(message, "#e67e22" if failed else "#2ecc71")

    def _mask_region_bounds(self, block):
        """Bounding rect (QRectF) covering all mask rects/polygons of a block."""
        xs, ys = [], []
        for poly in getattr(block, "mask_polygons", []) or []:
            for pt in poly:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
        for mr in block.mask_rects:
            xs.extend([float(mr[0]), float(mr[0] + mr[2])])
            ys.extend([float(mr[1]), float(mr[1] + mr[3])])
        if not xs:
            return None
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _draw_mask_selection(self, painter):
        """Outline all currently selected mask region(s) (move/resize tools)."""
        blocks = [b for b in self.selected_mask_blocks if self._block_has_mask(b)]
        if not blocks or not self.mask_edit_mode:
            return
        if self.mask_tool_mode not in ("move", "resize"):
            return
        from PyQt6.QtGui import QPolygonF
        painter.save()
        pen = QPen(QColor(255, 140, 0), 2.0 / max(0.4, float(self.zoom_factor)), Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for block in blocks:
            polygons = getattr(block, "mask_polygons", []) or []
            drew = False
            for poly in polygons:
                if len(poly) >= 3:
                    qpoly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in poly])
                    painter.drawPolygon(qpoly)
                    drew = True
            if not drew:
                for mr in block.mask_rects:
                    painter.drawRect(QRectF(mr[0], mr[1], mr[2], mr[3]))
                    drew = True
            if not drew:
                bounds = self._mask_region_bounds(block)
                if bounds is not None:
                    painter.drawRect(bounds)
            # Corner handles when resize tool is active and exactly 1 block is selected.
            if self.mask_tool_mode == "resize" and len(blocks) == 1:
                bounds = self._mask_region_bounds(block)
                if bounds is not None:
                    handle = 10.0 / max(0.4, float(self.zoom_factor))
                    painter.setPen(QPen(QColor(255, 140, 0), 1.2))
                    painter.setBrush(QBrush(QColor(255, 255, 255, 235)))
                    for corner in (
                        bounds.topLeft(), bounds.topRight(),
                        bounds.bottomRight(), bounds.bottomLeft(),
                    ):
                        painter.drawRect(QRectF(
                            corner.x() - handle / 2, corner.y() - handle / 2, handle, handle
                        ))
        painter.restore()

    def hit_test_mask_region(self, pos):
        """Return (block, corner) of the mask under image-space ``pos``.

        ``corner`` is a resize handle index (0=TL, 1=TR, 2=BR, 3=BL) or -1 when
        the point is inside the mask body. Returns (None, -1) when nothing hit.
        """
        from PyQt6.QtGui import QPolygonF
        if not self.masks_interactive():
            return None, -1
        handle = 12.0 / max(0.2, float(self.zoom_factor))
        half = handle / 2.0
        for block in reversed(self.ocr_blocks):
            if not self._block_has_mask(block):
                continue
            bounds = self._mask_region_bounds(block)
            if bounds is None:
                continue
            corners = [
                bounds.topLeft(), bounds.topRight(),
                bounds.bottomRight(), bounds.bottomLeft(),
            ]
            for corner_idx, corner in enumerate(corners):
                if QRectF(corner.x() - half, corner.y() - half, handle, handle).contains(pos):
                    return block, corner_idx
            inside = False
            for poly in getattr(block, "mask_polygons", []) or []:
                if len(poly) >= 3:
                    qpoly = QPolygonF([QPointF(float(p[0]), float(p[1])) for p in poly])
                    if qpoly.containsPoint(pos, Qt.FillRule.OddEvenFill):
                        inside = True
                        break
            if not inside:
                for mr in block.mask_rects:
                    if QRectF(mr[0], mr[1], mr[2], mr[3]).contains(pos):
                        inside = True
                        break
            if inside or bounds.contains(pos):
                return block, -1
        return None, -1

    def _translate_block_mask(self, block, dx, dy):
        for poly in getattr(block, "mask_polygons", []) or []:
            for pt in poly:
                pt[0] = float(pt[0]) + dx
                pt[1] = float(pt[1]) + dy
        block.mask_rects = [
            [mr[0] + dx, mr[1] + dy, mr[2], mr[3]] for mr in getattr(block, "mask_rects", []) or []
        ]

    def _scale_block_mask(self, block, old_bounds, new_bounds):
        sx = new_bounds.width() / max(1.0, old_bounds.width())
        sy = new_bounds.height() / max(1.0, old_bounds.height())
        ox, oy = old_bounds.x(), old_bounds.y()
        nx, ny = new_bounds.x(), new_bounds.y()

        def _map(x, y):
            return nx + (x - ox) * sx, ny + (y - oy) * sy

        for poly in getattr(block, "mask_polygons", []) or []:
            for pt in poly:
                pt[0], pt[1] = _map(float(pt[0]), float(pt[1]))
        new_rects = []
        for mr in getattr(block, "mask_rects", []) or []:
            x1, y1 = _map(mr[0], mr[1])
            x2, y2 = _map(mr[0] + mr[2], mr[1] + mr[3])
            new_rects.append([
                min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1),
            ])
        block.mask_rects = new_rects

    def move_selected_masks_by_key(self, key, modifiers):
        """Move selected mask region(s) by 5px (or 1px with Ctrl) using arrow keys."""
        if not self.mask_edit_mode or self.mask_tool_mode != "move":
            return False
        if key not in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            return False
        targets = [b for b in self.selected_mask_blocks if self._block_has_mask(b)]
        if not targets:
            return False

        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        step = 1 if ctrl else 5

        dx, dy = 0, 0
        if key == Qt.Key.Key_Left:
            dx = -step
        elif key == Qt.Key.Key_Right:
            dx = step
        elif key == Qt.Key.Key_Up:
            dy = -step
        elif key == Qt.Key.Key_Down:
            dy = step

        self.save_undo()
        for block in targets:
            self._translate_block_mask(block, dx, dy)
        self._sync_masks_from(targets)
        if self.mask_bitmap is not None:
            self._build_mask_bitmap()
        self.update_display()
        return True

    def _draw_block_mask(self, painter, block, drawn):
        """Paint one block's mask fill. Masks are layers: a mask painted later hides text painted earlier."""
        fill = normalize_mask_fill_color(getattr(block, "mask_fill_color", "#FFFFFF"))
        key = (mask_geometry_key(block), fill)
        if key in drawn or fill == TRANSPARENT_MASK_COLOR:
            return
        drawn.add(key)
        polygons = [poly for poly in (getattr(block, "mask_polygons", None) or []) if len(poly) >= 3]
        rects = [] if getattr(block, "mask_polygons", None) else list(block.mask_rects or [])
        if not polygons and not rects:
            return
        color = QColor(fill)
        if not color.isValid():
            color = QColor("#FFFFFF")
        color.setAlpha(255)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        for poly in polygons:
            painter.drawPolygon(QPolygonF([QPointF(float(p[0]), float(p[1])) for p in poly]))
        for rect in rects:
            if len(rect) == 4:
                painter.drawRect(QRectF(float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])))
        painter.restore()

    def show_shortcuts(self):
        dialog = ShortcutsDialog(self)
        dialog.exec()

    def _update_controller(self):
        if getattr(self, "_updates", None) is None:
            from .update_ui import UpdateController
            from .updater import editor_target

            self._updates = UpdateController(self, self.settings, editor_target())
        return self._updates

    def check_for_updates(self):
        self._update_controller().check_now()

    def change_language(self):
        from .i18n_ui import choose_language

        choose_language(self, self.settings, "editor")

    def schedule_update_check(self):
        self._update_controller().schedule_auto_check()

    def select_all_textboxes(self):
        if self.mask_edit_mode:
            self.selected_mask_blocks = [b for b in self.ocr_blocks if self._block_has_mask(b)]
            self.update_display()
            return
        for block in self.ocr_blocks:
            block.selected = True
        self.on_canvas_selection_changed(switch_to_edit=True)

    def init_ui(self, last_lang):
        # ── Central Widget ────────────────────────────────────────
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # ── Ribbon ────────────────────────────────────────────────
        self.gemini_models_ready.connect(self._apply_gemini_models)
        self.ribbon = RibbonWidget(self, last_lang)
        main_layout.addWidget(self.ribbon)

        # Alias ribbon controls used elsewhere
        self.lang_combo = self.ribbon.lang_combo
        self.direction_combo = self.ribbon.direction_combo
        self.ocr_method_combo = self.ribbon.ocr_method_combo
        self.detect_method_combo = self.ribbon.detect_method_combo
        self.manual_btn = self.ribbon.manual_btn
        self.mask_btn = self.ribbon.mask_btn
        self.textbox_btn = self.ribbon.textbox_btn
        self.style_combo = self.ribbon.translate_style_combo

        ocr_map = {
            "auto": tr("OCR: Tự động theo ngôn ngữ"),
            "easyocr": "OCR: EasyOCR",
            "mangaocr": "OCR: MangaOCR",
            "paddleocr": "OCR: PaddleOCR",
            "vintern": tr("OCR: Vintern (Tiếng Việt)"),
            "vietocr": tr("OCR: VietOCR (Tiếng Việt)"),
            "vietocr_ft": tr("OCR: VietOCR Fine-tune HL Comic (Tiếng Việt)"),
        }
        detect_map = {
            "hybrid": tr("Detect: Kết hợp (Comic + YOLO)"),
            "yolo": "Detect: YOLO Bubble Seg",
            "comic": "Detect: Comic Text Detector",
            "none": tr("Detect: Không detect (toàn ảnh)"),
        }
        self.ocr_method_combo.setCurrentText(ocr_map.get(self.ocr_method, tr("OCR: Tự động theo ngôn ngữ")))
        self.detect_method_combo.setCurrentText(detect_map.get(self.detect_method, tr("Detect: Kết hợp (Comic + YOLO)")))

        # Sync all display controls after ribbon is created
        self._set_display_language(self.display_lang_index, update_ui=True)

        # Create splitter for thumbnail panel and canvas
        splitter = QSplitter(Qt.Orientation.Horizontal)
        
        # Thumbnail panel (left)
        self.thumbnail_panel = ThumbnailPanel()
        self.thumbnail_panel.setMaximumWidth(180)
        self.thumbnail_panel.image_selected.connect(self.on_image_selected)
        self.thumbnail_panel.remove_requested.connect(self.remove_page_at_index)
        splitter.addWidget(self.thumbnail_panel)
        
        # Canvas area (middle)
        self.scroll = MangaScrollArea()
        self.scroll.page_requested.connect(self._on_scroll_page_requested)
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.canvas_container = QWidget()
        self.container_layout = QVBoxLayout(self.canvas_container)
        self.container_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.canvas = MangaCanvas(self)
        self.container_layout.addWidget(self.canvas)
        self.scroll.setWidget(self.canvas_container)
        self._inline_editor = None
        self._format_toolbar = FormatToolbar()
        self.canvas_container.installEventFilter(self)
        self.scroll.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self.canvas.installEventFilter(self)
        splitter.addWidget(self.scroll)

        # Right panel: Properties + textbox list
        self.block_list_panel = BlockListPanel()
        self.block_list_panel.selection_changed.connect(self.on_block_selection_changed)
        self.block_list_panel.order_changed.connect(self.on_block_order_changed)
        self.block_list_panel.text_changed.connect(self.on_block_text_changed)
        self.side_panel = SidePanel(
            self.ribbon.scope_widget, self.ribbon.property_sections,
            self.block_list_panel, self.settings,
        )
        splitter.addWidget(self.side_panel)
        splitter.setStretchFactor(1, 1)
        splitter.setCollapsible(1, False)
        
        # Set initial splitter sizes
        splitter.setSizes([180, 900, 320])
        main_layout.addWidget(splitter)

        self.statusBar = QStatusBar()
        self.setStatusBar(self.statusBar)
        self.zoom_status_label = QLabel(f"Zoom: {self.zoom_factor * 100:.0f}%")
        self.statusBar.addPermanentWidget(self.zoom_status_label)
        self._build_page_status_widgets()
        self._setup_global_shortcuts()

    def _setup_global_shortcuts(self):
        """Install window-level shortcuts so scroll area cannot swallow key events."""
        self._shortcuts = []

        def _bind(key_seq, callback, context=Qt.ShortcutContext.WindowShortcut):
            sc = QShortcut(QKeySequence(key_seq), self)
            sc.setContext(context)
            sc.activated.connect(callback)
            self._shortcuts.append(sc)

        _bind("Ctrl+Shift+S", self.export_combined_project_action)
        _bind("Ctrl+PageUp", self.shift_all_page_data_backward)
        _bind("Ctrl+PageDown", self.shift_all_page_data_forward)
        _bind("Ctrl+Shift+PageUp", self.shift_page_data_backward)
        _bind("Ctrl+Shift+PageDown", self.shift_page_data_forward)
        _bind("PageUp", self.goto_prev_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("PageDown", self.goto_next_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("Ctrl+G", self.focus_page_spin)
        self._style_hotkeys = StyleHotkeyFilter(self, self.ribbon.apply_style_hotkey)
        QApplication.instance().installEventFilter(self._style_hotkeys)

        _bind("Left", lambda: self._nudge_selected_blocks(-1, 0))
        _bind("Right", lambda: self._nudge_selected_blocks(1, 0))
        _bind("Up", lambda: self._nudge_selected_blocks(0, -1))
        _bind("Down", lambda: self._nudge_selected_blocks(0, 1))

    def _build_page_status_widgets(self):
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setKeyboardTracking(False)  # jump on Enter, not after every typed digit
        self.page_spin.setMinimumWidth(70)
        self.page_spin.setEnabled(False)
        self.page_spin.setToolTip(tr("Đi tới trang (Ctrl+G)"))
        self.page_spin.valueChanged.connect(self._on_page_spin_changed)
        self.page_total_label = QLabel("/ 0")
        self.statusBar.insertPermanentWidget(0, QLabel("Trang:"))
        self.statusBar.insertPermanentWidget(1, self.page_spin)
        self.statusBar.insertPermanentWidget(2, self.page_total_label)

    def _sync_page_spin(self):
        spin = getattr(self, "page_spin", None)
        if spin is None:
            return
        total = len(self.image_paths)
        current = self.current_image_index
        spin.blockSignals(True)
        spin.setEnabled(total > 0)
        spin.setRange(1, max(1, total))
        spin.setValue(current + 1 if 0 <= current < total else 1)
        spin.blockSignals(False)
        self.page_total_label.setText(f"/ {total}")

    def _on_page_spin_changed(self, value):
        self.goto_page(value - 1)
        self.page_spin.clearFocus()  # so PageUp/PageDown and the arrow keys act on the page again

    def goto_page(self, index):
        if not self.image_paths:
            return
        index = max(0, min(len(self.image_paths) - 1, int(index)))
        if index != self.current_image_index:
            self.thumbnail_panel.select_image(index)

    def focus_page_spin(self):
        if self.image_paths:
            self.page_spin.setFocus()
            self.page_spin.selectAll()

    def goto_prev_image(self):
        if not self.image_paths:
            return
        idx = max(0, self.current_image_index - 1)
        if idx != self.current_image_index:
            self.thumbnail_panel.select_image(idx)

    def goto_next_image(self):
        if not self.image_paths:
            return
        idx = min(len(self.image_paths) - 1, self.current_image_index + 1)
        if idx != self.current_image_index:
            self.thumbnail_panel.select_image(idx)

    def _send_shortcut(self, key, modifiers=Qt.KeyboardModifier.NoModifier):
        """Run a keyboard-shortcut handler from a ribbon button."""
        class _Event:
            def key(self):
                return key

            def modifiers(self):
                return modifiers

        self.keyPressEvent(_Event())

    def undo_action(self):
        self._send_shortcut(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)

    def redo_action(self):
        self._send_shortcut(Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)

    def delete_selected_action(self):
        self.delete_selected_textboxes()

    def delete_selected_textboxes(self):
        self.save_undo()
        self.ocr_blocks = [block for block in self.ocr_blocks if not block.selected]
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.update_display()
        self.block_list_panel.update_blocks(self.ocr_blocks)

    def delete_selected_masks(self):
        """Remove the selected masks but keep their text boxes (which then have no mask)."""
        targets = [b for b in self.selected_mask_blocks if self._block_has_mask(b)]
        if not targets:
            self.show_toast(tr("Chưa chọn mask nào. Dùng công cụ Di chuyển/Resize để chọn mask."), "#e67e22")
            return
        self.save_undo()
        shared_ids = {b.mask_id for b in targets if b.mask_id}
        cleared = 0
        for block in self.ocr_blocks:
            if block in targets or (block.mask_id and block.mask_id in shared_ids):
                block.mask_rects = []
                block.mask_polygons = []
                block.mask_id = ""
                cleared += 1
        self.selected_mask_blocks = []
        self._assign_page_ids()
        self._inpaint_cache = None
        if self.mask_edit_mode:
            self._build_mask_bitmap()
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã xóa mask của {0} textbox (textbox được giữ lại)").format(cleared), "#2ecc71")

    # ── Image editing: rotate / flip / clean (inpaint) ───────────────
    def _lama_model_path(self):
        return os.path.join(self.runtime_layout["models_dir"], "lama", image_edit.LAMA_FILENAME)

    def _page_is_editable(self):
        if not self.pixmap or self.pixmap.isNull() or not self.image_path or self._is_blank_project_page(self.image_path):
            self.show_toast(tr("Hãy mở một trang ảnh trước."), "#e67e22")
            return False
        return True

    def start_clean_session(self):
        """Switch the mask tools to drawing the area that will be inpainted out of the page image."""
        if not self._page_is_editable():
            return False
        if self.mask_edit_mode:
            self.toggle_mask_edit_mode(False)
        self._mask_target = "clean"
        if self.mask_tool_mode in ("move", "resize"):
            self.set_mask_tool_mode("brush")
        self.toggle_mask_edit_mode(True)
        return True

    def apply_clean_session(self):
        if self.mask_edit_mode and self._mask_target == "clean":
            self.toggle_mask_edit_mode(False)
        else:
            self.show_toast(tr("Bấm Vẽ vùng và tô lên chỗ cần xoá trước."), "#e67e22")

    def cancel_clean_session(self):
        if self.mask_edit_mode and self._mask_target == "clean":
            self._discard_mask_edit_session()
            self.update_display()
            self.show_toast(tr("Đã hủy vùng cần xoá"), "#7f8c8d")

    def download_lama_model(self):
        destination = self._lama_model_path()
        if os.path.isfile(destination) and os.path.getsize(destination) > 0:
            self.show_toast(tr("Đã có model LaMa."), "#2ecc71")
            return True
        self._show_progress_popup(tr("Tải model LaMa"), tr("Đang tải lama.onnx từ Hugging Face..."))
        try:
            self._run_background_call(lambda: image_edit.download_lama(destination))
        except Exception as exc:
            QMessageBox.critical(self, tr("Tải model LaMa"), str(exc))
            return False
        finally:
            self._close_progress_popup()
        self._lama = None
        self.show_toast(tr("Đã tải model LaMa."), "#2ecc71")
        return True

    def _get_lama_engine(self):
        if self.clean_engine != "lama":
            return None
        path = self._lama_model_path()
        if self._lama is None or self._lama.model_path != path:
            self._lama = image_edit.LamaInpainter(path)
        if self._lama.available():
            return self._lama
        reply = QMessageBox.question(
            self, "Model LaMa",
            tr("Chưa có model LaMa (lama.onnx). Tải về từ Hugging Face để xoá chất lượng cao?\n\nChọn No để dùng OpenCV (nhanh nhưng kém hơn)."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes and self.download_lama_model() and self._lama.available():
            return self._lama
        return None

    def _image_snapshot(self):
        layer = get_clean_layer(self.image_path)
        return {
            "image": self.pixmap.toImage().copy(),
            "edited": get_edited_page(self.image_path) is not None,
            "clean": layer.copy() if layer is not None else None,
            "blocks": [copy.deepcopy(block.to_dict()) for block in self.ocr_blocks],
        }

    def _push_image_history(self):
        stack = self._image_history.setdefault(self.image_path, [])
        stack.append(self._image_snapshot())
        del stack[:-6]

    def _set_page_image(self, image, recenter=False):
        """Make `image` (QImage) the page's pixels everywhere: canvas, thumbnails, OCR and export."""
        set_edited_page(self.image_path, image)
        self.pixmap = QPixmap.fromImage(image)
        if self.image_path in self.image_paths:
            self.thumbnail_panel.replace_pixmap(self.image_paths.index(self.image_path), self.pixmap)
        if recenter:
            self._center_image_on_next_display = True
            self._base_center_pad_x = 0.0
            self._base_center_pad_y = 0.0
        self._inpaint_cache = None
        self.update_display()

    def _drop_block_history_for_page(self, path):
        """Text-box snapshots of this page no longer fit the image after it was rotated or flipped."""
        def keep(entry):
            if "pages" in entry:
                return path not in entry["pages"]
            return entry.get("image_path") != path

        self.undo_stack[:] = [entry for entry in self.undo_stack if keep(entry)]
        self.redo_stack[:] = [entry for entry in self.redo_stack if keep(entry)]

    def transform_page_image(self, op):
        """Rotate 90 degrees or flip the current page; its text boxes and masks follow."""
        if not self._page_is_editable():
            return
        if self.mask_edit_mode:
            self.toggle_mask_edit_mode(False)
        self._push_image_history()
        width, height = self.pixmap.width(), self.pixmap.height()
        result = image_edit.apply_op(qimage_to_bgr(self.pixmap.toImage()), op)
        layer = get_clean_layer(self.image_path)
        if layer is not None:
            set_clean_layer(self.image_path, bgra_to_qimage(image_edit.apply_op(qimage_to_bgra(layer), op)))
            self._clean_unsaved.add(self.image_path)
        image_edit.transform_blocks(self.ocr_blocks, op, width, height)
        self._drop_block_history_for_page(self.image_path)
        self.image_ocr_data[self.image_path] = self.ocr_blocks
        self._set_page_image(bgr_to_qimage(result), recenter=True)
        self.block_list_panel.update_blocks(self.ocr_blocks)
        labels = {"rot_cw": tr("Đã xoay phải 90°"), "rot_ccw": tr("Đã xoay trái 90°"), "flip_h": tr("Đã lật ngang"), "flip_v": tr("Đã lật dọc")}
        self.show_toast(tr("{0} (chưa lưu file ảnh - dùng Lưu ảnh)").format(labels[op]), "#3498db")

    def undo_image_edit(self):
        stack = self._image_history.get(self.image_path)
        if not stack:
            self.show_toast(tr("Trang này chưa có thay đổi ảnh để hoàn tác."), "#e67e22")
            return
        if self.mask_edit_mode:
            self._discard_mask_edit_session()
        snapshot = stack.pop()
        self.ocr_blocks = [TextBlock.from_dict(item) for item in snapshot["blocks"]]
        self.image_ocr_data[self.image_path] = self.ocr_blocks
        self._drop_block_history_for_page(self.image_path)
        set_clean_layer(self.image_path, snapshot.get("clean"))
        self._clean_unsaved.add(self.image_path)
        if snapshot["edited"]:
            self._set_page_image(snapshot["image"], recenter=True)
        else:
            clear_edited_page(self.image_path)
            self._set_page_image_from_file()
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.show_toast(tr("Đã hoàn tác thay đổi ảnh"), "#3498db")

    def _set_page_image_from_file(self):
        self.pixmap = load_pixmap(self.image_path)
        if self.image_path in self.image_paths:
            self.thumbnail_panel.replace_pixmap(self.image_paths.index(self.image_path), self.pixmap)
        self._center_image_on_next_display = True
        self._base_center_pad_x = 0.0
        self._base_center_pad_y = 0.0
        self.update_display()

    def _refresh_page_pixmap(self):
        """Reload the current page so its inpaint layer shows (canvas and thumbnail)."""
        self.pixmap = load_pixmap(self.image_path)
        if self.image_path in self.image_paths:
            self.thumbnail_panel.replace_pixmap(self.image_paths.index(self.image_path), self.pixmap)
        self._inpaint_cache = None
        self.update_display()

    def _apply_clean_mask(self, mask):
        if mask is None or not mask.any():
            self.show_toast(tr("Chưa vẽ vùng cần xoá."), "#e67e22")
            return
        if not self._page_is_editable():
            return
        engine = self._get_lama_engine()
        image = qimage_to_bgr(self.pixmap.toImage())
        self._show_progress_popup(tr("Xoá vùng"), tr("Đang inpaint bằng ") + ("LaMa..." if engine else "OpenCV..."))
        try:
            result = self._run_background_call(lambda: image_edit.inpaint(image, mask.copy(), lama=engine))
        except Exception as exc:
            QMessageBox.critical(self, "Inpaint", str(exc))
            return
        finally:
            self._close_progress_popup()
        self._push_image_history()
        existing = get_clean_layer(self.image_path)
        if existing is not None and existing.size() != self.pixmap.size():
            # A layer made on a different-sized image: bring it to this page's size, as boxes and masks are scaled.
            existing = existing.scaled(
                self.pixmap.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
        layer = image_edit.build_clean_layer(
            qimage_to_bgra(existing) if existing is not None else None, result, mask,
        )
        set_clean_layer(self.image_path, bgra_to_qimage(layer))
        self._clean_unsaved.add(self.image_path)
        self._refresh_page_pixmap()
        self.show_toast(
            tr("Đã xoá vùng bằng ") + ("LaMa" if engine else "OpenCV")
            + tr(" vào lớp inpaint (Ctrl+S để lưu vào file .mgt)"),
            "#2ecc71",
        )

    def clean_detect_text(self):
        """Add the text regions found by the Comic Text Detector to the area that will be erased."""
        if not (self.mask_edit_mode and self._mask_target == "clean") and not self.start_clean_session():
            return
        image = qimage_to_bgr(self.pixmap.toImage())
        self._show_progress_popup(tr("Tìm chữ"), tr("Đang tìm chữ/SFX..."))
        try:
            lines = self._run_background_call(lambda: self.ocr_manager._comic_lines(image))
        except Exception as exc:
            QMessageBox.critical(self, tr("Tìm chữ"), str(exc))
            return
        finally:
            self._close_progress_popup()
        if not lines:
            self.show_toast(tr("Không tìm thấy chữ trên trang này."), "#e67e22")
            return
        self.save_mask_undo()
        for quad in lines:
            points = np.round(np.asarray(quad, dtype=np.float64)).astype(np.int32).reshape(-1, 1, 2)
            cv2.fillPoly(self.mask_bitmap, [points], 255)
        self.update_display()
        self.show_toast(tr("Đã thêm {0} vùng chữ. Tẩy bớt nếu cần rồi bấm Xoá.").format(len(lines)), "#e74c3c")

    def _write_edited_image(self, path, image):
        folder = os.path.join(os.path.dirname(path), "_original")
        backup = os.path.join(folder, os.path.basename(path))
        if os.path.isfile(path) and not os.path.exists(backup):
            os.makedirs(folder, exist_ok=True)
            shutil.copy2(path, backup)
        quality = 95 if os.path.splitext(path)[1].lower() in (".jpg", ".jpeg") else -1
        if not image.save(path, None, quality):
            raise OSError(tr("Không ghi được file: {0}").format(path))

    def save_edited_images(self, all_pages=False):
        pages = edited_pages()
        targets = [path for path in pages if (all_pages or path == self.image_path)]
        if not targets:
            self.show_toast(tr("Chưa có ảnh nào được chỉnh sửa."), "#e67e22")
            return
        saved, failed = 0, []
        for path in targets:
            if path in self._archive_page_sources or path in self._pdf_page_data:
                failed.append((path, tr("Trang lấy từ file nén/PDF: hãy dùng Xuất ảnh")))
                continue
            try:
                self._write_edited_image(path, pages[path])
                clear_edited_page(path)
                self._image_history.pop(path, None)
                saved += 1
            except Exception as exc:
                failed.append((path, str(exc)))
        if self.image_path in targets and self.image_path not in dict(failed):
            self.pixmap = load_pixmap(self.image_path)
            self.update_display()
        if failed:
            QMessageBox.warning(
                self, tr("Lưu ảnh"), tr("Không lưu được:\n") + "\n".join(f"{os.path.basename(p)}: {why}" for p, why in failed),
            )
        if saved:
            self.show_toast(tr("Đã lưu {0} ảnh (bản gốc nằm trong thư mục _original)").format(saved), "#2ecc71")

    def closeEvent(self, event):
        pending = edited_pages()
        unsaved_layers = [path for path in self._clean_unsaved if get_clean_layer(path) is not None]
        if pending or unsaved_layers:
            lines = []
            if pending:
                lines.append(tr("{0} ảnh đã chỉnh sửa (xoay/lật) chưa lưu ra file").format(len(pending)))
            if unsaved_layers:
                lines.append(tr("{0} trang có lớp inpaint chưa lưu (Ctrl+S để lưu vào file .mgt)").format(len(unsaved_layers)))
            reply = QMessageBox.question(
                self, tr("Thay đổi chưa lưu"),
                tr("Còn ") + " và ".join(lines) + tr(". Thoát và bỏ các thay đổi này?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.api_keys.flush()
        super().closeEvent(event)

    def _finish_arrange(self, message):
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(message, "#3498db")

    def reorder_selected_blocks(self, mode):
        """Change the layer order of the selected textboxes and their masks (list order, bottom first)."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if not selected:
            self.show_toast(tr("Hãy chọn ít nhất một textbox trước."), "#e67e22")
            return
        blocks = self.ocr_blocks
        if mode in ("forward", "backward"):
            moved = list(blocks)
            MangaEditorPro._step_layers(moved, mode == "forward")
            if moved == blocks:
                self.show_toast(tr("Không có layer nào chồng lên để đổi thứ tự."), "#e67e22")
                return
            self.save_undo()
            blocks[:] = moved
        else:
            self.save_undo()
            if mode == "front":
                blocks[:] = [b for b in blocks if not b.selected] + selected
            elif mode == "back":
                blocks[:] = selected + [b for b in blocks if not b.selected]
            else:
                return
        labels = {"front": tr("lên trên cùng"), "back": tr("xuống dưới cùng"), "forward": tr("lên một lớp"), "backward": tr("xuống một lớp")}
        self._finish_arrange(tr("Đã đẩy textbox {0}").format(labels[mode]))

    @staticmethod
    def _step_layers(blocks, up):
        """Move each selected layer past the nearest unselected layer it overlaps; layers in between do not matter visually."""
        order = range(len(blocks) - 1, -1, -1) if up else range(len(blocks))
        for i in order:
            block = blocks[i]
            if not block.selected:
                continue
            area = block_visual_bounds(block)
            others = range(i + 1, len(blocks)) if up else range(i - 1, -1, -1)
            target = next(
                (j for j in others if not blocks[j].selected and area.intersects(block_visual_bounds(blocks[j]))), None,
            )
            if target is not None:
                blocks.pop(i)
                blocks.insert(target, block)

    def align_selected_blocks(self, mode):
        """Align selected textboxes to each other, or to the page when only one is selected."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if not selected:
            self.show_toast(tr("Hãy chọn ít nhất một textbox trước."), "#e67e22")
            return
        if len(selected) >= 2:
            left = min(b.rect.x() for b in selected)
            right = max(b.rect.x() + b.rect.width() for b in selected)
            top = min(b.rect.y() for b in selected)
            bottom = max(b.rect.y() + b.rect.height() for b in selected)
        elif self.pixmap is not None:
            left, top, right, bottom = 0.0, 0.0, float(self.pixmap.width()), float(self.pixmap.height())
        else:
            return
        self.save_undo()
        for block in selected:
            rect = block.rect
            if mode == "left":
                rect.moveLeft(left)
            elif mode == "hcenter":
                rect.moveLeft((left + right - rect.width()) / 2.0)
            elif mode == "right":
                rect.moveLeft(right - rect.width())
            elif mode == "top":
                rect.moveTop(top)
            elif mode == "vcenter":
                rect.moveTop((top + bottom - rect.height()) / 2.0)
            elif mode == "bottom":
                rect.moveTop(bottom - rect.height())
        target = "trang" if len(selected) == 1 else tr("các textbox đã chọn")
        self._finish_arrange(tr("Đã căn textbox theo {0}").format(target))

    def distribute_selected_blocks(self, axis):
        """Space three or more selected textboxes evenly along one axis."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if len(selected) < 3:
            self.show_toast(tr("Cần chọn ít nhất 3 textbox để phân bố đều."), "#e67e22")
            return
        horizontal = axis == "h"
        selected.sort(key=lambda b: b.rect.x() if horizontal else b.rect.y())
        sizes = [b.rect.width() if horizontal else b.rect.height() for b in selected]
        start = selected[0].rect.x() if horizontal else selected[0].rect.y()
        end = (
            selected[-1].rect.x() + sizes[-1] if horizontal else selected[-1].rect.y() + sizes[-1]
        )
        gap = (end - start - sum(sizes)) / (len(selected) - 1)
        self.save_undo()
        cursor = start
        for block, size in zip(selected, sizes):
            if horizontal:
                block.rect.moveLeft(cursor)
            else:
                block.rect.moveTop(cursor)
            cursor += size + gap
        self._finish_arrange(tr("Đã phân bố đều các textbox"))

    def zoom_by(self, factor):
        self.zoom_factor = max(0.2, min(4.0, self.zoom_factor * float(factor)))
        self.update_display()

    def zoom_reset(self):
        self.zoom_factor = 1.0
        self.update_display()

    def mirror_textboxes_current_page(self):
        """Mirror textbox geometry across the vertical center axis of current image."""
        if self.pixmap is None:
            return
        if not self.ocr_blocks:
            return

        self.save_undo()
        img_w = float(self.pixmap.width())

        for block in self.ocr_blocks:
            rect = block.rect
            new_x = img_w - float(rect.x()) - float(rect.width())
            rect.moveLeft(new_x)

            mirrored_masks = []
            for mr in getattr(block, "mask_rects", []) or []:
                try:
                    mx, my, mw, mh = float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])
                except Exception:
                    continue
                mirrored_masks.append([img_w - mx - mw, my, mw, mh])
            block.mask_rects = mirrored_masks

            mirrored_polygons = []
            for poly in getattr(block, "mask_polygons", []) or []:
                if not isinstance(poly, list):
                    continue
                mirrored_poly = []
                for point in reversed(poly):
                    if isinstance(point, (list, tuple)) and len(point) == 2:
                        mirrored_poly.append([img_w - float(point[0]), float(point[1])])
                if len(mirrored_poly) >= 3:
                    mirrored_polygons.append(mirrored_poly)
            block.mask_polygons = mirrored_polygons

            corners = getattr(block, "perspective_corners", None)
            if isinstance(corners, list) and len(corners) == 4:
                try:
                    mirrored = [[1.0 - float(c[0]), float(c[1])] for c in corners]
                    block.perspective_corners = [
                        mirrored[1],
                        mirrored[0],
                        mirrored[3],
                        mirrored[2],
                    ]
                except Exception:
                    pass

            block.angle = -float(getattr(block, "angle", 0.0))

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã đối xứng text box theo trục giữa ảnh"), "#3498db")

    def _create_combo(self, items, current_text):
        from PyQt6.QtWidgets import QComboBox
        combo = QComboBox()
        combo.addItems(items)
        combo.setCurrentText(current_text)
        return combo

    def save_undo(self):
        snapshot = {
            'image_path': self.image_path,
            'blocks': [copy.deepcopy(block.to_dict()) for block in self.ocr_blocks],
        }
        self.undo_stack.append(snapshot)
        if len(self.undo_stack) > 50:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def save_undo_pages(self, page_paths):
        """Save one atomic undo snapshot covering several project pages."""
        pages = {}
        for path in dict.fromkeys(page_paths):
            blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
            pages[path] = [copy.deepcopy(block.to_dict()) for block in blocks]
        if not pages:
            return
        self.undo_stack.append({"image_path": self.image_path, "pages": pages})
        if len(self.undo_stack) > 50:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _encode_mask_snapshot(self):
        ok, encoded = cv2.imencode(".png", self.mask_bitmap)
        return {"image_path": self.image_path, "mask_bitmap": encoded} if ok else None

    def save_mask_undo(self):
        """Snapshot the in-progress mask bitmap before a brush/rect edit."""
        if self.mask_bitmap is None:
            return
        snapshot = self._encode_mask_snapshot()
        if snapshot is None:
            return
        self._mask_session_dirty = True
        self.undo_stack.append(snapshot)
        if len(self.undo_stack) > 50:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def _purge_mask_history(self):
        """Bitmap snapshots only make sense inside the mask edit session that made them."""
        self.undo_stack[:] = [item for item in self.undo_stack if "mask_bitmap" not in item]
        self.redo_stack[:] = [item for item in self.redo_stack if "mask_bitmap" not in item]
        self._mask_session_dirty = False

    def _restore_history(self, source, target):
        """Pop one snapshot from `source`, pushing the state it replaces onto `target`."""
        snapshot = source.pop()
        if "mask_bitmap" in snapshot:
            if self.mask_bitmap is None or snapshot.get("image_path") != self.image_path:
                return
            current = self._encode_mask_snapshot()
            if current is not None:
                target.append(current)
            self.mask_bitmap = cv2.imdecode(snapshot["mask_bitmap"], cv2.IMREAD_GRAYSCALE)
            self._mask_session_dirty = True
            self.update_display()
            return
        if "pages" in snapshot:
            current_pages = {}
            for path in snapshot["pages"]:
                blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
                current_pages[path] = [copy.deepcopy(block.to_dict()) for block in blocks]
            target.append({"image_path": snapshot.get("image_path"), "pages": current_pages})
            for path, serialized in snapshot["pages"].items():
                self.image_ocr_data[path] = [TextBlock.from_dict(item) for item in serialized]
            if self.image_path in snapshot["pages"]:
                previous = self.ocr_blocks
                self.ocr_blocks = self.image_ocr_data.get(self.image_path, [])
                self._remap_mask_selection(previous, self.ocr_blocks)
                self._sync_mask_bitmap_with_blocks()
                self.update_display()
                self.block_list_panel.update_blocks(self.ocr_blocks)
            return
        target_path = snapshot["image_path"]
        target_blocks = self.ocr_blocks if target_path == self.image_path else self.image_ocr_data.get(target_path, self.ocr_blocks)
        target.append({
            "image_path": target_path,
            "blocks": [copy.deepcopy(block.to_dict()) for block in target_blocks],
        })
        restored = [TextBlock.from_dict(item) for item in snapshot["blocks"]]
        self.image_ocr_data[target_path] = restored
        if target_path == self.image_path:
            previous = self.ocr_blocks
            self.ocr_blocks = restored
            self._remap_mask_selection(previous, restored)
            self._sync_mask_bitmap_with_blocks()
            self.update_display()
            self.block_list_panel.update_blocks(self.ocr_blocks)
        else:
            # Switch to the page where the action happened
            idx = self.image_paths.index(target_path) if target_path in self.image_paths else -1
            if idx >= 0:
                self.thumbnail_panel.select_image(idx)

    def _remap_mask_selection(self, old_blocks, new_blocks):
        """Undo/redo replaces the block objects; keep the selected masks on their restored counterparts."""
        selected = []
        for block in self.selected_mask_blocks:
            index = next((i for i, other in enumerate(old_blocks) if other is block), -1)
            if 0 <= index < len(new_blocks):
                selected.append(new_blocks[index])
        self.selected_mask_blocks = selected

    def _sync_mask_bitmap_with_blocks(self):
        if self.mask_edit_mode and self.mask_bitmap is not None:
            self._build_mask_bitmap()

    def _assign_page_ids(self, path=None, blocks=None):
        """Give the page's masks and text boxes their PageNo_maskNo[_TextBoxNo] ids."""
        path = path or self.image_path
        if blocks is None:
            blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
        page_no = self.image_paths.index(path) + 1 if path in self.image_paths else 1
        assign_mask_ids(blocks, page_no)

    def _assign_all_page_ids(self):
        for path in self.image_paths:
            self._assign_page_ids(path)
        if self.image_path and self.image_path not in self.image_paths:
            self._assign_page_ids(self.image_path)

    def _sync_masks_from(self, edited_blocks):
        """Propagate a mask edit to the other text boxes that share the same mask."""
        if not edited_blocks:
            return
        sync_shared_masks(self.ocr_blocks, edited_blocks)

    def _project_text_pages(self):
        paths = list(dict.fromkeys([*self.image_paths, self.image_path]))
        pages = []
        for path in paths:
            if not path:
                continue
            blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
            if blocks:
                pages.append((path, blocks))
        return pages

    def clear_all_text_slot(self, slot):
        pages = self._project_text_pages()
        if not pages:
            self.show_toast(tr("Không có text block nào để xóa"), "#e67e22")
            return

        label = TEXT_SLOT_LABELS[int(slot)]
        block_count = sum(len(blocks) for _, blocks in pages)
        reply = QMessageBox.question(
            self,
            tr("Xóa toàn bộ nội dung"),
            tr("Xóa {0} của {1} textbox trên {2} trang?\n\nBạn có thể hoàn tác bằng Ctrl+Z.").format(label, block_count, len(pages)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.save_undo_pages([path for path, _ in pages])
        for _, blocks in pages:
            for block in blocks:
                clear_block_slot(block, slot)
        self._refresh_after_text_slot_operation()
        self.show_toast(tr("Đã xóa toàn bộ {0}").format(label), "#2ecc71")

    def move_all_text_slot(self, source_slot, target_slot):
        source_slot = int(source_slot)
        target_slot = int(target_slot)
        if source_slot == target_slot:
            return
        pages = self._project_text_pages()
        if not pages:
            self.show_toast(tr("Không có text block nào để di chuyển"), "#e67e22")
            return

        source_label = TEXT_SLOT_LABELS[source_slot]
        target_label = TEXT_SLOT_LABELS[target_slot]
        block_count = sum(len(blocks) for _, blocks in pages)
        reply = QMessageBox.question(
            self,
            tr("Di chuyển toàn bộ nội dung"),
            tr("Di chuyển {0} sang {1} cho {2} textbox trên {3} trang?\n\nNội dung hiện có trong {4} sẽ bị ghi đè và {5} sẽ được xóa. Bạn có thể hoàn tác bằng Ctrl+Z.").format(source_label, target_label, block_count, len(pages), target_label, source_label),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.save_undo_pages([path for path, _ in pages])
        for _, blocks in pages:
            for block in blocks:
                move_block_slot(block, source_slot, target_slot)
        self._refresh_after_text_slot_operation()
        self._set_display_language(target_slot)
        self.show_toast(tr("Đã chuyển {0} sang {1}").format(source_label, target_label), "#2ecc71")

    def change_text_case(self, mode, scope):
        """Change case in the currently displayed text slot for one or more pages."""
        mode = str(mode).casefold()
        scope = str(scope).casefold()
        case_labels = {"upper": "UPPER CASE", "lower": "lower case", "proper": "Proper Case"}
        scope_labels = {"selected": tr("textbox đang chọn"), "page": tr("trang hiện tại"), "all": tr("toàn project")}
        if mode not in case_labels or scope not in scope_labels:
            return

        slot = int(self.display_lang_index)
        if scope == "selected":
            selected = [block for block in self.ocr_blocks if block.selected]
            if not selected:
                self.show_toast(tr("Hãy chọn ít nhất một textbox trước."), "#e67e22")
                return
            pages = [(self.image_path, self.ocr_blocks, selected)]
        elif scope == "page":
            if not self.image_path:
                self.show_toast(tr("Chưa có trang hiện tại."), "#e67e22")
                return
            pages = [(self.image_path, self.ocr_blocks, self.ocr_blocks)]
        else:
            pages = [
                (path, blocks, blocks)
                for path, blocks in self._project_text_pages()
            ]
            if not pages:
                self.show_toast(tr("Không có textbox trong project."), "#e67e22")
                return

        planned = []
        changed_pages = []
        for path, blocks, targets in pages:
            page_changes = []
            for block in targets:
                old_text = get_block_slot_text(block, slot) or ""
                new_text = transform_text_case(old_text, mode)
                if new_text != old_text:
                    page_changes.append((block, new_text))
            if page_changes:
                planned.append((path, blocks, page_changes))
                changed_pages.append(path)

        changed_count = sum(len(changes) for _, _, changes in planned)
        if not changed_count:
            self.show_toast(tr("Không có nội dung nào cần đổi kiểu chữ."), "#e67e22")
            return

        if scope == "all":
            reply = QMessageBox.question(
                self,
                tr("Đổi kiểu chữ toàn project"),
                tr("Áp dụng {0} cho {1} của {2} textbox trên {3} trang?\n\nCó thể hoàn tác bằng Ctrl+Z.").format(case_labels[mode], TEXT_SLOT_LABELS[slot], changed_count, len(changed_pages)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            self.save_undo_pages(changed_pages)
        else:
            self.save_undo()

        for path, blocks, changes in planned:
            for block, new_text in changes:
                set_block_slot_text(block, slot, new_text)
            if path:
                self.image_ocr_data[path] = blocks

        if self.image_path:
            self.ocr_blocks = self.image_ocr_data.get(self.image_path, self.ocr_blocks)
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(
            tr("Đã đổi {0} sang {1} cho {2} textbox ({3}).").format(TEXT_SLOT_LABELS[slot], case_labels[mode], changed_count, scope_labels[scope]),
            "#2ecc71",
        )

    def _auto_style_pages(self, scope):
        """[(path, blocks)] an auto style covers: this page, or every page of the project."""
        if scope == SCOPE_ALL:
            return self._project_text_pages()
        return [(self.image_path, self.ocr_blocks)] if self.image_path else []

    def show_auto_style_dialog(self):
        """Choose which saved style goes to which bubble type (Narrate / Conversation / Scream), then apply it."""
        styles = style_presets.load_styles(self.settings)
        if not styles:
            self.show_toast(tr("Chưa có style nào, hãy tạo style trước (Tạo style…)."), "#e67e22")
            return
        if not self._auto_style_pages(SCOPE_ALL):
            self.show_toast(tr("Chưa có textbox nào để áp style."), "#e67e22")
            return
        remembered = {}

        def counts(scope):
            if scope not in remembered:
                result = {kind: 0 for kind in auto_style.BUBBLE_TYPES}
                result[None] = 0
                for _path, blocks in self._auto_style_pages(scope):
                    for kind, group in auto_style.classify_blocks(blocks).items():
                        result[kind] += len(group)
                remembered[scope] = result
            return remembered[scope]

        mapping, scope = load_choice(self.settings)
        for kind in auto_style.BUBBLE_TYPES:
            if mapping.get(kind) not in styles:  # a style that was deleted, or never chosen: try one named after the type
                mapping[kind] = next((name for name in styles if name.casefold() == kind), "")
        dialog = AutoStyleDialog(styles, mapping, scope, counts, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        save_choice(self.settings, dialog.mapping(), dialog.scope())
        self.apply_auto_style(dialog.mapping(), dialog.scope())

    def apply_auto_style(self, mapping, scope):
        """Style every box by its bubble type with the styles in `mapping`; one undo step covers the whole run."""
        styles = style_presets.load_styles(self.settings)
        pages = self._auto_style_pages(scope)
        affected = []
        for path, blocks in pages:
            groups = auto_style.classify_blocks(blocks)
            if any(groups[kind] and mapping.get(kind) in styles for kind in auto_style.BUBBLE_TYPES):
                affected.append(path)
        if not affected:
            self.show_toast(tr("Không có textbox nào khớp loại bóng thoại đã chọn."), "#e67e22")
            return 0

        if scope == SCOPE_ALL:
            self.save_undo_pages(affected)
        else:
            self.save_undo()
        totals = {kind: 0 for kind in auto_style.BUBBLE_TYPES}
        for path, blocks in pages:
            if path not in affected:
                continue
            for kind, count in auto_style.apply_auto_style(blocks, mapping, styles, int(self.display_lang_index)).items():
                totals[kind] += count
            if path:
                self.image_ocr_data[path] = blocks

        if self.image_path:
            self.ocr_blocks = self.image_ocr_data.get(self.image_path, self.ocr_blocks)
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        ribbon = getattr(self, "ribbon", None)
        if ribbon is not None:
            ribbon.update_from_selection()
        summary = ", ".join(
            f"{auto_style.BUBBLE_LABELS[kind]} {count}" for kind, count in totals.items() if count
        )
        scope_label = tr("toàn bộ trang") if scope == SCOPE_ALL else tr("trang hiện tại")
        self.show_toast(f"Auto style ({scope_label}): {summary}", "#2ecc71")
        return sum(totals.values())

    def _refresh_after_text_slot_operation(self):
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()

    def open_image(self):
        """Open raster pages, PDFs, or comic archives as a page sequence."""
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("Chọn Manga / PDF / Comic Archive"),
            "",
            "Supported manga (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff *.pdf *.zip *.cbz *.rar *.cbr);;"
            "Images (*.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff);;"
            "PDF (*.pdf);;Archives (*.zip *.cbz *.rar *.cbr)",
        )
        if not paths:
            return
        self._open_media_paths(paths)

    def populate_recent_menu(self, menu):
        """Fill `menu` with the 10 most recently opened sources that still exist."""
        menu.clear()
        entries = self.recent_sources.items()
        if not entries:
            menu.addAction(tr("(Chưa có mục nào)")).setEnabled(False)
            return
        for entry in entries:
            menu.addAction(entry["label"], lambda _checked=False, paths=entry["paths"]: self._open_media_paths(paths))

    def _open_media_paths(self, paths):
        """Open raster pages, PDFs, or comic archives as a page sequence."""
        if not paths:
            return
        with self._busy(tr("Đang mở"), tr("Đang đọc file...")):
            self._open_media_paths_impl(paths)

    def _open_media_paths_impl(self, paths):
        new_tempdir = tempfile.TemporaryDirectory(prefix="manga-editor-media-")
        archive_sources = {}
        pdf_page_data = {}
        try:
            expanded_paths = expand_media_paths(
                paths, new_tempdir.name, archive_sources, pdf_page_data,
            )
            if not expanded_paths:
                raise ValueError(tr("Không tìm thấy trang ảnh nào trong lựa chọn."))
        except Exception as exc:
            new_tempdir.cleanup()
            QMessageBox.critical(self, tr("Không thể mở Manga"), str(exc))
            return

        old_tempdir = self._media_tempdir
        self._opened_media_source_paths = list(paths)
        self.project_path = default_project_path(paths)
        self._archive_page_sources = archive_sources
        self._pdf_page_data = pdf_page_data
        self._pdf_project_sources = {}
        needs_temp_storage = any(
            os.path.splitext(path)[1].lower() in {".pdf", ".zip", ".cbz", ".rar", ".cbr"}
            for path in paths
        )
        self._media_tempdir = new_tempdir if needs_temp_storage else None
        if old_tempdir is not None:
            old_tempdir.cleanup()
        if not needs_temp_storage:
            new_tempdir.cleanup()
        
        # Clear existing data
        self.thumbnail_panel.clear_images()
        self.image_paths = expanded_paths
        self._load_clean_folder(expanded_paths)
        self._blank_page_counter = 0
        self.image_ocr_data = {}
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []

        pdf_pages_by_source = {}
        for page_path, page_data in pdf_page_data.items():
            pdf_pages_by_source.setdefault(page_data["pdf_path"], []).append(page_path)
        for pdf_path, pdf_pages in pdf_pages_by_source.items():
            pdf_pages.sort(key=lambda page: pdf_page_data[page]["page_index"])
            sidecar_path = os.path.splitext(pdf_path)[0] + ".json"
            if not os.path.isfile(sidecar_path) or not is_combined_project(sidecar_path):
                continue
            try:
                combined = load_combined_project(sidecar_path, pdf_pages)
                if len(combined) != len(pdf_pages):
                    raise ValueError(
                        tr("Project PDF có {0} trang khớp trên {1} trang.").format(len(combined), len(pdf_pages))
                    )
                self.image_ocr_data.update(combined)
                self._pdf_project_sources[pdf_path] = sidecar_path
            except Exception as exc:
                QMessageBox.warning(
                    self,
                    tr("Project PDF không khớp"),
                    tr("Không thể nạp {0}: {1}\nSẽ dùng text layer hiện có trong PDF.").format(os.path.basename(sidecar_path), exc),
                )
        
        # Load all images into thumbnail panel
        total_pages = len(self.image_paths)
        for page_index, path in enumerate(self.image_paths):
            self._busy_progress(page_index, total_pages, tr("Đang nạp trang {0}/{1}...").format(page_index + 1, total_pages))
            pixmap = load_pixmap(path)
            if not pixmap.isNull():
                self.thumbnail_panel.add_image(path, pixmap)

                pdf_data = pdf_page_data.get(path)
                if pdf_data:
                    if path not in self.image_ocr_data:
                        self.image_ocr_data[path] = self._blocks_from_pdf_page(pdf_data)
                else:
                    json_path = os.path.splitext(path)[0] + ".json"
                    if os.path.exists(json_path):
                        try:
                            self.image_ocr_data[path] = load_json_if_exists(
                                json_path,
                                target_size=(pixmap.width(), pixmap.height()),
                            )
                        except Exception:
                            self.image_ocr_data[path] = []
                    else:
                        self.image_ocr_data[path] = []

        if not self.image_paths:
            QMessageBox.warning(self, tr("Không thể mở Manga"), tr("Không có trang ảnh hợp lệ trong các file đã chọn."))
            return
        self.recent_sources.add(paths)
        start_index = MangaEditorPro._begin_resume(self, paths)
        # Auto-load the project (.mgt, or the legacy combined JSON of a folder) that belongs to the source.
        if self.image_paths:
            self._update_progress_popup(label=tr("Đang nạp project..."), maximum=0)
            self._auto_load_project()
        self._update_window_title()
        
        # Select the page left open last time (the first one for a new source)
        if self.image_paths:
            self._update_progress_popup(label=tr("Đang hiển thị trang..."))
            self._load_context_memory()
            self.thumbnail_panel.select_image(start_index)
            if start_index:
                self.show_toast(tr("Đã mở lại trang {0}/{1} đang xem dở").format(start_index + 1, len(self.image_paths)), "#3498db")

    def _blocks_from_pdf_page(self, page_data):
        return pdf_page_to_text_blocks(page_data)
    
    def on_image_selected(self, index):
        """Handle image selection from thumbnail panel"""
        if 0 <= index < len(self.image_paths):
            if hasattr(self, "scroll"):
                self.scroll.reset_page_scroll()
            next_path = self.image_paths[index]
            if self.mask_edit_mode and next_path != self.image_path:
                self._discard_mask_edit_session(notify=True)
            # Save current page's blocks before switching
            if self.image_path and self.image_path in self.image_ocr_data:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.current_image_index = index
            MangaEditorPro._sync_page_spin(self)
            MangaEditorPro._remember_reading_position(self)
            path = next_path
            self.image_path = path
            if self._is_blank_project_page(path):
                self.pixmap = self._build_blank_page_pixmap()
            else:
                self.pixmap = load_pixmap(path)
            self._center_image_on_next_display = True
            self._base_center_pad_x = 0.0
            self._base_center_pad_y = 0.0
            self._inpaint_cache = None
            
            # Load OCR blocks for this image
            self.ocr_blocks = self.image_ocr_data.get(path, [])
            self._assign_page_ids(path, self.ocr_blocks)
            
            self.block_list_panel.update_blocks(self.ocr_blocks)
            if self._is_blank_project_page(path):
                self.show_toast(tr("Trang project trống {0}/{1}").format(index + 1, len(self.image_paths)))
            elif path in self._pdf_page_data:
                page_data = self._pdf_page_data[path]
                blocks = self.image_ocr_data.get(path, [])
                source = "project PDF" if page_data["pdf_path"] in self._pdf_project_sources else "text layer PDF"
                if blocks:
                    self.show_toast(
                        f"PDF trang {page_data['page_index']}: {len(blocks)} textbox ({source})",
                        "#2ecc71",
                    )
                elif not page_data.get("has_text_layer"):
                    self.show_toast(
                        tr("PDF trang {0} không có text OCR; có thể chạy OCR ảnh.").format(page_data['page_index']),
                        "#e67e22",
                    )
                else:
                    self.show_toast(tr("PDF trang {0}: không trích được textbox.").format(page_data['page_index']), "#e67e22")
            else:
                self.show_toast(tr("Ảnh {0}/{1}: {2}").format(index + 1, len(self.image_paths), os.path.basename(path)))
            self.update_display()

    def _begin_resume(self, paths):
        """Remember `paths` as the open source and return the page it was left on last time (0 for a new one)."""
        resume_path = paths[0] if len(paths) == 1 else os.path.dirname(paths[0])
        saved = self.reading_positions.get("editor", resume_path)
        self._resume_source = ("editor", resume_path)
        return max(0, min(int(saved.get("index", 0)), len(self.image_paths) - 1)) if saved else 0

    def _remember_reading_position(self):
        source = getattr(self, "_resume_source", None)
        if source:
            self.reading_positions.save(source[0], source[1], self.current_image_index, 0.0, len(self.image_paths))

    def _on_scroll_page_requested(self, direction):
        if self.mask_edit_mode:  # turning the page here would drop the mask being edited
            return
        next_index = self.current_image_index + direction
        if 0 <= next_index < len(self.image_paths):
            self.thumbnail_panel.select_image(next_index)
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.minimum() if direction > 0 else bar.maximum())
            self.scroll.reset_page_scroll()

    def remove_page_at_index(self, index):
        if not (0 <= index < len(self.image_paths)):
            return
        if len(self.image_paths) <= 1:
            QMessageBox.warning(self, tr("Không thể xóa"), tr("Cần giữ lại ít nhất 1 trang."))
            return

        path = self.image_paths[index]
        reply = QMessageBox.question(
            self,
            tr("Xóa trang"),
            tr("Xóa trang khỏi project hiện tại?\n{0}\n\nFile ảnh gốc không bị xóa khỏi ổ đĩa.").format(os.path.basename(path)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if self.image_path and self.image_path in self.image_ocr_data:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        self.image_paths.pop(index)
        self.image_ocr_data.pop(path, None)
        self.thumbnail_panel.remove_image(index)

        if not self.image_paths:
            self.image_path = None
            self.pixmap = None
            self.ocr_blocks = []
            self.block_list_panel.update_blocks([])
            self.update_display()
            return

        new_index = min(index, len(self.image_paths) - 1)
        self.thumbnail_panel.select_image(new_index)
        self.show_toast(tr("Đã bỏ trang: {0}").format(os.path.basename(path)), "#e67e22")

    def _is_blank_project_page(self, path):
        return isinstance(path, str) and path.startswith(self.BLANK_PAGE_PREFIX)

    def _new_blank_page_key(self):
        self._blank_page_counter += 1
        return f"{self.BLANK_PAGE_PREFIX}{self._blank_page_counter:04d}"

    def _build_blank_page_pixmap(self):
        """Build a white placeholder page for virtual blank project pages."""
        w, h = 1200, 1700
        if self.pixmap and not self.pixmap.isNull():
            w = max(400, self.pixmap.width())
            h = max(600, self.pixmap.height())
        else:
            for p in self.image_paths:
                if self._is_blank_project_page(p):
                    continue
                pm = load_pixmap(p)
                if not pm.isNull():
                    w = max(400, pm.width())
                    h = max(600, pm.height())
                    break
        page = QPixmap(w, h)
        page.fill(QColor("#ffffff"))
        painter = QPainter(page)
        painter.setPen(QColor("#9aa0a6"))
        font = QFont("Arial", 22)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(page.rect(), Qt.AlignmentFlag.AlignCenter, "BLANK PROJECT PAGE")
        painter.end()
        return page

    def _first_real_image_path(self):
        for path in self.image_paths:
            if not self._is_blank_project_page(path):
                return path
        return None

    def insert_blank_page_at_current(self):
        if not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn cần mở ảnh trước khi chèn trang trống."))
            return

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        self.save_undo()
        insert_index = self.current_image_index if self.current_image_index >= 0 else 0
        blank_key = self._new_blank_page_key()
        blank_pixmap = self._build_blank_page_pixmap()

        self.image_paths.insert(insert_index, blank_key)
        self.image_ocr_data[blank_key] = []
        self.thumbnail_panel.insert_image(insert_index, blank_key, blank_pixmap)
        self.thumbnail_panel.select_image(insert_index)
        self.show_toast(tr("Đã chèn trang trống tại vị trí {0}").format(insert_index + 1), "#3498db")

    def remove_selected_blank_page(self):
        if not self.image_paths or self.current_image_index < 0:
            QMessageBox.warning(self, tr("Chú ý"), tr("Không có trang nào đang được chọn."))
            return

        path = self.image_paths[self.current_image_index]
        if not self._is_blank_project_page(path):
            QMessageBox.information(self, tr("Xóa trang trống"), tr("Trang hiện tại không phải trang trống."))
            return

        index = self.current_image_index
        self.save_undo()
        self.image_paths.pop(index)
        self.image_ocr_data.pop(path, None)
        self.thumbnail_panel.remove_image(index)

        if not self.image_paths:
            self.image_path = None
            self.pixmap = None
            self.ocr_blocks = []
            self.current_image_index = -1
            self.block_list_panel.update_blocks([])
            self._sync_page_spin()
            self.update_display()
            return

        new_index = min(index, len(self.image_paths) - 1)
        self.thumbnail_panel.select_image(new_index)
        self.show_toast(tr("Đã xóa trang trống"), "#e67e22")

    def _shift_page_data(self, step):
        """
        Shift page data starting from the currently selected page only.
        step = +1: current page becomes empty, pages below move down by 1
        step = -1: current page takes next page data, pages below move up by 1,
                  last page becomes empty
        """
        if not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn chưa mở trang nào."))
            return
        if self.current_image_index < 0:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn chưa chọn trang nào."))
            return

        if step not in (-1, 1):
            return

        # Keep current page edits in dictionary before shifting.
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        ordered = [self.image_ocr_data.get(path, []) for path in self.image_paths]
        shifted = list(ordered)
        start = self.current_image_index
        if step > 0:
            if ordered:
                self.trailing_overflow_pages.insert(0, ordered[-1])
            for i in range(len(ordered) - 1, start, -1):
                shifted[i] = ordered[i - 1]
            shifted[start] = []
            message = tr("Đã đẩy dữ liệu từ trang {0} tiến lên").format(start + 1)
        else:
            for i in range(start, len(ordered) - 1):
                shifted[i] = ordered[i + 1]
            shifted[-1] = self.trailing_overflow_pages.pop(0) if self.trailing_overflow_pages else []
            message = tr("Đã đẩy dữ liệu từ trang {0} lùi về").format(start + 1)

        for path, blocks in zip(self.image_paths, shifted):
            self.image_ocr_data[path] = blocks

        # Refresh current page data after shift.
        if self.image_path:
            self.ocr_blocks = self.image_ocr_data.get(self.image_path, [])
        else:
            self.ocr_blocks = []
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(message, "#3498db")

    def _shift_all_page_data(self, step):
        """
        Shift page data across all opened pages.
        step = +1: all page data moves down by 1, first page becomes empty
        step = -1: all page data moves up by 1, last page becomes empty
        """
        if not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn chưa mở trang nào."))
            return

        if step not in (-1, 1):
            return

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        ordered = [self.image_ocr_data.get(path, []) for path in self.image_paths]
        if step > 0:
            if ordered:
                self.trailing_overflow_pages.insert(0, ordered[-1])
            head = self.leading_overflow_pages.pop() if self.leading_overflow_pages else []
            shifted = [head] + ordered[:-1]
            message = tr("Đã đẩy dữ liệu toàn bộ trang tiến lên")
        else:
            if ordered:
                self.leading_overflow_pages.append(ordered[0])
            tail = self.trailing_overflow_pages.pop(0) if self.trailing_overflow_pages else []
            shifted = ordered[1:] + [tail]
            message = tr("Đã đẩy dữ liệu toàn bộ trang lùi về")

        for path, blocks in zip(self.image_paths, shifted):
            self.image_ocr_data[path] = blocks

        if self.image_path:
            self.ocr_blocks = self.image_ocr_data.get(self.image_path, [])
        else:
            self.ocr_blocks = []
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(message, "#3498db")

    def shift_page_data_forward(self):
        self._shift_page_data(step=1)

    def shift_page_data_backward(self):
        self._shift_page_data(step=-1)

    def shift_all_page_data_forward(self):
        self._shift_all_page_data(step=1)

    def shift_all_page_data_backward(self):
        self._shift_all_page_data(step=-1)

    def get_selected_blocks(self):
        if getattr(self, "mask_edit_mode", False):
            # Text boxes are hidden while masks are edited, so only the selected masks count.
            return list(getattr(self, "selected_mask_blocks", []))
        selected = [b for b in self.ocr_blocks if b.selected]
        for b in getattr(self, "selected_mask_blocks", []):
            if b not in selected:
                selected.append(b)
        return selected

    def _translate_block_mask(self, block, dx, dy):
        """Shift a block's mask rects/polygons in place by (dx, dy)."""
        for poly in getattr(block, "mask_polygons", []) or []:
            for pt in poly:
                pt[0] = float(pt[0]) + dx
                pt[1] = float(pt[1]) + dy
        block.mask_rects = [
            [mr[0] + dx, mr[1] + dy, mr[2], mr[3]] for mr in getattr(block, "mask_rects", []) or []
        ]

    def set_move_scope_mode(self, mode):
        """Choose whether dragging/nudging moves the textbox, its mask, or both."""
        mode = str(mode).lower()
        if mode not in ("both", "mask", "textbox"):
            mode = "both"
        self.move_scope_mode = mode
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_move_scope_mode"):
            self.ribbon.set_move_scope_mode(mode)
        labels = {"both": tr("Cả Mask & Textbox"), "mask": tr("Chỉ Mask"), "textbox": tr("Chỉ Textbox")}
        self.show_toast(tr("Di chuyển: {0}").format(labels.get(mode, mode)), "#3498db")

    def _apply_group_translate(self, block, dx, dy):
        """Translate a block's rect and/or mask according to move_scope_mode."""
        if self.move_scope_mode in ("both", "textbox"):
            block.rect.translate(dx, dy)
        if self.move_scope_mode in ("both", "mask"):
            self._translate_block_mask(block, dx, dy)

    def get_group_bounding_rect(self):
        selected = self.get_selected_blocks()
        if not selected:
            return None
        xs, ys = [], []
        for b in selected:
            xs.extend([float(b.rect.left()), float(b.rect.right())])
            ys.extend([float(b.rect.top()), float(b.rect.bottom())])
            for mr in getattr(b, "mask_rects", []) or []:
                xs.extend([float(mr[0]), float(mr[0] + mr[2])])
                ys.extend([float(mr[1]), float(mr[1] + mr[3])])
            for poly in getattr(b, "mask_polygons", []) or []:
                for pt in poly:
                    xs.append(float(pt[0]))
                    ys.append(float(pt[1]))
        if not xs:
            return None
        return QRectF(min(xs), min(ys), max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys)))

    def get_group_handles(self, group_rect):
        if group_rect is None:
            return []
        h_size = 12.0 / max(0.2, float(self.zoom_factor))
        half = h_size / 2.0
        l, t, r, b = group_rect.left(), group_rect.top(), group_rect.right(), group_rect.bottom()
        cx, cy = group_rect.center().x(), group_rect.center().y()

        corners = [
            (l, t),   # 0: TL
            (cx, t),  # 1: TC
            (r, t),   # 2: TR
            (r, cy),  # 3: MR
            (r, b),   # 4: BR
            (cx, b),  # 5: BC
            (l, b),   # 6: BL
            (l, cy),  # 7: ML
        ]
        return [QRectF(x - half, y - half, h_size, h_size) for x, y in corners]

    def _draw_group_selection_box(self, painter):
        selected = self.get_selected_blocks()
        if len(selected) < 2:
            return
        group_rect = self.get_group_bounding_rect()
        if group_rect is None:
            return

        painter.save()
        pen = QPen(QColor(41, 128, 185), 2.0 / max(0.4, float(self.zoom_factor)), Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(group_rect)

        handles = self.get_group_handles(group_rect)
        painter.setPen(QPen(QColor(41, 128, 185), 1.2))
        painter.setBrush(QBrush(QColor(255, 255, 255, 240)))
        for handle_rect in handles:
            painter.drawRect(handle_rect)
        painter.restore()

    def _scale_block_mask_region(self, block, old_rect, new_rect):
        """Scale a single block's mask rects/polygons from old_rect to new_rect (same anchor mapping)."""
        old_w, old_h = old_rect.width(), old_rect.height()
        if old_w <= 0 or old_h <= 0:
            return
        sx = new_rect.width() / old_w
        sy = new_rect.height() / old_h
        ox, oy = old_rect.x(), old_rect.y()
        nx, ny = new_rect.x(), new_rect.y()

        new_mrects = []
        for mr in getattr(block, "mask_rects", []) or []:
            mx = nx + (mr[0] - ox) * sx
            my = ny + (mr[1] - oy) * sy
            mw = max(1.0, mr[2] * sx)
            mh = max(1.0, mr[3] * sy)
            new_mrects.append([mx, my, mw, mh])
        block.mask_rects = new_mrects

        new_polys = []
        for poly in getattr(block, "mask_polygons", []) or []:
            npoly = []
            for pt in poly:
                px = nx + (float(pt[0]) - ox) * sx
                py = ny + (float(pt[1]) - oy) * sy
                npoly.append([px, py])
            new_polys.append(npoly)
        block.mask_polygons = new_polys

    def _scale_selected_group(self, old_group_rect, new_group_rect, snapshots):
        if old_group_rect.width() <= 0 or old_group_rect.height() <= 0:
            return
        sx = new_group_rect.width() / old_group_rect.width()
        sy = new_group_rect.height() / old_group_rect.height()
        font_scale = math.sqrt(abs(sx * sy))

        ox, oy = old_group_rect.x(), old_group_rect.y()
        nx, ny = new_group_rect.x(), new_group_rect.y()

        move_textbox = self.move_scope_mode in ("both", "textbox")
        move_mask = self.move_scope_mode in ("both", "mask")

        for block, orig_data in snapshots:
            if move_textbox:
                orig_rect = QRectF(*orig_data["rect"])
                rx = nx + (orig_rect.x() - ox) * sx
                ry = ny + (orig_rect.y() - oy) * sy
                rw = orig_rect.width() * sx
                rh = orig_rect.height() * sy
                block.rect = QRectF(rx, ry, max(2.0, rw), max(2.0, rh))

                orig_sizes = orig_data.get("font_sizes", {})
                for slot in range(3):
                    original_size = orig_sizes.get(str(slot), orig_data.get("font_size", 12))
                    block.set_font_size(slot, max(1, int(round(original_size * font_scale))))

            if move_mask:
                orig_mrects = orig_data.get("mask_rects", []) or []
                new_mrects = []
                for mr in orig_mrects:
                    mx = nx + (mr[0] - ox) * sx
                    my = ny + (mr[1] - oy) * sy
                    mw = max(1.0, mr[2] * sx)
                    mh = max(1.0, mr[3] * sy)
                    new_mrects.append([mx, my, mw, mh])
                block.mask_rects = new_mrects

                orig_polys = orig_data.get("mask_polygons", []) or []
                new_polys = []
                for poly in orig_polys:
                    npoly = []
                    for pt in poly:
                        px = nx + (pt[0] - ox) * sx
                        py = ny + (pt[1] - oy) * sy
                        npoly.append([px, py])
                    new_polys.append(npoly)
                block.mask_polygons = new_polys

    def _nudge_selected_blocks(self, dx, dy):
        """Move selected text boxes and masks by a small amount with arrow keys."""
        selected = self.get_selected_blocks()
        if not selected:
            return False
        self.save_undo()
        if self.mask_edit_mode:
            masked = [block for block in selected if self._block_has_mask(block)]
            for block in masked:
                self._translate_block_mask(block, dx, dy)
            self._sync_masks_from(masked)
        else:
            for block in selected:
                self._apply_group_translate(block, dx, dy)
        if self.mask_bitmap is not None:
            self._build_mask_bitmap()
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        return True

    def sort_blocks(self):
        if not self.ocr_blocks:
            return
        if self.read_right_to_left:
            self.ocr_blocks.sort(key=lambda block: (block.rect.y() // 50, -block.rect.x()))
        else:
            self.ocr_blocks.sort(key=lambda block: (block.rect.y() // 50, block.rect.x()))

    def on_block_selection_changed(self, index):
        if 0 <= index < len(self.ocr_blocks):
            for block in self.ocr_blocks:
                block.selected = False
            self.ocr_blocks[index].selected = True
            self._sync_perspective_mode_to_selection()
            self.ribbon.update_from_selection()
            self.ribbon.switch_to_edit_tab()
            self.update_display()

    def on_canvas_selection_changed(self, switch_to_edit=False):
        """Sync ribbon and list panel after canvas selection is changed."""
        self._sync_perspective_mode_to_selection()
        self.ribbon.update_from_selection()
        if self.mask_edit_mode:
            pass  # picking masks must not jump to the text tab: the text boxes are hidden
        elif switch_to_edit and any(block.selected for block in self.ocr_blocks):
            self.ribbon.switch_to_edit_tab()
        elif not any(block.selected for block in self.ocr_blocks):
            self.ribbon.restore_tab_after_deselect()
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()

    def on_block_order_changed(self, reordered_blocks):
        if reordered_blocks:
            self.ocr_blocks = reordered_blocks
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.update_display()

    def on_block_text_changed(self, index, column, text, translation_index):
        if 0 <= index < len(self.ocr_blocks):
            self.save_undo()
            block = self.ocr_blocks[index]
            if column == 1:  # Gốc
                block.text = text
                display_slot = 0
            elif column == 2:  # Dịch
                while len(block.translations) <= translation_index:
                    block.translations.append("")
                block.translations[translation_index] = text
                display_slot = translation_index + 1
            else:
                return
            block.html_text.pop(display_slot, None)
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self._set_display_language(display_slot, update_ui=True)

    def run_ocr(self):
        if not self.pixmap or not self.image_path:
            return
        if self._is_blank_project_page(self.image_path):
            self.show_toast(tr("Trang trống không chạy OCR"), "#e67e22")
            return
        self.save_undo()
        try:
            current_lang = untr(self.lang_combo.currentText())
            if self.image_path in self._pdf_page_data and self.ocr_blocks:
                self._show_progress_popup(
                    tr("Tìm bóng thoại"),
                    tr("Đang ghép mask với text PDF: {0}").format(os.path.basename(self.image_path)),
                )
                stats = self._run_background_call(
                    lambda: self.ocr_manager.detect_masks_for_blocks(
                        self.image_path,
                        self.ocr_blocks,
                        detect_method=self.detect_method,
                    )
                )
                self._assign_page_ids()
                self.image_ocr_data[self.image_path] = self.ocr_blocks
                self._inpaint_cache = None
                self.block_list_panel.update_blocks(self.ocr_blocks)
                self.update_display()
                detector_note = (
                    " (fallback Comic Text Detector)"
                    if stats.get("detector") != self.detect_method
                    else ""
                )
                self.show_toast(
                    tr("Đã gắn mask cho {0}/{1} textbox; không ghép được {2}{3}.").format(stats['matched'], len(self.ocr_blocks), stats['unmatched'], detector_note),
                    "#2ecc71" if not stats["unmatched"] else "#e67e22",
                )
                return
            self._show_progress_popup("AI OCR", tr("Đang OCR: {0}").format(os.path.basename(self.image_path)))
            self.ocr_blocks = self._run_background_call(
                lambda: self.ocr_manager.run_image_ocr(
                    self.image_path,
                    current_lang,
                    ocr_method=self.ocr_method,
                    detect_method=self.detect_method,
                )
            )
            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self._fit_blocks_to_mask(self.ocr_blocks, (0,), all_slots=True)
            self.sort_blocks()
            self._assign_page_ids()
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # OCR default view: original text
            self._set_display_language(0)
            self.update_display()
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi OCR"), str(e))
        finally:
            self._close_progress_popup()

    def run_ocr_all(self):
        if not self.image_paths:
            return
        current_lang = untr(self.lang_combo.currentText())
        failed = []
        real_paths = [path for path in self.image_paths if not self._is_blank_project_page(path)]
        self.save_undo_pages(real_paths)
        total_real = len(real_paths)
        self._show_progress_popup("AI OCR", tr("Đang OCR 0/{0} trang...").format(total_real), maximum=max(1, total_real))
        done = 0
        for index, path in enumerate(self.image_paths):
            if self._is_blank_project_page(path):
                self.image_ocr_data[path] = []
                continue
            try:
                self._update_progress_popup(done, tr("Đang OCR {0}/{1}: {2}").format(done + 1, total_real, os.path.basename(path)))
                existing_blocks = self.image_ocr_data.get(path, [])
                if path in self._pdf_page_data and existing_blocks:
                    blocks = existing_blocks
                    self._run_background_call(
                        lambda path=path, blocks=blocks: self.ocr_manager.detect_masks_for_blocks(
                            path, blocks, detect_method=self.detect_method,
                        )
                    )
                else:
                    blocks = self._run_background_call(
                        lambda path=path: self.ocr_manager.run_image_ocr(
                            path,
                            current_lang,
                            ocr_method=self.ocr_method,
                            detect_method=self.detect_method,
                        )
                    )
                    self._fit_blocks_to_mask(blocks, (0,), all_slots=True)
                self._assign_page_ids(path, blocks)
                self.image_ocr_data[path] = blocks
                done += 1
                self._update_progress_popup(done, tr("Đã OCR {0}/{1}: {2}").format(done, total_real, os.path.basename(path)))
                self.show_toast(tr("OCR ảnh {0}/{1}: {2}").format(index + 1, len(self.image_paths), os.path.basename(path)), '#3498db')
                QApplication.processEvents()
            except Exception as e:
                failed.append((path, str(e)))
        if self.current_image_index >= 0 and self.current_image_index < len(self.image_paths):
            current_path = self.image_paths[self.current_image_index]
            self.ocr_blocks = self.image_ocr_data.get(current_path, [])
            self._assign_all_page_ids()
            self.sort_blocks()
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # OCR default view: original text
            self._set_display_language(0)
            self.update_display()
        if failed:
            message = "\n".join([f'{os.path.basename(path)}: {error}' for path, error in failed])
            QMessageBox.warning(self, tr("OCR All gặp lỗi"), message)
        else:
            self.show_toast(tr("Hoàn thành AI OCR cho tất cả ảnh"), "#2ecc71")
        self._close_progress_popup()

    def _fit_font_to_textbox(self, blocks):
        """Largest font size whose text fits the textbox rect itself (not the mask)."""
        for block in blocks:
            if not (block.text or "").strip():
                continue
            block.font_size = self._largest_fitting_font_size(block, 0, QRectF(block.rect))

    def _display_text_for_block(self, block):
        display_text = block.text
        if self.display_lang_index == 1 and len(block.translations) > 0:
            display_text = block.translations[0] or block.text
        elif self.display_lang_index == 2 and len(block.translations) > 1:
            display_text = block.translations[1] or block.text
        return display_text

    def _block_scene_rect(self, block):
        transform = QTransform()
        center = block.rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(block.angle)
        transform.translate(-center.x(), -center.y())
        bounds = transform.mapRect(QRectF(block.rect))
        effect_margin = max(
            18,
            int(block.outline_thickness if block.has_outline else 0)
            + int(block.glow_thickness if block.has_glow else 0)
            + 18,
        )
        result = bounds.adjusted(-effect_margin, -effect_margin, effect_margin, effect_margin)
        if bool(getattr(block, "perspective_enabled", False)):
            quad = self._block_perspective_quad(block, apply_rotation=True)
            if quad:
                xs = [p.x() for p in quad]
                ys = [p.y() for p in quad]
                quad_rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                result = result.united(quad_rect.adjusted(-16, -16, 16, 16))
        return result

    def toggle_perspective_warp(self):
        self.set_perspective_warp_mode(not self.perspective_warp_mode)

    def _sync_perspective_mode_to_selection(self):
        """The Perspective button lights up for a selected box that has a perspective; it does not stay on after one is applied."""
        if self.mask_edit_mode:
            return
        has_perspective = any(
            block.selected and getattr(block, "perspective_enabled", False) for block in self.ocr_blocks
        )
        if has_perspective and not self.perspective_warp_mode:
            self.set_perspective_warp_mode(True, auto=True)
        elif not has_perspective and self.perspective_warp_mode and getattr(self, "_perspective_auto", False):
            self.set_perspective_warp_mode(False, auto=True)

    def set_perspective_warp_mode(self, enabled, auto=False):
        """`auto` marks a change made by the program (selection, applying), which is silent and may be undone the same way."""
        enabled = bool(enabled)
        if enabled and not any(block.selected for block in self.ocr_blocks):
            self.show_toast(tr("Hãy chọn ít nhất 1 text box trước khi bật Perspective Warp"), "#e67e22")
            enabled = False
        self.perspective_warp_mode = enabled
        self._perspective_auto = enabled and auto
        if enabled and self.mask_edit_mode:
            self.toggle_mask_edit_mode(False)
        ribbon_button = getattr(getattr(self, "ribbon", None), "perspective_btn", None)
        if ribbon_button is not None:
            ribbon_button.blockSignals(True)
            ribbon_button.setChecked(enabled)
            ribbon_button.blockSignals(False)
        if not auto:
            self.show_toast(
                f"Perspective Warp (Ctrl+T): {tr("BẬT") if enabled else tr("TẮT")}"
                + (tr(" - kéo các nút xanh (Shift: theo trục, Ctrl: từ tâm)") if enabled else ""),
                "#27ae60" if enabled else "#7f8c8d",
            )
        self.update_display()

    def reset_perspective_selected(self):
        targets = [block for block in self.ocr_blocks if block.selected]
        if not targets:
            self.show_toast(tr("Hãy chọn text box cần đặt lại Perspective"), "#e67e22")
            return
        self.save_undo()
        for block in targets:
            block.perspective_enabled = False
            block.perspective_corners = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
        self._sync_perspective_mode_to_selection()
        self.update_display()

    def _drag_block_perspective_handle(self, block, handle, start_corners, start_pos, scene_pos, shift=False, ctrl=False):
        """Drag a corner (0-3) or edge-midpoint (4-7) handle.

        Shift locks the move to the dominant axis, Ctrl mirrors it about the centre.
        """
        rect = QRectF(block.rect)
        w = max(1e-6, rect.width())
        h = max(1e-6, rect.height())
        inv, ok = self._block_transform(block).inverted()
        start_local, now_local = (inv.map(QPointF(p)) for p in (start_pos, scene_pos)) if ok else (QPointF(start_pos), QPointF(scene_pos))
        px, py = now_local.x() - start_local.x(), now_local.y() - start_local.y()
        if shift:
            if abs(px) >= abs(py):
                py = 0.0
            else:
                px = 0.0
        dn = (px / w, py / h)
        start = [[float(c[0]), float(c[1])] for c in start_corners]
        corners = [list(c) for c in start]
        if handle < 4:
            if ctrl:
                centre = [sum(c[axis] for c in start) / 4.0 for axis in (0, 1)]
                scales = []
                for axis in (0, 1):
                    span = start[handle][axis] - centre[axis]
                    scales.append(1.0 if abs(span) < 1e-6 else (span + dn[axis]) / span)
                corners = [[centre[axis] + (c[axis] - centre[axis]) * scales[axis] for axis in (0, 1)] for c in start]
            else:
                corners[handle] = [start[handle][0] + dn[0], start[handle][1] + dn[1]]
        else:
            edge = handle - 4
            moved = {edge, (edge + 1) % 4}
            for index in range(4):
                if index in moved:
                    sign = 1.0
                elif ctrl:
                    sign = -1.0
                else:
                    continue
                corners[index] = [start[index][0] + sign * dn[0], start[index][1] + sign * dn[1]]
        block.perspective_corners = [[max(-1.0, min(2.0, v)) for v in c] for c in corners]
        block.perspective_enabled = True

    def _perspective_handle_points(self, block, apply_rotation=True):
        """4 corner handles followed by the 4 edge-midpoint handles (top, right, bottom, left)."""
        quad = self._block_perspective_quad(block, apply_rotation=apply_rotation)
        mids = [
            QPointF((quad[i].x() + quad[(i + 1) % 4].x()) / 2.0, (quad[i].y() + quad[(i + 1) % 4].y()) / 2.0)
            for i in range(4)
        ]
        return quad + mids

    def hit_test_perspective_handle(self, scene_pos, radius=10.0):
        if not self.perspective_warp_mode or not self.boxes_interactive():
            return None, -1
        selected = [b for b in self.ocr_blocks if b.selected]
        if not selected:
            return None, -1
        r2 = float(radius) * float(radius)
        for block in reversed(selected):
            for idx, pt in enumerate(self._perspective_handle_points(block)):
                dx = scene_pos.x() - pt.x()
                dy = scene_pos.y() - pt.y()
                if dx * dx + dy * dy <= r2:
                    return block, idx
        return None, -1

    def _preview_scene_rect(self):
        scene_rect = QRectF(0, 0, self.pixmap.width(), self.pixmap.height())
        if self.show_textboxes:
            for block in self.ocr_blocks:
                scene_rect = scene_rect.united(self._block_scene_rect(block))
        return scene_rect.adjusted(-24, -24, 24, 24)

    def _preview_device_ratio(self, width, height):
        """Device pixels per canvas pixel: the screen's, so the preview is not stretched; lowered for very large previews."""
        ratio = max(1.0, float(self.devicePixelRatioF()))
        limit = 60_000_000  # device pixels of one preview
        if width * height * ratio * ratio > limit:
            ratio = max(1.0, math.sqrt(limit / float(width * height)))
        return ratio

    def _settle_raster(self):
        """The zoom stopped changing: rebuild the text rasters at the exact screen scale so they are sharp."""
        self._exact_raster = True
        if self.pixmap is not None:
            self.update_display()

    def _prepare_preview_surface(self, base_image):
        scene_rect = self._preview_scene_rect()
        if self._center_image_on_next_display and hasattr(self, "scroll") and self.zoom_factor > 0:
            vp = self.scroll.viewport().size()
            self._base_center_pad_x = max(0.0, (vp.width() / self.zoom_factor - base_image.width()) / 2.0 + 2.0)
            self._base_center_pad_y = max(0.0, (vp.height() / self.zoom_factor - base_image.height()) / 2.0 + 2.0)
            self._center_image_on_next_display = False
        scene_rect = scene_rect.adjusted(
            -self._base_center_pad_x,
            -self._base_center_pad_y,
            self._base_center_pad_x,
            self._base_center_pad_y,
        )
        width = max(1, int(round(scene_rect.width() * self.zoom_factor)))
        height = max(1, int(round(scene_rect.height() * self.zoom_factor)))
        ratio = self._preview_device_ratio(width, height)
        key = (round(self.zoom_factor, 4), round(ratio, 4))
        self._device_ratio = ratio
        if key != self._raster_key:
            self._raster_key = key
            self._exact_raster = False
            self._raster_timer.start()
        preview = QPixmap(math.ceil(width * ratio), math.ceil(height * ratio))
        preview.setDevicePixelRatio(ratio)
        preview.fill(Qt.GlobalColor.transparent)

        painter = QPainter(preview)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        painter.scale(self.zoom_factor, self.zoom_factor)

        offset = QPointF(-scene_rect.left(), -scene_rect.top())
        self.canvas_preview_offset = offset
        image_x = int(round(offset.x()))
        image_y = int(round(offset.y()))
        painter.drawPixmap(image_x, image_y, base_image)
        return preview, painter, offset



    def _draw_text_block(
        self, painter, block, show_selection=False, order_label=None, draw_text=True, draw_content=True,
    ):
        # draw_content=False paints only the selection frame, handles and badge (the overlay pass).
        BlockTextRenderer._begin_block_layer(self, painter, block, draw_content)
        if draw_text and draw_content:
            BlockTextRenderer._draw_block_text(self, painter, block)

        if show_selection:
            painter.setPen(
                QPen(
                    QColor(0, 255, 0) if block.selected else QColor(255, 0, 0, 150),
                    1,
                    Qt.PenStyle.DashLine,
                )
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if block.shape == "rectangle":
                painter.drawRect(block.rect)
            elif block.shape == "rounded_rectangle":
                painter.drawRoundedRect(block.rect, block.corner_radius, block.corner_radius)
            elif block.shape == "ellipse":
                painter.drawEllipse(block.rect)

            # Draw single-block handles (4 corners for resize, top-center stem + node for rotate)
            if block.selected and len(self.get_selected_blocks()) <= 1:
                handle_s = 8.0 / max(0.4, float(self.zoom_factor))
                half_s = handle_s / 2.0
                l, t, r, b = block.rect.left(), block.rect.top(), block.rect.right(), block.rect.bottom()
                cx = block.rect.center().x()

                painter.setPen(QPen(QColor(46, 204, 113), 1.2))
                painter.setBrush(QBrush(QColor(255, 255, 255, 240)))
                for hx, hy in resize_handle_points(block.rect):
                    painter.drawRect(QRectF(hx - half_s, hy - half_s, handle_s, handle_s))

                stem_len = 18.0 / max(0.4, float(self.zoom_factor))
                rot_x, rot_y = cx, t - stem_len
                painter.setPen(QPen(QColor(46, 204, 113), 1.2, Qt.PenStyle.SolidLine))
                painter.drawLine(QPointF(cx, t), QPointF(rot_x, rot_y))
                painter.setBrush(QBrush(QColor(46, 204, 113, 230)))
                painter.drawEllipse(QPointF(rot_x, rot_y), half_s, half_s)

            if self.perspective_warp_mode and block.selected:
                quad = self._block_perspective_quad(block, apply_rotation=False)
                painter.setPen(QPen(QColor(46, 204, 113, 230), 1.5, Qt.PenStyle.SolidLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(4):
                    painter.drawLine(quad[i], quad[(i + 1) % 4])
                painter.setBrush(QBrush(QColor(46, 204, 113, 220)))
                for pt in quad:
                    painter.drawEllipse(pt, 4.0, 4.0)
                for i in range(4):
                    mid = QPointF((quad[i].x() + quad[(i + 1) % 4].x()) / 2.0, (quad[i].y() + quad[(i + 1) % 4].y()) / 2.0)
                    painter.drawRect(QRectF(mid.x() - 3.5, mid.y() - 3.5, 7.0, 7.0))
        painter.restore()

        if show_selection and order_label is not None:
            badge_text = str(order_label)
            painter.save()
            badge_font = QFont("Segoe UI", 8)
            badge_font.setBold(True)
            painter.setFont(badge_font)
            metrics = painter.fontMetrics()
            tw = metrics.horizontalAdvance(badge_text)
            th = metrics.height()
            x = int(block.rect.left())
            y = int(block.rect.top())
            bw = tw + 8
            bh = th + 4
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(32, 99, 155, 220))
            painter.drawRoundedRect(QRectF(x, y, bw, bh), 3, 3)
            painter.setPen(QPen(QColor("white")))
            painter.drawText(QRectF(x, y, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)
            painter.restore()

    def _present_preview_surface(self, preview, prev_offset=None, prev_h=None, prev_v=None):
        self.canvas.setPixmap(preview)
        self.canvas.resize(preview.deviceIndependentSize().toSize())
        editor = self._inline_editor
        if editor is not None and not editor.is_closed():
            editor.sync_view()

        # Keep image anchor stable in viewport even when dynamic margins change.
        if prev_offset is None or prev_h is None or prev_v is None:
            return
        if not hasattr(self, "scroll"):
            return
        hbar = self.scroll.horizontalScrollBar()
        vbar = self.scroll.verticalScrollBar()
        old_img_x = prev_offset.x() * self.zoom_factor
        old_img_y = prev_offset.y() * self.zoom_factor
        new_img_x = self.canvas_preview_offset.x() * self.zoom_factor
        new_img_y = self.canvas_preview_offset.y() * self.zoom_factor
        old_view_x = old_img_x - prev_h
        old_view_y = old_img_y - prev_v
        hbar.setValue(int(round(new_img_x - old_view_x)))
        vbar.setValue(int(round(new_img_y - old_view_y)))

    def _is_inline_editing_block(self, block):
        editor = self._inline_editor
        return bool(editor is not None and not editor.is_closed() and editor.block is block)

    def _inline_document(self, block):
        """(document, rich, cache key) the inline editor holds for `block`, or None when it is not being edited."""
        if not self._is_inline_editing_block(block):
            return None
        editor = self._inline_editor
        if getattr(editor, "display_lang_index", self.display_lang_index) != self.display_lang_index:
            return None
        return editor.render_document(), editor.uses_rich_text(), editor.render_key()

    def _schedule_inline_preview(self):
        """Redraw the box being typed in, at most once per frame."""
        if self._inline_preview_pending:
            return
        self._inline_preview_pending = True
        QTimer.singleShot(16, self._flush_inline_preview)

    def _flush_inline_preview(self):
        self._inline_preview_pending = False
        editor = self._inline_editor
        if editor is not None and not editor.is_closed():
            self.update_display()

    def update_display(self):
        if hasattr(self, "zoom_status_label"):
            self.zoom_status_label.setText(f"Zoom: {self.zoom_factor * 100:.0f}%")
        if self.pixmap is None:
            return
        prev_offset = QPointF(self.canvas_preview_offset)
        prev_h = self.scroll.horizontalScrollBar().value() if hasattr(self, "scroll") else 0
        prev_v = self.scroll.verticalScrollBar().value() if hasattr(self, "scroll") else 0
        image = self.pixmap.copy()
        preview, painter, offset = self._prepare_preview_surface(image)

        # Mask edit mode: show colored overlay
        if self.mask_edit_mode and self.mask_bitmap is not None:
            h, w = self.mask_bitmap.shape
            tint = QColor(255, 60, 60, 115) if self._mask_target == "clean" else QColor(0, 150, 255, 100)
            # Indexed straight from the bitmap: no per-frame RGBA copy of the whole page while brushing.
            bitmap = np.ascontiguousarray(self.mask_bitmap)
            qimg = QImage(bitmap.data, w, h, w, QImage.Format.Format_Indexed8)
            qimg.setColorTable([0] + [tint.rgba()] * 255)
            mask_pixmap = QPixmap.fromImage(qimg)
            painter.drawPixmap(int(round(offset.x())), int(round(offset.y())), mask_pixmap)
            painter.translate(offset)
            self._draw_mask_selection(painter)
            self._draw_pen_preview(painter)
            self._draw_group_selection_box(painter)
            painter.end()
            self._present_preview_surface(preview, prev_offset, prev_h, prev_v)
            return

        show_masks = self.show_masking and not self.image_only_mode
        show_boxes = self.show_textboxes and not self.image_only_mode
        if show_masks or show_boxes:
            painter.save()
            painter.translate(offset)
            # Bottom to top: each layer's mask hides whatever lower layers drew before it.
            drawn_masks = set()
            for block in self.ocr_blocks:
                if show_masks:
                    self._draw_block_mask(painter, block, drawn_masks)
                if show_boxes:
                    self._draw_text_block(painter, block)
            if show_boxes:
                # Selection frames go on top so a higher mask never hides the handles.
                for idx, block in enumerate(self.ocr_blocks, start=1):
                    self._draw_text_block(
                        painter, block, show_selection=True, order_label=idx, draw_content=False,
                    )
                self._draw_group_selection_box(painter)
            painter.restore()

        painter.end()
        self._present_preview_surface(preview, prev_offset, prev_h, prev_v)

    def auto_save_project(self):
        if not self.image_path and not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn chưa mở ảnh nào để lưu!"))
            return
        try:
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self._assign_all_page_ids()

            targets = []
            if self.image_paths:
                for path in self.image_paths:
                    if self._is_blank_project_page(path):
                        continue
                    blocks = self.image_ocr_data.get(path, [])
                    targets.append((path, blocks))
            elif self.image_path:
                if not self._is_blank_project_page(self.image_path):
                    targets.append((self.image_path, self.ocr_blocks))
            if self.project_path and targets:
                self._save_to_project_file(targets)
                return
            saved_count = 0
            failed = []

            archive_groups = {}
            pdf_groups = {}
            ordinary_targets = []
            for path, blocks in targets:
                pdf_source = getattr(self, "_pdf_page_data", {}).get(path)
                source = self._archive_page_sources.get(path)
                if pdf_source:
                    pdf_groups.setdefault(pdf_source["pdf_path"], []).append(path)
                elif source:
                    archive_groups.setdefault(source["archive_path"], []).append((path, blocks, source))
                else:
                    ordinary_targets.append((path, blocks))
            for archive_path, archive_pages in archive_groups.items():
                self.statusBar.showMessage(tr("Đang lưu JSON vào {0}...").format(os.path.basename(archive_path)), 0)
                try:
                    project = {
                        "type": "combined_project",
                        "pages": [
                            {
                                "filename": source["image_entry"],
                                "image_size": [oriented_image_size(path).width(), oriented_image_size(path).height()],
                                "blocks": [block.to_dict() for block in blocks],
                            }
                            for path, blocks, source in archive_pages
                        ],
                    }
                    project_entry = next((source.get("project_entry") for _, _, source in archive_pages if source.get("project_entry")), None)
                    with self._busy(tr("Đang lưu"), tr("Đang ghi vào {0}...").format(os.path.basename(archive_path))):
                        saved_entry = self._run_background_call(
                            lambda: save_archive_project(archive_path, project, project_entry)
                        )
                    for _, _, source in archive_pages:
                        source["project_entry"] = saved_entry
                    saved_count += len(archive_pages)
                except Exception as exc:
                    failed.append((archive_path, str(exc)))
                finally:
                    self.statusBar.clearMessage()

            for pdf_path, opened_pages in pdf_groups.items():
                try:
                    all_pages = sorted(
                        (path for path, data in self._pdf_page_data.items() if data["pdf_path"] == pdf_path),
                        key=lambda path: self._pdf_page_data[path]["page_index"],
                    )
                    if len(opened_pages) != len(all_pages):
                        raise ValueError(
                            tr("Chỉ có {0}/{1} trang PDF trong project; không lưu để tránh làm lệch thứ tự trang.").format(len(opened_pages), len(all_pages))
                        )
                    json_path = os.path.splitext(pdf_path)[0] + ".json"
                    page_data = {path: self.image_ocr_data.get(path, []) for path in all_pages}
                    with self._busy(tr("Đang lưu"), tr("Đang lưu project của {0}...").format(os.path.basename(pdf_path))):
                        export_combined_project(all_pages, page_data, json_path)
                    self._pdf_project_sources[pdf_path] = json_path
                    saved_count += len(all_pages)
                except Exception as exc:
                    failed.append((pdf_path, str(exc)))
            ordinary_paths = [path for path, _ in ordinary_targets]

            # If multiple images from same folder: save a single combined JSON named after folder
            if ordinary_paths and self.image_paths:
                # check all images are from same directory
                base_dir = os.path.dirname(ordinary_paths[0])
                if base_dir and all(os.path.dirname(p) == base_dir for p in ordinary_paths):
                    try:
                        folder_name = os.path.basename(base_dir) or "project"
                        out_mgt = os.path.join(base_dir, f"{folder_name}{mgt_format.MGT_EXTENSION}")
                        image_paths_ordered = ordinary_paths
                        image_ocr_data = {p: self.image_ocr_data.get(p, []) for p in image_paths_ordered}
                        self._write_project_file(out_mgt, image_paths_ordered, image_ocr_data)
                        saved_count += len(image_paths_ordered)
                    except Exception as e:
                        failed.append((base_dir, str(e)))
                else:
                    # Fallback: save per-image JSONs
                    for path, blocks in ordinary_targets:
                        try:
                            save_project(path, blocks)
                            saved_count += 1
                        except Exception as e:
                            failed.append((path, str(e)))
            else:
                # Single image: save as before
                for path, blocks in ordinary_targets:
                    try:
                        save_project(path, blocks)
                        saved_count += 1
                    except Exception as e:
                        failed.append((path, str(e)))

            self._save_context_memory()

            if failed:
                details = "\n".join(f"{os.path.basename(p)}: {err}" for p, err in failed)
                QMessageBox.warning(
                    self,
                    tr("Lưu Project"),
                    tr("Đã lưu {0}/{1} trang.\n\nLỗi:\n{2}").format(saved_count, len(targets), details),
                )
            else:
                if saved_count > 0:
                    if (archive_groups or pdf_groups) and not ordinary_targets:
                        self.show_toast(
                            tr("Đã lưu project cho {0} trang PDF/archive.").format(saved_count), "#2ecc71",
                        )
                    else:
                        self.show_toast(tr("✅ Đã lưu {0} trang").format(saved_count))
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Lưu File"), tr("Không thể lưu project: {0}").format(e))

    def _update_window_title(self):
        title = "AI Manga Editor - Pro Edition"
        if self.project_path:
            title = f"{os.path.basename(self.project_path)} - {title}"
        self.setWindowTitle(title)

    def _auto_load_project(self):
        """Load the project file of the opened source: its .mgt, or a folder's legacy combined JSON.

        Comic archives and PDFs already brought their legacy data (JSON inside the archive / beside the PDF);
        a .mgt beside them replaces it. Nothing is written here - the legacy data stays untouched and the
        first Ctrl+S migrates it into the .mgt.
        """
        mgt_path = self.project_path
        legacy_json = None
        if mgt_path and not self._archive_page_sources and not self._pdf_page_data:
            candidate = os.path.splitext(mgt_path)[0] + ".json"
            if os.path.isfile(candidate) and is_combined_project(candidate):
                legacy_json = candidate
        mgt_ok = bool(mgt_path) and os.path.isfile(mgt_path) and mgt_format.is_mgt(mgt_path)
        if mgt_ok and (not legacy_json or os.path.getmtime(mgt_path) >= os.path.getmtime(legacy_json)):
            try:
                blocks_by_path, layer_entries, archive = load_mgt(mgt_path, self.image_paths)
                for img_path, blocks in blocks_by_path.items():
                    self.image_ocr_data[img_path] = blocks
                self._apply_mgt_layers(archive, layer_entries)
                self.show_toast(tr("✅ Tự động load project: {0}").format(os.path.basename(mgt_path)), "#2ecc71")
                self._report_missing_fonts(block for blocks in blocks_by_path.values() for block in blocks)
            except Exception as e:
                self.show_toast(tr("Không thể tự load file .mgt: {0}").format(e), "#e67e22")
        elif legacy_json:
            try:
                combined_data = load_combined_project(legacy_json, self.image_paths)
                for img_path, blocks in combined_data.items():
                    self.image_ocr_data[img_path] = blocks
                self.show_toast(
                    tr("✅ Tự động load project tổng hợp: {0} (Ctrl+S sẽ chuyển sang .mgt)").format(os.path.basename(legacy_json)),
                    "#2ecc71",
                )
                self._report_missing_fonts(block for blocks in combined_data.values() for block in blocks)
            except Exception as e:
                self.show_toast(tr("Không thể tự load project tổng hợp: {0}").format(e), "#e67e22")

    def _save_to_project_file(self, targets):
        """Ctrl+S: write every page to the one project file; ask for another place when this one is unwritable."""
        paths = [path for path, _ in targets]
        page_data = dict(targets)
        name = os.path.basename(self.project_path)
        self.statusBar.showMessage(tr("Đang lưu {0}...").format(name), 0)
        try:
            self._write_project_file(self.project_path, paths, page_data)
        except OSError as exc:
            self.statusBar.clearMessage()
            QMessageBox.warning(
                self, tr("Lưu Project"),
                tr("Không ghi được {0}:\n{1}\n\nHãy chọn nơi lưu khác.").format(self.project_path, exc),
            )
            self.save_project_as()
            return
        finally:
            self.statusBar.clearMessage()
        self._save_context_memory()
        self.show_toast(tr("✅ Đã lưu {0} trang vào {1}").format(len(paths), name), "#2ecc71")

    def save_project_as(self):
        """Save the project under a new name; a .mgt becomes the file Ctrl+S writes to from now on."""
        if not self.image_path and not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn chưa mở ảnh nào để lưu!"))
            return

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self._assign_all_page_ids()

        # Default name suggestion based on folder or single image
        default_dir = ""
        default_name = "project_save_as.mgt"
        if self.project_path:
            default_dir = os.path.dirname(self.project_path)
            default_name = f"{os.path.splitext(os.path.basename(self.project_path))[0]}_save_as.mgt"
        elif self.image_paths:
            default_dir = os.path.dirname(self.image_paths[0])
            folder_name = os.path.basename(default_dir) or "project"
            default_name = f"{folder_name}_save_as.mgt"
        elif self.image_path:
            default_dir = os.path.dirname(self.image_path)
            base_name = os.path.splitext(os.path.basename(self.image_path))[0]
            default_name = f"{base_name}_save_as.mgt"

        suggested_path = os.path.join(default_dir, default_name)
        out_json = self._ask_project_path(tr("Lưu Project Thành (Save As...)"), suggested_path)
        if not out_json:
            return

        try:
            image_paths_ordered = [p for p in (self.image_paths or [self.image_path]) if p and not self._is_blank_project_page(p)]
            image_ocr_data = {p: self.image_ocr_data.get(p, self.ocr_blocks) for p in image_paths_ordered}

            layers_dropped = self._write_project_file(out_json, image_paths_ordered, image_ocr_data)
            if mgt_format.is_mgt_path(out_json):
                self.project_path = out_json
                self._update_window_title()
            self._save_context_memory()

            layers_note = tr(" (KHÔNG gồm lớp inpaint - chọn đuôi .mgt để giữ lại)") if layers_dropped else ""
            self.show_toast(
                tr("✅ Đã lưu file mới: {0}{1}").format(os.path.basename(out_json), layers_note),
                "#e67e22" if layers_dropped else "#2ecc71",
            )
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Save As"), tr("Không thể lưu project thành file mới: {0}").format(e))

    def _ask_project_path(self, title, suggested):
        """Save dialog: .mgt (project JSON + inpaint layers) first, plain .json still available."""
        filters = ["MangaText (*.mgt)", "JSON Projects (*.json)"]
        path, chosen = QFileDialog.getSaveFileName(self, title, suggested, ";;".join(filters))
        if path and not os.path.splitext(path)[1]:
            path += mgt_format.MGT_EXTENSION if "*.mgt" in str(chosen) else ".json"
        return path

    def _write_project_file(self, out_path, image_paths, image_ocr_data):
        """Write the combined project as JSON, or as a .mgt zip (JSON + inpaint layers) by the extension.

        Fonts are never written. Returns True when inpaint layers had to be left out.
        """
        name = os.path.basename(out_path)
        with self._busy(tr("Đang lưu"), tr("Đang lưu {0}...").format(name), len(image_paths)):
            layers = {path: get_clean_layer(path) for path in image_paths if get_clean_layer(path) is not None}
            if mgt_format.is_mgt_path(out_path):
                export_mgt(
                    image_paths, image_ocr_data, out_path, layers,
                    progress=self._busy_progress, run=self._run_background_call,
                )
                self._clean_unsaved.difference_update(image_paths)
                return False
            self._update_progress_popup(label=tr("Đang ghi {0}...").format(name), maximum=0)
            export_combined_project(image_paths, image_ocr_data, out_path)
            return bool(layers)

    def _load_clean_folder(self, paths):
        """Register inpaint layers from <folder>/inpaint/ (kept by older versions); a .mgt overrides them."""
        clear_all_clean_layers()
        self._clean_unsaved = set()
        for path in paths:
            file_path = mgt_format.layer_file_path(path)
            if os.path.isfile(file_path):
                layer = QImage(file_path)
                if not layer.isNull():
                    set_clean_layer(path, layer)

    def _apply_mgt_layers(self, archive, entries):
        """Use the layers of a .mgt for the open pages (pages it has none for lose theirs); returns how many."""
        applied = 0
        for index, path in enumerate(self.image_paths):
            layer = archive.layer_image(entries.get(path))
            if layer is None and get_clean_layer(path) is None:
                continue
            set_clean_layer(path, layer)
            self._clean_unsaved.discard(path)
            self.thumbnail_panel.replace_pixmap(index, load_pixmap(path))
            applied += layer is not None
        if self.image_path in self.image_paths:
            self.pixmap = load_pixmap(self.image_path)
            self._inpaint_cache = None
        return applied

    def unload_loaded_json(self):
        """Drop every text box and mask of the open pages, keeping only the images."""
        paths = [path for path in dict.fromkeys([*self.image_paths, self.image_path]) if path]
        loaded = [
            path for path in paths
            if (self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path))
        ]
        if not loaded:
            self.show_toast(tr("Chưa có dữ liệu JSON nào đang nạp."), "#e67e22")
            return
        reply = QMessageBox.question(
            self, tr("Bỏ nạp JSON"),
            tr("Gỡ toàn bộ text box và mask của {0} trang, chỉ giữ lại ảnh?\n\nFile JSON trên đĩa không bị xóa, nhưng nếu bạn Lưu JSON ngay sau đó thì nó sẽ bị ghi đè bằng dữ liệu rỗng. Có thể hoàn tác bằng Ctrl+Z.").format(len(loaded)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if self.mask_edit_mode:
            self._discard_mask_edit_session()
        self.save_undo_pages(loaded)
        for path in paths:
            self.image_ocr_data[path] = []
        self.ocr_blocks = self.image_ocr_data.get(self.image_path, []) if self.image_path else []
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []
        self._pdf_project_sources = {}
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã bỏ nạp JSON: gỡ dữ liệu của {0} trang").format(len(loaded)), "#3498db")

    def load_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Nhập text từ file"), "",
            "Project (*.json *.mgt);;JSON (*.json);;MangaText + inpaint (*.mgt)",
        )
        if not path:
            return
        try:
            if mgt_format.is_mgt_path(path):
                with self._busy(tr("Đang nạp project"), tr("Đang đọc {0}...").format(os.path.basename(path))):
                    self._load_mgt_project(path)
                return
            # ── Case 1: Combined multi-page project ───────────────────────────
            if is_combined_project(path):
                if not self.image_paths:
                    QMessageBox.warning(
                        self, tr("Chú ý"),
                        tr("Bạn cần mở folder ảnh trước khi load project tổng hợp.")
                    )
                    return
                self.save_undo()
                with self._busy(tr("Đang nạp project"), tr("Đang đọc {0}...").format(os.path.basename(path))):
                    loaded = load_combined_project(path, self.image_paths)
                matched = len(loaded)
                self.leading_overflow_pages = []
                self.trailing_overflow_pages = []

                # Reset all existing page data, then apply newly loaded data.
                self.image_ocr_data = {img_path: [] for img_path in self.image_paths}
                for img_path, blocks in loaded.items():
                    self.image_ocr_data[img_path] = blocks

                # Refresh current page (clear view too if this page has no loaded blocks).
                if self.image_path:
                    self.ocr_blocks = self.image_ocr_data.get(self.image_path, [])
                    self.block_list_panel.update_blocks(self.ocr_blocks)
                    self.update_display()

                self.show_toast(
                    tr("✅ Đã load {0}/{1} trang từ project tổng hợp").format(matched, len(self.image_paths))
                )
                self._report_missing_fonts(block for blocks in loaded.values() for block in blocks)

            # ── Case 2: Single-page project ───────────────────────────────────
            else:
                self.save_undo()
                self.leading_overflow_pages = []
                self.trailing_overflow_pages = []
                target_size = (
                    (self.pixmap.width(), self.pixmap.height()) if self.pixmap else None
                )
                self.ocr_blocks = load_project_file(path, target_size=target_size)
                # Determine which image this JSON belongs to (strip .json)
                inferred_path = os.path.splitext(path)[0]
                if os.path.exists(inferred_path):
                    self.image_path = inferred_path
                    self.pixmap = load_pixmap(inferred_path)
                    self.zoom_factor = 1.0
                    self._center_image_on_next_display = True
                    self._base_center_pad_x = 0.0
                    self._base_center_pad_y = 0.0
                else:
                    # JSON not co-located with an image — just apply to current page
                    pass
                # Store in multi-page dict if applicable
                if self.image_path:
                    self.image_ocr_data[self.image_path] = self.ocr_blocks
                self.block_list_panel.update_blocks(self.ocr_blocks)
                self.update_display()
                self._report_missing_fonts(self.ocr_blocks)
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi"), str(e))

    def _load_mgt_project(self, path):
        """Text boxes from the .mgt's project.json plus its inpaint layers for the open pages."""
        if not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn cần mở folder ảnh trước khi load file .mgt."))
            return
        blocks_by_path, entries, archive = load_mgt(path, self.image_paths)
        self.save_undo()
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []
        self.image_ocr_data = {img_path: [] for img_path in self.image_paths}
        for img_path, blocks in blocks_by_path.items():
            self.image_ocr_data[img_path] = blocks
        if self.image_path:
            self.ocr_blocks = self.image_ocr_data.get(self.image_path, [])
            self.block_list_panel.update_blocks(self.ocr_blocks)
        layer_count = self._apply_mgt_layers(archive, entries)
        self.update_display()
        self.show_toast(
            tr("✅ Đã load {0}/{1} trang từ {2} ({3} lớp inpaint)").format(len(blocks_by_path), len(self.image_paths), os.path.basename(path), layer_count)
        )
        self._report_missing_fonts(block for blocks in blocks_by_path.values() for block in blocks)

    def _render_flat_image(self, path, blocks):
        """Render a flattened image with masking + textboxes for the given path/blocks.

        Drawn 1:1 with the same renderer as the screen at 100% zoom, whatever the zoom or display scaling of the window.
        """
        pixmap = load_pixmap(path)
        if pixmap.isNull():
            return None

        saved = (
            self.ocr_blocks, self.pixmap, self.image_path, self._inpaint_cache,
            self.zoom_factor, self._device_ratio, self._exact_raster,
        )
        self.ocr_blocks = blocks
        self.pixmap = pixmap
        self.image_path = path
        self._inpaint_cache = None
        self.zoom_factor, self._device_ratio, self._exact_raster = 1.0, 1.0, True
        try:
            image = pixmap.copy()
            painter = QPainter(image)
            painter.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                | QPainter.RenderHint.SmoothPixmapTransform
            )
            try:
                drawn_masks = set()
                for block in blocks:
                    if self.show_masking:
                        self._draw_block_mask(painter, block, drawn_masks)
                    self._draw_text_block(painter, block, show_selection=False)
            finally:
                painter.end()
        finally:
            (
                self.ocr_blocks, self.pixmap, self.image_path, self._inpaint_cache,
                self.zoom_factor, self._device_ratio, self._exact_raster,
            ) = saved
        return image

    def export_combined_project_action(self):
        """Merge all per-page JSON + TXT into a single combined project file."""
        if not self.image_paths:
            QMessageBox.warning(self, tr("Chú ý"), tr("Bạn cần mở folder ảnh trước khi xuất project tổng hợp."))
            return

        # Sync current page first
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self._assign_all_page_ids()

        # Default output name = folder name
        sample_image = self._first_real_image_path()
        folder = os.path.dirname(sample_image) if sample_image else os.getcwd()
        folder_name = os.path.basename(folder) or "project"
        out_json = self._ask_project_path(
            tr("Xuất Project Tổng Hợp"), os.path.join(folder, folder_name + mgt_format.MGT_EXTENSION)
        )
        if not out_json:
            return

        overflow_count = len(self.leading_overflow_pages) + len(self.trailing_overflow_pages)
        if overflow_count > 0:
            reply = QMessageBox.question(
                self,
                tr("Xuất Project Tổng Hợp"),
                tr("Hiện có {0} trang dữ liệu bị lệch ngoài phạm vi ảnh đang mở.\nKhi export, các trang bị lệch này sẽ bị loại bỏ khỏi file JSON/TXT tổng hợp.\n\nBạn có muốn tiếp tục không?").format(overflow_count),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        try:
            layers_dropped = self._write_project_file(out_json, self.image_paths, self.image_ocr_data)
            self.leading_overflow_pages = []
            self.trailing_overflow_pages = []
            if layers_dropped:
                self.show_toast(
                    tr("Đã xuất JSON nhưng KHÔNG gồm lớp inpaint - chọn đuôi .mgt để giữ lớp inpaint"),
                    "#e67e22",
                )
            else:
                self.show_toast(
                    tr("✅ Đã xuất {0} trang → {1}").format(len(self.image_paths), os.path.basename(out_json))
                )
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Xuất Project"), str(e))

    def open_print_dialog(self):
        """Print, or write a PDF of, the pages as shown: picture raster, masks and text vector."""
        if not self.image_paths and not self.image_path:
            QMessageBox.warning(self, tr("In / Xuất PDF"), tr("Bạn chưa mở ảnh nào."))
            return
        if self._inline_editor is not None and not self._inline_editor.is_closed():
            self._inline_editor.commit()
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        paths = list(self.image_paths) or [self.image_path]
        current = paths.index(self.image_path) if self.image_path in paths else 0
        PrintDialog(
            self, [(path, self.image_ocr_data.get(path, [])) for path in paths], current,
            self.show_masking and not self.image_only_mode,
            self.show_textboxes and not self.image_only_mode,
            parent=self,
        ).exec()
    def export_cbz_action(self):
        """Export all loaded pages as CBZ: the original pages plus the project JSON, or the rendered pages alone."""
        real_paths = [
            path for path in self.image_paths
            if path and not self._is_blank_project_page(path)
        ]
        if not real_paths:
            QMessageBox.warning(self, tr("Xuất CBZ"), tr("Không có trang ảnh nào để xuất."))
            return

        if self.image_path and self.image_path in self.image_ocr_data:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        cover_dialog = CbzCoverDialog(
            real_paths, self,
            os.path.dirname(self._opened_media_source_paths[0]) if self._opened_media_source_paths else "",
        )
        if cover_dialog.exec() != QDialog.DialogCode.Accepted:
            return
        cover_values = cover_dialog.values()
        cover_page_index = cover_values.get("cover_page_index")
        cover_image_path = cover_values.get("cover_image_path")
        render_images = bool(cover_values.get("render_images"))

        source_path = self._opened_media_source_paths[0] if self._opened_media_source_paths else real_paths[0]
        default_dir = os.path.dirname(source_path)
        archive_name = os.path.splitext(os.path.basename(source_path))[0] + ".cbz"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Xuất Manga thành CBZ"),
            os.path.join(default_dir, archive_name),
            "Comic Book ZIP (*.cbz)",
        )
        if not out_path:
            return
        if not out_path.lower().endswith(".cbz"):
            out_path += ".cbz"

        page_blocks = {path: self.image_ocr_data.get(path, []) for path in real_paths}
        try:
            total = len(real_paths) + (1 if cover_image_path else 0)
            with self._busy(tr("Đang xuất CBZ"), tr("Đang xuất {0} trang...").format(len(real_paths)), total):
                output = export_cbz(
                    real_paths,
                    page_blocks,
                    out_path,
                    cover_image_path=cover_image_path,
                    cover_page_index=cover_page_index,
                    render_page=self._render_flat_image if render_images else None,
                    progress=lambda done, count: self._busy_progress(done, count, tr("Đang xuất trang {0}/{1}...").format(done, count)),
                )
            self.show_toast(
                tr("Đã xuất {0} trang thành {1}").format(len(real_paths), os.path.basename(output)),
                "#2ecc71",
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("Lỗi Xuất CBZ"), str(exc))

    def export_flatten(self):
        """Export all images as flattened (translated) images into a subfolder."""
        if not self.image_paths:
            self.show_toast(tr("Không có ảnh nào để xuất!"), "#e74c3c")
            return

        # Save current page data
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        # Determine output folder
        sample_image = self._first_real_image_path()
        base_dir = os.path.dirname(sample_image) if sample_image else os.getcwd()
        out_dir = os.path.join(base_dir, "translated")
        os.makedirs(out_dir, exist_ok=True)

        exported = 0
        failed = []
        self._show_progress_popup(tr("Đang xuất ảnh"), tr("Đang xuất ảnh đã dịch..."), len(self.image_paths))
        for page_index, path in enumerate(self.image_paths):
            self._busy_progress(page_index, len(self.image_paths), tr("Đang xuất trang {0}/{1}...").format(page_index + 1, len(self.image_paths)))
            if self._is_blank_project_page(path):
                continue
            blocks = self.image_ocr_data.get(path, [])
            try:
                flat = self._render_flat_image(path, blocks)
                if flat is None:
                    continue
                name, ext = os.path.splitext(os.path.basename(path))
                out_path = os.path.join(out_dir, f"{name}_translated{ext}")
                lossy = ext.lower() in (".jpg", ".jpeg", ".webp")
                if not (flat.save(out_path, quality=100) if lossy else flat.save(out_path)):
                    raise IOError(tr("Không ghi được {0}").format(os.path.basename(out_path)))
                exported += 1
                self.show_toast(tr("Xuất {0}/{1}: {2}_translated{3}").format(exported, len(self.image_paths), name, ext), "#3498db")
                QApplication.processEvents()
            except Exception as e:
                failed.append((path, str(e)))
        self._close_progress_popup()

        if failed:
            msg = "\n".join(f"{os.path.basename(p)}: {e}" for p, e in failed)
            QMessageBox.warning(self, tr("Xuất gặp lỗi"), msg)
        else:
            self.show_toast(tr("Đã xuất {0} ảnh vào {1}").format(exported, out_dir), "#2ecc71")

    def import_translation(self):
        if not self.ocr_blocks:
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Chọn file bản dịch"), "", "Text (*.txt)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as file:
                lines = [line.strip() for line in file.readlines() if line.strip()]
            self.save_undo()
            for i, line in enumerate(lines[: len(self.ocr_blocks)]):
                if len(self.ocr_blocks[i].translations) < 1:
                    self.ocr_blocks[i].translations = [""]
                self.ocr_blocks[i].translations[0] = line
            self.block_list_panel.update_blocks(self.ocr_blocks)
            self.update_display()
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi"), str(e))

    def import_pdf_text(self):
        """Import embedded PDF OCR text into existing image text boxes after review."""
        if self._pdf_page_data:
            QMessageBox.information(
                self,
                tr("Import text từ PDF"),
                tr("Lệnh này dùng khi đang mở project ảnh. PDF đang mở đã có luồng text layer riêng."),
            )
            return
        image_paths = list(self.image_paths or ([self.image_path] if self.image_path else []))
        if not image_paths:
            QMessageBox.information(self, tr("Import text từ PDF"), tr("Hãy mở project ảnh trước."))
            return

        pdf_path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn PDF có text OCR"), "", "PDF (*.pdf)",
        )
        if not pdf_path:
            return
        try:
            pdf_pages = extract_pdf_text_pages(pdf_path)
            if len(pdf_pages) != len(image_paths):
                raise ValueError(
                    tr("Số trang không khớp: PDF có {0} trang, project ảnh có {1} trang.").format(len(pdf_pages), len(image_paths))
                )

            page_blocks = []
            image_page_info = []
            for path in image_paths:
                pixmap = self.pixmap if path == self.image_path and self.pixmap else load_pixmap(path)
                if pixmap.isNull():
                    raise ValueError(tr("Không đọc được ảnh trang: {0}").format(os.path.basename(path)))
                blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
                page_blocks.append(blocks)
                image_page_info.append({
                    "path": path,
                    "width": pixmap.width(),
                    "height": pixmap.height(),
                })

            records = build_pdf_text_import_records(pdf_pages, image_page_info, page_blocks)
            if not records:
                QMessageBox.information(
                    self, tr("Import text từ PDF"), tr("PDF không có text layer OCR có thể trích xuất."),
                )
                return
            dialog = PdfTextImportDialog(records, page_blocks, self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return

            values = dialog.values()
            changes = aggregate_pdf_text_import(values["rows"])
            if not changes:
                QMessageBox.information(self, tr("Import text từ PDF"), tr("Không có dòng nào được chọn để áp dụng."))
                return

            affected_paths = list(dict.fromkeys(change["page_path"] for change in changes))
            self.save_undo_pages(affected_paths)
            slot = int(values["slot"])
            created = 0
            for change in changes:
                path = change["page_path"]
                blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
                if change.get("new_rect") is None:
                    block = blocks[change["target_index"]]
                    set_block_slot_text(block, slot, change["text"])
                else:
                    # Unmasked text box for PDF text that has no matching box yet.
                    block = TextBlock(QRectF(change["new_rect"]), "")
                    style_block_from_pdf(block, change["font_px"], change["color"], change["flags"])
                    set_block_slot_text(block, slot, change["text"])
                    blocks.append(block)
                    created += 1
                self.image_ocr_data[path] = blocks
            if created:
                for path in affected_paths:
                    self._assign_page_ids(path)

            if self.image_path in affected_paths:
                self.ocr_blocks = self.image_ocr_data[self.image_path]
                self.block_list_panel.update_blocks(self.ocr_blocks)
                self._set_display_language(slot)
                self.update_display()
            created_note = tr(", tạo mới {0} textbox không mask").format(created) if created else ""
            self.show_toast(
                tr("Đã import text PDF vào {0} textbox trên {1} trang{2}.").format(len(changes), len(affected_paths), created_note),
                "#2ecc71",
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("Import text từ PDF"), str(exc))

    def open_json_sync_dialog(self):
        """Open the JSON project synchronization dialog."""
        dialog = JsonSyncWizardDialog(self)
        dialog.exec()

    @staticmethod
    def _review_model_setting_key(provider):
        suffixes = {
            "Gemini": "gemini",
            "OpenAI (Cloud GPT)": "openai_cloud",
            "OpenAI Compatible": "openai_compatible",
        }
        return f'ai_review_model_{suffixes.get(provider, "custom")}'

    def _gemini_models_for_api_key(self):
        """Models the saved API key can use (fetched once per key); static fallback if unavailable."""
        api_key = str(self.settings.value("gemini_api_key", "") or "").strip()
        if not api_key:
            return list(GEMINI_MODELS)
        cached = getattr(self, "_gemini_live_models", None)
        if cached and cached[0] == api_key:
            return list(cached[1])
        self._show_progress_popup("Gemini", tr("Đang tải danh sách model Gemini..."))
        try:
            models = self._run_background_call(lambda: fetch_gemini_models(api_key))
        except Exception as exc:
            print(f"[Gemini] Không tải được danh sách model: {type(exc).__name__}", flush=True)
            models = []
        finally:
            self._close_progress_popup()
        if not models:
            return list(GEMINI_MODELS)
        self._gemini_live_models = (api_key, list(models))
        return list(models)

    def _review_models_for_provider(self, provider):
        if provider == "Gemini":
            return self._gemini_models_for_api_key()
        if provider == "OpenAI (Cloud GPT)":
            return ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1", "gpt-5-mini"]
        if provider == "OpenAI Compatible":
            models = self._list_ollama_models()
            return models or ["gemma3"]
        return []

    def _initial_review_ai(self, models_for_provider):
        providers = ["Gemini", "OpenAI (Cloud GPT)", "OpenAI Compatible"]
        provider = str(self.settings.value("ai_review_provider", "") or "").strip()
        if provider not in providers:
            ribbon_provider = self.ribbon.provider_combo.currentText().strip()
            provider = ribbon_provider if ribbon_provider in providers else "Gemini"
        model = str(self.settings.value(self._review_model_setting_key(provider), "") or "").strip()
        models = models_for_provider(provider)
        if not model and models:
            preferred = [name for name in GEMINI_MODELS if name in models] if provider == "Gemini" else []
            model = (preferred or models)[0]
        return providers, provider, model

    def _create_review_translator(self, provider, model_name):
        if not self._ensure_provider_dependencies(provider):
            return None

        style = self.style_combo.currentText()
        try:
            if provider == "Gemini":
                api_key = str(self.settings.value("gemini_api_key", "") or "").strip()
                if not api_key:
                    api_key, accepted = QInputDialog.getText(
                        self,
                        "Gemini API Key",
                        tr("Nhập Google Gemini API key:\n(Lấy tại https://aistudio.google.com/apikey)"),
                    )
                    if not accepted or not api_key.strip():
                        return None
                    api_key = api_key.strip()
                    self.settings.setValue("gemini_api_key", api_key)
                translator = GeminiTranslator(
                    api_key=api_key,
                    style=style,
                    model_name=model_name or None,
                )
                translator.max_retries = 1
                translator.allow_model_fallback = False
                self._attach_key_usage(translator, provider, api_key)
            elif provider == "OpenAI (Cloud GPT)":
                api_key = str(self.settings.value("openai_cloud_api_key", "") or "").strip()
                if not api_key:
                    api_key, accepted = QInputDialog.getText(
                        self,
                        "OpenAI API Key",
                        tr("Nhập OpenAI API key (Cloud GPT):"),
                    )
                    if not accepted or not api_key.strip():
                        return None
                    api_key = api_key.strip()
                    self.settings.setValue("openai_cloud_api_key", api_key)
                translator = OpenAICompatibleTranslator(
                    api_key=api_key,
                    base_url="https://api.openai.com/v1",
                    model_name=model_name or "gpt-4o-mini",
                    style=style,
                )
                translator.max_retries = 1
                self._attach_key_usage(translator, provider, api_key)
            elif provider == "OpenAI Compatible":
                if not self._ensure_ollama_runtime(interactive=True):
                    return None
                available_models = self._list_ollama_models()
                if not available_models:
                    QMessageBox.warning(
                        self,
                        tr("Chưa có model Ollama"),
                        tr("Ollama đang chạy nhưng chưa có model nào.\nHãy tải model, ví dụ: ollama pull translategemma"),
                    )
                    return None
                resolved_model = self._resolve_available_model(model_name, available_models)
                translator = OpenAICompatibleTranslator(
                    api_key=str(self.settings.value("openai_api_key", "") or ""),
                    base_url="http://localhost:11434/v1",
                    model_name=resolved_model,
                    style=style,
                )
                translator.max_retries = 1
                model_name = resolved_model
            else:
                raise RuntimeError(tr("Provider AI không được hỗ trợ: {0}").format(provider))
        except Exception as exc:
            QMessageBox.critical(self, tr("Lỗi AI"), str(exc))
            return None

        self.settings.setValue("ai_review_provider", provider)
        self.settings.setValue(self._review_model_setting_key(provider), model_name)
        return translator

    def _attach_key_usage(self, translator, provider, api_key):
        store = getattr(self, "api_keys", None)
        if store is not None and api_key:
            translator.usage_callback = lambda **event: store.record_usage(provider, api_key, **event)

    def _complete_review_text(self, provider, translator, system_prompt, prompt):
        """One AI request for a review batch; counts it against the key in use."""
        if provider == "Gemini":
            return translator.generate_text(prompt)
        client = translator._get_client()
        callback = getattr(translator, "usage_callback", None)
        try:
            response = client.chat.completions.create(
                model=translator.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=3000,
            )
        except Exception as exc:
            if callback:
                callback(ok=False, rate_limited=is_rate_limit_error(exc), error=str(exc))
            raise
        if callback:
            callback(tokens=getattr(getattr(response, "usage", None), "total_tokens", 0) or 0)
        return response.choices[0].message.content or ""

    def _proofread_ai_batch(self, records, source_language, target_language, provider, translator):
        prompt = build_proofreading_prompt(records, source_language, target_language)
        if provider not in ("Gemini", "OpenAI (Cloud GPT)", "OpenAI Compatible"):
            raise RuntimeError(tr("Proofreading cần Gemini, OpenAI Cloud, hoặc OpenAI Compatible/Ollama."))
        response_text = self._complete_review_text(
            provider,
            translator,
            "You proofread manga OCR and translations. Return only valid JSON matching the user's schema.",
            prompt,
        )
        return parse_proofreading_response(response_text, [record["id"] for record in records])

    def _translation_spellcheck_ai_batch(self, records, target_language, provider, translator):
        prompt = build_translation_spellcheck_prompt(records, target_language)
        if provider not in ("Gemini", "OpenAI (Cloud GPT)", "OpenAI Compatible"):
            raise RuntimeError(tr("Sửa chính tả cần Gemini, OpenAI Cloud, hoặc OpenAI Compatible/Ollama."))
        response_text = self._complete_review_text(
            provider,
            translator,
            "You correct translation spelling without retranslating. Return only valid JSON matching the user's schema.",
            prompt,
        )
        return parse_translation_spellcheck_response(
            response_text,
            [record["id"] for record in records],
        )

    def _build_translation_spellcheck_records(self, translation_index):
        records = []
        for page_number, (path, blocks) in enumerate(self._project_text_pages(), start=1):
            for block_number, block in enumerate(blocks, start=1):
                text = (
                    block.translations[translation_index]
                    if len(block.translations) > translation_index
                    else ""
                )
                if not text.strip():
                    continue
                records.append({
                    "id": len(records),
                    "block": block,
                    "page_path": path,
                    "page_label": f"{page_number}. {os.path.basename(path)}",
                    "block_number": block_number,
                    "translation_index": translation_index,
                    "before": text,
                })
        return records

    def open_translation_spellcheck(self):
        slot_label, accepted = QInputDialog.getItem(
            self,
            tr("AI sửa chính tả"),
            tr("Chọn cột cần kiểm tra:"),
            [tr("Dịch 1"), tr("Dịch 2")],
            self._active_translation_slot(),
            False,
        )
        if not accepted:
            return
        translation_index = 0 if untr(slot_label) == "Dịch 1" else 1
        records = self._build_translation_spellcheck_records(translation_index)
        if not records:
            self.show_toast(tr("{0} chưa có nội dung để kiểm tra.").format(slot_label), "#e67e22")
            return

        target_language = LANG_NAMES.get(self._get_target_lang(), self._get_target_lang())
        model_cache = {}

        def models_for_provider(provider):
            if provider not in model_cache:
                model_cache[provider] = self._review_models_for_provider(provider)
            return model_cache[provider]

        providers, initial_provider, initial_model = self._initial_review_ai(models_for_provider)
        review_session = {}

        def analyze_batch(batch, language, provider, model):
            session_key = (provider, model)
            if review_session.get("key") != session_key:
                translator = self._create_review_translator(provider, model)
                if translator is None:
                    raise RuntimeError(tr("Không thể khởi tạo AI đã chọn."))
                review_session.update(key=session_key, translator=translator)
            return self._run_background_call(
                lambda: self._translation_spellcheck_ai_batch(
                    batch,
                    language,
                    provider,
                    review_session["translator"],
                )
            )

        dialog = TranslationSpellcheckDialog(
            records,
            analyze_batch,
            slot_label,
            target_language,
            self,
            provider_options=providers,
            models_for_provider=models_for_provider,
            initial_provider=initial_provider,
            initial_model=initial_model,
            settings=self.settings,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        changes = dialog.values()
        if not changes:
            return
        affected_paths = list(dict.fromkeys(change["page_path"] for change in changes))
        self.save_undo_pages(affected_paths)
        for change in changes:
            block = change["block"]
            index = change["translation_index"]
            while len(block.translations) <= index:
                block.translations.append("")
            block.translations[index] = change["corrected"]
            block.html_text.pop(index + 1, None)

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self._set_display_language(translation_index + 1)
        self.update_display()
        self.show_toast(
            tr("Đã sửa chính tả {0} dòng trong {1}.").format(len(changes), slot_label),
            "#2ecc71",
        )

    def _build_proofreading_records(self):
        paths = [path for path in self.image_paths if path]
        if self.image_path and self.image_path not in paths:
            paths.append(self.image_path)
        records = []
        for page_number, path in enumerate(paths, start=1):
            blocks = self.ocr_blocks if path == self.image_path else self.image_ocr_data.get(path, [])
            for block_number, block in enumerate(blocks, start=1):
                records.append({
                    "id": len(records),
                    "block": block,
                    "page_path": path,
                    "page_number": page_number,
                    "block_number": block_number,
                    "original": block.text or "",
                    "translation_1": block.translations[0] if len(block.translations) > 0 else "",
                    "translation_2": block.translations[1] if len(block.translations) > 1 else "",
                })
        return paths, records

    def open_proofreading(self):
        """Cross-check OCR and both translations for a chosen range of pages."""
        paths, records = self._build_proofreading_records()
        if not records:
            self.show_toast(tr("Chưa có text box để proofreading."), "#e67e22")
            return

        source_language = LANG_NAMES.get(self._get_source_lang(), self._get_source_lang())
        target_language = LANG_NAMES.get(self._get_target_lang(), self._get_target_lang())
        current_page = paths.index(self.image_path) + 1 if self.image_path in paths else 1

        model_cache = {}

        def models_for_provider(provider):
            if provider not in model_cache:
                model_cache[provider] = self._review_models_for_provider(provider)
            return model_cache[provider]

        providers, initial_provider, initial_model = self._initial_review_ai(models_for_provider)
        review_session = {}

        def analyze_batch(batch, source, target, provider, model):
            session_key = (provider, model)
            if review_session.get("key") != session_key:
                translator = self._create_review_translator(provider, model)
                if translator is None:
                    raise RuntimeError(tr("Không thể khởi tạo AI đã chọn."))
                review_session.update(key=session_key, translator=translator)
            return self._run_background_call(
                lambda: self._proofread_ai_batch(
                    batch,
                    source,
                    target,
                    provider,
                    review_session["translator"],
                )
            )

        dialog = ProofreadingDialog(
            records,
            analyze_batch,
            source_language,
            target_language,
            self,
            provider_options=providers,
            models_for_provider=models_for_provider,
            initial_provider=initial_provider,
            initial_model=initial_model,
            page_count=len(paths),
            settings=self.settings,
            initial_page=current_page,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        changes = dialog.values()
        if not changes:
            return
        self.save_undo_pages(list(dict.fromkeys(change["page_path"] for change in changes)))
        for change in changes:
            block = change["block"]
            if change["fix_original"]:
                corrected = change["corrected_original"].strip()
                if corrected:
                    block.text = corrected
                    block.html_text.pop(0, None)
            target_index = change["target_translation_index"]
            best_translation = change["best_translation"].strip()
            if best_translation:
                while len(block.translations) <= target_index:
                    block.translations.append("")
                block.translations[target_index] = best_translation
                block.html_text.pop(target_index + 1, None)

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã áp dụng AI proofreading cho {0} box.").format(len(changes)), "#2ecc71")

    def _ensure_translator(self):
        """Ensure translator is initialized based on selected provider."""
        if self.translator:
            return True
        from PyQt6.QtWidgets import QInputDialog
        provider = self.ribbon.provider_combo.currentText()
        model_name = self.ribbon.model_combo.currentText().strip()
        style = self.style_combo.currentText()

        if not self._ensure_provider_dependencies(provider):
            return False

        if provider == "OpenAI (Cloud GPT)":
            api_key = (self.settings.value("openai_cloud_api_key", "") or "").strip()
            if not api_key:
                api_key, ok = QInputDialog.getText(
                    self,
                    "OpenAI API Key",
                    tr("Nhập OpenAI API key (Cloud GPT):"),
                )
                if not ok or not api_key.strip():
                    return False
                api_key = api_key.strip()
                self.settings.setValue("openai_cloud_api_key", api_key)
            saved = self.settings.value("openai_cloud_api_keys", [], type=list) or []
            saved = [k for k in saved if isinstance(k, str) and k.strip()]
            if api_key in saved:
                saved.remove(api_key)
            saved.insert(0, api_key)
            self.settings.setValue("openai_cloud_api_keys", saved[:20])
            try:
                self.translator = OpenAICompatibleTranslator(
                    api_key=api_key,
                    base_url="https://api.openai.com/v1",
                    model_name=model_name or "gpt-4o-mini",
                    style=style,
                )
                self.translator.max_retries = 1
                self._attach_key_usage(self.translator, provider, api_key)
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False

        if provider == "OpenAI Compatible":
            base_url = "http://localhost:11434/v1"
            if self._is_local_ollama_url(base_url):
                if not self._ensure_ollama_runtime(interactive=True):
                    return False
                available_models = self._list_ollama_models()
                if not available_models:
                    QMessageBox.warning(
                        self,
                        tr("Chưa có model Ollama"),
                        tr("Ollama đang chạy nhưng chưa có model nào.\nHãy tải model, ví dụ: ollama pull translategemma"),
                    )
                    return False
                resolved_model = self._resolve_available_model(model_name, available_models)
                if resolved_model != model_name:
                    model_name = resolved_model
                    self.ribbon.model_combo.blockSignals(True)
                    self.ribbon.model_combo.setCurrentText(model_name)
                    self.ribbon.model_combo.blockSignals(False)
                    self.show_toast(tr("Đã chọn model Ollama: {0}").format(model_name), "#3498db")
            # For OpenAI official, need API key; for Ollama/LM Studio, key is optional
            api_key = self.settings.value("openai_api_key", "")
            if "openai.com" in base_url and not api_key:
                api_key, ok = QInputDialog.getText(
                    self, "OpenAI API Key",
                    tr("Nhập OpenAI API key:"),
                )
                if not ok or not api_key.strip():
                    return False
                api_key = api_key.strip()
                self.settings.setValue("openai_api_key", api_key)
            try:
                self.translator = OpenAICompatibleTranslator(
                    api_key=api_key, base_url=base_url,
                    model_name=model_name or "gemma3", style=style,
                )
                self.translator.max_retries = 1
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False
        elif provider == "Gemini":
            api_key = (self.settings.value("gemini_api_key", "") or "").strip()
            if not api_key:
                api_key, ok = QInputDialog.getText(
                    self, "Gemini API Key",
                    tr("Nhập Google Gemini API key:\n(Lấy tại https://aistudio.google.com/apikey)"),
                )
                if not ok or not api_key.strip():
                    return False
                api_key = api_key.strip()
                self.settings.setValue("gemini_api_key", api_key)
            saved = self.settings.value("gemini_api_keys", [], type=list) or []
            saved = [k for k in saved if isinstance(k, str) and k.strip()]
            if api_key in saved:
                saved.remove(api_key)
            saved.insert(0, api_key)
            self.settings.setValue("gemini_api_keys", saved[:20])
            try:
                self.translator = GeminiTranslator(
                    api_key=api_key, style=style,
                    model_name=model_name if model_name else None,
                )
                self.translator.max_retries = 1
                self._attach_key_usage(self.translator, provider, api_key)
                self.translator.allow_model_fallback = False
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                self.settings.remove("gemini_api_key")
                return False
        elif provider == "Google (Deep Translator)":
            try:
                self.translator = ExternalSimpleTranslator(backend="google")
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False
        elif provider == "Bing (translators)":
            try:
                self.translator = ExternalSimpleTranslator(backend="bing")
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False
        elif provider == "Baidu (translators)":
            try:
                self.translator = ExternalSimpleTranslator(backend="baidu")
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False
        elif provider == "Helsinki-NLP (HF)":
            try:
                hf_model = model_name or "Helsinki-NLP/opus-mt-ja-en"
                self.translator = ExternalSimpleTranslator(backend="hf", model_name=hf_model)
                return True
            except Exception as e:
                QMessageBox.critical(self, tr("Lỗi Translator"), str(e))
                return False
        else:
            QMessageBox.warning(self, tr("Provider không hợp lệ"), tr("Provider chưa được hỗ trợ: {0}").format(provider))
            return False

    def open_api_key_manager(self):
        self.api_keys.flush()
        dialog = ApiKeyManagerDialog(self)
        dialog.exec()
        # Translator must be recreated when key pool/active key changes.
        self.translator = None

    def _load_custom_fonts_from_resources(self):
        register_builtin_fonts()
        families = load_user_fonts(self.runtime_layout.get("fonts_dir"))
        if families:
            self.show_toast(tr("Đã nạp {0} font của bạn").format(len(set(families))), "#3498db")

    def import_fonts_action(self):
        """Tools > Import font: copy font files into the user's own font folder and use them straight away."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Nhập font"), "",
            "Font (" + " ".join("*" + extension for extension in USER_FONT_EXTENSIONS) + ")",
        )
        if not paths:
            return
        families, rejected = import_fonts(paths, self.runtime_layout.get("fonts_dir"))
        if rejected:
            QMessageBox.warning(self, tr("Nhập font"), tr("Không đọc được:\n") + "\n".join(rejected))
        if families:
            refresh_installed_families()
            self.update_display()
            self.show_toast(tr("✅ Đã nhập {0} font: {1}").format(len(set(families)), ', '.join(sorted(set(families))[:4])), "#2ecc71", 6000)

    def _report_missing_fonts(self, blocks):
        """Name the fonts a loaded project uses that this computer lacks; their text shows in a stand-in until imported."""
        missing = missing_font_families(blocks)
        if missing:
            shown = ", ".join(missing[:4]) + ("…" if len(missing) > 4 else "")
            self.show_toast(
                tr("⚠️ Thiếu font: {0}. Tạm hiển thị bằng {1}; dùng Công cụ > Nhập font để thêm font đó.").format(shown, default_font_family()),
                "#e67e22",
                9000,
            )

    def _provider_dependency_specs(self, provider):
        """Return [(module_name, pip_name)] for each provider."""
        specs = {
            "Gemini": [("google.generativeai", "google-generativeai")],
            "OpenAI (Cloud GPT)": [("openai", "openai")],
            "OpenAI Compatible": [("openai", "openai")],
            "Google (Deep Translator)": [("deep_translator", "deep-translator")],
            "Bing (translators)": [("translators", "translators")],
            "Baidu (translators)": [("translators", "translators")],
            "Helsinki-NLP (HF)": [
                ("transformers", "transformers"),
                ("sentencepiece", "sentencepiece"),
                ("huggingface_hub", "huggingface_hub"),
                ("hf_xet", "hf_xet"),
            ],
        }
        return specs.get(provider, [])

    def _core_dependency_specs(self):
        return [
            ("easyocr", "easyocr"),
            ("ultralytics", "ultralytics"),
            ("manga_ocr", "manga-ocr"),
            ("vietocr", "vietocr"),
            ("torch", "torch"),
            ("huggingface_hub", "huggingface_hub"),
        ]

    def _all_dependency_specs(self):
        merged = []
        seen = set()
        for module_name, pip_name in self._core_dependency_specs():
            if pip_name not in seen:
                merged.append((module_name, pip_name))
                seen.add(pip_name)
        for provider_name in PROVIDERS.keys():
            for module_name, pip_name in self._provider_dependency_specs(provider_name):
                if pip_name not in seen:
                    merged.append((module_name, pip_name))
                    seen.add(pip_name)
        return merged

    def _known_hf_models(self):
        return [
            "Helsinki-NLP/opus-mt-ja-en",
            "Helsinki-NLP/opus-mt-ja-vi",
            "Helsinki-NLP/opus-mt-en-vi",
            "Helsinki-NLP/opus-mt-vi-en",
        ]

    def _collect_missing_by_category(self):
        core_missing = []
        translator_missing = []

        for module_name, pip_name in self._core_dependency_specs():
            if not self._is_module_available(module_name) and pip_name not in core_missing:
                core_missing.append(pip_name)

        seen_translator = set()
        for provider_name in PROVIDERS.keys():
            for module_name, pip_name in self._provider_dependency_specs(provider_name):
                if not self._is_module_available(module_name) and pip_name not in seen_translator:
                    translator_missing.append(pip_name)
                    seen_translator.add(pip_name)

        # Avoid duplicate entries shown in both categories.
        translator_missing = [p for p in translator_missing if p not in core_missing]
        return core_missing, translator_missing

    def _is_module_available(self, module_name):
        return importlib.util.find_spec(module_name) is not None

    def _install_packages_runtime(self, packages):
        if not packages:
            return True
        cmd = [sys.executable, "-m", "pip", "install", *packages]
        try:
            self.show_toast(tr("Đang cài dependency: {0}").format(', '.join(packages)), "#3498db")
            QApplication.processEvents()
            completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if completed.returncode != 0:
                details = (completed.stderr or completed.stdout or "").strip()
                QMessageBox.critical(self, tr("Lỗi cài dependency"), details[-1500:] if details else tr("Cài package thất bại"))
                return False
            return True
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi cài dependency"), str(e))
            return False

    def _ensure_provider_dependencies(self, provider):
        missing = []
        for module_name, pip_name in self._provider_dependency_specs(provider):
            if not self._is_module_available(module_name):
                missing.append((module_name, pip_name))
        if not missing:
            return True

        package_list = []
        for _, pip_name in missing:
            if pip_name not in package_list:
                package_list.append(pip_name)

        reply = QMessageBox.question(
            self,
            tr("Thiếu dependency"),
            tr("Provider hiện tại đang thiếu package:\n")
            + "\n".join(f"- {pkg}" for pkg in package_list)
            + tr("\n\nBạn có muốn cài tự động ngay bây giờ không?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False

        if not self._install_packages_runtime(package_list):
            return False

        # Re-check after installation
        for module_name, _ in missing:
            if not self._is_module_available(module_name):
                QMessageBox.warning(
                    self,
                    tr("Dependency chưa sẵn sàng"),
                    tr("Module '{0}' chưa được nhận diện sau khi cài. Hãy thử mở lại ứng dụng.").format(module_name),
                )
                return False
        return True

    def _is_hf_model_cached(self, model_name):
        safe = model_name.replace("/", "--")
        cache_dir = os.path.join(self.runtime_layout.get("hf_hub_cache", ""), f"models--{safe}")
        return os.path.isdir(cache_dir)

    def _is_local_ollama_url(self, base_url):
        url = (base_url or "").strip().lower()
        return "localhost:11434" in url or "127.0.0.1:11434" in url

    def _is_ollama_cli_available(self):
        return shutil.which("ollama") is not None

    def _is_ollama_server_reachable(self):
        try:
            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2) as resp:
                return 200 <= int(resp.status) < 300
        except Exception:
            return False

    def request_gemini_models(self):
        """Fetch the live Gemini model list in the background; the combo updates when it arrives."""
        api_key = str(self.settings.value("gemini_api_key", "") or "").strip()
        if not api_key or getattr(self, "_gemini_models_loading", False):
            return
        self._gemini_models_loading = True

        def _worker():
            try:
                models = fetch_gemini_models(api_key)
            except Exception as exc:
                print(f"[Gemini] Không tải được danh sách model: {type(exc).__name__}", flush=True)
                models = []
            if models:
                self._gemini_live_models = (api_key, list(models))
            self._gemini_models_loading = False
            self.gemini_models_ready.emit(models)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_gemini_models(self, models):
        ribbon = getattr(self, "ribbon", None)
        if not models or ribbon is None or ribbon.provider_combo.currentText() != "Gemini":
            return
        combo = ribbon.model_combo
        current = combo.currentText().strip()
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(models)
        combo.setCurrentText(current if current else models[0])
        combo.blockSignals(False)

    def _list_ollama_models(self):
        """Return exact model IDs installed in the local Ollama runtime."""
        try:
            with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as resp:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            names = []
            for item in payload.get("models", []):
                if not isinstance(item, dict):
                    continue
                name = item.get("name") or item.get("model")
                if isinstance(name, str) and name.strip() and name not in names:
                    names.append(name.strip())
            return names
        except Exception:
            return []

    @staticmethod
    def _resolve_available_model(selected_model, available_models):
        """Resolve an exact or tag-less model name against installed Ollama IDs."""
        selected = str(selected_model or "").strip()
        if selected in available_models:
            return selected
        selected_base = selected.split(":", 1)[0]
        for model_name in available_models:
            if model_name.split(":", 1)[0] == selected_base and selected_base:
                return model_name
        return available_models[0] if available_models else ""

    def _install_ollama_windows(self):
        if platform.system().lower() != "windows":
            QMessageBox.information(
                self,
                "Auto-install Ollama",
                tr("Auto-install hiện chỉ bật sẵn cho Windows.\nLinux/macOS: hãy cài theo hướng dẫn tại https://ollama.com/download"),
            )
            return False
        if shutil.which("winget") is None:
            QMessageBox.warning(
                self,
                tr("Thiếu winget"),
                tr("Không tìm thấy winget để cài tự động Ollama.\nHãy cài thủ công từ https://ollama.com/download"),
            )
            return False
        try:
            self.show_toast(tr("Đang cài Ollama bằng winget..."), "#3498db")
            QApplication.processEvents()
            cmd = [
                "winget",
                "install",
                "-e",
                "--id",
                "Ollama.Ollama",
                "--accept-source-agreements",
                "--accept-package-agreements",
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if result.returncode != 0:
                details = (result.stderr or result.stdout or "").strip()
                QMessageBox.critical(
                    self,
                    tr("Cài Ollama thất bại"),
                    details[-1500:] if details else tr("winget install thất bại"),
                )
                return False
            return True
        except Exception as e:
            QMessageBox.critical(self, tr("Cài Ollama thất bại"), str(e))
            return False

    def _ensure_ollama_runtime(self, interactive=False):
        cli_ok = self._is_ollama_cli_available()
        server_ok = self._is_ollama_server_reachable()
        if cli_ok and server_ok:
            return True

        if interactive and not cli_ok:
            reply = QMessageBox.question(
                self,
                tr("Thiếu Ollama"),
                tr("Chưa phát hiện Ollama trên máy.\nBạn có muốn cài tự động ngay bây giờ không?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._install_ollama_windows():
                    return False
                cli_ok = self._is_ollama_cli_available()

        if interactive and cli_ok and not server_ok:
            QMessageBox.information(
                self,
                tr("Ollama chưa chạy"),
                tr("Đã phát hiện Ollama nhưng server chưa chạy trên cổng 11434.\nHãy chạy lệnh: ollama serve\nvà tải model: ollama pull gemma3"),
            )
            return False

        return cli_ok and server_ok

    def _ensure_hf_model_cached(self, model_name):
        if self._is_hf_model_cached(model_name):
            return True
        reply = QMessageBox.question(
            self,
            tr("Thiếu model Translator (HF)"),
            tr("Chưa tìm thấy model '{0}' trong thư mục local model.\nBạn có muốn tải model này ngay bây giờ không?").format(model_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.show_toast(tr("Đang tải model HF: {0}").format(model_name), "#3498db")
            QApplication.processEvents()
            temp_translator = ExternalSimpleTranslator(backend="hf", model_name=model_name)
            temp_translator.translate_batch(["テスト"], source="ja", target="en")
            return True
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi tải model HF"), str(e))
            return False

    def check_and_setup_ai_runtime(self):
        """Check/install dependencies and OCR/translator models for portable setup."""
        self.runtime_layout = ensure_runtime_directories()
        core_missing, translator_missing = self._collect_missing_by_category()
        missing_packages = core_missing + translator_missing

        dep_report = [tr("Kiểm tra dependency:")]
        dep_report.append("- OCR/Core: OK" if not core_missing else tr("- OCR/Core thiếu: ") + ", ".join(core_missing))
        dep_report.append("- Translator: OK" if not translator_missing else tr("- Translator thiếu: ") + ", ".join(translator_missing))

        if missing_packages:
            reply = QMessageBox.question(
                self,
                tr("Thiếu dependency"),
                "\n".join(dep_report)
                + tr("\n\nTổng package cần cài:\n")
                + "\n".join(f"- {pkg}" for pkg in missing_packages)
                + tr("\n\nBạn có muốn cài tự động ngay bây giờ không?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._install_packages_runtime(missing_packages):
                    return
            else:
                return
        else:
            QMessageBox.information(self, "Dependency", tr("OCR/Core và Translator dependency đều đã sẵn sàng."))

        status = self.ocr_manager.runtime_status()
        ocr_missing = []
        if not status.get("bubble_model"):
            ocr_missing.append("YOLO bubble model")
        if not status.get("easyocr_models"):
            ocr_missing.append("EasyOCR models")
        if not status.get("manga_ocr_model"):
            ocr_missing.append("MangaOCR model")

        if ocr_missing:
            reply = QMessageBox.question(
                self,
                tr("Thiếu model OCR"),
                tr("Thiếu các model OCR:\n")
                + "\n".join(f"- {name}" for name in ocr_missing)
                + tr("\n\nBạn có muốn tải/cài ngay bây giờ không?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    self.show_toast(tr("Đang tải model OCR..."), "#3498db")
                    QApplication.processEvents()
                    self.ocr_manager.ensure_models()
                except Exception as e:
                    QMessageBox.critical(self, tr("Lỗi tải model OCR"), str(e))
                    return
            else:
                return

        hf_candidates = self._known_hf_models()
        active_hf = self.ribbon.model_combo.currentText().strip()
        if active_hf and active_hf not in hf_candidates:
            hf_candidates.append(active_hf)

        missing_hf_models = [name for name in hf_candidates if not self._is_hf_model_cached(name)]
        if missing_hf_models:
            reply = QMessageBox.question(
                self,
                tr("Thiếu model Translator (HF)"),
                tr("Thiếu các model HF:\n")
                + "\n".join(f"- {name}" for name in missing_hf_models)
                + tr("\n\nBạn có muốn tải tất cả ngay bây giờ không?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                for model_name in missing_hf_models:
                    if not self._ensure_hf_model_cached(model_name):
                        return
            else:
                return

        ollama_cli = self._is_ollama_cli_available()
        ollama_server = self._is_ollama_server_reachable()
        ollama_lines = []
        ollama_lines.append(f"- Ollama CLI: {'OK' if ollama_cli else tr("Thiếu")}")
        ollama_lines.append(f"- Ollama server (localhost:11434): {'OK' if ollama_server else tr("Chưa chạy")}")

        if not ollama_cli:
            reply = QMessageBox.question(
                self,
                tr("Thiếu Ollama"),
                tr("Kiểm tra OpenAI Compatible (local) phát hiện:\n")
                + "\n".join(ollama_lines)
                + tr("\n\nBạn có muốn cài Ollama tự động không?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._install_ollama_windows():
                    return
                ollama_cli = self._is_ollama_cli_available()
                ollama_server = self._is_ollama_server_reachable()

        if ollama_cli and not ollama_server:
            QMessageBox.information(
                self,
                tr("Ollama chưa chạy"),
                tr("Ollama đã cài nhưng server chưa chạy.\nHãy chạy: ollama serve\nSau đó pull model ví dụ: ollama pull gemma3"),
            )

        info = (
            tr("Môi trường AI đã sẵn sàng.\n\nFonts: {0}\nModels: {1}\nCache: {2}\nOllama CLI: {3}\nOllama server: {4}").format(self.runtime_layout['fonts_dir'], self.runtime_layout['models_dir'], self.runtime_layout['cache_dir'], 'OK' if ollama_cli else 'Thiếu', 'OK' if ollama_server else 'Chưa chạy')
        )
        QMessageBox.information(self, "AI Runtime OK", info)

    def _get_source_lang(self):
        """Get source language from translate tab, or fall back to OCR lang."""
        idx = self.ribbon.trans_source_combo.currentIndex()
        items = self.ribbon._lang_items
        if idx > 0 and idx < len(items):
            return items[idx][1]
        # Auto: derive from OCR language combo
        lang_map = {
            "Tiếng Nhật": "ja", "Tiếng Anh": "en", "Tiếng Việt": "vi", "Tiếng Trung": "zh",
            "Tiếng Trung (ngang)": "zh", "Tiếng Trung (dọc phải→trái)": "zh",
        }
        return lang_map.get(untr(self.lang_combo.currentText()), "ja")

    def _get_target_lang(self):
        """Get target language from translate tab combo."""
        idx = self.ribbon.trans_target_combo.currentIndex()
        items = self.ribbon._target_items
        if idx < len(items):
            return items[idx][1]
        return "vi"

    def _active_translation_slot(self):
        """Return translation slot index based on current editing selection."""
        if hasattr(self, "block_list_panel") and hasattr(self.block_list_panel, "translation_index"):
            idx = int(self.block_list_panel.translation_index)
            if idx in (0, 1):
                return idx
        # Fallback to display language if list panel not available.
        return 1 if self.display_lang_index == 2 else 0

    def translate_current(self):
        """Translate all blocks on the current page using Gemini AI."""
        if not self.ocr_blocks:
            self.show_toast(tr("Không có text block nào để dịch!"), "#e74c3c")
            return
        if not self._ensure_translator():
            return
        self.save_undo()
        texts = [block.text for block in self.ocr_blocks]
        source = self._get_source_lang()
        target = self._get_target_lang()

        self.show_toast(tr("Đang dịch {0} blocks ({1}→{2})...").format(len(texts), source, target), "#3498db")
        QApplication.processEvents()

        try:
            # Update translator style if changed
            self.translator.custom_prompt = self._translation_prompt()
            self._show_progress_popup(
                "AI Translate",
                tr("Đang dịch {0} blocks ({1}→{2})...").format(len(texts), source, target),
            )
            if self._is_offline_translate_mode():
                translations = []
                for idx, text in enumerate(texts, start=1):
                    self._update_progress_popup(
                        idx - 1,
                        tr("Offline: dịch block {0}/{1}").format(idx, len(texts)),
                        len(texts),
                    )
                    out, _, _ = self._translate_texts_best_effort(
                        [text], source, target, f"current-block-{idx}"
                    )
                    translations.append(out[0] if out else text)
                self._update_progress_popup(len(texts), tr("Hoàn tất"), len(texts))
            else:
                translations = self.translator.translate_batch(
                    texts, source, target, self.context_memory
                )
            target_slot = self._active_translation_slot()
            for i, trans in enumerate(translations):
                while len(self.ocr_blocks[i].translations) <= target_slot:
                    self.ocr_blocks[i].translations.append("")
                self.ocr_blocks[i].translations[target_slot] = trans

            # Update context memory
            if self.image_path:
                page_name = os.path.basename(self.image_path)
                self.context_memory.update_from_translation(
                    {page_name: texts}, {page_name: translations}
                )

            # Fresh translations take the largest font size that stays inside the mask.
            self._fit_blocks_to_mask(self.ocr_blocks, (target_slot + 1,))

            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # Switch display to active translation slot.
            self._set_display_language(2 if target_slot == 1 else 1)
            self.show_toast(tr("Đã dịch xong {0} blocks!").format(len(translations)), "#2ecc71")
        except QuotaExceededError as e:
            QMessageBox.warning(
                self, tr("Hết Quota"),
                tr("{0}\n\nGợi ý:\n- Chờ quota reset (thường 1 phút hoặc 1 ngày)\n- Chuyển sang provider 'OpenAI Compatible' với Ollama (miễn phí, chạy local)\n- Dùng API key trả phí").format(e)
            )
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi Dịch"), str(e))
        finally:
            self._close_progress_popup()

    def _run_translation_request(self, texts, source, target):
        """Run one translation request; fallback to translator chunking on token overflow."""
        if hasattr(self.translator, "_batch_internal"):
            try:
                return self._run_background_call(
                    lambda: self.translator._batch_internal(texts, source, target, self.context_memory)
                )
            except Exception as e:
                err = str(e).lower()
                if any(hint in err for hint in TOKEN_OVERFLOW_HINTS):
                    print("[AI Translate] Prompt overflow -> fallback to translator auto-split", flush=True)
                    return self._run_background_call(
                        lambda: self.translator.translate_batch(texts, source, target, self.context_memory)
                    )
                raise
        return self._run_background_call(
            lambda: self.translator.translate_batch(texts, source, target, self.context_memory)
        )

    def _is_offline_translate_mode(self):
        """Offline providers should translate per block instead of merged batches."""
        provider = self.ribbon.provider_combo.currentText().strip()
        return provider in ("OpenAI Compatible", "Helsinki-NLP (HF)")

    def _translate_texts_best_effort(
        self, texts, source, target, label="chunk", retry_partial=True, retryable=None
    ):
        """Translate safely, retrying missing items once without positional guessing.

        With retry_partial=False, indexes worth retrying later are appended to `retryable`.
        """
        if not texts:
            return [], [], []

        def _retry_failed(kept, failed, errors):
            failed_indexes = [index for index, is_failed in enumerate(failed) if is_failed]
            if not retry_partial or not failed_indexes:
                if retryable is not None:
                    retryable.extend(failed_indexes)
                return kept, failed, errors
            retry_texts = [texts[index] for index in failed_indexes]
            print(
                f"[AI Translate] {label}: retry {len(retry_texts)} failed item(s)",
                flush=True,
            )
            retry_translations, retry_failed, retry_errors = MangaEditorPro._translate_texts_best_effort(
                self,
                retry_texts,
                source,
                target,
                f"{label}-retry",
                retry_partial=False,
            )
            for retry_index, original_index in enumerate(failed_indexes):
                if not retry_failed[retry_index]:
                    kept[original_index] = retry_translations[retry_index]
                    failed[original_index] = False
            if not any(failed):
                return kept, failed, []
            return kept, failed, errors + retry_errors

        try:
            translated = self._run_translation_request(texts, source, target)
            if len(translated) != len(texts):
                errors = [
                    f"{label}: partial 0/{len(texts)} "
                    f"(received {len(translated)} without IDs; discarded)"
                ]
                print(
                    f"[AI Translate] {label}: mismatch {len(translated)}/{len(texts)} "
                    "without IDs -> discard ambiguous response",
                    flush=True,
                )
                return _retry_failed(list(texts), [True] * len(texts), errors)
            return translated, [False] * len(texts), []
        except PartialTranslationsError as e:
            kept = list(texts)
            failed = [True] * len(texts)
            usable = 0
            if e.aligned:
                for i, translation in enumerate(e.translations[:len(texts)]):
                    if isinstance(translation, str):
                        kept[i] = translation
                        failed[i] = False
                        usable += 1
            msg = f"{label}: partial {usable}/{len(texts)}"
            if not e.aligned:
                msg += " (ambiguous order; discarded)"
            print(f"[AI Translate] {msg}", flush=True)
            return _retry_failed(kept, failed, [msg])
        except QuotaExceededError:
            raise
        except Exception as e:
            msg = str(e)
            lowered = msg.lower()
            # Hard quota/resource errors should stop quickly to avoid spamming requests.
            if "quota" in lowered or "429" in lowered or "resource exhausted" in lowered:
                raise QuotaExceededError(msg)
            print(f"[AI Translate] Skip failed {label} (keep original): {msg}", flush=True)
            return list(texts), [True] * len(texts), [f"{label}: {msg}"]

    def _build_translation_batches(self, pages_with_data, source, target, max_prompt_tokens):
        """Build token-budgeted batches across multiple pages."""
        batches = []
        current = {"segments": [], "texts": []}

        def _flush_current():
            if not current["segments"]:
                return
            page_paths = []
            for seg in current["segments"]:
                if seg["path"] not in page_paths:
                    page_paths.append(seg["path"])
            batches.append({
                "segments": list(current["segments"]),
                "texts": list(current["texts"]),
                "page_paths": page_paths,
                "est_tokens": _estimate_prompt_tokens(
                    current["texts"],
                    source,
                    target,
                    self.translator.custom_prompt,
                    self.context_memory,
                ),
            })
            current["segments"].clear()
            current["texts"].clear()

        for path, blocks in pages_with_data:
            texts = [block.text for block in blocks]
            if not texts:
                continue

            start = 0
            while start < len(texts):
                end = start + 1
                chunk = [texts[start]]

                while end <= len(texts):
                    est = _estimate_prompt_tokens(
                        chunk,
                        source,
                        target,
                        self.translator.custom_prompt,
                        self.context_memory,
                    )
                    if est > max_prompt_tokens and len(chunk) > 1:
                        chunk.pop()
                        end -= 1
                        break
                    if end == len(texts):
                        break
                    chunk.append(texts[end])
                    end += 1

                candidate_texts = current["texts"] + chunk
                candidate_tokens = _estimate_prompt_tokens(
                    candidate_texts,
                    source,
                    target,
                    self.translator.custom_prompt,
                    self.context_memory,
                )

                if current["texts"] and candidate_tokens > max_prompt_tokens:
                    _flush_current()

                current["segments"].append({
                    "path": path,
                    "blocks": blocks,
                    "start": start,
                    "end": end,
                    "texts": chunk,
                })
                current["texts"].extend(chunk)
                start = end

        _flush_current()
        return batches

    def _plan_translation_batches(self, pages_with_data, source, target):
        """Return (batches, max_prompt_tokens); offline mode plans one request per block."""
        if self._is_offline_translate_mode():
            batches = []
            for path, blocks in pages_with_data:
                for idx, block in enumerate(blocks):
                    txt = block.text
                    if not txt or not txt.strip():
                        continue
                    batches.append({
                        "segments": [{
                            "path": path,
                            "blocks": blocks,
                            "start": idx,
                            "end": idx + 1,
                            "texts": [txt],
                        }],
                        "texts": [txt],
                        "page_paths": [path],
                        "est_tokens": 0,
                    })
            return batches, None
        max_prompt_tokens = int(self.settings.value("translate_max_prompt_tokens", DEFAULT_MAX_PROMPT_TOKENS))
        batches = self._build_translation_batches(
            pages_with_data, source, target, max_prompt_tokens
        )
        return batches, max_prompt_tokens

    def _translate_pages_batched(self, pages_with_data, source, target, progress_callback=None):
        """Translate pages in merged requests; missing items are retried together at the end."""
        batches, max_prompt_tokens = self._plan_translation_batches(
            pages_with_data, source, target
        )
        if not batches:
            return 0, 0

        total_blocks = sum(len(blocks) for _, blocks in pages_with_data)
        if self._is_offline_translate_mode():
            print(
                f"[AI Translate] Offline mode: per-block requests={len(batches)}, total_blocks={total_blocks}",
                flush=True,
            )
        else:
            print(
                f"[AI Translate] Planned {len(batches)} request(s), max_prompt_tokens={max_prompt_tokens}, total_blocks={total_blocks}",
                flush=True,
            )

        failure_logs = []
        target_slot = self._active_translation_slot()

        def _run_batches(run_batches, label, offset, total_requests, defer_retry):
            """Returns (failed_count, retry_blocks_by_path) for the given batches."""
            failed_count = 0
            retry_by_path = {}
            for local_idx, batch in enumerate(run_batches, start=1):
                req_idx = offset + local_idx
                if progress_callback:
                    progress_callback(req_idx - 1, total_requests, batch)
                sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:3])
                if len(batch["page_paths"]) > 3:
                    sample_pages += ", ..."
                print(
                    f"[AI Translate] Request {req_idx}/{total_requests} ({label}) | pages={len(batch['page_paths'])} | blocks={len(batch['texts'])} | est_tokens={batch['est_tokens']} | {sample_pages}",
                    flush=True,
                )

                retryable = [] if defer_retry else None
                translations, failed_flags, errors = self._translate_texts_best_effort(
                    batch["texts"], source, target, f"{label}-{req_idx}",
                    retry_partial=False, retryable=retryable,
                )
                retryable_set = set(retryable or ())
                # Errors for items queued for the final retry are reported only if that retry fails too.
                if errors and not retryable_set:
                    failure_logs.extend(errors)

                batch_failed = sum(1 for f in failed_flags if f)
                failed_count += batch_failed
                if batch_failed:
                    print(
                        f"[AI Translate] Request {req_idx} partial: failed_items={batch_failed}, translated_items={len(batch['texts']) - batch_failed}",
                        flush=True,
                    )

                cursor = 0
                page_texts = {}
                page_trans = {}
                for seg in batch["segments"]:
                    seg_len = seg["end"] - seg["start"]
                    seg_trans = translations[cursor:cursor + seg_len]
                    seg_failed = failed_flags[cursor:cursor + seg_len]
                    block_slice = seg["blocks"][seg["start"]:seg["end"]]
                    for offset_in_seg, (block, trans, failed_item) in enumerate(
                        zip(block_slice, seg_trans, seg_failed)
                    ):
                        if failed_item:
                            # Keep existing translation untouched on failed items.
                            if cursor + offset_in_seg in retryable_set:
                                retry_by_path.setdefault(seg["path"], []).append(block)
                            continue
                        while len(block.translations) <= target_slot:
                            block.translations.append("")
                        block.translations[target_slot] = trans
                    cursor += seg_len

                    page_name = os.path.basename(seg["path"])
                    for src_text, out_text, failed_item in zip(seg["texts"], seg_trans, seg_failed):
                        if failed_item:
                            continue
                        page_texts.setdefault(page_name, []).append(src_text)
                        page_trans.setdefault(page_name, []).append(out_text)

                if page_texts and page_trans:
                    self.context_memory.update_from_translation(page_texts, page_trans)

                if progress_callback:
                    progress_callback(req_idx, total_requests, batch)
            return failed_count, retry_by_path

        total_failed_items, retry_by_path = _run_batches(
            batches, "request", 0, len(batches), defer_retry=True
        )
        request_total = len(batches)

        retry_pages = list(retry_by_path.items())
        if retry_pages:
            retry_batches, _ = self._plan_translation_batches(retry_pages, source, target)
            retry_count = sum(len(blocks) for _, blocks in retry_pages)
            if retry_batches:
                print(
                    f"[AI Translate] Final retry: {retry_count} missing item(s) in {len(retry_batches)} request(s)",
                    flush=True,
                )
                request_total += len(retry_batches)
                retry_failed, _ = _run_batches(
                    retry_batches, "retry", len(batches), request_total, defer_retry=False
                )
                total_failed_items += retry_failed - retry_count

        for _, blocks in pages_with_data:
            self._fit_blocks_to_mask(blocks, (target_slot + 1,))

        if failure_logs:
            preview = "\n".join(failure_logs[:5])
            print(f"[AI Translate] Sample failures:\n{preview}", flush=True)

        return request_total, total_blocks, total_failed_items

    def translate_all(self):
        """Translate all pages using Gemini AI with context memory."""
        if not self.image_paths:
            self.show_toast(tr("Không có ảnh nào để dịch!"), "#e74c3c")
            return

        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        # Check which pages have OCR data
        pages_with_data = [
            (path, self.image_ocr_data.get(path, []))
            for path in self.image_paths
            if self.image_ocr_data.get(path)
        ]
        if not pages_with_data:
            self.show_toast(tr("Chưa có OCR data! Hãy chạy OCR trước."), "#e74c3c")
            return
        if not self._ensure_translator():
            return

        source = self._get_source_lang()
        target = self._get_target_lang()
        self.translator.custom_prompt = self._translation_prompt()

        total = len(pages_with_data)
        reply = QMessageBox.question(
            self, tr("Dịch tất cả"),
            tr("Dịch {0} trang ({1}→{2})?\n{3}").format(total, source, target, self._translation_summary()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.save_undo()

        total_blocks = sum(len(blocks) for _, blocks in pages_with_data)
        self.show_toast(
            tr("Đang dịch {0} blocks từ {1} trang ({2}→{3})...").format(total_blocks, total, source, target), "#3498db"
        )
        QApplication.processEvents()

        failed = []
        failed_items = 0
        try:
            planned_batches = self._build_translation_batches(
                pages_with_data,
                source,
                target,
                int(self.settings.value("translate_max_prompt_tokens", DEFAULT_MAX_PROMPT_TOKENS)),
            )
            self._show_progress_popup(
                "AI Translate",
                tr("Đang dịch {0} blocks từ {1} trang...").format(total_blocks, total),
                maximum=max(1, len(planned_batches)),
            )

            def _progress(done, total_req, batch):
                sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:2])
                if len(batch["page_paths"]) > 2:
                    sample_pages += ", ..."
                current_req = done if done >= total_req else done + 1
                self._update_progress_popup(
                    done,
                    tr("Đang dịch request {0}/{1} | {2}").format(current_req, total_req, sample_pages),
                    total_req,
                )

            request_count, _, failed_items = self._translate_pages_batched(
                pages_with_data,
                source,
                target,
                progress_callback=_progress,
            )
            print(
                f"[AI Translate] Completed with {request_count} request(s), failed_items={failed_items}",
                flush=True,
            )
        except QuotaExceededError as e:
            failed.append(("all", str(e)))
            QMessageBox.warning(
                self, tr("Hết Quota"),
                tr("{0}\n\nGợi ý: Chuyển sang 'OpenAI Compatible' hoặc chờ quota reset.").format(e)
            )
        except Exception as e:
            failed.append(("all", str(e)))

        # Refresh current page display
        if self.image_path and self.image_path in self.image_ocr_data:
            self.ocr_blocks = self.image_ocr_data[self.image_path]
            self.block_list_panel.update_blocks(self.ocr_blocks)
            self._set_display_language(2 if self._active_translation_slot() == 1 else 1)
            self.update_display()

        if failed:
            msg = "\n".join(f"{e}" for _, e in failed)
            QMessageBox.warning(self, tr("Dịch gặp lỗi"), msg)
        elif failed_items > 0:
            self.show_toast(
                tr("Dịch xong một phần: {0}/{1} blocks thành công").format(total_blocks - failed_items, total_blocks),
                "#f39c12",
            )
        else:
            self.show_toast(tr("Đã dịch xong {0} blocks / {1} trang!").format(total_blocks, total), "#2ecc71")
        self._close_progress_popup()

    def _ask_page_range(self, total_pages):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("Chọn khoảng trang"))
        layout = QVBoxLayout(dialog)
        form = QFormLayout()

        start_spin = QSpinBox(dialog)
        start_spin.setRange(1, total_pages)
        start_spin.setValue(1)
        end_spin = QSpinBox(dialog)
        end_spin.setRange(1, total_pages)
        end_spin.setValue(total_pages)

        form.addRow(tr("Từ trang:"), start_spin)
        form.addRow(tr("Đến trang:"), end_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        start_page = start_spin.value()
        end_page = end_spin.value()
        if start_page > end_page:
            start_page, end_page = end_page, start_page
        return start_page, end_page

    def translate_range(self):
        """Translate pages in a given range (start to end inclusive)."""
        if not self.image_paths:
            self.show_toast(tr("Không có ảnh nào để dịch!"), "#e74c3c")
            return
        
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        
        # Check which pages have OCR data
        pages_with_data = [
            (path, self.image_ocr_data.get(path, []))
            for path in self.image_paths
            if self.image_ocr_data.get(path)
        ]
        if not pages_with_data:
            self.show_toast(tr("Chưa có OCR data! Hãy chạy OCR trước."), "#e74c3c")
            return
        
        total_pages = len(self.image_paths)
        page_range = self._ask_page_range(total_pages)
        if not page_range:
            return
        start_page, end_page = page_range
        
        # Filter pages in range
        pages_in_range = [
            (path, blocks)
            for path, blocks in pages_with_data
            if self.image_paths.index(path) + 1 >= start_page and self.image_paths.index(path) + 1 <= end_page
        ]
        
        if not pages_in_range:
            self.show_toast(tr("Không có trang có OCR data trong khoảng {0}-{1}!").format(start_page, end_page), "#e74c3c")
            return
        
        if not self._ensure_translator():
            return
        
        source = self._get_source_lang()
        target = self._get_target_lang()
        self.translator.custom_prompt = self._translation_prompt()
        
        total = len(pages_in_range)
        reply = QMessageBox.question(
            self, tr("Dịch trang"),
            tr("Dịch trang {0}-{1} ({2} trang, {3}→{4})?\n{5}").format(start_page, end_page, total, source, target, self._translation_summary()),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        
        self.save_undo()

        total_blocks = sum(len(blocks) for _, blocks in pages_in_range)
        self.show_toast(
            tr("Đang dịch {0} blocks từ {1} trang ({2}→{3})...").format(total_blocks, total, source, target), "#3498db"
        )
        QApplication.processEvents()

        failed = []
        failed_items = 0
        try:
            planned_batches = self._build_translation_batches(
                pages_in_range,
                source,
                target,
                int(self.settings.value("translate_max_prompt_tokens", DEFAULT_MAX_PROMPT_TOKENS)),
            )
            self._show_progress_popup(
                "AI Translate",
                tr("Đang dịch {0} blocks từ trang {1}-{2}...").format(total_blocks, start_page, end_page),
                maximum=max(1, len(planned_batches)),
            )

            def _progress(done, total_req, batch):
                sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:2])
                if len(batch["page_paths"]) > 2:
                    sample_pages += ", ..."
                current_req = done if done >= total_req else done + 1
                self._update_progress_popup(
                    done,
                    tr("Đang dịch request {0}/{1} | {2}").format(current_req, total_req, sample_pages),
                    total_req,
                )

            request_count, _, failed_items = self._translate_pages_batched(
                pages_in_range,
                source,
                target,
                progress_callback=_progress,
            )
            print(
                f"[AI Translate] Range completed with {request_count} request(s), failed_items={failed_items}",
                flush=True,
            )
        except QuotaExceededError as e:
            failed.append(("all", str(e)))
            QMessageBox.warning(
                self, tr("Hết Quota"),
                tr("{0}\n\nGợi ý: Chuyển sang 'OpenAI Compatible' hoặc chờ quota reset.").format(e)
            )
        except Exception as e:
            failed.append(("all", str(e)))
        
        # Refresh current page display
        if self.image_path and self.image_path in self.image_ocr_data:
            self.ocr_blocks = self.image_ocr_data[self.image_path]
            self.block_list_panel.update_blocks(self.ocr_blocks)
            self._set_display_language(2 if self._active_translation_slot() == 1 else 1)
            self.update_display()
        
        if failed:
            msg = "\n".join(f"{e}" for _, e in failed)
            QMessageBox.warning(self, tr("Dịch gặp lỗi"), msg)
        elif failed_items > 0:
            self.show_toast(
                tr("Dịch xong một phần: {0}/{1} blocks thành công").format(total_blocks - failed_items, total_blocks),
                "#f39c12",
            )
        else:
            self.show_toast(tr("Đã dịch xong {0} blocks / {1} trang!").format(total_blocks, total), "#2ecc71")
        self._close_progress_popup()

    def _translation_prompt(self):
        """Instructions sent with every translation request: tone preset, the user's own prompt and the context file."""
        path = str(self.settings.value(translation_prompt.CONTEXT_FILE_KEY, "", type=str) or "")
        context = translation_prompt.read_context_file(path)[0] if path else ""
        if path and not context:
            self.show_toast(tr("Không đọc được file ngữ cảnh dịch, dịch không kèm ngữ cảnh"), "#e67e22")
        return translation_prompt.compose_prompt(
            STYLE_PRESETS.get(self.style_combo.currentText(), ""),
            self.settings.value(translation_prompt.CUSTOM_PROMPT_KEY, "", type=str),
            context,
        )

    def _translation_summary(self):
        """One line for the confirmation dialogs: which translation style, own prompt and context file apply."""
        parts = [tr("Style dịch: {0}").format(self.style_combo.currentText())]
        if str(self.settings.value(translation_prompt.CUSTOM_PROMPT_KEY, "", type=str) or "").strip():
            parts.append(tr("có prompt riêng"))
        path = str(self.settings.value(translation_prompt.CONTEXT_FILE_KEY, "", type=str) or "")
        if path:
            parts.append(tr("ngữ cảnh: {0}").format(os.path.basename(path)))
        return ", ".join(parts)

    def open_edit_dialog(self, block):
        dialog = EditBlockDialog(block, self, display_lang_index=self.display_lang_index)
        if dialog.exec():
            self.save_undo()
            new_text = dialog.text_edit.toPlainText()
            new_html = dialog.text_edit.toHtml()
            if self.display_lang_index == 1:
                while len(block.translations) < 1:
                    block.translations.append("")
                block.translations[0] = new_text
            elif self.display_lang_index == 2:
                while len(block.translations) < 2:
                    block.translations.append("")
                block.translations[1] = new_text
            else:
                block.text = new_text
            # Save rich text HTML
            if not hasattr(block, 'html_text'):
                block.html_text = {}
            block.html_text[self.display_lang_index] = new_html
            if self.display_lang_index == 1:
                while len(block.translations) < 1:
                    block.translations.append("")
                block.translations[0] = new_text
            elif self.display_lang_index == 2:
                while len(block.translations) < 2:
                    block.translations.append("")
                block.translations[1] = new_text
            else:
                block.text = new_text
            block.font_family = dialog.font_combo.currentFont().family() or block.font_family
            block.set_font_size(self.display_lang_index, dialog.size_spin.value())
            block.h_align = getattr(dialog.block, "h_align", getattr(block, "h_align", "center"))
            block.v_align = getattr(dialog.block, "v_align", getattr(block, "v_align", "center"))
            block.font_bold = bool(getattr(dialog.block, "font_bold", getattr(block, "font_bold", False)))
            block.font_italic = bool(getattr(dialog.block, "font_italic", getattr(block, "font_italic", False)))
            block.font_underline = bool(getattr(dialog.block, "font_underline", getattr(block, "font_underline", False)))
            block.warp_type = getattr(dialog.block, "warp_type", getattr(block, "warp_type", "none"))
            block.warp_amount = int(getattr(dialog.block, "warp_amount", getattr(block, "warp_amount", 0)))
            block.background_transparent = dialog.block.background_transparent
            block.background_color = dialog.block.background_color
            block.background_opacity = dialog.block.background_opacity
            block.shape = dialog.block.shape
            block.corner_radius = dialog.block.corner_radius
            block.text_color = dialog.block.text_color
            block.has_outline = dialog.check_out.isChecked()
            block.outline_color = dialog.block.outline_color
            block.outline_thickness = dialog.spin_out.value()
            block.has_glow = dialog.check_glow.isChecked()
            block.glow_color = dialog.block.glow_color
            block.glow_thickness = dialog.spin_glow_t.value()
            self.update_display()
            self.block_list_panel.update_blocks(self.ocr_blocks)

    def open_inline_editor(self, block):
        """Open an inline rich-text editor overlay on the canvas for the given block."""
        # Close any existing inline editor first
        if self._inline_editor is not None:
            self._inline_editor.commit()
            self._inline_editor = None

        editor = InlineTextEditor(self.canvas, block, self, self.display_lang_index)
        editor.editing_finished.connect(self._on_inline_editing_finished)
        editor.editing_cancelled.connect(self._on_inline_editing_cancelled)
        editor.content_changed.connect(self._schedule_inline_preview)
        self._inline_editor = editor
        # The canvas keeps drawing the box's text from the editor, so there is nothing to hide first.
        self.update_display()
        editor.begin_editing()
        editor.attach_toolbar(self._format_toolbar)

    def _on_inline_editing_finished(self, block, html):
        """Called when inline editor commits changes."""
        self.save_undo()
        editor = self._inline_editor
        slot = editor.display_lang_index if editor is not None else self.display_lang_index
        if not hasattr(block, 'html_text'):
            block.html_text = {}
        # Plain boxes stay plain, so they are drawn the way they were before the edit.
        if getattr(editor, "uses_rich_text", lambda: True)():
            block.html_text[slot] = html
        else:
            block.html_text.pop(slot, None)

        # Also update plain text for backward compatibility / export
        if editor:
            plain = editor.toPlainText()
            if slot == 1:
                while len(block.translations) < 1:
                    block.translations.append("")
                block.translations[0] = plain
            elif slot == 2:
                while len(block.translations) < 2:
                    block.translations.append("")
                block.translations[1] = plain
            else:
                block.text = plain

        self._inline_editor = None
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.update_display()
        self.block_list_panel.update_blocks(self.ocr_blocks)

    def _on_inline_editing_cancelled(self):
        """Called when inline editor is cancelled (Esc)."""
        self._inline_editor = None
        self.update_display()

    def split_selected(self):
        """Cut the single selected text box into two that keep sharing its mask."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if len(selected) != 1:
            self.show_toast(tr("Hãy chọn đúng 1 textbox để tách."), "#e67e22")
            return
        block = selected[0]
        dialog = SplitTextBoxDialog(block, self, read_right_to_left=self.read_right_to_left)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        self.save_undo()
        self._assign_page_ids()
        try:
            new_block = split_text_block(
                block, values["orientation"], values["first_side"], values["ratio"], values["slots"],
            )
        except ValueError as exc:
            QMessageBox.warning(self, tr("Tách textbox"), str(exc))
            return
        self.ocr_blocks.insert(self.ocr_blocks.index(block) + 1, new_block)
        block.selected = False
        new_block.selected = True
        self._assign_page_ids()
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks
        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã tách {0} thành {1} và {2}").format(block.textbox_id, block.textbox_id, new_block.textbox_id), "#2ecc71")

    def group_selected(self):
        selected = [block for block in self.ocr_blocks if block.selected]
        if len(selected) < 2:
            return
        self.save_undo()
        selected.sort(key=lambda block: (block.rect.y(), block.rect.x()))
        united = selected[0].rect
        for block in selected[1:]:
            united = united.united(block.rect)
        combined = " ".join(block.text for block in selected)
        # Keep the first box's styling and merge every text column, not just the original.
        new_block = TextBlock.from_dict(selected[0].to_dict())
        new_block.rect = QRectF(united)
        new_block.text = combined
        slot_count = max(len(block.translations) for block in selected)
        new_block.translations = [
            " ".join(
                (block.translations[slot] if slot < len(block.translations) else "") or block.text
                for block in selected
            )
            for slot in range(slot_count)
        ]
        new_block.html_text = {}
        new_block.mask_id = ""
        new_block.textbox_id = ""
        new_block.selected = True
        combined_masks = []
        combined_polygons = []
        for block in selected:
            combined_masks.extend(block.mask_rects)
            combined_polygons.extend(getattr(block, "mask_polygons", []) or [])
        new_block.mask_rects = combined_masks
        new_block.mask_polygons = combined_polygons
        for block in selected:
            self.ocr_blocks.remove(block)
        self.ocr_blocks.append(new_block)
        self._assign_page_ids()
        self.update_display()

    def _iter_blocks_with_scope(self, all_pages=False):
        if all_pages:
            if self.image_paths:
                for path in self.image_paths:
                    yield path, self.image_ocr_data.get(path, [])
            elif self.image_path:
                yield self.image_path, self.ocr_blocks
        elif self.image_path:
            yield self.image_path, self.ocr_blocks

    def fit_textboxes_to_mask(self, scope):
        """Fit selected/current/all textboxes inside their mask's safe interior."""
        scope = str(scope).lower()
        if scope not in {"selected", "current", "all"}:
            return

        planned_pages = []
        if scope == "selected":
            selected = [block for block in self.ocr_blocks if block.selected]
            if not selected:
                self.show_toast(tr("Hãy chọn ít nhất một textbox trước."), "#e67e22")
                return
            page_items = [(self.image_path, self.ocr_blocks, selected)]
        elif scope == "current":
            if not self.image_path:
                self.show_toast(tr("Chưa có trang hiện tại."), "#e67e22")
                return
            page_items = [(self.image_path, self.ocr_blocks, self.ocr_blocks)]
        else:
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            scope_paths = self.image_paths or ([self.image_path] if self.image_path else [])
            page_items = [
                (path, self.image_ocr_data.get(path, []), self.image_ocr_data.get(path, []))
                for path in scope_paths
                if not self._is_blank_project_page(path)
            ]

        total = sum(len(candidates) for _, _, candidates in page_items)
        completed = 0
        self.statusBar.showMessage(tr("Đang fit textbox và cỡ chữ..."), 30000)
        QApplication.processEvents()
        for path, blocks, candidates in page_items:
            fitted = []
            # Positions before fitting, so every box splits a shared mask from the same layout.
            seed_rects = {id(b): QRectF(b.rect) for b in blocks}
            for block in candidates:
                completed += 1
                self.statusBar.showMessage(tr("Đang fit textbox... {0}/{1}").format(completed, total), 30000)
                if completed == 1 or completed % 20 == 0:
                    QApplication.processEvents()
                plan = self._plan_mask_fit(block, blocks, seed_rects)
                if plan is not None:
                    new_rect, slot_sizes, html_updates = plan
                    changed_size = any(block.get_font_size(slot) != size for slot, size in slot_sizes.items())
                    if QRectF(block.rect) != new_rect or changed_size or html_updates:
                        fitted.append((block, new_rect, slot_sizes, html_updates))
            if fitted:
                planned_pages.append((path, blocks, fitted))

        if not planned_pages:
            self.statusBar.clearMessage()
            self.show_toast(tr("Không tìm thấy mask polygon/rect phù hợp để fit textbox."), "#e67e22")
            return

        if scope == "all":
            self.save_undo_pages([path for path, _, _ in planned_pages])
        else:
            self.save_undo()

        changed = 0
        for path, blocks, fitted in planned_pages:
            for block, new_rect, slot_sizes, html_updates in fitted:
                block.rect = QRectF(new_rect)
                for slot, size in slot_sizes.items():
                    block.set_font_size(slot, size)
                block.html_text.update(html_updates)
                changed += 1
            if path != self.image_path:
                self.image_ocr_data[path] = blocks
            elif path == self.image_path:
                self.ocr_blocks = blocks

        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        scope_label = {"selected": tr("các textbox đang chọn"), "current": tr("trang hiện tại"), "all": tr("tất cả trang")}[scope]
        self.statusBar.clearMessage()
        self.show_toast(tr("Đã fit {0} textbox theo vùng mask ({1}).").format(changed, scope_label), "#2ecc71")

    def _plan_mask_fit(self, block, blocks, seed_rects, slots=(0, 1, 2)):
        """(rect, {slot: font size}, {slot: html}) that fit the block inside its mask, or None without a usable mask."""
        sibling_rects = [seed_rects[id(peer)] for peer in mask_neighbors(block, blocks)]
        slot_sizes = {}
        safe_rect = fit_rect_inside_mask(
            block,
            font_size=max(block.get_font_size(slot) for slot in range(3)),
            sibling_rects=sibling_rects,
        )
        for slot in slots:
            text = block.text if slot == 0 else ((block.translations[slot - 1] if len(block.translations) >= slot else "") or block.text)
            if text.strip():
                slot_sizes[slot] = self._largest_fitting_font_size(block, slot, safe_rect)
        largest_size = max(slot_sizes.values(), default=block.get_font_size(self.display_lang_index))
        new_rect = None
        for _ in range(8):
            new_rect = fit_rect_inside_mask(block, font_size=largest_size, sibling_rects=sibling_rects)
            if new_rect is None or not new_rect.isValid() or new_rect.isEmpty():
                break
            updated_sizes = {
                slot: self._largest_fitting_font_size(block, slot, new_rect)
                for slot in slot_sizes
            }
            updated_largest = max(updated_sizes.values(), default=largest_size)
            slot_sizes = updated_sizes
            if updated_largest == largest_size:
                break
            largest_size = updated_largest
        if new_rect is None or not new_rect.isValid() or new_rect.isEmpty():
            return None
        html_updates = {}
        for slot, size in slot_sizes.items():
            current_html = getattr(block, "html_text", {}).get(slot)
            if current_html:
                resized_html = self._resize_html_text(block, slot, size)
                if resized_html != current_html:
                    html_updates[slot] = resized_html
        return new_rect, slot_sizes, html_updates

    def _fit_blocks_to_mask(self, blocks, slots, all_slots=False, only=None):
        """Fresh OCR/translation results get their textbox and font size fitted to the mask instead of a fixed default size."""
        seed_rects = {id(b): QRectF(b.rect) for b in blocks}
        for block in (blocks if only is None else only):
            if not (block.text or "").strip():
                continue
            plan = self._plan_mask_fit(block, blocks, seed_rects, slots)
            if plan is None:
                for slot in slots:
                    block.set_font_size(slot, self._largest_fitting_font_size(block, slot, QRectF(block.rect)))
            else:
                block.rect = QRectF(plan[0])
                for slot, size in plan[1].items():
                    block.set_font_size(slot, size)
                block.html_text.update(plan[2])
            if all_slots:
                block.font_size = block.get_font_size(slots[0])

    def _largest_fitting_font_size(self, block, slot, fitting_rect=None):
        safe_rect = fitting_rect
        if safe_rect is None:
            peers = mask_neighbors(block, self.ocr_blocks)
            safe_rect = fit_rect_inside_mask(
                block,
                font_size=block.get_font_size(slot),
                sibling_rects=[QRectF(peer.rect) for peer in peers],
            )
        if safe_rect is None or not safe_rect.isValid() or safe_rect.isEmpty():
            safe_rect = QRectF(block.rect)
        original_rect = QRectF(block.rect)
        block.rect = safe_rect
        low, high, best = 1, 500, 1
        try:
            while low <= high:
                candidate = (low + high) // 2
                doc = self._fit_text_document(block, slot, candidate)
                if doc.size().height() <= block.rect.height() and doc.size().width() <= block.rect.width():
                    best = candidate
                    low = candidate + 1
                else:
                    high = candidate - 1
        finally:
            block.rect = original_rect
        return best

    def _fit_text_document(self, block, slot, font_size):
        doc = QTextDocument()
        html = getattr(block, "html_text", {}).get(slot)
        if html:
            doc.setHtml(html)
        else:
            text = block.text if slot == 0 else ((block.translations[slot - 1] if len(block.translations) >= slot else "") or block.text)
            doc.setPlainText(text)
        font = QFont(self._effective_font_family(block.font_family), int(font_size))
        font.setBold(bool(getattr(block, "font_bold", False)))
        font.setItalic(bool(getattr(block, "font_italic", False)))
        font.setUnderline(bool(getattr(block, "font_underline", False)))
        doc.setDefaultFont(font)
        doc.setDocumentMargin(0)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        doc.setDefaultTextOption(option)
        doc.setTextWidth(max(1, block.rect.width() - 4))
        cursor = QTextCursor(doc)
        text_block = doc.begin()
        while text_block.isValid():
            fragment_iterator = text_block.begin()
            while not fragment_iterator.atEnd():
                fragment = fragment_iterator.fragment()
                cursor.setPosition(fragment.position())
                cursor.setPosition(fragment.position() + fragment.length(), QTextCursor.MoveMode.KeepAnchor)
                char_format = fragment.charFormat()
                char_format.setFontPointSize(float(font_size))
                cursor.setCharFormat(char_format)
                fragment_iterator += 1
            text_block = text_block.next()
        return doc

    def _resize_html_text(self, block, slot, font_size):
        html = getattr(block, "html_text", {}).get(slot)
        if not html:
            return html
        doc = QTextDocument()
        doc.setHtml(html)
        cursor = QTextCursor(doc)
        text_block = doc.begin()
        while text_block.isValid():
            fragment_iterator = text_block.begin()
            while not fragment_iterator.atEnd():
                fragment = fragment_iterator.fragment()
                cursor.setPosition(fragment.position())
                cursor.setPosition(fragment.position() + fragment.length(), QTextCursor.MoveMode.KeepAnchor)
                char_format = fragment.charFormat()
                char_format.setFontPointSize(float(font_size))
                cursor.setCharFormat(char_format)
                fragment_iterator += 1
            text_block = text_block.next()
        return doc.toHtml()

    def _ask_scope(self, title="Phạm vi"):
        reply = QMessageBox.question(
            self,
            title,
            tr("Áp dụng cho tất cả trang?\n(No = chỉ trang hiện tại)"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return None
        return reply == QMessageBox.StandardButton.Yes

    def find_text(self):
        self._open_find_replace_dialog(replace_mode=False)

    def replace_text(self):
        self._open_find_replace_dialog(replace_mode=True)

    def _open_find_replace_dialog(self, replace_mode=False):
        if self.find_replace_dialog is None:
            self.find_replace_dialog = FindReplaceDialog(self, replace_mode=replace_mode)
        self.find_replace_dialog.set_replace_mode(replace_mode)
        self.find_replace_dialog.show()
        self.find_replace_dialog.raise_()
        self.find_replace_dialog.activateWindow()

    def _fr_options(self):
        if not self.find_replace_dialog:
            return None
        opts = self.find_replace_dialog.get_options()
        opts["keyword"] = (opts.get("keyword") or "").strip()
        return opts

    def _fr_signature_from_options(self, opts):
        return (
            opts.get("keyword", ""),
            bool(opts.get("match_case")),
            bool(opts.get("whole_word")),
            bool(opts.get("use_regex")),
            bool(opts.get("all_pages")),
            opts.get("field", "Tất cả"),
        )

    def _fr_target_fields(self, block, field_name):
        fields = []
        if field_name in ("Tất cả", "Gốc"):
            fields.append(("text", None, block.text or ""))
        if field_name in ("Tất cả", "Dịch 1"):
            text = block.translations[0] if len(block.translations) > 0 else ""
            fields.append(("trans", 0, text))
        if field_name in ("Tất cả", "Dịch 2"):
            text = block.translations[1] if len(block.translations) > 1 else ""
            fields.append(("trans", 1, text))
        return fields

    def _fr_build_pattern(self, opts):
        keyword = opts.get("keyword", "")
        if not keyword:
            return None
        flags = 0 if opts.get("match_case") else re.IGNORECASE
        if opts.get("use_regex"):
            pattern = keyword
        else:
            pattern = re.escape(keyword)
        if opts.get("whole_word"):
            pattern = rf"\b{pattern}\b"
        return re.compile(pattern, flags)

    def _fr_collect_matches(self, opts):
        regex = self._fr_build_pattern(opts)
        if regex is None:
            return []
        matches = []
        for path, blocks in self._iter_blocks_with_scope(all_pages=opts.get("all_pages", False)):
            for block_idx, block in enumerate(blocks):
                for field_type, trans_idx, value in self._fr_target_fields(block, opts.get("field", "Tất cả")):
                    for m in regex.finditer(value or ""):
                        matches.append(
                            {
                                "path": path,
                                "block_idx": block_idx,
                                "field_type": field_type,
                                "trans_idx": trans_idx,
                                "start": m.start(),
                                "end": m.end(),
                            }
                        )
        return matches

    def _fr_focus_match(self, match):
        path = match["path"]
        block_idx = match["block_idx"]
        if path in self.image_paths:
            self.thumbnail_panel.select_image(self.image_paths.index(path))
        elif path == self.image_path:
            self.on_canvas_selection_changed(switch_to_edit=False)
        if 0 <= block_idx < len(self.ocr_blocks):
            self.block_list_panel.select_block(block_idx)

    def _fr_refresh_matches_if_needed(self, opts):
        signature = self._fr_signature_from_options(opts)
        if self._fr_signature == signature and self._fr_matches:
            return
        self._fr_matches = self._fr_collect_matches(opts)
        self._fr_cursor = -1
        self._fr_signature = signature

    def _fr_find_next(self, prev=False):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status(tr("Nhập từ/cụm từ cần tìm"), "#e67e22")
            return
        try:
            self._fr_refresh_matches_if_needed(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(tr("Regex không hợp lệ: {0}").format(e), "#e74c3c")
            return

        if not self._fr_matches:
            self.find_replace_dialog.set_status(tr("Không tìm thấy '{0}'").format(opts['keyword']), "#e74c3c")
            return

        if prev:
            if self._fr_cursor <= 0:
                if opts.get("wrap"):
                    self._fr_cursor = len(self._fr_matches) - 1
                else:
                    self.find_replace_dialog.set_status(tr("Đã tới kết quả đầu tiên"), "#e67e22")
                    return
            else:
                self._fr_cursor -= 1
        else:
            if self._fr_cursor >= len(self._fr_matches) - 1:
                if opts.get("wrap"):
                    self._fr_cursor = 0
                else:
                    self.find_replace_dialog.set_status(tr("Đã tới kết quả cuối cùng"), "#e67e22")
                    return
            else:
                self._fr_cursor += 1

        match = self._fr_matches[self._fr_cursor]
        self._fr_focus_match(match)
        self.find_replace_dialog.set_status(
            tr("Kết quả {0}/{1}").format(self._fr_cursor + 1, len(self._fr_matches)),
            "#3498db",
        )

    def _fr_count_matches(self):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status(tr("Nhập từ/cụm từ cần tìm"), "#e67e22")
            return
        try:
            matches = self._fr_collect_matches(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(tr("Regex không hợp lệ: {0}").format(e), "#e74c3c")
            return
        self._fr_matches = matches
        self._fr_cursor = -1
        self._fr_signature = self._fr_signature_from_options(opts)
        self.find_replace_dialog.set_status(tr("Tổng {0} kết quả").format(len(matches)), "#3498db")

    def _fr_apply_replace_to_match(self, match, opts):
        path = match["path"]
        block_idx = match["block_idx"]

        if path == self.image_path:
            blocks = self.ocr_blocks
        else:
            blocks = self.image_ocr_data.get(path, [])
        if not (0 <= block_idx < len(blocks)):
            return False

        block = blocks[block_idx]
        regex = self._fr_build_pattern(opts)
        if regex is None:
            return False
        replacement = opts.get("replacement", "")

        if match["field_type"] == "text":
            new_text, cnt = regex.subn(replacement, block.text, count=1)
            if cnt > 0:
                block.text = new_text
                return True
            return False

        idx = match.get("trans_idx")
        if idx is None:
            return False
        while len(block.translations) <= idx:
            block.translations.append("")
        new_text, cnt = regex.subn(replacement, block.translations[idx], count=1)
        if cnt > 0:
            block.translations[idx] = new_text
            return True
        return False

    def _fr_replace_current(self):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status(tr("Nhập từ/cụm từ cần tìm"), "#e67e22")
            return
        try:
            self._fr_refresh_matches_if_needed(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(tr("Regex không hợp lệ: {0}").format(e), "#e74c3c")
            return
        if not self._fr_matches:
            self.find_replace_dialog.set_status(tr("Không có kết quả để thay"), "#e74c3c")
            return
        if self._fr_cursor < 0:
            self._fr_cursor = 0

        self.save_undo()
        replaced = self._fr_apply_replace_to_match(self._fr_matches[self._fr_cursor], opts)
        if replaced:
            self.block_list_panel.update_blocks(self.ocr_blocks)
            self.update_display()
            self.find_replace_dialog.set_status(tr("Đã thay 1 mục"), "#2ecc71")
            # Content changed -> force recount for next navigation.
            self._fr_signature = None
        else:
            self.find_replace_dialog.set_status(tr("Không thể thay mục hiện tại"), "#e67e22")

    def _fr_replace_and_find_next(self):
        self._fr_replace_current()
        self._fr_find_next(prev=False)

    def _fr_replace_all(self):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status(tr("Nhập từ/cụm từ cần tìm"), "#e67e22")
            return
        try:
            regex = self._fr_build_pattern(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(tr("Regex không hợp lệ: {0}").format(e), "#e74c3c")
            return
        if regex is None:
            return

        replacement = opts.get("replacement", "")
        self.save_undo()
        replaced_count = 0

        for path, blocks in self._iter_blocks_with_scope(all_pages=opts.get("all_pages", False)):
            for block in blocks:
                for field_type, trans_idx, value in self._fr_target_fields(block, opts.get("field", "Tất cả")):
                    if field_type == "text":
                        new_text, cnt = regex.subn(replacement, block.text)
                        if cnt > 0:
                            block.text = new_text
                            replaced_count += cnt
                    else:
                        idx = trans_idx
                        while len(block.translations) <= idx:
                            block.translations.append("")
                        new_text, cnt = regex.subn(replacement, block.translations[idx])
                        if cnt > 0:
                            block.translations[idx] = new_text
                            replaced_count += cnt
            if path != self.image_path:
                self.image_ocr_data[path] = blocks

        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self._fr_signature = None
        self.find_replace_dialog.set_status(tr("Đã thay tổng cộng {0} lần").format(replaced_count), "#2ecc71")

    def replace_font_across_pages(self):
        from PyQt6.QtGui import QFontDatabase

        used_fonts = sorted({
            block.font_family
            for path, blocks in self._iter_blocks_with_scope(all_pages=True)
            for block in blocks
            if block.font_family
        })
        if not used_fonts:
            QMessageBox.information(self, "Thay font", tr("Không có block nào để thay font."))
            return

        all_fonts = sorted(QFontDatabase.families())
        dialog = ReplaceFontDialog(used_fonts, all_fonts, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        vals = dialog.values()
        source_font = vals["source_font"]
        target_font = vals["target_font"]
        scope_all = vals["all_pages"]

        self.save_undo()
        changed = 0
        for path, blocks in self._iter_blocks_with_scope(all_pages=scope_all):
            for block in blocks:
                if block.font_family == source_font:
                    block.font_family = target_font
                    changed += 1
            if path != self.image_path:
                self.image_ocr_data[path] = blocks

        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.update_display()
        self.show_toast(tr("Đã thay font cho {0} block").format(changed), "#2ecc71")

    def _block_matches_style(self, block, preset):
        return (
            block.font_family == preset.get("font_family", block.font_family)
            and (not style_presets.applies_font_size(preset) or int(block.get_font_size(self.display_lang_index)) == int(preset.get("font_size", block.get_font_size(self.display_lang_index))))
            and bool(block.get_vertical_text(self.display_lang_index)) == bool(preset.get("vertical_text", getattr(block, "vertical_text", False)))
            and getattr(block, "h_align", "center") == preset.get("h_align", getattr(block, "h_align", "center"))
            and getattr(block, "v_align", "center") == preset.get("v_align", getattr(block, "v_align", "center"))
            and bool(getattr(block, "font_bold", False)) == bool(preset.get("font_bold", getattr(block, "font_bold", False)))
            and bool(getattr(block, "font_italic", False)) == bool(preset.get("font_italic", getattr(block, "font_italic", False)))
            and bool(getattr(block, "font_underline", False)) == bool(preset.get("font_underline", getattr(block, "font_underline", False)))
            and getattr(block, "warp_type", "none") == preset.get("warp_type", getattr(block, "warp_type", "none"))
            and int(getattr(block, "warp_amount", 0)) == int(preset.get("warp_amount", getattr(block, "warp_amount", 0)))
            and block.shape == preset.get("shape", block.shape)
            and bool(block.has_outline) == bool(preset.get("has_outline", block.has_outline))
            and bool(block.has_glow) == bool(preset.get("has_glow", block.has_glow))
        )

    def _apply_style_data_to_block(self, block, preset):
        style_presets.apply_style_to_block(block, preset, self.display_lang_index)

    def replace_style_across_pages(self):
        styles = self.settings.value("saved_styles", {}, type=dict)
        if len(styles) < 2:
            QMessageBox.information(self, "Thay style", tr("Cần ít nhất 2 style đã lưu để thay thế."))
            return

        style_names = sorted(styles.keys())
        dialog = ReplaceStyleDialog(style_names, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        vals = dialog.values()
        source_style = vals["source_style"]
        target_style = vals["target_style"]
        scope_all = vals["all_pages"]

        source_data = styles[source_style]
        target_data = styles[target_style]

        self.save_undo()
        changed = 0
        for path, blocks in self._iter_blocks_with_scope(all_pages=scope_all):
            for block in blocks:
                if self._block_matches_style(block, source_data):
                    self._apply_style_data_to_block(block, target_data)
                    changed += 1
            if path != self.image_path:
                self.image_ocr_data[path] = blocks

        self.block_list_panel.update_blocks(self.ocr_blocks)
        self.ribbon.update_from_selection()
        self.update_display()
        self.show_toast(tr("Đã thay style cho {0} block").format(changed), "#2ecc71")

    def _wheel_is_ours(self, modifiers):
        """Ctrl+wheel zooms; a plain wheel resizes the brush, but only while the brush tool is active in mask editing."""
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            return True
        return bool(self.mask_edit_mode and self.mask_tool_mode == "brush")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and obj in (self.scroll, self.scroll.viewport(), self.canvas, self.canvas_container):
            if self._wheel_is_ours(event.modifiers()):
                self.scroll.reset_page_scroll()
                self.wheelEvent(event)
                event.accept()
                return True
        if event.type() == QEvent.Type.KeyPress and obj in (self.scroll, self.scroll.viewport(), self.canvas, self.canvas_container):
            key = event.key()
            modifiers = event.modifiers()
            if self.move_selected_masks_by_key(key, modifiers):
                return True
            if key == Qt.Key.Key_PageUp and modifiers == Qt.KeyboardModifier.NoModifier:
                self.goto_prev_image()
                return True
            if key == Qt.Key.Key_PageDown and modifiers == Qt.KeyboardModifier.NoModifier:
                self.goto_next_image()
                return True
        if obj is self.canvas_container and event.type() == QEvent.Type.MouseButtonPress:
            # Click landed on the container but outside the canvas widget → deselect all
            canvas_rect = self.canvas.geometry()
            if not canvas_rect.contains(event.pos()):
                for block in self.ocr_blocks:
                    block.selected = False
                self.on_canvas_selection_changed(switch_to_edit=False)
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if self.move_selected_masks_by_key(key, modifiers):
            return
        ctrl = modifiers & Qt.KeyboardModifier.ControlModifier
        shift = modifiers & Qt.KeyboardModifier.ShiftModifier
        if key == Qt.Key.Key_PageUp and modifiers == Qt.KeyboardModifier.NoModifier:
            self.goto_prev_image()
            return
        if key == Qt.Key.Key_PageDown and modifiers == Qt.KeyboardModifier.NoModifier:
            self.goto_next_image()
            return
        # Hold M: temporarily enable manual mode
        if key == Qt.Key.Key_M and not ctrl and not self.manual_btn.isChecked():
            if not hasattr(self, '_temp_manual_mode'):
                self._temp_manual_mode = False
            if not self._temp_manual_mode:
                self._temp_manual_mode = True
                self.manual_btn.setChecked(True)
                self.toggle_manual_mode(True)
            return
        if ctrl:
            if key == Qt.Key.Key_PageUp and shift:
                self.shift_page_data_backward()
                return
            if key == Qt.Key.Key_PageDown and shift:
                self.shift_page_data_forward()
                return
            if key == Qt.Key.Key_PageUp:
                self.shift_all_page_data_backward()
                return
            if key == Qt.Key.Key_PageDown:
                self.shift_all_page_data_forward()
                return
            if key == Qt.Key.Key_T:
                self.toggle_perspective_warp()
                return
            display = hotkey_digit(event, shift=True)
            if display in (1, 2):
                self.on_display_lang_changed(display)
                return
            if is_backtick_hotkey(event):
                self.on_display_lang_changed(0)
                return
            if key == Qt.Key.Key_A:
                self.select_all_textboxes()
                return
            if key == Qt.Key.Key_M:
                active = not self.manual_btn.isChecked()
                self.manual_btn.setChecked(active)
                self.toggle_manual_mode(active)
                return
            if key == Qt.Key.Key_S:
                if shift:
                    self.export_combined_project_action()
                    return
                self.auto_save_project()
                return
            if key == Qt.Key.Key_O and shift:
                self.load_project()
                return
            if key == Qt.Key.Key_O:
                self.open_image()
                return
            if key == Qt.Key.Key_F:
                self.find_text()
                return
            if key == Qt.Key.Key_H:
                self.replace_text()
                return
            if key == Qt.Key.Key_B:
                if self._inline_editor and self._inline_editor.isVisible():
                    self._format_toolbar.bold_btn.click()
                else:
                    self.ribbon.bold_check.setChecked(not self.ribbon.bold_check.isChecked())
                return
            if key == Qt.Key.Key_I:
                if self._inline_editor and self._inline_editor.isVisible():
                    self._format_toolbar.italic_btn.click()
                else:
                    self.ribbon.italic_check.setChecked(not self.ribbon.italic_check.isChecked())
                return
            if key == Qt.Key.Key_U:
                if self._inline_editor and self._inline_editor.isVisible():
                    self._format_toolbar.underline_btn.click()
                else:
                    self.ribbon.underline_check.setChecked(not self.ribbon.underline_check.isChecked())
                return
            if key == Qt.Key.Key_C:
                self.copy_selection()
                return
            if key == Qt.Key.Key_V:
                self.paste_selection()
                return
            if key == Qt.Key.Key_Z:
                if self.undo_stack:
                    self._restore_history(self.undo_stack, self.redo_stack)
                return
            if key == Qt.Key.Key_Y:
                if self.redo_stack:
                    self._restore_history(self.redo_stack, self.undo_stack)
                return
        if self.mask_edit_mode and self.mask_tool_mode == "pen" and self._pen_nodes and not ctrl:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.pen_commit()
                return
            if key == Qt.Key.Key_Escape:
                self.pen_cancel()
                return
            if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
                self.pen_remove_last_node()
                return
        if key == Qt.Key.Key_G:
            if shift:
                self.split_selected()
            else:
                self.group_selected()
        elif key == Qt.Key.Key_T and not ctrl:
            self.textbox_btn.setChecked(not self.textbox_btn.isChecked())
            self.toggle_textboxes(self.textbox_btn.isChecked())
        elif key == Qt.Key.Key_E and not ctrl:
            self.toggle_mask_edit_mode(not self.mask_edit_mode)
        elif key == Qt.Key.Key_X and not ctrl and self.mask_edit_mode:
            self.set_mask_erase(not self.mask_brush_erase)
            mode = tr("TẨY") if self.mask_brush_erase else tr("VẼ")
            self.show_toast(f"Mask mode: {mode}", "#e67e22")
        elif key == Qt.Key.Key_Return and self.mask_edit_mode:
            self.toggle_mask_edit_mode(False)
        elif key == Qt.Key.Key_Delete:
            if self.mask_edit_mode and any(self._block_has_mask(b) for b in self.selected_mask_blocks):
                self.delete_selected_masks()
            else:
                self.delete_selected_textboxes()
        elif key == Qt.Key.Key_BracketLeft:
            self._step_selected_font_size(-1)
        elif key == Qt.Key.Key_BracketRight:
            self._step_selected_font_size(1)

    def _step_selected_font_size(self, delta):
        """[ and ]: change every selected box by one point and show the result in the ribbon and panel straight away."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if not selected:
            return
        self.save_undo()
        for block in selected:
            size = block.get_font_size(self.display_lang_index)
            block.set_font_size(self.display_lang_index, max(1, min(500, size + delta)))
        self.ribbon.update_from_selection()
        self.update_display()

    def keyReleaseEvent(self, event):
        # Release M: disable temporary manual mode
        if hasattr(self, '_temp_manual_mode') and self._temp_manual_mode:
            if event.key() == Qt.Key.Key_M:
                self._temp_manual_mode = False
                self.manual_btn.setChecked(False)
                self.toggle_manual_mode(False)
        super().keyReleaseEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.zoom_factor = max(0.2, min(4.0, self.zoom_factor * (1.1 if delta > 0 else 0.9)))
            self.update_display()
            return
        if self.mask_edit_mode and self.mask_tool_mode == "brush" and delta:
            step = 5 if delta > 0 else -5
            self.mask_brush_size = max(3, min(200, self.mask_brush_size + step))
            self.show_toast(f"Brush size: {self.mask_brush_size}", "#e67e22")
            self.canvas.update_brush_cursor()

    def process_manual_region(self, rect, polygon=None):
        if not self.image_path:
            return
        if self.pixmap:
            rect = rect.intersected(QRectF(0, 0, self.pixmap.width(), self.pixmap.height()))
            if rect.isEmpty() or rect.width() < 2 or rect.height() < 2:
                return
        normalized_polygon = None
        if polygon:
            normalized_polygon = []
            for point in polygon:
                if isinstance(point, QPointF):
                    px, py = float(point.x()), float(point.y())
                elif isinstance(point, (list, tuple)) and len(point) == 2:
                    px, py = float(point[0]), float(point[1])
                else:
                    continue
                if self.pixmap:
                    px = max(0.0, min(float(self.pixmap.width() - 1), px))
                    py = max(0.0, min(float(self.pixmap.height() - 1), py))
                normalized_polygon.append([px, py])
            if len(normalized_polygon) < 3:
                normalized_polygon = None
        try:
            result = self.ocr_manager.process_manual_region(
                self.image_path,
                rect,
                untr(self.lang_combo.currentText()),
                ocr_method=self.ocr_method,
                polygon=normalized_polygon,
            )
            if result:
                self.save_undo()
                self.ocr_blocks.append(result)
                self._fit_blocks_to_mask(self.ocr_blocks, (0,), all_slots=True, only=[result])
                self.sort_blocks()
                self.image_ocr_data[self.image_path] = self.ocr_blocks
                self._assign_page_ids()
                self.update_display()
                self.block_list_panel.update_blocks(self.ocr_blocks)
        except Exception as e:
            QMessageBox.critical(self, tr("Lỗi quét vùng thủ công"), str(e))

    def _get_context_memory_path(self):
        """Get path for context memory file based on first image directory."""
        if self.image_paths:
            directory = os.path.dirname(self.image_paths[0])
            return os.path.join(directory, "_context_memory.json")
        if self.image_path:
            directory = os.path.dirname(self.image_path)
            return os.path.join(directory, "_context_memory.json")
        return None

    def _save_context_memory(self):
        """Save context memory to JSON file."""
        path = self._get_context_memory_path()
        if path and (self.context_memory.terms or self.context_memory.character_names):
            import json
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.context_memory.to_dict(), f, ensure_ascii=False, indent=2)

    def _load_context_memory(self):
        """Load context memory from JSON file if exists."""
        path = self._get_context_memory_path()
        if path and os.path.exists(path):
            import json
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.context_memory = ContextMemory.from_dict(data)
            except Exception:
                self.context_memory = ContextMemory()
