"""Vector PDF export and printing of the pages as the editor shows them.

The page picture is raster; masks and text are drawn through the same renderer as the canvas but with
`app._vector_scale` set, so text, text outlines and shapes reach the PDF/printer as vector graphics (only the glow
stays a high-resolution raster under the text). Logical units are image pixels, as on the canvas.

`run_job` lays the pages out on sheets (paper size, orientation, margins, scaling, several pages per sheet) and paints
them on any paged device: a `QPdfWriter`, a `QPrinter`, or the preview widget's printer, so what is previewed is what
is printed.
"""

from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PyQt6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter

from .image_io import load_pixmap, oriented_image_size

PDF_RESOLUTION = 600  # dots per inch of the PDF's own coordinate system; page size is set in inches below
MM_PER_INCH = 25.4
GRIDS = {1: (1, 1), 2: (2, 1), 4: (2, 2)}  # pages per sheet -> (columns, rows)


@dataclass
class OutputOptions:
    show_masks: bool = True
    show_text: bool = True
    paper: Optional[QPageSize] = None  # None: the printer's own paper, or (PDF) a page as large as the picture
    orientation: str = "auto"  # auto | portrait | landscape
    margin_mm: float = 5.0
    scale_mode: str = "fit"  # fit | fill | actual | percent | size
    percent: float = 100.0  # of the actual size
    width_mm: float = 0.0  # printed size of the picture for scale_mode "size"; 0 leaves that side to the picture's ratio
    height_mm: float = 0.0
    size_fit: str = "fit"  # with both sides given: fit (keep the ratio) | stretch (fill both)
    dpi: int = 150  # resolution of the picture on paper for actual size, percent and PDF pages sized by the picture
    max_image_dpi: int = 0  # 0 keeps the picture at full resolution
    align: str = "center"  # center | topleft
    per_sheet: int = 1  # 1, 2 or 4
    rtl: bool = False  # right-to-left reading order when several pages share a sheet
    gap_mm: float = 4.0
    copies: int = 1
    collate: bool = True
    duplex: str = "none"  # none | long | short
    grayscale: bool = False


def page_pixmap(app, path):
    """The page as shown on screen (inpaint layers and edits included); virtual blank pages are white sheets."""
    if app._is_blank_project_page(path):
        return app._build_blank_page_pixmap()
    return load_pixmap(path)


def paint_page(app, painter, path, blocks, scale, show_masks=True, show_text=True, max_ppi=0, device_dpi=None, scale_y=None):
    """Paint one page onto `painter` (origin at its top-left) at `scale` device dots per image pixel (`scale_y` when stretched).

    With `max_ppi` the picture is reduced when it would print finer than that many pixels per inch.
    """
    pixmap = page_pixmap(app, path)
    if pixmap.isNull():
        return False
    scale_y = scale if scale_y is None else scale_y
    saved = (app.ocr_blocks, app.pixmap, app.image_path, app._inpaint_cache, app._vector_scale)
    app.ocr_blocks, app.pixmap, app.image_path, app._inpaint_cache = blocks, pixmap, path, None
    app._vector_scale = max(scale, scale_y)
    painter.save()
    try:
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        painter.scale(scale, scale_y)
        picture = pixmap
        if max_ppi and device_dpi:
            keep_x = min(1.0, max_ppi * scale / device_dpi)
            keep_y = min(1.0, max_ppi * scale_y / device_dpi)
            if min(keep_x, keep_y) < 1 / 1.05:
                picture = pixmap.scaled(
                    max(1, round(pixmap.width() * keep_x)), max(1, round(pixmap.height() * keep_y)),
                    Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
                )
        painter.drawPixmap(QRectF(0, 0, pixmap.width(), pixmap.height()), picture, QRectF(picture.rect()))
        drawn_masks = set()
        for block in blocks:
            if show_masks:
                app._draw_block_mask(painter, block, drawn_masks)
            if show_text:
                app._draw_text_block(painter, block, show_selection=False)
    finally:
        painter.restore()
        app.ocr_blocks, app.pixmap, app.image_path, app._inpaint_cache, app._vector_scale = saved
    return True


def page_size(app, path):
    if app._is_blank_project_page(path):
        return page_pixmap(app, path).size()
    return oriented_image_size(path)


def cell_rects(sheet, per_sheet, rtl, gap):
    """The areas pages go into on a sheet, in reading order (right to left within a row when `rtl`)."""
    cols, rows = GRIDS[per_sheet]
    width = (sheet.width() - gap * (cols - 1)) / cols
    height = (sheet.height() - gap * (rows - 1)) / rows
    cells = []
    for row in range(rows):
        for column in range(cols):
            shown = cols - 1 - column if rtl else column
            cells.append(QRectF(sheet.x() + shown * (width + gap), sheet.y() + row * (height + gap), width, height))
    return cells


def target_scales(size, opts, device_dpi):
    """(sx, sy) device dots per image pixel for the printed size in `opts`, or None when no size was entered."""
    width, height = float(size.width()), float(size.height())
    want_w = max(0.0, opts.width_mm) / MM_PER_INCH * device_dpi
    want_h = max(0.0, opts.height_mm) / MM_PER_INCH * device_dpi
    if want_w > 0 and want_h > 0:
        sx, sy = want_w / width, want_h / height
        return (sx, sy) if opts.size_fit == "stretch" else (min(sx, sy),) * 2
    if want_w > 0:
        return (want_w / width,) * 2
    if want_h > 0:
        return (want_h / height,) * 2
    return None


def printed_size(size, opts):
    """((width mm, height mm), (dpi across, dpi down)) of a page of `size` pixels in the "size" mode, or None without a size."""
    scales = target_scales(size, opts, MM_PER_INCH)  # at 25.4 dots per inch one dot is one millimetre
    if scales is None:
        return None
    sx, sy = scales
    return (size.width() * sx, size.height() * sy), (MM_PER_INCH / sx, MM_PER_INCH / sy)


def placement_xy(size, cell, opts, device_dpi, mode=None):
    """(sx, sy, top-left) of a page of `size` pixels inside `cell`; sx and sy are device dots per image pixel."""
    width, height = float(size.width()), float(size.height())
    mode = mode or opts.scale_mode
    actual = device_dpi / max(1.0, float(opts.dpi))
    scales = target_scales(size, opts, device_dpi) if mode == "size" else None
    if scales is not None:
        sx, sy = scales
    else:
        if mode == "fill":
            scale = max(cell.width() / width, cell.height() / height)
        elif mode == "actual":
            scale = actual
        elif mode == "percent":
            scale = actual * opts.percent / 100.0
        else:
            scale = min(cell.width() / width, cell.height() / height)
        sx = sy = scale
    if opts.align == "topleft":
        return sx, sy, QPointF(cell.x(), cell.y())
    return sx, sy, QPointF(cell.x() + (cell.width() - width * sx) / 2, cell.y() + (cell.height() - height * sy) / 2)


def placement(size, cell, opts, device_dpi, mode=None):
    """(scale, top-left) of a page of `size` pixels inside `cell`; scale is device dots per image pixel."""
    sx, _sy, origin = placement_xy(size, cell, opts, device_dpi, mode)
    return sx, origin


def sheet_orientation(opts, sizes):
    """Paper orientation for the pages of one sheet."""
    if opts.orientation == "portrait":
        return QPageLayout.Orientation.Portrait
    if opts.orientation == "landscape":
        return QPageLayout.Orientation.Landscape
    cols, rows = GRIDS[opts.per_sheet]
    width = sum(size.width() for size in sizes) / len(sizes)
    height = sum(size.height() for size in sizes) / len(sizes)
    return QPageLayout.Orientation.Landscape if cols * width > rows * height else QPageLayout.Orientation.Portrait


def configure_printer(printer, opts):
    """Apply the paper and printing options to a QPrinter (the layout of each sheet is done by `run_job`)."""
    from PyQt6.QtPrintSupport import QPrinter

    printer.setFullPage(True)  # coordinates start at the paper's corner; margins are applied by the layout
    if opts.paper is not None:
        printer.setPageSize(opts.paper)
    printer.setCopyCount(max(1, int(opts.copies)))
    printer.setCollateCopies(bool(opts.collate))
    printer.setDuplex({
        "long": QPrinter.DuplexMode.DuplexLongSide, "short": QPrinter.DuplexMode.DuplexShortSide,
    }.get(opts.duplex, QPrinter.DuplexMode.DuplexNone))
    printer.setColorMode(QPrinter.ColorMode.GrayScale if opts.grayscale else QPrinter.ColorMode.Color)


def run_job(app, pages, device, opts, progress=None, by_image=False):
    """Paint `pages` ([(image path, blocks)]) on `device` sheet by sheet; returns how many pages were painted.

    `by_image` sizes every PDF page like its picture at `opts.dpi` instead of using a fixed paper.
    `progress(done_sheets, total_sheets)` may return False to stop.
    """
    per_sheet = 1 if by_image else opts.per_sheet
    groups = [pages[i:i + per_sheet] for i in range(0, len(pages), per_sheet)]
    layout_opts = opts if per_sheet == opts.per_sheet else _with(opts, per_sheet=per_sheet)
    painter = None
    painted = 0
    try:
        for index, group in enumerate(groups):
            if progress is not None and progress(index, len(groups)) is False:
                break
            sizes = [page_size(app, path) for path, _ in group]
            if any(not size.isValid() or size.isEmpty() for size in sizes):
                continue
            if by_image:
                device.setPageLayout(QPageLayout(
                    QPageSize(QSizeF(sizes[0].width() / opts.dpi, sizes[0].height() / opts.dpi), QPageSize.Unit.Inch),
                    QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0),
                ))
            else:
                device.setPageOrientation(sheet_orientation(layout_opts, sizes))
            if painter is None:
                painter = QPainter()
                if not painter.begin(device):
                    return 0
            else:
                device.newPage()
            resolution = device.resolution()
            sheet = QRectF(device.pageLayout().fullRectPixels(resolution))
            if not by_image:
                margin = opts.margin_mm / MM_PER_INCH * resolution
                sheet = sheet.adjusted(margin, margin, -margin, -margin)
            cells = cell_rects(sheet, per_sheet, opts.rtl, opts.gap_mm / MM_PER_INCH * resolution)
            for (path, blocks), size, cell in zip(group, sizes, cells):
                scale, scale_y, origin = placement_xy(size, cell, opts, resolution, "actual" if by_image else None)
                painter.save()
                painter.setClipRect(cell)
                painter.translate(origin)
                if paint_page(
                    app, painter, path, blocks, scale, opts.show_masks, opts.show_text, opts.max_image_dpi, resolution, scale_y,
                ):
                    painted += 1
                painter.restore()
    finally:
        if painter is not None and painter.isActive():
            painter.end()
    return painted


def _with(opts, **changes):
    values = dict(vars(opts))
    values.update(changes)
    return OutputOptions(**values)


def export_pdf(app, pages, out_path, opts, progress=None):
    """Write `pages` as a vector PDF: on `opts.paper` sheets, or (no paper) pages as large as their pictures."""
    writer = QPdfWriter(out_path)
    writer.setResolution(PDF_RESOLUTION)
    writer.setCreator("AI Manga Editor")
    writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    if opts.paper is not None:
        writer.setPageSize(opts.paper)
    return run_job(app, pages, writer, opts, progress, by_image=opts.paper is None)


def print_pages(app, pages, printer, opts, progress=None):
    """Print `pages` on `printer` (a QPrinter) with the paper, layout and printer options in `opts`."""
    configure_printer(printer, opts)
    return run_job(app, pages, printer, opts, progress)
