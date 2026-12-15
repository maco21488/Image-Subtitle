"""Tell the three kinds of speech bubble apart from the shape of a text box's mask, and style them by kind.

Narrate: an upright rectangle. Conversation: round, oval or irregular with a smooth outline.
Scream: a broken, star-like outline made of spikes. Boxes without a mask or with a tilted rectangle stay unclassified.
"""
from .i18n import tr
import math

import cv2
import numpy as np

from . import style_presets

NARRATE, CONVERSATION, SCREAM = "narrate", "conversation", "scream"
BUBBLE_TYPES = (NARRATE, CONVERSATION, SCREAM)
BUBBLE_LABELS = {NARRATE: "Narrate", CONVERSATION: "Conversation", SCREAM: "Scream"}
BUBBLE_HINTS = {
    NARRATE: tr("mask hình chữ nhật không nghiêng"),
    CONVERSATION: tr("mask tròn, elip hoặc bất quy tắc có biên dạng cong mềm"),
    SCREAM: tr("mask có biên dạng gãy khúc như ngôi sao, không cong"),
}

MIN_AREA = 40.0  # below this a mask is noise
RECT_FILL = 0.93  # share of its minimum bounding rectangle a mask must fill to count as a rectangle
MAX_TILT = 6.0  # degrees a rectangle may be turned and still be upright
SIMPLIFY = 0.02  # outline simplification, as a share of the perimeter
TIP_TURN = 50.0  # a convex corner turning at least this much is a spike tip
NOTCH_TURN = 35.0  # a concave corner turning at least this much is a notch between spikes
MIN_SPIKES = 3  # tips and notches a scream outline needs
SPARSE_SOLIDITY = 0.8  # a mask this hollow with four or more tips is a scream too


def _polygon_area(points):
    return abs(cv2.contourArea(np.asarray(points, np.float32).reshape(-1, 1, 2)))


def mask_outline(block):
    """Points of the block's mask outline (its largest polygon, else the box around its rectangles), or None."""
    polygons = [poly for poly in (block.mask_polygons or []) if len(poly) >= 3]
    if polygons:
        largest = max(polygons, key=_polygon_area)
        return np.asarray(largest, np.float32).reshape(-1, 2)
    rects = [rect for rect in (block.mask_rects or []) if len(rect) == 4]
    if rects:
        left = min(float(r[0]) for r in rects)
        top = min(float(r[1]) for r in rects)
        right = max(float(r[0]) + float(r[2]) for r in rects)
        bottom = max(float(r[1]) + float(r[3]) for r in rects)
        return np.array([[left, top], [right, top], [right, bottom], [left, bottom]], np.float32)
    return None


def _tilt(angle):
    angle = angle % 90.0
    return min(angle, 90.0 - angle)


def _corner_turns(points):
    """Signed turn at every corner of a closed outline, in degrees, positive in the outline's own direction."""
    count = len(points)
    turns = []
    for index in range(count):
        before = points[index] - points[index - 1]
        after = points[(index + 1) % count] - points[index]
        turns.append(math.degrees(math.atan2(before[0] * after[1] - before[1] * after[0], float(np.dot(before, after)))))
    direction = 1.0 if sum(turns) >= 0 else -1.0
    return [turn * direction for turn in turns]


def classify_outline(points):
    """The bubble type of an outline, or None for noise and tilted rectangles."""
    contour = np.asarray(points, np.float32).reshape(-1, 1, 2)
    area = abs(cv2.contourArea(contour))
    perimeter = cv2.arcLength(contour, True)
    if area < MIN_AREA or perimeter <= 0:
        return None

    (_cx, _cy), (width, height), angle = cv2.minAreaRect(contour)
    if width * height > 0 and area / (width * height) >= RECT_FILL:
        return NARRATE if _tilt(angle) <= MAX_TILT else None

    simple = cv2.approxPolyDP(contour, SIMPLIFY * perimeter, True).reshape(-1, 2)
    if len(simple) < 3:
        return CONVERSATION
    turns = _corner_turns(simple)
    tips = sum(1 for turn in turns if turn >= TIP_TURN)
    notches = sum(1 for turn in turns if turn <= -NOTCH_TURN)
    hull_area = cv2.contourArea(cv2.convexHull(contour))
    solidity = area / hull_area if hull_area > 0 else 1.0
    if (tips >= MIN_SPIKES and notches >= MIN_SPIKES) or (solidity < SPARSE_SOLIDITY and tips >= MIN_SPIKES + 1):
        return SCREAM
    return CONVERSATION


def classify_block(block):
    outline = mask_outline(block)
    return None if outline is None else classify_outline(outline)


def classify_blocks(blocks):
    """{bubble type: [blocks]} for every type, plus None for the blocks that could not be classified."""
    groups = {kind: [] for kind in BUBBLE_TYPES}
    groups[None] = []
    for block in blocks:
        groups[classify_block(block)].append(block)
    return groups


def apply_auto_style(blocks, mapping, styles, lang_index):
    """Give every classified block the style `mapping` names for its type; returns {type: how many were styled}."""
    done = {kind: 0 for kind in BUBBLE_TYPES}
    groups = classify_blocks(blocks)
    for kind in BUBBLE_TYPES:
        preset = styles.get(mapping.get(kind) or "")
        if preset is None:
            continue
        for block in groups[kind]:
            style_presets.apply_style_to_block(block, preset, lang_index)
            if hasattr(block, "html_text"):
                block.html_text.pop(lang_index, None)  # the style replaces any rich formatting, as the ribbon does
            done[kind] += 1
    return done
