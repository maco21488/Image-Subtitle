"""Geometry helpers for fitting text boxes inside irregular mask shapes."""

import math

import cv2
import numpy as np
from PyQt6.QtCore import QRectF

from .models import blocks_sharing_mask


def _largest_rectangle(binary_mask, anchor=None):
    """Return (left, top, width, height) of the largest all-filled axis-aligned rectangle.

    With ``anchor`` (column, row) only rectangles containing that pixel are considered.
    """
    height, width = binary_mask.shape
    histogram = np.zeros(width, dtype=np.int32)
    best_area = 0
    best_rect = None

    for row_index in range(height):
        histogram = np.where(binary_mask[row_index] > 0, histogram + 1, 0)
        stack = []
        for column in range(width + 1):
            current_height = int(histogram[column]) if column < width else 0
            while stack and int(histogram[stack[-1]]) > current_height:
                bar_index = stack.pop()
                bar_height = int(histogram[bar_index])
                left = stack[-1] + 1 if stack else 0
                rect_width = column - left
                area = bar_height * rect_width
                top = row_index - bar_height + 1
                if anchor is not None and not (
                    left <= anchor[0] < left + rect_width and top <= anchor[1] <= row_index
                ):
                    continue
                if area > best_area:
                    best_area = area
                    best_rect = (left, top, rect_width, bar_height)
            stack.append(column)

    return best_rect


def _nearest_filled_pixel(binary_mask, column, row):
    """The mask pixel closest to (column, row), or None when the mask is empty."""
    height, width = binary_mask.shape
    column, row = min(width - 1, max(0, column)), min(height - 1, max(0, row))
    if binary_mask[row, column] > 0:
        return column, row
    filled = np.argwhere(binary_mask > 0)
    if len(filled) == 0:
        return None
    nearest = filled[np.argmin((filled[:, 0] - row) ** 2 + (filled[:, 1] - column) ** 2)]
    return int(nearest[1]), int(nearest[0])


def _mask_contains_point(block, point):
    polygons = [
        poly for poly in (getattr(block, "mask_polygons", []) or [])
        if isinstance(poly, (list, tuple)) and len(poly) >= 3
    ]
    if polygons:
        return any(
            cv2.pointPolygonTest(np.asarray(poly, dtype=np.float32), (float(point.x()), float(point.y())), False) >= 0
            for poly in polygons
        )
    return any(
        len(rect) == 4 and QRectF(*[float(value) for value in rect]).contains(point)
        for rect in (getattr(block, "mask_rects", []) or [])
    )


def mask_neighbors(block, blocks):
    """Other text boxes that compete with ``block`` for the same mask area.

    That is every box sharing the mask plus any box whose centre lies inside this block's
    mask (or whose mask holds this block's centre), so overlapping masks of one bubble are split too.
    """
    neighbors = list(blocks_sharing_mask(block, blocks))
    for other in blocks:
        if other is block or any(other is known for known in neighbors):
            continue
        if _mask_contains_point(block, other.rect.center()) or _mask_contains_point(other, block.rect.center()):
            neighbors.append(other)
    return neighbors


def _rect_distance(rect, xs, ys):
    """Per-pixel distance to an axis-aligned rect (0 inside it)."""
    left, top, right, bottom = rect
    dx = np.maximum(np.maximum(left - xs, xs - right), 0.0)
    dy = np.maximum(np.maximum(top - ys, ys - bottom), 0.0)
    return np.hypot(dx, dy)


def _own_partition(mask, own_rect, sibling_rects, origin_x, origin_y, scale):
    """Keep only mask pixels that are closer to ``own_rect`` than to any sibling text box."""
    height, width = mask.shape
    xs = origin_x + (np.arange(width, dtype=np.float32) + 0.5) / scale
    ys = origin_y + (np.arange(height, dtype=np.float32) + 0.5) / scale
    grid_x, grid_y = np.meshgrid(xs, ys)

    def key(rect):
        center_x, center_y = (rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0
        # Centre distance breaks ties where text boxes touch or overlap.
        return _rect_distance(rect, grid_x, grid_y) + 1e-3 * np.hypot(grid_x - center_x, grid_y - center_y)

    own_key = key(own_rect)
    owned = np.ones_like(mask, dtype=bool)
    for sibling in sibling_rects:
        owned &= own_key <= key(sibling)
    return np.where(owned, mask, 0).astype(np.uint8)


def fit_rect_inside_mask(block, font_size=None, max_side=700, sibling_rects=(), anchor_to_block=True):
    """Find the largest axis-aligned textbox rectangle inside a block's mask.

    Polygon contours take precedence over mask_rects because mask_rects may only
    be a broad bounding box around an irregular polygon. ``sibling_rects`` are the
    other text boxes competing for this mask; the mask is split between them so each box
    only fits inside its own share. With ``anchor_to_block`` the result must contain the
    centre of the block's current rectangle, so fitting only stretches or shrinks the box
    around where it already is instead of jumping to another part of the mask.
    """
    polygons = [
        poly for poly in (getattr(block, "mask_polygons", []) or [])
        if isinstance(poly, (list, tuple)) and len(poly) >= 3
    ]
    rects = [] if polygons else [
        rect for rect in (getattr(block, "mask_rects", []) or [])
        if len(rect) == 4 and float(rect[2]) > 0 and float(rect[3]) > 0
    ]
    if not polygons and not rects:
        return None

    if polygons:
        xs = [float(point[0]) for poly in polygons for point in poly]
        ys = [float(point[1]) for poly in polygons for point in poly]
    else:
        xs = [float(value) for rect in rects for value in (rect[0], rect[0] + rect[2])]
        ys = [float(value) for rect in rects for value in (rect[1], rect[1] + rect[3])]

    origin_x = math.floor(min(xs))
    origin_y = math.floor(min(ys))
    right = math.ceil(max(xs))
    bottom = math.ceil(max(ys))
    source_width = right - origin_x
    source_height = bottom - origin_y
    if source_width < 2 or source_height < 2 or source_width > 30000 or source_height > 30000:
        return None

    scale = min(1.0, float(max_side) / max(source_width, source_height))
    mask_width = max(2, int(math.ceil(source_width * scale)))
    mask_height = max(2, int(math.ceil(source_height * scale)))
    mask = np.zeros((mask_height, mask_width), dtype=np.uint8)

    def map_points(points):
        return np.asarray(
            [[
                int(round((float(point[0]) - origin_x) * scale)),
                int(round((float(point[1]) - origin_y) * scale)),
            ] for point in points],
            dtype=np.int32,
        ).reshape((-1, 1, 2))

    if polygons:
        for polygon in polygons:
            cv2.fillPoly(mask, [map_points(polygon)], 255)
    else:
        for x, y, width, height in rects:
            x1 = max(0, min(mask_width - 1, int(math.floor((float(x) - origin_x) * scale))) )
            y1 = max(0, min(mask_height - 1, int(math.floor((float(y) - origin_y) * scale))) )
            x2 = max(x1 + 1, min(mask_width, int(math.ceil((float(x) + float(width) - origin_x) * scale))))
            y2 = max(y1 + 1, min(mask_height, int(math.ceil((float(y) + float(height) - origin_y) * scale))))
            mask[y1:y2, x1:x2] = 255

    if not np.any(mask):
        return None

    if sibling_rects:
        own = (
            float(block.rect.left()), float(block.rect.top()),
            float(block.rect.right()), float(block.rect.bottom()),
        )
        others = [
            (float(r.left()), float(r.top()), float(r.right()), float(r.bottom()))
            for r in sibling_rects
        ]
        share = _own_partition(mask, own, others, origin_x, origin_y, scale)
        if np.any(share):
            mask = share

    size = max(1, int(round(max(1, int(font_size or getattr(block, "font_size", 12))) * 0.2 * scale)))
    max_kernel = max(1, min(mask_width, mask_height) // 8)
    size = min(size, max_kernel)
    if size > 0:
        kernel_size = size * 2 + 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        inset_mask = cv2.erode(mask, kernel, iterations=1)
        if np.any(inset_mask):
            mask = inset_mask

    rectangle = None
    if anchor_to_block:
        center = block.rect.center()
        pixel = _nearest_filled_pixel(
            mask,
            int(math.floor((float(center.x()) - origin_x) * scale)),
            int(math.floor((float(center.y()) - origin_y) * scale)),
        )
        if pixel is not None:
            rectangle = _largest_rectangle(mask, anchor=pixel)
    if rectangle is None:
        rectangle = _largest_rectangle(mask)
    if rectangle is None:
        return None
    left, top, width, height = rectangle
    return QRectF(
        origin_x + left / scale,
        origin_y + top / scale,
        width / scale,
        height / scale,
    )
