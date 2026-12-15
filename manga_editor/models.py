from .i18n import tr
import copy
import math

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor, QTextCursor, QTextDocument

from .builtin_fonts import DEFAULT_FONT_FAMILY


TEXT_SLOT_LABELS = (tr("Văn bản gốc"), tr("Bản dịch 1"), tr("Bản dịch 2"))
TRANSPARENT_MASK_COLOR = "transparent"


def normalize_mask_fill_color(value):
    text = str(value or "").strip()
    if text.lower() == TRANSPARENT_MASK_COLOR:
        return TRANSPARENT_MASK_COLOR
    color = QColor(text)
    return color.name() if color.isValid() else "#ffffff"


def get_block_slot_text(block, slot):
    slot = int(slot)
    if slot == 0:
        return block.text
    translation_index = slot - 1
    if translation_index < len(block.translations):
        return block.translations[translation_index]
    return ""


def set_block_slot_text(block, slot, text, html=None):
    slot = int(slot)
    if slot == 0:
        block.text = text
    else:
        translation_index = slot - 1
        while len(block.translations) <= translation_index:
            block.translations.append("")
        block.translations[translation_index] = text

    if not hasattr(block, "html_text"):
        block.html_text = {}
    if html:
        block.html_text[slot] = html
    else:
        block.html_text.pop(slot, None)


def clear_block_slot(block, slot):
    set_block_slot_text(block, slot, "")


def move_block_slot(block, source_slot, target_slot):
    source_slot = int(source_slot)
    target_slot = int(target_slot)
    if source_slot == target_slot:
        return
    html = getattr(block, "html_text", {}).get(source_slot)
    set_block_slot_text(block, target_slot, get_block_slot_text(block, source_slot), html)
    clear_block_slot(block, source_slot)


def transform_text_case(text, mode):
    """Convert text using Unicode uppercase, lowercase or word-title case."""
    mode = str(mode).casefold()
    if mode == "upper":
        return str(text).upper()
    if mode == "lower":
        return str(text).lower()
    if mode == "proper":
        return str(text).title()
    raise ValueError(tr("Kiểu chữ không hợp lệ: {0}").format(mode))


def _has_mask(block):
    return bool(block.mask_rects or block.mask_polygons)


def _rotated_piece(whole, angle, piece):
    """Re-centre ``piece`` so it appears where it did before ``whole`` was rotated by ``angle``."""
    offset = piece.center() - whole.center()
    radians = math.radians(angle)
    cos, sin = math.cos(radians), math.sin(radians)
    center = QPointF(
        whole.center().x() + offset.x() * cos - offset.y() * sin,
        whole.center().y() + offset.x() * sin + offset.y() * cos,
    )
    return QRectF(
        center.x() - piece.width() / 2.0, center.y() - piece.height() / 2.0,
        piece.width(), piece.height(),
    )


def split_block_rects(rect, angle, orientation, first_side, ratio):
    """Cut ``rect`` into two rectangles that tile it; ``ratio`` is the first part's share.

    orientation "vertical" cuts with a vertical line (first_side "left"/"right"),
    "horizontal" cuts with a horizontal line (first_side "top"/"bottom").
    """
    rect = QRectF(rect)
    ratio = min(0.95, max(0.05, float(ratio)))
    if orientation == "vertical" and first_side in ("left", "right"):
        first_width = rect.width() * ratio
        second_width = rect.width() - first_width
        if first_side == "right":
            first = QRectF(rect.right() - first_width, rect.top(), first_width, rect.height())
            second = QRectF(rect.left(), rect.top(), second_width, rect.height())
        else:
            first = QRectF(rect.left(), rect.top(), first_width, rect.height())
            second = QRectF(rect.left() + first_width, rect.top(), second_width, rect.height())
    elif orientation == "horizontal" and first_side in ("top", "bottom"):
        first_height = rect.height() * ratio
        second_height = rect.height() - first_height
        if first_side == "bottom":
            first = QRectF(rect.left(), rect.bottom() - first_height, rect.width(), first_height)
            second = QRectF(rect.left(), rect.top(), rect.width(), second_height)
        else:
            first = QRectF(rect.left(), rect.top(), rect.width(), first_height)
            second = QRectF(rect.left(), rect.top() + first_height, rect.width(), second_height)
    else:
        raise ValueError(tr("Không thể chia theo {0}/{1}").format(orientation, first_side))
    return _rotated_piece(rect, angle, first), _rotated_piece(rect, angle, second)


def _utf16_length(text):
    return len(text.encode("utf-16-le")) // 2


def text_index_from_qt(text, position):
    """Convert a Qt (UTF-16) cursor position into a Python string index."""
    return len(text.encode("utf-16-le")[:max(0, position) * 2].decode("utf-16-le", "ignore"))


def _slice_html(html, text, cut):
    """Cut rich text at ``cut``; None when the html no longer matches the plain text."""
    document = QTextDocument()
    document.setHtml(html)
    if document.toPlainText() != text:
        return None
    qt_cut = _utf16_length(text[:cut])
    cursor = QTextCursor(document)
    cursor.setPosition(0)
    cursor.setPosition(qt_cut, QTextCursor.MoveMode.KeepAnchor)
    first = cursor.selection().toHtml()
    cursor.setPosition(qt_cut)
    cursor.setPosition(_utf16_length(text), QTextCursor.MoveMode.KeepAnchor)
    return first, cursor.selection().toHtml()


def split_text_block(block, orientation, first_side, ratio, slots):
    """Turn ``block`` into its first part and return the new second text box.

    ``slots`` maps slot -> {"text": full text, "cut": index}. Both parts keep the style and
    mask of the original; text before the cut stays, text after it moves to the new box.
    """
    first_rect, second_rect = split_block_rects(block.rect, block.angle, orientation, first_side, ratio)
    second = TextBlock.from_dict(copy.deepcopy(block.to_dict()))
    second.textbox_id = ""
    second.selected = block.selected
    original_html = dict(block.html_text)
    original_text = {slot: get_block_slot_text(block, slot) for slot in range(3)}

    for slot in range(3):
        if slot not in slots:
            if original_text[slot]:
                clear_block_slot(second, slot)
            continue
        info = slots[slot]
        text = str(info.get("text", ""))
        cut = max(0, min(len(text), int(info.get("cut", len(text)))))
        html = original_html.get(slot) if text == original_text[slot] else None
        pieces = _slice_html(html, text, cut) if html else None
        set_block_slot_text(block, slot, text[:cut].rstrip(), pieces[0] if pieces else None)
        set_block_slot_text(second, slot, text[cut:].lstrip(), pieces[1] if pieces else None)

    block.rect = first_rect
    second.rect = second_rect
    return second


def mask_geometry_key(block):
    """Hashable fingerprint of a block's mask shape; equal keys mean the same visible mask."""
    rects = tuple(tuple(round(float(value), 1) for value in rect) for rect in block.mask_rects or [])
    polygons = tuple(
        tuple((round(float(point[0]), 1), round(float(point[1]), 1)) for point in polygon)
        for polygon in block.mask_polygons or []
    )
    return rects, polygons


def block_visual_bounds(block):
    """Rectangle covering a block's text box and its mask: where it can hide, or be hidden by, another layer."""
    bounds = QRectF(block.rect)
    for rect in block.mask_rects or []:
        if len(rect) == 4:
            bounds = bounds.united(QRectF(float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])))
    for polygon in block.mask_polygons or []:
        xs = [float(point[0]) for point in polygon]
        ys = [float(point[1]) for point in polygon]
        if xs:
            bounds = bounds.united(QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
    return bounds


def blocks_sharing_mask(block, blocks):
    """Other blocks that use the same mask as ``block`` (by mask_id or identical geometry)."""
    if not _has_mask(block):
        return []
    key = mask_geometry_key(block)
    return [
        other for other in blocks
        if other is not block and (
            (block.mask_id and other.mask_id == block.mask_id)
            or (_has_mask(other) and mask_geometry_key(other) == key)
        )
    ]


def _id_numbers(value, length):
    parts = str(value or "").split("_")
    if len(parts) != length or not all(part.isdigit() for part in parts):
        return None
    return [int(part) for part in parts]


def assign_mask_ids(blocks, page_no):
    """Give every mask ``PageNo_maskNo`` and every text box ``PageNo_maskNo_TextBoxNo``.

    Existing numbers are kept so ids stay stable when text boxes are edited or reordered;
    only the page prefix is refreshed and blocks without an id receive the next free number.
    Text boxes without a mask use mask number 0.
    """
    masked = [block for block in blocks if _has_mask(block)]
    groups = {}
    pending = []
    numbered = {}
    for block in masked:
        numbers = _id_numbers(block.mask_id, 2)
        if numbers:
            numbered.setdefault(numbers[1], []).append(block)
        else:
            pending.append(block)
    for mask_no, members in numbered.items():
        # A number only survives for blocks that still share one geometry.
        by_shape = {}
        for member in members:
            by_shape.setdefault(mask_geometry_key(member), []).append(member)
        keeper = max(by_shape.values(), key=len)
        groups[mask_no] = list(keeper)
        pending.extend(member for member in members if member not in keeper)

    mask_by_geometry = {}
    for mask_no, members in groups.items():
        for member in members:
            mask_by_geometry.setdefault(mask_geometry_key(member), mask_no)
    next_mask = max(groups, default=0) + 1
    for block in pending:
        key = mask_geometry_key(block)
        mask_no = mask_by_geometry.get(key)
        if mask_no is None:
            mask_no, next_mask = next_mask, next_mask + 1
            mask_by_geometry[key] = mask_no
        groups.setdefault(mask_no, []).append(block)

    for mask_no, members in groups.items():
        _number_textboxes(members, page_no, mask_no)
        for block in members:
            block.mask_id = f"{page_no}_{mask_no}"
    unmasked = [block for block in blocks if not _has_mask(block)]
    for block in unmasked:
        block.mask_id = ""
    _number_textboxes(unmasked, page_no, 0)


def _number_textboxes(members, page_no, mask_no):
    taken = set()
    unnumbered = []
    for block in members:
        numbers = _id_numbers(block.textbox_id, 3)
        if numbers and numbers[1] == mask_no and numbers[2] not in taken:
            taken.add(numbers[2])
            block.textbox_id = f"{page_no}_{mask_no}_{numbers[2]}"
        else:
            unnumbered.append(block)
    next_number = max(taken, default=0) + 1
    for block in unnumbered:
        block.textbox_id = f"{page_no}_{mask_no}_{next_number}"
        next_number += 1


def sync_shared_masks(blocks, edited):
    """Copy the edited blocks' mask shape and colour to every block sharing their mask_id."""
    done = set()
    for source in edited:
        if not source.mask_id or source.mask_id in done:
            continue
        done.add(source.mask_id)
        for peer in blocks:
            if peer is source or peer.mask_id != source.mask_id:
                continue
            peer.mask_rects = copy.deepcopy(source.mask_rects)
            peer.mask_polygons = copy.deepcopy(source.mask_polygons)
            peer.mask_fill_color = source.mask_fill_color


def unify_shared_masks(blocks):
    """Give every block of a mask_id the union of the shapes currently held by its members."""
    groups = {}
    for block in blocks:
        if block.mask_id:
            groups.setdefault(block.mask_id, []).append(block)
    for members in groups.values():
        if len(members) < 2:
            continue
        rects, polygons, seen_rects, seen_polygons = [], [], set(), set()
        for member in members:
            for rect in member.mask_rects:
                key = tuple(round(float(value), 1) for value in rect)
                if key not in seen_rects:
                    seen_rects.add(key)
                    rects.append(list(rect))
            for polygon in member.mask_polygons:
                key = tuple((round(float(p[0]), 1), round(float(p[1]), 1)) for p in polygon)
                if key not in seen_polygons:
                    seen_polygons.add(key)
                    polygons.append([list(point) for point in polygon])
        for member in members:
            member.mask_rects = copy.deepcopy(rects)
            member.mask_polygons = copy.deepcopy(polygons)


class TextBlock:
    def __init__(self, rect, text):
        self.rect = QRectF(rect)
        self.text = text
        self.selected = False
        self.angle = 0.0
        self.font_family = DEFAULT_FONT_FAMILY
        self._font_sizes = {0: 12, 1: 12, 2: 12}
        self._vertical_text = {0: False, 1: False, 2: False}
        self.h_align = "center"  # left | center | right | justify
        self.v_align = "center"  # top | center | bottom
        self.font_bold = False
        self.font_italic = False
        self.font_underline = False
        self.warp_type = "none"  # none | arc
        self.warp_amount = 0
        self.perspective_enabled = False
        self.perspective_corners = [
            [0.0, 0.0],
            [1.0, 0.0],
            [1.0, 1.0],
            [0.0, 1.0],
        ]
        self.background_transparent = True
        self.background_color = QColor(255, 255, 255)
        self.background_opacity = 1.0
        self.shape = "rectangle"
        self.corner_radius = 10  # For rounded rectangles
        self.text_color = QColor(0, 0, 0)
        self.text_opacity = 1.0  # 0 = see-through letters (the outline still shows), 1 = solid
        self.has_outline = True
        self.outline_color = QColor(255, 255, 255)
        self.outline_thickness = 4
        self.has_glow = False
        self.glow_color = QColor(255, 255, 255)
        self.glow_thickness = 10
        self.translations = []
        self.mask_rects = []  # Original tight text bboxes for masking [x,y,w,h]
        self.mask_polygons = []  # Vector mask contours [[[x,y], ...], ...]
        self.mask_fill_color = "#FFFFFF"  # Hex color or "transparent"
        self.mask_id = ""  # "PageNo_maskNo"; text boxes sharing one mask carry the same id
        self.textbox_id = ""  # "PageNo_maskNo_TextBoxNo"
        # Render mode for text relative to mask polygons:
        # 0 = always visible (on top)
        # 1 = show text OUTSIDE the mask (mask hides inside area)
        # 2 = show text INSIDE the mask (only text within polygon visible)
        self.text_render_mode = 0
        # Rich text: HTML content per display slot (0=original, 1=trans1, 2=trans2)
        # None means use plain text; non-None means use HTML for rendering
        self.html_text = {}  # {0: "<b>hello</b>", 1: "...", ...}
        
    @property
    def vertical_text(self):
        # Backward-compatible default for language slot 0
        return bool(self._vertical_text.get(0, False))

    @vertical_text.setter
    def vertical_text(self, value):
        if isinstance(value, dict):
            self._vertical_text = {int(k): bool(v) for k, v in value.items()}
        else:
            bool_value = bool(value)
            self._vertical_text = {0: bool_value, 1: bool_value, 2: bool_value}

    def get_vertical_text(self, lang_idx):
        return bool(self._vertical_text.get(int(lang_idx), False))

    def set_vertical_text(self, lang_idx, value):
        self._vertical_text[int(lang_idx)] = bool(value)

    @property
    def font_size(self):
        """Legacy shared size; assigning it updates all language slots."""
        return int(self._font_sizes.get(0, 12))

    @font_size.setter
    def font_size(self, value):
        size = max(1, int(value))
        self._font_sizes = {0: size, 1: size, 2: size}

    def get_font_size(self, lang_idx):
        return int(self._font_sizes.get(int(lang_idx), self.font_size))

    def set_font_size(self, lang_idx, value):
        lang_idx = int(lang_idx)
        self._font_sizes[lang_idx] = max(1, int(value))

    def to_dict(self):
        return {
            'rect': [self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height()],
            'text': self.text,
            'angle': float(self.angle),
            'font_family': self.font_family,
            'font_size': int(self.font_size),
            'font_sizes': {str(k): int(v) for k, v in self._font_sizes.items()},
            'vertical_text': self._vertical_text,
            'h_align': self.h_align,
            'v_align': self.v_align,
            'font_bold': bool(self.font_bold),
            'font_italic': bool(self.font_italic),
            'font_underline': bool(self.font_underline),
            'warp_type': self.warp_type,
            'warp_amount': int(self.warp_amount),
            'perspective_enabled': bool(self.perspective_enabled),
            'perspective_corners': self.perspective_corners,
            'background_transparent': bool(self.background_transparent),
            'background_color': self.background_color.name(),
            'background_opacity': float(self.background_opacity),
            'shape': self.shape,
            'corner_radius': int(self.corner_radius),
            'text_color': self.text_color.name(),
            'text_opacity': round(float(self.text_opacity), 3),
            'has_outline': bool(self.has_outline),
            'outline_color': self.outline_color.name(),
            'outline_thickness': int(self.outline_thickness),
            'has_glow': bool(self.has_glow),
            'glow_color': self.glow_color.name(),
            'glow_thickness': int(self.glow_thickness),
            'translations': self.translations,
            'mask_rects': self.mask_rects,
            'mask_polygons': self.mask_polygons,
            'mask_fill_color': self.mask_fill_color,
            'mask_id': self.mask_id,
            'textbox_id': self.textbox_id,
            'text_render_mode': int(self.text_render_mode),
            'html_text': self.html_text,
        }

    @classmethod
    def from_dict(cls, data):
        rect = QRectF(*data['rect'])
        block = cls(rect, data.get('text', ''))
        block.angle = float(data.get('angle', 0.0))
        block.font_family = data.get('font_family', DEFAULT_FONT_FAMILY)
        block.font_size = int(data.get('font_size', 12))
        raw_font_sizes = data.get('font_sizes', {})
        if isinstance(raw_font_sizes, dict):
            for slot in range(3):
                value = raw_font_sizes.get(str(slot), raw_font_sizes.get(slot, block.font_size))
                block.set_font_size(slot, value)
        raw_vtext = data.get('vertical_text', False)
        if isinstance(raw_vtext, dict):
            block.vertical_text = raw_vtext
        else:
            block.vertical_text = bool(raw_vtext)
        block.h_align = data.get('h_align', "center")
        block.v_align = data.get('v_align', "center")
        block.font_bold = bool(data.get('font_bold', False))
        block.font_italic = bool(data.get('font_italic', False))
        block.font_underline = bool(data.get('font_underline', False))
        block.warp_type = data.get('warp_type', "none")
        block.warp_amount = int(data.get('warp_amount', 0))
        block.perspective_enabled = bool(data.get('perspective_enabled', False))
        raw_corners = data.get('perspective_corners', block.perspective_corners)
        if isinstance(raw_corners, list) and len(raw_corners) == 4:
            normalized = []
            for item in raw_corners:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    normalized.append([float(item[0]), float(item[1])])
            if len(normalized) == 4:
                block.perspective_corners = normalized
        block.background_transparent = bool(data.get('background_transparent', False))
        block.background_color = QColor(data.get('background_color', "#FFFFFF"))
        block.background_opacity = float(data.get('background_opacity', 1.0))
        block.shape = data.get('shape', "rectangle")
        block.corner_radius = int(data.get('corner_radius', 10))
        block.text_color = QColor(data.get('text_color', "#000000"))
        try:
            block.text_opacity = max(0.0, min(1.0, float(data.get('text_opacity', 1.0))))
        except (TypeError, ValueError):
            block.text_opacity = 1.0
        block.has_outline = bool(data.get('has_outline', True))
        block.outline_color = QColor(data.get('outline_color', "#FFFFFF"))
        block.outline_thickness = int(data.get('outline_thickness', 4))
        block.has_glow = bool(data.get('has_glow', False))
        block.glow_color = QColor(data.get('glow_color', "#FFFFFF"))
        block.glow_thickness = int(data.get('glow_thickness', 10))
        block.translations = data.get('translations', []) if isinstance(data.get('translations', []), list) else []
        block.mask_rects = data.get('mask_rects', [])
        raw_polygons = data.get('mask_polygons', [])
        normalized_polygons = []
        if isinstance(raw_polygons, list):
            for poly in raw_polygons:
                if not isinstance(poly, list):
                    continue
                normalized_poly = []
                for point in poly:
                    if isinstance(point, (list, tuple)) and len(point) == 2:
                        normalized_poly.append([float(point[0]), float(point[1])])
                if len(normalized_poly) >= 3:
                    normalized_polygons.append(normalized_poly)
        block.mask_polygons = normalized_polygons
        block.mask_fill_color = normalize_mask_fill_color(data.get('mask_fill_color', "#FFFFFF"))
        block.mask_id = str(data.get('mask_id', "") or "")
        block.textbox_id = str(data.get('textbox_id', "") or "")
        block.text_render_mode = int(data.get('text_render_mode', 0))
        raw_html = data.get('html_text', {})
        if isinstance(raw_html, dict):
            block.html_text = {int(k): str(v) for k, v in raw_html.items() if v}
        else:
            block.html_text = {}
        return block
