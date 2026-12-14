"""How a text box is drawn, shared by the editor canvas and the Reader so a box looks the same in both.

Everything is laid out in image pixels; the caller scales the painter to the zoom. Needs no OpenCV, so the Reader build can use it.
"""
import math
import time

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QTextDocument,
    QTransform,
)

from . import text_fx, text_layout
from .builtin_fonts import default_font_family

DOCUMENT_CACHE_LIMIT = 512
EFFECT_CACHE_LIMIT = 256
_UNSUPPORTED_FONTS = {"Fixedsys", "MS Sans Serif", "MS Serif", "Small Fonts", "Terminal", "System"}
_families = (0.0, frozenset())


def _installed_families():
    """Installed font families; listing them is slow and this runs for every box on every paint, so it is kept for a second."""
    global _families
    now = time.monotonic()
    if now - _families[0] > 1.0:
        _families = (now, frozenset(QFontDatabase.families()))
    return _families[1]


def refresh_installed_families():
    """Forget the cached font list, e.g. right after the user imported a font."""
    global _families
    _families = (0.0, frozenset())


def raster_scale(zoom, exact=False):
    """Resolution of the cached glow/outline rasters.

    Coarse eighth-octave steps while the zoom is changing, so text does not rebuild on every tick; `exact` once it has
    settled, so the raster is drawn 1:1 on screen and stays sharp.
    """
    zoom = max(0.25, min(4.0, float(zoom)))
    if exact:
        return zoom
    return 2.0 ** (round(math.log2(zoom) * 8) / 8)


class BlockTextRenderer:
    """Mixin: the owner provides `zoom_factor`, `display_lang_index`, `_vector_scale`, and may override the hooks below."""

    # ── hooks the editor and the Reader override ────────────────────────────────

    def _raster_scale(self):
        """Pixels per image pixel of the cached rasters: the screen's own, so they are drawn 1:1 and stay sharp."""
        if self._vector_scale:
            return raster_scale(self._vector_scale)
        state = self.__dict__
        ratio = state.get("_device_ratio", 1.0)
        return raster_scale(self.zoom_factor * ratio, exact=state.get("_exact_raster", False))

    @staticmethod
    def _draw_raster(painter, pos, image, scale):
        """Draw a cached raster built at `scale` pixels per image pixel at its image-space position `pos`.

        Drawn 1:1 on whole device pixels when the painter allows it, so the glyph edges are not resampled.
        """
        device = painter.deviceTransform()
        plain = (QTransform.TransformationType.TxNone, QTransform.TransformationType.TxTranslate, QTransform.TransformationType.TxScale)
        if device.type() in plain and abs(device.m11() - scale) < 1e-3 and abs(device.m22() - scale) < 1e-3:
            inverse, invertible = device.inverted()
            if invertible:
                mapped = device.map(pos)
                pos = inverse.map(QPointF(round(mapped.x()), round(mapped.y())))
        painter.drawImage(QRectF(pos.x(), pos.y(), image.width() / scale, image.height() / scale), image)

    def _inline_document(self, block):
        """(document, rich, cache key) of a box being typed in, or None."""
        return None

    def _block_is_vertical(self, block):
        return bool(block.get_vertical_text(self.display_lang_index))

    # ── fonts ───────────────────────────────────────────────────────────────────

    def _effective_font_family(self, family):
        requested = (family or "").strip()
        if not requested or requested in _UNSUPPORTED_FONTS or requested not in _installed_families():
            return default_font_family()
        return requested

    def _make_block_font(self, block):
        font = QFont(self._effective_font_family(block.font_family), int(block.get_font_size(self.display_lang_index) or 12))
        font.setBold(bool(getattr(block, "font_bold", False)))
        font.setItalic(bool(getattr(block, "font_italic", False)))
        font.setUnderline(bool(getattr(block, "font_underline", False)))
        return font

    # ── geometry ────────────────────────────────────────────────────────────────

    def _block_transform(self, block):
        transform = QTransform()
        center = block.rect.center()
        transform.translate(center.x(), center.y())
        transform.rotate(block.angle)
        transform.translate(-center.x(), -center.y())
        return transform

    def _block_perspective_quad(self, block, apply_rotation=False):
        rect = QRectF(block.rect)
        w = max(1e-6, rect.width())
        h = max(1e-6, rect.height())
        raw = getattr(block, "perspective_corners", [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])
        pts = []
        for idx in range(4):
            try:
                nx = float(raw[idx][0])
                ny = float(raw[idx][1])
            except Exception:
                nx, ny = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))[idx]
            pts.append(QPointF(rect.left() + nx * w, rect.top() + ny * h))
        if apply_rotation and float(getattr(block, "angle", 0.0)) != 0.0:
            tf = self._block_transform(block)
            pts = [tf.map(p) for p in pts]
        return pts

    def _create_mask_path(self, block):
        """Create a QPainterPath from block's mask regions.

        Prefer polygon masks (`mask_polygons`) when present. Only fall back to
        `mask_rects` when polygons are absent. This ensures polygon-based
        clipping behaves as expected and avoids accidental use of rects.
        """
        path = QPainterPath()

        # If polygon masks exist, use them exclusively (preferred)
        if getattr(block, "mask_polygons", None):
            for polygon in block.mask_polygons:
                if isinstance(polygon, list) and len(polygon) >= 3:
                    points = [QPointF(float(pt[0]), float(pt[1])) for pt in polygon]
                    poly_path = QPainterPath()
                    poly_path.moveTo(points[0])
                    for pt in points[1:]:
                        poly_path.lineTo(pt)
                    poly_path.closeSubpath()
                    path.addPath(poly_path)
            return path

        # No polygons, fall back to rect masks if any
        if getattr(block, "mask_rects", None):
            for rect_data in block.mask_rects:
                if len(rect_data) == 4:
                    x, y, w, h = rect_data
                    path.addRect(QRectF(float(x), float(y), float(w), float(h)))

        return path

    # ── one box ─────────────────────────────────────────────────────────────────

    def _begin_block_layer(self, painter, block, draw_content=True):
        """Save the painter, then clip by the box's render mode, rotate about its centre and fill its background.

        The caller draws the text and restores the painter.
        """
        # Mode 1: only show text OUTSIDE the mask polygon; mode 2: only INSIDE it (like a layer mask).
        clip_path = None
        if block.text_render_mode == 1:
            if block.mask_polygons and len(block.mask_polygons) > 0:
                clip_path = QPainterPath()
                clip_path.addRect(block.rect)
                # Polygons added with the OddEven rule make holes
                for polygon in block.mask_polygons:
                    if len(polygon) >= 3:
                        points = [QPointF(pt[0], pt[1]) for pt in polygon]
                        poly_path = QPainterPath()
                        poly_path.moveTo(points[0])
                        for pt in points[1:]:
                            poly_path.lineTo(pt)
                        poly_path.closeSubpath()
                        clip_path.addPath(poly_path)
                clip_path.setFillRule(Qt.FillRule.OddEvenFill)
        elif block.text_render_mode == 2:
            if block.mask_polygons and len(block.mask_polygons) > 0:
                clip_path = self._create_mask_path(block)
        if not draw_content:
            clip_path = None

        painter.save()

        # Apply clipping before transforms so clip is defined in image coordinates
        if clip_path:
            painter.setClipPath(clip_path)
        else:
            # If mode wants outside-mask and polygons are absent, build holes from rects
            if draw_content and block.text_render_mode == 1 and (not getattr(block, "mask_polygons", None)) and getattr(block, "mask_rects", None):
                hole_path = QPainterPath()
                hole_path.addRect(block.rect)
                for mr in block.mask_rects:
                    try:
                        mx, my, mw, mh = float(mr[0]), float(mr[1]), float(mr[2]), float(mr[3])
                        hole_path.addRect(QRectF(mx, my, mw, mh))
                    except Exception:
                        pass
                hole_path.setFillRule(Qt.FillRule.OddEvenFill)
                painter.setClipPath(hole_path)

        center = block.rect.center()
        painter.translate(center)
        painter.rotate(block.angle)
        painter.translate(-center)
        if draw_content and not block.background_transparent:
            bg_color = QColor(block.background_color)
            bg_color.setAlphaF(block.background_opacity)
            painter.setBrush(QBrush(bg_color))
            painter.setPen(Qt.PenStyle.NoPen)
            if block.shape == "rectangle":
                painter.drawRect(block.rect)
            elif block.shape == "rounded_rectangle":
                painter.drawRoundedRect(block.rect, block.corner_radius, block.corner_radius)
            elif block.shape == "ellipse":
                painter.drawEllipse(block.rect)

    def _draw_block_text(self, painter, block):
        """Pick the renderer for the box's text: the inline editor's document, rich text, a plain document, or the path renderer."""
        html = block.html_text.get(self.display_lang_index) if hasattr(block, 'html_text') else None
        editing = self._inline_document(block)
        # Warp and perspective are applied to the text outline, so they take over from the document renderers.
        # A box being edited is shown in the plain layout, so what is clicked is what is seen.
        warped = editing is None and (
            getattr(block, "warp_type", "none") not in ("none", "", None)
            or bool(getattr(block, "perspective_enabled", False))
        )
        vertical = editing is None and self._block_is_vertical(block)
        if editing is not None:
            doc, rich, key = editing
            self._draw_document_text(painter, block, doc, ("edit", *key), None if rich else block.text_color)
        elif html and not warped and not vertical:
            self._draw_rich_text_content(painter, block, html)
        else:
            text = self._display_text_for_block(block)
            if not vertical and not warped:
                self._draw_plain_text_content(painter, block, text)
            else:
                self._draw_effect_text(painter, block, text, vertical)

    # ── documents ───────────────────────────────────────────────────────────────

    def _build_rich_text_doc(self, block, html):
        """Build a QTextDocument from HTML content, sized to fit the block rect."""
        doc = QTextDocument()
        doc.setHtml(html)
        # Qt's HTML only names the alignment of some paragraphs; the rest follow the box, as in the editor.
        text_layout.configure_document(doc, block, self._make_block_font(block))
        return doc

    def _build_plain_text_doc(self, block, text):
        """Build a QTextDocument from plain text using the same wrapping as the inline editor."""
        doc = QTextDocument()
        doc.setPlainText(text)
        text_layout.configure_document(doc, block, self._make_block_font(block))
        return doc

    def _cache_holder(self):
        return self.__dict__.get("_cache_owner", self)

    def _cached_document(self, kind, source, block):
        """Layout depends only on the text, font, column width and alignment, so a box is laid out once, not on every paint."""
        holder = self._cache_holder()
        cache = holder.__dict__.get("_document_cache")
        if cache is None:
            cache = holder._document_cache = {}
        key = (
            kind, source, self._make_block_font(block).toString(), text_layout.box_width(block),
            getattr(block, "h_align", "center"),
        )
        doc = cache.get(key)
        if doc is None:
            if len(cache) >= DOCUMENT_CACHE_LIMIT:
                cache.clear()
            build = self._build_plain_text_doc if kind == "plain" else self._build_rich_text_doc
            doc = cache[key] = build(block, source)
        return doc

    def _draw_plain_text_content(self, painter, block, text):
        """Render plain text through QTextDocument so it matches the inline editor layout."""
        doc = self._cached_document("plain", text, block)
        self._draw_document_text(painter, block, doc, ("plain", text), block.text_color)

    def _draw_rich_text_content(self, painter, block, html):
        doc = self._cached_document("rich", html, block)
        self._draw_document_text(painter, block, doc, ("rich", html), None)

    def _draw_document_text(self, painter, block, doc, source, text_color):
        """Draw a text document; outline/glow are baked into one cached raster instead of redrawn per paint.

        When rendering for PDF/print (`_vector_scale` set) the text and its outline stay vector; only the glow is a raster.
        """
        r = block.rect
        w = max(1, int(r.width()))
        h = max(1, int(r.height()))
        doc_height = doc.size().height()
        h_align = getattr(block, "h_align", "center")
        avail = text_layout.box_width(block)
        dy = text_layout.document_dy(block, doc)

        glow = max(1, int(block.glow_thickness)) if block.has_glow else 0
        outline = max(1, int(block.outline_thickness)) if block.has_outline else 0
        vector = self._vector_scale
        opacity = max(0.0, min(1.0, float(getattr(block, "text_opacity", 1.0))))
        if not (glow or outline):
            painter.save()
            painter.setOpacity(painter.opacity() * opacity)
            painter.translate(r.x() + 2, r.y() + dy)
            text_layout.paint_document(painter, doc, block, text_color)
            painter.restore()
            return

        scale = self._raster_scale()
        pad = glow * 2 + outline + 4
        # Room for text that overflows the box, which would otherwise be cut at the raster edge.
        extra_w = int(math.ceil(max(0.0, doc.idealWidth() - avail)))
        extra_h = int(math.ceil(max(0.0, doc_height - h)))
        xpad = pad + extra_w

        def render_text():
            text_img = QImage(
                int(math.ceil((w + xpad * 2) * scale)), int(math.ceil((h + extra_h + pad * 2) * scale)),
                QImage.Format.Format_ARGB32_Premultiplied,
            )
            text_img.fill(Qt.GlobalColor.transparent)
            tp = QPainter(text_img)
            tp.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
            tp.scale(scale, scale)
            tp.translate(xpad + 2, pad + dy)
            text_layout.paint_document(tp, doc, block, text_color)
            tp.end()
            return text_img

        if vector:
            if glow:
                glow_img = text_fx.glow_layer(render_text(), glow * scale, outline * scale, block.glow_color, opacity)
                glow_img.setDevicePixelRatio(scale)
                painter.drawImage(QPointF(r.x() - xpad, r.y() - pad), glow_img)
            painter.save()
            painter.translate(r.x() + 2, r.y() + dy)
            if outline and opacity < 1.0:
                self._stroke_outside(
                    painter, text_layout.document_path(doc, block, text_color is not None), block.outline_color, outline,
                )
            elif outline:
                text_layout.paint_document(
                    painter, text_layout.outlined_document(doc, block.outline_color, outline), block, block.outline_color,
                )
            painter.setOpacity(painter.opacity() * opacity)
            text_layout.paint_document(painter, doc, block, text_color)
            painter.restore()
            return

        key = (
            "doc-fx", *source, self._make_block_font(block).toString(), w, h,
            h_align, round(float(dy), 1), glow, outline, extra_w, extra_h,
            QColor(block.glow_color).rgba(), QColor(block.outline_color).rgba(),
            QColor(text_color).rgba() if text_color is not None else 0, scale, opacity,
        )

        def build():
            result = text_fx.effect_layers(
                render_text(), glow * scale, outline * scale, block.glow_color, block.outline_color, True, opacity,
            )
            result.setDevicePixelRatio(scale)
            return result

        self._draw_raster(
            painter, QPointF(r.x() - xpad, r.y() - pad), self._fx_cache_get(key, build, scale), scale,
        )

    @staticmethod
    def _stroke_outside(painter, path, color, width):
        """Outline only outside the letters, so letters that are see-through show the picture with the outline around."""
        margin = width + 4
        outside = QPainterPath()
        outside.addRect(path.boundingRect().adjusted(-margin, -margin, margin, margin))
        outside.addPath(path)
        outside.setFillRule(Qt.FillRule.OddEvenFill)
        painter.save()
        painter.setClipPath(outside, Qt.ClipOperation.IntersectClip)
        painter.strokePath(path, QPen(
            QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin,
        ))
        painter.restore()

    # ── Text effects (glow/outline) are rendered once and cached ────────────────

    def _fx_cache_get(self, key, builder, scale=None):
        """Entries are tagged with the raster scale; a new zoom step drops the rasters of the old one."""
        holder = self._cache_holder()
        cache = holder.__dict__.get("_fx_cache")
        if cache is None:
            cache = holder._fx_cache = {}
        hit = cache.get(key)
        if hit is None:
            if scale is not None:
                for stale in [k for k, (tag, _value) in cache.items() if tag is not None and tag != scale]:
                    del cache[stale]
            if len(cache) >= EFFECT_CACHE_LIMIT:
                cache.clear()
            hit = cache[key] = (scale, builder())
        return hit[1]

    _alpha_channel = staticmethod(text_fx.alpha_channel)
    _alpha_to_image = staticmethod(text_fx.alpha_to_image)
    _glow_alpha = staticmethod(text_fx.glow_alpha)

    def _draw_effect_text(self, painter, block, text, vertical):
        """Draw glow, outline and fill from one cached raster (stroking text paths is slow).

        When rendering for PDF/print (`_vector_scale` set) the fill and outline are drawn as vector paths.
        """
        r = block.rect
        glow = max(1, int(block.glow_thickness)) if block.has_glow else 0
        outline = max(1, int(block.outline_thickness)) if block.has_outline else 0
        font = self._make_block_font(block)
        vector = self._vector_scale
        opacity = max(0.0, min(1.0, float(getattr(block, "text_opacity", 1.0))))
        scale = self._raster_scale()
        round_pen = (Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

        def glow_image(path, bounds, pad):
            width = int(math.ceil((bounds.width() + 2 * pad) * scale))
            height = int(math.ceil((bounds.height() + 2 * pad) * scale))

            def shape(stroked):
                mask = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
                mask.fill(Qt.GlobalColor.transparent)
                mp = QPainter(mask)
                mp.setRenderHint(QPainter.RenderHint.Antialiasing)
                mp.scale(scale, scale)
                mp.translate(pad - bounds.x(), pad - bounds.y())
                white = QColor(255, 255, 255)
                if stroked and outline:
                    mp.strokePath(path, QPen(white, outline, *round_pen))
                mp.fillPath(path, white)
                mp.end()
                return self._alpha_channel(mask)

            glow_alpha = self._glow_alpha(shape(True), glow * scale)
            if opacity < 1.0:  # see-through letters: the glow stops at their edge
                glow_alpha = (glow_alpha.astype(np.float32) * (255 - shape(False)) / 255.0).astype(np.uint8)
            return self._alpha_to_image(glow_alpha, block.glow_color)

        if vector:
            path = self._build_text_path(block, font, QFontMetrics(font), text)
            bounds = path.boundingRect()
            if bounds.isEmpty():
                return
            if glow:
                pad = glow * 2 + outline + 2
                image = glow_image(path, bounds, pad)
                image.setDevicePixelRatio(scale)
                painter.drawImage(QPointF(bounds.x() - pad, bounds.y() - pad), image)
            if outline and opacity < 1.0:
                self._stroke_outside(painter, path, block.outline_color, outline)
            elif outline:
                painter.strokePath(path, QPen(block.outline_color, outline, *round_pen))
            painter.save()
            painter.setOpacity(painter.opacity() * opacity)
            painter.fillPath(path, QBrush(block.text_color))
            painter.restore()
            return

        key = (
            "path-text", text, font.toString(), int(r.width()), int(r.height()),
            getattr(block, "h_align", "center"), getattr(block, "v_align", "center"), bool(vertical),
            getattr(block, "warp_type", "none"), int(getattr(block, "warp_amount", 0)),
            bool(getattr(block, "perspective_enabled", False)),
            tuple(round(float(v), 4) for corner in getattr(block, "perspective_corners", []) for v in corner),
            glow, outline, QColor(block.glow_color).rgba(), QColor(block.outline_color).rgba(),
            QColor(block.text_color).rgba(), scale, opacity,
        )

        def build():
            painter.setFont(font)
            path = self._build_text_path(block, font, painter.fontMetrics(), text)
            bounds = path.boundingRect()
            if bounds.isEmpty():
                return None
            pad = glow * 2 + outline + 2
            width = int(math.ceil((bounds.width() + 2 * pad) * scale))
            height = int(math.ceil((bounds.height() + 2 * pad) * scale))
            result = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            result.fill(Qt.GlobalColor.transparent)
            rp = QPainter(result)
            rp.setRenderHint(QPainter.RenderHint.Antialiasing)
            if glow:
                rp.drawImage(0, 0, glow_image(path, bounds, pad))
            rp.scale(scale, scale)
            rp.translate(pad - bounds.x(), pad - bounds.y())
            if outline and opacity < 1.0:
                self._stroke_outside(rp, path, block.outline_color, outline)
            elif outline:
                rp.strokePath(path, QPen(block.outline_color, outline, *round_pen))
            rp.setOpacity(opacity)
            rp.fillPath(path, QBrush(block.text_color))
            rp.end()
            result.setDevicePixelRatio(scale)
            return result, bounds.x() - r.x() - pad, bounds.y() - r.y() - pad

        entry = self._fx_cache_get(key, build, scale)
        if entry is not None:
            image, dx, dy = entry
            self._draw_raster(painter, QPointF(r.x() + dx, r.y() + dy), image, scale)

    # ── paths for vertical and warped text ──────────────────────────────────────

    def _build_text_path(self, block, font, metrics, display_text):
        bars = QPainterPath() if getattr(block, "font_underline", False) else None
        if self._block_is_vertical(block):
            path = self._build_vertical_text_path(block, font, metrics, display_text, bars)
            return self._warp_with_underline(path, bars, block)

        lines = self._wrap_text(display_text, metrics, block.rect.width())
        line_h = metrics.lineSpacing()
        total_height = len(lines) * line_h
        # Same placement as the document renderer: overflowing text starts at the top instead of centring.
        free_height = max(0.0, block.rect.height() - total_height)
        v_align = getattr(block, "v_align", "center")
        if v_align == "top":
            baseline = block.rect.top() + metrics.ascent()
        elif v_align == "bottom":
            baseline = block.rect.top() + free_height + metrics.ascent()
        else:
            baseline = block.rect.top() + free_height / 2 + metrics.ascent()

        h_align = getattr(block, "h_align", "center")
        path = QPainterPath()
        max_line_width = max(1.0, float(block.rect.width()) - 6.0)
        for index, line in enumerate(lines):
            width = metrics.horizontalAdvance(line)
            y = baseline + index * line_h
            bar_x, bar_w = block.rect.left() + 2, float(width)
            if h_align == "left":
                x = block.rect.left() + 2
                path.addText(x, y, font, line)
            elif h_align == "right":
                x = block.rect.left() + 2 + (block.rect.width() - 4 - width)
                path.addText(x, y, font, line)
                bar_x = x
            elif h_align == "justify" and index < len(lines) - 1:
                words = [w for w in line.split(" ") if w != ""]
                if len(words) > 1:
                    words_width = sum(metrics.horizontalAdvance(w) for w in words)
                    gap = (max_line_width - words_width) / (len(words) - 1)
                    gap = max(float(metrics.horizontalAdvance(" ")), gap)
                    cursor_x = block.rect.left() + 2
                    for wi, word in enumerate(words):
                        path.addText(cursor_x, y, font, word)
                        cursor_x += metrics.horizontalAdvance(word)
                        if wi < len(words) - 1:
                            cursor_x += gap
                    bar_w = cursor_x - bar_x
                else:
                    x = block.rect.left() + 2
                    path.addText(x, y, font, line)
            elif h_align == "justify":
                x = block.rect.left() + 2
                path.addText(x, y, font, line)
            else:
                x = block.rect.left() + 2 + (block.rect.width() - 4 - width) / 2
                path.addText(x, y, font, line)
                bar_x = x
            if bars is not None and line.strip():
                bars.addPath(text_fx.underline_bar(bar_x, y, bar_w, metrics))
        return self._warp_with_underline(path, bars, block)

    def _warp_with_underline(self, path, bars, block):
        warped = self._apply_text_warp(path, block)
        if bars is not None and not bars.isEmpty():
            warped = warped.united(self._apply_text_warp(bars, block))
        return warped

    def _build_vertical_text_path(self, block, font, metrics, display_text, bars=None):
        text = display_text or ""
        row_height = max(1, int(metrics.height() * 0.72))
        usable_height = max(row_height, int(block.rect.height()) - 8)
        max_rows = max(1, usable_height // row_height)

        columns = []
        current = []
        for char in text:
            if char == "\n":
                if current:
                    columns.append("".join(current))
                    current = []
                continue
            current.append(char)
            if len(current) >= max_rows:
                columns.append("".join(current))
                current = []
        if current or not columns:
            columns.append("".join(current))

        sample_chars = [char for col in columns for char in col if char.strip()]
        max_char_width = max([metrics.horizontalAdvance(char) for char in sample_chars], default=metrics.horizontalAdvance("M"))
        column_gap = max(8, int(metrics.averageCharWidth() * 0.8))
        column_width = max_char_width + column_gap
        total_width = len(columns) * column_width
        h_align = getattr(block, "h_align", "center")
        if h_align == "left":
            start_x = block.rect.left() + 2
        elif h_align == "right":
            start_x = block.rect.right() - total_width - 2
        else:
            start_x = block.rect.left() + (block.rect.width() - total_width) / 2

        path = QPainterPath()
        v_align = getattr(block, "v_align", "center")
        for column_index, column in enumerate(columns):
            draw_x = start_x + (len(columns) - 1 - column_index) * column_width
            total_column_height = max(1, len(column)) * row_height
            if v_align == "top":
                start_y = block.rect.top() + metrics.ascent()
            elif v_align == "bottom":
                start_y = block.rect.bottom() - total_column_height + metrics.ascent()
            else:
                start_y = block.rect.top() + (block.rect.height() - total_column_height) / 2 + metrics.ascent()
            for row_index, char in enumerate(column or " "):
                char_width = metrics.horizontalAdvance(char)
                char_x = draw_x + (column_width - char_width) / 2
                char_y = start_y + row_index * row_height
                path.addText(char_x, char_y, font, char)
            if bars is not None and column.strip():
                bar_x = draw_x + (column_width + max_char_width) / 2 + 1
                bars.addPath(text_fx.underline_bar(
                    bar_x, start_y - metrics.ascent(), len(column) * row_height, metrics, vertical=True,
                ))
        return path

    def _apply_text_warp(self, path, block):
        warp_type = getattr(block, "warp_type", "none")
        amount = int(getattr(block, "warp_amount", 0))
        warped = QPainterPath(path)

        if amount != 0 and warp_type != "none":
            rect = QRectF(block.rect)
            width = max(1.0, rect.width())
            height = max(1.0, rect.height())
            amp = (height * 0.35) * (float(amount) / 100.0)
            cx = rect.center().x()
            cy = rect.center().y()
            for i in range(warped.elementCount()):
                el = warped.elementAt(i)
                t = (el.x - rect.left()) / width
                t = max(0.0, min(1.0, t))
                x = float(el.x)
                y = float(el.y)

                if warp_type == "arc":
                    y += -float(np.sin(t * np.pi)) * amp
                elif warp_type == "flag":
                    y += float(np.sin(t * 2.0 * np.pi)) * amp
                elif warp_type == "wave":
                    y += float(np.sin(t * 3.0 * np.pi)) * (amp * 0.8)
                elif warp_type == "bulge":
                    dxn = ((x - cx) / (width * 0.5))
                    dyn = ((y - cy) / (height * 0.5))
                    factor = max(0.0, 1.0 - dxn * dxn - dyn * dyn)
                    y += -amp * factor
                elif warp_type == "twist":
                    theta = (float(amount) / 100.0) * np.pi / 5.0
                    local_t = (t - 0.5) * 2.0
                    rot = theta * local_t
                    dx = x - cx
                    dy = y - cy
                    c = float(np.cos(rot))
                    s = float(np.sin(rot))
                    x = cx + c * dx - s * dy
                    y = cy + s * dx + c * dy

                warped.setElementPositionAt(i, x, y)

        if not bool(getattr(block, "perspective_enabled", False)):
            return warped

        # Bilinear, not a homography: a homography drags the content along the other axis
        # whenever one side gets longer, which is very visible on narrow boxes.
        rect = block.rect
        left, top = float(rect.left()), float(rect.top())
        width, height = max(1e-6, float(rect.width())), max(1e-6, float(rect.height()))
        tl, tr, br, bl = (np.array([p.x(), p.y()], dtype=np.float64) for p in self._block_perspective_quad(block))

        final_path = QPainterPath(warped)
        for i in range(final_path.elementCount()):
            el = final_path.elementAt(i)
            u = (float(el.x) - left) / width
            v = (float(el.y) - top) / height
            q = (1 - u) * (1 - v) * tl + u * (1 - v) * tr + u * v * br + (1 - u) * v * bl
            final_path.setElementPositionAt(i, float(q[0]), float(q[1]))
        return final_path

    def _wrap_text(self, text, metrics, width):
        if not text:
            return [""]
        words = text.split()
        if len(words) <= 1 and len(text) > 3:
            lines = []
            current = ""
            for char in text:
                if metrics.horizontalAdvance(current + char) < width - 10:
                    current += char
                else:
                    lines.append(current)
                    current = char
            if current:
                lines.append(current)
            return lines
        lines = []
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if metrics.horizontalAdvance(candidate) < width - 10:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines
