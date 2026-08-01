import os
import cv2
import numpy as np
from PyQt6.QtCore import QRectF


def load_cv_image(image_path):
    if not os.path.exists(image_path):
        raise FileNotFoundError(image_path)
    array = np.fromfile(image_path, np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Không thể đọc ảnh: {image_path}")
    return image


def rect_from_bbox(bbox):
    x1, y1 = bbox[0]
    x2, y2 = bbox[2]
    return QRectF(x1, y1, x2 - x1, y2 - y1)
