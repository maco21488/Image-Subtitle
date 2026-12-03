"""Fonts shipped with the editor and both readers: every file in the "HL Fonts (Unicode)" folder.

Projects never pack these, so a project only carries the fonts nobody ships.
"""

import os
import sys

from PyQt6.QtGui import QFontDatabase, QGuiApplication

FOLDER_NAME = "HL Fonts (Unicode)"
DEFAULT_FONT_FAMILY = "HL-Comic1unicode"
FALLBACK_FONT_FAMILY = "Comic Sans MS"
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")

_families = None  # casefolded families of the built-in fonts, once registered


def builtin_fonts_dir():
    bases = []
    if getattr(sys, "frozen", False):
        bases += [getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)]
    bases.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for base in bases:
        path = os.path.join(base, FOLDER_NAME) if base else ""
        if os.path.isdir(path):
            return path
    return None


def register_builtin_fonts():
    """Give Qt every built-in font (needs a QGuiApplication); returns their casefolded families."""
    global _families
    if _families is not None:
        return _families
    if QGuiApplication.instance() is None:
        return set()
    families = set()
    folder = builtin_fonts_dir()
    for name in sorted(os.listdir(folder)) if folder else ():
        if not name.lower().endswith(FONT_EXTENSIONS):
            continue
        font_id = QFontDatabase.addApplicationFont(os.path.join(folder, name))
        if font_id != -1:
            families.update(family.casefold() for family in QFontDatabase.applicationFontFamilies(font_id))
    _families = families
    return families


def is_builtin_family(family):
    return str(family or "").strip().casefold() in register_builtin_fonts()


def default_font_family():
    """The default text font, or a common system font when the built-in one is missing."""
    return DEFAULT_FONT_FAMILY if DEFAULT_FONT_FAMILY.casefold() in register_builtin_fonts() else FALLBACK_FONT_FAMILY
