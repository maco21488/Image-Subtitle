const state = { pages: [], currentPageIndex: 0, displayMode: 1, editMode: false, zoom: 1, selectedBlockIndex: null, selectedPageIndex: null, projectFolderName: 'Chưa mở', projectFileName: '', fileMap: new Map(), projectData: null, readingMode: 'webtoon', autoFitDone: false, lastTranslationMode: 2 };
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
const loadedFontFamilies = new Set();

function resolveFontStack(fontFamily) {
  const name = String(fontFamily || 'sans-serif').replace(/"/g, '');
  return `"${name}"`;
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
  let best = -1;
  let bestDistance = Infinity;
  state.pages.forEach((page, index) => {
    const distance = Math.abs(index - state.currentPageIndex);
    if (page.imageUrl && !renderedPages.has(index) && distance < bestDistance) { best = index; bestDistance = distance; }
  });
  if (best < 0) return;
  queuePageRender(best);
  renderTimer = setTimeout(renderNextPending, 150);
}

function schedulePendingRender() {
  if (!renderTimer) renderTimer = setTimeout(renderNextPending, 150);
}

function setStatus(message) { statusBar.textContent = message; }
function parseNumber(value, fallback = 0) { const number = Number(value); return Number.isFinite(number) ? number : fallback; }
function normalizeRect(rectLike = {}) { if (Array.isArray(rectLike)) { const [x, y, width, height] = rectLike; return { x: parseNumber(x), y: parseNumber(y), width: parseNumber(width), height: parseNumber(height) }; } return { x: parseNumber(rectLike.x ?? rectLike.left ?? 0), y: parseNumber(rectLike.y ?? rectLike.top ?? 0), width: parseNumber(rectLike.width ?? rectLike.w ?? 0), height: parseNumber(rectLike.height ?? rectLike.h ?? 0) }; }
function ensurePageObjects(rawPages) { return rawPages.map((page, index) => { const imageFileName = page.filename || page.image || page.image_path || `page_${index + 1}.png`; const pageName = String(imageFileName).split(/[\\/]/).pop() || `page_${index + 1}`; const blocks = Array.isArray(page.blocks) ? page.blocks : []; return { id: page.id || `${index}-${pageName}`, filename: pageName, fullPath: page.filename || page.image || page.image_path || pageName, image_size: Array.isArray(page.image_size) ? page.image_size : [0, 0], blocks, imageUrl: '', imageFile: null, naturalWidth: 0, naturalHeight: 0 }; }); }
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
function drawPageCanvas(page, canvas, index) {
  const ctx = canvas.getContext('2d');
  const img = new Image();
  img.onload = () => {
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
    const dpr = window.devicePixelRatio || 1;
    const cssWidth = naturalWidth * state.zoom;
    const cssHeight = naturalHeight * state.zoom;
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
    ctx.setTransform(dpr * state.zoom, 0, 0, dpr * state.zoom, 0, 0);

    ctx.clearRect(0, 0, naturalWidth, naturalHeight);
    ctx.drawImage(img, 0, 0, naturalWidth, naturalHeight);
    if (state.displayMode !== 0) {
      page.blocks.forEach((block) => fillBlockMask(ctx, block));
      page.blocks.forEach((block, blockIndex) => {
        drawBlockLayer(ctx, block, state.displayMode, state.selectedPageIndex === index && state.selectedBlockIndex === blockIndex);
      });
    }
  };
  if (page.imageUrl) img.src = page.imageUrl; else { const placeholder = document.createElement('canvas'); placeholder.width = 900; placeholder.height = 1200; const pctx = placeholder.getContext('2d'); pctx.fillStyle = '#111827'; pctx.fillRect(0, 0, placeholder.width, placeholder.height); pctx.fillStyle = '#e5edf7'; pctx.font = '28px sans-serif'; pctx.fillText('No image: ' + page.filename, 40, 80); canvas.width = placeholder.width; canvas.height = placeholder.height; ctx.drawImage(placeholder, 0, 0); }
}
function renderPages() {
  clearTimeout(renderTimer);
  renderTimer = null;
  renderedPages.clear();
  pageContainer.innerHTML = '';
  pageCanvases.length = 0;
  pageCards.length = 0;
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
function redrawPages() {
  state.pages.forEach((page, index) => {
    const canvas = pageCanvases[index];
    if (canvas && renderedPages.has(index)) drawPageCanvas(page, canvas, index);
  });
}
function updateActivePageClasses() {
  pageCards.forEach((card, i) => card.classList.toggle('selected', i === state.currentPageIndex));
  mangaPageLabel.textContent = state.pages.length ? `${state.currentPageIndex + 1} / ${state.pages.length}` : '0 / 0';
}
function applyLayoutClasses() {
  pageContainer.classList.toggle('reading-manga', state.readingMode === 'manga');
  mangaNav.classList.toggle('visible', state.readingMode === 'manga');
  updateActivePageClasses();
}
function goToPage(delta) {
  if (!state.pages.length) return;
  state.currentPageIndex = Math.min(state.pages.length - 1, Math.max(0, state.currentPageIndex + delta));
  state.selectedPageIndex = state.currentPageIndex;
  updateActivePageClasses();
  renderNearbyPages();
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
      state.displayMode = state.lastTranslationMode || 2;
    } else {
      state.lastTranslationMode = state.displayMode;
      state.displayMode = 0;
    }
    document.querySelectorAll('.mode-btn').forEach((btn) => btn.classList.toggle('active', Number(btn.dataset.mode) === state.displayMode));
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
      state.selectedPageIndex = index; state.currentPageIndex = index; state.selectedBlockIndex = blockIndexAtStart;
      updateActivePageClasses();
      redrawPages();
      openEditDialog(page, blockIndexAtStart);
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

    if (state.readingMode === 'manga') {
      if (moved > 40 && Math.abs(dx) > Math.abs(dy) * 1.5) {
        goToPage(dx < 0 ? 1 : -1);
        return;
      }
      if (moved <= 8) {
        const rect = canvas.getBoundingClientRect();
        const tapX = event.clientX - rect.left;
        if (tapX < rect.width * 0.25) { goToPage(-1); return; }
        if (tapX > rect.width * 0.75) { goToPage(1); return; }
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
function saveReadingPosition() {
  if (!state.projectKey) return;
  localStorage.setItem('mangaReader.position', JSON.stringify({ key: state.projectKey, index: state.currentPageIndex, mode: state.readingMode }));
  if (window.AndroidBridge?.setReadingPosition) window.AndroidBridge.setReadingPosition(state.currentPageIndex);
}
function restoreReadingPosition(key, count) {
  try {
    const saved = JSON.parse(localStorage.getItem('mangaReader.position'));
    if (saved?.key === key && Number.isInteger(saved.index)) {
      state.currentPageIndex = Math.max(0, Math.min(count - 1, saved.index));
      state.readingMode = saved.mode === 'manga' ? 'manga' : 'webtoon';
      document.querySelectorAll('.layout-btn[data-reading-mode]').forEach((button) => button.classList.toggle('active', button.dataset.readingMode === state.readingMode));
      return;
    }
  } catch (error) { console.warn('Không thể khôi phục trang đọc:', error); }
  state.currentPageIndex = 0;
}
function onNativeProject(payload) {
  try {
    const project = JSON.parse(payload);
    const files = project.files.map((file) => ({ name: file.name, imageUrl: file.url || '' }));
    const fileMap = buildFileMap(files);
    const projectData = project.json ? JSON.parse(project.json) : null;
    const pages = inferProjectPages(projectData, fileMap);
    if (!pages.length) { setStatus('Không tìm thấy ảnh trong truyện.'); return; }
    files.forEach((file) => { const basename = file.name.split('/').pop().toLowerCase(); if (!fileMap.has(basename)) fileMap.set(basename, file); });
    state.projectKey = project.key;
    state.projectFolderName = project.name;
    state.projectFileName = project.jsonName || `${project.name.replace(/\.(cbz|cbr|zip|rar)$/i, '')}.json`;
    state.projectData = projectData || { pages: pages.map((page) => ({ filename: page.filename, blocks: page.blocks })) };
    state.pages = pages.map((page) => {
      const file = fileMap.get(page.fullPath.toLowerCase()) || fileMap.get(page.filename.toLowerCase());
      page.imageUrl = file?.imageUrl || '';
      return page;
    });
    restoreReadingPosition(project.key, pages.length);
    if (Number.isInteger(project.savedIndex) && state.currentPageIndex === 0) state.currentPageIndex = Math.max(0, Math.min(pages.length - 1, project.savedIndex));
    state.selectedPageIndex = state.currentPageIndex;
    state.selectedBlockIndex = null;
    state.autoFitDone = false;
    renderPages();
    setStatus(project.json ? `Đã mở ${project.name} với ${pages.length} trang.` : `Đã mở ${project.name} (${pages.length} trang), không có JSON. Bấm "Tải JSON" để chọn bản dịch.`);
  } catch (error) { console.error(error); setStatus('Không thể đọc dữ liệu truyện hoặc JSON.'); }
}
function onNativeImage(name, url) {
  state.pages.forEach((page, index) => {
    if (page.fullPath.toLowerCase() !== name.toLowerCase() && !(page.fullPath === page.filename && page.filename.toLowerCase() === name.split('/').pop().toLowerCase())) return;
    page.imageUrl = url;
    if (Math.abs(index - state.currentPageIndex) <= 1) queuePageRender(index); else schedulePendingRender();
  });
}
window.onNativeProject = onNativeProject;
window.onNativeImage = onNativeImage;
window.onNativeError = (message) => setStatus(message);
window.onNativeJson = (name, text) => {
  try {
    const baseName = (value) => String(value).split(/[\\/]/).pop().toLowerCase();
    const data = JSON.parse(text);
    const incoming = new Map(inferProjectPages(data, new Map()).map((page) => [baseName(page.filename), page]));
    let matched = 0;
    state.pages.forEach((page) => {
      const source = incoming.get(baseName(page.filename));
      if (!source) return;
      page.blocks = source.blocks;
      page.image_size = source.image_size;
      matched++;
    });
    if (!matched) { setStatus(`${name} không khớp với trang nào trong truyện.`); return; }
    state.projectData = data;
    state.projectFileName = name;
    redrawPages();
    setStatus(`Đã tải ${name}: khớp ${matched}/${state.pages.length} trang.`);
  } catch (error) { console.error(error); setStatus('File JSON không hợp lệ.'); }
};
window.onNativeFont = (name, base64) => {
  const bytes = Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
  loadCustomFontsFromFiles([new File([bytes], name)]);
};
function attachImageDataToPages(files, pages) { const fileMap = buildFileMap(files); return pages.map((page) => { const candidate = fileMap.get(page.filename.toLowerCase()) || fileMap.get(page.fullPath.toLowerCase()); if (!candidate) return page; const url = URL.createObjectURL(candidate); page.imageFile = candidate; page.imageUrl = url; return page; }); }
function inferProjectPages(projectData, fileMap) { if (Array.isArray(projectData)) return ensurePageObjects(projectData); if (projectData && Array.isArray(projectData.pages)) return ensurePageObjects(projectData.pages); if (projectData && Array.isArray(projectData.blocks) && projectData.filename) return ensurePageObjects([projectData]); if (projectData && typeof projectData === 'object') { const candidates = []; Object.keys(projectData).forEach((key) => { const value = projectData[key]; if (value && Array.isArray(value) && value.some((item) => item && item.blocks)) candidates.push(...value); }); if (candidates.length) return ensurePageObjects(candidates); }
 const files = Array.from(fileMap.values()).filter((file) => /\.(png|jpg|jpeg|webp|bmp)$/i.test(file.name)).sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true })).map((file) => ({ filename: file.name, image: file.name })); return ensurePageObjects(files);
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
  const jsonFiles = [...files].filter((file) => file.name.toLowerCase().endsWith('.json'));
  if (!jsonFiles.length) { setStatus('Không tìm thấy file JSON trong thư mục.'); return; }
  const projectFile = jsonFiles[0]; const projectFolder = projectFile.webkitRelativePath ? projectFile.webkitRelativePath.split('/').slice(0, -1).join('/') : projectFile.name; state.projectFolderName = projectFolder || 'Thư mục đã chọn'; state.projectFileName = projectFile.name;
  readProjectAsJson(projectFile).then((projectData) => {
    const inferredPages = inferProjectPages(projectData, files);
    state.pages = attachImageDataToPages(files, inferredPages);
    state.projectKey = projectFolder || projectFile.name;
    state.projectData = projectData;
    restoreReadingPosition(state.projectKey, state.pages.length); state.selectedPageIndex = state.currentPageIndex; state.selectedBlockIndex = null;
    state.autoFitDone = false;
    loadCustomFontsFromFiles(files);
    setStatus(`Đã mở ${state.projectFolderName} với ${state.pages.length} trang.`); renderPages();
  }).catch((error) => { console.error(error); setStatus('Lỗi khi đọc file JSON.'); });
}
function openEditDialog(page, blockIndex) {
  const block = page.blocks[blockIndex];
  if (!block) return;
  const style = resolveBlockStyle(block);
  const lang = langIndexForMode(state.displayMode);
  const set = (id, value) => { document.getElementById(id).value = value; };
  const check = (id, value) => { document.getElementById(id).checked = Boolean(value); };
  set('blockTextInput', block.text || '');
  set('blockTranslation1Input', getTranslation(block, 0));
  set('blockTranslation2Input', getTranslation(block, 1));
  set('blockFontInput', style.family);
  set('blockSizeInput', String(Math.round(parseNumber(block.font_size, 12))));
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
  block.font_size = Math.round(Number(value('blockSizeInput')) || 12);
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
  redrawPages();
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
  redrawPages();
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
    const ok = window.AndroidBridge.saveProject(json, filename);
    setStatus(ok ? `Đã lưu ${filename}.` : `Lưu thất bại: không ghi được ${filename}.`);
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
function adjustFontSizeForAllBlocks(delta) {
  if (!state.pages.length) { setStatus('Chưa có dự án để chỉnh cỡ chữ.'); return; }
  state.pages.forEach((page) => {
    page.blocks.forEach((block) => {
      const current = parseNumber(block.font_size ?? 12, 12);
      block.font_size = Math.max(6, current + delta);
    });
  });
  redrawPages();
  setStatus(`Đã ${delta > 0 ? 'tăng' : 'giảm'} cỡ chữ toàn bộ khối.`);
}
function currentReferencePage() {
  return state.pages[state.currentPageIndex] || state.pages[0] || null;
}
function fitWidth() {
  const page = currentReferencePage();
  const width = page && (page.naturalWidth || page.image_size?.[0]);
  if (!width) { setStatus('Chưa có trang nào để canh vừa.'); return; }
  const containerWidth = pageContainer.clientWidth || window.innerWidth || width;
  state.zoom = Math.min(4, Math.max(0.2, Number((containerWidth / width).toFixed(2))));
  redrawPages();
  setStatus('Đã canh vừa chiều ngang.');
}
function attachButtonEvents() {
  openFolderBtn.addEventListener('click', () => folderPicker.click());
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
  document.querySelectorAll('.mode-btn').forEach((button) => { button.addEventListener('click', () => { state.displayMode = Number(button.dataset.mode); document.querySelectorAll('.mode-btn').forEach((btn) => btn.classList.toggle('active', btn === button)); redrawPages(); }); });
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
    if (state.readingMode !== 'webtoon' || !state.pages.length) return;
    const index = pageCards.findIndex((card) => card.getBoundingClientRect().bottom > window.innerHeight * 0.4);
    if (index < 0 || index === state.currentPageIndex) return;
    state.currentPageIndex = index;
    updateActivePageClasses();
    renderNearbyPages();
    saveReadingPosition();
  }, { passive: true });
  document.getElementById('fitWidthBtn').addEventListener('click', fitWidth);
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
attachButtonEvents(); attachCanvasGestureHandlers(); applyLayoutClasses(); setStatus('Sẵn sàng. Mở thư mục manga để bắt đầu.');
if (window.AndroidBridge?.restoreProject) window.AndroidBridge.restoreProject();
