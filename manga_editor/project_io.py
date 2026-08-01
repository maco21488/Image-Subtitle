import json
import os
from PyQt6.QtGui import QPixmap
from .models import TextBlock


def save_project(image_path, blocks):
    if not image_path:
        raise ValueError("Không có ảnh để lưu project")
    base_path = os.path.splitext(image_path)[0]
    json_path = base_path + ".json"
    image = QPixmap(image_path)
    metadata = {
        "image_size": [image.width(), image.height()],
        "blocks": [block.to_dict() for block in blocks],
    }
    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(metadata, file, ensure_ascii=False, indent=2)
    txt_path = base_path + ".txt"
    with open(txt_path, "w", encoding="utf-8") as file:
        for block in blocks:
            text = block.text.replace("\n", " ").strip()
            if text:
                file.write(text + "\n")
    return json_path, txt_path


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
                block.font_size = max(1, int(block.font_size * font_scale))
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

def is_combined_project(path):
    """Return True if the JSON file is a combined multi-page project."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return isinstance(data, dict) and data.get("type") == "combined_project"
    except Exception:
        return False


def export_combined_project(image_paths, image_ocr_data, out_json_path, out_txt_path):
    """
    Merge all per-page data into one combined JSON and one TXT.

    Parameters
    ----------
    image_paths : list[str]  — ordered list of image file paths for the current folder
    image_ocr_data : dict    — maps image_path -> list[TextBlock]
    out_json_path : str      — destination combined JSON file
    out_txt_path  : str      — destination combined TXT file
    """
    pages = []
    for img_path in image_paths:
        blocks = image_ocr_data.get(img_path, [])
        pixmap = QPixmap(img_path)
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

    with open(out_txt_path, "w", encoding="utf-8") as f:
        for page in pages:
            filename = page["filename"]
            f.write(f"=== {filename} ===\n")
            for block_dict in page["blocks"]:
                text = block_dict.get("text", "").replace("\n", " ").strip()
                if text:
                    f.write(text + "\n")
            f.write("\n")

    return out_json_path, out_txt_path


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
    result = {}

    # Build a filename→page_data lookup for name-based matching
    name_map = {p["filename"]: p for p in pages}

    matched_by_name = set()
    for img_path in image_paths:
        basename = os.path.basename(img_path)
        if basename in name_map:
            page_data = name_map[basename]
            result[img_path] = _blocks_from_page(page_data, img_path)
            matched_by_name.add(img_path)

    # For images not matched by name, fall back to positional index
    unmatched = [p for p in image_paths if p not in matched_by_name]
    for i, img_path in enumerate(unmatched):
        if i < len(pages):
            result[img_path] = _blocks_from_page(pages[i], img_path)

    return result


def _blocks_from_page(page_data, img_path):
    """Convert a page dict from combined JSON to scaled TextBlock list."""
    original_size = page_data.get("image_size")
    blocks = [TextBlock.from_dict(item) for item in page_data.get("blocks", [])]

    if original_size and original_size[0] > 0 and original_size[1] > 0:
        pixmap = QPixmap(img_path)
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
                    block.font_size = max(1, int(block.font_size * font_scale))
                    block.mask_rects = [
                        [mr[0] * x_scale, mr[1] * y_scale, mr[2] * x_scale, mr[3] * y_scale]
                        for mr in block.mask_rects
                    ]
                    block.mask_polygons = [
                        [[pt[0] * x_scale, pt[1] * y_scale] for pt in poly]
                        for poly in getattr(block, "mask_polygons", [])
                    ]
    return blocks
