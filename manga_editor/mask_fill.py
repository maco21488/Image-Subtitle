"""Paint bucket for masks: the closed area around a click, gaps in its outline of a few pixels allowed."""

import math

import cv2
import numpy as np

REFERENCE_SIZE = 1000.0  # the tolerances below are for a page whose longer side is this many pixels
GAP_PX = 3.0  # outline gaps up to this size are treated as closed
SHRINK_PX = 1.5  # the mask is pulled in from the outline by this much
NOTCH_PX = 4.0  # radius used to take in letters that touch the outline
COLOR_TOLERANCE = 40
MAX_AREA_FRACTION = 0.3  # a region bigger than this share of the page means the outline was open


def page_scale(shape):
    return max(shape[0], shape[1]) / REFERENCE_SIZE


def _disc(radius):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


def _dominant_color(pixels):
    """Most common colour of an (N, 3) pixel list, with similar shades counted together."""
    bins = pixels.astype(np.int32) // 16
    keys = bins[:, 0] * 256 + bins[:, 1] * 16 + bins[:, 2]
    winner = np.bincount(keys).argmax()
    return pixels[keys == winner].mean(axis=0)


def find_closed_region(bgr, seed, tolerance=COLOR_TOLERANCE):
    """Boolean mask of the closed area containing `seed` (x, y), or None when there is none.

    Pixels unlike the colour under the seed form the outline; gaps in it up to GAP_PX are closed, the
    letters inside are included, and the result is pulled in from the outline by SHRINK_PX. Pages of
    another size scale every tolerance by max(width, height) / 1000.
    """
    height, width = bgr.shape[:2]
    seed_x, seed_y = int(seed[0]), int(seed[1])
    if not (0 <= seed_x < width and 0 <= seed_y < height):
        return None
    scale = page_scale(bgr.shape)

    work = cv2.GaussianBlur(bgr, (3, 3), 0)
    radius = max(3, int(round(6 * scale)))  # wide enough that a letter stroke under the click does not decide the colour
    window = work[max(0, seed_y - radius):seed_y + radius + 1, max(0, seed_x - radius):seed_x + radius + 1]
    reference = _dominant_color(window.reshape(-1, work.shape[2]))
    difference = np.abs(work.astype(np.int16) - reference.astype(np.int16)).max(axis=2)
    outline = (difference > tolerance).astype(np.uint8)
    outline = cv2.morphologyEx(outline, cv2.MORPH_CLOSE, _disc(max(1, math.ceil(GAP_PX * scale / 2))))
    free = outline == 0

    if not free[seed_y, seed_x]:
        reach = max(3, int(round(6 * scale)))
        y0, y1 = max(0, seed_y - reach), min(height, seed_y + reach + 1)
        x0, x1 = max(0, seed_x - reach), min(width, seed_x + reach + 1)
        ys, xs = np.nonzero(free[y0:y1, x0:x1])
        if not len(xs):
            return None
        nearest = int(np.argmin((ys + y0 - seed_y) ** 2 + (xs + x0 - seed_x) ** 2))
        seed_y, seed_x = int(ys[nearest] + y0), int(xs[nearest] + x0)

    _, labels = cv2.connectedComponents(free.astype(np.uint8), connectivity=4)
    region = (labels == labels[seed_y, seed_x]).astype(np.uint8)
    if region.sum() > MAX_AREA_FRACTION * height * width:
        return None

    contours, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(region)
    cv2.drawContours(filled, contours, -1, 1, thickness=-1)
    filled = cv2.morphologyEx(filled, cv2.MORPH_CLOSE, _disc(max(1, int(round(NOTCH_PX * scale)))))
    shrunk = cv2.erode(filled, _disc(max(1, int(round(SHRINK_PX * scale)))))
    return (shrunk if shrunk.any() else filled).astype(bool)
