"""Group detected text lines (rows or columns) into paragraphs, and find which lines lie inside bubbles."""
import math

import cv2
import numpy as np

# Distances are in units of the font size, which is the thickness of a line.
MAX_ANGLE_DIFF = 20.0
MAX_SIZE_RATIO = 1.3
MAX_CROSS_GAP = 1.0  # empty space between neighbouring rows or columns
MAX_ALONG_GAP = 1.5  # two pieces of one row or column
MIN_OVERLAP = 0.5  # share of the shorter line that the neighbour must face
GAP_JUMP = 2.0  # a gap this many times the usual one starts a new paragraph
MIN_JUMP_GAP = 0.6
BRIDGE_MIN_GAP = 0.5
BRIDGE_AREA_RATIO = 1.35  # hull of the union versus the sum of the hulls of the two parts
BUBBLE_MIN_COVER = 0.7
_COS_ANGLE = math.cos(math.radians(MAX_ANGLE_DIFF))


class Group:
    def __init__(self, indices, vertical, font_size):
        self.indices = indices  # line indices in reading order
        self.vertical = vertical
        self.font_size = font_size


class _Line:
    def __init__(self, polygon):
        points = np.asarray(polygon, np.float32).reshape(-1, 2)
        box = cv2.boxPoints(cv2.minAreaRect(points)).astype(np.float64)
        first, second = box[1] - box[0], box[2] - box[1]
        first_len, second_len = float(np.linalg.norm(first)), float(np.linalg.norm(second))
        along, length, thick = (first, first_len, second_len) if first_len >= second_len else (second, second_len, first_len)
        direction = along / max(length, 1e-6)
        if direction[0] < -1e-9 or (abs(direction[0]) <= 1e-9 and direction[1] < 0):
            direction = -direction
        self.quad = box
        self.center = box.mean(axis=0)
        self.u = direction
        self.length = max(length, 1.0)
        self.thick = max(thick, 1.0)
        self.vertical = abs(direction[1]) > abs(direction[0])


def _adjacent(first, second):
    if abs(float(first.u @ second.u)) < _COS_ANGLE:
        return False
    thin, thick = sorted((first.thick, second.thick))
    if thick / thin > MAX_SIZE_RATIO:
        return False
    font = (first.thick + second.thick) / 2.0
    axis = first.u + (second.u if first.u @ second.u >= 0 else -second.u)
    axis = axis / max(float(np.linalg.norm(axis)), 1e-6)
    normal = np.array([-axis[1], axis[0]])
    offset = second.center - first.center
    along, across = abs(float(offset @ axis)), abs(float(offset @ normal))
    if across < 0.5 * font:  # two pieces of the same row or column
        return along - (first.length + second.length) / 2.0 <= MAX_ALONG_GAP * font
    if across - font > MAX_CROSS_GAP * font:
        return False
    low = max(float(first.center @ axis) - first.length / 2.0, float(second.center @ axis) - second.length / 2.0)
    high = min(float(first.center @ axis) + first.length / 2.0, float(second.center @ axis) + second.length / 2.0)
    return max(0.0, high - low) / min(first.length, second.length) >= MIN_OVERLAP


def _hull_area(lines, indices):
    points = np.concatenate([lines[i].quad for i in indices]).astype(np.float32)
    return float(cv2.contourArea(cv2.convexHull(points)))


def _cluster_1d(values, tolerance):
    """Indices of `values` grouped into runs whose consecutive members are within `tolerance`."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    runs = []
    for index in order:
        if runs and values[index] - values[runs[-1][-1]] <= tolerance:
            runs[-1].append(index)
        else:
            runs.append([index])
    return runs


def _layers(lines, indices):
    """Rows (or columns) of a cluster, ordered across the reading axis: [(members, low, high)]."""
    axis = np.zeros(2)
    for i in indices:
        axis += lines[i].u if lines[indices[0]].u @ lines[i].u >= 0 else -lines[i].u
    axis /= max(float(np.linalg.norm(axis)), 1e-6)
    normal = np.array([-axis[1], axis[0]])
    thick = float(np.median([lines[i].thick for i in indices]))
    positions = [float(lines[i].center @ normal) for i in indices]
    layers = []
    for run in _cluster_1d(positions, 0.5 * thick):
        members = [indices[k] for k in run]
        low = min(float(lines[i].center @ normal) - lines[i].thick / 2.0 for i in members)
        high = max(float(lines[i].center @ normal) + lines[i].thick / 2.0 for i in members)
        layers.append((members, low, high))
    return layers


def _split(lines, indices):
    """Cut a cluster where its rows or columns are not evenly spaced or the union is mostly empty."""
    layers = _layers(lines, indices)
    if len(layers) < 2:
        return [indices]
    font = float(np.median([lines[i].thick for i in indices]))
    gaps = [max(0.0, layers[k + 1][1] - layers[k][2]) for k in range(len(layers) - 1)]
    widest = int(np.argmax(gaps))
    cut = None
    if len(gaps) >= 2:
        usual = float(np.median(gaps[:widest] + gaps[widest + 1:]))
        if gaps[widest] > max(GAP_JUMP * usual, MIN_JUMP_GAP * font):
            cut = widest
    if cut is None and gaps[widest] >= BRIDGE_MIN_GAP * font:
        before = [i for layer in layers[:widest + 1] for i in layer[0]]
        after = [i for layer in layers[widest + 1:] for i in layer[0]]
        if _hull_area(lines, indices) > BRIDGE_AREA_RATIO * (_hull_area(lines, before) + _hull_area(lines, after)):
            cut = widest
    if cut is None:
        return [indices]
    before = [i for layer in layers[:cut + 1] for i in layer[0]]
    after = [i for layer in layers[cut + 1:] for i in layer[0]]
    return _split(lines, before) + _split(lines, after)


def _reading_order(lines, indices, vertical):
    """Columns right to left (top to bottom inside one), or rows top to bottom (left to right inside one)."""
    font = float(np.median([lines[i].thick for i in indices]))
    key_across = (lambda i: lines[i].center[0]) if vertical else (lambda i: lines[i].center[1])
    key_along = (lambda i: lines[i].center[1]) if vertical else (lambda i: lines[i].center[0])
    runs = _cluster_1d([key_across(i) for i in indices], 0.5 * font)
    runs.sort(key=lambda run: np.mean([key_across(indices[k]) for k in run]), reverse=vertical)
    return [i for run in runs for i in sorted((indices[k] for k in run), key=key_along)]


def group_lines(polygons):
    """Merge neighbouring rows or columns into paragraphs, returned in reading order of the page."""
    lines = [_Line(polygon) for polygon in polygons]
    parent = list(range(len(lines)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first in range(len(lines)):
        for second in range(first + 1, len(lines)):
            if _adjacent(lines[first], lines[second]):
                parent[find(second)] = find(first)

    clusters = {}
    for index in range(len(lines)):
        clusters.setdefault(find(index), []).append(index)

    groups = []
    for members in clusters.values():
        for part in _split(lines, members):
            vertical = sum(lines[i].length for i in part if lines[i].vertical) > sum(
                lines[i].length for i in part if not lines[i].vertical
            )
            groups.append(Group(
                _reading_order(lines, part, vertical), vertical, float(np.median([lines[i].thick for i in part])),
            ))
    centers = {id(group): np.mean([lines[i].center for i in group.indices], axis=0) for group in groups}
    if groups and all(group.vertical for group in groups):
        groups.sort(key=lambda group: (-centers[id(group)][0], centers[id(group)][1]))
    else:
        groups.sort(key=lambda group: (centers[id(group)][1], centers[id(group)][0]))
    return groups


def dilate_mask(mask, radius):
    """Disk dilation whose cost does not grow with the radius (cv2.dilate with a big ellipse takes minutes)."""
    if radius <= 0:
        return mask
    return np.where(cv2.distanceTransform(cv2.bitwise_not(mask), cv2.DIST_L2, 3) <= radius, 255, 0).astype(np.uint8)


def _erode_mask(mask, radius):
    if radius <= 0:
        return mask
    return np.where(cv2.distanceTransform(mask, cv2.DIST_L2, 3) > radius, 255, 0).astype(np.uint8)


def assign_to_bubbles(polygons, bubbles):
    """Index of the bubble holding each line (-1 when the line lies outside every bubble)."""
    result = [-1] * len(polygons)
    if not polygons or not bubbles:
        return result
    lines = [_Line(polygon) for polygon in polygons]
    grow = max(1, int(round(0.5 * float(np.median([line.thick for line in lines])))))
    shapes = []
    for polygon in bubbles:
        points = np.asarray(polygon, np.float32).reshape(-1, 2)
        low = np.floor(points.min(axis=0)).astype(int) - grow - 1
        high = np.ceil(points.max(axis=0)).astype(int) + grow + 1
        mask = np.zeros((high[1] - low[1] + 1, high[0] - low[0] + 1), np.uint8)
        cv2.fillPoly(mask, [np.round(points - low).astype(np.int32)], 255)
        mask = dilate_mask(mask, grow)
        shapes.append((low, high, mask, float(cv2.contourArea(points))))
    for index, line in enumerate(lines):
        quad_low, quad_high = np.floor(line.quad.min(axis=0)), np.ceil(line.quad.max(axis=0))
        area = max(float(cv2.contourArea(line.quad.astype(np.float32))), 1.0)
        best = None
        for number, (low, high, mask, bubble_area) in enumerate(shapes):
            if np.any(quad_high < low) or np.any(quad_low > high):
                continue
            local = np.zeros_like(mask)
            cv2.fillPoly(local, [np.round(line.quad - low).astype(np.int32)], 255)
            if np.count_nonzero(local & mask) / area >= BUBBLE_MIN_COVER and (best is None or bubble_area < best[0]):
                best = (bubble_area, number)
        if best is not None:
            result[index] = best[1]
    return result


def outline(polygons, bounds, close=0, grow=0):
    """Outline of the union of `polygons`, closing gaps of up to 2*close pixels and growing by `grow`.

    `bounds` is (width, height) of the image. The result is a list of [x, y] points.
    """
    points = np.concatenate([np.asarray(p, np.float32).reshape(-1, 2) for p in polygons])
    pad = close + grow + 2
    low = np.maximum(np.floor(points.min(axis=0)).astype(int) - pad, 0)
    high = np.minimum(np.ceil(points.max(axis=0)).astype(int) + pad, [bounds[0], bounds[1]])
    canvas = np.zeros((max(1, high[1] - low[1]), max(1, high[0] - low[0])), np.uint8)
    for polygon in polygons:
        cv2.fillPoly(canvas, [np.round(np.asarray(polygon, np.float32).reshape(-1, 2) - low).astype(np.int32)], 255)
    if close > 0:
        canvas = _erode_mask(dilate_mask(canvas, close), close)
    if grow > 0:
        canvas = dilate_mask(canvas, grow)
    contours, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        hull = cv2.convexHull(points)
    elif len(contours) == 1:
        hull = contours[0]
    else:
        hull = cv2.convexHull(np.concatenate(contours))
    epsilon = max(1.0, 0.01 * cv2.arcLength(hull, True))
    simple = cv2.approxPolyDP(hull, epsilon, True).reshape(-1, 2)
    if len(simple) < 3:
        simple = hull.reshape(-1, 2)
    shift = low if contours else np.zeros(2)
    return [[float(x + shift[0]), float(y + shift[1])] for x, y in simple]


def font_size(polygons):
    """Typical line thickness of the given polygons."""
    return float(np.median([_Line(polygon).thick for polygon in polygons])) if len(polygons) else 0.0
