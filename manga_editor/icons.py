"""Stroke-style SVG icon set for the ribbon and side panel (24x24 grid)."""
from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

ICON_COLOR = "#d4d4d4"
ICON_COLOR_CHECKED = "#ffffff"
ICON_COLOR_DISABLED = "#6e6e6e"

_ICONS = {
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l4 4v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/><path d="M8 3v5h7V3"/><rect x="8" y="13" width="8" height="6"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
    "export_image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="1.5"/><path d="M21 15l-5-5L5 21"/>',
    "export_archive": '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8M10 12h4"/>',
    "import": '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 21h16"/>',
    "add_page": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M12 11v6M9 14h6"/>',
    "delete_page": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 14h6"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
    "delete_textbox": '<rect x="3" y="5" width="18" height="14" rx="2" stroke-dasharray="3 2"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "delete_mask": '<rect x="3" y="3" width="18" height="18" rx="3"/><ellipse cx="12" cy="12" rx="6" ry="6" fill="currentColor" fill-opacity=".3"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "shift_next": '<path d="M5 12h13"/><path d="M13 7l5 5-5 5"/><path d="M21 5v14"/>',
    "shift_prev": '<path d="M19 12H6"/><path d="M11 7l-5 5 5 5"/><path d="M3 5v14"/>',
    "mirror": '<path d="M12 3v18" stroke-dasharray="2 2"/><path d="M8 7L3 12l5 5z"/><path d="M16 7l5 5-5 5z"/>',
    "flip_v": '<path d="M3 12h18" stroke-dasharray="2 2"/><path d="M7 8l5-5 5 5z"/><path d="M7 16l5 5 5-5z"/>',
    "textbox": '<rect x="3" y="5" width="18" height="14" rx="2" stroke-dasharray="3 2"/><path d="M8 10h8M12 10v5"/>',
    "mask": '<rect x="3" y="3" width="18" height="18" rx="3"/><ellipse cx="12" cy="12" rx="5" ry="5" fill="currentColor" fill-opacity=".45"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5M8 11h6M11 8v6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5M8 11h6"/>',
    "zoom_fit": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "move_both": '<path d="M12 3v18M3 12h18"/><path d="M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "move_mask": '<ellipse cx="12" cy="12" rx="8" ry="6" fill="currentColor" fill-opacity=".25"/><path d="M12 8v8M8 12h8"/>',
    "move_textbox": '<rect x="4" y="6" width="16" height="12" rx="1" stroke-dasharray="3 2"/><path d="M9 12h6M12 9v6"/>',
    "ocr": '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M8 9h8M8 12h8M8 15h5"/>',
    "ocr_all": '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><rect x="8" y="8" width="3" height="3"/><rect x="13" y="8" width="3" height="3"/><rect x="8" y="13" width="3" height="3"/><rect x="13" y="13" width="3" height="3"/>',
    "pdf": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8 13h8M8 16h6"/>',
    "select_region": '<path d="M12 3v4M12 17v4M3 12h4M17 12h4"/><circle cx="12" cy="12" r="3"/>',
    "rect": '<rect x="4" y="6" width="16" height="12" rx="1" stroke-dasharray="3 2"/>',
    "lasso": '<path d="M12 4c5 0 9 2.2 9 5s-4 5-9 5-9-2.2-9-5 4-5 9-5z" stroke-dasharray="3 2"/><path d="M8 14c-1 2 0 5 3 6"/>',
    "split": '<rect x="3" y="5" width="18" height="14" rx="1"/><path d="M12 5v14" stroke-dasharray="2 2"/>',
    "merge": '<rect x="3" y="3" width="10" height="8" rx="1"/><rect x="11" y="13" width="10" height="8" rx="1"/><path d="M8 11v2h6"/>',
    "translate": '<path d="M4 5h9M8.5 3v2M6 5c0 4 3 7 6 8M12 5c0 3-3 7-7 9"/><path d="M13 20l4-9 4 9M14.5 17h5"/>',
    "pages": '<rect x="5" y="3" width="10" height="14" rx="1"/><path d="M9 7h8a2 2 0 0 1 2 2v12H9a2 2 0 0 1-2-2"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    "direction": '<path d="M4 8h14M14 4l4 4-4 4"/><path d="M20 16H6M10 12l-4 4 4 4"/>',
    "cloud": '<path d="M7 18a4 4 0 0 1-.5-7.97A6 6 0 0 1 18 9.5 4.5 4.5 0 0 1 17.5 18z"/>',
    "computer": '<rect x="3" y="4" width="18" height="12" rx="1"/><path d="M8 20h8M12 16v4"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-1 1.5-2s0-2 1.5-2h2a3 3 0 0 0 3-3c0-5-4-11-8-11z"/><circle cx="8" cy="11" r="1"/><circle cx="12" cy="7.5" r="1"/><circle cx="16" cy="11" r="1"/>',
    "case": '<path d="M3 18L8 5l5 13M5 14h6"/><circle cx="18" cy="15" r="3"/><path d="M21 12v6"/>',
    "columns": '<rect x="3" y="4" width="18" height="16" rx="1"/><path d="M9 4v16M15 4v16"/>',
    "check": '<path d="M5 12l5 5 9-10"/>',
    "apply": '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>',
    "brush": '<path d="M18 3l3 3-9 9-3-3z"/><path d="M9 12c-3 0-4 2-4 4s-1 3-2 3c3 1 7 0 7-4"/>',
    "pen": '<path d="M12 19l7-7 3 3-7 7z"/><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18z"/><path d="M2 2l7.6 7.6"/><circle cx="11" cy="11" r="2"/>',
    "eraser": '<path d="M8 20h12"/><path d="M4 15l9-9 6 6-7 7H8z"/>',
    "resize": '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    "contour": '<path d="M4 15c0-6 4-10 10-10 3 0 6 2 6 5 0 5-5 9-11 9-3 0-5-1-5-4z" stroke-dasharray="3 2"/><path d="M9 12l2 2 4-4"/>',
    "edit_mask": '<path d="M4 20l4-1 11-11-3-3L5 16z"/><path d="M14 6l3 3"/>',
    "vertical_text": '<path d="M8 4v14M5 15l3 3 3-3"/><path d="M15 6h5M17.5 6v10"/>',
    "properties": '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/>',
    "chevron_right": '<path d="M9 6l6 6-6 6"/>',
    "chevron_left": '<path d="M15 6l-6 6 6 6"/>',
    "chevron_down": '<path d="M6 9l6 6 6-6"/>',
    "chevron_up": '<path d="M6 15l6-6 6 6"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.8.4-1 1-1 1.7M12 17h.01"/>',
    "bring_front": '<rect x="3" y="3" width="11" height="11" rx="1"/><rect x="10" y="10" width="11" height="11" rx="1" fill="currentColor" fill-opacity=".35"/>',
    "send_back": '<rect x="10" y="10" width="11" height="11" rx="1"/><rect x="3" y="3" width="11" height="11" rx="1" fill="currentColor" fill-opacity=".35"/>',
    "bring_forward": '<rect x="5" y="11" width="14" height="9" rx="1"/><path d="M12 8V3M9.5 5.5L12 3l2.5 2.5"/>',
    "send_backward": '<rect x="5" y="4" width="14" height="9" rx="1"/><path d="M12 16v5M9.5 18.5L12 21l2.5-2.5"/>',
    "align_left": '<path d="M4 3v18"/><rect x="7" y="6" width="12" height="4" rx="1"/><rect x="7" y="14" width="8" height="4" rx="1"/>',
    "align_hcenter": '<path d="M12 3v18"/><rect x="5" y="6" width="14" height="4" rx="1"/><rect x="7" y="14" width="10" height="4" rx="1"/>',
    "align_right": '<path d="M20 3v18"/><rect x="5" y="6" width="12" height="4" rx="1"/><rect x="9" y="14" width="8" height="4" rx="1"/>',
    "align_top": '<path d="M3 4h18"/><rect x="6" y="7" width="4" height="12" rx="1"/><rect x="14" y="7" width="4" height="8" rx="1"/>',
    "align_vcenter": '<path d="M3 12h18"/><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="7" width="4" height="10" rx="1"/>',
    "align_bottom": '<path d="M3 20h18"/><rect x="6" y="5" width="4" height="12" rx="1"/><rect x="14" y="9" width="4" height="8" rx="1"/>',
    "distribute_h": '<path d="M4 3v18M20 3v18"/><rect x="9" y="7" width="6" height="10" rx="1"/>',
    "distribute_v": '<path d="M3 4h18M3 20h18"/><rect x="7" y="9" width="10" height="6" rx="1"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "rotate_cw": '<path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/>',
    "view_webtoon": '<rect x="7" y="3" width="10" height="7" rx="1"/><rect x="7" y="14" width="10" height="7" rx="1"/><path d="M12 11v2"/>',
    "view_single": '<rect x="7" y="3" width="10" height="18" rx="1"/>',
    "view_double": '<rect x="3" y="4" width="8" height="16" rx="1"/><rect x="13" y="4" width="8" height="16" rx="1"/>',
    "read_rtl": '<path d="M20 12H4"/><path d="M10 6l-6 6 6 6"/>',
    "read_ltr": '<path d="M4 12h16"/><path d="M14 6l6 6-6 6"/>',
    "fit_width": '<path d="M4 6v12M20 6v12M7 12h10"/><path d="M10 9l-3 3 3 3M14 9l3 3-3 3"/>',
    "fit_height": '<path d="M6 4h12M6 20h12M12 7v10"/><path d="M9 10l3-3 3 3M9 14l3 3 3-3"/>',
    "rotate_ccw": '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
    "rotate_all_ccw": '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "rotate_all": '<path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "rotate_reset": '<path d="M4 12a8 8 0 1 0 2.5-5.8"/><path d="M4 4v5h5"/><path d="M12 8v4l3 2"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5"/>',
    "replace": '<rect x="3" y="4" width="8" height="6" rx="1"/><rect x="13" y="14" width="8" height="6" rx="1"/><path d="M14 7h5M17 4l3 3-3 3M10 17H5M7 14l-3 3 3 3"/>',
    "font": '<path d="M5 19L12 4l7 15M8 14h8"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    "sync": '<path d="M4 12a8 8 0 0 1 14-5l2 2M20 12a8 8 0 0 1-14 5l-2-2"/><path d="M20 4v5h-5M4 20v-5h5"/>',
    "exit": '<path d="M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h5"/><path d="M15 8l4 4-4 4M19 12H9"/>',
    "select_all": '<rect x="4" y="4" width="16" height="16" rx="2" stroke-dasharray="3 2"/><path d="M8 12l3 3 5-6"/>',
    "save_as": '<path d="M5 3h11l4 4v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/><path d="M8 3v5h7V3"/><path d="M12 13v6M9 16h6"/>',
    "spellcheck": '<path d="M3 17L7 6l4 11M4.5 13h5"/><path d="M13 14l3 3 6-7"/>',
    "droplet": '<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
    "bucket": '<path d="M6 11l6-6 7 7-6 6a2 2 0 0 1-2.8 0L6 13.8a2 2 0 0 1 0-2.8z"/><path d="M12 5L9 2"/><path d="M6 11h13"/><path d="M20.5 15c1 1.5 1.5 2.5 1.5 3.2a1.5 1.5 0 0 1-3 0c0-.7.5-1.7 1.5-3.2z"/>',
    "auto_style": '<path d="M12 3l1.8 4.6L18 6l-1.6 4.4L21 12l-4.6 1.6L18 18l-4.2-1.6L12 21l-1.8-4.6L6 18l1.6-4.4L3 12l4.6-1.6L6 6l4.2 1.6z"/>',
}

_cache = {}


def icon_names():
    return sorted(_ICONS)


def _render(name, color, size):
    body = _ICONS[name].replace("currentColor", color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    scale = 2  # render at 2x so icons stay sharp on high-DPI screens
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return pixmap


def icon(name, size=20):
    """Return a QIcon with normal, checked and disabled states."""
    key = (name, size)
    cached = _cache.get(key)
    if cached is not None:
        return cached
    if name not in _ICONS:
        raise KeyError(f"Unknown icon: {name}")
    result = QIcon()
    normal = _render(name, ICON_COLOR, size)
    checked = _render(name, ICON_COLOR_CHECKED, size)
    disabled = _render(name, ICON_COLOR_DISABLED, size)
    result.addPixmap(normal, QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(normal, QIcon.Mode.Active, QIcon.State.Off)
    result.addPixmap(checked, QIcon.Mode.Normal, QIcon.State.On)
    result.addPixmap(checked, QIcon.Mode.Active, QIcon.State.On)
    result.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.Off)
    result.addPixmap(disabled, QIcon.Mode.Disabled, QIcon.State.On)
    _cache[key] = result
    return result


def text_color_icon(color, size=20):
    """Excel-style 'A' glyph with a colored bar underneath."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(int(size * scale * 0.62))
    painter.setFont(font)
    painter.setPen(QColor(ICON_COLOR))
    painter.drawText(0, 0, size * scale, int(size * scale * 0.78), Qt.AlignmentFlag.AlignCenter, "A")
    painter.setPen(QColor("#8a8a8a"))
    painter.setBrush(QColor(color))
    painter.drawRect(
        int(size * scale * 0.16), int(size * scale * 0.82),
        int(size * scale * 0.68), int(size * scale * 0.14),
    )
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def _align_pixmap(kind, color):
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.setPen(QColor(color))
    if kind in ("left", "center", "right", "justify"):
        widths = [10, 10, 10, 10] if kind == "justify" else [9, 7, 10, 6]
        for y, w in zip((3, 6, 9, 12), widths):
            if kind in ("left", "justify"):
                x1 = 2
            elif kind == "center":
                x1 = (16 - w) // 2
            else:
                x1 = 14 - w
            p.drawLine(x1, y, x1 + w, y)
    else:  # vertical alignment: a text box with a marker bar
        p.drawRect(3, 2, 10, 12)
        y = {"top": 4, "middle": 8}.get(kind, 12)
        p.drawLine(4, y, 12, y)
    p.end()
    return pix


def align_icon(kind):
    """Text alignment icon: left/center/right/justify or top/middle/bottom."""
    result = QIcon()
    result.addPixmap(_align_pixmap(kind, ICON_COLOR), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(_align_pixmap(kind, ICON_COLOR_CHECKED), QIcon.Mode.Normal, QIcon.State.On)
    return result
