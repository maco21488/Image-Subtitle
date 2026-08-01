import os
import re
import copy
import sys
import subprocess
import importlib.util
import shutil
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
    QMenuBar,
    QInputDialog,
    QDialogButtonBox,
    QProgressDialog,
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
    QImage,
    QFontDatabase,
    QTransform,
    QShortcut,
    QKeySequence,
    QTextDocument,
    QAbstractTextDocumentLayout,
    QTextOption,
)
from PyQt6.QtCore import Qt, QRectF, QSize, QEvent, QPointF, QRect, QSizeF

from PyQt6.QtCore import QObject, QThread, QEventLoop, pyqtSignal
from .models import TextBlock
from .dialogs import (
    EditBlockDialog,
    ShortcutsDialog,
    FindReplaceDialog,
    ReplaceFontDialog,
    ReplaceStyleDialog,
    ApiKeyManagerDialog,
)
from .canvas import MangaCanvas
from .inline_editor import InlineTextEditor, FormatToolbar
from .ocr_engine import OcrManager
from .project_io import (
    save_project, load_project as load_project_file, load_json_if_exists,
    is_combined_project, export_combined_project, load_combined_project,
)
from .thumbnail_panel import ThumbnailPanel
from .block_list_panel import BlockListPanel
from .translator import (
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
from .runtime_paths import ensure_runtime_directories


class _BackgroundCallWorker(QObject):
    finished = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(exc)


class MangaEditorPro(QMainWindow):
    BLANK_PAGE_PREFIX = "__blank_page__::"

    def __init__(self, splash=None):
        super().__init__()
        self.splash = splash
        self.setWindowTitle("AI Manga Editor - Pro Edition")
        self.setGeometry(100, 100, 1300, 850)
        self.settings = self._create_settings()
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
        self.current_image_index = -1
        self._blank_page_counter = 0
        self.image_ocr_data = {}
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []
        self.progress_dialog = None
        self.read_right_to_left = self.settings.value("rtl_mode", False, type=bool)
        self.display_lang_index = self.settings.value("display_lang", 0, type=int)
        self.ocr_method = self.settings.value("ocr_method", "auto")
        self.detect_method = self.settings.value("detect_method", "yolo")
        self.show_masking = True
        self._inpaint_cache = None  # (image_path, mask_key, QPixmap)
        self.translator = None
        self.context_memory = ContextMemory()
        self.show_textboxes = True
        self.edit_all_pages_mode = False
        self.mask_edit_mode = False
        self.mask_bitmap = None  # np.ndarray H×W uint8 for current image
        self.mask_brush_size = 20
        self.mask_brush_erase = False  # False=draw, True=erase
        self.mask_tool_mode = "brush"  # brush | rect
        self.manual_tool_mode = "rect"  # rect | lasso
        self._mask_painting = False  # Track active brush stroke
        self.perspective_warp_mode = False
        self.find_replace_dialog = None
        self._fr_matches = []
        self._fr_cursor = -1
        self._fr_signature = None

        self.show_splash_message("Đang nạp OCR và khởi tạo AI...")
        self.ocr_manager = OcrManager()

        last_lang = self.settings.value("last_language", "Tiếng Anh")
        self.show_splash_message(f"Đang nạp ngôn ngữ OCR: {last_lang}...")
        self.ocr_manager.load_ocr_by_lang(last_lang)

        self.init_ui(last_lang)
        self._load_custom_fonts_from_resources()

    def show_splash_message(self, message):
        if self.splash:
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

    def show_toast(self, message, color="#2ecc71"):
        self.statusBar.showMessage(message, 3000)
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

    def _run_background_call(self, fn):
        """Run a blocking callable off the UI thread while keeping the window responsive."""
        thread = QThread(self)
        worker = _BackgroundCallWorker(fn)
        worker.moveToThread(thread)

        loop = QEventLoop(self)
        result_box = {"value": None, "error": None}

        def _on_finished(result):
            result_box["value"] = result
            loop.quit()

        def _on_failed(exc):
            result_box["error"] = exc
            loop.quit()

        thread.started.connect(worker.run)
        worker.finished.connect(_on_finished)
        worker.failed.connect(_on_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)

        thread.start()
        loop.exec()

        if result_box["error"] is not None:
            raise result_box["error"]
        return result_box["value"]

    def on_lang_changed(self, lang):
        self.settings.setValue("last_language", lang)
        self.ocr_manager.load_ocr_by_lang(lang)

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
        }
        self.ocr_method = mapping.get(str(text), "auto")
        self.settings.setValue("ocr_method", self.ocr_method)

    def on_detect_method_changed(self, text):
        mapping = {
            "Detect: YOLO Bubble Seg": "yolo",
            "Detect: Comic Text Detector": "comic",
            "Detect: Không detect (toàn ảnh)": "none",
        }
        self.detect_method = mapping.get(str(text), "yolo")
        self.settings.setValue("detect_method", self.detect_method)

    def toggle_read_direction(self):
        """Toggle OCR reading direction through combo so all UI remains in sync."""
        if not hasattr(self, "direction_combo") or self.direction_combo is None:
            return
        current = int(self.direction_combo.currentIndex())
        self.direction_combo.setCurrentIndex(0 if current == 1 else 1)

    def on_display_lang_changed(self, index):
        self._set_display_language(index, update_ui=True)

    def _set_display_language(self, index, update_ui=True):
        """Set display language and synchronize all display controls."""
        index = int(index)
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
        status = "BẬT" if checked else "TẮT"
        label = "Lasso" if self.manual_tool_mode == "lasso" else "Rectangle"
        self.show_toast(f"Chế độ chọn vùng OCR thủ công: {status} | Tool={label}")

    def set_manual_tool_mode(self, mode):
        mode = "lasso" if str(mode).lower() == "lasso" else "rect"
        self.manual_tool_mode = mode
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_manual_tool_mode"):
            self.ribbon.set_manual_tool_mode(mode)
        if self.manual_btn.isChecked():
            label = "Lasso" if mode == "lasso" else "Rectangle"
            self.show_toast(f"Tool OCR thủ công: {label}", "#3498db")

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
        status = "BẬT" if checked else "TẮT"
        self.show_toast(f"Masking che chữ gốc: {status}")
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
        status = "BẬT" if checked else "TẮT"
        self.show_toast(f"Hiển thị Text Box: {status}")
        self.update_display()

    def toggle_edit_all_pages(self, checked):
        self.edit_all_pages_mode = bool(checked)
        scope = "TẤT CẢ TRANG" if self.edit_all_pages_mode else "TRANG HIỆN TẠI"
        self.show_toast(f"Phạm vi chỉnh sửa: {scope}", "#3498db")

    def toggle_mask_edit_mode(self, checked):
        self.mask_edit_mode = checked
        if hasattr(self, "ribbon"):
            for name in ("mask_edit_btn_edit", "mask_edit_btn_ai", "mask_edit_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(bool(checked))
                    btn.blockSignals(False)
        if checked:
            self._build_mask_bitmap()
            self.mask_brush_erase = False
            self.canvas.setCursor(Qt.CursorShape.CrossCursor)
            tool_label = "Rect" if self.mask_tool_mode == "rect" else "Brush"
            self.show_toast(
                f"Chế độ sửa Mask: BẬT | Tool={tool_label} (LMB vẽ, RMB/X tẩy, Scroll cỡ brush, Enter áp dụng)",
                "#e67e22",
            )
        else:
            self._apply_mask_bitmap()
            self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
            self.show_toast("Chế độ sửa Mask: TẮT - đã áp dụng thay đổi")
        self.update_display()

    def _discard_mask_edit_session(self, notify=False):
        """Force-exit mask edit mode and discard in-progress bitmap edits."""
        had_state = bool(self.mask_edit_mode or self.mask_bitmap is not None or self._mask_painting)
        self.mask_edit_mode = False
        self.mask_bitmap = None
        self._mask_painting = False
        if hasattr(self, "canvas") and hasattr(self.canvas, "rubber_band"):
            self.canvas.rubber_band.hide()
        if hasattr(self, "ribbon"):
            for name in ("mask_edit_btn_edit", "mask_edit_btn_ai", "mask_edit_btn"):
                btn = getattr(self.ribbon, name, None)
                if btn:
                    btn.blockSignals(True)
                    btn.setChecked(False)
                    btn.blockSignals(False)
        if hasattr(self, "canvas"):
            self.canvas.setCursor(Qt.CursorShape.ArrowCursor)
        if notify and had_state:
            self.show_toast("Đã hủy sửa Mask tạm thời trước khi chuyển ảnh", "#e67e22")

    def set_mask_tool_mode(self, mode):
        mode = "rect" if str(mode).lower() == "rect" else "brush"
        self.mask_tool_mode = mode
        if hasattr(self, "ribbon") and hasattr(self.ribbon, "set_mask_tool_mode"):
            self.ribbon.set_mask_tool_mode(mode)
        label = "Rect" if mode == "rect" else "Brush"
        self.show_toast(f"Mask tool: {label}", "#e67e22")

    def _build_mask_bitmap(self):
        """Build a binary mask bitmap from block mask polygons (fallback to rects)."""
        if not self.pixmap:
            self.mask_bitmap = None
            return
        h, w = self.pixmap.height(), self.pixmap.width()
        self.mask_bitmap = np.zeros((h, w), dtype=np.uint8)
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
        # Find connected components in the mask
        num_labels, labels = cv2.connectedComponents(self.mask_bitmap)
        new_rects_by_block = {}
        new_polygons_by_block = {}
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
                # No overlap - assign to nearest block by center distance
                min_dist = float('inf')
                for idx, block in enumerate(self.ocr_blocks):
                    bc = block.rect.center()
                    dist = (cx - bc.x()) ** 2 + (cy - bc.y()) ** 2
                    if dist < min_dist:
                        min_dist = dist
                        best_idx = idx
            if best_idx >= 0:
                new_rects_by_block[best_idx].append([bx, by, bw, bh])
                new_polygons_by_block[best_idx].extend(contour_polygons)
        # Update blocks
        for idx, block in enumerate(self.ocr_blocks):
            block.mask_rects = new_rects_by_block.get(idx, [])
            block.mask_polygons = new_polygons_by_block.get(idx, [])

    def refine_mask_contours_current_page(self):
        """Refine mask contours on current page to better match bubble boundaries."""
        if not self.image_path or not self.ocr_blocks:
            self.show_toast("Không có dữ liệu để refine mask", "#e67e22")
            return
        try:
            changed = self.ocr_manager.refine_mask_contours(self.image_path, self.ocr_blocks)
            if changed <= 0:
                self.show_toast("Không có mask hợp lệ để refine", "#e67e22")
                return

            self._inpaint_cache = None
            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.block_list_panel.update_blocks(self.ocr_blocks)
            if self.mask_edit_mode:
                # Rebuild editable mask overlay so user sees new contour immediately.
                self._build_mask_bitmap()
            self.update_display()
            self.show_toast(f"Đã refine contour cho {changed} block", "#2ecc71")
        except Exception as exc:
            QMessageBox.critical(self, "Refine Mask", str(exc))

    def paint_mask(self, x, y, erase=False):
        """Paint or erase on the mask bitmap at image coordinates."""
        if self.mask_bitmap is None:
            return
        h, w = self.mask_bitmap.shape
        ix, iy = int(x), int(y)
        r = self.mask_brush_size // 2
        value = 0 if erase else 255
        cv2.circle(self.mask_bitmap, (ix, iy), r, int(value), -1)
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

    def _get_inpainted_image(self):
        """Create cleaned image by detecting bubble bg color and filling text with it."""
        mask_key = tuple(
            (
                tuple(tuple(mr) for mr in block.mask_rects),
                tuple(tuple((float(pt[0]), float(pt[1])) for pt in poly) for poly in getattr(block, "mask_polygons", []) or []),
            )
            for block in self.ocr_blocks if block.mask_rects or getattr(block, "mask_polygons", [])
        )
        if self._inpaint_cache and self._inpaint_cache[0] == self.image_path and self._inpaint_cache[1] == mask_key:
            return self._inpaint_cache[2]

        if not self.image_path or not any(block.mask_rects or getattr(block, "mask_polygons", []) for block in self.ocr_blocks):
            return None

        try:
            from .utils import load_cv_image
            img_cv = load_cv_image(self.image_path).copy()
            img_h, img_w = img_cv.shape[:2]

            for block in self.ocr_blocks:
                block_mask = np.zeros((img_h, img_w), dtype=np.uint8)
                polygons = getattr(block, "mask_polygons", []) or []
                if polygons:
                    for poly in polygons:
                        if len(poly) < 3:
                            continue
                        pts = np.array([[int(p[0]), int(p[1])] for p in poly], dtype=np.int32).reshape((-1, 1, 2))
                        cv2.fillPoly(block_mask, [pts], 255)
                else:
                    for mr in block.mask_rects:
                        bx, by, bw, bh = int(mr[0]), int(mr[1]), int(mr[2]), int(mr[3])
                        x1 = max(0, bx)
                        y1 = max(0, by)
                        x2 = min(img_w, bx + bw)
                        y2 = min(img_h, by + bh)
                        block_mask[y1:y2, x1:x2] = 255

                ys, xs = np.where(block_mask > 0)
                if len(xs) == 0:
                    continue
                x1, x2 = max(0, int(xs.min())), min(img_w, int(xs.max()) + 1)
                y1, y2 = max(0, int(ys.min())), min(img_h, int(ys.max()) + 1)
                roi = img_cv[y1:y2, x1:x2]
                roi_mask = block_mask[y1:y2, x1:x2]
                if roi.size == 0:
                    continue
                self._clean_bubble_text(roi, roi_mask)

            rgb = cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB)
            h, w = img_cv.shape[:2]
            from PyQt6.QtGui import QImage
            qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888)
            result = QPixmap.fromImage(qimg.copy())
            self._inpaint_cache = (self.image_path, mask_key, result)
            return result
        except Exception:
            return None

    def _clean_bubble_text(self, roi, limit_mask=None):
        """Fill inside of speech bubble with its background color (Manga-Translator approach)."""
        h, w = roi.shape[:2]
        if h < 10 or w < 10:
            return
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

        # Detect bg color from center region (avoid bbox edges = artwork)
        margin_y = max(5, h // 5)
        margin_x = max(5, w // 5)
        center = roi[margin_y:h - margin_y, margin_x:w - margin_x]
        if center.size == 0:
            return
        center_gray = cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)
        median_gray = float(np.median(center_gray))

        # Filter text pixels: keep pixels close to median as background
        bg_mask = np.abs(center_gray.astype(np.float32) - median_gray) < 30
        if np.sum(bg_mask) > 50:
            bg_pixels = center[bg_mask]
        else:
            bg_pixels = center.reshape(-1, 3)
        bg_color = tuple(int(c) for c in np.median(bg_pixels, axis=0))

        # Find bubble contour: threshold based on distance from bg intensity
        bg_intensity = np.mean(bg_color)
        # Pixels within tolerance of bg_intensity are "bubble"
        tolerance = 35
        low = max(0, int(bg_intensity - tolerance))
        high = min(255, int(bg_intensity + tolerance))
        thresh = cv2.inRange(gray, low, high)

        # Find largest contour = the bubble shape
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return
        largest_contour = max(contours, key=cv2.contourArea)

        # Only process if contour covers a reasonable portion of the ROI
        contour_area = cv2.contourArea(largest_contour)
        if contour_area < (h * w * 0.1):
            return

        # Create mask from bubble contour
        bubble_mask = np.zeros_like(gray)
        cv2.drawContours(bubble_mask, [largest_contour], -1, 255, cv2.FILLED)

        # Limit clean area to edited mask if provided.
        if limit_mask is not None:
            local = (limit_mask > 0).astype(np.uint8) * 255
            bubble_mask = cv2.bitwise_and(bubble_mask, local)
            if np.count_nonzero(bubble_mask) == 0:
                return

        # Fill only inside the bubble contour with the background color
        roi[bubble_mask == 255] = bg_color

    def show_shortcuts(self):
        dialog = ShortcutsDialog(self)
        dialog.exec()

    def init_ui(self, last_lang):
        # ── Menu Bar ──────────────────────────────────────────────
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")
        file_menu.addAction("Mở Ảnh (Ctrl+O)", self.open_image)
        file_menu.addAction("Mở Project (Ctrl+Shift+O)", self.load_project)
        file_menu.addSeparator()
        file_menu.addAction("Lưu Project (Ctrl+S)", self.auto_save_project)
        file_menu.addAction("Xuất Project Tổng Hợp", self.export_combined_project_action)
        file_menu.addAction("Nhập Bản Dịch", self.import_translation)
        file_menu.addAction("Xuất Ảnh Dịch", self.export_flatten)
        file_menu.addSeparator()
        file_menu.addAction("Thoát", self.close)

        edit_menu = menubar.addMenu("Edit")
        edit_menu.addAction("Hoàn tác (Ctrl+Z)", lambda: self.keyPressEvent(type('E', (), {'key': lambda s: Qt.Key.Key_Z, 'modifiers': lambda s: Qt.KeyboardModifier.ControlModifier})()))
        edit_menu.addAction("Làm lại (Ctrl+Y)", lambda: self.keyPressEvent(type('E', (), {'key': lambda s: Qt.Key.Key_Y, 'modifiers': lambda s: Qt.KeyboardModifier.ControlModifier})()))
        edit_menu.addSeparator()
        edit_menu.addAction("Chọn tất cả (Ctrl+A)", lambda: [setattr(b, 'selected', True) for b in self.ocr_blocks] or self.update_display())
        edit_menu.addAction("Tìm (Ctrl+F)", self.find_text)
        edit_menu.addAction("Thay thế (Ctrl+H)", self.replace_text)
        edit_menu.addAction("Thay font...", self.replace_font_across_pages)
        edit_menu.addAction("Thay style...", self.replace_style_across_pages)
        edit_menu.addAction("Mirror text box (đối xứng vị trí)", self.mirror_textboxes_current_page)
        edit_menu.addSeparator()
        edit_menu.addAction("Đẩy từ trang hiện tại tiến lên", self.shift_page_data_forward)
        edit_menu.addAction("Đẩy từ trang hiện tại lùi về", self.shift_page_data_backward)
        edit_menu.addAction("Phím tắt", self.show_shortcuts)

        tools_menu = menubar.addMenu("Tools")
        tools_menu.addAction("Kiểm tra / Cài môi trường AI", self.check_and_setup_ai_runtime)
        tools_menu.addAction("Quản Lý API Keys", self.open_api_key_manager)

        # ── Central Widget ────────────────────────────────────────
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # ── Quick Ribbon (always visible) ────────────────────────
        quick_layout = QHBoxLayout()
        quick_layout.setContentsMargins(2, 0, 2, 0)
        quick_layout.setSpacing(4)

        quick_layout.addStretch()
        main_layout.addLayout(quick_layout)

        # ── Ribbon ────────────────────────────────────────────────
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
            "auto": "OCR: Tự động theo ngôn ngữ",
            "easyocr": "OCR: EasyOCR",
            "mangaocr": "OCR: MangaOCR",
            "paddleocr": "OCR: PaddleOCR",
            "vintern": "OCR: Vintern (Tiếng Việt)",
        }
        detect_map = {
            "yolo": "Detect: YOLO Bubble Seg",
            "comic": "Detect: Comic Text Detector",
            "none": "Detect: Không detect (toàn ảnh)",
        }
        self.ocr_method_combo.setCurrentText(ocr_map.get(self.ocr_method, "OCR: Tự động theo ngôn ngữ"))
        self.detect_method_combo.setCurrentText(detect_map.get(self.detect_method, "Detect: YOLO Bubble Seg"))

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
        self.scroll = QScrollArea()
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

        # Block list panel (right)
        self.block_list_panel = BlockListPanel()
        self.block_list_panel.setMinimumWidth(260)
        self.block_list_panel.selection_changed.connect(self.on_block_selection_changed)
        self.block_list_panel.order_changed.connect(self.on_block_order_changed)
        self.block_list_panel.text_changed.connect(self.on_block_text_changed)
        splitter.addWidget(self.block_list_panel)
        
        # Set initial splitter sizes
        splitter.setSizes([180, 900, 320])
        main_layout.addWidget(splitter)

        # Refresh visual styles combo for translation
        self._refresh_trans_visual_styles()

        self.statusBar = QStatusBar()
        self.setStatusBar(self.statusBar)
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

        _bind("Left", lambda: self._nudge_selected_blocks(-1, 0))
        _bind("Right", lambda: self._nudge_selected_blocks(1, 0))
        _bind("Up", lambda: self._nudge_selected_blocks(0, -1))
        _bind("Down", lambda: self._nudge_selected_blocks(0, 1))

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
        self.show_toast("Đã đối xứng text box theo trục giữa ảnh", "#3498db")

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

    def open_image(self):
        """Open multiple images at once"""
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn Manga", "", "Ảnh (*.jpg *.png *.jpeg)")
        if not paths:
            return
        
        # Clear existing data
        self.thumbnail_panel.clear_images()
        self.image_paths = sorted(paths)  # Sort for consistent order
        self._blank_page_counter = 0
        self.image_ocr_data = {}
        self.leading_overflow_pages = []
        self.trailing_overflow_pages = []
        
        # Load all images into thumbnail panel
        for path in self.image_paths:
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                self.thumbnail_panel.add_image(path, pixmap)
                
                # Try to auto-load JSON data for each image
                json_path = os.path.splitext(path)[0] + ".json"
                if os.path.exists(json_path):
                    try:
                        blocks = load_json_if_exists(
                            json_path,
                            target_size=(pixmap.width(), pixmap.height()),
                        )
                        self.image_ocr_data[path] = blocks
                    except Exception as e:
                        self.image_ocr_data[path] = []
                else:
                    self.image_ocr_data[path] = []

        # Auto-load combined project if folder contains <folder_name>.json
        # and that file is a combined project.
        if self.image_paths:
            base_dir = os.path.dirname(self.image_paths[0])
            if all(os.path.dirname(p) == base_dir for p in self.image_paths):
                folder_name = os.path.basename(base_dir)
                combined_json = os.path.join(base_dir, f"{folder_name}.json")
                if os.path.exists(combined_json) and is_combined_project(combined_json):
                    try:
                        combined_data = load_combined_project(combined_json, self.image_paths)
                        for img_path, blocks in combined_data.items():
                            self.image_ocr_data[img_path] = blocks
                        self.show_toast(
                            f"✅ Tự động load project tổng hợp: {os.path.basename(combined_json)}",
                            "#2ecc71",
                        )
                    except Exception as e:
                        self.show_toast(
                            f"Không thể tự load project tổng hợp: {e}",
                            "#e67e22",
                        )
        
        # Select first image
        if self.image_paths:
            self._load_context_memory()
            self.thumbnail_panel.select_image(0)
    
    def on_image_selected(self, index):
        """Handle image selection from thumbnail panel"""
        if 0 <= index < len(self.image_paths):
            next_path = self.image_paths[index]
            if self.mask_edit_mode and next_path != self.image_path:
                self._discard_mask_edit_session(notify=True)
            # Save current page's blocks before switching
            if self.image_path and self.image_path in self.image_ocr_data:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.current_image_index = index
            path = next_path
            self.image_path = path
            if self._is_blank_project_page(path):
                self.pixmap = self._build_blank_page_pixmap()
            else:
                self.pixmap = QPixmap(path)
            self.zoom_factor = 1.0
            self._center_image_on_next_display = True
            self._base_center_pad_x = 0.0
            self._base_center_pad_y = 0.0
            self._inpaint_cache = None
            
            # Load OCR blocks for this image
            self.ocr_blocks = self.image_ocr_data.get(path, [])
            
            self.block_list_panel.update_blocks(self.ocr_blocks)
            if self._is_blank_project_page(path):
                self.show_toast(f"Trang project trống {index + 1}/{len(self.image_paths)}")
            else:
                self.show_toast(f"Ảnh {index + 1}/{len(self.image_paths)}: {os.path.basename(path)}")
            self.update_display()

    def remove_page_at_index(self, index):
        if not (0 <= index < len(self.image_paths)):
            return
        if len(self.image_paths) <= 1:
            QMessageBox.warning(self, "Không thể xóa", "Cần giữ lại ít nhất 1 trang.")
            return

        path = self.image_paths[index]
        reply = QMessageBox.question(
            self,
            "Xóa trang",
            f"Xóa trang khỏi project hiện tại?\n{os.path.basename(path)}\n\nFile ảnh gốc không bị xóa khỏi ổ đĩa.",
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
        self.show_toast(f"Đã bỏ trang: {os.path.basename(path)}", "#e67e22")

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
                pm = QPixmap(p)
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
            QMessageBox.warning(self, "Chú ý", "Bạn cần mở ảnh trước khi chèn trang trống.")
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
        self.show_toast(f"Đã chèn trang trống tại vị trí {insert_index + 1}", "#3498db")

    def remove_selected_blank_page(self):
        if not self.image_paths or self.current_image_index < 0:
            QMessageBox.warning(self, "Chú ý", "Không có trang nào đang được chọn.")
            return

        path = self.image_paths[self.current_image_index]
        if not self._is_blank_project_page(path):
            QMessageBox.information(self, "Xóa trang trống", "Trang hiện tại không phải trang trống.")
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
            self.update_display()
            return

        new_index = min(index, len(self.image_paths) - 1)
        self.thumbnail_panel.select_image(new_index)
        self.show_toast("Đã xóa trang trống", "#e67e22")

    def _shift_page_data(self, step):
        """
        Shift page data starting from the currently selected page only.
        step = +1: current page becomes empty, pages below move down by 1
        step = -1: current page takes next page data, pages below move up by 1,
                  last page becomes empty
        """
        if not self.image_paths:
            QMessageBox.warning(self, "Chú ý", "Bạn chưa mở trang nào.")
            return
        if self.current_image_index < 0:
            QMessageBox.warning(self, "Chú ý", "Bạn chưa chọn trang nào.")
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
            message = f"Đã đẩy dữ liệu từ trang {start + 1} tiến lên"
        else:
            for i in range(start, len(ordered) - 1):
                shifted[i] = ordered[i + 1]
            shifted[-1] = self.trailing_overflow_pages.pop(0) if self.trailing_overflow_pages else []
            message = f"Đã đẩy dữ liệu từ trang {start + 1} lùi về"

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
            QMessageBox.warning(self, "Chú ý", "Bạn chưa mở trang nào.")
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
            message = "Đã đẩy dữ liệu toàn bộ trang tiến lên"
        else:
            if ordered:
                self.leading_overflow_pages.append(ordered[0])
            tail = self.trailing_overflow_pages.pop(0) if self.trailing_overflow_pages else []
            shifted = ordered[1:] + [tail]
            message = "Đã đẩy dữ liệu toàn bộ trang lùi về"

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

    def _nudge_selected_blocks(self, dx, dy):
        """Move selected text boxes by a small amount with arrow keys."""
        selected = [block for block in self.ocr_blocks if block.selected]
        if not selected:
            return False
        self.save_undo()
        for block in selected:
            block.rect.translate(dx, dy)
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
            self.ribbon.update_from_selection()
            self.ribbon.switch_to_edit_tab()
            self.update_display()

    def on_canvas_selection_changed(self, switch_to_edit=False):
        """Sync ribbon and list panel after canvas selection is changed."""
        self.ribbon.update_from_selection()
        if switch_to_edit and any(block.selected for block in self.ocr_blocks):
            self.ribbon.switch_to_edit_tab()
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
            if column == 1:  # Gốc
                self.ocr_blocks[index].text = text
            elif column == 2:  # Dịch
                while len(self.ocr_blocks[index].translations) <= translation_index:
                    self.ocr_blocks[index].translations.append("")
                self.ocr_blocks[index].translations[translation_index] = text
            self.update_display()

    def run_ocr(self):
        if not self.pixmap or not self.image_path:
            return
        if self._is_blank_project_page(self.image_path):
            self.show_toast("Trang trống không chạy OCR", "#e67e22")
            return
        self.save_undo()
        try:
            current_lang = self.lang_combo.currentText()
            self._show_progress_popup("AI OCR", f"Đang OCR: {os.path.basename(self.image_path)}")
            self.ocr_blocks = self._run_background_call(
                lambda: self.ocr_manager.run_image_ocr(
                    self.image_path,
                    current_lang,
                    ocr_method=self.ocr_method,
                    detect_method=self.detect_method,
                )
            )
            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.sort_blocks()
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # OCR default view: original text
            self._set_display_language(0)
            self.update_display()
        except Exception as e:
            QMessageBox.critical(self, "Lỗi OCR", str(e))
        finally:
            self._close_progress_popup()

    def run_ocr_all(self):
        if not self.image_paths:
            return
        current_lang = self.lang_combo.currentText()
        self.save_undo()
        failed = []
        real_paths = [path for path in self.image_paths if not self._is_blank_project_page(path)]
        total_real = len(real_paths)
        self._show_progress_popup("AI OCR", f"Đang OCR 0/{total_real} trang...", maximum=max(1, total_real))
        done = 0
        for index, path in enumerate(self.image_paths):
            if self._is_blank_project_page(path):
                self.image_ocr_data[path] = []
                continue
            try:
                self._update_progress_popup(done, f"Đang OCR {done + 1}/{total_real}: {os.path.basename(path)}")
                blocks = self._run_background_call(
                    lambda path=path: self.ocr_manager.run_image_ocr(
                        path,
                        current_lang,
                        ocr_method=self.ocr_method,
                        detect_method=self.detect_method,
                    )
                )
                self.image_ocr_data[path] = blocks
                done += 1
                self._update_progress_popup(done, f"Đã OCR {done}/{total_real}: {os.path.basename(path)}")
                self.show_toast(f'OCR ảnh {index + 1}/{len(self.image_paths)}: {os.path.basename(path)}', '#3498db')
                QApplication.processEvents()
            except Exception as e:
                failed.append((path, str(e)))
        if self.current_image_index >= 0 and self.current_image_index < len(self.image_paths):
            current_path = self.image_paths[self.current_image_index]
            self.ocr_blocks = self.image_ocr_data.get(current_path, [])
            self.sort_blocks()
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # OCR default view: original text
            self._set_display_language(0)
            self.update_display()
        if failed:
            message = "\n".join([f'{os.path.basename(path)}: {error}' for path, error in failed])
            QMessageBox.warning(self, "OCR All gặp lỗi", message)
        else:
            self.show_toast("Hoàn thành AI OCR cho tất cả ảnh", "#2ecc71")
        self._close_progress_popup()

    def _effective_font_family(self, family):
        requested = (family or "").strip()
        fallback = "Comic Sans MS"
        unsupported = {"Fixedsys", "MS Sans Serif", "MS Serif", "Small Fonts", "Terminal", "System"}
        if not requested:
            return fallback
        if requested in unsupported:
            return fallback
        if requested not in QFontDatabase.families():
            return fallback
        return requested

    def _make_block_font(self, block):
        font = QFont(self._effective_font_family(block.font_family), int(block.font_size or 12))
        font.setBold(bool(getattr(block, "font_bold", False)))
        font.setItalic(bool(getattr(block, "font_italic", False)))
        font.setUnderline(bool(getattr(block, "font_underline", False)))
        return font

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

    def _block_transform(self, block):
        transform = QTransform()
        center = block.rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(block.angle)
        transform.translate(-center.x(), -center.y())
        return transform

    def _block_perspective_quad(self, block, apply_rotation=False):
        rect = QRectF(block.rect)
        w = max(1e-6, rect.width())
        h = max(1e-6, rect.height())
        raw = getattr(block, "perspective_corners", [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
        pts = []
        for idx in range(4):
            try:
                nx = float(raw[idx][0])
                ny = float(raw[idx][1])
            except Exception:
                nx, ny = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))[idx]
            pts.append(QPointF(rect.left() + nx * w, rect.top() + ny * h))
        if apply_rotation and float(getattr(block, "angle", 0.0)) != 0.0:
            tf = self._block_transform(block)
            pts = [tf.map(p) for p in pts]
        return pts

    def _set_block_perspective_corner(self, block, corner_index, scene_pos):
        rect = QRectF(block.rect)
        w = max(1e-6, rect.width())
        h = max(1e-6, rect.height())
        local_pos = QPointF(scene_pos)
        inv, ok = self._block_transform(block).inverted()
        if ok:
            local_pos = inv.map(local_pos)
        nx = (local_pos.x() - rect.left()) / w
        ny = (local_pos.y() - rect.top()) / h
        nx = max(-1.0, min(2.0, nx))
        ny = max(-1.0, min(2.0, ny))
        corners = [list(c) for c in getattr(block, "perspective_corners", [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])]
        while len(corners) < 4:
            corners.append([0.0, 0.0])
        corners[int(corner_index)] = [float(nx), float(ny)]
        block.perspective_corners = corners
        block.perspective_enabled = True

    def hit_test_perspective_handle(self, scene_pos, radius=10.0):
        if not self.perspective_warp_mode:
            return None, -1
        selected = [b for b in self.ocr_blocks if b.selected]
        if not selected:
            return None, -1
        r2 = float(radius) * float(radius)
        for block in reversed(selected):
            quad = self._block_perspective_quad(block, apply_rotation=True)
            for idx, pt in enumerate(quad):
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
        width = max(1, int(scene_rect.width()))
        height = max(1, int(scene_rect.height()))
        preview = QPixmap(width, height)
        preview.fill(Qt.GlobalColor.transparent)

        painter = QPainter(preview)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)

        offset = QPointF(-scene_rect.left(), -scene_rect.top())
        self.canvas_preview_offset = offset
        image_x = int(round(offset.x()))
        image_y = int(round(offset.y()))
        painter.drawPixmap(image_x, image_y, base_image)
        return preview, painter, offset



    def _create_mask_path(self, block):
        """Create a QPainterPath from block's mask regions.

        Prefer polygon masks (`mask_polygons`) when present. Only fall back to
        `mask_rects` when polygons are absent. This ensures polygon-based
        clipping behaves as expected and avoids accidental use of rects.
        """
        path = QPainterPath()

        # If polygon masks exist, use them exclusively (preferred)
        if getattr(block, "mask_polygons", None):
            for polygon in block.mask_polygons:
                if isinstance(polygon, list) and len(polygon) >= 3:
                    points = [QPointF(float(pt[0]), float(pt[1])) for pt in polygon]
                    poly_path = QPainterPath()
                    poly_path.moveTo(points[0])
                    for pt in points[1:]:
                        poly_path.lineTo(pt)
                    poly_path.closeSubpath()
                    path.addPath(poly_path)
            return path

        # No polygons, fall back to rect masks if any
        if getattr(block, "mask_rects", None):
            for rect_data in block.mask_rects:
                if len(rect_data) == 4:
                    x, y, w, h = rect_data
                    path.addRect(QRectF(float(x), float(y), float(w), float(h)))

        return path

    def _draw_text_block(self, painter, block, show_selection=False, order_label=None):
        # Apply text render mode with clipping (like Photoshop layer mask)
        # Mode 1: Only show text OUTSIDE mask polygon
        # Mode 2: Only show text INSIDE mask polygon
        clip_path = None
        
        if block.text_render_mode == 1:  # Only outside mask (show exposed parts)
            # Create inverted clip path: block rect with polygon hole
            if block.mask_polygons and len(block.mask_polygons) > 0:
                clip_path = QPainterPath()
                clip_path.addRect(block.rect)
                # Add polygon paths with OddEven rule to create hole effect
                for polygon in block.mask_polygons:
                    if len(polygon) >= 3:
                        points = [QPointF(pt[0], pt[1]) for pt in polygon]
                        poly_path = QPainterPath()
                        poly_path.moveTo(points[0])
                        for pt in points[1:]:
                            poly_path.lineTo(pt)
                        poly_path.closeSubpath()
                        clip_path.addPath(poly_path)
                clip_path.setFillRule(Qt.FillRule.OddEvenFill)
        elif block.text_render_mode == 2:  # Only inside mask
            # Create clip path from polygon
            if block.mask_polygons and len(block.mask_polygons) > 0:
                clip_path = self._create_mask_path(block)
        
        painter.save()

        # Apply clipping before transforms so clip is defined in image coordinates
        if clip_path:
            painter.setClipPath(clip_path)
        else:
            # If mode wants outside-mask and polygons are absent, build holes from rects
            if block.text_render_mode == 1 and (not getattr(block, "mask_polygons", None)) and getattr(block, "mask_rects", None):
                hole_path = QPainterPath()
                hole_path.addRect(block.rect)
                for mr in block.mask_rects:
                    try:
                        mx, my, mw, mh = float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])
                        hole_path.addRect(QRectF(mx, my, mw, mh))
                    except Exception:
                        pass
                hole_path.setFillRule(Qt.FillRule.OddEvenFill)
                painter.setClipPath(hole_path)

        center = block.rect.center()
        painter.translate(center)
        painter.rotate(block.angle)
        painter.translate(-center)
        if not block.background_transparent:
            bg_color = QColor(block.background_color)
            bg_color.setAlphaF(block.background_opacity)
            painter.setBrush(QBrush(bg_color))
            painter.setPen(Qt.PenStyle.NoPen)
            if block.shape == "rectangle":
                painter.drawRect(block.rect)
            elif block.shape == "rounded_rectangle":
                painter.drawRoundedRect(block.rect, block.corner_radius, block.corner_radius)
            elif block.shape == "ellipse":
                painter.drawEllipse(block.rect)

        html = block.html_text.get(self.display_lang_index) if hasattr(block, 'html_text') else None
        if html and not getattr(block, 'vertical_text', False):
            self._draw_rich_text_content(painter, block, html)
        else:
            if not getattr(block, 'has_outline', False) and not getattr(block, 'has_glow', False):
                self._draw_plain_text_content(painter, block, self._display_text_for_block(block))
            else:
                font = self._make_block_font(block)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                path = self._build_text_path(block, font, metrics, self._display_text_for_block(block))

                if block.has_glow:
                    for thickness in range(block.glow_thickness, 0, -2):
                        glow_color = QColor(block.glow_color)
                        alpha = int(40 * (1 - thickness / block.glow_thickness))
                        glow_color.setAlpha(max(0, alpha))
                        painter.strokePath(
                            QPainterPath(path),
                            QPen(
                                glow_color,
                                thickness + (block.outline_thickness if block.has_outline else 0),
                                Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin,
                            ),
                        )
                if block.has_outline:
                    painter.strokePath(
                        path,
                        QPen(
                            block.outline_color,
                            block.outline_thickness,
                            Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin,
                        ),
                    )
                painter.fillPath(path, QBrush(block.text_color))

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

            if self.perspective_warp_mode and block.selected:
                quad = self._block_perspective_quad(block, apply_rotation=False)
                painter.setPen(QPen(QColor(46, 204, 113, 230), 1.5, Qt.PenStyle.SolidLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for i in range(4):
                    painter.drawLine(quad[i], quad[(i + 1) % 4])
                painter.setBrush(QBrush(QColor(46, 204, 113, 220)))
                for pt in quad:
                    painter.drawEllipse(pt, 4.0, 4.0)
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

    def _build_rich_text_doc(self, block, html):
        """Build a QTextDocument from HTML content, sized to fit the block rect."""
        doc = QTextDocument()
        doc.setHtml(html)
        doc.setTextWidth(block.rect.width() - 4)  # small padding
        doc.setDocumentMargin(0)
        # Apply default styling from block if the HTML doesn't specify it
        default_font = self._make_block_font(block)
        doc.setDefaultFont(default_font)
        return doc

    def _build_plain_text_doc(self, block, text):
        """Build a QTextDocument from plain text using the same wrapping as the inline editor."""
        doc = QTextDocument()
        doc.setPlainText(text)
        doc.setTextWidth(max(1, block.rect.width() - 4))
        doc.setDocumentMargin(0)
        default_font = self._make_block_font(block)
        doc.setDefaultFont(default_font)
        text_option = QTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        if getattr(block, "h_align", "center") == "right":
            text_option.setAlignment(Qt.AlignmentFlag.AlignRight)
        elif getattr(block, "h_align", "center") == "center":
            text_option.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            text_option.setAlignment(Qt.AlignmentFlag.AlignLeft)
        doc.setDefaultTextOption(text_option)
        doc.setPageSize(QSizeF(max(1, block.rect.width() - 4), 1_000_000))
        return doc

    def _draw_plain_text_content(self, painter, block, text):
        """Render plain text through QTextDocument so it matches the inline editor layout."""
        doc = self._build_plain_text_doc(block, text)
        r = block.rect
        w = max(1, int(r.width()))
        h = max(1, int(r.height()))
        doc_height = doc.size().height()
        v_align = getattr(block, "v_align", "center")
        if v_align == "top":
            dy = 0
        elif v_align == "bottom":
            dy = max(0, h - doc_height)
        else:
            dy = max(0, (h - doc_height) / 2)
        painter.save()
        painter.translate(2, dy)
        doc.drawContents(painter)
        painter.restore()

    def _draw_rich_text_content(self, painter, block, html):
        """Render rich text with outline/glow effects using QTextDocument → QImage approach."""
        doc = self._build_rich_text_doc(block, html)
        r = block.rect
        w = max(1, int(r.width()))
        h = max(1, int(r.height()))

        # Vertical alignment offset
        doc_height = doc.size().height()
        v_align = getattr(block, "v_align", "center")
        if v_align == "top":
            dy = 0
        elif v_align == "bottom":
            dy = max(0, h - doc_height)
        else:
            dy = max(0, (h - doc_height) / 2)

        needs_effects = block.has_outline or block.has_glow

        if needs_effects:
            # Render text to a transparent QImage for post-processing effects
            text_img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            text_img.fill(Qt.GlobalColor.transparent)
            tp = QPainter(text_img)
            tp.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
            tp.translate(2, dy)  # padding + v-align
            doc.drawContents(tp)
            tp.end()

            # Extract alpha channel for outline/glow
            alpha = text_img.convertToFormat(QImage.Format.Format_Grayscale8)

            if block.has_glow:
                for thickness in range(block.glow_thickness, 0, -2):
                    glow_alpha = int(40 * (1 - thickness / block.glow_thickness))
                    self._draw_text_effect_layer(
                        painter, r, text_img, block.glow_color, glow_alpha,
                        thickness + (block.outline_thickness if block.has_outline else 0)
                    )
            if block.has_outline:
                self._draw_text_effect_layer(
                    painter, r, text_img, block.outline_color, 255,
                    block.outline_thickness
                )
            # Draw the original text on top
            painter.drawImage(int(r.x()), int(r.y()), text_img)
        else:
            # Direct rendering — no effects needed
            painter.save()
            painter.translate(r.x() + 2, r.y() + dy)
            doc.drawContents(painter)
            painter.restore()

    def _draw_text_effect_layer(self, painter, rect, text_img, color, alpha, thickness):
        """Draw an outline/glow layer by offsetting the text image in all directions."""
        w, h = text_img.width(), text_img.height()
        # Create colored version of the text
        colored = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        colored.fill(Qt.GlobalColor.transparent)
        cp = QPainter(colored)
        cp.drawImage(0, 0, text_img)
        cp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        effect_color = QColor(color)
        effect_color.setAlpha(max(0, min(255, alpha)))
        cp.fillRect(colored.rect(), effect_color)
        cp.end()

        # Draw offset copies for stroke effect
        half = max(1, thickness // 2)
        for dx in range(-half, half + 1):
            for dy in range(-half, half + 1):
                if dx * dx + dy * dy <= half * half:
                    painter.drawImage(int(rect.x()) + dx, int(rect.y()) + dy, colored)

    def _build_text_path(self, block, font, metrics, display_text):
        if getattr(block, "vertical_text", False):
            path = self._build_vertical_text_path(block, font, metrics, display_text)
            return self._apply_text_warp(path, block)

        lines = self._wrap_text(display_text, metrics, block.rect.width())
        line_h = metrics.height()
        total_height = len(lines) * line_h
        v_align = getattr(block, "v_align", "center")
        if v_align == "top":
            baseline = block.rect.top() + metrics.ascent()
        elif v_align == "bottom":
            baseline = block.rect.bottom() - total_height + metrics.ascent()
        else:
            baseline = block.rect.top() + (block.rect.height() - total_height) / 2 + metrics.ascent()

        h_align = getattr(block, "h_align", "center")
        path = QPainterPath()
        max_line_width = max(1.0, float(block.rect.width()) - 6.0)
        for index, line in enumerate(lines):
            width = metrics.horizontalAdvance(line)
            y = baseline + index * line_h
            if h_align == "left":
                x = block.rect.left() + 2
                path.addText(x, y, font, line)
            elif h_align == "right":
                x = block.rect.right() - width - 2
                path.addText(x, y, font, line)
            elif h_align == "justify" and index < len(lines) - 1:
                words = [w for w in line.split(" ") if w != ""]
                if len(words) > 1:
                    words_width = sum(metrics.horizontalAdvance(w) for w in words)
                    gap = (max_line_width - words_width) / (len(words) - 1)
                    gap = max(float(metrics.horizontalAdvance(" ")), gap)
                    cursor_x = block.rect.left() + 2
                    for wi, word in enumerate(words):
                        path.addText(cursor_x, y, font, word)
                        cursor_x += metrics.horizontalAdvance(word)
                        if wi < len(words) - 1:
                            cursor_x += gap
                else:
                    x = block.rect.left() + 2
                    path.addText(x, y, font, line)
            elif h_align == "justify":
                x = block.rect.left() + 2
                path.addText(x, y, font, line)
            else:
                x = block.rect.left() + (block.rect.width() - width) / 2
                path.addText(x, y, font, line)
        return self._apply_text_warp(path, block)

    def _build_vertical_text_path(self, block, font, metrics, display_text):
        text = display_text or ""
        row_height = max(1, metrics.height())
        usable_height = max(row_height, int(block.rect.height()) - 8)
        max_rows = max(1, usable_height // row_height)

        columns = []
        current = []
        for char in text:
            if char == "\n":
                if current:
                    columns.append("".join(current))
                    current = []
                continue
            current.append(char)
            if len(current) >= max_rows:
                columns.append("".join(current))
                current = []
        if current or not columns:
            columns.append("".join(current))

        sample_chars = [char for col in columns for char in col if char.strip()]
        column_width = max([metrics.horizontalAdvance(char) for char in sample_chars], default=metrics.horizontalAdvance("M")) + 2
        total_width = len(columns) * column_width
        h_align = getattr(block, "h_align", "center")
        if h_align == "left":
            start_x = block.rect.left() + 2
        elif h_align == "right":
            start_x = block.rect.right() - total_width - 2
        else:
            start_x = block.rect.left() + (block.rect.width() - total_width) / 2

        path = QPainterPath()
        v_align = getattr(block, "v_align", "center")
        for column_index, column in enumerate(columns):
            draw_x = start_x + (len(columns) - 1 - column_index) * column_width
            total_column_height = max(1, len(column)) * row_height
            if v_align == "top":
                start_y = block.rect.top() + metrics.ascent()
            elif v_align == "bottom":
                start_y = block.rect.bottom() - total_column_height + metrics.ascent()
            else:
                start_y = block.rect.top() + (block.rect.height() - total_column_height) / 2 + metrics.ascent()
            for row_index, char in enumerate(column or " "):
                char_width = metrics.horizontalAdvance(char)
                char_x = draw_x + (column_width - char_width) / 2
                char_y = start_y + row_index * row_height
                path.addText(char_x, char_y, font, char)
        return path

    def _apply_text_warp(self, path, block):
        warp_type = getattr(block, "warp_type", "none")
        amount = int(getattr(block, "warp_amount", 0))
        warped = QPainterPath(path)

        if amount != 0 and warp_type != "none":
            rect = QRectF(block.rect)
            width = max(1.0, rect.width())
            height = max(1.0, rect.height())
            amp = (height * 0.35) * (float(amount) / 100.0)
            cx = rect.center().x()
            cy = rect.center().y()
            for i in range(warped.elementCount()):
                el = warped.elementAt(i)
                t = (el.x - rect.left()) / width
                t = max(0.0, min(1.0, t))
                x = float(el.x)
                y = float(el.y)

                if warp_type == "arc":
                    y += -float(np.sin(t * np.pi)) * amp
                elif warp_type == "flag":
                    y += float(np.sin(t * 2.0 * np.pi)) * amp
                elif warp_type == "wave":
                    y += float(np.sin(t * 3.0 * np.pi)) * (amp * 0.8)
                elif warp_type == "bulge":
                    dxn = ((x - cx) / (width * 0.5))
                    dyn = ((y - cy) / (height * 0.5))
                    factor = max(0.0, 1.0 - dxn * dxn - dyn * dyn)
                    y += -amp * factor
                elif warp_type == "twist":
                    theta = (float(amount) / 100.0) * np.pi / 5.0
                    local_t = (t - 0.5) * 2.0
                    rot = theta * local_t
                    dx = x - cx
                    dy = y - cy
                    c = float(np.cos(rot))
                    s = float(np.sin(rot))
                    x = cx + c * dx - s * dy
                    y = cy + s * dx + c * dy

                warped.setElementPositionAt(i, x, y)

        if not bool(getattr(block, "perspective_enabled", False)):
            return warped

        src = np.array(
            [
                [float(block.rect.left()), float(block.rect.top())],
                [float(block.rect.right()), float(block.rect.top())],
                [float(block.rect.right()), float(block.rect.bottom())],
                [float(block.rect.left()), float(block.rect.bottom())],
            ],
            dtype=np.float32,
        )
        quad = self._block_perspective_quad(block, apply_rotation=False)
        dst = np.array([[float(p.x()), float(p.y())] for p in quad], dtype=np.float32)
        try:
            H = cv2.getPerspectiveTransform(src, dst)
        except Exception:
            return warped

        final_path = QPainterPath(warped)
        for i in range(final_path.elementCount()):
            el = final_path.elementAt(i)
            p = np.array([float(el.x), float(el.y), 1.0], dtype=np.float64)
            q = H.dot(p)
            if abs(q[2]) < 1e-8:
                continue
            final_path.setElementPositionAt(i, float(q[0] / q[2]), float(q[1] / q[2]))
        return final_path

    def _present_preview_surface(self, preview, prev_offset=None, prev_h=None, prev_v=None):
        scaled = preview.scaled(
            preview.size() * self.zoom_factor,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.canvas.setPixmap(scaled)
        self.canvas.resize(scaled.size())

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

    def update_display(self):
        if self.pixmap is None:
            return
        prev_offset = QPointF(self.canvas_preview_offset)
        prev_h = self.scroll.horizontalScrollBar().value() if hasattr(self, "scroll") else 0
        prev_v = self.scroll.verticalScrollBar().value() if hasattr(self, "scroll") else 0
        image = self.pixmap.copy()
        if not self.mask_edit_mode and self.show_masking:
            inpainted = self._get_inpainted_image()
            if inpainted is not None:
                image = inpainted.copy()
        preview, painter, offset = self._prepare_preview_surface(image)

        # Mask edit mode: show colored overlay
        if self.mask_edit_mode and self.mask_bitmap is not None:
            h, w = self.mask_bitmap.shape
            overlay = np.zeros((h, w, 4), dtype=np.uint8)
            overlay[self.mask_bitmap > 0] = [0, 150, 255, 100]  # Blue-ish semi-transparent
            qimg = QImage(overlay.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
            mask_pixmap = QPixmap.fromImage(qimg.copy())
            painter.drawPixmap(int(round(offset.x())), int(round(offset.y())), mask_pixmap)
            painter.end()
            self._present_preview_surface(preview, prev_offset, prev_h, prev_v)
            return

        if self.show_textboxes:
            painter.save()
            painter.translate(offset)
            for idx, block in enumerate(self.ocr_blocks, start=1):
                self._draw_text_block(painter, block, show_selection=True, order_label=idx)
            painter.restore()

        painter.end()
        self._present_preview_surface(preview, prev_offset, prev_h, prev_v)

    def _wrap_text(self, text, metrics, width):
        if not text:
            return [""]
        words = text.split()
        if len(words) <= 1 and len(text) > 3:
            lines = []
            current = ""
            for char in text:
                if metrics.horizontalAdvance(current + char) < width - 10:
                    current += char
                else:
                    lines.append(current)
                    current = char
            if current:
                lines.append(current)
            return lines
        lines = []
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if metrics.horizontalAdvance(candidate) < width - 10:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def auto_save_project(self):
        if not self.image_path and not self.image_paths:
            QMessageBox.warning(self, "Chú ý", "Bạn chưa mở ảnh nào để lưu!")
            return
        try:
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks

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
            saved_count = 0
            failed = []

            # If multiple images from same folder: save a single combined JSON named after folder
            if self.image_paths:
                # check all images are from same directory
                base_dir = os.path.dirname(self.image_paths[0]) if self.image_paths else None
                if base_dir and all(os.path.dirname(p) == base_dir for p in self.image_paths):
                    try:
                        folder_name = os.path.basename(base_dir) or "project"
                        out_json = os.path.join(base_dir, f"{folder_name}.json")
                        out_txt = os.path.join(base_dir, f"{folder_name}.txt")
                        # Build image_ocr_data mapping for export_combined_project
                        image_paths_ordered = [p for p in self.image_paths if not self._is_blank_project_page(p)]
                        image_ocr_data = {p: self.image_ocr_data.get(p, []) for p in image_paths_ordered}
                        export_combined_project(image_paths_ordered, image_ocr_data, out_json, out_txt)
                        saved_count = len(image_paths_ordered)
                        self.show_toast(f"✅ Đã lưu project tổng hợp: {os.path.basename(out_json)}")
                    except Exception as e:
                        failed.append((base_dir, str(e)))
                else:
                    # Fallback: save per-image JSONs
                    for path, blocks in targets:
                        try:
                            save_project(path, blocks)
                            saved_count += 1
                        except Exception as e:
                            failed.append((path, str(e)))
            else:
                # Single image: save as before
                for path, blocks in targets:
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
                    "Lưu Project",
                    f"Đã lưu {saved_count}/{len(targets)} trang.\n\nLỗi:\n{details}",
                )
            else:
                if saved_count > 0:
                    # already showed combined notification for that case, but ensure generic toast
                    self.show_toast(f"✅ Đã lưu toàn bộ {saved_count} trang")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi Lưu File", f"Không thể lưu project: {e}")

    def load_project(self):
        path, _ = QFileDialog.getOpenFileName(self, "Mở Project", "", "JSON (*.json)")
        if not path:
            return
        try:
            # ── Case 1: Combined multi-page project ───────────────────────────
            if is_combined_project(path):
                if not self.image_paths:
                    QMessageBox.warning(
                        self, "Chú ý",
                        "Bạn cần mở folder ảnh trước khi load project tổng hợp."
                    )
                    return
                self.save_undo()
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
                    f"✅ Đã load {matched}/{len(self.image_paths)} trang từ project tổng hợp"
                )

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
                    self.pixmap = QPixmap(inferred_path)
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
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", str(e))

    def _render_flat_image(self, path, blocks):
        """Render a flattened image with masking + textboxes for the given path/blocks."""
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return None

        # Save/restore state
        orig_blocks = self.ocr_blocks
        orig_pixmap = self.pixmap
        orig_path = self.image_path
        orig_cache = self._inpaint_cache

        self.ocr_blocks = blocks
        self.pixmap = pixmap
        self.image_path = path
        self._inpaint_cache = None

        image = pixmap.copy()
        painter = QPainter(image)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)

        if self.show_masking:
            inpainted = self._get_inpainted_image()
            if inpainted is not None:
                painter.end()
                image = inpainted.copy()
                painter = QPainter(image)
                painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)

        for block in blocks:
            self._draw_text_block(painter, block, show_selection=False)

        painter.end()

        # Restore state
        self.ocr_blocks = orig_blocks
        self.pixmap = orig_pixmap
        self.image_path = orig_path
        self._inpaint_cache = orig_cache

        return image

    def export_combined_project_action(self):
        """Merge all per-page JSON + TXT into a single combined project file."""
        if not self.image_paths:
            QMessageBox.warning(self, "Chú ý", "Bạn cần mở folder ảnh trước khi xuất project tổng hợp.")
            return

        # Sync current page first
        if self.image_path:
            self.image_ocr_data[self.image_path] = self.ocr_blocks

        # Default output name = folder name
        sample_image = self._first_real_image_path()
        folder = os.path.dirname(sample_image) if sample_image else os.getcwd()
        folder_name = os.path.basename(folder) or "project"
        default_json = os.path.join(folder, folder_name + ".json")

        out_json, _ = QFileDialog.getSaveFileName(
            self, "Xuất Project Tổng Hợp", default_json, "JSON (*.json)"
        )
        if not out_json:
            return
        out_txt = os.path.splitext(out_json)[0] + ".txt"

        overflow_count = len(self.leading_overflow_pages) + len(self.trailing_overflow_pages)
        if overflow_count > 0:
            reply = QMessageBox.question(
                self,
                "Xuất Project Tổng Hợp",
                f"Hiện có {overflow_count} trang dữ liệu bị lệch ngoài phạm vi ảnh đang mở.\n"
                "Khi export, các trang bị lệch này sẽ bị loại bỏ khỏi file JSON/TXT tổng hợp.\n\n"
                "Bạn có muốn tiếp tục không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        try:
            export_combined_project(
                self.image_paths,
                self.image_ocr_data,
                out_json,
                out_txt,
            )
            self.leading_overflow_pages = []
            self.trailing_overflow_pages = []
            self.show_toast(
                f"✅ Đã xuất {len(self.image_paths)} trang → {os.path.basename(out_json)}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Lỗi Xuất Project", str(e))

    def export_flatten(self):
        """Export all images as flattened (translated) images into a subfolder."""
        if not self.image_paths:
            self.show_toast("Không có ảnh nào để xuất!", "#e74c3c")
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
        for path in self.image_paths:
            if self._is_blank_project_page(path):
                continue
            blocks = self.image_ocr_data.get(path, [])
            try:
                flat = self._render_flat_image(path, blocks)
                if flat is None:
                    continue
                name, ext = os.path.splitext(os.path.basename(path))
                out_path = os.path.join(out_dir, f"{name}_translated{ext}")
                flat.save(out_path)
                exported += 1
                self.show_toast(f"Xuất {exported}/{len(self.image_paths)}: {name}_translated{ext}", "#3498db")
                QApplication.processEvents()
            except Exception as e:
                failed.append((path, str(e)))

        if failed:
            msg = "\n".join(f"{os.path.basename(p)}: {e}" for p, e in failed)
            QMessageBox.warning(self, "Xuất gặp lỗi", msg)
        else:
            self.show_toast(f"Đã xuất {exported} ảnh vào {out_dir}", "#2ecc71")

    def import_translation(self):
        if not self.ocr_blocks:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file bản dịch", "", "Text (*.txt)")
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
            QMessageBox.critical(self, "Lỗi", str(e))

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
                    "Nhập OpenAI API key (Cloud GPT):",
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
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False

        if provider == "OpenAI Compatible":
            base_url = "http://localhost:11434/v1"
            if self._is_local_ollama_url(base_url):
                if not self._ensure_ollama_runtime(interactive=True):
                    return False
            # For OpenAI official, need API key; for Ollama/LM Studio, key is optional
            api_key = self.settings.value("openai_api_key", "")
            if "openai.com" in base_url and not api_key:
                api_key, ok = QInputDialog.getText(
                    self, "OpenAI API Key",
                    "Nhập OpenAI API key:",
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
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False
        elif provider == "Gemini":
            api_key = (self.settings.value("gemini_api_key", "") or "").strip()
            if not api_key:
                api_key, ok = QInputDialog.getText(
                    self, "Gemini API Key",
                    "Nhập Google Gemini API key:\n(Lấy tại https://aistudio.google.com/apikey)",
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
                self.translator.allow_model_fallback = False
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                self.settings.remove("gemini_api_key")
                return False
        elif provider == "Google (Deep Translator)":
            try:
                self.translator = ExternalSimpleTranslator(backend="google")
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False
        elif provider == "Bing (translators)":
            try:
                self.translator = ExternalSimpleTranslator(backend="bing")
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False
        elif provider == "Baidu (translators)":
            try:
                self.translator = ExternalSimpleTranslator(backend="baidu")
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False
        elif provider == "Helsinki-NLP (HF)":
            try:
                hf_model = model_name or "Helsinki-NLP/opus-mt-ja-en"
                self.translator = ExternalSimpleTranslator(backend="hf", model_name=hf_model)
                return True
            except Exception as e:
                QMessageBox.critical(self, "Lỗi Translator", str(e))
                return False
        else:
            QMessageBox.warning(self, "Provider không hợp lệ", f"Provider chưa được hỗ trợ: {provider}")
            return False

    def open_api_key_manager(self):
        dialog = ApiKeyManagerDialog(self)
        dialog.exec()
        # Translator must be recreated when key pool/active key changes.
        self.translator = None

    def _load_custom_fonts_from_resources(self):
        fonts_dir = self.runtime_layout.get("fonts_dir", "")
        if not fonts_dir or not os.path.isdir(fonts_dir):
            return
        added = 0
        for name in os.listdir(fonts_dir):
            if not name.lower().endswith((".ttf", ".otf", ".ttc")):
                continue
            path = os.path.join(fonts_dir, name)
            fid = QFontDatabase.addApplicationFont(path)
            if fid != -1:
                added += 1
        if added:
            self.show_toast(f"Đã nạp {added} font từ resources/fonts", "#3498db")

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
            self.show_toast(f"Đang cài dependency: {', '.join(packages)}", "#3498db")
            QApplication.processEvents()
            completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if completed.returncode != 0:
                details = (completed.stderr or completed.stdout or "").strip()
                QMessageBox.critical(self, "Lỗi cài dependency", details[-1500:] if details else "Cài package thất bại")
                return False
            return True
        except Exception as e:
            QMessageBox.critical(self, "Lỗi cài dependency", str(e))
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
            "Thiếu dependency",
            "Provider hiện tại đang thiếu package:\n"
            + "\n".join(f"- {pkg}" for pkg in package_list)
            + "\n\nBạn có muốn cài tự động ngay bây giờ không?",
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
                    "Dependency chưa sẵn sàng",
                    f"Module '{module_name}' chưa được nhận diện sau khi cài. Hãy thử mở lại ứng dụng.",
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

    def _install_ollama_windows(self):
        if platform.system().lower() != "windows":
            QMessageBox.information(
                self,
                "Auto-install Ollama",
                "Auto-install hiện chỉ bật sẵn cho Windows.\n"
                "Linux/macOS: hãy cài theo hướng dẫn tại https://ollama.com/download",
            )
            return False
        if shutil.which("winget") is None:
            QMessageBox.warning(
                self,
                "Thiếu winget",
                "Không tìm thấy winget để cài tự động Ollama.\n"
                "Hãy cài thủ công từ https://ollama.com/download",
            )
            return False
        try:
            self.show_toast("Đang cài Ollama bằng winget...", "#3498db")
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
                    "Cài Ollama thất bại",
                    details[-1500:] if details else "winget install thất bại",
                )
                return False
            return True
        except Exception as e:
            QMessageBox.critical(self, "Cài Ollama thất bại", str(e))
            return False

    def _ensure_ollama_runtime(self, interactive=False):
        cli_ok = self._is_ollama_cli_available()
        server_ok = self._is_ollama_server_reachable()
        if cli_ok and server_ok:
            return True

        if interactive and not cli_ok:
            reply = QMessageBox.question(
                self,
                "Thiếu Ollama",
                "Chưa phát hiện Ollama trên máy.\nBạn có muốn cài tự động ngay bây giờ không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._install_ollama_windows():
                    return False
                cli_ok = self._is_ollama_cli_available()

        if interactive and cli_ok and not server_ok:
            QMessageBox.information(
                self,
                "Ollama chưa chạy",
                "Đã phát hiện Ollama nhưng server chưa chạy trên cổng 11434.\n"
                "Hãy chạy lệnh: ollama serve\n"
                "và tải model: ollama pull gemma3",
            )
            return False

        return cli_ok and server_ok

    def _ensure_hf_model_cached(self, model_name):
        if self._is_hf_model_cached(model_name):
            return True
        reply = QMessageBox.question(
            self,
            "Thiếu model Translator (HF)",
            f"Chưa tìm thấy model '{model_name}' trong thư mục local model.\n"
            "Bạn có muốn tải model này ngay bây giờ không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.show_toast(f"Đang tải model HF: {model_name}", "#3498db")
            QApplication.processEvents()
            temp_translator = ExternalSimpleTranslator(backend="hf", model_name=model_name)
            temp_translator.translate_batch(["テスト"], source="ja", target="en")
            return True
        except Exception as e:
            QMessageBox.critical(self, "Lỗi tải model HF", str(e))
            return False

    def check_and_setup_ai_runtime(self):
        """Check/install dependencies and OCR/translator models for portable setup."""
        self.runtime_layout = ensure_runtime_directories()
        core_missing, translator_missing = self._collect_missing_by_category()
        missing_packages = core_missing + translator_missing

        dep_report = ["Kiểm tra dependency:"]
        dep_report.append("- OCR/Core: OK" if not core_missing else "- OCR/Core thiếu: " + ", ".join(core_missing))
        dep_report.append("- Translator: OK" if not translator_missing else "- Translator thiếu: " + ", ".join(translator_missing))

        if missing_packages:
            reply = QMessageBox.question(
                self,
                "Thiếu dependency",
                "\n".join(dep_report)
                + "\n\nTổng package cần cài:\n"
                + "\n".join(f"- {pkg}" for pkg in missing_packages)
                + "\n\nBạn có muốn cài tự động ngay bây giờ không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                if not self._install_packages_runtime(missing_packages):
                    return
            else:
                return
        else:
            QMessageBox.information(self, "Dependency", "OCR/Core và Translator dependency đều đã sẵn sàng.")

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
                "Thiếu model OCR",
                "Thiếu các model OCR:\n"
                + "\n".join(f"- {name}" for name in ocr_missing)
                + "\n\nBạn có muốn tải/cài ngay bây giờ không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    self.show_toast("Đang tải model OCR...", "#3498db")
                    QApplication.processEvents()
                    self.ocr_manager.ensure_models()
                except Exception as e:
                    QMessageBox.critical(self, "Lỗi tải model OCR", str(e))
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
                "Thiếu model Translator (HF)",
                "Thiếu các model HF:\n"
                + "\n".join(f"- {name}" for name in missing_hf_models)
                + "\n\nBạn có muốn tải tất cả ngay bây giờ không?",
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
        ollama_lines.append(f"- Ollama CLI: {'OK' if ollama_cli else 'Thiếu'}")
        ollama_lines.append(f"- Ollama server (localhost:11434): {'OK' if ollama_server else 'Chưa chạy'}")

        if not ollama_cli:
            reply = QMessageBox.question(
                self,
                "Thiếu Ollama",
                "Kiểm tra OpenAI Compatible (local) phát hiện:\n"
                + "\n".join(ollama_lines)
                + "\n\nBạn có muốn cài Ollama tự động không?",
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
                "Ollama chưa chạy",
                "Ollama đã cài nhưng server chưa chạy.\n"
                "Hãy chạy: ollama serve\n"
                "Sau đó pull model ví dụ: ollama pull gemma3",
            )

        info = (
            "Môi trường AI đã sẵn sàng.\n\n"
            f"Fonts: {self.runtime_layout['fonts_dir']}\n"
            f"Models: {self.runtime_layout['models_dir']}\n"
            f"Cache: {self.runtime_layout['cache_dir']}\n"
            f"Ollama CLI: {'OK' if ollama_cli else 'Thiếu'}\n"
            f"Ollama server: {'OK' if ollama_server else 'Chưa chạy'}"
        )
        QMessageBox.information(self, "AI Runtime OK", info)

    def _get_source_lang(self):
        """Get source language from translate tab, or fall back to OCR lang."""
        idx = self.ribbon.trans_source_combo.currentIndex()
        items = self.ribbon._lang_items
        if idx > 0 and idx < len(items):
            return items[idx][1]
        # Auto: derive from OCR language combo
        lang_map = {"Tiếng Nhật": "ja", "Tiếng Anh": "en", "Tiếng Việt": "vi"}
        return lang_map.get(self.lang_combo.currentText(), "ja")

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
            self.show_toast("Không có text block nào để dịch!", "#e74c3c")
            return
        if not self._ensure_translator():
            return
        self.save_undo()
        texts = [block.text for block in self.ocr_blocks]
        source = self._get_source_lang()
        target = self._get_target_lang()

        self.show_toast(f"Đang dịch {len(texts)} blocks ({source}→{target})...", "#3498db")
        QApplication.processEvents()

        try:
            # Update translator style if changed
            self.translator.custom_prompt = STYLE_PRESETS.get(self.style_combo.currentText(), "")
            self._show_progress_popup(
                "AI Translate",
                f"Đang dịch {len(texts)} blocks ({source}→{target})...",
            )
            if self._is_offline_translate_mode():
                translations = []
                for idx, text in enumerate(texts, start=1):
                    self._update_progress_popup(
                        idx - 1,
                        f"Offline: dịch block {idx}/{len(texts)}",
                        len(texts),
                    )
                    out, _, _ = self._translate_texts_best_effort(
                        [text], source, target, f"current-block-{idx}"
                    )
                    translations.append(out[0] if out else text)
                self._update_progress_popup(len(texts), "Hoàn tất", len(texts))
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

            # Apply translation visual style: explicit selection, or fallback Default/hardcoded.
            style_name = self._resolve_translation_visual_style_name()
            if style_name:
                self._apply_visual_style_to_blocks(self.ocr_blocks, style_name)

            self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.block_list_panel.update_blocks(self.ocr_blocks)
            # Switch display to active translation slot.
            self._set_display_language(2 if target_slot == 1 else 1)
            self.show_toast(f"Đã dịch xong {len(translations)} blocks!", "#2ecc71")
        except QuotaExceededError as e:
            QMessageBox.warning(
                self, "Hết Quota",
                f"{e}\n\nGợi ý:\n"
                "- Chờ quota reset (thường 1 phút hoặc 1 ngày)\n"
                "- Chuyển sang provider 'OpenAI Compatible' với Ollama (miễn phí, chạy local)\n"
                "- Dùng API key trả phí"
            )
        except Exception as e:
            QMessageBox.critical(self, "Lỗi Dịch", str(e))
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

    def _translate_texts_best_effort(self, texts, source, target, label="chunk"):
        """Translate best-effort without extra retries: failed chunks keep original text."""
        if not texts:
            return [], [], []
        try:
            translated = self._run_translation_request(texts, source, target)
            if len(translated) != len(texts):
                usable = min(len(texts), len(translated))
                kept = list(texts)
                failed = [True] * len(texts)

                # Keep the translated prefix instead of dropping the whole request.
                for i in range(usable):
                    kept[i] = translated[i]
                    failed[i] = False

                errors = [f"{label}: partial {usable}/{len(texts)} (mismatch size)"]
                print(
                    f"[AI Translate] {label}: mismatch {len(translated)}/{len(texts)} -> keep partial, keep original for failed",
                    flush=True,
                )
                return kept, failed, errors
            return translated, [False] * len(texts), []
        except PartialTranslationsError as e:
            kept = list(texts)
            failed = [True] * len(texts)
            usable = min(len(texts), len(e.translations))
            for i in range(usable):
                kept[i] = e.translations[i]
                failed[i] = False
            msg = f"{label}: partial {usable}/{len(texts)}"
            print(f"[AI Translate] {msg}", flush=True)
            return kept, failed, [msg]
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

    def _translate_pages_batched(self, pages_with_data, source, target, progress_callback=None):
        """Translate page list using merged requests under prompt token budget."""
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
            max_prompt_tokens = None
        else:
            max_prompt_tokens = int(self.settings.value("translate_max_prompt_tokens", DEFAULT_MAX_PROMPT_TOKENS))
            batches = self._build_translation_batches(pages_with_data, source, target, max_prompt_tokens)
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

        total_failed_items = 0
        failure_logs = []
        target_slot = self._active_translation_slot()

        for req_idx, batch in enumerate(batches, start=1):
            if progress_callback:
                progress_callback(req_idx - 1, len(batches), batch)
            sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:3])
            if len(batch["page_paths"]) > 3:
                sample_pages += ", ..."
            print(
                f"[AI Translate] Request {req_idx}/{len(batches)} | pages={len(batch['page_paths'])} | blocks={len(batch['texts'])} | est_tokens={batch['est_tokens']} | {sample_pages}",
                flush=True,
            )

            translations, failed_flags, errors = self._translate_texts_best_effort(
                batch["texts"], source, target, f"request-{req_idx}"
            )
            if errors:
                failure_logs.extend(errors)

            batch_failed = sum(1 for f in failed_flags if f)
            total_failed_items += batch_failed
            if batch_failed:
                print(
                    f"[AI Translate] Request {req_idx} partial: failed_items={batch_failed}, translated_items={len(batch['texts']) - batch_failed}",
                    flush=True,
                )

            cursor = 0
            cursor_failed = 0
            page_texts = {}
            page_trans = {}
            for seg in batch["segments"]:
                seg_len = seg["end"] - seg["start"]
                seg_trans = translations[cursor:cursor + seg_len]
                seg_failed = failed_flags[cursor_failed:cursor_failed + seg_len]
                cursor += seg_len
                cursor_failed += seg_len
                block_slice = seg["blocks"][seg["start"]:seg["end"]]
                for block, trans, failed_item in zip(block_slice, seg_trans, seg_failed):
                    if failed_item:
                        continue  # Keep existing translation untouched on failed items.
                    while len(block.translations) <= target_slot:
                        block.translations.append("")
                    block.translations[target_slot] = trans

                page_name = os.path.basename(seg["path"])
                for src_text, out_text, failed_item in zip(seg["texts"], seg_trans, seg_failed):
                    if failed_item:
                        continue
                    page_texts.setdefault(page_name, []).append(src_text)
                    page_trans.setdefault(page_name, []).append(out_text)

            if page_texts and page_trans:
                self.context_memory.update_from_translation(page_texts, page_trans)

            if progress_callback:
                progress_callback(req_idx, len(batches), batch)

        style_name = self._resolve_translation_visual_style_name()
        if style_name:
            for _, blocks in pages_with_data:
                self._apply_visual_style_to_blocks(blocks, style_name)

        if failure_logs:
            preview = "\n".join(failure_logs[:5])
            print(f"[AI Translate] Sample failures:\n{preview}", flush=True)

        return len(batches), total_blocks, total_failed_items

    def translate_all(self):
        """Translate all pages using Gemini AI with context memory."""
        if not self.image_paths:
            self.show_toast("Không có ảnh nào để dịch!", "#e74c3c")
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
            self.show_toast("Chưa có OCR data! Hãy chạy OCR trước.", "#e74c3c")
            return
        if not self._ensure_translator():
            return

        source = self._get_source_lang()
        target = self._get_target_lang()
        self.translator.custom_prompt = STYLE_PRESETS.get(self.style_combo.currentText(), "")

        total = len(pages_with_data)
        reply = QMessageBox.question(
            self, "Dịch tất cả",
            f"Dịch {total} trang ({source}→{target})?\n"
            f"Style: {self.style_combo.currentText()}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.save_undo()

        total_blocks = sum(len(blocks) for _, blocks in pages_with_data)
        self.show_toast(
            f"Đang dịch {total_blocks} blocks từ {total} trang ({source}→{target})...", "#3498db"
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
                f"Đang dịch {total_blocks} blocks từ {total} trang...",
                maximum=max(1, len(planned_batches)),
            )

            def _progress(done, total_req, batch):
                sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:2])
                if len(batch["page_paths"]) > 2:
                    sample_pages += ", ..."
                current_req = done if done >= total_req else done + 1
                self._update_progress_popup(
                    done,
                    f"Đang dịch request {current_req}/{total_req} | {sample_pages}",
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
                self, "Hết Quota",
                f"{e}\n\nGợi ý: Chuyển sang 'OpenAI Compatible' hoặc chờ quota reset."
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
            QMessageBox.warning(self, "Dịch gặp lỗi", msg)
        elif failed_items > 0:
            self.show_toast(
                f"Dịch xong một phần: {total_blocks - failed_items}/{total_blocks} blocks thành công",
                "#f39c12",
            )
        else:
            self.show_toast(f"Đã dịch xong {total_blocks} blocks / {total} trang!", "#2ecc71")
        self._close_progress_popup()

    def _ask_page_range(self, total_pages):
        dialog = QDialog(self)
        dialog.setWindowTitle("Chọn khoảng trang")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()

        start_spin = QSpinBox(dialog)
        start_spin.setRange(1, total_pages)
        start_spin.setValue(1)
        end_spin = QSpinBox(dialog)
        end_spin.setRange(1, total_pages)
        end_spin.setValue(total_pages)

        form.addRow("Từ trang:", start_spin)
        form.addRow("Đến trang:", end_spin)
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
            self.show_toast("Không có ảnh nào để dịch!", "#e74c3c")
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
            self.show_toast("Chưa có OCR data! Hãy chạy OCR trước.", "#e74c3c")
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
            self.show_toast(f"Không có trang có OCR data trong khoảng {start_page}-{end_page}!", "#e74c3c")
            return
        
        if not self._ensure_translator():
            return
        
        source = self._get_source_lang()
        target = self._get_target_lang()
        self.translator.custom_prompt = STYLE_PRESETS.get(self.style_combo.currentText(), "")
        
        total = len(pages_in_range)
        reply = QMessageBox.question(
            self, "Dịch trang",
            f"Dịch trang {start_page}-{end_page} ({total} trang, {source}→{target})?\n"
            f"Style: {self.style_combo.currentText()}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        
        self.save_undo()

        total_blocks = sum(len(blocks) for _, blocks in pages_in_range)
        self.show_toast(
            f"Đang dịch {total_blocks} blocks từ {total} trang ({source}→{target})...", "#3498db"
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
                f"Đang dịch {total_blocks} blocks từ trang {start_page}-{end_page}...",
                maximum=max(1, len(planned_batches)),
            )

            def _progress(done, total_req, batch):
                sample_pages = ", ".join(os.path.basename(p) for p in batch["page_paths"][:2])
                if len(batch["page_paths"]) > 2:
                    sample_pages += ", ..."
                current_req = done if done >= total_req else done + 1
                self._update_progress_popup(
                    done,
                    f"Đang dịch request {current_req}/{total_req} | {sample_pages}",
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
                self, "Hết Quota",
                f"{e}\n\nGợi ý: Chuyển sang 'OpenAI Compatible' hoặc chờ quota reset."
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
            QMessageBox.warning(self, "Dịch gặp lỗi", msg)
        elif failed_items > 0:
            self.show_toast(
                f"Dịch xong một phần: {total_blocks - failed_items}/{total_blocks} blocks thành công",
                "#f39c12",
            )
        else:
            self.show_toast(f"Đã dịch xong {total_blocks} blocks / {total} trang!", "#2ecc71")
        self._close_progress_popup()

    def _refresh_trans_visual_styles(self):
        """Populate translate visual style combo from saved styles."""
        self.ribbon.trans_visual_style_combo.blockSignals(True)
        self.ribbon.trans_visual_style_combo.clear()
        self.ribbon.trans_visual_style_combo.addItem("(chọn style)")
        styles = self.settings.value("saved_styles", {}, type=dict)
        if styles:
            self.ribbon.trans_visual_style_combo.addItems(styles.keys())
        self.ribbon.trans_visual_style_combo.blockSignals(False)

    def _hardcoded_default_style_data(self):
        return {
            "font_family": "Comic Sans MS",
            "font_size": 12,
            "vertical_text": False,
            "h_align": "center",
            "v_align": "center",
            "font_bold": False,
            "font_italic": False,
            "font_underline": False,
            "warp_type": "none",
            "warp_amount": 0,
            "text_color": "#000000",
            "has_outline": True,
            "outline_color": "#ffffff",
            "outline_thickness": 4,
            "has_glow": False,
            "glow_color": "#ffffff",
            "glow_thickness": 10,
            "bg_transparent": True,
            "background_color": "#ffffff",
            "background_opacity": 1.0,
            "shape": "rectangle",
            "corner_radius": 10,
        }

    def _resolve_translation_visual_style_name(self):
        """Resolve style used after translation.

        Priority:
        1) If 'Áp Visual Style' is checked -> style picked in combo.
        2) If unchecked -> saved style named 'Default' (case-insensitive).
        3) Fallback -> hardcoded built-in default style.
        """
        if self.ribbon.btn_apply_trans_style.isChecked():
            selected = self.ribbon.trans_visual_style_combo.currentText().strip()
            if selected and selected != "(chọn style)":
                return selected
            return None

        styles = self.settings.value("saved_styles", {}, type=dict) or {}
        lowered = {str(name).strip().lower(): name for name in styles.keys()}
        if "default" in lowered:
            return lowered["default"]
        return "__hardcoded_default__"

    def _apply_visual_style_to_blocks(self, blocks, style_name):
        """Apply a saved visual style to a list of blocks."""
        if not style_name or style_name == "(chọn style)":
            return

        if style_name == "__hardcoded_default__":
            preset = self._hardcoded_default_style_data()
        else:
            styles = self.settings.value("saved_styles", {}, type=dict)
            preset = styles.get(style_name)
            if not preset:
                return
        
        for block in blocks:
            block.font_family = self._effective_font_family(preset.get("font_family", block.font_family))
            block.font_size = preset.get("font_size", block.font_size)
            block.vertical_text = bool(preset.get("vertical_text", getattr(block, "vertical_text", False)))
            block.h_align = preset.get("h_align", getattr(block, "h_align", "center"))
            block.v_align = preset.get("v_align", getattr(block, "v_align", "center"))
            block.font_bold = bool(preset.get("font_bold", getattr(block, "font_bold", False)))
            block.font_italic = bool(preset.get("font_italic", getattr(block, "font_italic", False)))
            block.font_underline = bool(preset.get("font_underline", getattr(block, "font_underline", False)))
            block.warp_type = preset.get("warp_type", getattr(block, "warp_type", "none"))
            block.warp_amount = int(preset.get("warp_amount", getattr(block, "warp_amount", 0)))
            block.text_color = QColor(preset.get("text_color", block.text_color.name()))
            block.has_outline = preset.get("has_outline", block.has_outline)
            block.outline_color = QColor(preset.get("outline_color", block.outline_color.name()))
            block.outline_thickness = preset.get("outline_thickness", block.outline_thickness)
            block.has_glow = preset.get("has_glow", block.has_glow)
            block.glow_color = QColor(preset.get("glow_color", block.glow_color.name()))
            block.glow_thickness = preset.get("glow_thickness", block.glow_thickness)
            block.background_transparent = preset.get("bg_transparent", block.background_transparent)
            block.background_color = QColor(preset.get("background_color", block.background_color.name()))
            block.background_opacity = preset.get("background_opacity", block.background_opacity)
            block.shape = preset.get("shape", block.shape)
            block.corner_radius = preset.get("corner_radius", block.corner_radius)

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
            block.font_family = self._effective_font_family(dialog.font_combo.currentFont().family())
            block.font_size = dialog.size_spin.value()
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
        editor.attach_toolbar(self._format_toolbar)
        self._inline_editor = editor

    def _on_inline_editing_finished(self, block, html):
        """Called when inline editor commits changes."""
        self.save_undo()
        if not hasattr(block, 'html_text'):
            block.html_text = {}
        block.html_text[self.display_lang_index] = html

        # Also update plain text for backward compatibility / export
        editor = self._inline_editor
        if editor:
            plain = editor.toPlainText()
            if self.display_lang_index == 1:
                while len(block.translations) < 1:
                    block.translations.append("")
                block.translations[0] = plain
            elif self.display_lang_index == 2:
                while len(block.translations) < 2:
                    block.translations.append("")
                block.translations[1] = plain
            else:
                block.text = plain

        self._inline_editor = None
        self.update_display()
        self.block_list_panel.update_blocks(self.ocr_blocks)

    def _on_inline_editing_cancelled(self):
        """Called when inline editor is cancelled (Esc)."""
        self._inline_editor = None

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
        new_block = TextBlock(united, combined)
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

    def _ask_scope(self, title="Phạm vi"):
        reply = QMessageBox.question(
            self,
            title,
            "Áp dụng cho tất cả trang?\n(No = chỉ trang hiện tại)",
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
            self.find_replace_dialog.set_status("Nhập từ/cụm từ cần tìm", "#e67e22")
            return
        try:
            self._fr_refresh_matches_if_needed(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(f"Regex không hợp lệ: {e}", "#e74c3c")
            return

        if not self._fr_matches:
            self.find_replace_dialog.set_status(f"Không tìm thấy '{opts['keyword']}'", "#e74c3c")
            return

        if prev:
            if self._fr_cursor <= 0:
                if opts.get("wrap"):
                    self._fr_cursor = len(self._fr_matches) - 1
                else:
                    self.find_replace_dialog.set_status("Đã tới kết quả đầu tiên", "#e67e22")
                    return
            else:
                self._fr_cursor -= 1
        else:
            if self._fr_cursor >= len(self._fr_matches) - 1:
                if opts.get("wrap"):
                    self._fr_cursor = 0
                else:
                    self.find_replace_dialog.set_status("Đã tới kết quả cuối cùng", "#e67e22")
                    return
            else:
                self._fr_cursor += 1

        match = self._fr_matches[self._fr_cursor]
        self._fr_focus_match(match)
        self.find_replace_dialog.set_status(
            f"Kết quả {self._fr_cursor + 1}/{len(self._fr_matches)}",
            "#3498db",
        )

    def _fr_count_matches(self):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status("Nhập từ/cụm từ cần tìm", "#e67e22")
            return
        try:
            matches = self._fr_collect_matches(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(f"Regex không hợp lệ: {e}", "#e74c3c")
            return
        self._fr_matches = matches
        self._fr_cursor = -1
        self._fr_signature = self._fr_signature_from_options(opts)
        self.find_replace_dialog.set_status(f"Tổng {len(matches)} kết quả", "#3498db")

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
            self.find_replace_dialog.set_status("Nhập từ/cụm từ cần tìm", "#e67e22")
            return
        try:
            self._fr_refresh_matches_if_needed(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(f"Regex không hợp lệ: {e}", "#e74c3c")
            return
        if not self._fr_matches:
            self.find_replace_dialog.set_status("Không có kết quả để thay", "#e74c3c")
            return
        if self._fr_cursor < 0:
            self._fr_cursor = 0

        self.save_undo()
        replaced = self._fr_apply_replace_to_match(self._fr_matches[self._fr_cursor], opts)
        if replaced:
            self.block_list_panel.update_blocks(self.ocr_blocks)
            self.update_display()
            self.find_replace_dialog.set_status("Đã thay 1 mục", "#2ecc71")
            # Content changed -> force recount for next navigation.
            self._fr_signature = None
        else:
            self.find_replace_dialog.set_status("Không thể thay mục hiện tại", "#e67e22")

    def _fr_replace_and_find_next(self):
        self._fr_replace_current()
        self._fr_find_next(prev=False)

    def _fr_replace_all(self):
        if not self.find_replace_dialog:
            return
        opts = self._fr_options()
        if not opts or not opts.get("keyword"):
            self.find_replace_dialog.set_status("Nhập từ/cụm từ cần tìm", "#e67e22")
            return
        try:
            regex = self._fr_build_pattern(opts)
        except re.error as e:
            self.find_replace_dialog.set_status(f"Regex không hợp lệ: {e}", "#e74c3c")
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
        self.find_replace_dialog.set_status(f"Đã thay tổng cộng {replaced_count} lần", "#2ecc71")

    def replace_font_across_pages(self):
        from PyQt6.QtGui import QFontDatabase

        used_fonts = sorted({
            block.font_family
            for path, blocks in self._iter_blocks_with_scope(all_pages=True)
            for block in blocks
            if block.font_family
        })
        if not used_fonts:
            QMessageBox.information(self, "Thay font", "Không có block nào để thay font.")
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
        self.show_toast(f"Đã thay font cho {changed} block", "#2ecc71")

    def _block_matches_style(self, block, preset):
        return (
            block.font_family == preset.get("font_family", block.font_family)
            and int(block.font_size) == int(preset.get("font_size", block.font_size))
            and bool(getattr(block, "vertical_text", False)) == bool(preset.get("vertical_text", getattr(block, "vertical_text", False)))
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
        block.font_family = self._effective_font_family(preset.get("font_family", block.font_family))
        block.font_size = preset.get("font_size", block.font_size)
        block.vertical_text = bool(preset.get("vertical_text", getattr(block, "vertical_text", False)))
        block.h_align = preset.get("h_align", getattr(block, "h_align", "center"))
        block.v_align = preset.get("v_align", getattr(block, "v_align", "center"))
        block.font_bold = bool(preset.get("font_bold", getattr(block, "font_bold", False)))
        block.font_italic = bool(preset.get("font_italic", getattr(block, "font_italic", False)))
        block.font_underline = bool(preset.get("font_underline", getattr(block, "font_underline", False)))
        block.warp_type = preset.get("warp_type", getattr(block, "warp_type", "none"))
        block.warp_amount = int(preset.get("warp_amount", getattr(block, "warp_amount", 0)))
        block.text_color = QColor(preset.get("text_color", block.text_color.name()))
        block.has_outline = preset.get("has_outline", block.has_outline)
        block.outline_color = QColor(preset.get("outline_color", block.outline_color.name()))
        block.outline_thickness = preset.get("outline_thickness", block.outline_thickness)
        block.has_glow = preset.get("has_glow", block.has_glow)
        block.glow_color = QColor(preset.get("glow_color", block.glow_color.name()))
        block.glow_thickness = preset.get("glow_thickness", block.glow_thickness)
        block.background_transparent = preset.get("bg_transparent", block.background_transparent)
        block.background_color = QColor(preset.get("background_color", block.background_color.name()))
        block.background_opacity = preset.get("background_opacity", block.background_opacity)
        block.shape = preset.get("shape", block.shape)
        block.corner_radius = preset.get("corner_radius", block.corner_radius)

    def replace_style_across_pages(self):
        styles = self.settings.value("saved_styles", {}, type=dict)
        if len(styles) < 2:
            QMessageBox.information(self, "Thay style", "Cần ít nhất 2 style đã lưu để thay thế.")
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
        self.show_toast(f"Đã thay style cho {changed} block", "#2ecc71")

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and obj in (self.scroll, self.scroll.viewport(), self.canvas, self.canvas_container):
            key = event.key()
            modifiers = event.modifiers()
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
                selected = [b for b in self.ocr_blocks if b.selected]
                if not selected:
                    self.show_toast("Hãy chọn ít nhất 1 text box trước khi Ctrl+T", "#e67e22")
                    return
                self.perspective_warp_mode = not self.perspective_warp_mode
                if self.perspective_warp_mode and self.mask_edit_mode:
                    self.toggle_mask_edit_mode(False)
                state = "BẬT" if self.perspective_warp_mode else "TẮT"
                self.show_toast(
                    f"Perspective Warp (Ctrl+T): {state} - kéo 4 góc xanh để chỉnh",
                    "#27ae60" if self.perspective_warp_mode else "#7f8c8d",
                )
                self.update_display()
                return
            if key == Qt.Key.Key_0:
                self._set_display_language(0)
                return
            if key == Qt.Key.Key_1:
                self._set_display_language(1)
                return
            if key == Qt.Key.Key_2:
                self._set_display_language(2)
                return
            if key == Qt.Key.Key_A:
                for block in self.ocr_blocks:
                    block.selected = True
                self.update_display()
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
            if key == Qt.Key.Key_Z:
                if self.undo_stack:
                    snapshot = self.undo_stack.pop()
                    target_path = snapshot['image_path']
                    # Save redo for the target page
                    target_blocks = self.image_ocr_data.get(target_path, self.ocr_blocks)
                    if target_path == self.image_path:
                        target_blocks = self.ocr_blocks
                    self.redo_stack.append({
                        'image_path': target_path,
                        'blocks': [copy.deepcopy(block.to_dict()) for block in target_blocks],
                    })
                    restored = [TextBlock.from_dict(item) for item in snapshot['blocks']]
                    self.image_ocr_data[target_path] = restored
                    if target_path == self.image_path:
                        self.ocr_blocks = restored
                        self.update_display()
                        self.block_list_panel.update_blocks(self.ocr_blocks)
                    else:
                        # Switch to the page where the action happened
                        idx = self.image_paths.index(target_path) if target_path in self.image_paths else -1
                        if idx >= 0:
                            self.thumbnail_panel.select_image(idx)
                return
            if key == Qt.Key.Key_Y:
                if self.redo_stack:
                    snapshot = self.redo_stack.pop()
                    target_path = snapshot['image_path']
                    target_blocks = self.image_ocr_data.get(target_path, self.ocr_blocks)
                    if target_path == self.image_path:
                        target_blocks = self.ocr_blocks
                    self.undo_stack.append({
                        'image_path': target_path,
                        'blocks': [copy.deepcopy(block.to_dict()) for block in target_blocks],
                    })
                    restored = [TextBlock.from_dict(item) for item in snapshot['blocks']]
                    self.image_ocr_data[target_path] = restored
                    if target_path == self.image_path:
                        self.ocr_blocks = restored
                        self.update_display()
                        self.block_list_panel.update_blocks(self.ocr_blocks)
                    else:
                        idx = self.image_paths.index(target_path) if target_path in self.image_paths else -1
                        if idx >= 0:
                            self.thumbnail_panel.select_image(idx)
                return
        if key == Qt.Key.Key_G:
            self.group_selected()
        elif key == Qt.Key.Key_T and not ctrl:
            self.textbox_btn.setChecked(not self.textbox_btn.isChecked())
            self.toggle_textboxes(self.textbox_btn.isChecked())
        elif key == Qt.Key.Key_E and not ctrl:
            self.toggle_mask_edit_mode(not self.mask_edit_mode)
        elif key == Qt.Key.Key_X and not ctrl and self.mask_edit_mode:
            self.mask_brush_erase = not self.mask_brush_erase
            mode = "TẨY" if self.mask_brush_erase else "VẼ"
            self.show_toast(f"Mask mode: {mode}", "#e67e22")
        elif key == Qt.Key.Key_Return and self.mask_edit_mode:
            self.toggle_mask_edit_mode(False)
        elif key == Qt.Key.Key_Delete:
            self.save_undo()
            self.ocr_blocks = [block for block in self.ocr_blocks if not block.selected]
            if self.image_path:
                self.image_ocr_data[self.image_path] = self.ocr_blocks
            self.update_display()
            self.block_list_panel.update_blocks(self.ocr_blocks)
        elif key == Qt.Key.Key_BracketLeft:
            self.save_undo()
            for block in self.ocr_blocks:
                if block.selected:
                    block.font_size = max(1, block.font_size - 1)
            self.update_display()
        elif key == Qt.Key.Key_BracketRight:
            self.save_undo()
            for block in self.ocr_blocks:
                if block.selected:
                    block.font_size += 1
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
        if self.mask_edit_mode:
            # Scroll to change brush size in mask edit mode
            delta = event.angleDelta().y()
            if delta > 0:
                self.mask_brush_size = min(200, self.mask_brush_size + 5)
            else:
                self.mask_brush_size = max(3, self.mask_brush_size - 5)
            self.show_toast(f"Brush size: {self.mask_brush_size}", "#e67e22")
            return
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.zoom_factor *= 1.1 if event.angleDelta().y() > 0 else 0.9
            self.update_display()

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
                self.lang_combo.currentText(),
                ocr_method=self.ocr_method,
                polygon=normalized_polygon,
            )
            if result:
                self.save_undo()
                self.ocr_blocks.append(result)
                self.sort_blocks()
                self.image_ocr_data[self.image_path] = self.ocr_blocks
                self.update_display()
                self.block_list_panel.update_blocks(self.ocr_blocks)
        except Exception as e:
            QMessageBox.critical(self, "Lỗi quét vùng thủ công", str(e))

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
