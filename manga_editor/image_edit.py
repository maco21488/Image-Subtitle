"""Page image editing: rotate/flip (with their text boxes) and manga cleaning by inpainting.

The inpainting follows NeTRuNNeRGLiTCH/manga-cleaner: the mask is split into connected blobs, each blob
is cleaned in a square ROI (no down-scaling of the page), the ROI is reflection-padded up to a multiple
of 8 and fed to a LaMa ONNX model with an `image` and a `mask` input.
"""

from .i18n import tr
import os
import urllib.error
import urllib.request

import cv2
import numpy as np
from PyQt6.QtCore import QRectF

ROT_CW, ROT_CCW, FLIP_H, FLIP_V = "rot_cw", "rot_ccw", "flip_h", "flip_v"
OPS = (ROT_CW, ROT_CCW, FLIP_H, FLIP_V)

LAMA_REPO = "manga-cleaner-dev/manga-cleaner-models"
LAMA_FILENAME = "lama.onnx"
LAMA_URL = f"https://huggingface.co/{LAMA_REPO}/resolve/main/{LAMA_FILENAME}?download=true"


def apply_op(image, op):
    if op == ROT_CW:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if op == ROT_CCW:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if op == FLIP_H:
        return cv2.flip(image, 1)
    if op == FLIP_V:
        return cv2.flip(image, 0)
    raise ValueError(f"Unknown image operation: {op}")


def map_point(x, y, op, width, height):
    """Where pixel (x, y) of a width x height image lands after `op`."""
    if op == ROT_CW:
        return height - y, x
    if op == ROT_CCW:
        return y, width - x
    if op == FLIP_H:
        return width - x, y
    if op == FLIP_V:
        return x, height - y
    raise ValueError(f"Unknown image operation: {op}")


def _map_rect(rect, op, width, height):
    """Axis-aligned bounds of an (x, y, w, h) rectangle after `op`."""
    x, y, w, h = rect
    corners = [map_point(px, py, op, width, height) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]


def _normalize_angle(angle):
    return (float(angle) + 180.0) % 360.0 - 180.0


# new corner order after a flip: perspective corners are TL, TR, BR, BL
_FLIP_CORNER_ORDER = {FLIP_H: (1, 0, 3, 2), FLIP_V: (3, 2, 1, 0)}


def transform_blocks(blocks, op, width, height):
    """Move text boxes and their masks with the page. A rotated page keeps its boxes upright over the same area."""
    for block in blocks:
        x, y, w, h = _map_rect((block.rect.x(), block.rect.y(), block.rect.width(), block.rect.height()), op, width, height)
        block.rect = QRectF(x, y, w, h)
        block.mask_rects = [_map_rect(rect, op, width, height) for rect in (block.mask_rects or []) if len(rect) == 4]
        block.mask_polygons = [
            [list(map_point(float(px), float(py), op, width, height)) for px, py in polygon]
            for polygon in (block.mask_polygons or [])
        ]
        if op in (FLIP_H, FLIP_V):
            block.angle = _normalize_angle(-float(getattr(block, "angle", 0.0)))
            corners = getattr(block, "perspective_corners", None)
            if isinstance(corners, list) and len(corners) == 4:
                if op == FLIP_H:
                    mirrored = [[1.0 - float(c[0]), float(c[1])] for c in corners]
                else:
                    mirrored = [[float(c[0]), 1.0 - float(c[1])] for c in corners]
                block.perspective_corners = [mirrored[i] for i in _FLIP_CORNER_ORDER[op]]


class LamaInpainter:
    """Lazy LaMa ONNX session (CUDA when available, CPU otherwise)."""

    def __init__(self, model_path):
        self.model_path = model_path
        self._session = None

    def available(self):
        try:
            return os.path.isfile(self.model_path) and os.path.getsize(self.model_path) > 0
        except OSError:
            return False

    def _ensure_session(self):
        if self._session is not None:
            return self._session
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        providers = ort.get_available_providers()
        if "CUDAExecutionProvider" in providers:
            try:
                self._session = ort.InferenceSession(
                    self.model_path, sess_options=options, providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
                )
                return self._session
            except Exception:
                self._session = None
        self._session = ort.InferenceSession(self.model_path, sess_options=options, providers=["CPUExecutionProvider"])
        return self._session

    def run_tile(self, tile_bgr, tile_mask):
        """Inpaint one tile; tile_mask is 0/255. Returns a BGR uint8 tile of the same size."""
        session = self._ensure_session()
        height, width = tile_bgr.shape[:2]
        pad_h, pad_w = (-height) % 8, (-width) % 8
        rgb = cv2.cvtColor(tile_bgr, cv2.COLOR_BGR2RGB)
        rgb = cv2.copyMakeBorder(rgb, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
        mask = cv2.copyMakeBorder(tile_mask, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
        image_input = np.transpose(rgb.astype(np.float32) / 255.0, (2, 0, 1))[np.newaxis]
        mask_input = (mask > 127).astype(np.float32)[np.newaxis, np.newaxis]
        output = session.run(None, {"image": image_input, "mask": mask_input})[0][0]
        result = np.clip(np.transpose(output, (1, 2, 0)) * 255.0, 0, 255).astype(np.uint8)[:height, :width]
        return cv2.cvtColor(result, cv2.COLOR_RGB2BGR)


def download_lama(destination, progress=None):
    """Stream the LaMa model into `destination` (atomically), reporting (downloaded, total) bytes."""
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    temporary = destination + ".download"
    request = urllib.request.Request(LAMA_URL, headers={"User-Agent": "MangaEditor", "Accept-Encoding": "identity"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            if response.headers.get_content_type() == "text/html":
                raise IOError(tr("Hugging Face trả về trang web thay vì file model."))
            total = int(response.headers.get("Content-Length") or response.headers.get("X-Linked-Size") or 0)
            done = 0
            with open(temporary, "wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        if done == 0 or (total and done != total):
            raise IOError(tr("Tải model không đầy đủ ({0}/{1} byte).").format(done, total))
        os.replace(temporary, destination)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise IOError(str(exc)) from exc
    finally:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
    return destination


CLEAN_GROW = 2  # px added around the erased strokes so their soft edges go too


def prepare_mask(mask, grow=CLEAN_GROW):
    """0/255 mask, slightly grown so the soft edges of the original strokes are covered too."""
    binary = (np.asarray(mask) > 127).astype(np.uint8) * 255
    if grow > 0 and binary.any():
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * grow + 1, 2 * grow + 1))
        binary = cv2.dilate(binary, kernel)
    return binary


def build_clean_layer(existing, result, mask, grow=CLEAN_GROW):
    """BGRA layer = `existing` with the inpainted pixels of `mask` (grown like `inpaint` does) made opaque."""
    region = prepare_mask(mask, grow) > 0
    height, width = result.shape[:2]
    if existing is None or existing.shape[:2] != (height, width):
        layer = np.zeros((height, width, 4), np.uint8)
    else:
        layer = existing.copy()
    layer[region, :3] = result[region]
    layer[region, 3] = 255
    return layer


def inpaint(image, mask, lama=None, tile=768, grow=CLEAN_GROW, progress=None):
    """Remove the masked pixels. Uses LaMa when `lama` is available, OpenCV (Telea) otherwise."""
    mask = prepare_mask(mask, grow)
    if not mask.any():
        return image.copy()
    if lama is None or not lama.available():
        return cv2.inpaint(image, mask, 3, cv2.INPAINT_TELEA)

    result = image.copy()
    height, width = image.shape[:2]
    remaining = mask.copy()
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    blobs = sorted((stats[i] for i in range(1, len(stats)) if stats[i][4] > 5), key=lambda s: -s[4])
    for index, (bx, by, bw, bh, _) in enumerate(blobs):
        if not remaining[by:by + bh, bx:bx + bw].any():
            continue
        size_w = min(width, max(tile, bw + 64))
        size_h = min(height, max(tile, bh + 64))
        x1 = int(np.clip(bx + bw // 2 - size_w // 2, 0, width - size_w))
        y1 = int(np.clip(by + bh // 2 - size_h // 2, 0, height - size_h))
        x2, y2 = x1 + size_w, y1 + size_h
        tile_mask = remaining[y1:y2, x1:x2].copy()
        try:
            patch = lama.run_tile(result[y1:y2, x1:x2], tile_mask)
        except Exception:
            patch = cv2.inpaint(result[y1:y2, x1:x2], tile_mask, 3, cv2.INPAINT_TELEA)
        region = result[y1:y2, x1:x2]
        region[tile_mask > 0] = patch[tile_mask > 0]
        remaining[y1:y2, x1:x2] = 0
        if progress:
            progress(int(100 * (index + 1) / len(blobs)))
    return result
