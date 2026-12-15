from manga_editor import i18n
from manga_editor.i18n import tr, untr

i18n.init_from_settings("MyMangaTool", "MangaReader")  # before the UI modules: their class-level texts are translated on import
import copy
import json
import math
import os
import queue
import sys
import tempfile
import time

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSettings, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QImage,
    QImageReader,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
import numpy as np
from PyQt6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from manga_editor.models import TRANSPARENT_MASK_COLOR, TextBlock, normalize_mask_fill_color
from manga_editor.builtin_fonts import register_builtin_fonts
from manga_editor.font_library import load_user_fonts
from manga_editor.busy import busy_dialog, run_blocking
from manga_editor.project_io import load_project, load_combined_project, is_combined_project, load_mgt
from manga_editor.mgt_format import LAYER_KEY, MGT_EXTENSION, MgtArchive, is_mgt, is_mgt_path, write_mgt
from manga_editor.dialogs import ReplaceFontDialog
from manga_editor.reader_edit_panel import ReaderEditPanel
from manga_editor.media_import import ARCHIVE_EXTENSIONS, IMAGE_EXTENSIONS, ArchiveStream
from manga_editor.project_io import default_project_path
from manga_editor.reader_ribbon import ReaderRibbon
from manga_editor.reading_position import ReadingPositions
from manga_editor import text_fx
from manga_editor.block_text import BlockTextRenderer
from manga_editor.image_io import load_pixmap, oriented_image_size, swaps_axes
from manga_editor.icons import icon as icon_for
from manga_editor.ribbon_widgets import set_tip
from manga_editor.theme import apply_app_theme, enable_dark_title_bar




# ─────────────────────────────────────────────────────────────────────────────
# MangaPage – widget that displays one image with its text-blocks overlay
# ─────────────────────────────────────────────────────────────────────────────

class MangaPage(BlockTextRenderer, QWidget):
    _vector_scale = None

    @property
    def zoom_factor(self):
        return self.viewer.zoom_factor

    @property
    def display_lang_index(self):
        return self.viewer.get_text_slot()

    def __init__(self, img_path, json_path, parent_viewer, auto_load_json=True):
        super().__init__()
        self.viewer = parent_viewer
        self._cache_owner = parent_viewer  # layouts and glow rasters are shared by all pages
        self.img_path = img_path
        self.json_path = json_path
        # Only the header is read here; pixels are decoded when the page is first painted.
        self._pixmap = None
        self.image_size = oriented_image_size(img_path)
        if not self.image_size.isValid():
            self.image_size = load_pixmap(img_path).size()
        self.blocks: list = []
        self.selected_idx = -1  # primary selection (shows the resize handle)
        self.selected_set = set()
        self._marquee = None
        self._marquee_origin = QPointF(0.0, 0.0)
        self._marquee_additive = False
        self._resize_origin = {}
        self._masked_cache = None
        self._clean_source = None  # (MgtArchive, entry) of this page's inpaint layer
        self._clean_layer = None  # decoded layer; False once it failed to load
        if auto_load_json:
            self.load_json()
        self.setMouseTracking(True)
        self.resizing = False
        self.resize_handle = None  # "tl" / "tr" / "bl" / "br" corner being dragged, or "rot"
        self.resize_start_pos = QPointF(0.0, 0.0)
        self._rotate_center = QPointF(0.0, 0.0)
        self._rotate_start = 0.0
        self.rotation = 0  # view-only, degrees clockwise: 0 / 90 / 180 / 270
        self.setFixedSize(self.image_size)

    def rotated_base_size(self) -> QSize:
        if self.rotation in (90, 270):
            return QSize(self.image_size.height(), self.image_size.width())
        return QSize(self.image_size)

    def _content_size(self, zoom: float):
        return int(self.image_size.width() * zoom), int(self.image_size.height() * zoom)

    def apply_zoom(self, zoom: float):
        content_w, content_h = self._content_size(zoom)
        if self.rotation in (90, 270):
            self.setFixedSize(content_h, content_w)
        else:
            self.setFixedSize(content_w, content_h)

    def set_rotation(self, degrees: int):
        self.rotation = int(degrees) % 360
        self.apply_zoom(self.viewer.zoom_factor)
        self.update()

    def _rotation_transform(self) -> QTransform:
        content_w, content_h = self._content_size(self.viewer.zoom_factor)
        transform = QTransform()
        if self.rotation == 90:
            transform.translate(content_h, 0)
        elif self.rotation == 180:
            transform.translate(content_w, content_h)
        elif self.rotation == 270:
            transform.translate(0, content_w)
        transform.rotate(self.rotation)
        return transform

    def _content_pos(self, pos):
        """Map a widget position back to the un-rotated page, where blocks live."""
        if not self.rotation:
            return pos
        inverse, ok = self._rotation_transform().inverted()
        return inverse.map(pos) if ok else pos

    @property
    def base_pixmap(self) -> QPixmap:
        if self._pixmap is None:
            self._pixmap = load_pixmap(self.img_path)
        return self._pixmap

    def release_pixmaps(self):
        """Free the decoded image and masked copy of a page that is far from the viewport."""
        self._pixmap = None
        self._masked_cache = None
        self._clean_layer = None

    def set_clean_source(self, archive, entry):
        """Point this page at its inpaint layer inside a .mgt (None removes it)."""
        self._clean_source = (archive, entry) if archive is not None and entry else None
        self._clean_layer = None
        self._masked_cache = None

    def _get_clean_layer(self):
        if self._clean_source is None:
            return None
        if self._clean_layer is None:
            archive, entry = self._clean_source
            layer = archive.layer_image(entry)
            self._clean_layer = layer if layer is not None else False
        return self._clean_layer if self._clean_layer is not False else None

    # ── loading / saving ──────────────────────────────────────────────────────

    def load_json(self):
        if not os.path.exists(self.json_path):
            self.blocks = []
            return
        size = (
            (self.image_size.width(), self.image_size.height())
            if self.image_size.isValid()
            else None
        )
        try:
            self.blocks = load_project(self.json_path, target_size=size)
        except Exception:
            self.blocks = []

    def set_blocks(self, raw_blocks, original_size=None):
        """Accept list[TextBlock] or list[dict] (raw JSON). Applies coordinate
        scaling when *original_size* differs from the current pixmap size."""
        if not isinstance(raw_blocks, list):
            self.blocks = []
            return
        if raw_blocks and isinstance(raw_blocks[0], TextBlock):
            self.blocks = list(raw_blocks)
        else:
            self.blocks = [
                TextBlock.from_dict(item)
                for item in raw_blocks
                if isinstance(item, dict)
            ]

        if (
            original_size
            and isinstance(original_size, (list, tuple))
            and len(original_size) == 2
            and original_size[0]
            and original_size[1]
            and self.image_size.isValid()
        ):
            x_scale = self.image_size.width() / float(original_size[0])
            y_scale = self.image_size.height() / float(original_size[1])
            if abs(x_scale - 1.0) > 0.001 or abs(y_scale - 1.0) > 0.001:
                for block in self.blocks:
                    block.rect.setRect(
                        block.rect.x() * x_scale,
                        block.rect.y() * y_scale,
                        block.rect.width() * x_scale,
                        block.rect.height() * y_scale,
                    )
                    block.mask_rects = [
                        [mr[0] * x_scale, mr[1] * y_scale, mr[2] * x_scale, mr[3] * y_scale]
                        for mr in block.mask_rects
                    ]
                    block.mask_polygons = [
                        [[pt[0] * x_scale, pt[1] * y_scale] for pt in poly]
                        for poly in block.mask_polygons
                    ]

    def set_blocks_direct(self, blocks: list):
        """Directly assign a pre-built list of TextBlock objects (no conversion)."""
        self.blocks = list(blocks)
        self.selected_idx = -1
        self.selected_set = set()
        self.invalidate_cache()
        self.update()

    def to_combined_page_payload(self) -> dict:
        payload = {
            "filename": os.path.basename(self.img_path),
            "image_size": [self.image_size.width(), self.image_size.height()],
            "blocks": [b.to_dict() for b in self.blocks],
        }
        if self._clean_source is not None:
            payload[LAYER_KEY] = self._clean_source[1]
        return payload

    # ── geometry helpers ──────────────────────────────────────────────────────

    def invalidate_cache(self):
        self._masked_cache = None

    def _get_scaled_rect(self, block: TextBlock, zoom: float) -> QRectF:
        return QRectF(
            block.rect.x() * zoom,
            block.rect.y() * zoom,
            block.rect.width() * zoom,
            block.rect.height() * zoom,
        )

    def get_block_transform(self, block: TextBlock, zoom: float):
        rect = self._get_scaled_rect(block, zoom)
        transform = QTransform()
        center = rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(float(block.angle))
        transform.translate(-center.x(), -center.y())
        return transform, rect

    HANDLE = 12.0  # screen pixels
    ROTATE_STEM = 26.0
    _CORNER_CURSORS = {
        "tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
        "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
        "rot": Qt.CursorShape.CrossCursor,
    }

    def hit_test_block(self, pos) -> int:
        if self.viewer.display_mode == 0:
            return -1
        zoom = self.viewer.zoom_factor
        mask_mode = self.viewer.edit_mode and self.viewer.move_target == "mask"
        for index in range(len(self.blocks) - 1, -1, -1):
            if mask_mode:
                bounds = self._mask_bounds(self.blocks[index])
                if bounds is not None and QRectF(
                    bounds.x() * zoom, bounds.y() * zoom, bounds.width() * zoom, bounds.height() * zoom
                ).contains(pos):
                    return index
            transform, rect = self.get_block_transform(self.blocks[index], zoom)
            inverse, ok = transform.inverted()
            if ok and rect.contains(inverse.map(pos)):
                return index
        return -1

    def get_selected_block(self):
        if 0 <= self.selected_idx < len(self.blocks):
            return self.blocks[self.selected_idx]
        return None

    # ── selection ───────────────────────────────────────────────────────────────────────────

    def selected_blocks(self):
        return [self.blocks[i] for i in sorted(self.selected_set) if 0 <= i < len(self.blocks)]

    def clear_selection(self):
        self.selected_set = set()
        self.selected_idx = -1
        self.update()

    def select_only(self, index: int):
        self.selected_set = {index}
        self.selected_idx = index

    def toggle_selected(self, index: int):
        if index in self.selected_set:
            self.selected_set.discard(index)
            if self.selected_idx == index:
                self.selected_idx = max(self.selected_set, default=-1)
        else:
            self.selected_set.add(index)
            self.selected_idx = index

    def select_all(self):
        self.selected_set = set(range(len(self.blocks)))
        self.selected_idx = len(self.blocks) - 1
        self.update()

    # ── mask geometry ────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _mask_bounds(block):
        """Bounding box of a block's mask in image coordinates, or None when it has no mask."""
        xs, ys = [], []
        for mr in block.mask_rects:
            xs += [mr[0], mr[0] + mr[2]]
            ys += [mr[1], mr[1] + mr[3]]
        for poly in block.mask_polygons:
            for pt in poly:
                xs.append(pt[0])
                ys.append(pt[1])
        if not xs:
            return None
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def _handle_frame(self, block):
        """(rect in widget coordinates, angle) that the handles sit on, or None when there is nothing to grab."""
        zoom = self.viewer.zoom_factor
        if self.viewer.move_target == "mask":
            bounds = self._mask_bounds(block)
            if bounds is None:
                return None
            return QRectF(bounds.x() * zoom, bounds.y() * zoom, bounds.width() * zoom, bounds.height() * zoom), 0.0
        rect = self._get_scaled_rect(block, zoom)
        return (None if rect.isEmpty() else rect), float(block.angle)

    def _handle_points(self, rect: QRectF, angle: float) -> dict:
        """Centres of the four corner handles and the rotation handle, in widget coordinates."""
        centre = rect.center()
        transform = QTransform()
        transform.translate(centre.x(), centre.y())
        transform.rotate(angle)
        transform.translate(-centre.x(), -centre.y())
        width, height = self._content_size(self.viewer.zoom_factor)
        above = QRectF(0, 0, width, height).contains(transform.map(QPointF(centre.x(), rect.top() - self.ROTATE_STEM)))
        edge_y, stem_y = (rect.top(), rect.top() - self.ROTATE_STEM) if above else (rect.bottom(), rect.bottom() + self.ROTATE_STEM)
        points = {
            "tl": rect.topLeft(), "tr": rect.topRight(), "bl": rect.bottomLeft(), "br": rect.bottomRight(),
            "rot": QPointF(centre.x(), stem_y), "stem": QPointF(centre.x(), edge_y),
        }
        return {name: transform.map(point) for name, point in points.items()}

    def _hit_handle(self, block, pos):
        frame = self._handle_frame(block)
        if frame is None or frame[0] is None:
            return None
        reach = self.HANDLE / 2 + 3
        points = self._handle_points(*frame)
        for name in ("rot", "tl", "tr", "bl", "br"):
            point = points[name]
            if abs(pos.x() - point.x()) <= reach and abs(pos.y() - point.y()) <= reach:
                return name
        return None

    def _begin_resize(self, press_pos, handle="br"):
        self.viewer.push_undo([self])
        self.resizing = True
        self.resize_handle = handle
        self.resize_start_pos = press_pos
        primary = self.get_selected_block()
        frame = self._handle_frame(primary) if primary is not None else None
        if frame is not None and frame[0] is not None:
            self._rotate_center = frame[0].center()
        delta = press_pos - self._rotate_center
        self._rotate_start = math.degrees(math.atan2(delta.y(), delta.x()))
        self._resize_origin = {
            index: {
                "rect": QRectF(self.blocks[index].rect),
                "angle": float(self.blocks[index].angle),
                "mask_rects": copy.deepcopy(self.blocks[index].mask_rects),
                "mask_polygons": copy.deepcopy(self.blocks[index].mask_polygons),
                "bounds": self._mask_bounds(self.blocks[index]),
            }
            for index in self.selected_set if 0 <= index < len(self.blocks)
        }
        self.setCursor(self._CORNER_CURSORS.get(handle, Qt.CursorShape.ArrowCursor))
        self.update()
        self.viewer.update_ui_state()

    def _apply_resize(self, dx: float, dy: float):
        """Drag the active corner by (dx, dy) image pixels; the opposite corner stays put."""
        target = self.viewer.move_target
        sign_x = -1 if self.resize_handle[1] == "l" else 1
        sign_y = -1 if self.resize_handle[0] == "t" else 1
        for index, origin in self._resize_origin.items():
            block = self.blocks[index]
            if target in ("both", "text"):
                rect, radians = origin["rect"], math.radians(origin["angle"])
                cos, sin = math.cos(radians), math.sin(radians)
                local_dx, local_dy = dx * cos + dy * sin, -dx * sin + dy * cos  # drag in the box's own axes
                width = max(10.0, rect.width() + sign_x * local_dx)
                height = max(10.0, rect.height() + sign_y * local_dy)
                shift_x = sign_x * (width - rect.width()) / 2
                shift_y = sign_y * (height - rect.height()) / 2
                centre_x = rect.center().x() + shift_x * cos - shift_y * sin
                centre_y = rect.center().y() + shift_x * sin + shift_y * cos
                block.rect = QRectF(centre_x - width / 2, centre_y - height / 2, width, height)
            bounds = origin["bounds"]
            if target in ("both", "mask") and bounds is not None:
                new_w = max(10.0, bounds.width() + sign_x * dx)
                new_h = max(10.0, bounds.height() + sign_y * dy)
                scale_x = new_w / max(1e-6, bounds.width())
                scale_y = new_h / max(1e-6, bounds.height())
                anchor_x = bounds.right() if sign_x < 0 else bounds.left()
                anchor_y = bounds.bottom() if sign_y < 0 else bounds.top()
                block.mask_rects = [
                    [anchor_x + (mr[0] - anchor_x) * scale_x, anchor_y + (mr[1] - anchor_y) * scale_y,
                     mr[2] * scale_x, mr[3] * scale_y]
                    for mr in origin["mask_rects"]
                ]
                block.mask_polygons = [
                    [[anchor_x + (pt[0] - anchor_x) * scale_x, anchor_y + (pt[1] - anchor_y) * scale_y] for pt in poly]
                    for poly in origin["mask_polygons"]
                ]
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()

    def _apply_rotation(self, pos, snap=False):
        """Turn every selected block by the angle the pointer has swept around the primary block's centre."""
        delta = math.degrees(math.atan2(pos.y() - self._rotate_center.y(), pos.x() - self._rotate_center.x()))
        delta -= self._rotate_start
        if snap:
            delta = round(delta / 15.0) * 15.0
        target = self.viewer.move_target
        radians = math.radians(delta)
        cos, sin = math.cos(radians), math.sin(radians)
        for index, origin in self._resize_origin.items():
            block = self.blocks[index]
            if target in ("both", "text"):
                block.angle = (origin["angle"] + delta) % 360.0
            bounds = origin["bounds"]
            if target not in ("both", "mask") or bounds is None:
                continue
            if abs(delta) < 1e-9:
                block.mask_rects = copy.deepcopy(origin["mask_rects"])
                block.mask_polygons = copy.deepcopy(origin["mask_polygons"])
                continue
            centre = bounds.center()

            def turn(point):
                rel_x, rel_y = point[0] - centre.x(), point[1] - centre.y()
                return [centre.x() + rel_x * cos - rel_y * sin, centre.y() + rel_x * sin + rel_y * cos]

            # A turned rectangle is no longer axis-aligned, so rectangles become polygons.
            polygons = [
                [turn(corner) for corner in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
                for x, y, w, h in origin["mask_rects"]
            ]
            polygons += [[turn(point) for point in poly] for poly in origin["mask_polygons"]]
            block.mask_rects, block.mask_polygons = [], polygons
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()

    # ── mutations ─────────────────────────────────────────────────────────────

    def move_selected(self, dx: float, dy: float, target: str = "both") -> bool:
        blocks = self.selected_blocks()
        if not blocks:
            return False
        for block in blocks:
            if target in ("both", "text"):
                block.rect.translate(dx, dy)
            if target in ("both", "mask"):
                block.mask_rects = [
                    [mr[0] + dx, mr[1] + dy, mr[2], mr[3]] for mr in block.mask_rects
                ]
                block.mask_polygons = [
                    [[pt[0] + dx, pt[1] + dy] for pt in poly] for poly in block.mask_polygons
                ]
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()
        return True

    @staticmethod
    def _has_mask(block) -> bool:
        return bool(block.mask_rects or block.mask_polygons)

    def delete_selected(self, target: str) -> int:
        """Remove the textbox, the mask or both of the selected blocks; returns how many blocks were touched."""
        picked = {id(block) for block in self.selected_blocks()}
        if not picked:
            return 0
        shared = {b.mask_id for b in self.blocks if id(b) in picked and b.mask_id}
        keep, count = [], 0
        for block in self.blocks:
            hit = id(block) in picked
            if target == "mask":
                if (hit or (block.mask_id and block.mask_id in shared)) and self._has_mask(block):
                    block.mask_rects, block.mask_polygons, block.mask_id = [], [], ""
                    count += 1
                if block.rect.isEmpty() and not self._has_mask(block):
                    continue  # a mask-only leftover whose mask is gone
            elif hit:
                count += 1
                if target == "text" and self._has_mask(block):
                    # The mask lives in the block, so keep it as an invisible zero-size textbox.
                    block.text, block.translations, block.html_text = "", [], {}
                    block.rect = QRectF(block.rect.x(), block.rect.y(), 0, 0)
                else:
                    continue
            keep.append(block)
        self.blocks = keep
        self.selected_set = set()
        self.selected_idx = -1
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()
        return count

    def mirror_blocks(self):
        width = float(self.image_size.width())
        for block in self.blocks:
            block.rect.moveLeft(width - block.rect.x() - block.rect.width())
            block.mask_rects = [
                [width - mr[0] - mr[2], mr[1], mr[2], mr[3]] for mr in block.mask_rects
            ]
            block.mask_polygons = [
                [[width - pt[0], pt[1]] for pt in reversed(poly)]
                for poly in block.mask_polygons
                if len(poly) >= 3
            ]
            block.angle = -block.angle
        self.invalidate_cache()
        self.viewer.mark_dirty()
        self.update()

    def replace_text(self, find_text: str, replace_str: str) -> int:
        changed = 0
        for block in self.blocks:
            new_text = block.text.replace(find_text, replace_str)
            if new_text != block.text:
                block.text = new_text
                changed += 1
            for idx, item in enumerate(list(block.translations)):
                new_item = item.replace(find_text, replace_str)
                if new_item != item:
                    block.translations[idx] = new_item
                    changed += 1
        if changed:
            self.viewer.mark_dirty()
            self.update()
        return changed

    def replace_font(self, old_font, new_font: str) -> int:
        changed = 0
        for block in self.blocks:
            if old_font is None or block.font_family == old_font:
                if block.font_family != new_font:
                    block.font_family = new_font
                    changed += 1
        if changed:
            self.viewer.mark_dirty()
            self.update()
        return changed

    # ── rendering ─────────────────────────────────────────────────────────────

    def _build_masked_pixmap(self) -> QPixmap:
        pixmap = QPixmap(self.base_pixmap)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        layer = self._get_clean_layer()
        if layer is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(QRectF(0, 0, pixmap.width(), pixmap.height()), layer)

        for block in self.blocks:
            color_value = normalize_mask_fill_color(
                getattr(block, "mask_fill_color", "#FFFFFF")
            )
            if color_value == TRANSPARENT_MASK_COLOR:
                continue
            fill_color = QColor(color_value)
            if not fill_color.isValid():
                fill_color = QColor("#FFFFFF")
            painter.setBrush(QBrush(fill_color))

            polygons = block.mask_polygons or []
            drew_polygon = False
            for poly in polygons:
                if len(poly) < 3:
                    continue
                path = QPainterPath()
                path.moveTo(float(poly[0][0]), float(poly[0][1]))
                for point in poly[1:]:
                    path.lineTo(float(point[0]), float(point[1]))
                path.closeSubpath()
                painter.drawPath(path)
                drew_polygon = True

            if drew_polygon:
                continue

            for mr in block.mask_rects:
                painter.drawRect(QRectF(float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])))

        painter.end()
        return pixmap

    def _get_display_pixmap(self) -> QPixmap:
        if self.viewer.display_mode == 0:
            return self.base_pixmap
        if self._masked_cache is None:
            self._masked_cache = self._build_masked_pixmap()
        return self._masked_cache

    # ── mouse events ──────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        viewer = self.viewer
        additive = bool(
            event.modifiers()
            & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        )
        viewer.set_active_page(self)
        press_pos = self._content_pos(event.position())
        index = self.hit_test_block(press_pos)
        viewer.nav_press(event.globalPosition(), index >= 0)

        if viewer.edit_mode:
            focused = QApplication.focusWidget()
            if focused is not None:
                focused.clearFocus()  # so Delete reaches the shortcut instead of a text field in the pane
            primary = self.get_selected_block()
            handle = (
                self._hit_handle(primary, press_pos)
                if primary is not None and self.selected_idx in self.selected_set else None
            )
            if handle:
                self._begin_resize(press_pos, handle)
                return
            if index >= 0:
                if additive:
                    self.toggle_selected(index)
                else:
                    self.select_only(index)
                    viewer.clear_selection_except(self)
            else:
                if not additive:
                    self.selected_set = set()
                    self.selected_idx = -1
                    viewer.clear_selection_except(self)
                if viewer.display_mode != 0:
                    self._marquee_origin = press_pos
                    self._marquee = QRectF(press_pos, press_pos)
                    self._marquee_additive = additive
            self.update()
            viewer.on_selection_changed()
            return

        if index >= 0:
            self.select_only(index)
            viewer.clear_selection_except(self)
            text_value = viewer.get_block_display_text(self.blocks[index])
            if text_value:
                QGuiApplication.clipboard().setText(text_value)
                QToolTip.showText(
                    self.mapToGlobal(event.position().toPoint()), tr("Đã copy văn bản!")
                )
        else:
            self.selected_set = set()
            self.selected_idx = -1
            viewer.clear_selection_except(self)
        self.update()
        viewer.update_ui_state()

    def mouseMoveEvent(self, event):
        pos = self._content_pos(event.position())
        if self.resizing:
            if self.resize_handle == "rot":
                snap = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self._apply_rotation(pos, snap)
            else:
                delta = pos - self.resize_start_pos
                zoom = self.viewer.zoom_factor
                self._apply_resize(delta.x() / zoom, delta.y() / zoom)
            return

        if self._marquee is not None:
            self._marquee = QRectF(self._marquee_origin, pos).normalized()
            self.update()
            return

        primary = self.get_selected_block()
        handle = (
            self._hit_handle(primary, pos)
            if self.viewer.edit_mode and primary is not None and self.selected_idx in self.selected_set else None
        )
        self.setCursor(self._CORNER_CURSORS.get(handle, Qt.CursorShape.ArrowCursor))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.viewer.nav_release(event.globalPosition())
        if self.resizing:
            self.resizing = False
            self.resize_handle = None
            self._resize_origin = {}
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.invalidate_cache()
            self.viewer.mark_dirty()
            self.update()
            return
        if self._marquee is not None:
            area, additive = self._marquee, self._marquee_additive
            self._marquee = None
            hits = set()
            if area.width() > 3 or area.height() > 3:
                zoom = self.viewer.zoom_factor
                hits = {
                    i for i, b in enumerate(self.blocks)
                    if self._get_scaled_rect(b, zoom).intersects(area)
                }
            self.selected_set = (self.selected_set | hits) if additive else hits
            self.selected_idx = max(self.selected_set, default=-1)
            self.update()
            self.viewer.on_selection_changed()

    def mouseDoubleClickEvent(self, event):
        if not self.viewer.edit_mode:
            return
        self.viewer.set_active_page(self)
        index = self.hit_test_block(self._content_pos(event.position()))
        if index < 0:
            return
        self.select_only(index)
        self.viewer.clear_selection_except(self)
        self.update()
        self.viewer.open_edit_pane(self, index)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        zoom = self.viewer.zoom_factor
        if self.rotation:
            painter.setTransform(self._rotation_transform())
        pixmap = self._get_display_pixmap()
        target_w = int(pixmap.width() * zoom)
        target_h = int(pixmap.height() * zoom)
        painter.drawPixmap(0, 0, target_w, target_h, pixmap)

        if self.viewer.display_mode != 0:
            for index, block in enumerate(self.blocks):
                self.draw_block(
                    painter, block, zoom,
                    is_selected=(index in self.selected_set),
                    is_primary=(index == self.selected_idx),
                )
            self._draw_edit_overlays(painter, zoom)

    def _draw_edit_overlays(self, painter, zoom: float):
        if not self.viewer.edit_mode:
            return
        if self.viewer.move_target == "mask":
            for index in self.selected_set:
                if not 0 <= index < len(self.blocks):
                    continue
                bounds = self._mask_bounds(self.blocks[index])
                if bounds is None:
                    continue
                scaled = QRectF(
                    bounds.x() * zoom, bounds.y() * zoom,
                    bounds.width() * zoom, bounds.height() * zoom,
                )
                painter.setPen(QPen(QColor(230, 126, 34, 220), 2))
                painter.setBrush(QColor(230, 126, 34, 30))
                painter.drawRect(scaled)
        primary = self.get_selected_block()
        if primary is not None and self.selected_idx in self.selected_set:
            frame = self._handle_frame(primary)
            if frame is not None and frame[0] is not None:
                color = QColor(230, 126, 34) if self.viewer.move_target == "mask" else QColor(0, 120, 215)
                self._draw_handles(painter, color, *frame)
        if self._marquee is not None:
            painter.setPen(QPen(QColor(0, 120, 215, 220), 1, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(0, 120, 215, 40))
            painter.drawRect(self._marquee)

    def _draw_handles(self, painter, color: QColor, rect: QRectF, angle: float):
        points = self._handle_points(rect, angle)
        half = self.HANDLE / 2
        painter.setPen(QPen(color, 1.5))
        painter.setBrush(QColor(255, 255, 255, 240))
        painter.drawLine(points["stem"], points["rot"])
        for name in ("tl", "tr", "bl", "br"):
            point = points[name]
            painter.drawRect(QRectF(point.x() - half, point.y() - half, self.HANDLE, self.HANDLE))
        painter.setBrush(color)
        painter.drawEllipse(points["rot"], half, half)

    def _display_text_for_block(self, block: TextBlock) -> str:
        return self.viewer.get_block_display_text(block)

    def _block_is_vertical(self, block: TextBlock) -> bool:
        """The view-wide "Chữ dọc" switch forces vertical; otherwise each block's own setting decides."""
        if getattr(self.viewer, "text_orientation", "horizontal") == "vertical":
            return True
        return block.get_vertical_text(self.viewer.get_text_slot())

    def draw_block(self, painter, block: TextBlock, zoom: float, is_selected=False, is_primary=False):
        html = None
        if hasattr(block, "html_text") and isinstance(block.html_text, dict):
            html = block.html_text.get(self.viewer.get_text_slot())
        if not (self.viewer.get_block_display_text(block) or html):
            return

        if self.viewer.edit_mode:
            transform, rect = self.get_block_transform(block, zoom)
            painter.save()
            painter.setTransform(transform, True)
            border_pen = QPen(QColor(39, 174, 96, 180), 1)
            border_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(border_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            if is_selected:
                painter.setPen(QPen(QColor(0, 120, 215, 190), 2))
                painter.setBrush(QColor(0, 120, 215, 35))
                painter.drawRect(rect.adjusted(-2, -2, 2, 2))
            painter.restore()

        # The editor's renderer works in image pixels, so the text lays out and wraps exactly as it does there.
        painter.save()
        painter.scale(zoom, zoom)
        self._begin_block_layer(painter, block)
        self._draw_block_text(painter, block)
        painter.restore()  # the layer
        painter.restore()


# ─────────────────────────────────────────────────────────────────────────────



# ─────────────────────────────────────────────────────────────────────────────
# MangaWebtoonViewer – main window
# ─────────────────────────────────────────────────────────────────────────────





class PageStrip(QWidget):
    """Pages at explicit positions, so adding pages never reshuffles the spacing.

    Webtoon: every page stacked vertically. Manga: only the current spread, side by side and centred.
    """

    GAP = 15
    SPREAD_GAP = 4

    def __init__(self):
        super().__init__()
        self.pages = []
        self._shown = None  # None = webtoon (all pages); a list = the pages of the current manga spread
        self._viewport = QSize(0, 0)

    def add_page(self, page):
        page.setParent(self)
        self.pages.append(page)
        page.setVisible(self._shown is None)
        self.relayout()

    def clear(self):
        for page in self.pages:
            page.setParent(None)
        self.pages = []
        if self._shown is not None:
            self._shown = []
        self.relayout()

    def shown_pages(self):
        return self.pages if self._shown is None else self._shown

    def show_all(self):
        self._shown = None
        for page in self.pages:
            page.show()
        self.relayout()

    def show_spread(self, pages):
        self._shown = list(pages)
        for page in self.pages:
            page.setVisible(page in self._shown)
        self.relayout()

    def set_viewport_size(self, size):
        if size != self._viewport:
            self._viewport = QSize(size)
            self.relayout()

    def relayout(self):
        if self._shown is not None:
            gap = self.SPREAD_GAP
            content_w = sum(page.width() for page in self._shown) + gap * max(0, len(self._shown) - 1)
            width = max(self._viewport.width(), content_w)
            height = max([self._viewport.height()] + [page.height() for page in self._shown])
            x = (width - content_w) // 2
            for page in self._shown:
                page.move(x, (height - page.height()) // 2)
                x += page.width() + gap
            self.resize(width, height)
            return
        width = max([self._viewport.width()] + [page.width() for page in self.pages])
        y = 0
        for page in self.pages:
            page.move((width - page.width()) // 2, y)
            y += page.height() + self.GAP
        self.resize(width, max(0, y - self.GAP))


class ThumbnailLoader(QThread):
    """Decodes small page previews off the UI thread; requests are served in the order they were made."""

    ready = pyqtSignal(int, int, QImage)  # token, page index, thumbnail

    def __init__(self, size: QSize, parent=None):
        super().__init__(parent)
        self._size = size
        self._queue = queue.Queue()

    def request(self, token: int, index: int, path: str):
        self._queue.put((token, index, path))

    def clear_pending(self):
        with self._queue.mutex:
            self._queue.queue.clear()

    def stop(self):
        self.clear_pending()
        self._queue.put(None)

    def run(self):
        while True:
            item = self._queue.get()
            if item is None:
                return
            token, index, path = item
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            source = reader.size()
            if source.isValid():
                box = QSize(self._size.height(), self._size.width()) if swaps_axes(reader) else self._size
                reader.setScaledSize(source.scaled(box, Qt.AspectRatioMode.KeepAspectRatio))  # scaled before the EXIF turn
            image = reader.read()
            if not image.isNull():
                self.ready.emit(token, index, image)


class ArchiveLoader(QThread):
    """Lists an archive, then extracts its pages in order; every signal carries the open-request token."""

    prepared = pyqtSignal(int, int, str, object)  # token, page count, output dir, page sources
    page_ready = pyqtSignal(int, int, str)  # token, page index, image path
    failed = pyqtSignal(int, str)

    def __init__(self, token, path, output_dir, parent=None):
        super().__init__(parent)
        self.token = token
        self.path = path
        self.output_dir = output_dir
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            with ArchiveStream(self.path, self.output_dir) as stream:
                total = stream.prepare()
                if total == 0:
                    raise ValueError(tr("Không tìm thấy ảnh nào trong file nén."))
                self.prepared.emit(self.token, total, str(stream.output_dir), stream.sources)
                for index in range(total):
                    if self._cancelled:
                        return
                    self.page_ready.emit(self.token, index, stream.extract(index))
        except Exception as exc:
            if not self._cancelled:
                self.failed.emit(self.token, str(exc))


class MangaWebtoonViewer(QMainWindow):
    DISPLAY_LABELS = [tr("Ảnh gốc"), tr("Ngôn ngữ 1"), tr("Ngôn ngữ 2"), tr("Ngôn ngữ 3")]
    DISPLAY_TOOLTIPS = [
        tr("Ẩn toàn bộ mask và text box, chỉ xem ảnh gốc"),
        tr("Hiển thị text gốc cùng mask"),
        tr("Hiển thị Dịch 1 cùng mask"),
        tr("Hiển thị Dịch 2 cùng mask"),
    ]

    def shift_page_data_forward(self):
        self.shift_pages("forward", "from_here_forward")

    def shift_page_data_backward(self):
        self.shift_pages("backward", "from_here_backward")

    def shift_all_page_data_forward(self):
        self.shift_pages("forward", "all")

    def shift_all_page_data_backward(self):
        self.shift_pages("backward", "all")

    def show_shortcuts(self):
        msg = (
            tr("Chế độ Webtoon: mũi tên lên/xuống cuộn trang.\nChế độ Manga: mũi tên trái/phải lật trang theo hướng đọc (Manga 2 trang lật cả cặp).\nPageUp/PageDown: về trang trước / sang trang sau (mọi chế độ)\nCtrl+G: đi tới trang bất kỳ\n\nPhím tắt dịch chuyển trang:\nCtrl+Shift+PageUp: Đẩy từ trang hiện tại lùi về\nCtrl+Shift+PageDown: Đẩy từ trang hiện tại tiến lên\nCtrl+PageUp: Đẩy tất cả về trước\nCtrl+PageDown: Đẩy tất cả về sau\nCtrl+S: Lưu project (.mgt)\n")
        )
        QMessageBox.information(self, tr("Phím tắt"), msg)

    # ── reading modes & page navigation ────────────────────────────────────────────────

    VIEW_MODES = ("webtoon", "single", "double")
    WINDOW_TITLE = "AI Manga Reader – Reader + Edit Mode"

    def _is_landscape(self, index: int) -> bool:
        size = self.pages[index].rotated_base_size()
        return size.width() > size.height()

    def _spread_at(self, start: int):
        """Page indices shown together when a manga spread starts at `start`; wide pages stay alone."""
        count = len(self.pages)
        if start < 0 or start >= count:
            return []
        if (
            self.view_mode != "double" or start + 1 >= count
            or self._is_landscape(start) or self._is_landscape(start + 1)
        ):
            return [start]
        return [start, start + 1]

    def _next_start(self, start: int) -> int:
        return start + max(1, len(self._spread_at(start)))

    def _prev_start(self, start: int) -> int:
        """Start of the previous spread, following the same pairing as reading from the first page."""
        previous, index = 0, 0
        while index < start:
            previous = index
            index += max(1, len(self._spread_at(index)))
        return previous

    def set_view_mode(self, mode: str):
        if mode not in self.VIEW_MODES:
            return
        if mode != self.view_mode:
            if self.view_mode == "webtoon":
                self._webtoon_zoom = self.zoom_factor
                self._webtoon_fit = self._fit_kind
            keep = self.current_index
            self.view_mode = mode
            if mode == "webtoon":
                self.scroll_content.show_all()
                self.zoom_factor = self._webtoon_zoom
                self._fit_kind = self._webtoon_fit
                self.update_all_pages()
                self.goto_page(keep)
            else:
                self._fit_kind = self._fit_kind or "window"  # manga modes stay fitted until zoomed by hand
                self._show_spread(keep)
        self._sync_view_controls()
        self.update_ui_state()

    def set_reading_rtl(self, rtl: bool):
        self.reading_rtl = bool(rtl)
        if self.view_mode == "double":
            self._show_spread(self.current_index)
        self._sync_view_controls()

    def set_thumbnails_visible(self, visible: bool):
        self.thumb_list.setVisible(bool(visible))
        if visible:
            self._request_missing_thumbnails()
        self._sync_view_controls()

    def goto_page(self, index: int):
        if not self.pages:
            return
        index = max(0, min(len(self.pages) - 1, int(index)))
        if self.view_mode == "webtoon":
            self.current_index = index
            page = self.pages[index]
            if self._fit_kind:
                self._apply_fit(keep_offset=False)
            self.scroll.verticalScrollBar().setValue(page.y())
            self.set_active_page(page)
            self._sync_page_controls()
        else:
            self._show_spread(index)

    def page_step(self, delta: int):
        """PageUp / PageDown: one page at a time in every mode."""
        if self.view_mode == "webtoon":
            self._sync_current_from_scroll()
        self.goto_page(self.current_index + delta)

    def spread_step(self, delta: int):
        """Manga arrow keys: previous / next page, or previous / next pair in 2-page mode."""
        if not self.pages:
            return
        if delta > 0:
            target = self._next_start(self.current_index)
            if target < len(self.pages):
                self.goto_page(target)
        else:
            self.goto_page(self._prev_start(self.current_index))

    def goto_prev_image(self):
        self.page_step(-1)

    def goto_next_image(self):
        self.page_step(1)

    def _show_spread(self, start: int):
        if not self.pages:
            return
        start = max(0, min(len(self.pages) - 1, start))
        self.current_index = start
        spread = self._spread_at(start)
        ordered = list(reversed(spread)) if self.reading_rtl else spread  # right-to-left: first page on the right
        self.scroll_content.show_spread([self.pages[i] for i in ordered])
        self._apply_fit()
        self.scroll.horizontalScrollBar().setValue(0)
        self.scroll.verticalScrollBar().setValue(0)
        self.set_active_page(self.pages[start])
        self._trim_offscreen_pages()
        self._sync_page_controls()

    def _fit_targets(self):
        """Pages a fit applies to: the shown spread in manga modes, the current page in webtoon."""
        if self.view_mode == "webtoon":
            return [self.pages[min(self.current_index, len(self.pages) - 1)]] if self.pages else []
        return self.scroll_content.shown_pages()

    def _apply_fit(self, keep_offset: bool = True):
        """Zoom to the chosen fit mode (window / width / height) for the page(s) now shown."""
        kind = self._fit_kind
        pages = self._fit_targets()
        viewport = self.scroll.viewport().size()
        if not kind or self._fitting or not pages or viewport.width() < 8 or viewport.height() < 8:
            return
        webtoon = self.view_mode == "webtoon"
        gap = 0 if webtoon else PageStrip.SPREAD_GAP * (len(pages) - 1)
        total_w = sum(page.rotated_base_size().width() for page in pages)
        max_h = max(page.rotated_base_size().height() for page in pages)
        if total_w <= 0 or max_h <= 0:
            return
        margin = 16 if webtoon else 2  # webtoon scrolls, so leave room for the scroll bar
        zoom_w = (viewport.width() - gap - margin) / total_w
        zoom_h = (viewport.height() - margin) / max_h
        zoom = {"width": zoom_w, "height": zoom_h}.get(kind, min(zoom_w, zoom_h))
        offset = self._current_page_offset() if keep_offset else 0.0
        self._fitting = True
        try:
            self.zoom_factor = max(0.05, min(4.0, zoom))
            self.update_all_pages()
        finally:
            self._fitting = False
        if webtoon:
            page = pages[0]
            self.scroll.verticalScrollBar().setValue(page.y() + int(round(offset * page.height())))
            # A wider page elsewhere widens the strip, so centre on this page instead of leaving it off to the side.
            self.scroll.horizontalScrollBar().setValue(page.x() + page.width() // 2 - viewport.width() // 2)

    def _set_fit_mode(self, kind):
        self._fit_kind = kind
        self._apply_fit()
        self._sync_fit_buttons()

    def fit_to_window(self):
        self._set_fit_mode("window")

    def fit_width(self):
        self._set_fit_mode("width")

    def fit_height(self):
        self._set_fit_mode("height")

    def _sync_fit_buttons(self):
        for button, kind in (
            (self.btn_fit, "window"), (self.btn_fit_width, "width"), (self.btn_fit_height, "height"),
        ):
            button.blockSignals(True)
            button.setChecked(self._fit_kind == kind)
            button.blockSignals(False)

    def _page_index_at_scroll_top(self) -> int:
        top = self.scroll.verticalScrollBar().value() + 2
        index = 0
        for position, page in enumerate(self.pages):
            if page.y() <= top:
                index = position
            else:
                break
        return index

    def _sync_current_from_scroll(self):
        if self.view_mode != "webtoon" or not self.pages:
            return
        index = self._page_index_at_scroll_top()
        if index != self.current_index:
            self.current_index = index
            self._sync_page_controls()

    def _sync_page_controls(self):
        self._position_timer.start()
        count = len(self.pages)
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(1, count))
        self.page_spin.setSuffix(f" / {count}")
        self.page_spin.setValue(min(self.current_index, max(0, count - 1)) + 1)
        self.page_spin.blockSignals(False)
        if 0 <= self.current_index < self.thumb_list.count():
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(self.current_index)
            self.thumb_list.blockSignals(False)
            if not self.thumb_list.isHidden():
                self.thumb_list.scrollToItem(self.thumb_list.item(self.current_index))
        self.update_ui_state()

    def _sync_view_controls(self):
        for button, mode in (
            (self.btn_mode_webtoon, "webtoon"), (self.btn_mode_single, "single"), (self.btn_mode_double, "double"),
        ):
            button.setChecked(self.view_mode == mode)
        self.btn_direction.blockSignals(True)
        self.btn_direction.setChecked(self.reading_rtl)
        self.btn_direction.blockSignals(False)
        self.btn_direction.setIcon(icon_for("read_rtl" if self.reading_rtl else "read_ltr", 18))
        set_tip(
            self.btn_direction,
            tr("Hướng đọc: Phải → Trái") if self.reading_rtl else tr("Hướng đọc: Trái → Phải"),
            desc=tr("Bấm để đổi hướng đọc của chế độ Manga"),
        )
        self.btn_thumbs.blockSignals(True)
        self.btn_thumbs.setChecked(not self.thumb_list.isHidden())
        self.btn_thumbs.blockSignals(False)
        self._sync_fit_buttons()

    # ── thumbnails ───────────────────────────────────────────────────────────────────────────────

    THUMB_SIZE = QSize(96, 136)

    def _request_missing_thumbnails(self):
        if self._thumb_loader is None:
            self._thumb_loader = ThumbnailLoader(self.THUMB_SIZE, self)
            self._thumb_loader.ready.connect(self._on_thumbnail_ready)
            self._thumb_loader.start(QThread.Priority.LowPriority)
        for index, page in enumerate(self.pages):
            if index not in self._thumb_requested:
                self._thumb_requested.add(index)
                self._thumb_loader.request(self._thumb_token, index, page.img_path)

    def _on_thumbnail_ready(self, token, index, image):
        if token != self._thumb_token or not (0 <= index < self.thumb_list.count()):
            return
        self.thumb_list.item(index).setIcon(QIcon(QPixmap.fromImage(image)))

    def _on_thumbnail_clicked(self, item):
        self.goto_page(self.thumb_list.row(item))

    def _on_thumbnail_row_changed(self, row: int):
        """Up/Down (or PageUp/PageDown) inside the thumbnail list moves its current row; follow it."""
        if row >= 0 and row != self.current_index:
            self.goto_page(row)

    def _reset_thumbnails(self):
        self._thumb_token += 1
        self._thumb_requested = set()
        if self._thumb_loader is not None:
            self._thumb_loader.clear_pending()
        self.thumb_list.clear()

    def _add_page_widget(self, page):
        """Register a freshly created page with the strip, the thumbnail list and the page controls."""
        self.pages.append(page)
        page.apply_zoom(self.zoom_factor)
        self.scroll_content.add_page(page)
        index = len(self.pages) - 1
        item = QListWidgetItem(str(index + 1))
        item.setSizeHint(QSize(self.THUMB_SIZE.width() + 16, self.THUMB_SIZE.height() + 30))
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.thumb_list.addItem(item)
        if not self.thumb_list.isHidden():
            self._request_missing_thumbnails()
        if self.view_mode != "webtoon" and index <= self.current_index + 1:
            self._show_spread(self.current_index)  # the first pages of an archive arrive while it is still loading
        else:
            self._sync_page_controls()

    # ── rotation (view only; not saved) ───────────────────────────────────────────────

    def _rotation_target(self):
        if not self.pages:
            return None
        if self.view_mode == "webtoon":
            return self.pages[min(self.current_index, len(self.pages) - 1)]
        shown = self.scroll_content.shown_pages()
        return self.active_page if self.active_page in shown else (shown[0] if shown else None)

    def _after_rotation_change(self):
        self.update_all_pages()
        if self.view_mode == "webtoon":
            self.goto_page(self.current_index)
        else:
            self._show_spread(self.current_index)

    def rotate_current_page(self, delta: int):
        page = self._rotation_target()
        if page is not None:
            page.rotation = (page.rotation + delta) % 360
            self._after_rotation_change()

    def rotate_all_pages(self, delta: int = 90):
        for page in self.pages:
            page.rotation = (page.rotation + delta) % 360
        self._after_rotation_change()

    def reset_rotation(self):
        for page in self.pages:
            page.rotation = 0
        self._after_rotation_change()

    def focus_page_spin(self):
        self.ribbon.setCurrentIndex(self.ribbon.view_tab_index)
        self.page_spin.setFocus()
        self.page_spin.selectAll()

    def _setup_global_shortcuts(self):
        from PyQt6.QtGui import QShortcut, QKeySequence
        from PyQt6.QtCore import Qt
        self._shortcuts = []
        def _bind(key_seq, callback, context=Qt.ShortcutContext.WindowShortcut):
            sc = QShortcut(QKeySequence(key_seq), self)
            sc.setContext(context)
            sc.activated.connect(callback)
            self._shortcuts.append(sc)
        _bind("Ctrl+PageUp", self.shift_all_page_data_backward)
        _bind("Ctrl+PageDown", self.shift_all_page_data_forward)
        _bind("Ctrl+Shift+PageUp", self.shift_page_data_backward)
        _bind("Ctrl+Shift+PageDown", self.shift_page_data_forward)
        _bind("PageUp", self.goto_prev_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("PageDown", self.goto_next_image, Qt.ShortcutContext.ApplicationShortcut)
        _bind("Ctrl+S", self.save_all_pages)
        _bind("Ctrl+G", self.focus_page_spin)
        _bind("Ctrl+Z", self.undo)
        _bind("Ctrl+A", self.select_all_blocks)
        _bind("Delete", self.delete_selected)
        for key_name, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            _bind(key_name, lambda dx=dx, dy=dy: self._on_arrow_key(dx, dy, fine=False))
            _bind(f"Shift+{key_name}", lambda dx=dx, dy=dy: self._on_arrow_key(dx, dy, fine=True))

    def _on_arrow_key(self, dx: int, dy: int, fine: bool):
        """Edit mode nudges the selected block; manga modes turn pages with left/right; otherwise scroll."""
        if self.edit_mode and any(page.selected_set for page in self.pages):
            step = 1 if fine else 5
            self.move_selected_block(dx * step, dy * step)
            return
        if self.view_mode != "webtoon" and dx and not fine:
            forward = dx < 0 if self.reading_rtl else dx > 0
            self.spread_step(1 if forward else -1)
            return
        bar = self.scroll.horizontalScrollBar() if dx else self.scroll.verticalScrollBar()
        bar.setValue(bar.value() + (dx or dy) * bar.singleStep() * (1 if fine else 3))

    def __init__(self):
        super().__init__()
        self.setWindowTitle(self.WINDOW_TITLE)
        self.resize(1180, 920)
        self.move(100, 100)
        self.zoom_factor = 0.7
        self.display_mode = 1
        self.edit_mode = False
        self.text_orientation = "horizontal"
        self.view_mode = "webtoon"
        self.reading_rtl = True
        self.current_index = 0
        self._webtoon_zoom = self.zoom_factor
        self._fit_kind = None  # "window" | "width" | "height" while a fit button is the active mode, None after zooming by hand
        self._webtoon_fit = None
        self._fitting = False
        self._edge_dir = 0
        self._edge_armed = 0.0
        self._edge_last = 0.0
        self._nav_press = None
        self._thumb_loader = None
        self._thumb_token = 0
        self._thumb_requested = set()
        self.move_target = "both"
        self._undo_stack = []
        self._undo_key = None
        self._undo_time = 0.0
        self.pages = []
        self.active_page = None
        self.current_directory = None
        self.current_combined_json_path = None
        self.is_dirty = False
        self.archive_sources = {}
        self._archive_tempdir = None
        self._archive_loader = None
        self._archive_token = 0
        self._archive_loading = False
        self._archive_total = 0
        self._archive_name = ""
        self.current_source = None  # ("dir" | "archive", path) of the comic being read
        self._resume_target = None  # (page index, offset in page) still to be restored after opening
        self._positions = ReadingPositions(QSettings("MyMangaTool", "MangaReader"))
        self._position_timer = QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.setInterval(800)
        self._position_timer.timeout.connect(self._save_reading_position)
        self.init_ui()

    # ── UI construction ───────────────────────────────────────────────────────

    def init_ui(self):
        self._setup_global_shortcuts()
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        self.ribbon = ReaderRibbon(self)
        for name in ReaderRibbon.EXPORTED_CONTROLS:
            setattr(self, name, getattr(self.ribbon, name))
        root.addWidget(self.ribbon)

        self.active_page_label = QLabel(tr("Trang active: chưa chọn"))
        self.zoom_status_label = QLabel(f"Zoom: {self.zoom_factor * 100:.0f}%")
        self.statusBar().addPermanentWidget(self.active_page_label)
        self.statusBar().addPermanentWidget(self.zoom_status_label)
        self.statusBar().showMessage(tr("Ctrl+Cuộn = Zoom  |  Double-click khối = sửa (Edit mode)"))

        # ── scroll area ───────────────────────────────────────────────────────
        self.thumb_list = QListWidget()
        self.thumb_list.setIconSize(self.THUMB_SIZE)
        self.thumb_list.setUniformItemSizes(True)
        self.thumb_list.setMovement(QListWidget.Movement.Static)
        self.thumb_list.setSpacing(2)
        self.thumb_list.setFixedWidth(self.THUMB_SIZE.width() + 40)
        self.thumb_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.thumb_list.itemClicked.connect(self._on_thumbnail_clicked)
        self.thumb_list.currentRowChanged.connect(self._on_thumbnail_row_changed)
        self.thumb_list.hide()

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.scroll_content = PageStrip()
        self.scroll.setWidget(self.scroll_content)
        self.scroll_content.set_viewport_size(self.scroll.viewport().size())
        self.scroll.viewport().installEventFilter(self)

        body = QHBoxLayout()
        body.setSpacing(4)
        body.addWidget(self.thumb_list)
        body.addWidget(self.scroll, 1)
        self.edit_panel = ReaderEditPanel(self)
        body.addWidget(self.edit_panel)
        root.addLayout(body, 1)

        self._trim_timer = QTimer(self)
        self._trim_timer.setSingleShot(True)
        self._trim_timer.setInterval(250)
        self._trim_timer.timeout.connect(self._on_scroll_settled)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _value: self._trim_timer.start())

        self.update_ui_state()

    # ── state management ──────────────────────────────────────────────────────

    def set_active_page(self, page):
        self.active_page = page
        self.update_ui_state()

    # ── selection / undo / edit pane ────────────────────────────────────

    UNDO_LIMIT = 30

    def push_undo(self, pages, key=None):
        """Remember the blocks of `pages` so undo() can restore them. Same `key` within a second merges."""
        now = time.monotonic()
        merge = key is not None and key == self._undo_key and now - self._undo_time < 1.0
        self._undo_time = now
        self._undo_key = key
        if merge:
            return
        self._undo_stack.append([(page, copy.deepcopy(page.blocks)) for page in pages])
        del self._undo_stack[:-self.UNDO_LIMIT]
        self.update_ui_state()

    def undo(self):
        if not self._undo_stack:
            self.statusBar().showMessage(tr("Không có gì để hoàn tác"), 2000)
            return
        entry = self._undo_stack.pop()
        self._undo_key = None
        was_open = self.edit_panel.is_bound()
        for page, blocks in entry:
            if page not in self.pages:
                continue
            picked = page.selected_set
            page.blocks = blocks
            page.selected_set = {i for i in picked if i < len(blocks)}
            page.selected_idx = max(page.selected_set, default=-1)
            page.invalidate_cache()
            page.update()
        self.mark_dirty()
        targets = self.selected_targets() if was_open else []
        if targets:
            self.edit_panel.bind(targets, self.get_text_slot())  # the old blocks are gone, so rebind
        else:
            self.edit_panel.close_pane()
        self.statusBar().showMessage(tr("Đã hoàn tác"), 2000)

    def _reset_edit_state(self):
        self._undo_stack = []
        self._undo_key = None
        self.edit_panel.close_pane()
        for page in self.pages:
            page.selected_set = set()
            page.selected_idx = -1

    def clear_selection_except(self, keep=None):
        for page in self.pages:
            if page is not keep and (page.selected_set or page.selected_idx >= 0):
                page.clear_selection()

    def _visible_pages(self):
        if self.view_mode != "webtoon":
            return list(self.scroll_content.shown_pages())
        top = self.scroll.verticalScrollBar().value()
        bottom = top + self.scroll.viewport().height()
        visible = [p for p in self.pages if p.y() < bottom and p.y() + p.height() > top]
        if not visible and self.active_page is not None:
            visible = [self.active_page]
        return visible

    def select_all_blocks(self):
        """Ctrl+A in edit mode: select every textbox on the page(s) currently on screen."""
        if not self.edit_mode or self.display_mode == 0:
            return
        pages = self._visible_pages()
        self.clear_selection_except(None)
        total = 0
        for page in pages:
            page.select_all()
            total += len(page.blocks)
        self.on_selection_changed()
        self.statusBar().showMessage(tr("Đã chọn {0} textbox").format(total), 2000)

    def selected_targets(self):
        return [
            (page, page.blocks[index])
            for page in self.pages for index in sorted(page.selected_set)
            if index < len(page.blocks)
        ]

    def on_selection_changed(self):
        panel = self.edit_panel
        if panel.is_bound():
            targets = self.selected_targets()
            if targets:
                panel.bind(targets, self.get_text_slot())
            else:
                panel.close_pane()
        self.update_ui_state()

    def open_edit_pane(self, page, index: int):
        if not 0 <= index < len(page.blocks):
            return
        targets = self.selected_targets()
        if not any(blk is page.blocks[index] for _p, blk in targets):
            targets = [(page, page.blocks[index])]
        self.edit_panel.bind(targets, self.get_text_slot())
        self.update_ui_state()

    def delete_selected(self, target=None):
        """Delete key: remove the textbox, the mask or both, following the move mode unless `target` is given."""
        if not self.edit_mode:
            return
        target = target or self.move_target
        pages = [page for page in self.pages if page.selected_set]
        if not pages:
            return
        self.push_undo(pages)
        self.edit_panel.close_pane()
        count = sum(page.delete_selected(target) for page in pages)
        self.mark_dirty()
        label = {"text": "textbox", "mask": "mask"}.get(target, "textbox và mask")
        self.statusBar().showMessage(tr("Đã xoá {0} của {1} khối").format(label, count), 2500)

    def _auto_pick_active_page(self):
        if not self.pages:
            return None

        # Choose the page closest to the viewport center.
        viewport = self.scroll.viewport()
        center_y = self.scroll.verticalScrollBar().value() + (viewport.height() / 2)
        best_page = None
        best_distance = None
        for page in self.pages:
            page_center_y = page.y() + (page.height() / 2)
            distance = abs(page_center_y - center_y)
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_page = page

        if best_page is not None:
            self.set_active_page(best_page)
        return best_page

    def mark_dirty(self):
        self.is_dirty = True
        self.update_ui_state()

    def update_ui_state(self):
        has_pages = bool(self.pages)
        active_name = ""
        if self.active_page is not None and self.active_page in self.pages:
            idx = self.pages.index(self.active_page) + 1
            active_name = (
                f"Trang {idx}/{len(self.pages)}: "
                f"{os.path.basename(self.active_page.img_path)}"
            )
        self.active_page_label.setText(f"Trang active: {active_name or tr("chưa chọn")}")
        self.btn_save.setToolTip(tr("Lưu project (Ctrl+S) — có thay đổi chưa lưu") if self.is_dirty else tr("Lưu project (Ctrl+S)"))
        self.setWindowTitle(self.WINDOW_TITLE + (" *" if self.is_dirty else ""))
        # Pages still arriving from an archive: whole-project operations wait until they are all there.
        has_all_pages = has_pages and not self._archive_loading
        for btn in [
            self.btn_mirror,
            self.btn_replace_text,
            self.btn_replace_font,
            self.btn_font_up,
            self.btn_font_down,
            self.btn_shift_all_back,
            self.btn_shift_all_fwd,
            self.btn_shift_here_back,
            self.btn_shift_here_fwd,
        ]:
            btn.setEnabled(has_all_pages)
        for btn in [
            self.btn_layout_vertical,
            self.btn_layout_horizontal,
            self.btn_move_both,
            self.btn_move_text,
            self.btn_move_mask,
            self.btn_rotate_left,
            self.btn_rotate_right,
            self.btn_rotate_all,
            self.btn_rotate_all_left,
            self.btn_reset_rotate,
            self.btn_prev_page,
            self.btn_next_page,
            self.page_spin,
        ]:
            btn.setEnabled(has_pages)
        self.btn_layout_vertical.setChecked(self.text_orientation == "vertical")
        self.btn_layout_horizontal.setChecked(self.text_orientation == "horizontal")
        self.btn_move_both.setChecked(self.move_target == "both")
        self.btn_move_text.setChecked(self.move_target == "text")
        self.btn_move_mask.setChecked(self.move_target == "mask")
        self.btn_undo.setEnabled(bool(self._undo_stack))
        self.btn_delete.setEnabled(any(page.selected_set for page in self.pages))

    def update_all_pages(self):
        self.zoom_status_label.setText(f"Zoom: {self.zoom_factor * 100:.0f}%")
        for page in self.pages:
            page.apply_zoom(self.zoom_factor)
            page.update()
        self.scroll_content.relayout()

    def _on_scroll_settled(self):
        self._sync_current_from_scroll()
        self._trim_offscreen_pages()
        self._position_timer.start()

    # ── resume reading ──────────────────────────────────────────────────────────────────────────────────────────

    def _current_page_offset(self) -> float:
        """How far down the current page the view is (webtoon only), as a 0..1 fraction."""
        if self.view_mode != "webtoon" or not self.pages:
            return 0.0
        page = self.pages[min(self.current_index, len(self.pages) - 1)]
        return (self.scroll.verticalScrollBar().value() - page.y()) / max(1, page.height())

    def _save_reading_position(self):
        if not self.pages or self.current_source is None or self._resume_target is not None:
            return
        if self.view_mode == "webtoon":
            self._sync_current_from_scroll()
        kind, path = self.current_source
        self._positions.save(kind, path, self.current_index, self._current_page_offset(), len(self.pages))

    def _begin_resume(self, kind: str, path: str):
        """Remember the opened comic and queue a jump to where it was left last time."""
        self.current_source = (kind, path)
        self._resume_target = None
        entry = self._positions.get(kind, path)
        if entry and (int(entry.get("index", 0)) > 0 or float(entry.get("offset", 0.0)) > 0.0):
            self._resume_target = (int(entry["index"]), float(entry.get("offset", 0.0)))

    def _apply_resume(self):
        target = self._resume_target
        if target is None or not self.pages:
            return
        self._resume_target = None
        index = min(target[0], len(self.pages) - 1)
        self.goto_page(index)
        if self.view_mode == "webtoon" and target[1] > 0:
            page = self.pages[index]
            self.scroll.verticalScrollBar().setValue(page.y() + int(target[1] * page.height()))
        self.statusBar().showMessage(tr("Tiếp tục từ trang {0}/{1}").format(index + 1, len(self.pages)), 3000)

    def resume_last_reading(self):
        """Reopen the comic read most recently, at the position it was left."""
        last = self._positions.last()
        if last is None or not os.path.exists(last["path"]):
            self.statusBar().showMessage(tr("Chưa có truyện nào để đọc tiếp"), 3000)
            return
        self.open_recent(last)

    def open_recent(self, entry: dict):
        if entry["kind"] == "archive":
            self.open_archive_path(entry["path"])
        else:
            self._open_directory_core(
                entry["path"], combined_json_path=self._find_preferred_combined_json(entry["path"]),
            )

    def populate_recent_menu(self, menu, limit: int = 10):
        """Fill `menu` with the comics read last that still exist, newest first."""
        menu.clear()
        entries = [entry for entry in self._positions.recent() if os.path.exists(entry["path"])][:limit]
        if not entries:
            menu.addAction(tr("(Chưa có truyện nào)")).setEnabled(False)
            return
        for entry in entries:
            name = os.path.basename(os.path.normpath(entry["path"])) or entry["path"]
            total = int(entry.get("total", 0))
            where = f"trang {int(entry['index']) + 1}" + (f"/{total}" if total else "")
            menu.addAction(f"{name}  –  {where}", lambda _checked=False, item=entry: self.open_recent(item))

    def _trim_offscreen_pages(self):
        """Keep decoded pixels only for pages near the viewport so a huge chapter does not exhaust RAM."""
        if self.view_mode != "webtoon":
            shown = self.scroll_content.shown_pages()
            for page in self.pages:
                if page not in shown:
                    page.release_pixmaps()
            return
        bar = self.scroll.verticalScrollBar()
        viewport_h = self.scroll.viewport().height()
        top = bar.value() - viewport_h * 1.5
        bottom = bar.value() + viewport_h * 2.5
        for page in self.pages:
            if page._pixmap is None and page._masked_cache is None:
                continue
            if page.y() + page.height() < top or page.y() > bottom:
                page.release_pixmaps()

    def zoom_reset(self):
        self._apply_zoom(1.0 / float(self.zoom_factor))

    def _apply_zoom(self, factor: float, anchor_in_viewport=None):
        old_zoom = float(self.zoom_factor)
        new_zoom = max(0.05, min(4.0, old_zoom * float(factor)))
        if abs(new_zoom - old_zoom) < 1e-9:
            return
        self._fit_kind = None
        self._sync_fit_buttons()

        viewport = self.scroll.viewport()
        if anchor_in_viewport is None:
            anchor = QPointF(viewport.width() / 2.0, viewport.height() / 2.0)
        else:
            anchor = QPointF(float(anchor_in_viewport.x()), float(anchor_in_viewport.y()))

        hbar = self.scroll.horizontalScrollBar()
        vbar = self.scroll.verticalScrollBar()
        content_x = hbar.value() + anchor.x()
        content_y = vbar.value() + anchor.y()

        ratio = new_zoom / old_zoom
        self.zoom_factor = new_zoom
        self.update_all_pages()

        hbar.setValue(int(round(content_x * ratio - anchor.x())))
        vbar.setValue(int(round(content_y * ratio - anchor.y())))

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Resize:
            self.scroll_content.set_viewport_size(self.scroll.viewport().size())
            if self._fit_kind:
                self._apply_fit()
        if watched is self.scroll.viewport() and event.type() == QEvent.Type.Wheel:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = event.angleDelta().y()
                factor = 1.1 if delta > 0 else (1 / 1.1)
                self._apply_zoom(factor, event.position())
                event.accept()
                return True
            if self._wheel_turns_page(event):
                event.accept()
                return True
        if watched is self.scroll.viewport() and not self.edit_mode and self.view_mode != "webtoon":
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self.nav_press(event.globalPosition(), False)
            elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self.nav_release(event.globalPosition())
        return super().eventFilter(watched, event)

    # ── manga page turning by wheel, click and drag ───────────────────────────────────────

    EDGE_PAUSE = 0.3  # seconds the wheel must keep going at the end of a page before it turns
    EDGE_STALE = 2.0  # a pause longer than this starts over
    NAV_ZONE = 0.3  # share of the window width, at each side, where a click turns the page
    NAV_DRAG = 80  # pixels of horizontal drag that turn the page

    def _wheel_turns_page(self, event) -> bool:
        """Manga modes: stop at the end of the page, keep scrolling to turn to the next or previous one."""
        if self.view_mode == "webtoon" or not self.pages or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return False
        delta = event.angleDelta().y()
        if not delta:
            return False
        direction = 1 if delta < 0 else -1
        bar = self.scroll.verticalScrollBar()
        if (bar.value() < bar.maximum()) if direction > 0 else (bar.value() > bar.minimum()):
            self._edge_dir = 0
            return False
        now = time.monotonic()
        if self._edge_dir != direction or now - self._edge_last > self.EDGE_STALE:
            self._edge_dir, self._edge_armed = direction, now
        elif now - self._edge_armed >= self.EDGE_PAUSE:
            self._edge_dir = 0
            self._turn_page(direction)
        self._edge_last = now
        return True

    def _turn_page(self, direction: int):
        before = self.current_index
        self.spread_step(direction)
        if direction < 0 and self.current_index != before:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())  # going back lands on the bottom of the previous page

    def nav_press(self, global_pos, on_block: bool):
        if self.edit_mode or self.view_mode == "webtoon":
            self._nav_press = None
            return
        self._nav_press = (QPointF(global_pos), on_block)

    def nav_release(self, global_pos):
        """A click in the left or right part of the window, or a horizontal drag, turns the page."""
        press, self._nav_press = self._nav_press, None
        if press is None or self.edit_mode or self.view_mode == "webtoon" or not self.pages:
            return
        start, on_block = press
        dx, dy = global_pos.x() - start.x(), global_pos.y() - start.y()
        if abs(dx) >= self.NAV_DRAG and abs(dx) > 1.5 * abs(dy):
            # Dragging the page to the right reveals the page on its left, which is the next one when reading right to left.
            forward = dx > 0 if self.reading_rtl else dx < 0
            self._turn_page(1 if forward else -1)
            return
        if on_block or abs(dx) > 5 or abs(dy) > 5:
            return
        viewport = self.scroll.viewport()
        x = viewport.mapFromGlobal(start.toPoint()).x()
        width = viewport.width()
        if x < width * self.NAV_ZONE:
            self._turn_page(1 if self.reading_rtl else -1)
        elif x > width * (1 - self.NAV_ZONE):
            self._turn_page(-1 if self.reading_rtl else 1)

    # ── directory / JSON loading ──────────────────────────────────────────────

    def _default_combined_json_path(self, directory: str) -> str:
        folder_name = os.path.basename(os.path.normpath(directory)) or "project"
        return os.path.join(directory, f"{folder_name}.json")

    def _clear_pages(self):
        self._save_reading_position()
        self.current_source = None
        self._resume_target = None
        self.scroll_content.clear()
        self.pages = []
        self.current_index = 0
        self._reset_thumbnails()
        self.active_page = None
        self.current_directory = None
        self.current_combined_json_path = None
        self.is_dirty = False
        self.archive_sources = {}
        self._release_archive_tempdir()
        self._reset_edit_state()

    def _release_archive_tempdir(self):
        self._stop_archive_loader()
        if self._archive_tempdir is not None:
            self._archive_tempdir.cleanup()
            self._archive_tempdir = None

    def _stop_archive_loader(self):
        loader = self._archive_loader
        self._archive_token += 1  # drops signals still queued from the old loader
        self._archive_loading = False
        if loader is not None:
            loader.cancel()
            loader.wait()
            loader.deleteLater()
            self._archive_loader = None

    def _find_preferred_combined_json(self, directory: str):
        """The folder's combined project: its .mgt when that exists and is not older than the .json."""
        candidate = self._default_combined_json_path(directory)
        json_ok = os.path.exists(candidate) and is_combined_project(candidate)
        mgt_path = os.path.splitext(candidate)[0] + MGT_EXTENSION
        if os.path.isfile(mgt_path) and is_mgt(mgt_path):
            if not json_ok or os.path.getmtime(mgt_path) >= os.path.getmtime(candidate):
                return mgt_path
        return candidate if json_ok else None

    def _load_combined_pages_into_current_view(self, combined_json_path: str):
        image_paths = [page.img_path for page in self.pages]
        if is_mgt_path(combined_json_path):
            blocks_by_path, entries, archive = load_mgt(combined_json_path, image_paths)
            for page in self.pages:
                page.set_clean_source(archive, entries.get(page.img_path))
                page.set_blocks_direct(blocks_by_path.get(page.img_path, []))
            return
        if not is_combined_project(combined_json_path):
            raise ValueError(tr("File JSON không phải project tổng hợp hợp lệ"))
        result = load_combined_project(combined_json_path, image_paths)
        for page in self.pages:
            page.set_clean_source(None, None)
            page.set_blocks_direct(result.get(page.img_path, []))
            page.invalidate_cache()

    def _open_directory_core(self, directory: str, combined_json_path=None):
        with busy_dialog(self, tr("Đang mở"), tr("Đang nạp trang từ {0}...").format(os.path.basename(directory) or directory)):
            self._open_directory_pages(directory, combined_json_path)

    def _open_directory_pages(self, directory: str, combined_json_path=None):
        self._clear_pages()
        self.current_directory = directory

        files = sorted(
            f for f in os.listdir(directory)
            if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS
        )
        if not files:
            QMessageBox.information(
                self, tr("Mở thư mục"), tr("Không tìm thấy ảnh nào trong thư mục đã chọn.")
            )
            return

        use_combined = combined_json_path is not None
        for file_name in files:
            img_path = os.path.join(directory, file_name)
            json_path = os.path.splitext(img_path)[0] + ".json"
            page = MangaPage(img_path, json_path, self, auto_load_json=not use_combined)
            self._add_page_widget(page)

        if use_combined:
            try:
                self._load_combined_pages_into_current_view(combined_json_path)
            except Exception as exc:
                QMessageBox.critical(self, "Load JSON", str(exc))
                return
            self.current_combined_json_path = combined_json_path
            self.statusBar().showMessage(
                tr("Đã mở {0} trang từ JSON: {1}").format(len(self.pages), os.path.basename(combined_json_path)),
                3000,
            )
        else:
            self.current_combined_json_path = os.path.splitext(
                self._default_combined_json_path(directory)
            )[0] + MGT_EXTENSION
            self.statusBar().showMessage(tr("Đã mở {0} trang").format(len(self.pages)), 2500)

        self.update_all_pages()
        self.update_ui_state()
        self._begin_resume("dir", directory)
        if self._resume_target is not None:
            QTimer.singleShot(0, self._apply_resume)

    def open_directory(self):
        dir_path = QFileDialog.getExistingDirectory(self, tr("Chọn thư mục Manga"))
        if not dir_path:
            return
        combined_json_path = self._find_preferred_combined_json(dir_path)
        self._open_directory_core(dir_path, combined_json_path=combined_json_path)

    def open_archive(self):
        patterns = " ".join(f"*{ext}" for ext in sorted(ARCHIVE_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn truyện nén"), "", tr("Truyện nén ({0})").format(patterns)
        )
        if path:
            self.open_archive_path(path)

    def open_archive_path(self, path: str):
        """Open a ZIP/CBZ/RAR/CBR: pages appear one by one while a background thread extracts the rest."""
        self._clear_pages()
        self._begin_resume("archive", path)
        self._archive_tempdir = tempfile.TemporaryDirectory(prefix="manga-reader-")
        self._archive_name = os.path.basename(path)
        self._archive_total = 0
        self._archive_loading = True
        self.current_combined_json_path = default_project_path([path])
        loader = ArchiveLoader(self._archive_token, path, self._archive_tempdir.name, self)
        loader.prepared.connect(self._on_archive_prepared)
        loader.page_ready.connect(self._on_archive_page_ready)
        loader.failed.connect(self._on_archive_failed)
        self._archive_loader = loader
        self.statusBar().showMessage(tr("Đang mở {0}...").format(self._archive_name))
        self.update_ui_state()
        loader.start(QThread.Priority.LowPriority)

    def _on_archive_prepared(self, token, total, directory, sources):
        if token != self._archive_token:
            return
        self._archive_total = total
        self.archive_sources = sources
        self.current_directory = directory

    def _on_archive_page_ready(self, token, index, image_path):
        if token != self._archive_token:
            return
        page = MangaPage(image_path, os.path.splitext(image_path)[0] + ".json", self)
        page.apply_zoom(self.zoom_factor)
        self._add_page_widget(page)
        if self._resume_target is not None and (
            len(self.pages) > self._resume_target[0] or index + 1 >= self._archive_total
        ):
            QTimer.singleShot(0, self._apply_resume)
        if index + 1 >= self._archive_total:
            self._archive_loading = False
            self._load_archive_project()
            self.statusBar().showMessage(tr("Đã mở {0} trang từ {1}").format(len(self.pages), self._archive_name), 3000)
        else:
            self.statusBar().showMessage(tr("Đang giải nén {0}/{1} - {2}").format(index + 1, self._archive_total, self._archive_name))
        self.update_ui_state()

    def _load_archive_project(self):
        """Use the .mgt beside the archive; the archive's own JSON (older versions) is only a fallback."""
        path = self.current_combined_json_path
        if not (path and os.path.isfile(path) and is_mgt(path)):
            return
        try:
            self._load_combined_pages_into_current_view(path)
        except Exception as exc:
            self.statusBar().showMessage(tr("Không nạp được {0}: {1}").format(os.path.basename(path), exc), 5000)
            return
        self.update_all_pages()

    def _on_archive_failed(self, token, message):
        if token != self._archive_token:
            return
        self._archive_loading = False
        self.statusBar().clearMessage()
        if not self.pages:
            self._release_archive_tempdir()
        self.update_ui_state()
        QMessageBox.critical(self, tr("Mở file nén"), message)

    def wait_for_archive_load(self, timeout_ms: int = 20000):
        """Block (while pumping events) until the background extraction has delivered every page."""
        deadline = time.monotonic() + timeout_ms / 1000.0
        while self._archive_loading and time.monotonic() < deadline:
            if self._archive_loader is not None:
                self._archive_loader.wait(10)
            QApplication.processEvents()

    # def load_combined_json(self):
    #     json_path, _ = QFileDialog.getOpenFileName(
    #         self, "Chọn file JSON tổng hợp", "", "JSON (*.json)"
    #     )
    #     if not json_path:
    #         return
    #     directory = os.path.dirname(json_path)
    #     try:
    #         self._open_directory_core(directory, combined_json_path=json_path)
    #     except Exception as exc:
    #         QMessageBox.critical(self, "Load JSON", str(exc))

    def load_combined_json(self):
        json_path, _ = QFileDialog.getOpenFileName(
            self, tr("Chọn file JSON/MGT để nạp Text"), "",
            "Project (*.json *.mgt);;JSON (*.json);;MangaText + inpaint (*.mgt)",
        )
        if not json_path:
            return

        try:
            # If the viewer already has pages loaded, attempt to map JSON data into them
            if self.pages:
                self._load_combined_pages_into_current_view(json_path)
                self._reset_edit_state()
                self.current_combined_json_path = json_path
                self.is_dirty = False
                self.update_all_pages()
                self.update_ui_state()
                self.statusBar().showMessage(tr("Đã cập nhật dữ liệu text từ: {0}").format(os.path.basename(json_path)), 3000)
                return

            # No pages open: try to open pages described by the JSON file.
            archive = None
            if is_mgt_path(json_path):
                archive = MgtArchive(json_path)
                archive.register_fonts()
                data = archive.project()
            else:
                with open(json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

            pages = []
            if isinstance(data, dict) and data.get("type") == "combined_project":
                pages = data.get("pages", [])
            elif isinstance(data, dict) and "blocks" in data:
                # Single-page project stored as dict
                pages = [{
                    "filename": os.path.basename(os.path.splitext(json_path)[0]) + ".jpg",
                    "image_size": data.get("image_size", []),
                    "blocks": data.get("blocks", []),
                }]
            elif isinstance(data, list):
                # Plain array of blocks
                pages = [{
                    "filename": os.path.basename(os.path.splitext(json_path)[0]) + ".jpg",
                    "image_size": [],
                    "blocks": data,
                }]
            else:
                raise ValueError(tr("Định dạng JSON không được nhận diện"))

            json_dir = os.path.dirname(json_path)
            created = 0
            for page in pages:
                fname = page.get("filename") or ""
                # Try to find the image in same folder (support common extensions)
                candidates = [fname]
                if not os.path.isabs(fname):
                    candidates = [os.path.join(json_dir, fname)] + [os.path.join(json_dir, os.path.splitext(fname)[0] + ext) for ext in [".jpg", ".png", ".jpeg", ".webp"]]
                found = None
                for c in candidates:
                    if os.path.exists(c):
                        found = c
                        break
                if not found:
                    # Skip pages without matching image file
                    continue
                json_path_for_image = os.path.splitext(found)[0] + ".json"
                page_widget = MangaPage(found, json_path_for_image, self, auto_load_json=False)
                # Set blocks from page data
                page_widget.set_blocks(page.get("blocks", []), original_size=page.get("image_size"))
                if archive is not None:
                    page_widget.set_clean_source(archive, page.get(LAYER_KEY))
                self._add_page_widget(page_widget)
                created += 1

            if created == 0:
                raise ValueError(tr("Không tìm thấy ảnh tương ứng trong thư mục JSON"))

            self.current_combined_json_path = json_path
            self.current_directory = json_dir
            self.update_all_pages()
            self.update_ui_state()
            self.statusBar().showMessage(tr("Đã mở {0} trang từ JSON: {1}").format(created, os.path.basename(json_path)), 3000)

        except Exception as exc:
            QMessageBox.critical(self, tr("Lỗi nạp dữ liệu"), tr("Không thể nạp dữ liệu JSON: {0}").format(str(exc)))

    # ── display / edit mode ───────────────────────────────────────────────────

    def get_text_slot(self) -> int:
        return max(0, self.display_mode - 1)

    def get_block_display_text(self, block: TextBlock) -> str:
        if self.display_mode == 0:
            return ""
        if self.display_mode == 1:
            return block.text
        translations = block.translations
        idx = self.display_mode - 2
        if idx < len(translations) and translations[idx]:
            return translations[idx]
        for item in translations:
            if item:
                return item
        return block.text

    def set_display_mode(self, mode: int):
        self.display_mode = int(mode)
        if self.edit_panel.is_bound():
            if self.display_mode == 0:
                self.edit_panel.close_pane()
            else:
                self.edit_panel.bind(self.edit_panel.targets, self.get_text_slot())
        self.update_all_pages()
        self.update_ui_state()

    def toggle_edit_mode(self):
        self.edit_mode = self.btn_edit_mode.isChecked()
        if not self.edit_mode:
            self.edit_panel.close_pane()
        self.statusBar().showMessage(
            f"Edit Mode: {tr("BẬT") if self.edit_mode else tr("TẮT")}", 2500
        )
        self.update_ui_state()
        self.update_all_pages()

    # ── block operations ──────────────────────────────────────────────────────

    def move_selected_block(self, dx: float, dy: float):
        pages = [page for page in self.pages if page.selected_set]
        if not pages:
            return
        self.push_undo(pages, key="move")
        for page in pages:
            page.move_selected(dx, dy, target=self.move_target)

    def set_text_orientation(self, orientation: str):
        if orientation not in ("vertical", "horizontal"):
            return
        if self.text_orientation == orientation:
            return
        self.text_orientation = orientation
        for page in self.pages:
            page.update()
        self.update_ui_state()

    def set_move_target(self, target: str):
        if target not in ("both", "text", "mask"):
            return
        self.move_target = target
        self.update_ui_state()

    @staticmethod
    def _shift_html_font_size(html: str, delta: int, default_size: float) -> str:
        from PyQt6.QtGui import QTextCursor, QTextDocument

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
                size = char_format.fontPointSize() or default_size
                char_format.setFontPointSize(max(1.0, size + delta))
                cursor.setCharFormat(char_format)
                fragment_iterator += 1
            text_block = text_block.next()
        return doc.toHtml()

    def adjust_all_font_sizes(self, delta: int):
        """Grow or shrink the font of every textbox on every page, for the column being displayed."""
        if not self.pages:
            return
        self.push_undo(self.pages)
        slot = self.get_text_slot()
        count = 0
        for page in self.pages:
            for block in page.blocks:
                old_size = block.get_font_size(slot)
                block.set_font_size(slot, old_size + delta)
                html_by_slot = getattr(block, "html_text", None)
                if isinstance(html_by_slot, dict) and html_by_slot.get(slot):
                    html_by_slot[slot] = self._shift_html_font_size(html_by_slot[slot], delta, old_size)
                count += 1
            page.update()
        self.mark_dirty()
        self.statusBar().showMessage(
            tr("{0} cỡ chữ {1} cho {2} textbox").format('Tăng' if delta > 0 else 'Giảm', abs(delta), count), 2500
        )

    def mirror_all_pages(self):
        self.push_undo(self.pages)
        for page in self.pages:
            page.mirror_blocks()
        self.statusBar().showMessage(tr("Đã mirror {0} trang").format(len(self.pages)), 2000)

    def replace_text_globally(self):
        find_text, ok = QInputDialog.getText(self, tr("Tìm văn bản"), tr("Tìm:"))
        if not ok or not find_text:
            return
        replace_str, ok = QInputDialog.getText(self, tr("Thay thế"), tr("Thay bằng:"))
        if not ok:
            return
        self.push_undo(self.pages)
        changed = sum(page.replace_text(find_text, replace_str) for page in self.pages)
        self.statusBar().showMessage(tr("Đã thay {0} vị trí").format(changed), 2500)

    def replace_font_globally(self):
        from PyQt6.QtGui import QFontDatabase
        
        used_fonts = sorted({b.font_family for page in self.pages for b in page.blocks})
        if not used_fonts:
            QMessageBox.information(self, tr("Thay thế font"), tr("Chưa có font nào."))
            return
            
        # Lấy danh sách toàn bộ font hệ thống đang có trên máy
        all_system_fonts = QFontDatabase.families()
        
        dlg = ReplaceFontDialog(
            used_fonts=used_fonts, 
            available_fonts=all_system_fonts,  # Đã sửa: Truyền toàn bộ font máy tính vào đây
            parent=self
        )
        if dlg.exec():
            vals = dlg.values()
            old_font = vals["source_font"]
            new_font = vals["target_font"]
            scope_all = vals.get("all_pages", True)
            target_pages = self.pages if scope_all else (
                [self.active_page] if self.active_page else []
            )
            self.push_undo(target_pages)
            changed = sum(page.replace_font(old_font, new_font) for page in target_pages)
            if changed:
                self.statusBar().showMessage(tr("Đã thay {0} block").format(changed), 2500)

    # ── page-shift operations ─────────────────────────────────────────────────

    def shift_pages(self, direction: str, scope: str):
        """Reassign blocks between adjacent pages.

        direction: 'forward'  → each page's blocks shift to page+1
                   'backward' → each page's blocks shift to page-1

        scope: 'all'                → affects all pages
               'from_here_forward' → active page and all pages after it
             'from_here_backward'→ active page and all pages after it

        In 'forward': affected[0] becomes empty; others receive the previous
        page's blocks.  In 'backward': affected[-1] becomes empty; others
        receive the next page's blocks.
        """
        if not self.pages:
            return

        n = len(self.pages)
        active_idx = None
        if self.active_page in self.pages:
            active_idx = self.pages.index(self.active_page)

        if scope in ("from_here_forward", "from_here_backward") and active_idx is None:
            auto_page = self._auto_pick_active_page()
            if auto_page in self.pages:
                active_idx = self.pages.index(auto_page)
                self.statusBar().showMessage(
                    tr("Đã tự chọn trang active: {0}").format(os.path.basename(auto_page.img_path)),
                    2000,
                )
            else:
                self.statusBar().showMessage(tr("Không thể tự xác định trang active."), 3000)
                return

        if scope == "all":
            affected = list(range(n))
        elif scope == "from_here_forward":
            affected = list(range(active_idx, n))
        elif scope == "from_here_backward":
            affected = list(range(active_idx, n))
        else:
            return

        if len(affected) < 2:
            self.statusBar().showMessage(tr("Cần ít nhất 2 trang để dịch chuyển."), 2500)
            return

        # Snapshot the current block lists before modifying anything
        snap = {i: list(self.pages[i].blocks) for i in range(n)}
        self.push_undo([self.pages[i] for i in affected])

        if direction == "forward":
            # affected[0] becomes empty; affected[k] gets snap[affected[k-1]]
            self.pages[affected[0]].set_blocks_direct([])
            for k in range(1, len(affected)):
                self.pages[affected[k]].set_blocks_direct(snap[affected[k - 1]])

        elif direction == "backward":
            # affected[-1] becomes empty; affected[k] gets snap[affected[k+1]]
            for k in range(len(affected) - 1):
                self.pages[affected[k]].set_blocks_direct(snap[affected[k + 1]])
            self.pages[affected[-1]].set_blocks_direct([])

        self.mark_dirty()
        direction_str = tr("về sau") if direction == "forward" else tr("về trước")
        self.statusBar().showMessage(
            tr("Đã dịch chuyển khối {0} trên {1} trang").format(direction_str, len(affected)), 2500
        )

    # ── save ──────────────────────────────────────────────────────────────────

    def save_all_pages(self):
        if not self.pages:
            return
        if self.archive_sources and self._archive_loading:
            self.statusBar().showMessage(tr("Đang giải nén nền, hãy đợi tải xong các trang rồi lưu."), 3000)
            return
        path = self.current_combined_json_path
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, tr("Lưu project tổng hợp"), "", "MangaText (*.mgt);;JSON (*.json)"
            )
            if not path:
                return
            if not os.path.splitext(path)[1]:
                path += MGT_EXTENSION
        if is_mgt_path(path):
            self._save_to_mgt(path)
            return
        combined = {
            "type": "combined_project",
            "pages": [p.to_combined_page_payload() for p in self.pages],
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(combined, f, ensure_ascii=False, indent=2)
            self.current_combined_json_path = path
            self.is_dirty = False
            self.update_ui_state()
            self.statusBar().showMessage(
                tr("Đã lưu {0} trang → {1}").format(len(self.pages), os.path.basename(path)), 3000
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("Lưu JSON"), str(exc))

    def _save_to_mgt(self, path):
        """Rewrite the .mgt the pages came from: edited project.json plus the unchanged inpaint layers."""
        pages, layers = [], {}
        for page in self.pages:
            payload = page.to_combined_page_payload()
            entry = payload.get(LAYER_KEY)
            if entry:
                data = page._clean_source[0].read(entry)
                if data is None:
                    payload.pop(LAYER_KEY)
                else:
                    layers[entry] = data
            pages.append(payload)
        try:
            with busy_dialog(self, tr("Đang lưu"), tr("Đang ghi {0}...").format(os.path.basename(path))):
                project = {"type": "combined_project", "format": "mgt", "pages": pages}
                run_blocking(self, lambda: write_mgt(path, project, layers))
        except OSError as exc:
            QMessageBox.warning(self, tr("Lưu MGT"), tr("Không ghi được {0}:\n{1}\n\nHãy chọn nơi lưu khác.").format(path, exc))
            other, _ = QFileDialog.getSaveFileName(self, tr("Lưu project"), path, "MangaText (*.mgt)")
            if other:
                self._save_to_mgt(other)
            return
        except Exception as exc:
            QMessageBox.critical(self, tr("Lưu MGT"), str(exc))
            return
        self.current_combined_json_path = path
        self.is_dirty = False
        self.update_ui_state()
        self.statusBar().showMessage(tr("Đã lưu {0} trang → {1}").format(len(self.pages), os.path.basename(path)), 3000)

    def _update_controller(self):
        if getattr(self, "_updates", None) is None:
            from manga_editor.update_ui import UpdateController
            from manga_editor.updater import reader_target

            self._updates = UpdateController(self, QSettings("MyMangaTool", "MangaReader"), reader_target())
        return self._updates

    def check_for_updates(self):
        self._update_controller().check_now()

    def change_language(self):
        from manga_editor.i18n_ui import choose_language

        choose_language(self, QSettings("MyMangaTool", "MangaReader"), "reader")

    def schedule_update_check(self):
        self._update_controller().schedule_auto_check()

    def closeEvent(self, event):
        self._save_reading_position()
        if self._thumb_loader is not None:
            self._thumb_loader.stop()
            self._thumb_loader.wait()
            self._thumb_loader = None
        self._release_archive_tempdir()
        super().closeEvent(event)

    # ── wheel / keyboard ──────────────────────────────────────────────────────

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            factor = 1.1 if delta > 0 else 1 / 1.1
            self._apply_zoom(factor)
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        if modifiers & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_S:
            self.save_all_pages()
            return
        super().keyPressEvent(event)


# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from manga_editor.app_icon import apply_app_icon, READER_ICON, READER_APP_ID
    app = QApplication(sys.argv)
    apply_app_icon(app, READER_ICON, READER_APP_ID)
    apply_app_theme(app)
    from manga_editor.updater import cleanup_reader_leftovers, reader_install_supported
    if reader_install_supported():
        cleanup_reader_leftovers()  # the exe an earlier update renamed aside
    from manga_editor.splash import LoadingSplash

    splash = LoadingSplash()
    splash.show()
    splash.set_step(tr("Đang nạp font tích hợp..."), 0.3)
    register_builtin_fonts()
    load_user_fonts()
    splash.set_step(tr("Đang dựng giao diện đọc truyện..."), 0.7)
    window = MangaWebtoonViewer()
    enable_dark_title_bar(window)
    window.showMaximized()
    splash.finish(window)
    window.schedule_update_check()
    sys.exit(app.exec())

