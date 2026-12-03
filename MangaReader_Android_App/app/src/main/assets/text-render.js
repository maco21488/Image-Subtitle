// Draws MangaEditor text blocks; mirrors manga_editor/main_window.py (_draw_text_block and helpers).
const TEXT_PAD = 2;
// Qt sizes fonts in points and paints onto the image at 96 DPI, so 1pt is 4/3 px.
const PT_TO_PX = 96 / 72;

function langIndexForMode(mode) { return mode === 2 ? 1 : mode === 3 ? 2 : 0; }

function getTranslation(block, index) {
  return block.translations?.[index] ?? block[`translation_${index + 1}`] ?? block[`trans_${index + 1}`] ?? '';
}

function getBlockText(block, mode) {
  const lang = langIndexForMode(mode);
  return (lang === 0 ? block.text : getTranslation(block, lang - 1) || block.text) || '';
}

function hexToRgba(color, alpha) {
  const match = /^#?([0-9a-f]{6})$/i.exec(String(color || '').trim());
  const value = match ? parseInt(match[1], 16) : 0xffffff;
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, ${alpha})`;
}

// Per-slot size (0 original, 1 translation 1, 2 translation 2) with the legacy shared size as fallback, like TextBlock.get_font_size.
function fontSizeForSlot(block, slot) {
  const sizes = block.font_sizes && typeof block.font_sizes === 'object' ? block.font_sizes : {};
  const size = parseNumber(sizes[String(slot)] ?? sizes[slot] ?? block.font_size ?? block.fontSize, 12);
  return size > 0 ? size : 12;
}

// Defaults match TextBlock.from_dict in models.py.
function resolveBlockStyle(block, slot = 0) {
  const hasOutline = block.has_outline ?? true;
  return {
    family: block.font_family || 'HL-Comic1unicode',
    size: fontSizeForSlot(block, slot) * PT_TO_PX,
    bold: Boolean(block.font_bold),
    italic: Boolean(block.font_italic),
    underline: Boolean(block.font_underline),
    strike: false,
    color: block.text_color || '#000000',
    opacity: Math.min(1, Math.max(0, parseNumber(block.text_opacity, 1))),
    outline: hasOutline ? parseNumber(block.outline_thickness ?? block.outline_size, 4) : 0,
    outlineColor: block.outline_color || '#ffffff',
    glow: block.has_glow ? parseNumber(block.glow_thickness ?? block.glow_size, 10) : 0,
    glowColor: block.glow_color || '#ffffff',
    hAlign: String(block.h_align || 'center').toLowerCase(),
    vAlign: String(block.v_align || 'center').toLowerCase(),
  };
}

function fontOf(style) {
  return `${style.italic ? 'italic ' : ''}${style.bold ? 'bold ' : ''}${style.size}px ${resolveFontStack(style.family)}`;
}

function fontMetricsOf(ctx, style) {
  const metrics = ctx.measureText('Mg');
  const ascent = metrics.fontBoundingBoxAscent ?? style.size * 0.9;
  const descent = metrics.fontBoundingBoxDescent ?? style.size * 0.25;
  return { ascent, height: ascent + descent };
}

// Glow layers, then outline, then fill: same order and alpha ramp as the editor's path rendering.
// style.phase 'effects' paints only glow and outline, 'fill' only the letters (see paintHollow).
function paintRun(ctx, text, x, y, style) {
  if (/\S/.test(text)) {
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    if (style.phase !== 'fill' && style.glow > 0) {
      for (let thickness = style.glow; thickness > 0; thickness -= 2) {
        const alpha = Math.max(0, Math.floor(40 * (1 - thickness / style.glow)));
        ctx.strokeStyle = hexToRgba(style.glowColor, alpha / 255);
        ctx.lineWidth = thickness + style.outline;
        ctx.strokeText(text, x, y);
      }
    }
    if (style.phase !== 'fill' && style.outline > 0) {
      ctx.strokeStyle = style.outlineColor;
      ctx.lineWidth = style.outline;
      ctx.strokeText(text, x, y);
    }
    if (style.phase !== 'effects') {
      ctx.fillStyle = style.color;
      ctx.fillText(text, x, y);
    }
  }
  if ((style.underline || style.strike) && style.phase !== 'effects') {
    ctx.fillStyle = style.color;
    const width = ctx.measureText(text).width;
    const thickness = Math.max(1, style.size / 14);
    if (style.underline) ctx.fillRect(x, y + style.size * 0.12, width, thickness);
    if (style.strike) ctx.fillRect(x, y - style.size * 0.3, width, thickness);
  }
}

function wrapLines(ctx, text, limit, keepNewlines) {
  const width = Math.max(limit, 10);
  const lines = [];
  (keepNewlines ? String(text).split('\n') : [String(text)]).forEach((paragraph) => {
    let current = '';
    paragraph.split(/\s+/).filter(Boolean).forEach((word) => {
      const candidate = current ? `${current} ${word}` : word;
      if (ctx.measureText(candidate).width <= width) { current = candidate; return; }
      // A word wider than the box stays whole on its own line and overflows instead of being split.
      if (current) lines.push(current);
      current = word;
    });
    lines.push(current);
  });
  return lines.length ? lines : [''];
}

function drawPlainText(ctx, text, style, w, h) {
  ctx.font = fontOf(style);
  // With outline/glow the editor lays out glyph paths (ignores newlines, wraps at width-10); otherwise a QTextDocument (width-4).
  const effects = style.outline > 0 || style.glow > 0;
  const metrics = fontMetricsOf(ctx, style);
  const lines = wrapLines(ctx, text, effects ? w - 10 : w - 4, !effects);
  const total = lines.length * metrics.height;
  let top = style.vAlign === 'top' ? 0 : style.vAlign === 'bottom' ? h - total : (h - total) / 2;
  if (!effects) top = Math.max(0, top);
  const spaceWidth = ctx.measureText(' ').width;
  lines.forEach((line, index) => {
    const y = top + index * metrics.height + metrics.ascent;
    const width = ctx.measureText(line).width;
    if (style.hAlign === 'justify' && index < lines.length - 1 && line.includes(' ')) {
      const words = line.split(' ').filter(Boolean);
      const wordsWidth = words.reduce((sum, word) => sum + ctx.measureText(word).width, 0);
      const gap = Math.max(spaceWidth, (Math.max(1, w - 6) - wordsWidth) / Math.max(1, words.length - 1));
      let cursor = TEXT_PAD;
      words.forEach((word) => { paintRun(ctx, word, cursor, y, style); cursor += ctx.measureText(word).width + gap; });
      return;
    }
    let x = TEXT_PAD;
    if (style.hAlign === 'center') x = (w - width) / 2;
    else if (style.hAlign === 'right') x = w - width - TEXT_PAD;
    paintRun(ctx, line, x, y, style);
  });
}

function drawVerticalText(ctx, text, style, w, h) {
  ctx.font = fontOf(style);
  const metrics = fontMetricsOf(ctx, style);
  const rowHeight = Math.max(1, Math.floor(metrics.height * 0.72));
  const maxRows = Math.max(1, Math.floor(Math.max(rowHeight, Math.floor(h) - 8) / rowHeight));
  const columns = [];
  let current = [];
  for (const char of String(text)) {
    if (char === '\n') { if (current.length) { columns.push(current); current = []; } continue; }
    current.push(char);
    if (current.length >= maxRows) { columns.push(current); current = []; }
  }
  if (current.length || !columns.length) columns.push(current);
  const widths = columns.flat().filter((char) => char.trim()).map((char) => ctx.measureText(char).width);
  const maxCharWidth = widths.length ? Math.max(...widths) : ctx.measureText('M').width;
  const columnWidth = maxCharWidth + Math.max(8, Math.floor(ctx.measureText('x').width * 0.8));
  const totalWidth = columns.length * columnWidth;
  const startX = style.hAlign === 'left' ? TEXT_PAD : style.hAlign === 'right' ? w - totalWidth - TEXT_PAD : (w - totalWidth) / 2;
  const glyphStyle = { ...style, underline: false };
  columns.forEach((column, index) => {
    const x = startX + (columns.length - 1 - index) * columnWidth;
    const columnHeight = Math.max(1, column.length) * rowHeight;
    const startY = style.vAlign === 'top' ? metrics.ascent : style.vAlign === 'bottom' ? h - columnHeight + metrics.ascent : (h - columnHeight) / 2 + metrics.ascent;
    column.forEach((char, row) => paintRun(ctx, char, x + (columnWidth - ctx.measureText(char).width) / 2, startY + row * rowHeight, glyphStyle));
  });
}

// Qt's toHtml() output: paragraphs of styled spans, with sizes in pt.
function parseRichHtml(html, base) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  function derive(el, inherited) {
    const next = { ...inherited };
    const tag = el.tagName;
    if (tag === 'B' || tag === 'STRONG') next.bold = true;
    if (tag === 'I' || tag === 'EM') next.italic = true;
    if (tag === 'U') next.underline = true;
    if (tag === 'S' || tag === 'STRIKE' || tag === 'DEL') next.strike = true;
    const css = el.style;
    if (!css) return next;
    if (css.fontFamily) next.family = css.fontFamily.split(',')[0].replace(/['"]/g, '').trim() || next.family;
    const size = parseFloat(css.fontSize);
    if (size > 0) next.size = /px\s*$/i.test(css.fontSize) ? size : size * PT_TO_PX;
    if (css.fontWeight) next.bold = css.fontWeight === 'bold' || Number(css.fontWeight) >= 600;
    if (css.fontStyle) next.italic = css.fontStyle === 'italic' || css.fontStyle === 'oblique';
    const decoration = css.textDecorationLine || css.textDecoration;
    if (decoration) { next.underline = decoration.includes('underline'); next.strike = decoration.includes('line-through'); }
    if (css.color) next.color = css.color;
    return next;
  }
  function walk(node, inherited, paragraph) {
    if (node.nodeType === 3) {
      const text = node.textContent.replace(/[\r\n\t]+/g, ' ');
      if (text) paragraph.runs.push({ ...inherited, text });
      return;
    }
    if (node.nodeType !== 1) return;
    if (node.tagName === 'BR') { paragraph.runs.push({ ...inherited, br: true }); return; }
    const next = derive(node, inherited);
    node.childNodes.forEach((child) => walk(child, next, paragraph));
  }
  const bodyStyle = derive(doc.body, base);
  const paragraphs = [];
  let loose = null;
  doc.body.childNodes.forEach((node) => {
    if (node.nodeType === 1 && /^(P|DIV|H[1-6]|LI)$/.test(node.tagName)) {
      loose = null;
      const paragraph = { align: (node.getAttribute('align') || node.style.textAlign || '').toLowerCase(), runs: [], base: derive(node, bodyStyle) };
      node.childNodes.forEach((child) => walk(child, paragraph.base, paragraph));
      paragraphs.push(paragraph);
    } else if (node.nodeType !== 3 || node.textContent.trim()) {
      if (!loose) { loose = { align: '', runs: [], base: bodyStyle }; paragraphs.push(loose); }
      walk(node, bodyStyle, loose);
    }
  });
  return paragraphs;
}

function layoutRichLines(ctx, paragraphs, width) {
  const lines = [];
  paragraphs.forEach((paragraph) => {
    const startCount = lines.length;
    let wrapped = false;
    const newLine = () => ({ items: [], width: 0, ascent: 0, height: 0, align: paragraph.align, hardBreak: false });
    let line = newLine();
    const grow = (run) => {
      ctx.font = fontOf(run);
      const metrics = fontMetricsOf(ctx, run);
      line.ascent = Math.max(line.ascent, metrics.ascent);
      line.height = Math.max(line.height, metrics.height);
    };
    const finish = (hardBreak) => {
      while (line.items.length && line.items[line.items.length - 1].isSpace) line.width -= line.items.pop().width;
      line.hardBreak = hardBreak;
      lines.push(line);
      line = newLine();
    };
    grow(paragraph.base);
    // A word is unbreakable even when its styling changes midway.
    const units = [];
    let word = null;
    const flushWord = () => { if (word) units.push(word); word = null; };
    paragraph.runs.forEach((run) => {
      if (run.br) { flushWord(); units.push({ lineBreak: true, run }); return; }
      ctx.font = fontOf(run);
      run.text.split(/(\s+)/).filter(Boolean).forEach((token) => {
        const item = { text: token, run, width: ctx.measureText(token).width, isSpace: /^\s+$/.test(token) };
        if (item.isSpace) { flushWord(); units.push({ items: [item], width: item.width, isSpace: true }); return; }
        word = word || { items: [], width: 0, isSpace: false };
        word.items.push(item);
        word.width += item.width;
      });
    });
    flushWord();
    units.forEach((unit) => {
      if (unit.lineBreak) { grow(unit.run); finish(true); wrapped = false; grow(unit.run); return; }
      if (unit.isSpace && !line.items.length && wrapped) return;
      // A word wider than the box stays whole on its own line and overflows instead of being split.
      if (!unit.isSpace && line.items.length && line.width + unit.width > width) { finish(false); wrapped = true; }
      unit.items.forEach((item) => { grow(item.run); line.items.push(item); line.width += item.width; });
      wrapped = false;
    });
    if (line.items.length || lines.length === startCount) finish(true);
  });
  return lines;
}

function drawRichText(ctx, html, style, w, h) {
  const paragraphs = parseRichHtml(html, style);
  const width = Math.max(1, w - 2 * TEXT_PAD);
  const lines = layoutRichLines(ctx, paragraphs, width);
  const total = lines.reduce((sum, line) => sum + line.height, 0);
  let y = style.vAlign === 'top' ? 0 : style.vAlign === 'bottom' ? h - total : (h - total) / 2;
  y = Math.max(0, y);
  lines.forEach((line) => {
    const align = line.align || style.hAlign;
    let x = TEXT_PAD;
    let spaceExtra = 0;
    if (align === 'center') x += (width - line.width) / 2;
    else if (align === 'right') x += width - line.width;
    else if (align === 'justify' && !line.hardBreak) {
      const spaces = line.items.filter((item) => item.isSpace).length;
      if (spaces) spaceExtra = Math.max(0, (width - line.width) / spaces);
    }
    const baseline = y + line.ascent;
    line.items.forEach((item) => {
      const itemStyle = { ...style, ...item.run };
      ctx.font = fontOf(itemStyle);
      paintRun(ctx, item.text, x, baseline, itemStyle);
      x += item.width + (item.isSpace ? spaceExtra : 0);
    });
    y += line.height;
  });
}

function solveHomography(src, dst) {
  const rows = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i];
    const [u, v] = dst[i];
    rows.push([x, y, 1, 0, 0, 0, -u * x, -u * y, u]);
    rows.push([0, 0, 0, x, y, 1, -v * x, -v * y, v]);
  }
  for (let col = 0; col < 8; col++) {
    let pivot = col;
    for (let r = col + 1; r < 8; r++) if (Math.abs(rows[r][col]) > Math.abs(rows[pivot][col])) pivot = r;
    if (Math.abs(rows[pivot][col]) < 1e-9) return null;
    [rows[col], rows[pivot]] = [rows[pivot], rows[col]];
    for (let r = 0; r < 8; r++) {
      if (r === col) continue;
      const factor = rows[r][col] / rows[col][col];
      for (let c = col; c < 9; c++) rows[r][c] -= factor * rows[col][c];
    }
  }
  return rows.map((row, i) => row[8] / row[i]);
}

function applyHomography(H, x, y) {
  const d = H[6] * x + H[7] * y + 1;
  return [(H[0] * x + H[1] * y + H[2]) / d, (H[3] * x + H[4] * y + H[5]) / d];
}

// Warps the image triangle `s` onto destination triangle `d`, slightly grown so neighbouring triangles leave no seams.
function drawMappedTriangle(ctx, image, s, d, grow) {
  const [[x0, y0], [x1, y1], [x2, y2]] = s;
  const det = x0 * (y1 - y2) + x1 * (y2 - y0) + x2 * (y0 - y1);
  if (!det) return;
  const [[u0, v0], [u1, v1], [u2, v2]] = d;
  const a = (u0 * (y1 - y2) + u1 * (y2 - y0) + u2 * (y0 - y1)) / det;
  const c = (u0 * (x2 - x1) + u1 * (x0 - x2) + u2 * (x1 - x0)) / det;
  const e = (u0 * (x1 * y2 - x2 * y1) + u1 * (x2 * y0 - x0 * y2) + u2 * (x0 * y1 - x1 * y0)) / det;
  const b = (v0 * (y1 - y2) + v1 * (y2 - y0) + v2 * (y0 - y1)) / det;
  const f = (v0 * (x2 - x1) + v1 * (x0 - x2) + v2 * (x1 - x0)) / det;
  const g = (v0 * (x1 * y2 - x2 * y1) + v1 * (x2 * y0 - x0 * y2) + v2 * (x0 * y1 - x1 * y0)) / det;
  const cx = (u0 + u1 + u2) / 3;
  const cy = (v0 + v1 + v2) / 3;
  ctx.save();
  ctx.beginPath();
  d.forEach(([px, py], i) => {
    const length = Math.hypot(px - cx, py - cy) || 1;
    const gx = px + ((px - cx) / length) * grow;
    const gy = py + ((py - cy) / length) * grow;
    if (i === 0) ctx.moveTo(gx, gy); else ctx.lineTo(gx, gy);
  });
  ctx.closePath();
  ctx.clip();
  ctx.transform(a, b, c, f, e, g);
  const left = Math.max(0, Math.floor(Math.min(x0, x1, x2)) - 1);
  const top = Math.max(0, Math.floor(Math.min(y0, y1, y2)) - 1);
  const right = Math.min(image.width, Math.ceil(Math.max(x0, x1, x2)) + 1);
  const bottom = Math.min(image.height, Math.ceil(Math.max(y0, y1, y2)) + 1);
  if (right > left && bottom > top) ctx.drawImage(image, left, top, right - left, bottom - top, left, top, right - left, bottom - top);
  ctx.restore();
}

// Text is painted to an offscreen canvas and re-projected through the warp (arc/flag/wave/bulge/twist) and perspective maths.
function drawWarped(ctx, block, w, h, style, paint) {
  const amount = parseNumber(block.warp_amount, 0);
  const warpType = String(block.warp_type || 'none');
  const warpOn = amount !== 0 && ['arc', 'flag', 'wave', 'bulge', 'twist'].includes(warpType);
  const corners = Array.isArray(block.perspective_corners) && block.perspective_corners.length === 4 ? block.perspective_corners : null;
  const homography = block.perspective_enabled && corners
    ? solveHomography([[0, 0], [w, 0], [w, h], [0, h]], corners.map(([nx, ny]) => [nx * w, ny * h]))
    : null;
  if (!warpOn && !homography) { paint(ctx); return; }

  const pad = Math.ceil(Math.max(w, h) * 0.4 + style.outline + style.glow + 8);
  const spanW = w + 2 * pad;
  const spanH = h + 2 * pad;
  const matrix = ctx.getTransform();
  const deviceScale = Math.hypot(matrix.a, matrix.b) || 1;
  const scale = Math.min(deviceScale, 4096 / Math.max(spanW, spanH));
  const offscreen = document.createElement('canvas');
  offscreen.width = Math.ceil(spanW * scale);
  offscreen.height = Math.ceil(spanH * scale);
  const octx = offscreen.getContext('2d');
  octx.scale(scale, scale);
  octx.translate(pad, pad);
  paint(octx);

  const amp = (h * 0.35 * amount) / 100;
  const cx = w / 2;
  const cy = h / 2;
  const map = (x, y) => {
    const t = Math.min(1, Math.max(0, x / w));
    let px = x;
    let py = y;
    if (warpOn) {
      if (warpType === 'arc') py += -Math.sin(t * Math.PI) * amp;
      else if (warpType === 'flag') py += Math.sin(t * 2 * Math.PI) * amp;
      else if (warpType === 'wave') py += Math.sin(t * 3 * Math.PI) * amp * 0.8;
      else if (warpType === 'bulge') {
        const dx = (x - cx) / (w * 0.5);
        const dy = (y - cy) / (h * 0.5);
        py += -amp * Math.max(0, 1 - dx * dx - dy * dy);
      } else {
        const rotation = ((amount / 100) * Math.PI / 5) * ((t - 0.5) * 2);
        const cos = Math.cos(rotation);
        const sin = Math.sin(rotation);
        px = cx + cos * (x - cx) - sin * (y - cy);
        py = cy + sin * (x - cx) + cos * (y - cy);
      }
    }
    return homography ? applyHomography(homography, px, py) : [px, py];
  };

  // y-only warps are affine inside a narrow vertical strip, so each strip needs no row subdivision.
  const stripsOnly = !homography && (warpType === 'arc' || warpType === 'flag' || warpType === 'wave');
  const cellW = stripsOnly ? 4 : 8;
  const cellH = stripsOnly ? spanH : 8;
  const grow = 0.6 / deviceScale;
  for (let sy = -pad; sy < h + pad; sy += cellH) {
    for (let sx = -pad; sx < w + pad; sx += cellW) {
      const ex = Math.min(sx + cellW, w + pad);
      const ey = Math.min(sy + cellH, h + pad);
      const quad = [[sx, sy], [ex, sy], [ex, ey], [sx, ey]];
      const dst = quad.map(([x, y]) => map(x, y));
      if (dst.some(([x, y]) => !Number.isFinite(x) || !Number.isFinite(y))) continue;
      const src = quad.map(([x, y]) => [(x + pad) * scale, (y + pad) * scale]);
      drawMappedTriangle(ctx, offscreen, [src[0], src[1], src[2]], [dst[0], dst[1], dst[2]], grow);
      drawMappedTriangle(ctx, offscreen, [src[0], src[2], src[3]], [dst[0], dst[2], dst[3]], grow);
    }
  }
}

// Letters that are not fully opaque must not hide the picture under glow/outline, so those are painted on their own layer,
// the letters are cut out of it, and the letters go on top at their opacity.
function paintHollow(target, w, h, style, paint) {
  const pad = Math.ceil(Math.max(w, h) * 0.4 + style.outline + style.glow + 8);
  const matrix = target.getTransform();
  const scale = Math.min(Math.hypot(matrix.a, matrix.b) || 1, 4096 / Math.max(w + 2 * pad, h + 2 * pad));
  const layer = document.createElement('canvas');
  layer.width = Math.ceil((w + 2 * pad) * scale);
  layer.height = Math.ceil((h + 2 * pad) * scale);
  const lctx = layer.getContext('2d');
  lctx.scale(scale, scale);
  lctx.translate(pad, pad);
  paint(lctx, { ...style, phase: 'effects' });
  lctx.globalCompositeOperation = 'destination-out';
  paint(lctx, { ...style, phase: 'fill' });
  lctx.globalCompositeOperation = 'source-over';
  lctx.globalAlpha = style.opacity;
  paint(lctx, { ...style, phase: 'fill' });
  target.drawImage(layer, -pad, -pad, w + 2 * pad, h + 2 * pad);
}

function drawBlockText(ctx, block, mode, rect) {
  const lang = langIndexForMode(mode);
  const vertical = isVerticalForMode(block, mode);
  const html = vertical ? '' : (block.html_text?.[lang] || '');
  const text = getBlockText(block, mode);
  if (!html && !text.trim()) return;
  const style = resolveBlockStyle(block, lang);
  const w = Math.max(rect.width, 1);
  const h = Math.max(rect.height, 1);
  const paint = (target, drawStyle = style) => {
    if (vertical) drawVerticalText(target, text, drawStyle, w, h);
    else if (html) drawRichText(target, html, drawStyle, w, h);
    else drawPlainText(target, text, drawStyle, w, h);
  };
  const hollow = style.opacity < 1 && (style.outline > 0 || style.glow > 0);
  const paintBlock = (target) => {
    if (hollow) { paintHollow(target, w, h, style, paint); return; }
    target.save();
    target.globalAlpha *= style.opacity;
    paint(target);
    target.restore();
  };
  ctx.save();
  ctx.translate(rect.x, rect.y);
  drawWarped(ctx, block, w, h, style, paintBlock);
  ctx.restore();
}

// Mode 1 shows text only outside the mask, mode 2 only inside it (editor's text_render_mode).
function applyRenderModeClip(ctx, block, rect) {
  const mode = parseNumber(block.text_render_mode ?? block.render_mode, 0);
  if (mode !== 1 && mode !== 2) return;
  const polygons = (Array.isArray(block.mask_polygons) ? block.mask_polygons : []).filter((polygon) => Array.isArray(polygon) && polygon.length >= 3);
  const rects = (Array.isArray(block.mask_rects) ? block.mask_rects : []).filter((item) => Array.isArray(item) && item.length >= 4);
  const path = new Path2D();
  const addPolygons = () => polygons.forEach((polygon) => {
    polygon.forEach(([px, py], i) => (i === 0 ? path.moveTo(px, py) : path.lineTo(px, py)));
    path.closePath();
  });
  if (mode === 2) {
    if (!polygons.length) return;
    addPolygons();
    ctx.clip(path);
    return;
  }
  if (!polygons.length && !rects.length) return;
  path.rect(rect.x, rect.y, rect.width, rect.height);
  if (polygons.length) addPolygons(); else rects.forEach((item) => path.rect(item[0], item[1], item[2], item[3]));
  ctx.clip(path, 'evenodd');
}

function drawBlockLayer(ctx, block, mode, selected) {
  const rect = normalizeRect(block.rect || block.bounds || {});
  if (!rect.width && !rect.height) return;
  ctx.save();
  applyRenderModeClip(ctx, block, rect);
  const angle = parseNumber(block.angle, 0);
  if (angle) {
    const cx = rect.x + rect.width / 2;
    const cy = rect.y + rect.height / 2;
    ctx.translate(cx, cy);
    ctx.rotate((angle * Math.PI) / 180);
    ctx.translate(-cx, -cy);
  }
  drawBlockBackground(ctx, block, rect.x, rect.y, rect.width, rect.height);
  drawBlockText(ctx, block, mode, rect);
  if (selected) { ctx.strokeStyle = '#34d399'; ctx.lineWidth = 2; ctx.strokeRect(rect.x, rect.y, rect.width, rect.height); }
  ctx.restore();
}
