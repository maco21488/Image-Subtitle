"""Image loading that honours the EXIF rotation, without pulling in OpenCV (the Reader build excludes it)."""
from PyQt6.QtCore import QRectF, QSize
from PyQt6.QtGui import QImage, QImageReader, QPainter, QPixmap

# Pages edited in the app (rotated, flipped, cleaned) live here until saved; every loader below honours them.
_EDITED_PAGES = {}
# Inpainted areas per page (ARGB, opaque only where text was removed); the file on disk stays untouched.
_CLEAN_LAYERS = {}


def set_edited_page(image_path, image):
    _EDITED_PAGES[str(image_path)] = image


def get_edited_page(image_path):
    return _EDITED_PAGES.get(str(image_path))


def clear_edited_page(image_path):
    _EDITED_PAGES.pop(str(image_path), None)


def edited_pages():
    return dict(_EDITED_PAGES)


def set_clean_layer(image_path, layer):
    if layer is None or layer.isNull():
        _CLEAN_LAYERS.pop(str(image_path), None)
    else:
        _CLEAN_LAYERS[str(image_path)] = layer


def get_clean_layer(image_path):
    return _CLEAN_LAYERS.get(str(image_path))


def clear_clean_layer(image_path):
    _CLEAN_LAYERS.pop(str(image_path), None)


def clear_all_clean_layers():
    _CLEAN_LAYERS.clear()


def clean_layers():
    return dict(_CLEAN_LAYERS)


def composite_clean_layer(image, layer):
    """`image` with the opaque part of `layer` painted over it (the layer is stretched when sizes differ)."""
    result = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(0, 0, result.width(), result.height()), layer)
    painter.end()
    return result if image.hasAlphaChannel() else result.convertToFormat(QImage.Format.Format_RGB32)


def load_pixmap(image_path):
    """Pixmap upright as other viewers and OpenCV show it (QPixmap(path) ignores the EXIF rotation)."""
    image = get_edited_page(image_path)
    if image is None:
        reader = QImageReader(str(image_path))
        reader.setAutoTransform(True)
        image = reader.read()
    layer = get_clean_layer(image_path)
    if layer is not None and not image.isNull():
        image = composite_clean_layer(image, layer)
    return QPixmap.fromImage(image)


def swaps_axes(reader):
    """True when the reader's EXIF transform turns the image by 90 degrees, so width and height trade places."""
    return bool(reader.autoTransform() and int(reader.transformation().value) & 4)


def oriented_image_size(image_path):
    """Size of the image after the EXIF rotation, read from the header only; invalid when unreadable."""
    edited = get_edited_page(image_path)
    if edited is not None:
        return edited.size()
    reader = QImageReader(str(image_path))
    reader.setAutoTransform(True)
    size = reader.size()
    return QSize(size.height(), size.width()) if size.isValid() and swaps_axes(reader) else size
