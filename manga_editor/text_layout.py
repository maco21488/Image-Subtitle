"""Text layout of a text box, shared by the canvas renderer, the inline editor's mouse/caret mapping and the PDF export.

Everything works in the document's own coordinates (image pixels, origin at the top-left of the text column), so the
box that is drawn and the box that is clicked are the same thing at any zoom or rotation.
"""
from PyQt6.QtCore import QPointF, QRectF, QSizeF, Qt
from PyQt6.QtGui import QColor, QPainterPath, QPen, QTextCharFormat, QTextCursor, QTextOption, QTransform


def box_width(block):
    """Width of the text column: the box minus 2 px of padding on each side."""
    return max(1.0, float(block.rect.width()) - 4.0)


def alignment(block):
    h_align = getattr(block, "h_align", "center")
    if h_align == "right":
        return Qt.AlignmentFlag.AlignRight
    if h_align == "center":
        return Qt.AlignmentFlag.AlignCenter
    if h_align == "justify":
        return Qt.AlignmentFlag.AlignJustify
    return Qt.AlignmentFlag.AlignLeft


def configure_document(doc, block, default_font):
    """Give `doc` the font, wrapping and column width that every renderer of this box uses."""
    doc.setDocumentMargin(0)
    doc.setDefaultFont(default_font)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WordWrap)
    option.setAlignment(alignment(block))
    doc.setDefaultTextOption(option)
    width = box_width(block)
    doc.setTextWidth(width)
    doc.setPageSize(QSizeF(width, 1_000_000))


def block_transform(block):
    """Image to box-local rotation of the box (about its centre)."""
    transform = QTransform()
    center = block.rect.center()
    transform.translate(center.x(), center.y())
    transform.rotate(block.angle)
    transform.translate(-center.x(), -center.y())
    return transform


def document_dy(block, doc):
    """Vertical offset of the text column inside the box, from the box's vertical alignment."""
    height = max(1, int(block.rect.height()))
    doc_height = doc.size().height()
    v_align = getattr(block, "v_align", "center")
    if v_align == "top":
        return 0
    if v_align == "bottom":
        return max(0, height - doc_height)
    return max(0, (height - doc_height) / 2)


def document_origin(block, doc):
    """Where the document's top-left sits in the box's (unrotated) image coordinates."""
    return QPointF(block.rect.x() + 2, block.rect.y() + document_dy(block, doc))


def line_shift(natural_width, block):
    """Plain lines wider than the column are shifted so they overflow on both sides, not only to the right."""
    over = natural_width - box_width(block)
    if over <= 0:
        return 0.0
    h_align = getattr(block, "h_align", "center")
    return -over / 2 if h_align == "center" else (-over if h_align == "right" else 0.0)


def paint_document(target, doc, block, text_color=None):
    """Draw `doc` at its own origin. With `text_color` the lines are drawn one by one (plain boxes), else as rich text."""
    if text_color is None:
        doc.drawContents(target)
        return
    target.setPen(QColor(text_color))
    layout = doc.documentLayout()
    text_block = doc.begin()
    while text_block.isValid():
        origin = layout.blockBoundingRect(text_block).topLeft()
        text_layout = text_block.layout()
        for index in range(text_layout.lineCount()):
            line = text_layout.lineAt(index)
            line.draw(target, QPointF(origin.x() + line_shift(line.naturalTextWidth(), block), origin.y()))
        text_block = text_block.next()


def outlined_document(doc, color, width):
    """Copy of `doc` whose glyphs are filled and stroked in `color`: drawn under the real text it forms an outline."""
    clone = doc.clone()
    cursor = QTextCursor(clone)
    cursor.select(QTextCursor.SelectionType.Document)
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    fmt.setTextOutline(QPen(QColor(color), float(width), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    cursor.mergeCharFormat(fmt)
    return clone


def _lines(doc, block, shift_wide):
    """(text block, layout line, line origin x, line origin y, shift) for every laid-out line, top to bottom."""
    doc.documentLayout().documentSize()  # forces the layout
    layout = doc.documentLayout()
    text_block = doc.begin()
    while text_block.isValid():
        origin = layout.blockBoundingRect(text_block).topLeft()
        text_layout = text_block.layout()
        if text_layout is not None:
            for index in range(text_layout.lineCount()):
                line = text_layout.lineAt(index)
                shift = line_shift(line.naturalTextWidth(), block) if shift_wide else 0.0
                yield text_block, line, origin, shift
        text_block = text_block.next()


def document_path(doc, block, shift_wide):
    """Outline of every glyph of `doc` as one vector path, document coordinates (as `paint_document` places them)."""
    path = QPainterPath()
    for _text_block, line, origin, shift in _lines(doc, block, shift_wide):
        for run in line.glyphRuns():
            font = run.rawFont()
            for glyph, position in zip(run.glyphIndexes(), run.positions()):
                outline = font.pathForGlyph(glyph)
                outline.translate(origin.x() + shift + position.x(), origin.y() + position.y())
                path.addPath(outline)
    return path


def _cursor_x(line, position):
    value = line.cursorToX(position)
    return float(value[0] if isinstance(value, tuple) else value)


def position_at(doc, block, point, shift_wide):
    """Character position under `point` (document coordinates); outside the text it snaps to the nearest line."""
    chosen = None
    for item in _lines(doc, block, shift_wide):
        chosen = item
        text_block, line, origin, _ = item
        if point.y() < origin.y() + line.y() + line.height():
            break
    if chosen is None:
        return 0
    text_block, line, origin, shift = chosen
    return text_block.position() + int(line.xToCursor(point.x() - origin.x() - shift))


def caret_rect(doc, block, position, shift_wide):
    """Zero-width rectangle of the caret at `position`, document coordinates."""
    doc.documentLayout().documentSize()
    text_block = doc.findBlock(position)
    text_layout = text_block.layout()
    if text_layout is None or text_layout.lineCount() == 0:
        return QRectF(0.0, 0.0, 0.0, 1.0)
    relative = position - text_block.position()
    line = text_layout.lineForTextPosition(relative)
    if not line.isValid():
        line = text_layout.lineAt(text_layout.lineCount() - 1)
    origin = doc.documentLayout().blockBoundingRect(text_block).topLeft()
    shift = line_shift(line.naturalTextWidth(), block) if shift_wide else 0.0
    return QRectF(origin.x() + shift + _cursor_x(line, relative), origin.y() + line.y(), 0.0, line.height())


def selection_rects(doc, block, start, end, shift_wide):
    """Highlight rectangles of the characters in [start, end), one per line, document coordinates."""
    rects = []
    for text_block, line, origin, shift in _lines(doc, block, shift_wide):
        first = max(start, text_block.position() + line.textStart())
        last = min(end, text_block.position() + line.textStart() + line.textLength(), text_block.position() + text_block.length() - 1)
        if last <= first:
            continue
        x1 = _cursor_x(line, first - text_block.position())
        x2 = _cursor_x(line, last - text_block.position())
        rects.append(QRectF(origin.x() + shift + min(x1, x2), origin.y() + line.y(), abs(x2 - x1), line.height()))
    return rects
