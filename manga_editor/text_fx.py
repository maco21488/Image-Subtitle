"""Raster helpers for text outline/glow shared by the canvas renderer and the inline editor."""
import numpy as np
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF


def underline_bar(x, y, length, metrics, vertical=False, step=4.0):
    """Underline as a finely subdivided bar (a text path has none), so a warp bends it with the glyphs.

    Horizontal: (x, y) is the baseline start. Vertical: (x, y) is the top of the column's glyph edge.
    """
    thickness = max(1.0, float(metrics.lineWidth()))
    count = max(1, int(length / step))
    offsets = [length * i / count for i in range(count + 1)]
    if vertical:
        points = [QPointF(x, y + t) for t in offsets] + [QPointF(x + thickness, y + t) for t in reversed(offsets)]
    else:
        top = y + max(1.0, float(metrics.underlinePos()))
        points = [QPointF(x + t, top) for t in offsets] + [QPointF(x + t, top + thickness) for t in reversed(offsets)]
    bar = QPainterPath()
    bar.addPolygon(QPolygonF(points))
    bar.closeSubpath()
    return bar


def alpha_channel(image):
    ptr = image.constBits()
    ptr.setsize(image.sizeInBytes())
    rows = np.frombuffer(ptr, np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, : image.width() * 4].reshape(image.height(), image.width(), 4)[:, :, 3].copy()


def alpha_to_image(alpha, color):
    color = QColor(color)
    height, width = alpha.shape
    weight = alpha.astype(np.float32) / 255.0
    bgra = np.empty((height, width, 4), np.uint8)
    bgra[..., 0] = color.blue() * weight
    bgra[..., 1] = color.green() * weight
    bgra[..., 2] = color.red() * weight
    bgra[..., 3] = alpha
    return QImage(bgra.data, width, height, width * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


def _cv2():
    try:
        import cv2
    except ImportError:  # the Reader build ships without OpenCV
        return None
    return cv2


def _box_blur(values, radius, axis):
    if radius <= 0:
        return values
    widths = [(0, 0), (0, 0)]
    widths[axis] = (radius, radius)
    padded = np.pad(values, widths)
    total = np.cumsum(padded, axis=axis, dtype=np.float64)
    zero_shape = list(total.shape)
    zero_shape[axis] = 1
    total = np.concatenate([np.zeros(zero_shape), total], axis=axis)
    size = 2 * radius + 1
    length = values.shape[axis]
    upper = np.take(total, range(size, size + length), axis=axis)
    lower = np.take(total, range(0, length), axis=axis)
    return ((upper - lower) / size).astype(np.float32)


def blur(alpha, sigma):
    """Gaussian blur of an 8-bit alpha plane; three box passes stand in for it when OpenCV is missing."""
    cv2 = _cv2()
    if cv2 is not None:
        return cv2.GaussianBlur(alpha, (0, 0), sigmaX=sigma, sigmaY=sigma)
    passes = 3
    ideal = np.sqrt(12.0 * sigma * sigma / passes + 1.0)
    lower = int(np.floor(ideal))
    lower -= 1 - lower % 2  # box widths must be odd
    lower = max(1, lower)
    wide = (12.0 * sigma * sigma - passes * lower * lower - 4.0 * passes * lower - 3.0 * passes) / (-4.0 * lower - 4.0)
    narrow_passes = int(round(wide))
    result = alpha.astype(np.float32)
    for index in range(passes):
        size = lower if index < narrow_passes else lower + 2
        result = _box_blur(_box_blur(result, (size - 1) // 2, 0), (size - 1) // 2, 1)
    return np.clip(result + 0.5, 0, 255).astype(np.uint8)


def _max_window(values, half, axis):
    """Maximum over [i - half, i + half] along `axis`, in log(half) passes."""
    window = 2 * half + 1
    current, covered = values, 1
    while covered < window:
        step = min(covered, window - covered)
        shifted = np.zeros_like(current)
        source = [slice(None), slice(None)]
        target = [slice(None), slice(None)]
        source[axis], target[axis] = slice(step, None), slice(0, current.shape[axis] - step)
        shifted[tuple(target)] = current[tuple(source)]
        current = np.maximum(current, shifted)
        covered += step
    centred = np.zeros_like(current)
    source = [slice(None), slice(None)]
    target = [slice(None), slice(None)]
    source[axis], target[axis] = slice(0, current.shape[axis] - half), slice(half, None)
    centred[tuple(target)] = current[tuple(source)]
    return centred


def dilate(alpha, half):
    """Grow an alpha plane by a disc of radius `half`; a per-row max filter stands in for OpenCV when it is missing."""
    cv2 = _cv2()
    if cv2 is not None:
        return cv2.dilate(alpha, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * half + 1, 2 * half + 1)))
    height = alpha.shape[0]
    rows = {}
    result = np.zeros_like(alpha)
    for dy in range(-half, half + 1):
        reach = int(np.floor(np.sqrt(max(0.0, half * half - dy * dy))))
        if reach not in rows:
            rows[reach] = _max_window(alpha, reach, 1) if reach else alpha
        wide = rows[reach]
        if dy >= 0:
            result[: height - dy] = np.maximum(result[: height - dy], wide[dy:])
        else:
            result[-dy:] = np.maximum(result[-dy:], wide[: height + dy])
    return result


def glow_alpha(alpha, thickness):
    sigma = max(1.0, float(thickness) / 2.0)
    blurred = blur(alpha, sigma)
    return np.clip(blurred.astype(np.float32) * 1.8, 0, 255).astype(np.uint8)


def _hollow(alpha, text_opacity):
    """Weight that removes effects from under the letters when the letters are not fully opaque (1 = keep everything)."""
    if text_opacity >= 1.0:
        return None
    return (255 - alpha.astype(np.float32)) / 255.0


def glow_layer(text_img, glow_px, outline_px, glow_color, text_opacity=1.0):
    """Only the glow of `text_img` (it spreads from the outline when there is one), for output where the text stays vector."""
    shape = alpha_channel(text_img)
    source = shape
    if outline_px > 0:
        source = dilate(shape, max(1, int(round(outline_px / 2.0))))
    glow = glow_alpha(source, glow_px)
    keep = _hollow(shape, text_opacity)
    if keep is not None:
        glow = (glow.astype(np.float32) * keep).astype(np.uint8)
    return alpha_to_image(glow, glow_color)


def effect_layers(text_img, glow_px, outline_px, glow_color, outline_color, include_text=True, text_opacity=1.0):
    """Glow and outline (and optionally the text itself) built from the alpha of `text_img`.

    `text_img` holds the letters fully opaque; `text_opacity` fades only the letters, and below 1 the glow and
    outline stop under the letters so a see-through letter shows the picture, with its outline still around it.
    """
    alpha = alpha_channel(text_img)
    keep = _hollow(alpha, text_opacity)
    result = QImage(text_img.size(), QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    dilated = None
    if outline_px > 0:
        dilated = dilate(alpha, max(1, int(round(outline_px / 2.0))))
    if glow_px > 0:
        source = dilated if dilated is not None else alpha
        glow = glow_alpha(source, glow_px)
        if keep is not None:
            glow = (glow.astype(np.float32) * keep).astype(np.uint8)
        painter.drawImage(0, 0, alpha_to_image(glow, glow_color))
    if dilated is not None:
        ring = dilated if keep is None else (dilated.astype(np.float32) * keep).astype(np.uint8)
        painter.drawImage(0, 0, alpha_to_image(ring, outline_color))
    if include_text:
        painter.setOpacity(text_opacity)
        painter.drawImage(0, 0, text_img)
    painter.end()
    return result