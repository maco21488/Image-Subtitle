"""Expand image, PDF, and comic archive inputs into raster page paths."""

from .i18n import tr
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor

from .models import TextBlock

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
ARCHIVE_EXTENSIONS = {".zip", ".cbz", ".rar", ".cbr"}
PDF_EXTENSIONS = {".pdf"}
MAX_ARCHIVE_JSON_BYTES = 64 * 1024 * 1024


def _natural_key(value):
    return [
        (1, int(part)) if part.isdigit() else (0, part.casefold())
        for part in re.split(r"(\d+)", str(value))
    ]


def _image_entries(names):
    return sorted(
        (name for name in names if Path(name).suffix.casefold() in IMAGE_EXTENSIONS),
        key=_natural_key,
    )


def _unique_page_path(output_dir, index, original_name):
    suffix = Path(original_name).suffix.casefold()
    return Path(output_dir) / f"{index:04d}{suffix}"


def _pdf_line_text(line):
    spans = [span for span in line.get("spans", []) if str(span.get("text", "")).strip()]
    if not spans:
        return ""
    direction = line.get("dir", (1.0, 0.0))
    horizontal = abs(float(direction[0])) >= abs(float(direction[1]))
    ordered = sorted(spans, key=lambda span: span["bbox"][0 if horizontal else 1])
    if horizontal and direction[0] < 0 or not horizontal and direction[1] < 0:
        ordered.reverse()

    pieces = []
    previous = None
    for span in ordered:
        text = str(span.get("text", ""))
        if previous is not None and pieces and not pieces[-1].endswith((" ", "\t")) and not text.startswith((" ", "\t")):
            previous_box = previous["bbox"]
            current_box = span["bbox"]
            gap = (
                current_box[0] - previous_box[2]
                if direction[0] >= 0
                else previous_box[0] - current_box[2]
            ) if horizontal else (
                current_box[1] - previous_box[3]
                if direction[1] >= 0
                else previous_box[1] - current_box[3]
            )
            font_size = float(span.get("size", previous.get("size", 10.0)))
            if gap > max(1.0, font_size * 0.2):
                pieces.append(" ")
        pieces.append(text)
        previous = span
    return "".join(pieces).strip()


def _pdf_render_scale(page, default=2.0, limits=(1.0, 8.0)):
    """Pixels per PDF point, read from the page's largest embedded image (scanned pages).

    Falls back to `default` for vector/text-only pages with no usable image.
    """
    page_area = float(page.rect.width) * float(page.rect.height)
    best = None
    try:
        images = page.get_image_info()
    except Exception:
        images = []
    for info in images:
        bbox = info.get("bbox")
        pixels = float(info.get("width", 0)) * float(info.get("height", 0))
        if not bbox or pixels <= 0:
            continue
        placed = abs(float(bbox[2]) - float(bbox[0])) * abs(float(bbox[3]) - float(bbox[1]))
        if placed < page_area * 0.5:
            continue
        if best is None or placed > best[0]:
            best = (placed, (pixels / placed) ** 0.5)
    if best is None:
        return default
    return min(limits[1], max(limits[0], best[1]))


def _render_pdf_page(page):
    import pymupdf

    scale = _pdf_render_scale(page)
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)


def _extract_pdf_page_text(page, render_size):
    """Return page text lines with bboxes in rendered-image pixels."""
    import pymupdf

    page_data = page.get_text("dict", sort=True)
    scale_x = render_size[0] / max(1e-6, float(page.rect.width))
    scale_y = render_size[1] / max(1e-6, float(page.rect.height))
    regions = []
    for block_no, block in enumerate(page_data.get("blocks", [])):
        if block.get("type", 0) != 0:
            continue
        for line_no, line in enumerate(block.get("lines", [])):
            text = _pdf_line_text(line)
            if not text:
                continue
            bbox = pymupdf.Rect(line["bbox"]) * page.rotation_matrix
            spans = [s for s in line.get("spans", []) if str(s.get("text", "")).strip()]
            weights = [len(str(s["text"]).strip()) for s in spans]
            size_pt = sum(float(s.get("size", 0.0)) * w for s, w in zip(spans, weights)) / max(1, sum(weights))
            regions.append({
                "text": text,
                "font_px": size_pt * (scale_x + scale_y) / 2.0,
                "color": int(spans[0].get("color", 0)) if spans else 0,
                "flags": int(spans[0].get("flags", 0)) if spans else 0,
                "bbox": [
                    float(bbox.x0 * scale_x), float(bbox.y0 * scale_y),
                    float(bbox.x1 * scale_x), float(bbox.y1 * scale_y),
                ],
                "block_no": block_no,
                "line_no": line_no,
                "direction": list(line.get("dir", (1.0, 0.0))),
            })
    return regions


def extract_pdf_text_pages(path):
    """Extract embedded PDF text and bboxes in the same pixel space used by PDF import."""
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError(tr("Để đọc text PDF, cần cài PyMuPDF: pip install PyMuPDF")) from exc

    pages = []
    with pymupdf.open(path) as document:
        for index, page in enumerate(document, start=1):
            pixmap = _render_pdf_page(page)
            pages.append({
                "pdf_path": str(path),
                "page_index": index,
                "page_count": len(document),
                "page_size": [float(page.rect.width), float(page.rect.height)],
                "render_size": [pixmap.width, pixmap.height],
                "rotation": int(page.rotation),
                "regions": _extract_pdf_page_text(page, (pixmap.width, pixmap.height)),
            })
            pages[-1]["has_text_layer"] = bool(pages[-1]["regions"])
    return pages


def pdf_regions_to_text_boxes(page_data):
    """Group extracted PDF lines into text boxes using source PDF blocks."""
    groups = {}
    order = []
    for region in page_data.get("regions", []):
        key = region.get("block_no", len(order))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(region)

    boxes = []
    for key in order:
        lines = sorted(groups[key], key=lambda item: item.get("line_no", 0))
        texts = [str(line.get("text", "")).strip() for line in lines]
        texts = [text for text in texts if text]
        if not texts:
            continue
        sizes = sorted(float(line.get("font_px", 0.0)) for line in lines if line.get("font_px"))
        boxes.append({
            "text": "\n".join(texts),
            "font_px": sizes[len(sizes) // 2] if sizes else 0.0,
            "color": int(lines[0].get("color", 0)),
            "flags": int(lines[0].get("flags", 0)),
            "bbox": [
                min(float(line["bbox"][0]) for line in lines),
                min(float(line["bbox"][1]) for line in lines),
                max(float(line["bbox"][2]) for line in lines),
                max(float(line["bbox"][3]) for line in lines),
            ],
            "source_block": key,
        })
    return boxes


def style_block_from_pdf(block, font_px, color, flags):
    """Copy font size, color and bold/italic from a PDF span onto a TextBlock."""
    if float(font_px) > 0:
        # Qt point size at 96 dpi: px * 72 / 96
        block.font_size = max(1, round(float(font_px) * 0.75))
    rgb = int(color)
    block.text_color = QColor((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF)
    block.font_bold = bool(int(flags) & 16)
    block.font_italic = bool(int(flags) & 2)


def pdf_page_to_text_blocks(page_data):
    """Create unmasked TextBlocks from extracted text-layer regions."""
    blocks = []
    for region in pdf_regions_to_text_boxes(page_data):
        x0, y0, x1, y1 = [float(value) for value in region["bbox"]]
        if x1 <= x0 or y1 <= y0:
            continue
        block = TextBlock(QRectF(x0, y0, x1 - x0, y1 - y0), region["text"])
        style_block_from_pdf(block, region.get("font_px", 0.0), region.get("color", 0), region.get("flags", 0))
        blocks.append(block)
    return blocks


def _expand_pdf(path, output_dir, pdf_page_data=None):
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError(tr("Để mở PDF, cần cài PyMuPDF: pip install PyMuPDF")) from exc

    pages = []
    pdf_path = str(Path(path).resolve())
    with pymupdf.open(path) as document:
        for index, page in enumerate(document, start=1):
            pixmap = _render_pdf_page(page)
            output_path = Path(output_dir) / f"{index:04d}.png"
            pixmap.save(str(output_path))
            image_path = str(output_path)
            pages.append(image_path)
            if pdf_page_data is not None:
                regions = _extract_pdf_page_text(page, (pixmap.width, pixmap.height))
                pdf_page_data[image_path] = {
                    "pdf_path": pdf_path,
                    "page_index": index,
                    "page_count": len(document),
                    "page_size": [float(page.rect.width), float(page.rect.height)],
                    "render_size": [pixmap.width, pixmap.height],
                    "rotation": int(page.rotation),
                    "regions": regions,
                    "has_text_layer": bool(regions),
                }
    return pages


def _load_archive_project(entries, read_entry):
    for entry in entries:
        if Path(entry).suffix.casefold() != ".json":
            continue
        try:
            raw = read_entry(entry)
            if len(raw) > MAX_ARCHIVE_JSON_BYTES:
                continue
            data = json.loads(raw.decode("utf-8-sig"))
            if isinstance(data, dict) and data.get("type") == "combined_project":
                return data, entry
        except (OSError, UnicodeError, json.JSONDecodeError, RuntimeError):
            continue
    return None, None


def _rewrite_archive_project(project, image_entries, entry_to_page, output_dir):
    if not project:
        return
    entry_by_name = {Path(name).name.casefold(): name for name in image_entries}
    pages = project.get("pages", [])
    used = set()
    for index, page in enumerate(pages):
        source_name = Path(str(page.get("filename", ""))).name.casefold()
        entry = entry_by_name.get(source_name)
        if entry is None or entry in used:
            entry = image_entries[index] if index < len(image_entries) else None
        if entry is None:
            continue
        used.add(entry)
        page["filename"] = Path(entry_to_page[entry]).name
        sidecar = os.path.splitext(entry_to_page[entry])[0] + ".json"
        Path(sidecar).write_text(
            json.dumps(
                {"image_size": page.get("image_size", [0, 0]), "blocks": page.get("blocks", [])},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    directory_name = Path(output_dir).name
    output_path = Path(output_dir) / f"{directory_name}.json"
    output_path.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")


def _find_7zip():
    candidates = [
        shutil.which("7z"),
        shutil.which("7zz"),
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
    ]
    return next((candidate for candidate in candidates if candidate and os.path.isfile(candidate)), None)


def _list_7zip_entries(executable, archive_path):
    result = subprocess.run(
        [executable, "l", "-slt", "-sccUTF-8", archive_path],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr.strip() or tr("Không thể đọc danh sách file RAR/CBR bằng 7-Zip."))

    entries = []
    current = {}
    for line in result.stdout.splitlines():
        if not line.strip() or line.startswith("----------"):
            if current.get("Path") and current.get("Folder") != "+":
                entries.append(current)
            current = {}
            continue
        if " = " in line:
            key, value = line.split(" = ", 1)
            current[key] = value
    if current.get("Path") and current.get("Folder") != "+":
        entries.append(current)
    return entries


class ArchiveStream:
    """ZIP/CBZ/RAR/CBR pages extracted one at a time, so a viewer can show the first pages at once."""

    MAX_IMAGE_BYTES = 512 * 1024 * 1024

    def __init__(self, path, output_dir):
        self.path = str(path)
        self.output_dir = Path(output_dir)
        self.is_rar = Path(path).suffix.casefold() in {".rar", ".cbr"}
        self.names = []
        self.entry_to_page = {}
        self.sources = {}
        self.project_entry = None
        self._sizes = {}
        self._archive = None
        self._executable = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        if self._archive is not None:
            self._archive.close()
            self._archive = None

    def prepare(self):
        """List the image entries and write the project sidecars; returns the page count."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        project = self._prepare_rar() if self.is_rar else self._prepare_zip()
        self.entry_to_page = {
            name: str(_unique_page_path(self.output_dir, index, name))
            for index, name in enumerate(self.names, start=1)
        }
        _rewrite_archive_project(project, self.names, self.entry_to_page, self.output_dir)
        self.sources = {
            page_path: {
                "archive_path": self.path,
                "image_entry": entry,
                "project_entry": self.project_entry,
            }
            for entry, page_path in self.entry_to_page.items()
        }
        return len(self.names)

    def _prepare_zip(self):
        self._archive = zipfile.ZipFile(self.path)
        infos = {info.filename: info for info in self._archive.infolist() if not info.is_dir()}
        self.names = _image_entries(infos)
        self._sizes = {name: infos[name].file_size for name in self.names}
        json_entries = [name for name in infos if Path(name).suffix.casefold() == ".json"]
        project, self.project_entry = _load_archive_project(self.names + json_entries, self._archive.read)
        return project

    def _prepare_rar(self):
        self._executable = _find_7zip()
        if not self._executable:
            raise RuntimeError(
                tr("Không tìm thấy 7-Zip để mở RAR/CBR. Hãy cài 7-Zip và thêm 7z.exe vào PATH, hoặc đặt 7-Zip trong C:\\Program Files\\7-Zip.")
            )
        entries = _list_7zip_entries(self._executable, self.path)
        image_items = sorted(
            (entry for entry in entries if Path(entry["Path"]).suffix.casefold() in IMAGE_EXTENSIONS),
            key=lambda entry: _natural_key(entry["Path"]),
        )
        self.names = [entry["Path"] for entry in image_items]
        for entry in image_items:
            try:
                self._sizes[entry["Path"]] = int(entry.get("Size", "0"))
            except ValueError:
                self._sizes[entry["Path"]] = 0

        for name in (entry["Path"] for entry in entries if Path(entry["Path"]).suffix.casefold() == ".json"):
            try:
                extracted = subprocess.run(
                    [self._executable, "e", "-so", "-sccUTF-8", self.path, name],
                    check=False,
                    capture_output=True,
                    timeout=60,
                )
                if extracted.returncode == 0 and len(extracted.stdout) <= MAX_ARCHIVE_JSON_BYTES:
                    candidate = json.loads(extracted.stdout.decode("utf-8-sig"))
                    if isinstance(candidate, dict) and candidate.get("type") == "combined_project":
                        self.project_entry = name
                        return candidate
            except (OSError, UnicodeError, json.JSONDecodeError, subprocess.SubprocessError):
                continue
        return None

    def extract(self, index):
        """Write page `index` to disk and return its path."""
        name = self.names[index]
        if self._sizes.get(name, 0) > self.MAX_IMAGE_BYTES:
            raise RuntimeError(tr("Ảnh trong archive vượt giới hạn 512 MB: {0}").format(Path(name).name))
        if self.is_rar:
            extracted = subprocess.run(
                [self._executable, "e", "-so", "-sccUTF-8", self.path, name],
                check=False,
                capture_output=True,
                timeout=120,
            )
            if extracted.returncode != 0:
                raise RuntimeError(tr("7-Zip không giải nén được: {0}").format(Path(name).name))
            data = extracted.stdout
        else:
            data = self._archive.read(name)
        output_path = Path(self.entry_to_page[name])
        output_path.write_bytes(data)
        return str(output_path)


def _expand_archive(path, output_dir, archive_sources=None):
    with ArchiveStream(path, output_dir) as stream:
        stream.prepare()
        pages = [stream.extract(index) for index in range(len(stream.names))]
        if archive_sources is not None:
            archive_sources.update(stream.sources)
    return pages


def save_archive_project(archive_path, project, project_entry=None):
    """Replace the loaded project JSON, or add one, without rewriting page names."""
    archive_path = os.path.abspath(archive_path)
    project_entry = project_entry or f"{Path(archive_path).stem}.json"
    payload = json.dumps(project, ensure_ascii=False, indent=2).encode("utf-8")
    with tempfile.TemporaryDirectory(prefix="manga-save-", dir=os.path.dirname(archive_path)) as temp_dir:
        temporary_archive = Path(temp_dir) / Path(archive_path).name
        if zipfile.is_zipfile(archive_path):
            with zipfile.ZipFile(archive_path) as original, zipfile.ZipFile(temporary_archive, "w") as updated:
                updated.comment = original.comment
                replacement_info = None
                for info in original.infolist():
                    if info.filename == project_entry:
                        replacement_info = info
                        continue
                    with original.open(info) as source, updated.open(info, "w") as destination:
                        shutil.copyfileobj(source, destination)
                updated.writestr(replacement_info or project_entry, payload, compress_type=zipfile.ZIP_DEFLATED)
        else:
            rar_candidates = [
                shutil.which("rar"),
                r"C:\Program Files\WinRAR\Rar.exe",
                r"C:\Program Files (x86)\WinRAR\Rar.exe",
            ]
            executable = next((item for item in rar_candidates if item and os.path.isfile(item)), None)
            if not executable:
                raise RuntimeError(tr("Để lưu JSON vào RAR/CBR, cần cài WinRAR (Rar.exe). 7-Zip chỉ đọc, không ghi RAR."))
            relative_entry = Path(project_entry.replace("\\", "/"))
            if relative_entry.is_absolute() or ".." in relative_entry.parts or ":" in project_entry:
                raise ValueError(tr("Đường dẫn JSON trong archive không an toàn."))
            staging_dir = Path(temp_dir) / "project"
            staged_json = staging_dir / relative_entry
            staged_json.parent.mkdir(parents=True, exist_ok=True)
            staged_json.write_bytes(payload)
            shutil.copy2(archive_path, temporary_archive)
            result = subprocess.run(
                [executable, "a", "-idq", "-y", str(temporary_archive), str(relative_entry)],
                cwd=staging_dir,
                capture_output=True,
                timeout=300,
            )
            if result.returncode != 0:
                raise RuntimeError(tr("WinRAR không cập nhật được archive: ") + result.stderr.decode("utf-8", errors="replace"))
        os.replace(temporary_archive, archive_path)
    return project_entry


def expand_media_paths(paths, output_dir, archive_sources=None, pdf_page_data=None):
    """Convert selected image/PDF/archive inputs into loadable raster page paths."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    expanded = []
    archive_index = 0
    pdf_index = 0

    for source in paths:
        path = Path(source)
        suffix = path.suffix.casefold()
        if suffix in IMAGE_EXTENSIONS:
            expanded.append(str(path))
        elif suffix in PDF_EXTENSIONS:
            pdf_index += 1
            target_dir = output_dir / f"pdf_{pdf_index:03d}_{path.stem}"
            target_dir.mkdir(parents=True, exist_ok=True)
            expanded.extend(_expand_pdf(str(path), target_dir, pdf_page_data))
        elif suffix in ARCHIVE_EXTENSIONS:
            archive_index += 1
            target_dir = output_dir / f"archive_{archive_index:03d}_{path.stem}"
            target_dir.mkdir(parents=True, exist_ok=True)
            expanded.extend(_expand_archive(str(path), target_dir, archive_sources))
        else:
            raise ValueError(tr("Định dạng chưa hỗ trợ: {0}").format(path.name))

    return sorted(expanded, key=_natural_key)
