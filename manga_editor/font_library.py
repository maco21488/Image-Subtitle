"""Fonts the user brings themselves.

A user imports a font file once; it is copied into a per-user folder and loaded from there at every start.
Projects, archives and exports only ever store the font *name*, so the app never passes a font file on.
"""

import hashlib
import os

from PyQt6.QtCore import QByteArray
from PyQt6.QtGui import QFontDatabase

from .runtime_paths import runtime_layout

FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")


def user_fonts_dir():
    return runtime_layout()["fonts_dir"]


def load_user_fonts(folder=None):
    """Give Qt every font of the user folder (needs a QGuiApplication); returns the families that became available."""
    folder = folder or user_fonts_dir()
    families = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        if not name.lower().endswith(FONT_EXTENSIONS):
            continue
        font_id = QFontDatabase.addApplicationFont(os.path.join(folder, name))
        if font_id != -1:
            families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families


def _free_name(folder, name, data):
    """`name`, or a variant of it when another font already has that file name."""
    target = os.path.join(folder, name)
    if not os.path.exists(target):
        return target
    with open(target, "rb") as handle:
        if handle.read() == data:
            return target
    stem, extension = os.path.splitext(name)
    return os.path.join(folder, f"{stem}-{hashlib.sha1(data).hexdigest()[:8]}{extension}")


def import_fonts(paths, folder=None):
    """Copy font files into the user folder and make them usable right away.

    Returns (families that became available, names of the files that were not fonts).
    """
    folder = folder or user_fonts_dir()
    os.makedirs(folder, exist_ok=True)
    families, rejected = [], []
    for path in paths:
        name = os.path.basename(path)
        try:
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            rejected.append(name)
            continue
        font_id = QFontDatabase.addApplicationFontFromData(QByteArray(data)) if name.lower().endswith(FONT_EXTENSIONS) else -1
        if font_id == -1:
            rejected.append(name)
            continue
        target = _free_name(folder, name, data)
        if not os.path.exists(target):
            with open(target, "wb") as handle:
                handle.write(data)
        families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families, rejected


def missing_font_families(blocks):
    """Sorted font names the text boxes use that this computer does not have."""
    installed = {family.casefold() for family in QFontDatabase.families()}
    used = {(getattr(block, "font_family", "") or "").strip() for block in blocks}
    return sorted(name for name in used if name and name.casefold() not in installed)
