"""MangaText (.mgt): a zip with the combined project JSON and the inpaint (clean) layer of each page.

    project.json             combined_project; a page may carry "clean_layer": "inpaint/<page file>.webp"
    inpaint/<page file>.webp RGBA page-sized lossless WebP, opaque only where the editor removed text/SFX
    fonts/<font file>        the font files the text boxes use, so the project needs no files beside it

Layers written by older versions are PNG ("inpaint/<page file>.png"); readers decode whatever format the
entry holds. Plain JSON projects stay valid; they simply have no layers. No OpenCV here: the Reader imports
this module.
"""

import hashlib
import json
import os
import zipfile

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QFontDatabase, QImage

MGT_EXTENSION = ".mgt"
PROJECT_ENTRY = "project.json"
LAYER_DIR = "inpaint"
LAYER_KEY = "clean_layer"
FONT_DIR = "fonts"
FONT_EXTENSIONS = (".ttf", ".otf", ".ttc")
_font_library = {}  # sha1 -> (entry, data, families) of fonts taken from .mgt files, so a re-save can pack them again


def library_fonts(used_families):
    """{entry: bytes} of the library fonts that provide any of the (casefolded) families."""
    return {
        entry: data
        for entry, data, families in _font_library.values()
        if any(family.casefold() in used_families for family in families)
    }
# (Qt format, quality, extension), smallest first. WebP quality 100 is lossless and about half the size of PNG.
LAYER_FORMATS = (("WEBP", 100, ".webp"), ("PNG", -1, ".png"))


def is_mgt_path(path):
    return str(path).lower().endswith(MGT_EXTENSION)


def layer_entry(page_filename, extension=".webp"):
    return f"{LAYER_DIR}/{os.path.basename(page_filename)}{extension}"


def layer_file_path(page_path):
    """Where older versions kept a page's layer on disk: <page folder>/inpaint/<page file>.png."""
    return os.path.join(os.path.dirname(page_path), LAYER_DIR, os.path.basename(page_path) + ".png")


def encode_layer(image, formats=LAYER_FORMATS):
    """(bytes, extension) of a layer in the first format this Qt can write."""
    for fmt, quality, extension in formats:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, fmt, quality):
            return bytes(buffer.data()), extension
    raise OSError("Không mã hóa được lớp inpaint")


def image_from_bytes(data):
    image = QImage()
    return image if image.loadFromData(data) else None


def is_mgt(path):
    try:
        with zipfile.ZipFile(path) as archive:
            return PROJECT_ENTRY in archive.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


class MgtArchive:
    """Read side of a .mgt file; layers are decoded one page at a time, when asked for."""

    def __init__(self, path):
        self.path = str(path)
        self._project = None

    def project(self):
        if self._project is None:
            with zipfile.ZipFile(self.path) as archive:
                try:
                    raw = archive.read(PROJECT_ENTRY)
                except KeyError as exc:
                    raise ValueError(f"File .mgt thiếu {PROJECT_ENTRY}") from exc
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
                raise ValueError("File .mgt không chứa project tổng hợp hợp lệ")
            self._project = data
        return self._project

    def pages(self):
        return list(self.project()["pages"])

    def read(self, entry):
        try:
            with zipfile.ZipFile(self.path) as archive:
                return archive.read(entry)
        except (KeyError, OSError, zipfile.BadZipFile):
            return None

    def layer_image(self, entry):
        data = self.read(entry) if entry else None
        return image_from_bytes(data) if data else None

    def font_files(self):
        """{entry: bytes} of the fonts packed in the archive."""
        try:
            with zipfile.ZipFile(self.path) as archive:
                return {
                    name: archive.read(name)
                    for name in archive.namelist()
                    if name.startswith(FONT_DIR + "/") and name.lower().endswith(FONT_EXTENSIONS)
                }
        except (OSError, zipfile.BadZipFile):
            return {}

    def register_fonts(self):
        """Give the packed fonts to Qt (GUI thread only); returns the font families that became available."""
        families = []
        for entry, data in self.font_files().items():
            digest = hashlib.sha1(data).hexdigest()
            if digest in _font_library:
                continue
            font_id = QFontDatabase.addApplicationFontFromData(QByteArray(data))
            if font_id == -1:
                continue
            added = QFontDatabase.applicationFontFamilies(font_id)
            _font_library[digest] = (entry, data, added)
            families.extend(added)
        return families


def font_entry(font_filename):
    return f"{FONT_DIR}/{os.path.basename(font_filename)}"


def write_mgt(path, project, layers, fonts=None):
    """Write `project` (dict), `layers` ({entry: encoded image bytes}) and `fonts` ({entry: font bytes}) to `path` without leaving a half-written file."""
    path = str(path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    temporary = path + ".tmp"
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            payload = json.dumps(project, ensure_ascii=False, indent=2).encode("utf-8")
            archive.writestr(PROJECT_ENTRY, payload)
            for entry, data in layers.items():
                archive.writestr(entry, data, compress_type=zipfile.ZIP_STORED)  # WebP/PNG are already compressed
            for entry, data in (fonts or {}).items():
                archive.writestr(entry, data)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return path
