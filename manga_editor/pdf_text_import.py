"""Matching helpers for importing PDF OCR text into existing image text boxes."""

from .i18n import tr
from PyQt6.QtCore import QRectF

NEW_TEXTBOX = "new"  # target marker: create an unmasked text box for the PDF text


def build_pdf_text_import_records(pdf_pages, image_pages, page_blocks, ambiguity_gap=0.12):
    """Map PDF text regions to image text boxes using page order and normalized bboxes.

    ``image_pages`` contains dictionaries with path, width and height. Returned rows
    retain every source text region, including unmatched and ambiguous ones, for review.
    """
    if len(pdf_pages) != len(image_pages):
        raise ValueError(
            tr("Số trang không khớp: PDF có {0} trang, ảnh có {1} trang.").format(len(pdf_pages), len(image_pages))
        )

    records = []
    for page_index, (pdf_page, image_page) in enumerate(zip(pdf_pages, image_pages)):
        render_width, render_height = pdf_page.get("render_size", (0, 0))
        image_width = float(image_page["width"])
        image_height = float(image_page["height"])
        if render_width <= 0 or render_height <= 0 or image_width <= 0 or image_height <= 0:
            raise ValueError(tr("Kích thước trang không hợp lệ ở trang {0}.").format(page_index + 1))

        scale_x = image_width / float(render_width)
        scale_y = image_height / float(render_height)
        pdf_ratio = float(render_width) / float(render_height)
        image_ratio = image_width / image_height
        ratio_error = abs(pdf_ratio / image_ratio - 1.0)
        blocks = page_blocks[page_index]

        for region_index, region in enumerate(pdf_page.get("regions", [])):
            text = str(region.get("text", "")).strip()
            if not text:
                continue
            x0, y0, x1, y1 = [float(value) for value in region["bbox"]]
            pdf_rect = QRectF(x0 * scale_x, y0 * scale_y,
                              max(0.0, (x1 - x0) * scale_x),
                              max(0.0, (y1 - y0) * scale_y))
            area = max(1.0, pdf_rect.width() * pdf_rect.height())
            candidates = []
            for block_index, block in enumerate(blocks):
                block_rect = QRectF(block.rect)
                intersection = pdf_rect.intersected(block_rect)
                overlap = max(0.0, intersection.width()) * max(0.0, intersection.height())
                coverage = overlap / area
                contains_center = block_rect.contains(pdf_rect.center())
                if contains_center or coverage >= 0.15:
                    score = 0.7 * coverage + (0.3 if contains_center else 0.0)
                    candidates.append((score, block_index, coverage))
            candidates.sort(key=lambda item: (-item[0], item[1]))

            target_index = None
            if not candidates:
                status = tr("Không khớp")
            elif len(candidates) > 1 and candidates[0][0] - candidates[1][0] < ambiguity_gap:
                status = tr("Mơ hồ")
            else:
                target_index = candidates[0][1]
                status = tr("Khớp")

            if ratio_error > 0.03:
                status = tr("{0}; lệch tỉ lệ {1:.0%}").format(status, ratio_error)
            records.append({
                "page_index": page_index,
                "page_label": f"Trang {page_index + 1}",
                "page_path": image_page["path"],
                "region_index": region_index,
                "text": text,
                "pdf_rect": pdf_rect,
                "target_index": target_index,
                "block_no": region.get("block_no", region_index),
                "font_px": float(region.get("font_px", 0.0)) * (scale_x + scale_y) / 2.0,
                "color": int(region.get("color", 0)),
                "flags": int(region.get("flags", 0)),
                "candidates": [item[1] for item in candidates],
                "status": status,
                "ratio_error": ratio_error,
                "automatic_match": target_index is not None and ratio_error <= 0.03,
            })
    return records


def aggregate_pdf_text_import(rows):
    """Combine reviewed PDF text rows by target box in their page/reading order.

    Rows aimed at ``NEW_TEXTBOX`` are grouped per source PDF block into new-box changes.
    """
    grouped = {}
    new_groups = {}
    for row in rows:
        target = row.get("target_index")
        if not row.get("use") or target is None:
            continue
        if target == NEW_TEXTBOX:
            key = (row["page_path"], row.get("block_no", row["region_index"]))
            new_groups.setdefault(key, []).append(row)
            continue
        key = (row["page_path"], int(target))
        grouped.setdefault(key, []).append(row)

    changes = [
        {
            "page_path": page_path,
            "target_index": target_index,
            "text": "\n".join(row["text"].strip() for row in sorted(
                page_rows, key=lambda row: row["region_index"],
            ) if row["text"].strip()),
        }
        for (page_path, target_index), page_rows in grouped.items()
    ]
    for (page_path, _block), page_rows in new_groups.items():
        ordered = sorted(page_rows, key=lambda row: row["region_index"])
        rect = QRectF(ordered[0]["pdf_rect"])
        for row in ordered[1:]:
            rect = rect.united(row["pdf_rect"])
        sizes = sorted(row["font_px"] for row in ordered if row.get("font_px"))
        changes.append({
            "page_path": page_path,
            "target_index": None,
            "new_rect": rect,
            "text": "\n".join(row["text"].strip() for row in ordered if row["text"].strip()),
            "font_px": sizes[len(sizes) // 2] if sizes else 0.0,
            "color": ordered[0].get("color", 0),
            "flags": ordered[0].get("flags", 0),
        })
    return changes