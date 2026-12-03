"""
JSON Project Synchronization & Alignment Engine for Manga Editor.

Handles:
1. Loading single-page or combined project JSON files into standardized PageItem models.
2. Double page detection (width > height).
3. Splitting double pages into 2 single pages with coordinate adjustments.
4. Merging 2 single pages into 1 double page with coordinate adjustments.
5. Scaling Tool page coordinates to match Origin page dimensions.
6. Sorting speech bubbles in top-to-bottom, left-to-right reading order.
7. Overlap / distance matching (IoU + center distance) between Origin and Tool bubbles.
8. Text slot syncing (Gốc, Dịch 1, Dịch 2).
"""

import os
import json
import math
import copy
from PyQt6.QtCore import QRectF, QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from .mgt_format import MgtArchive, is_mgt_path
from .models import TextBlock

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


class PageItem:
    """Represents a single page in a JSON project.

    `sources` say where the page picture comes from, as [{"path", "x", "w"}]: the image is drawn `w` wide
    starting at `x` in the page's own coordinates, so split and merged pages keep showing the right part.
    """
    def __init__(self, filename="page.jpg", image_size=None, blocks=None, sources=None):
        self.filename = filename
        self.image_size = list(image_size) if image_size else [1000, 1400]
        self.blocks = [copy.deepcopy(b) for b in (blocks or [])]
        self.sources = [dict(source) for source in (sources or [])]

    @property
    def width(self):
        return float(self.image_size[0]) if self.image_size else 0.0

    @property
    def height(self):
        return float(self.image_size[1]) if self.image_size else 0.0

    @property
    def is_double_page(self):
        """A page is a double page if width > height."""
        return self.width > self.height and self.width > 0 and self.height > 0

    def to_dict(self):
        return {
            "filename": self.filename,
            "image_size": [int(self.width), int(self.height)],
            "blocks": [b.to_dict() for b in self.blocks],
        }


def load_json_as_pages(json_path):
    """
    Load any single-page or combined JSON project (or a .mgt) into a list of PageItem instances.
    """
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"Không tìm thấy file: {json_path}")

    if is_mgt_path(json_path):
        data = MgtArchive(json_path).project()
    else:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

    pages = []
    if isinstance(data, dict) and data.get("type") == "combined_project":
        for pdata in data.get("pages", []):
            filename = pdata.get("filename", "page.jpg")
            img_size = pdata.get("image_size", [1000, 1400])
            blocks = [TextBlock.from_dict(item) for item in pdata.get("blocks", [])]
            pages.append(PageItem(filename, img_size, blocks))
    elif isinstance(data, dict) and "blocks" in data:
        filename = os.path.splitext(os.path.basename(json_path))[0] + ".jpg"
        img_size = data.get("image_size", [1000, 1400])
        blocks = [TextBlock.from_dict(item) for item in data["blocks"]]
        pages.append(PageItem(filename, img_size, blocks))
    elif isinstance(data, list):
        filename = os.path.splitext(os.path.basename(json_path))[0] + ".jpg"
        blocks = [TextBlock.from_dict(item) for item in data]
        pages.append(PageItem(filename, [1000, 1400], blocks))

    return pages


def attach_image_sources(pages, folder, replace=False):
    """Point each page at the picture of that name in `folder` (extension may differ); returns how many matched."""
    if not folder or not os.path.isdir(folder):
        return 0
    by_name, by_stem = {}, {}
    for name in os.listdir(folder):
        stem, extension = os.path.splitext(name)
        if extension.lower() in IMAGE_EXTENSIONS:
            by_name[name.lower()] = os.path.join(folder, name)
            by_stem.setdefault(stem.lower(), os.path.join(folder, name))
    matched = 0
    for page in pages:
        if page.sources and not replace:
            continue
        name = os.path.basename(page.filename).lower()
        path = by_name.get(name) or by_stem.get(os.path.splitext(name)[0])
        if path:
            page.sources = [{"path": path, "x": 0.0, "w": page.width}]
            matched += 1
    return matched


def render_page_thumbnail(page, load_source, height=120):
    """Small picture of a page: its image (white when unknown) with every text box outlined."""
    page_w, page_h = max(1.0, page.width), max(1.0, page.height)
    scale = min(height / page_h, 2.0 * height / page_w)
    width, tall = max(1, int(round(page_w * scale))), max(1, int(round(page_h * scale)))
    pixmap = QPixmap(width, tall)
    pixmap.fill(QColor(255, 255, 255))
    painter = QPainter(pixmap)
    try:
        for source in page.sources:
            image = load_source(source["path"])
            if image is not None:
                painter.drawImage(QRectF(source["x"] * scale, 0, source["w"] * scale, tall), image)
        painter.setBrush(QColor(255, 0, 0, 45))
        painter.setPen(QPen(QColor(230, 30, 30), 1))
        for block in page.blocks:
            rect = block.rect
            painter.drawRect(QRectF(rect.x() * scale, rect.y() * scale, max(1.0, rect.width() * scale), max(1.0, rect.height() * scale)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(120, 120, 120), 1))
        painter.drawRect(0, 0, width - 1, tall - 1)
    finally:
        painter.end()
    return pixmap


def save_pages_as_combined_json(pages, out_json_path, out_txt_path=None):
    """
    Save a list of PageItem instances into a combined project JSON file.
    """
    data = {
        "type": "combined_project",
        "pages": [p.to_dict() for p in pages],
    }
    with open(out_json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    if out_txt_path:
        with open(out_txt_path, "w", encoding="utf-8") as f:
            for p in pages:
                f.write(f"=== {p.filename} ===\n")
                for b in p.blocks:
                    txt = (b.text or "").replace("\n", " ").strip()
                    if txt:
                        f.write(txt + "\n")
                f.write("\n")


def split_double_page(page: PageItem) -> tuple[PageItem, PageItem]:
    """
    Split a double page (width > height) into 2 single pages.
    Left half keeps coordinates intact.
    Right half has speech bubble coordinates shifted left by single_width.
    """
    w_double = page.width
    h_double = page.height
    w_single = max(1.0, w_double / 2.0)

    left_blocks = []
    right_blocks = []

    base_name, ext = os.path.splitext(page.filename)
    page1_name = f"{base_name}_a{ext}"
    page2_name = f"{base_name}_b{ext}"

    for block in page.blocks:
        b_copy = copy.deepcopy(block)
        cx = b_copy.rect.center().x()

        if cx < w_single:
            # Left half -> Page 1
            left_blocks.append(b_copy)
        else:
            # Right half -> Page 2: shift x coordinates left by w_single
            b_copy.rect.moveLeft(b_copy.rect.x() - w_single)

            # Shift mask_rects
            new_mask_rects = []
            for mr in b_copy.mask_rects:
                new_mask_rects.append([mr[0] - w_single, mr[1], mr[2], mr[3]])
            b_copy.mask_rects = new_mask_rects

            # Shift mask_polygons
            new_polygons = []
            for poly in getattr(b_copy, "mask_polygons", []) or []:
                npoly = []
                for pt in poly:
                    npoly.append([float(pt[0]) - w_single, float(pt[1])])
                new_polygons.append(npoly)
            b_copy.mask_polygons = new_polygons

            # Shift perspective_corners if present
            corners = getattr(b_copy, "perspective_corners", None)
            if corners:
                b_copy.perspective_corners = [[pt[0] - w_single, pt[1]] for pt in corners]

            right_blocks.append(b_copy)

    p1 = PageItem(page1_name, [w_single, h_double], left_blocks, page.sources)
    p2 = PageItem(
        page2_name, [w_single, h_double], right_blocks,
        [{**source, "x": source["x"] - w_single} for source in page.sources],
    )
    return p1, p2


def merge_single_pages(page_a: PageItem, page_b: PageItem) -> PageItem:
    """
    Merge 2 single pages into 1 double page.
    Page A (smaller index): speech bubble coordinates remain intact.
    Page B (larger index): speech bubble coordinates shifted right by page_a.width.
    """
    w_a, h_a = page_a.width, page_a.height
    w_b, h_b = page_b.width, page_b.height

    double_w = w_a + w_b
    double_h = max(h_a, h_b)

    base_name_a, ext = os.path.splitext(page_a.filename)
    merged_name = f"{base_name_a}_double{ext}"

    merged_blocks = []

    # Page A blocks keep coordinates as-is
    for b in page_a.blocks:
        merged_blocks.append(copy.deepcopy(b))

    # Page B blocks shifted right by w_a
    for b in page_b.blocks:
        b_copy = copy.deepcopy(b)
        b_copy.rect.moveLeft(b_copy.rect.x() + w_a)

        new_mask_rects = []
        for mr in b_copy.mask_rects:
            new_mask_rects.append([mr[0] + w_a, mr[1], mr[2], mr[3]])
        b_copy.mask_rects = new_mask_rects

        new_polygons = []
        for poly in getattr(b_copy, "mask_polygons", []) or []:
            npoly = []
            for pt in poly:
                npoly.append([float(pt[0]) + w_a, float(pt[1])])
            new_polygons.append(npoly)
        b_copy.mask_polygons = new_polygons

        corners = getattr(b_copy, "perspective_corners", None)
        if corners:
            b_copy.perspective_corners = [[pt[0] + w_a, pt[1]] for pt in corners]

        merged_blocks.append(b_copy)

    sources = list(page_a.sources) + [{**source, "x": source["x"] + w_a} for source in page_b.sources]
    return PageItem(merged_name, [double_w, double_h], merged_blocks, sources)


def scale_page_to_target_size(page: PageItem, target_width: float, target_height: float):
    """
    Scale a page's speech bubble coordinates and dimensions relative to target image size.
    Modifies page in place.
    """
    orig_w, orig_h = page.width, page.height
    if orig_w <= 0 or orig_h <= 0 or target_width <= 0 or target_height <= 0:
        return
    if abs(orig_w - target_width) < 1.0 and abs(orig_h - target_height) < 1.0:
        return

    sx = target_width / orig_w
    sy = target_height / orig_h
    font_scale = math.sqrt(sx * sy)

    for block in page.blocks:
        block.rect.setRect(
            block.rect.x() * sx,
            block.rect.y() * sy,
            block.rect.width() * sx,
            block.rect.height() * sy,
        )
        for slot in range(3):
            block.set_font_size(slot, max(1, int(round(block.get_font_size(slot) * font_scale))))

        new_mrects = []
        for mr in block.mask_rects:
            new_mrects.append([mr[0] * sx, mr[1] * sy, mr[2] * sx, mr[3] * sy])
        block.mask_rects = new_mrects

        new_polys = []
        for poly in getattr(block, "mask_polygons", []) or []:
            npoly = []
            for pt in poly:
                npoly.append([float(pt[0]) * sx, float(pt[1]) * sy])
            new_polys.append(npoly)
        block.mask_polygons = new_polys

        corners = getattr(block, "perspective_corners", None)
        if corners:
            block.perspective_corners = [[pt[0] * sx, pt[1] * sy] for pt in corners]

    page.image_size = [int(round(target_width)), int(round(target_height))]


def sort_blocks_reading_order(blocks):
    """
    Sort speech bubbles in top-to-bottom, left-to-right reading order.
    Bucket by 50px vertical rows, then sort by X ascending.
    Modifies list in place and returns it.
    """
    blocks.sort(key=lambda b: (int(b.rect.y() // 50), float(b.rect.x())))
    return blocks


def compute_iou(r1: QRectF, r2: QRectF) -> float:
    """Compute Intersection over Union (IoU) between two QRectF bounds."""
    inter = r1.intersected(r2)
    if inter.isEmpty():
        return 0.0
    inter_area = inter.width() * inter.height()
    union_area = (r1.width() * r1.height()) + (r2.width() * r2.height()) - inter_area
    if union_area <= 0:
        return 0.0
    return inter_area / union_area


def compute_center_distance(r1: QRectF, r2: QRectF) -> float:
    """Compute Euclidean distance between center points of two QRectF bounds."""
    c1 = r1.center()
    c2 = r2.center()
    return math.hypot(c1.x() - c2.x(), c1.y() - c2.y())


def match_page_bubbles(origin_blocks, tool_blocks, iou_threshold=0.1, max_center_dist=150.0):
    """
    Match tool speech bubbles to origin speech bubbles on the same page based on spatial overlap/distance.

    Returns list of tuples: (orig_block, tool_block, score)
    where orig_block or tool_block can be None if unmatched.
    """
    # Sort both lists in top-to-bottom, left-to-right order first
    sort_blocks_reading_order(origin_blocks)
    sort_blocks_reading_order(tool_blocks)

    candidates = []
    for o_idx, o_block in enumerate(origin_blocks):
        for t_idx, t_block in enumerate(tool_blocks):
            iou = compute_iou(o_block.rect, t_block.rect)
            dist = compute_center_distance(o_block.rect, t_block.rect)
            if iou >= iou_threshold or dist <= max_center_dist:
                score = (iou * 200.0) - dist
                candidates.append((score, o_idx, t_idx, iou, dist))

    candidates.sort(key=lambda x: x[0], reverse=True)

    matched_orig = set()
    matched_tool = set()
    matches = []

    for score, o_idx, t_idx, iou, dist in candidates:
        if o_idx not in matched_orig and t_idx not in matched_tool:
            matched_orig.add(o_idx)
            matched_tool.add(t_idx)
            matches.append((origin_blocks[o_idx], tool_blocks[t_idx], score))

    # Add unmatched origin blocks
    for o_idx, o_block in enumerate(origin_blocks):
        if o_idx not in matched_orig:
            matches.append((o_block, None, 0.0))

    # Add unmatched tool blocks
    for t_idx, t_block in enumerate(tool_blocks):
        if t_idx not in matched_tool:
            matches.append((None, t_block, 0.0))

    return matches


def get_slot_text(block, slot_idx: int) -> str:
    """Extract text from slot_idx: 0=Gốc, 1=Dịch 1, 2=Dịch 2."""
    if not block:
        return ""
    if slot_idx == 0:
        return block.text or ""
    elif slot_idx == 1:
        return block.translations[0] if len(block.translations) > 0 else ""
    elif slot_idx == 2:
        return block.translations[1] if len(block.translations) > 1 else ""
    return ""


def set_slot_text(block, slot_idx: int, text: str):
    """Set text into slot_idx: 0=Gốc, 1=Dịch 1, 2=Dịch 2."""
    if not block:
        return
    text = text or ""
    if slot_idx == 0:
        block.text = text
    else:
        idx = slot_idx - 1
        while len(block.translations) <= idx:
            block.translations.append("")
        block.translations[idx] = text


def sync_matched_bubbles(matches, source_slot: int, target_slot: int, add_unmatched=False):
    """
    Perform text copying from tool source slot to origin target slot according to matched pairs.

    Returns tuple: (updated_count, added_count)
    """
    updated_count = 0
    added_count = 0

    for orig_b, tool_b, score in matches:
        if orig_b is not None and tool_b is not None:
            src_text = get_slot_text(tool_b, source_slot)
            set_slot_text(orig_b, target_slot, src_text)
            updated_count += 1
        elif orig_b is None and tool_b is not None and add_unmatched:
            # Create new block from tool block and insert text into target_slot
            new_b = copy.deepcopy(tool_b)
            src_text = get_slot_text(tool_b, source_slot)
            set_slot_text(new_b, target_slot, src_text)
            # Find destination origin list to append (caller handles page appends)
            added_count += 1

    return updated_count, added_count
