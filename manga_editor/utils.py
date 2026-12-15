from .i18n import tr
import os
import cv2
import numpy as np
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QImage

from .image_io import composite_clean_layer, get_clean_layer, get_edited_page


def qimage_to_bgr(image):
    """Copy of a QImage as an OpenCV BGR array (alpha is dropped)."""
    rgb = image.convertToFormat(QImage.Format.Format_RGB888)
    width, height = rgb.width(), rgb.height()
    data = np.frombuffer(rgb.constBits().asstring(rgb.sizeInBytes()), np.uint8)
    rows = data.reshape(height, rgb.bytesPerLine())[:, : width * 3]
    return cv2.cvtColor(rows.reshape(height, width, 3), cv2.COLOR_RGB2BGR)


def bgr_to_qimage(array):
    """Detached QImage from an OpenCV BGR array."""
    rgb = np.ascontiguousarray(cv2.cvtColor(array, cv2.COLOR_BGR2RGB))
    height, width = rgb.shape[:2]
    return QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888).copy()


def qimage_to_bgra(image):
    """Copy of a QImage as an OpenCV BGRA array."""
    argb = image.convertToFormat(QImage.Format.Format_ARGB32)
    width, height = argb.width(), argb.height()
    data = np.frombuffer(argb.constBits().asstring(argb.sizeInBytes()), np.uint8)
    return data.reshape(height, argb.bytesPerLine())[:, : width * 4].reshape(height, width, 4).copy()


def bgra_to_qimage(array):
    """Detached ARGB QImage from an OpenCV BGRA array."""
    array = np.ascontiguousarray(array)
    height, width = array.shape[:2]
    return QImage(array.data, width, height, 4 * width, QImage.Format.Format_ARGB32).copy()


def load_cv_image(image_path, with_clean_layer=True):
    edited = get_edited_page(image_path)
    if edited is not None:
        image = qimage_to_bgr(edited)
    else:
        if not os.path.exists(image_path):
            raise FileNotFoundError(image_path)
        array = np.fromfile(image_path, np.uint8)
        image = cv2.imdecode(array, cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(tr("Không thể đọc ảnh: {0}").format(image_path))
    layer = get_clean_layer(image_path) if with_clean_layer else None
    if layer is not None:
        image = qimage_to_bgr(composite_clean_layer(bgr_to_qimage(image), layer))
    return image


def rect_from_bbox(bbox):
    x1, y1 = bbox[0]
    x2, y2 = bbox[2]
    return QRectF(x1, y1, x2 - x1, y2 - y1)
