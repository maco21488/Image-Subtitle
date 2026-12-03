import json
import os
import re
import shutil
import tempfile
import zipfile
from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QPixmap
from PyQt6.QtGui import QFontDatabase
from .models import TextBlock
from .builtin_fonts import register_builtin_fonts
from .image_io import get_clean_layer, load_pixmap
from .mgt_format import (
    LAYER_DIR, LAYER_KEY, MGT_EXTENSION, MgtArchive, encode_layer, font_entry, layer_entry, library_fonts, write_mgt,
)
from .media_import import ARCHIVE_EXTENSIONS, IMAGE_EXTENSIONS, PDF_EXTENSIONS


FONT_EXTENSIONS = (".ttf", ".otf", ".ttc", ".fon")


def _font_source_directories(custom_fonts_dir=None):
    directories = []
    if custom_fonts_dir:
        directories.append(custom_fonts_dir)

    bundled_fonts = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "fonts")
    directories.append(bundled_fonts)

    return [directory for directory in dict.fromkeys(directories) if os.path.isdir(directory)]


def _copy_font_file(source_path, destination_dir, copied):
    destination_path = os.path.join(destination_dir, os.path.basename(source_path))
    if not os.path.exists(destination_path):
        shutil.copy2(source_path, destination_path)
    copied.append(destination_path)


def _font_family_matches(registered_name, used_families):
    """Match registry entries even when punctuation and style suffixes differ."""
    family = registered_name.split("(", 1)[0].casefold().strip()
    normalized_family = re.sub(r"[^a-z0-9]", "", family)
    for suffix in ("normal", "regular"):
        if normalized_family.endswith(suffix):
            normalized_family = normalized_family[:-len(suffix)]
            break

    for used in used_families:
        normalized_used = re.sub(r"[^a-z0-9]", "", used.casefold())
        for suffix in ("normal", "regular"):
            if normalized_used.endswith(suffix):
                normalized_used = normalized_used[:-len(suffix)]
                break
        if normalized_family == normalized_used:
            return True
    return False


def _copy_windows_fonts(used_families, destination_dir, copied):
    """Copy matching installed fonts using the Windows registry file mapping."""
    for source_path in _windows_font_files(used_families):
        _copy_font_file(source_path, destination_dir, copied)


def _is_default_windows_font(path, system_fonts_dir):
    """Fonts in the Windows Fonts folder come with Windows; only per-user installs are the user's own."""
    return os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(system_fonts_dir))


def _windows_font_files(used_families):
    """Paths of installed fonts matching the families, from the Windows registry file mapping."""
    found = []
    if os.name != "nt":
        return found
    try:
        import winreg

        font_directories = [
            os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
        ]
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            font_directories.append(
                os.path.join(local_app_data, "Microsoft", "Windows", "Fonts")
            )
        font_keys = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"),
        )
        for hive, key_path in font_keys:
            try:
                fonts_key = winreg.OpenKey(hive, key_path)
            except OSError:
                continue
            index = 0
            while True:
                try:
                    font_name, font_file, _ = winreg.EnumValue(fonts_key, index)
                except OSError:
                    break
                index += 1
                if not _font_family_matches(font_name, used_families):
                    continue
                for filename in str(font_file).split(" & "):
                    filename = filename.strip()
                    source_paths = (
                        [filename]
                        if os.path.isabs(filename)
                        else [os.path.join(directory, filename) for directory in font_directories]
                    )
                    source_path = next((path for path in source_paths if os.path.isfile(path)), None)
                    if source_path and not _is_default_windows_font(source_path, font_directories[0]):
                        found.append(source_path)
    except OSError:
        pass
    return found


def _used_font_families(blocks):
    """Casefolded families the blocks use that a project must carry (built-in fonts ship with every app)."""
    used = {
        block.font_family.casefold().strip()
        for block in blocks
        if getattr(block, "font_family", "").strip()
    }
    return used - register_builtin_fonts()


def find_used_font_files(blocks, custom_fonts_dir=None):
    """Paths of the font files the blocks' font families come from, except fonts every app already has."""
    used_families = _used_font_families(blocks)
    if not used_families:
        return []

    found = []
    for source_dir in _font_source_directories(custom_fonts_dir):
        for name in os.listdir(source_dir):
            if not name.lower().endswith(FONT_EXTENSIONS):
                continue
            source_path = os.path.join(source_dir, name)
            font_id = QFontDatabase.addApplicationFont(source_path)
            if font_id == -1:
                continue
            families = QFontDatabase.applicationFontFamilies(font_id)
            if any(family.casefold() in used_families for family in families):
                found.append(source_path)

    found.extend(_windows_font_files(used_families))
    return list(dict.fromkeys(found))


def copy_used_fonts(json_path, blocks, custom_fonts_dir=None):
    """Copy font files used by blocks next to a saved JSON project."""
    copied = []
    destination_dir = os.path.dirname(json_path)
    for source_path in find_used_font_files(blocks, custom_fonts_dir):
        _copy_font_file(source_path, destination_dir, copied)
    return list(dict.fromkeys(copied))


def save_project(image_path, blocks, custom_fonts_dir=None):
    if not image_path:
        raise ValueError("Không có ảnh để lưu project")
    base_path = os.path.splitext(image_path)[0]
    json_path = base_path + ".json"
    image = load_pixmap(image_path)
    metadata = {
        "image_size": [image.width(), image.height()],
        "blocks": [block.to_dict() for block in blocks],
    }
    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(metadata, file, ensure_ascii=False, indent=2)
    copied_fonts = copy_used_fonts(json_path, blocks, custom_fonts_dir)
    return json_path, None, copied_fonts


def load_project(path, target_size=None):
    with open(path, "r", encoding="utf-8") as file:
        data = json.load(file)

    if isinstance(data, dict) and "blocks" in data:
        original_size = data.get("image_size")
        blocks = [TextBlock.from_dict(item) for item in data["blocks"]]
        if original_size and target_size and original_size != list(target_size):
            x_scale = target_size[0] / original_size[0]
            y_scale = target_size[1] / original_size[1]
            # Use geometric mean for font scaling to maintain proportions
            font_scale = (x_scale * y_scale) ** 0.5
            for block in blocks:
                block.rect.setRect(
                    block.rect.x() * x_scale,
                    block.rect.y() * y_scale,
                    block.rect.width() * x_scale,
                    block.rect.height() * y_scale,
                )
                for slot in range(3):
                    block.set_font_size(slot, max(1, int(block.get_font_size(slot) * font_scale)))
                # Scale mask_rects to match new image size
                block.mask_rects = [
                    [mr[0] * x_scale, mr[1] * y_scale, mr[2] * x_scale, mr[3] * y_scale]
                    for mr in block.mask_rects
                ]
                block.mask_polygons = [
                    [[pt[0] * x_scale, pt[1] * y_scale] for pt in poly]
                    for poly in getattr(block, "mask_polygons", [])
                ]
        return blocks

    return [TextBlock.from_dict(item) for item in data]


def load_json_if_exists(path, target_size=None):
    if os.path.exists(path):
        return load_project(path, target_size=target_size)
    return []


# ── Combined (multi-page) project format ─────────────────────────────────────
# {
#   "type": "combined_project",
#   "pages": [
#     { "filename": "page01.jpg", "image_size": [w, h], "blocks": [...] },
#     ...
#   ]
# }

def default_project_path(source_paths):
    """Where the project (.mgt) of what was opened lives: beside a comic file, or named after the image folder.

    None when the sources do not share one place (images from several folders, or a mix of kinds).
    """
    paths = [str(path) for path in source_paths if path]
    if not paths:
        return None
    suffixes = {os.path.splitext(path)[1].lower() for path in paths}
    if len(paths) == 1 and suffixes & (ARCHIVE_EXTENSIONS | PDF_EXTENSIONS):
        return os.path.splitext(paths[0])[0] + MGT_EXTENSION
    folders = {os.path.dirname(path) for path in paths}
    if suffixes <= IMAGE_EXTENSIONS and len(folders) == 1:
        folder = folders.pop()
        return os.path.join(folder, (os.path.basename(folder) or "project") + MGT_EXTENSION)
    return None


def is_combined_project(path):
    """Return True if the JSON file is a combined multi-page project."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and data.get("type") == "combined_project"
    except Exception:
        return False


def export_combined_project(
    image_paths, image_ocr_data, out_json_path, out_txt_path=None, custom_fonts_dir=None
):
    """
    Merge all per-page data into one combined JSON (and a TXT only when `out_txt_path` is given).

    Parameters
    ----------
    image_paths : list[str]  — ordered list of image file paths for the current folder
    image_ocr_data : dict    — maps image_path -> list[TextBlock]
    out_json_path : str      — destination combined JSON file
    out_txt_path  : str|None — optional plain-text dump of every page
    """
    pages = []
    for img_path in image_paths:
        blocks = image_ocr_data.get(img_path, [])
        pixmap = load_pixmap(img_path)
        image_size = [pixmap.width(), pixmap.height()] if not pixmap.isNull() else [0, 0]
        pages.append({
            "filename": os.path.basename(img_path),
            "image_size": image_size,
            "blocks": [b.to_dict() for b in blocks],
        })

    combined = {
        "type": "combined_project",
        "pages": pages,
    }
    with open(out_json_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)
    all_blocks = [block for blocks in image_ocr_data.values() for block in blocks]
    copied_fonts = copy_used_fonts(out_json_path, all_blocks, custom_fonts_dir)

    if out_txt_path:
        with open(out_txt_path, "w", encoding="utf-8") as f:
            for page in pages:
                filename = page["filename"]
                f.write(f"=== {filename} ===\n")
                for block_dict in page["blocks"]:
                    text = block_dict.get("text", "").replace("\n", " ").strip()
                    if text:
                        f.write(text + "\n")
                f.write("\n")

    return out_json_path, out_txt_path, copied_fonts


def export_cbz(
    image_paths,
    image_ocr_data,
    out_cbz_path,
    cover_image_path=None,
    cover_page_index=None,
    custom_fonts_dir=None,
):
    """Bundle page images, the combined JSON and used fonts into a CBZ archive.

    The selected loaded page is moved to the first archive page. An external
    cover image is included as an additional first page with no OCR blocks.
    """
    if not image_paths:
        raise ValueError("Không có trang ảnh để xuất CBZ")
    if cover_image_path and not os.path.isfile(cover_image_path):
        raise FileNotFoundError(f"Không tìm thấy ảnh cover: {cover_image_path}")
    if cover_page_index is not None and not (0 <= cover_page_index < len(image_paths)):
        raise ValueError("Trang cover được chọn không hợp lệ")

    ordered_indices = list(range(len(image_paths)))
    if cover_page_index is not None:
        ordered_indices.remove(cover_page_index)
        ordered_indices.insert(0, cover_page_index)

    out_cbz_path = os.path.abspath(out_cbz_path)
    output_dir = os.path.dirname(out_cbz_path)
    os.makedirs(output_dir, exist_ok=True)
    base_name = os.path.splitext(os.path.basename(out_cbz_path))[0]
    combined = {"type": "combined_project", "pages": []}

    with tempfile.TemporaryDirectory(prefix="manga-cbz-export-") as staging_dir:
        staged_pages = []
        if cover_image_path:
            cover_suffix = os.path.splitext(cover_image_path)[1].lower() or ".jpg"
            cover_name = f"0001_cover{cover_suffix}"
            cover_pixmap = load_pixmap(cover_image_path)
            if cover_pixmap.isNull():
                raise ValueError(f"Không đọc được ảnh cover: {cover_image_path}")
            staged_pages.append((cover_name, cover_image_path, []))
            combined["pages"].append({
                "filename": cover_name,
                "image_size": [cover_pixmap.width(), cover_pixmap.height()],
                "blocks": [],
            })

        page_start = len(staged_pages)
        for output_index, source_index in enumerate(ordered_indices, start=page_start + 1):
            image_path = image_paths[source_index]
            if not os.path.isfile(image_path):
                raise FileNotFoundError(f"Không tìm thấy ảnh trang: {image_path}")
            pixmap = load_pixmap(image_path)
            if pixmap.isNull():
                raise ValueError(f"Không đọc được ảnh trang: {image_path}")
            suffix = os.path.splitext(image_path)[1].lower() or ".jpg"
            filename = f"{output_index:04d}_{os.path.basename(image_path)}"
            blocks = image_ocr_data.get(image_path, [])
            staged_pages.append((filename, image_path, blocks))
            combined["pages"].append({
                "filename": filename,
                "image_size": [pixmap.width(), pixmap.height()],
                "blocks": [block.to_dict() for block in blocks],
            })

        staged_json = os.path.join(staging_dir, f"{base_name}.json")
        with open(staged_json, "w", encoding="utf-8") as file:
            json.dump(combined, file, ensure_ascii=False, indent=2)

        all_blocks = [block for _, _, blocks in staged_pages for block in blocks]
        copied_fonts = copy_used_fonts(staged_json, all_blocks, custom_fonts_dir)

        with zipfile.ZipFile(out_cbz_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for filename, source_path, _ in staged_pages:
                if get_clean_layer(source_path) is not None:
                    # The page file itself is never edited, so the inpainted area is baked into the CBZ copy.
                    archive.writestr(
                        filename,
                        encode_page_image(load_pixmap(source_path).toImage(), os.path.splitext(filename)[1]),
                    )
                else:
                    archive.write(source_path, arcname=filename)
            archive.write(staged_json, arcname=f"{base_name}.json")
            for font_path in copied_fonts:
                archive.write(font_path, arcname=f"fonts/{os.path.basename(font_path)}")

    return out_cbz_path, list(dict.fromkeys(copied_fonts))


def match_combined_pages(pages, image_paths):
    """Map image_path -> page dict: by filename first, then by position among the images left over."""
    name_map = {p["filename"]: p for p in pages}
    matched = {}
    for img_path in image_paths:
        page_data = name_map.get(os.path.basename(img_path))
        if page_data is not None:
            matched[img_path] = page_data

    unmatched = [p for p in image_paths if p not in matched]
    for i, img_path in enumerate(unmatched):
        if i < len(pages):
            matched[img_path] = pages[i]
    return matched


def load_combined_project(path, image_paths):
    """
    Load a combined project and map pages to image_paths.

    Matching strategy:
      1. Match by filename (basename) first.
      2. Fall back to positional index (page i → image_paths[i]).

    Returns dict mapping image_path -> list[TextBlock] (only for matched pages).
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    pages = data.get("pages", [])
    return {
        img_path: _blocks_from_page(page_data, img_path)
        for img_path, page_data in match_combined_pages(pages, image_paths).items()
    }


def load_mgt(path, image_paths):
    """Read a .mgt: returns (blocks per image path, layer entry per image path, MgtArchive)."""
    archive = MgtArchive(path)
    archive.register_fonts()
    matched = match_combined_pages(archive.pages(), image_paths)
    blocks = {img_path: _blocks_from_page(page, img_path) for img_path, page in matched.items()}
    entries = {img_path: page[LAYER_KEY] for img_path, page in matched.items() if page.get(LAYER_KEY)}
    return blocks, entries, archive


def fonts_to_pack(blocks, custom_fonts_dir=None):
    """{entry: bytes} for a .mgt: installed fonts the blocks use plus used fonts that came from a .mgt; unused ones are left out."""
    fonts = {}
    for font_path in find_used_font_files(blocks, custom_fonts_dir):
        with open(font_path, "rb") as handle:
            fonts[font_entry(font_path)] = handle.read()
    used_families = _used_font_families(blocks)
    packed = set(fonts.values())
    for entry, data in library_fonts(used_families).items():
        if data not in packed:
            fonts.setdefault(entry, data)
    return fonts


def export_mgt(image_paths, image_ocr_data, out_path, layers, custom_fonts_dir=None, progress=None, run=None):
    """Write the combined project and the page layers ({image_path: QImage}) into one .mgt zip.

    `progress(done, total, label)` is called per page; `run(fn)` executes the final zip write (pure Python, so a
    caller may run it on a worker thread while its window stays alive).
    """
    pages = []
    layer_files = {}
    for index, img_path in enumerate(image_paths):
        if progress:
            progress(index, len(image_paths), f"Đang xử lý trang {index + 1}/{len(image_paths)}...")
        blocks = image_ocr_data.get(img_path, [])
        pixmap = load_pixmap(img_path)
        filename = os.path.basename(img_path)
        page = {
            "filename": filename,
            "image_size": [pixmap.width(), pixmap.height()] if not pixmap.isNull() else [0, 0],
            "blocks": [block.to_dict() for block in blocks],
        }
        layer = layers.get(img_path)
        if layer is not None and not layer.isNull():
            data, extension = encode_layer(layer)
            entry = layer_entry(filename, extension)
            if entry in layer_files:
                entry = f"{LAYER_DIR}/{len(layer_files)}_{filename}{extension}"
            layer_files[entry] = data
            page[LAYER_KEY] = entry
        pages.append(page)

    all_blocks = [block for img_path in image_paths for block in image_ocr_data.get(img_path, [])]
    fonts = fonts_to_pack(all_blocks, custom_fonts_dir)

    if progress:
        progress(len(image_paths), len(image_paths), "Đang ghi file...")
    project = {"type": "combined_project", "format": "mgt", "pages": pages}
    write = lambda: write_mgt(out_path, project, layer_files, fonts)  # noqa: E731
    (run or (lambda fn: fn()))(write)
    return out_path, [os.path.join(out_path, *entry.split("/")) for entry in fonts]


def encode_page_image(image, suffix):
    """Bytes of a QImage in the format its file extension names (PNG when unknown)."""
    suffix = suffix.lower()
    fmt, quality = {".jpg": ("JPEG", 95), ".jpeg": ("JPEG", 95), ".webp": ("WEBP", 95)}.get(suffix, ("PNG", -1))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, fmt, quality):
        raise OSError("Không mã hóa được ảnh trang")
    return bytes(buffer.data())


def _blocks_from_page(page_data, img_path):
    """Convert a page dict from combined JSON to scaled TextBlock list."""
    original_size = page_data.get("image_size")
    blocks = [TextBlock.from_dict(item) for item in page_data.get("blocks", [])]

    if original_size and original_size[0] > 0 and original_size[1] > 0:
        pixmap = load_pixmap(img_path)
        if not pixmap.isNull():
            target = [pixmap.width(), pixmap.height()]
            if original_size != target:
                x_scale = target[0] / original_size[0]
                y_scale = target[1] / original_size[1]
                font_scale = (x_scale * y_scale) ** 0.5
                for block in blocks:
                    block.rect.setRect(
                        block.rect.x() * x_scale,
                        block.rect.y() * y_scale,
                        block.rect.width() * x_scale,
                        block.rect.height() * y_scale,
                    )
                    for slot in range(3):
                        block.set_font_size(slot, max(1, int(block.get_font_size(slot) * font_scale)))
                    block.mask_rects = [
                        [mr[0] * x_scale, mr[1] * y_scale, mr[2] * x_scale, mr[3] * y_scale]
                        for mr in block.mask_rects
                    ]
                    block.mask_polygons = [
                        [[pt[0] * x_scale, pt[1] * y_scale] for pt in poly]
                        for poly in getattr(block, "mask_polygons", [])
                    ]
    return blocks
