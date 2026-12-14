const state = { pages: [], currentPageIndex: 0, displayMode: 1, editMode: false, zoom: 1, selectedBlockIndex: null, selectedPageIndex: null, projectFolderName: 'Chưa mở', projectFileName: '', fileMap: new Map(), projectData: null, readingMode: 'webtoon', autoFitDone: false, lastTranslationMode: 2, layerUrls: {} };
const pageContainer = document.getElementById('pageContainer');
const statusBar = document.getElementById('statusBar');
const openFolderBtn = document.getElementById('openFolderBtn');
const loadJsonBtn = document.getElementById('loadJsonBtn');
const saveBtn = document.getElementById('saveBtn');
const folderPicker = document.getElementById('folderPicker');
const editModal = document.getElementById('editModal');
const findModal = document.getElementById('findModal');
const editForm = document.getElementById('editForm');
const findResult = document.getElementById('findResult');
const mangaNav = document.getElementById('mangaNav');
const mangaPageLabel = document.getElementById('mangaPageLabel');
const toolbar = document.getElementById('toolbar');
const libraryEl = document.getElementById('library');
const libraryTitle = document.getElementById('libraryTitle');
const libraryHome = document.getElementById('libraryHome');
const libraryList = document.getElementById('libraryList');
const libraryListItems = document.getElementById('libraryListItems');
const libraryFilter = document.getElementById('libraryFilter');
const libraryMessage = document.getElementById('libraryMessage');
const loadedFontFamilies = new Set();
// The comic font the app ships; text whose own font is missing is drawn with it.
const DEFAULT_FONT_FAMILY = 'HL-Comic1unicode';

function resolveFontStack(fontFamily) {
  const name = String(fontFamily || 'sans-serif').replace(/"/g, '');
  // A font nobody imported falls back to the shipped comic font, then to the default sans-serif.
  return `"${name}", "${DEFAULT_FONT_FAMILY}", sans-serif`;
}
function normalizeFontKey(name) {
  return String(name || '').toLowerCase().replace(/[^a-z0-9]/g, '');
}
function collectRequestedFontFamilies() {
  const names = new Set();
  state.pages.forEach((page) => {
    page.blocks.forEach((block) => {
      if (block.font_family) names.add(block.font_family);
      if (block.fontFamily) names.add(block.fontFamily);
    });
  });
  return [...names];
}
// The HL fonts ship in fonts.css and stay unfetched until a page uses one (by block font or inside rich text).
function loadBuiltinFonts() {
  const wanted = new Set([DEFAULT_FONT_FAMILY, ...collectRequestedFontFamilies()].map(normalizeFontKey));
  const rich = normalizeFontKey(state.pages.map((page) => page.blocks.map((block) => JSON.stringify(block.html_text || '')).join('')).join(''));
  const pending = [];
  document.fonts.forEach((face) => {
    const key = normalizeFontKey(face.family);
    if (face.status === 'unloaded' && key && (wanted.has(key) || rich.includes(key))) pending.push(face.load());
  });
  if (pending.length) Promise.all(pending).then(redrawPages).catch((error) => console.warn('Không thể nạp font tích hợp:', error));
}
function readEmbeddedFontMetadata(buffer) {
  const metadata = { families: new Set(), subfamilies: new Set() };
  try {
    const signature = String.fromCharCode(...new Uint8Array(buffer, 0, 4));
    if (signature === 'wOFF' || signature === 'wOF2') return metadata;
    const view = new DataView(buffer);
    const numTables = view.getUint16(4);
    let nameTableOffset = null;
    for (let i = 0; i < numTables; i++) {
      const recordOffset = 12 + i * 16;
      const tag = String.fromCharCode(
        view.getUint8(recordOffset), view.getUint8(recordOffset + 1),
        view.getUint8(recordOffset + 2), view.getUint8(recordOffset + 3)
      );
      if (tag === 'name') { nameTableOffset = view.getUint32(recordOffset + 8); break; }
    }
    if (nameTableOffset === null) return metadata;
    const recordCount = view.getUint16(nameTableOffset + 2);
    const storageStart = nameTableOffset + view.getUint16(nameTableOffset + 4);
    for (let i = 0; i < recordCount; i++) {
      const recordOffset = nameTableOffset + 6 + i * 12;
      const platformID = view.getUint16(recordOffset);
      const nameID = view.getUint16(recordOffset + 6);
      const length = view.getUint16(recordOffset + 8);
      const stringOffset = view.getUint16(recordOffset + 10);
      if (nameID !== 1 && nameID !== 2 && nameID !== 16 && nameID !== 17) continue;
      const start = storageStart + stringOffset;
      let value = '';
      if (platformID === 1) {
        for (let b = 0; b < length; b++) value += String.fromCharCode(view.getUint8(start + b));
      } else {
        for (let b = 0; b < length; b += 2) value += String.fromCharCode(view.getUint16(start + b));
      }
      value = value.trim();
      if (!value) continue;
      if (nameID === 1 || nameID === 16) metadata.families.add(value);
      if (nameID === 2 || nameID === 17) metadata.subfamilies.add(value);
    }
  } catch (error) {
    console.warn('Không thể đọc tên font nhúng trong file:', error);
  }
  return metadata;
}
function loadCustomFontsFromFiles(files) {
  const fontFiles = files.filter((file) => /\.(ttf|otf|woff2?)$/i.test(file.name));
  if (!fontFiles.length) return;
  const requestedFamilies = collectRequestedFontFamilies();
  fontFiles.forEach((file) => {
    const stem = file.name.replace(/\.(ttf|otf|woff2?)$/i, '');
    const stemKey = normalizeFontKey(stem);
    file.arrayBuffer().then((buffer) => {
      const metadata = readEmbeddedFontMetadata(buffer);
      const aliases = new Set([stem, ...metadata.families]);
      const matchedKeys = new Set([...aliases].map(normalizeFontKey));
      requestedFamilies.forEach((requested) => {
        const requestedKey = normalizeFontKey(requested);
        if (!requestedKey || matchedKeys.has(requestedKey)) return;
        if (requestedKey.startsWith(stemKey) || stemKey.startsWith(requestedKey)) {
          aliases.add(requested);
        }
      });
      const styleText = [...metadata.subfamilies].join(' ').toLowerCase();
      const descriptors = {
        style: styleText.includes('italic') || styleText.includes('oblique') ? 'italic' : 'normal',
        weight: styleText.includes('bold') ? '700' : '400',
      };
      const pending = [...aliases].filter((alias) => !loadedFontFamilies.has(`${alias}:${descriptors.weight}:${descriptors.style}`)).map((alias) => {
        const fontFace = new FontFace(alias, buffer, descriptors);
        return fontFace.load().then((loaded) => {
          document.fonts.add(loaded);
          loadedFontFamilies.add(`${alias}:${descriptors.weight}:${descriptors.style}`);
        });
      });
      return Promise.all(pending);
    }).then(() => {
      redrawPages();
      setStatus(`Đã nạp font từ file "${file.name}".`);
    }).catch(() => {
      console.warn('Không thể nạp font:', file.name);
    });
  });
}
const rotationLockBtn = document.getElementById('rotationLockBtn');
const pageCanvases = [];
const pageCards = [];
let renderTimer = null;
const renderedPages = new Set();
// Canvas bitmaps are the biggest memory cost; keeping every page alive can kill the WebView renderer.
const PIXEL_BUDGET = 32e6;
const MAX_PAGE_PIXELS = 16e6;
const PRELOAD_RADIUS = 8;

function livePixels() {
  let total = 0;
  renderedPages.forEach((index) => { const canvas = pageCanvases[index]; if (canvas) total += canvas.width * canvas.height; });
  return total;
}

// Drops the bitmaps farthest from the current page until under budget; the CSS size stays so layout doesn't move.
function enforceMemoryBudget() {
  const current = state.currentPageIndex;
  let total = livePixels();
  const farthestFirst = [...renderedPages].sort((a, b) => Math.abs(b - current) - Math.abs(a - current));
  for (const index of farthestFirst) {
    if (total <= PIXEL_BUDGET || Math.abs(index - current) <= 1) break;
    const canvas = pageCanvases[index];
    if (canvas) { total -= canvas.width * canvas.height; canvas.width = 0; canvas.height = 0; }
    renderedPages.delete(index);
  }
}

function queuePageRender(index) {
  if (index < 0 || index >= state.pages.length || renderedPages.has(index) || !state.pages[index].imageUrl) return;
  renderedPages.add(index);
  drawPageCanvas(state.pages[index], pageCanvases[index], index);
}

function renderNearbyPages() {
  [state.currentPageIndex, state.currentPageIndex - 1, state.currentPageIndex + 1].forEach(queuePageRender);
}

// Draws one ready page per tick, nearest to the current page first, so decoding never floods the UI thread.
function renderNextPending() {
  renderTimer = null;
  if (livePixels() >= PIXEL_BUDGET * 0.9) return;
  let best = -1;
  let bestDistance = Infinity;
  state.pages.forEach((page, index) => {
    const distance = Math.abs(index - state.currentPageIndex);
    if (page.imageUrl && !renderedPages.has(index) && distance < bestDistance && distance <= PRELOAD_RADIUS) { best = index; bestDistance = distance; }
  });
  if (best < 0) return;
  queuePageRender(best);
  renderTimer = setTimeout(renderNextPending, 150);
}

function schedulePendingRender() {
  if (!renderTimer) renderTimer = setTimeout(renderNextPending, 150);
}

function setStatus(message) { statusBar.textContent = message; libraryMessage.textContent = message; }
function parseNumber(value, fallback = 0) { const number = Number(value); return Number.isFinite(number) ? number : fallback; }
function normalizeRect(rectLike = {}) { if (Array.isArray(rectLike)) { const [x, y, width, height] = rectLike; return { x: parseNumber(x), y: parseNumber(y), width: parseNumber(width), height: parseNumber(height) }; } return { x: parseNumber(rectLike.x ?? rectLike.left ?? 0), y: parseNumber(rectLike.y ?? rectLike.top ?? 0), width: parseNumber(rectLike.width ?? rectLike.w ?? 0), height: parseNumber(rectLike.height ?? rectLike.h ?? 0) }; }
function ensurePageObjects(rawPages) { return rawPages.map((page, index) => { const imageFileName = page.filename || page.image || page.image_path || `page_${index + 1}.png`; const pageName = String(imageFileName).split(/[\\/]/).pop() || `page_${index + 1}`; const blocks = Array.isArray(page.blocks) ? page.blocks : []; return { id: page.id || `${index}-${pageName}`, filename: pageName, fullPath: page.filename || page.image || page.image_path || pageName, image_size: Array.isArray(page.image_size) ? page.image_size : [0, 0], blocks, cleanLayer: String(page.clean_layer || ''), imageUrl: '', imageFile: null, naturalWidth: 0, naturalHeight: 0 }; }); }
function isVerticalForMode(block, mode) {
  // mode 1 = original text (lang 0), mode 2 = translation 1 (lang 1), mode 3 = translation 2 (lang 2)
  const langIdx = mode === 2 ? 1 : mode === 3 ? 2 : 0;
  const raw = block.vertical_text;
  if (raw && typeof raw === 'object') return Boolean(raw[langIdx] ?? raw[String(langIdx)]);
  return Boolean(raw);
}
function fillBlockMask(ctx, block) {
  const polygons = Array.isArray(block.mask_polygons) ? block.mask_polygons : [];
  const rects = Array.isArray(block.mask_rects) ? block.mask_rects : [];
  if (!polygons.length && !rects.length) return;
  ctx.save();
  ctx.fillStyle = block.mask_fill_color || '#ffffff';
  if (polygons.length) {
    polygons.forEach((polygon) => {
      if (!Array.isArray(polygon) || polygon.length < 3) return;
      ctx.beginPath();
      polygon.forEach(([px, py], i) => { if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py); });
      ctx.closePath();
      ctx.fill();
    });
  } else {
    rects.forEach((rect) => {
      if (!Array.isArray(rect) || rect.length < 4) return;
      ctx.fillRect(rect[0], rect[1], rect[2], rect[3]);
    });
  }
  ctx.restore();
}
function drawBlockBackground(ctx, block, x, y, w, h) {
  if (block.background_transparent) return;
  const color = block.background_color || '#ffffff';
  const opacity = parseNumber(block.background_opacity ?? 1, 1);
  if (opacity <= 0) return;
  ctx.save();
  ctx.globalAlpha = opacity;
  ctx.fillStyle = color;
  const shape = block.shape || 'rectangle';
  if (shape === 'ellipse') {
    ctx.beginPath();
    ctx.ellipse(x + w / 2, y + h / 2, Math.max(w / 2, 0), Math.max(h / 2, 0), 0, 0, Math.PI * 2);
    ctx.fill();
  } else if (shape === 'rounded_rectangle') {
    const radius = Math.max(Math.min(parseNumber(block.corner_radius, 10), w / 2, h / 2), 0);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.arcTo(x + w, y, x + w, y + h, radius);
    ctx.arcTo(x + w, y + h, x, y + h, radius);
    ctx.arcTo(x, y + h, x, y, radius);
    ctx.arcTo(x, y, x + w, y, radius);
    ctx.closePath();
    ctx.fill();
  } else {
    ctx.fillRect(x, y, w, h);
  }
  ctx.restore();
}
// Only pages near the one being read stay decoded: far pages are repainted last and must not push the current one out.
const decodedImages = new Map();
// Flipping fast would otherwise start a decode per flip for the same page; share one and drop failures.
const pendingImages = new Map();
function withPageImage(page, index, callback) {
  const cached = decodedImages.get(index);
  if (cached && cached.sourceUrl === page.imageUrl) { callback(cached); return; }
  const pending = pendingImages.get(index);
  if (pending && pending.url === page.imageUrl) { pending.callbacks.push(callback); return; }
  const entry = { url: page.imageUrl, callbacks: [callback] };
  pendingImages.set(index, entry);
  const img = new Image();
  img.onload = () => {
    if (pendingImages.get(index) === entry) pendingImages.delete(index);
    img.sourceUrl = entry.url;
    if (Math.abs(index - state.currentPageIndex) <= 2) decodedImages.set(index, img);
    decodedImages.forEach((_, key) => { if (Math.abs(key - state.currentPageIndex) > 2) decodedImages.delete(key); });
    entry.callbacks.forEach((paintCallback) => paintCallback(img));
  };
  img.onerror = () => {
    if (pendingImages.get(index) === entry) pendingImages.delete(index);
    renderedPages.delete(index);
  };
  img.src = entry.url;
}
function drawPageCanvas(page, canvas, index) {
  const ctx = canvas.getContext('2d');
  const paint = (img) => {
    // The reader may have flipped far away while this page was decoding; don't spend memory on it.
    if (Math.abs(index - state.currentPageIndex) > PRELOAD_RADIUS) { renderedPages.delete(index); return; }
    const naturalWidth = img.naturalWidth || page.image_size?.[0] || 1200;
    const naturalHeight = img.naturalHeight || page.image_size?.[1] || 1600;
    page.naturalWidth = naturalWidth;
    page.naturalHeight = naturalHeight;

    if (index === state.currentPageIndex && !state.autoFitDone) {
      state.autoFitDone = true;
      const containerWidth = pageContainer.clientWidth || window.innerWidth || naturalWidth;
      state.zoom = Math.min(4, Math.max(0.2, Number((containerWidth / naturalWidth).toFixed(2))));
      requestAnimationFrame(() => redrawPages());
    }

    // Render backing store at zoom*devicePixelRatio so text/lines stay crisp when zoomed, instead of upscaling a fixed-resolution bitmap.
    // Pages above the current one change height once decoded; compensate so the page being read doesn't drift.
    const anchor = index < state.currentPageIndex ? pageCards[state.currentPageIndex] : null;
    const anchorTop = anchor?.getBoundingClientRect().top ?? 0;
    const cssWidth = naturalWidth * state.zoom;
    const cssHeight = naturalHeight * state.zoom;
    // A page zoomed far in would need a huge bitmap; cap its resolution and let CSS upscale it.
    const scale = Math.min(window.devicePixelRatio || 1, Math.sqrt(MAX_PAGE_PIXELS / Math.max(cssWidth * cssHeight, 1)));
    const targetWidth = Math.max(1, Math.round(cssWidth * scale));
    const targetHeight = Math.max(1, Math.round(cssHeight * scale));
    // Assigning width/height reallocates the bitmap, so only do it when the size really changed.
    if (canvas.width !== targetWidth || canvas.height !== targetHeight) {
      canvas.width = targetWidth;
      canvas.height = targetHeight;
    }
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
    if (anchor) window.scrollBy(0, anchor.getBoundingClientRect().top - anchorTop);
    // The inpaint layer decodes asynchronously; the page is only cleared once it is ready, so the page never flashes without it.
    const compose = (layerImage) => {
      ctx.setTransform(targetWidth / naturalWidth, 0, 0, targetHeight / naturalHeight, 0, 0);
      ctx.clearRect(0, 0, naturalWidth, naturalHeight);
      ctx.drawImage(img, 0, 0, naturalWidth, naturalHeight);
      if (state.displayMode !== 0) {
        drawLayer(ctx, layerImage, naturalWidth, naturalHeight);
        page.blocks.forEach((block) => fillBlockMask(ctx, block));
        page.blocks.forEach((block, blockIndex) => {
          drawBlockLayer(ctx, block, state.displayMode, state.selectedPageIndex === index && state.selectedBlockIndex === blockIndex);
        });
      }
      enforceMemoryBudget();
    };
    const layerUrl = state.displayMode !== 0 ? layerUrlForPage(page, state.layerUrls) : '';
    if (layerUrl) loadLayerImage(layerUrl, compose); else compose(null);
  };
  if (page.imageUrl) withPageImage(page, index, paint); else { const placeholder = document.createElement('canvas'); placeholder.width = 900; placeholder.height = 1200; const pctx = placeholder.getContext('2d'); pctx.fillStyle = '#111827'; pctx.fillRect(0, 0, placeholder.width, placeholder.height); pctx.fillStyle = '#e5edf7'; pctx.font = '28px sans-serif'; pctx.fillText('No image: ' + page.filename, 40, 80); canvas.width = placeholder.width; canvas.height = placeholder.height; ctx.drawImage(placeholder, 0, 0); }
}
function renderPages() {
  clearTimeout(renderTimer);
  renderTimer = null;
  renderedPages.clear();
  decodedImages.clear();
  pendingImages.clear();
  // Initial layout shifts must not be mistaken for the reader scrolling to another page.
  state.scrollLockUntil = Date.now() + 1500;
  pageContainer.innerHTML = '';
  pageCanvases.length = 0;
  pageCards.length = 0;
  loadBuiltinFonts();
  if (!state.pages.length) { pageContainer.innerHTML = '<div class="page-card"><div class="page-header"><strong>Chưa có dữ liệu</strong></div></div>'; return; }
  state.pages.forEach((page, index) => {
    const card = document.createElement('div');
    card.className = `page-card ${state.currentPageIndex === index ? 'selected' : ''}`;
    const wrap = document.createElement('div'); wrap.className = 'page-canvas-wrap';
    const canvas = document.createElement('canvas'); canvas.className = 'page-canvas'; canvas.dataset.index = String(index);
    wrap.appendChild(canvas); card.appendChild(wrap); pageContainer.appendChild(card);
    pageCanvases.push(canvas);
    pageCards.push(card);
    const width = page.image_size?.[0] || 900;
    const height = page.image_size?.[1] || 1200;
    canvas.style.width = `${width * state.zoom}px`;
    canvas.style.height = `${height * state.zoom}px`;
  });
  applyLayoutClasses();
  renderNearbyPages();
  schedulePendingRender();
  if (state.readingMode === 'webtoon') requestAnimationFrame(() => pageCards[state.currentPageIndex]?.scrollIntoView());
}
function redrawPage(index) {
  const canvas = pageCanvases[index];
  if (canvas && state.pages[index] && renderedPages.has(index)) drawPageCanvas(state.pages[index], canvas, index);
}
let redrawGeneration = 0;
// Repaints the page being read immediately, then the rest nearest-first one per tick, so the visible page never waits.
function redrawPages() {
  const generation = ++redrawGeneration;
  // Keep every card at its final size right away so layout doesn't shift while bitmaps repaint later.
  const anchor = pageCards[state.currentPageIndex];
  const anchorTop = anchor?.getBoundingClientRect().top ?? 0;
  state.pages.forEach((page, index) => {
    const canvas = pageCanvases[index];
    if (!canvas) return;
    canvas.style.width = `${(page.naturalWidth || page.image_size?.[0] || 900) * state.zoom}px`;
    canvas.style.height = `${(page.naturalHeight || page.image_size?.[1] || 1200) * state.zoom}px`;
  });
  if (anchor) window.scrollBy(0, anchor.getBoundingClientRect().top - anchorTop);
  const current = state.currentPageIndex;
  // Ties go to the later page: while reading downward that is the one coming into view.
  const order = [...renderedPages].sort((a, b) => Math.abs(a - current) - Math.abs(b - current) || b - a);
  const next = () => {
    if (generation !== redrawGeneration || !order.length) return;
    redrawPage(order.shift());
    if (order.length) setTimeout(next, 0);
  };
  next();
}
function updateActivePageClasses() {
  pageCards.forEach((card, i) => card.classList.toggle('selected', i === state.currentPageIndex));
  mangaPageLabel.textContent = state.pages.length ? `${state.currentPageIndex + 1} / ${state.pages.length}` : '0 / 0';
}
function isPagedMode() { return state.readingMode === 'comic' || state.readingMode === 'manga'; }
function applyLayoutClasses() {
  pageContainer.classList.toggle('reading-manga', isPagedMode());
  mangaNav.classList.toggle('visible', isPagedMode());
  // Manga reads right to left, so the next page sits on the left and the arrows flip with it.
  const rtl = state.readingMode === 'manga';
  mangaNav.classList.toggle('rtl', rtl);
  document.getElementById('prevPageBtn').textContent = rtl ? 'Trang trước ›' : '‹ Trang trước';
  document.getElementById('nextPageBtn').textContent = rtl ? '‹ Trang sau' : 'Trang sau ›';
  updateActivePageClasses();
}
function goToPage(delta) {
  if (!state.pages.length) return;
  state.currentPageIndex = Math.min(state.pages.length - 1, Math.max(0, state.currentPageIndex + delta));
  state.selectedPageIndex = state.currentPageIndex;
  updateActivePageClasses();
  renderNearbyPages();
  schedulePendingRender();
  if (isPagedMode()) window.scrollTo(0, 0);
  saveReadingPosition();
}
function findBlockAtPosition(page, x, y) {
  const blocks = Array.isArray(page.blocks) ? page.blocks : [];
  for (let i = blocks.length - 1; i >= 0; i--) { const block = blocks[i]; if (!block) continue; const rect = normalizeRect(block.rect || block.bounds || {}); const left = rect.x; const top = rect.y; const right = rect.x + rect.width; const bottom = rect.y + rect.height; if (x >= left && x <= right && y >= top && y <= bottom) return i; }
  return null;
}
function attachCanvasGestureHandlers() {
  const activePointers = new Map();
  let pinchStartDistance = null;
  let pinchStartZoom = 1;
  let pinchActive = false;
  let pinchRedrawScheduled = false;
  let tapContext = null;
  let longPressTimer = null;
  let longPressTriggered = false;
  let lastTapTime = 0;
  let lastTapPos = null;
  let singleTapTimer = null;

  function toggleMenu() {
    toolbar.classList.toggle('collapsed');
  }
  function toggleOriginalTranslation() {
    if (state.displayMode === 0) {
      applyDisplayMode(state.lastTranslationMode || 2);
    } else {
      state.lastTranslationMode = state.displayMode;
      applyDisplayMode(0);
    }
    redrawPages();
  }
  function handleTap(clientX, clientY) {
    const now = Date.now();
    const isDoubleTap = lastTapTime && (now - lastTapTime) < 350 && lastTapPos && Math.hypot(clientX - lastTapPos.x, clientY - lastTapPos.y) < 30;
    if (isDoubleTap) {
      if (singleTapTimer) { clearTimeout(singleTapTimer); singleTapTimer = null; }
      lastTapTime = 0; lastTapPos = null;
      toggleOriginalTranslation();
      return;
    }
    lastTapTime = now;
    lastTapPos = { x: clientX, y: clientY };
    singleTapTimer = setTimeout(() => {
      singleTapTimer = null;
      toggleMenu();
    }, 300);
  }

  function scheduleZoomRedraw() {
    if (pinchRedrawScheduled) return;
    pinchRedrawScheduled = true;
    requestAnimationFrame(() => { pinchRedrawScheduled = false; redrawPages(); });
  }

  pageContainer.addEventListener('pointerdown', (event) => {
    activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY });

    if (activePointers.size >= 2) {
      if (longPressTimer) { clearTimeout(longPressTimer); longPressTimer = null; }
      tapContext = null;
      const [a, b] = [...activePointers.values()];
      pinchStartDistance = Math.hypot(a.x - b.x, a.y - b.y);
      pinchStartZoom = state.zoom;
      pinchActive = true;
      return;
    }

    const canvas = event.target.closest('.page-canvas');
    if (!canvas) return;
    const index = Number(canvas.dataset.index);
    const page = state.pages[index];
    if (!page) return;

    const rect = canvas.getBoundingClientRect();
    const scaleX = (page.naturalWidth || canvas.width) / rect.width;
    const scaleY = (page.naturalHeight || canvas.height) / rect.height;
    const startX = (event.clientX - rect.left) * scaleX;
    const startY = (event.clientY - rect.top) * scaleY;
    const blockIndexAtStart = findBlockAtPosition(page, startX, startY);

    longPressTriggered = false;
    tapContext = { canvas, page, index, startClientX: event.clientX, startClientY: event.clientY };
    longPressTimer = setTimeout(() => {
      if (blockIndexAtStart === null || !state.editMode) return;
      longPressTriggered = true;
      const previousPage = state.selectedPageIndex;
      state.selectedPageIndex = index; state.currentPageIndex = index; state.selectedBlockIndex = blockIndexAtStart;
      updateActivePageClasses();
      openEditDialog(page, blockIndexAtStart);
      // Only the pages whose selection outline changed need repainting.
      requestAnimationFrame(() => {
        redrawPage(index);
        if (previousPage !== null && previousPage !== index) redrawPage(previousPage);
      });
    }, 500);
  });

  pageContainer.addEventListener('pointermove', (event) => {
    if (activePointers.has(event.pointerId)) {
      activePointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    }
    if (pinchActive && activePointers.size >= 2) {
      const [a, b] = [...activePointers.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinchStartDistance) {
        const ratio = distance / pinchStartDistance;
        state.zoom = Math.min(4, Math.max(0.2, Number((pinchStartZoom * ratio).toFixed(2))));
        scheduleZoomRedraw();
      }
      return;
    }
    if (tapContext && longPressTimer) {
      const moved = Math.hypot(event.clientX - tapContext.startClientX, event.clientY - tapContext.startClientY);
      if (moved > 8) { clearTimeout(longPressTimer); longPressTimer = null; }
    }
  });

  function finishPointer(event) {
    activePointers.delete(event.pointerId);
    if (activePointers.size < 2) { pinchActive = false; pinchStartDistance = null; }
    if (activePointers.size > 0) return;

    if (longPressTimer) { clearTimeout(longPressTimer); longPressTimer = null; }
    const context = tapContext;
    tapContext = null;
    if (!context || longPressTriggered) { longPressTriggered = false; return; }

    const { canvas, index } = context;
    const dx = event.clientX - context.startClientX;
    const dy = event.clientY - context.startClientY;
    const moved = Math.hypot(dx, dy);

    if (isPagedMode()) {
      // Touch swipes are read from touch events instead: a native pan would cancel the pointer before it ends.
      if (moved > 40 && Math.abs(dx) > Math.abs(dy) * 1.5 && event.pointerType !== 'touch') { swipeFlip(dx); return; }
      if (moved <= 8) {
        const edge = event.clientX / window.innerWidth;
        // Comic reads left to right (right edge = next); manga reads right to left (left edge = next).
        const nextEdge = state.readingMode === 'manga' ? edge < 0.25 : edge > 0.75;
        const prevEdge = state.readingMode === 'manga' ? edge > 0.75 : edge < 0.25;
        if (nextEdge) { goToPage(1); return; }
        if (prevEdge) { goToPage(-1); return; }
      } else {
        return;
      }
    } else if (moved > 8) {
      return; // treat as a scroll/drag in webtoon mode, not a tap
    }

    state.selectedPageIndex = index; state.currentPageIndex = index;
    updateActivePageClasses();
    handleTap(event.clientX, event.clientY);
  }

  pageContainer.addEventListener('pointerup', finishPointer);
  pageContainer.addEventListener('pointercancel', finishPointer);
}
function buildFileMap(files) { const map = new Map(); for (const file of files) map.set(String(file.name).toLowerCase(), file); return map; }
function readPositions() {
  try { return JSON.parse(localStorage.getItem('mangaReader.positions')) || {}; } catch (error) { return {}; }
}
// Flipping pages quickly would call into the native bridge on every flip; send only the settled page.
let positionTimer = null;
function flushReadingPosition() {
  clearTimeout(positionTimer);
  positionTimer = null;
  if (!state.projectKey) return;
  const positions = readPositions();
  positions[state.projectKey] = { index: state.currentPageIndex, mode: state.readingMode, v: 2 };
  localStorage.setItem('mangaReader.positions', JSON.stringify(positions));
  if (state.native && window.AndroidBridge?.setReadingPosition) window.AndroidBridge.setReadingPosition(state.currentPageIndex);
}
function saveReadingPosition() {
  clearTimeout(positionTimer);
  positionTimer = setTimeout(flushReadingPosition, 250);
}
document.addEventListener('visibilitychange', () => { if (document.hidden) flushReadingPosition(); });
window.addEventListener('pagehide', flushReadingPosition);
// The native library is the source of truth for the page; the reading mode is remembered per comic here.
function restoreReadingPosition(key, count, preferredIndex) {
  const saved = readPositions()[key];
  const index = Number.isInteger(preferredIndex) ? preferredIndex : saved?.index;
  state.currentPageIndex = Number.isInteger(index) ? Math.max(0, Math.min(count - 1, index)) : 0;
  // Before comic/manga existed, "manga" meant page-by-page left to right, which is what comic is now.
  const savedMode = saved?.v === 2 || saved?.mode !== 'manga' ? saved?.mode : 'comic';
  state.readingMode = ['comic', 'manga'].includes(savedMode) ? savedMode : 'webtoon';
  document.querySelectorAll('.layout-btn[data-reading-mode]').forEach((button) => button.classList.toggle('active', button.dataset.readingMode === state.readingMode));
}
// One page per image in archive order; JSON pages attach by basename, or by order when none match (desktop rule).
function buildPagesFromImages(jsonPages, files) {
  const byName = new Map();
  jsonPages.forEach((page) => {
    byName.set(page.fullPath.toLowerCase(), page);
    if (!byName.has(pathBase(page.fullPath))) byName.set(pathBase(page.fullPath), page);
  });
  const used = new Set();
  const matches = files.map((file) => {
    const page = byName.get(file.name.toLowerCase()) || byName.get(pathBase(file.name));
    if (!page || used.has(page)) return undefined;
    used.add(page);
    return page;
  });
  if (jsonPages.length && !used.size) jsonPages.forEach((page, index) => { if (files[index]) matches[index] = page; });
  return files.map((file, index) => {
    const page = matches[index] || ensurePageObjects([{ filename: file.name, blocks: [] }])[0];
    page.imageName = file.name;
    page.imageUrl = file.imageUrl;
    return page;
  });
}
function onNativeProject(payload) {
  try {
    const project = JSON.parse(payload);
    const files = project.files.map((file) => ({ name: file.name, imageUrl: file.url || '' })).filter((file) => IMAGE_PATTERN.test(file.name));
    const projectData = project.json ? JSON.parse(project.json) : null;
    const pages = buildPagesFromImages(inferProjectPages(projectData, buildFileMap(files), project.jsonName), files);
    if (!pages.length) { setStatus('Không tìm thấy ảnh trong truyện.'); return; }
    state.projectKey = project.key;
    state.projectFolderName = project.name;
    state.projectFileName = project.jsonName || `${project.name.replace(/\.(cbz|cbr|zip|rar)$/i, '')}.json`;
    state.projectData = projectData || { pages: pages.map((page) => ({ filename: page.filename, blocks: page.blocks })) };
    state.pages = pages;
    state.layerUrls = {};
    forgetLayerImages();
    restoreReadingPosition(project.key, pages.length, project.savedIndex);
    state.native = true;
    state.selectedPageIndex = state.currentPageIndex;
    state.selectedBlockIndex = null;
    state.autoFitDone = false;
    hideLibrary();
    renderPages();
    setStatus(project.json ? `Đã mở ${project.name} với ${pages.length} trang.` : `Đã mở ${project.name} (${pages.length} trang), không có JSON. Bấm "Tải JSON" để chọn bản dịch.`);
  } catch (error) { console.error(error); setStatus('Không thể đọc dữ liệu truyện hoặc JSON.'); }
}
function onNativeImage(name, url) {
  state.pages.forEach((page, index) => {
    if ((page.imageName || '').toLowerCase() !== name.toLowerCase()) return;
    page.imageUrl = url;
    if (Math.abs(index - state.currentPageIndex) <= 1) queuePageRender(index); else schedulePendingRender();
  });
}
window.onNativeProject = onNativeProject;
window.onNativeImage = onNativeImage;
window.onNativeError = (message) => setStatus(message);
window.onNativeNotice = (message) => setStatus(message);
// The update button first checks GitHub, then (when a newer APK exists) turns into the install button.
const libraryUpdateBtn = document.getElementById('libraryUpdateBtn');
let updateReady = false;
window.onUpdateInfo = (json) => {
  const info = JSON.parse(json);
  libraryUpdateBtn.disabled = false;
  if (info.error) { setStatus(info.error); return; }
  const current = window.AndroidBridge?.getAppVersion?.() || '';
  if (!info.newer) { setStatus(`Đang dùng bản mới nhất (${current}).`); return; }
  if (!info.hasApk) { setStatus(`Bản ${info.tag} chưa có file APK.`); return; }
  updateReady = true;
  libraryUpdateBtn.textContent = `Cài ${info.tag}`;
  setStatus(`Có bản ${info.tag} (đang dùng ${current}). Bấm "Cài ${info.tag}" để tải và cài đặt.`);
};
window.onUpdateProgress = (percent) => setStatus(`Đang tải bản cập nhật... ${percent}%`);
window.onUpdateInstall = (status, message) => {
  libraryUpdateBtn.disabled = false;
  setStatus(status === 'ready' ? 'Đã tải xong. Làm theo hướng dẫn của Android để cài đặt.' : message);
};
function onUpdateButton() {
  const bridge = window.AndroidBridge;
  if (!bridge?.checkUpdate) { setStatus('Chỉ cập nhật được trong ứng dụng Android.'); return; }
  libraryUpdateBtn.disabled = true;
  if (updateReady) { setStatus('Đang tải bản cập nhật...'); bridge.installUpdate(); }
  else { setStatus('Đang kiểm tra cập nhật...'); bridge.checkUpdate(); }
}
// Scans and cover generation report in bursts; redraw the library at most every 400 ms.
let libraryRefreshTimer = null;
window.onNativeLibraryChanged = () => {
  clearTimeout(libraryRefreshTimer);
  libraryRefreshTimer = setTimeout(() => { if (!libraryEl.classList.contains('hidden')) renderLibrary(); }, 400);
};
window.onNativeJson = (name, text) => {
  try {
    const data = JSON.parse(text);
    const imageKey = (page) => pathBase(page.imageName || page.filename);
    const existing = new Map(state.pages.map((page) => [imageKey(page), { name: page.imageName || page.filename }]));
    const incoming = inferProjectPages(data, existing, name);
    const byName = new Map(incoming.map((page) => [pathBase(page.fullPath), page]));
    let sources = state.pages.map((page) => byName.get(imageKey(page)));
    if (incoming.length && !sources.some(Boolean)) sources = state.pages.map((_, index) => incoming[index]);
    let matched = 0;
    state.pages.forEach((page, index) => {
      const source = sources[index];
      // Pages the new JSON doesn't mention end up empty, matching what Save will write.
      page.blocks = source ? source.blocks : [];
      page.cleanLayer = source ? source.cleanLayer : '';
      if (source) { page.image_size = source.image_size; matched++; }
    });
    if (!matched) { setStatus(`${name} không khớp với trang nào trong truyện.`); return; }
    state.projectData = data;
    state.projectFileName = name;
    state.layerUrls = {};
    forgetLayerImages();
    redrawPages();
    setStatus(`Đã tải ${name}: khớp ${matched}/${state.pages.length} trang.`);
  } catch (error) { console.error(error); setStatus('File JSON không hợp lệ.'); }
};
// Sent by the app after onNativeJson when the project is a .mgt: {"inpaint/page.webp": "content-url", ...}.
window.onNativeLayers = (payload) => {
  try {
    state.layerUrls = JSON.parse(payload) || {};
    forgetLayerImages();
    const used = state.pages.filter((page) => layerUrlForPage(page, state.layerUrls)).length;
    redrawPages();
    setStatus(used ? `Đã nạp lớp inpaint cho ${used} trang.` : 'File .mgt không có lớp inpaint khớp với các trang đang mở.');
  } catch (error) { console.error(error); setStatus('Không đọc được lớp inpaint.'); }
};
window.onNativeFont = (name, base64) => {
  const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
  loadCustomFontsFromFiles([new File([bytes], name)]);
};
const IMAGE_PATTERN = /\.(png|jpg|jpeg|webp|bmp)$/i;
const pathBase = (value) => String(value).split(/[\\/]/).pop().toLowerCase();
const naturalCompare = (a, b) => a.localeCompare(b, undefined, { numeric: true });
function attachImageDataToPages(files, pages) {
  const fileMap = buildFileMap(files);
  let matches = pages.map((page) => fileMap.get(page.filename.toLowerCase()) || fileMap.get(page.fullPath.toLowerCase()));
  if (pages.length && !matches.some(Boolean)) {
    // Desktop falls back to page order when no filename matches.
    const images = files.filter((file) => IMAGE_PATTERN.test(file.name)).sort((a, b) => naturalCompare(a.name, b.name));
    matches = pages.map((_, index) => images[index]);
  }
  return pages.map((page, index) => {
    const file = matches[index];
    if (!file) return page;
    page.imageFile = file;
    page.imageUrl = URL.createObjectURL(file);
    return page;
  });
}
// A single-page project is named after its image: book.json belongs to book.<ext>.
function pageNameForSinglePage(jsonName, fileMap) {
  const stem = pathBase(String(jsonName || '').replace(/\.json$/i, ''));
  const images = Array.from(fileMap.values()).map((file) => file.name).filter((name) => IMAGE_PATTERN.test(name)).sort(naturalCompare);
  return images.find((name) => pathBase(name).replace(/\.[^.]+$/, '') === stem) || images[0] || `${stem || 'page'}.jpg`;
}
// Boundary normalizer: every supported JSON form becomes pages of { filename, image_size, blocks }.
function inferProjectPages(projectData, fileMap, jsonName = '') {
  const isBlock = (item) => item && typeof item === 'object' && !Array.isArray(item.blocks) && ('rect' in item || 'bounds' in item || 'text' in item);
  if (Array.isArray(projectData)) {
    if (projectData.some((item) => item && Array.isArray(item.blocks))) return ensurePageObjects(projectData);
    // A root array of block objects is one page, as the desktop loads it.
    if (projectData.length && projectData.every(isBlock)) return ensurePageObjects([{ filename: pageNameForSinglePage(jsonName, fileMap), blocks: projectData }]);
  } else if (projectData && typeof projectData === 'object') {
    if (Array.isArray(projectData.pages)) return ensurePageObjects(projectData.pages);
    if (Array.isArray(projectData.blocks)) return ensurePageObjects([{ filename: projectData.filename || pageNameForSinglePage(jsonName, fileMap), image_size: projectData.image_size, blocks: projectData.blocks }]);
    const candidates = [];
    Object.keys(projectData).forEach((key) => { const value = projectData[key]; if (value && Array.isArray(value) && value.some((item) => item && item.blocks)) candidates.push(...value); });
    if (candidates.length) return ensurePageObjects(candidates);
  }
  const files = Array.from(fileMap.values()).filter((file) => IMAGE_PATTERN.test(file.name)).sort((a, b) => naturalCompare(a.name, b.name)).map((file) => ({ filename: file.name, image: file.name }));
  return ensurePageObjects(files);
}
function readProjectAsJson(file) { return file.text().then((text) => JSON.parse(text)); }
let pendingFolderFiles = null;
function openProjectFromFiles(files) {
  if (!files || !files.length) { setStatus('Chưa có file nào được chọn'); return; }
  if (window.AndroidBridge?.listArchives) {
    const archives = JSON.parse(window.AndroidBridge.listArchives());
    if (archives.length) {
      pendingFolderFiles = files;
      const select = document.getElementById('archiveSelect');
      select.replaceChildren(...archives.map((name) => new Option(name, name)));
      document.getElementById('archiveModal').classList.remove('hidden');
      return;
    }
  }
  openFolderFiles(files);
}
function openFolderFiles(files) {
  // A .mgt in the folder wins; its text and layers come from the app, which unzips it. Plain JSON is the fallback.
  const all = [...files];
  const mgtFile = window.AndroidBridge?.loadFolderMgt ? all.find((file) => file.name.toLowerCase().endsWith('.mgt')) : null;
  const projectFile = mgtFile || all.find((file) => file.name.toLowerCase().endsWith('.json'));
  if (!projectFile) { setStatus('Không tìm thấy file .mgt hoặc JSON trong thư mục.'); return; }
  const projectFolder = projectFile.webkitRelativePath ? projectFile.webkitRelativePath.split('/').slice(0, -1).join('/') : projectFile.name; state.projectFolderName = projectFolder || 'Thư mục đã chọn'; state.projectFileName = projectFile.name;
  (mgtFile ? Promise.resolve(null) : readProjectAsJson(projectFile)).then((projectData) => {
    const inferredPages = inferProjectPages(projectData, files, projectFile.name);
    state.pages = attachImageDataToPages(files, inferredPages);
    state.layerUrls = {};
    forgetLayerImages();
    state.projectKey = projectFolder || projectFile.name;
    state.native = false;
    state.projectData = projectData || { pages: state.pages.map((page) => ({ filename: page.filename, blocks: page.blocks })) };
    restoreReadingPosition(state.projectKey, state.pages.length); state.selectedPageIndex = state.currentPageIndex; state.selectedBlockIndex = null;
    state.autoFitDone = false;
    loadCustomFontsFromFiles(files);
    hideLibrary();
    setStatus(`Đã mở ${state.projectFolderName} với ${state.pages.length} trang.`); renderPages();
    if (mgtFile && !window.AndroidBridge.loadFolderMgt()) setStatus(`Không đọc được ${mgtFile.name}.`);
  }).catch((error) => { console.error(error); setStatus('Lỗi khi đọc file dự án.'); });
}
function openEditDialog(page, blockIndex) {
  const block = page.blocks[blockIndex];
  if (!block) return;
  const lang = langIndexForMode(state.displayMode);
  const style = resolveBlockStyle(block, lang);
  const set = (id, value) => { document.getElementById(id).value = value; };
  const check = (id, value) => { document.getElementById(id).checked = Boolean(value); };
  set('blockTextInput', block.text || '');
  set('blockTranslation1Input', getTranslation(block, 0));
  set('blockTranslation2Input', getTranslation(block, 1));
  set('blockFontInput', style.family);
  set('blockSizeInput', String(Math.round(fontSizeForSlot(block, lang))));
  document.getElementById('blockSizeLabel').textContent = `Cỡ chữ (${['gốc', 'dịch 1', 'dịch 2'][lang]})`;
  set('blockColorInput', style.color);
  set('blockOutlineInput', style.outlineColor);
  set('blockGlowInput', style.glowColor);
  set('blockModeInput', String(parseNumber(block.text_render_mode ?? block.render_mode, 0)));
  set('blockOutlineSizeInput', String(parseNumber(block.outline_thickness ?? block.outline_size, 4)));
  set('blockHAlignInput', ['left', 'center', 'right', 'justify'].includes(style.hAlign) ? style.hAlign : 'center');
  set('blockVAlignInput', ['top', 'center', 'bottom'].includes(style.vAlign) ? style.vAlign : 'center');
  check('blockBoldInput', style.bold);
  check('blockItalicInput', style.italic);
  check('blockUnderlineInput', style.underline);
  check('blockHasOutlineInput', block.has_outline ?? true);
  check('blockHasGlowInput', block.has_glow);
  check('blockVerticalInput', isVerticalForMode(block, state.displayMode));
  editModal.classList.remove('hidden');
  editModal.dataset.pageIndex = String(state.currentPageIndex);
  editModal.dataset.blockIndex = String(blockIndex);
  editModal.dataset.lang = String(lang);
}
function closeEditDialog() { editModal.classList.add('hidden'); }
function closeFindDialog() { findModal.classList.add('hidden'); }
// Writes the three text slots the way MangaEditor stores them; a changed slot loses its stale rich-text HTML.
function writeSlotTexts(block, values) {
  const previous = [block.text || '', getTranslation(block, 0), getTranslation(block, 1)];
  block.text = values[0];
  const translations = Array.isArray(block.translations) ? [...block.translations] : [];
  translations[0] = values[1];
  if (values[2] || translations.length > 1) translations[1] = values[2];
  block.translations = translations;
  ['translation_1', 'translation_2', 'trans_1', 'trans_2'].forEach((key) => delete block[key]);
  values.forEach((value, slot) => { if (value !== previous[slot] && block.html_text) delete block.html_text[slot]; });
}
function setVerticalForSlot(block, slot, value) {
  const raw = block.vertical_text;
  const map = raw && typeof raw === 'object' ? { 0: Boolean(raw[0]), 1: Boolean(raw[1]), 2: Boolean(raw[2]) } : { 0: Boolean(raw), 1: Boolean(raw), 2: Boolean(raw) };
  map[slot] = value;
  block.vertical_text = map;
}
function saveCurrentBlockFromDialog(event) {
  event.preventDefault();
  const pageIndex = Number(editModal.dataset.pageIndex ?? state.currentPageIndex);
  const blockIndex = Number(editModal.dataset.blockIndex ?? state.selectedBlockIndex ?? 0);
  const page = state.pages[pageIndex];
  if (!page || !page.blocks[blockIndex]) return;
  const block = page.blocks[blockIndex];
  const value = (id) => document.getElementById(id).value;
  const checked = (id) => document.getElementById(id).checked;
  writeSlotTexts(block, [value('blockTextInput'), value('blockTranslation1Input'), value('blockTranslation2Input')]);
  block.font_family = value('blockFontInput');
  setFontSizeForSlot(block, Number(editModal.dataset.lang || 0), Number(value('blockSizeInput')));
  block.text_color = value('blockColorInput');
  block.outline_color = value('blockOutlineInput');
  block.glow_color = value('blockGlowInput');
  block.text_render_mode = Number(value('blockModeInput') || 0);
  block.outline_thickness = Math.round(Number(value('blockOutlineSizeInput')) || 0);
  delete block.outline_size;
  block.has_outline = checked('blockHasOutlineInput');
  block.has_glow = checked('blockHasGlowInput');
  if (block.has_glow && !block.glow_thickness) block.glow_thickness = 10;
  block.font_bold = checked('blockBoldInput');
  block.font_italic = checked('blockItalicInput');
  block.font_underline = checked('blockUnderlineInput');
  block.h_align = value('blockHAlignInput');
  block.v_align = value('blockVAlignInput');
  setVerticalForSlot(block, Number(editModal.dataset.lang || 0), checked('blockVerticalInput'));
  closeEditDialog();
  requestAnimationFrame(() => redrawPage(pageIndex));
  setStatus(`Đã lưu khối ${blockIndex + 1} trên trang ${pageIndex + 1}.`);
}
function deleteCurrentBlock() {
  const pageIndex = Number(editModal.dataset.pageIndex ?? state.currentPageIndex);
  const blockIndex = Number(editModal.dataset.blockIndex ?? state.selectedBlockIndex ?? 0);
  const page = state.pages[pageIndex];
  if (!page || !page.blocks[blockIndex]) return;
  // Splicing the block also removes its text_render_mode, mask_polygons and mask_rects with it.
  page.blocks.splice(blockIndex, 1);
  if (state.selectedPageIndex === pageIndex && state.selectedBlockIndex === blockIndex) state.selectedBlockIndex = null;
  closeEditDialog();
  requestAnimationFrame(() => redrawPage(pageIndex));
  setStatus(`Đã xoá khối trên trang ${pageIndex + 1}.`);
}
function replaceAcrossAllPages() {
  const findText = document.getElementById('findTextInput').value;
  const replaceText = document.getElementById('replaceTextInput').value;
  if (!findText) { findResult.textContent = 'Nhập từ khóa cần tìm.'; return; }
  let count = 0;
  state.pages.forEach((page) => {
    page.blocks.forEach((block) => {
      const previous = [block.text || '', getTranslation(block, 0), getTranslation(block, 1)];
      const next = previous.map((text) => text.replaceAll(findText, replaceText));
      if (next.every((text, slot) => text === previous[slot])) return;
      count += 1;
      writeSlotTexts(block, next);
    });
  });
  findResult.textContent = `Đã thay ${count} khối.`;
  redrawPages();
  setStatus(`Thay thế xong: ${count} khối.`);
}
function downloadProjectJson() {
  if (!state.projectData) { setStatus('Chưa có dự án để lưu.'); return; }
  const json = JSON.stringify(state.projectData, null, 2);
  const filename = state.projectFileName || 'manga_project.json';
  // WebView has no download manager for blob URLs, so save through the native SAF bridge.
  if (window.AndroidBridge && typeof window.AndroidBridge.saveProject === 'function') {
    // The project is always a .mgt beside the archive; the archive itself is never written.
    const mgtName = /\.mgt$/i.test(filename) ? filename : `${state.projectFolderName.replace(/\.(cbz|cbr|zip|rar|json)$/i, '') || 'manga_project'}.mgt`;
    const target = window.AndroidBridge.saveProject(json, mgtName);
    if (!target) { setStatus(`Lưu thất bại: không ghi được ${mgtName}.`); return; }
    state.projectFileName = mgtName;
    setStatus(target === 'folder' ? `Đã lưu ${mgtName} trong thư mục dự án.` : `Đã lưu vào ${mgtName} (giữ nguyên lớp inpaint).`);
    return;
  }
  const blob = new Blob([json], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  setStatus(`Đã xuất ${a.download}.`);
}
function setFontSizeForSlot(block, slot, value) {
  const sizes = {};
  for (let index = 0; index < 3; index++) sizes[String(index)] = Math.round(fontSizeForSlot(block, index));
  sizes[String(slot)] = Math.max(1, Math.round(value) || 12);
  block.font_sizes = sizes;
  block.font_size = sizes['0'];
  delete block.fontSize;
}
function adjustFontSizeForAllBlocks(delta) {
  if (!state.pages.length) { setStatus('Chưa có dự án để chỉnh cỡ chữ.'); return; }
  if (state.displayMode === 0) { setStatus('Chuyển sang chế độ văn bản hoặc bản dịch để chỉnh cỡ chữ.'); return; }
  const slot = langIndexForMode(state.displayMode);
  state.pages.forEach((page) => {
    page.blocks.forEach((block) => setFontSizeForSlot(block, slot, fontSizeForSlot(block, slot) + delta));
  });
  redrawPages();
  setStatus(`Đã ${delta > 0 ? 'tăng' : 'giảm'} cỡ chữ ${['văn bản gốc', 'bản dịch 1', 'bản dịch 2'][slot]} của toàn bộ khối.`);
}
function currentReferencePage() {
  return state.pages[state.currentPageIndex] || state.pages[0] || null;
}
function fitWidth(announce = true) {
  const page = currentReferencePage();
  const width = page && (page.naturalWidth || page.image_size?.[0]);
  if (!width) { if (announce) setStatus('Chưa có trang nào để canh vừa.'); return; }
  // Remember how far into the current page the view is, so a rescale keeps the same spot on screen.
  const card = pageCards[state.currentPageIndex];
  const before = card?.getBoundingClientRect();
  const fraction = before && before.height > 0 ? -before.top / before.height : 0;
  const containerWidth = pageContainer.clientWidth || window.innerWidth || width;
  state.zoom = Math.min(4, Math.max(0.2, Number((containerWidth / width).toFixed(2))));
  redrawPages();
  if (card && state.readingMode === 'webtoon') {
    const after = card.getBoundingClientRect();
    window.scrollBy(0, after.top + fraction * after.height);
  }
  if (announce) setStatus('Đã canh vừa chiều ngang.');
}
function requestFontImport() {
  if (window.AndroidBridge?.pickFonts) window.AndroidBridge.pickFonts(); else setStatus('Chỉ nhập được font trong ứng dụng Android.');
}
function attachButtonEvents() {
  openFolderBtn.addEventListener('click', () => folderPicker.click());
  document.getElementById('importFontBtn').addEventListener('click', requestFontImport);
  document.getElementById('openArchiveBtn').addEventListener('click', () => {
    if (window.AndroidBridge?.pickArchive) window.AndroidBridge.pickArchive();
    else setStatus('Chọn thư mục chứa file nén để mở truyện.');
  });
  document.getElementById('confirmArchiveBtn').addEventListener('click', () => {
    const archive = document.getElementById('archiveSelect').value;
    document.getElementById('archiveModal').classList.add('hidden');
    window.AndroidBridge.openProject(archive);
    setStatus(`Đang mở ${archive}...`);
  });
  document.getElementById('openPlainFolderBtn').addEventListener('click', () => {
    document.getElementById('archiveModal').classList.add('hidden');
    if (pendingFolderFiles) openFolderFiles(pendingFolderFiles);
    pendingFolderFiles = null;
  });
  document.getElementById('cancelArchiveBtn').addEventListener('click', () => document.getElementById('archiveModal').classList.add('hidden'));
  loadJsonBtn.addEventListener('click', () => {
    if (!state.pages.length) { setStatus('Mở truyện trước khi tải JSON.'); return; }
    if (window.AndroidBridge?.pickJson) window.AndroidBridge.pickJson(); else setStatus('Không tìm thấy cầu nối AndroidBridge.');
  });
  saveBtn.addEventListener('click', () => downloadProjectJson());
  document.querySelectorAll('.mode-btn').forEach((button) => { button.addEventListener('click', () => { applyDisplayMode(Number(button.dataset.mode)); redrawPages(); }); });
  document.getElementById('editModeBtn').addEventListener('click', (event) => {
    state.editMode = !state.editMode;
    event.currentTarget.textContent = state.editMode ? 'Đang sửa' : 'Chỉnh sửa';
    event.currentTarget.classList.toggle('active', state.editMode);
    setStatus(state.editMode ? 'Chế độ chỉnh sửa: nhấn giữ một khối văn bản để sửa.' : 'Chế độ đọc: nhấn giữ không mở hộp thoại sửa.');
  });
  document.getElementById('findBtn').addEventListener('click', () => { findModal.classList.remove('hidden'); document.getElementById('findTextInput').focus(); });
  document.getElementById('closeEditModal').addEventListener('click', closeEditDialog);
  document.getElementById('cancelEditBtn').addEventListener('click', closeEditDialog);
  document.getElementById('deleteBlockBtn').addEventListener('click', deleteCurrentBlock);
  document.getElementById('closeFindModal').addEventListener('click', closeFindDialog);
  document.getElementById('cancelFindBtn').addEventListener('click', closeFindDialog);
  document.getElementById('applyFindBtn').addEventListener('click', replaceAcrossAllPages);
  document.getElementById('findModal').addEventListener('click', (event) => { if (event.target === findModal) closeFindDialog(); });
  document.getElementById('editModal').addEventListener('click', (event) => { if (event.target === editModal) closeEditDialog(); });
  editForm.addEventListener('submit', saveCurrentBlockFromDialog);
  folderPicker.addEventListener('change', (event) => { const files = event.target.files ? [...event.target.files] : []; if (!files.length) return; openProjectFromFiles(files); });
  window.addEventListener('scroll', () => {
    if (state.readingMode !== 'webtoon' || !state.pages.length || Date.now() < state.scrollLockUntil) return;
    const index = pageCards.findIndex((card) => card.getBoundingClientRect().bottom > window.innerHeight * 0.4);
    if (index < 0 || index === state.currentPageIndex) return;
    state.currentPageIndex = index;
    updateActivePageClasses();
    renderNearbyPages();
    schedulePendingRender();
    saveReadingPosition();
  }, { passive: true });
  document.getElementById('fitWidthBtn').addEventListener('click', () => fitWidth());
  // Rotating the phone changes the width, never the keyboard; refit once the new size settles.
  let lastViewportWidth = window.innerWidth;
  let refitTimer = null;
  window.addEventListener('resize', () => {
    if (Math.abs(window.innerWidth - lastViewportWidth) < 20) return;
    clearTimeout(refitTimer);
    refitTimer = setTimeout(() => {
      lastViewportWidth = window.innerWidth;
      if (state.pages.length) fitWidth(false);
    }, 120);
  });
  document.getElementById('fontSizeUpBtn').addEventListener('click', () => adjustFontSizeForAllBlocks(1));
  document.getElementById('fontSizeDownBtn').addEventListener('click', () => adjustFontSizeForAllBlocks(-1));
  document.querySelectorAll('.layout-btn[data-reading-mode]').forEach((button) => { button.addEventListener('click', () => { state.readingMode = button.dataset.readingMode; document.querySelectorAll('.layout-btn[data-reading-mode]').forEach((btn) => btn.classList.toggle('active', btn === button)); applyLayoutClasses(); saveReadingPosition(); }); });
  document.getElementById('prevPageBtn').addEventListener('click', () => goToPage(-1));
  document.getElementById('nextPageBtn').addEventListener('click', () => goToPage(1));
  rotationLockBtn.addEventListener('click', () => {
    const locked = !rotationLockBtn.classList.contains('active');
    rotationLockBtn.classList.toggle('active', locked);
    rotationLockBtn.textContent = locked ? '🔒 Đã khoá xoay' : '🔓 Xoay tự do';
    if (window.AndroidBridge && typeof window.AndroidBridge.setOrientationLocked === 'function') {
      window.AndroidBridge.setOrientationLocked(locked);
      setStatus(locked ? 'Đã khoá xoay màn hình.' : 'Đã mở khoá xoay màn hình.');
    } else {
      setStatus('Không tìm thấy cầu nối AndroidBridge, không thể khoá xoay.');
    }
  });
}
function formatAgo(timestamp) {
  const minutes = Math.floor((Date.now() - timestamp) / 60000);
  if (!timestamp || minutes < 1) return 'vừa xong';
  if (minutes < 60) return `${minutes} phút trước`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)} giờ trước`;
  return `${Math.floor(minutes / 1440)} ngày trước`;
}
function formatSize(bytes) {
  if (!bytes) return '';
  const units = ['B', 'KB', 'MB', 'GB'];
  let value = Number(bytes);
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
  return `${value >= 100 || unit === 0 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}
const HOME_SHELF_SIZE = 3;
let libraryView = 'home';
let libraryEntries = [];
const bookTitle = (entry) => String(entry.name || '').replace(/\.(cbz|cbr|zip|rar)$/i, '');
// An imported book has no progress until it is opened for the first time.
function progressOf(entry) {
  const total = Number(entry.total) || 0;
  const started = Number(entry.lastOpened) > 0;
  const page = Math.min(Number(entry.page) || 0, Math.max(total - 1, 0));
  return { total, started, page, percent: started && total ? Math.round(((page + 1) / total) * 100) : 0 };
}
function libraryOrder() { return [...libraryEntries].sort((a, b) => naturalCompare(bookTitle(a), bookTitle(b))); }
function recentOrder() { return libraryEntries.filter((entry) => Number(entry.lastOpened) > 0).sort((a, b) => b.lastOpened - a.lastOpened); }
function openLibraryBook(entry) {
  setStatus(`Đang mở ${bookTitle(entry)}...`);
  window.AndroidBridge.openLibraryEntry(entry.id);
}
// Cover with its progress bar directly underneath, shared by shelf cards and list rows.
function buildCoverBlock(entry) {
  const block = document.createElement('div');
  block.className = 'cover-block';
  const placeholder = () => { const empty = document.createElement('div'); empty.className = 'book-cover empty'; empty.textContent = '📖'; return empty; };
  if (entry.cover) {
    const cover = document.createElement('img');
    cover.className = 'book-cover';
    cover.alt = '';
    cover.loading = 'lazy';
    cover.src = entry.cover;
    cover.onerror = () => cover.replaceWith(placeholder());
    block.appendChild(cover);
  } else {
    block.appendChild(placeholder());
  }
  const bar = document.createElement('div');
  bar.className = 'book-progress';
  const fill = document.createElement('span');
  fill.style.width = `${progressOf(entry).percent}%`;
  bar.appendChild(fill);
  block.appendChild(bar);
  return block;
}
function buildHomeCard(entry) {
  const progress = progressOf(entry);
  const card = document.createElement('div');
  card.className = 'book-card';
  const title = document.createElement('div');
  title.className = 'book-title';
  title.textContent = bookTitle(entry);
  const meta = document.createElement('div');
  meta.className = 'book-meta';
  meta.textContent = progress.started ? `${progress.percent}%` : 'Chưa đọc';
  card.append(buildCoverBlock(entry), title, meta);
  card.addEventListener('click', () => openLibraryBook(entry));
  return card;
}
function buildListRow(entry) {
  const progress = progressOf(entry);
  const row = document.createElement('div');
  row.className = 'book-row';
  const info = document.createElement('div');
  info.className = 'book-info';
  const title = document.createElement('div');
  title.className = 'book-title';
  title.textContent = bookTitle(entry);
  const path = document.createElement('div');
  path.className = 'book-path';
  path.textContent = entry.displayPath || entry.path || '';
  const meta = document.createElement('div');
  meta.className = 'book-meta';
  const parts = [formatSize(entry.size)];
  parts.push(progress.started ? `Trang ${progress.page + 1} / ${progress.total || '?'} (${progress.percent}%)` : 'Chưa đọc');
  if (progress.started) parts.push(formatAgo(entry.lastOpened));
  meta.textContent = parts.filter(Boolean).join(' · ');
  info.append(title, path, meta);
  row.append(buildCoverBlock(entry), info);
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.className = 'library-remove';
  remove.textContent = '✕';
  let resetTimer = null;
  remove.addEventListener('click', (event) => {
    event.stopPropagation();
    if (!remove.classList.contains('confirm')) {
      remove.classList.add('confirm');
      remove.textContent = 'Xoá?';
      resetTimer = setTimeout(() => { remove.classList.remove('confirm'); remove.textContent = '✕'; }, 3000);
      return;
    }
    clearTimeout(resetTimer);
    window.AndroidBridge.removeLibraryEntry(entry.id);
    renderLibrary();
  });
  row.appendChild(remove);
  row.addEventListener('click', () => openLibraryBook(entry));
  return row;
}
function fillShelf(kind, entries) {
  const shelf = libraryHome.querySelector(`[data-shelf="${kind}"]`);
  shelf.querySelector('.shelf-count').textContent = entries.length ? `(${entries.length})` : '';
  shelf.querySelector('.shelf-more').hidden = !entries.length;
  const row = shelf.querySelector('.shelf-row');
  row.replaceChildren();
  if (!entries.length) {
    const empty = document.createElement('div');
    empty.className = 'shelf-empty';
    empty.textContent = kind === 'recent' ? 'Chưa đọc truyện nào.' : 'Thư viện trống. Bấm "+ Thư mục" để thêm cả thư mục truyện, hoặc "Mở file nén".';
    row.appendChild(empty);
    return;
  }
  entries.slice(0, HOME_SHELF_SIZE).forEach((entry) => row.appendChild(buildHomeCard(entry)));
}
function renderList() {
  const query = libraryFilter.value.trim().toLowerCase();
  const source = libraryView === 'recent' ? recentOrder() : libraryOrder();
  const entries = query ? source.filter((entry) => bookTitle(entry).toLowerCase().includes(query)) : source;
  libraryListItems.replaceChildren();
  if (!entries.length) {
    const empty = document.createElement('div');
    empty.className = 'library-empty';
    empty.textContent = query ? 'Không có truyện nào khớp.' : 'Chưa có truyện nào.';
    libraryListItems.appendChild(empty);
    return;
  }
  entries.forEach((entry) => libraryListItems.appendChild(buildListRow(entry)));
}
function renderLibrary() {
  libraryEntries = [];
  if (window.AndroidBridge?.getLibrary) {
    try { libraryEntries = JSON.parse(window.AndroidBridge.getLibrary()); } catch (error) { console.error(error); }
  }
  if (libraryView === 'home') {
    fillShelf('library', libraryOrder());
    fillShelf('recent', recentOrder());
  } else {
    renderList();
  }
}
function setLibraryView(view) {
  libraryView = view;
  libraryTitle.textContent = { home: 'Home', library: 'Library', recent: 'Recent' }[view];
  document.getElementById('libraryBackBtn').hidden = view === 'home';
  libraryHome.hidden = view !== 'home';
  libraryList.hidden = view === 'home';
  libraryFilter.value = '';
  libraryEl.scrollTop = 0;
  renderLibrary();
}
function showLibrary() {
  flushReadingPosition();
  document.getElementById('libraryCloseBtn').hidden = !state.pages.length;
  libraryMessage.textContent = '';
  setLibraryView('home');
  libraryEl.classList.remove('hidden');
}
function hideLibrary() { libraryEl.classList.add('hidden'); }
// Called by the native back button: dialogs first, then a list back to Home, then reader to Home, then let the app exit.
window.handleBack = () => {
  const openModal = [editModal, findModal, document.getElementById('archiveModal')].find((modal) => !modal.classList.contains('hidden'));
  if (openModal) { openModal.classList.add('hidden'); return true; }
  if (libraryEl.classList.contains('hidden')) { showLibrary(); return true; }
  if (libraryView !== 'home') { setLibraryView('home'); return true; }
  return false;
};
// Tap changes a numeric field by one step; holding repeats, so sizes never need the keyboard.
function attachStepperButtons() {
  document.querySelectorAll('.step-btn').forEach((button) => {
    const input = document.getElementById(button.dataset.stepTarget);
    const apply = () => {
      const min = input.min === '' ? -Infinity : Number(input.min);
      const max = input.max === '' ? Infinity : Number(input.max);
      input.value = String(Math.min(max, Math.max(min, (Number(input.value) || 0) + Number(button.dataset.step))));
    };
    let delay = null;
    let repeat = null;
    const stop = () => { clearTimeout(delay); clearInterval(repeat); };
    button.addEventListener('pointerdown', (event) => {
      event.preventDefault();
      apply();
      delay = setTimeout(() => { repeat = setInterval(apply, 80); }, 400);
    });
    ['pointerup', 'pointerleave', 'pointercancel'].forEach((type) => button.addEventListener(type, stop));
    button.addEventListener('click', (event) => { if (event.detail === 0) apply(); });
  });
}
// What was on screen last time (original, a translation, or image only) comes back on the next launch.
function applyDisplayMode(mode) {
  state.displayMode = mode;
  document.querySelectorAll('.mode-btn').forEach((button) => button.classList.toggle('active', Number(button.dataset.mode) === mode));
  localStorage.setItem('mangaReader.display', JSON.stringify({ mode, last: state.lastTranslationMode }));
}
function restoreDisplayMode() {
  try {
    const saved = JSON.parse(localStorage.getItem('mangaReader.display'));
    if (saved && [0, 1, 2, 3].includes(saved.mode)) {
      if ([1, 2, 3].includes(saved.last)) state.lastTranslationMode = saved.last;
      applyDisplayMode(saved.mode);
      return;
    }
  } catch (error) { console.warn('Không thể khôi phục chế độ hiển thị:', error); }
  applyDisplayMode(state.displayMode);
}
// Only swipes that start at the very top edge show the menu, so scrolling or flipping pages never pops it up.
// Hiding also works from anywhere on the menu itself, since a tall menu in landscape can cover the page.
function attachMenuSwipe() {
  let start = null;
  const overlayOpen = () => [editModal, findModal, document.getElementById('archiveModal')].some((modal) => !modal.classList.contains('hidden')) || !libraryEl.classList.contains('hidden');
  document.addEventListener('touchstart', (event) => {
    if (event.touches.length !== 1) { start = null; return; }
    const touch = event.touches[0];
    const topZone = Math.min(96, window.innerHeight * 0.15);
    start = {
      x: touch.clientX,
      y: touch.clientY,
      done: false,
      inTopZone: touch.clientY <= topZone,
      onMenu: !toolbar.classList.contains('collapsed') && toolbar.contains(event.target),
    };
  }, { passive: true });
  document.addEventListener('touchmove', (event) => {
    if (!start || start.done || event.touches.length !== 1 || overlayOpen()) return;
    const dx = event.touches[0].clientX - start.x;
    const dy = event.touches[0].clientY - start.y;
    if (Math.abs(dy) < 50 || Math.abs(dy) < Math.abs(dx) * 1.5) return;
    start.done = true;
    if (dy < 0 && (start.inTopZone || start.onMenu)) toolbar.classList.add('collapsed');
    else if (dy > 0 && start.inTopZone) toolbar.classList.remove('collapsed');
  }, { passive: true });
  ['touchend', 'touchcancel'].forEach((type) => document.addEventListener(type, () => { start = null; }, { passive: true }));
}
// A swipe moving right to left (dx < 0) advances in comic and goes back in manga.
function swipeFlip(dx) {
  const forward = state.readingMode === 'manga' ? dx > 0 : dx < 0;
  goToPage(forward ? 1 : -1);
}
// Swipes use touch events because touch-action lets the browser pan, which cancels pointer events mid-gesture.
function attachPageSwipe() {
  let start = null;
  pageContainer.addEventListener('touchstart', (event) => {
    if (!isPagedMode() || event.touches.length !== 1) { start = null; return; }
    const touch = event.touches[0];
    const wrap = event.target.closest?.('.page-canvas-wrap') || null;
    start = { x: touch.clientX, y: touch.clientY, wrap, scrollLeft: wrap ? wrap.scrollLeft : 0 };
  }, { passive: true });
  pageContainer.addEventListener('touchmove', (event) => { if (event.touches.length > 1) start = null; }, { passive: true });
  pageContainer.addEventListener('touchend', (event) => {
    const gesture = start;
    start = null;
    if (!gesture || event.touches.length || !isPagedMode()) return;
    const touch = event.changedTouches[0];
    const dx = touch.clientX - gesture.x;
    const dy = touch.clientY - gesture.y;
    // A zoomed-in page that scrolled sideways was panned, not flipped.
    const panned = gesture.wrap && Math.abs(gesture.wrap.scrollLeft - gesture.scrollLeft) > 2;
    if (panned || Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
    swipeFlip(dx);
  }, { passive: true });
}
function attachLibraryEvents() {
  document.getElementById('libraryBtn').addEventListener('click', showLibrary);
  document.getElementById('libraryCloseBtn').addEventListener('click', hideLibrary);
  document.getElementById('libraryOpenArchiveBtn').addEventListener('click', () => {
    if (window.AndroidBridge?.pickArchive) window.AndroidBridge.pickArchive(); else setStatus('Chỉ mở được file nén trong ứng dụng Android.');
  });
  document.getElementById('libraryOpenFolderBtn').addEventListener('click', () => folderPicker.click());
  document.getElementById('libraryImportFontBtn').addEventListener('click', requestFontImport);
  libraryUpdateBtn.addEventListener('click', onUpdateButton);
  document.getElementById('libraryAddFolderBtn').addEventListener('click', () => {
    if (window.AndroidBridge?.addLibraryFolder) window.AndroidBridge.addLibraryFolder(); else setStatus('Chỉ thêm được thư mục trong ứng dụng Android.');
  });
  document.getElementById('libraryRescanBtn').addEventListener('click', () => {
    if (window.AndroidBridge?.rescanLibrary) window.AndroidBridge.rescanLibrary(); else setStatus('Chỉ quét được trong ứng dụng Android.');
  });
  document.getElementById('libraryBackBtn').addEventListener('click', () => setLibraryView('home'));
  libraryHome.querySelectorAll('.shelf-head').forEach((head) => head.addEventListener('click', () => setLibraryView(head.parentElement.dataset.shelf)));
  libraryFilter.addEventListener('input', renderList);
}
attachButtonEvents(); attachLibraryEvents(); attachStepperButtons(); attachMenuSwipe(); attachPageSwipe(); attachCanvasGestureHandlers(); applyLayoutClasses(); setStatus('Sẵn sàng. Mở thư mục manga để bắt đầu.');
restoreDisplayMode();
showLibrary();
// Fonts the user imported earlier live in the app's storage; load them before any project asks for them.
if (window.AndroidBridge?.loadUserFonts) window.AndroidBridge.loadUserFonts();
