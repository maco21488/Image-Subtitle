const state = {
  pages: [],
  currentPageIndex: 0,
  displayMode: 1,
  editMode: false,
  zoom: 1,
  selectedBlockIndex: null,
  selectedPageIndex: null,
  projectFolderName: 'Chưa mở',
  projectFileName: '',
  fileMap: new Map(),
  projectData: null,
};

const pageContainer = document.getElementById('pageContainer');
const statusBar = document.getElementById('statusBar');
const zoomSlider = document.getElementById('zoomSlider');
const zoomLabel = document.getElementById('zoomLabel');
const openFolderBtn = document.getElementById('openFolderBtn');
const refreshBtn = document.getElementById('refreshBtn');
const saveBtn = document.getElementById('saveBtn');
const folderPicker = document.getElementById('folderPicker');
const editModal = document.getElementById('editModal');
const findModal = document.getElementById('findModal');
const editForm = document.getElementById('editForm');
const findResult = document.getElementById('findResult');

function setStatus(message) {
  statusBar.textContent = message;
}

function updateZoomUI() {
  const percentage = Math.round(state.zoom * 100);
  zoomSlider.value = String(percentage);
  zoomLabel.textContent = `${percentage}%`;
}

function parseNumber(value, fallback = 0) {
  const number = Number(value);
  return Number.isFinite(number) ? number : fallback;
}

function normalizeRect(rectLike = {}) {
  return {
    x: parseNumber(rectLike.x ?? rectLike.left ?? 0),
    y: parseNumber(rectLike.y ?? rectLike.top ?? 0),
    width: parseNumber(rectLike.width ?? rectLike.w ?? 0),
    height: parseNumber(rectLike.height ?? rectLike.h ?? 0),
  };
}

function ensurePageObjects(rawPages) {
  return rawPages.map((page, index) => {
    const imageFileName = page.filename || page.image || page.image_path || `page_${index + 1}.png`;
    const pageName = String(imageFileName).split(/[\\/]/).pop() || `page_${index + 1}`;
    const blocks = Array.isArray(page.blocks) ? page.blocks : [];
    return {
      id: page.id || `${index}-${pageName}`,
      filename: pageName,
      fullPath: page.filename || page.image || page.image_path || pageName,
      image_size: Array.isArray(page.image_size) ? page.image_size : [0, 0],
      blocks,
      imageUrl: '',
      imageFile: null,
      naturalWidth: 0,
      naturalHeight: 0,
    };
  });
}

function findPageForFilename(filename) {
  const name = filename.toLowerCase();
  return state.pages.find((page) => page.filename.toLowerCase() === name || page.fullPath.toLowerCase().endsWith(name));
}

function readProjectAsJson(file) {
  return file.text().then((text) => JSON.parse(text));
}

function buildFileMap(files) {
  const map = new Map();
  for (const file of files) {
    map.set(String(file.name).toLowerCase(), file);
  }
  return map;
}

function inferProjectPages(projectData, fileMap) {
  if (Array.isArray(projectData)) {
    return ensurePageObjects(projectData);
  }

  if (projectData && Array.isArray(projectData.pages)) {
    return ensurePageObjects(projectData.pages);
  }

  if (projectData && Array.isArray(projectData.blocks) && projectData.filename) {
    return ensurePageObjects([projectData]);
  }

  if (projectData && typeof projectData === 'object') {
    const candidates = [];
    Object.keys(projectData).forEach((key) => {
      const value = projectData[key];
      if (value && Array.isArray(value) && value.some((item) => item && item.blocks)) {
        candidates.push(...value);
      }
    });
    if (candidates.length) {
      return ensurePageObjects(candidates);
    }
  }

  const files = Array.from(fileMap.values())
    .filter((file) => /\.(png|jpg|jpeg|webp|bmp)$/i.test(file.name))
    .map((file) => ({ filename: file.name, image: file.name }));

  return ensurePageObjects(files);
}

function attachImageDataToPages(files, pages) {
  const fileMap = buildFileMap(files);
  const resolvedPages = pages.map((page) => {
    const candidate = fileMap.get(page.filename.toLowerCase()) || fileMap.get(page.fullPath.toLowerCase());
    if (!candidate) {
      return page;
    }
    const url = URL.createObjectURL(candidate);
    page.imageFile = candidate;
    page.imageUrl = url;
    return page;
  });

  return resolvedPages;
}

function getBlockText(block, mode) {
  if (mode === 2) {
    return block.translation_1 || block.trans_1 || block.translations?.[0] || block.text || '';
  }
  if (mode === 3) {
    return block.translation_2 || block.trans_2 || block.translations?.[1] || block.text || '';
  }
  return block.text || '';
}

function drawTextBlock(ctx, block, mode, zoom) {
  const text = getBlockText(block, mode);
  if (!text || !text.trim()) return;

  const rect = normalizeRect(block.rect || block.bounds || {});
  const x = rect.x * zoom;
  const y = rect.y * zoom;
  const w = Math.max(rect.width * zoom, 30);
  const h = Math.max(rect.height * zoom, 20);

  const fontFamily = block.font_family || block.fontFamily || 'Segoe UI';
  const fontSize = parseNumber(block.font_size ?? block.fontSize ?? 24, 24);
  const color = block.text_color || block.color || '#ffffff';
  const outlineColor = block.outline_color || '#000000';
  const outlineSize = parseNumber(block.outline_size ?? block.outlineThickness ?? 0, 0);
  const glowColor = block.glow_color || '#ffffff';
  const glowSize = parseNumber(block.glow_size ?? block.glowThickness ?? 0, 0);

  ctx.save();
  ctx.translate(x, y);

  const metrics = ctx.measureText(text);
  const textHeight = Math.max(fontSize * 1.2, h || fontSize * 1.2);
  const lineHeight = textHeight * 1.1;

  if (glowSize > 0) {
    ctx.lineJoin = 'round';
    ctx.lineWidth = glowSize;
    ctx.strokeStyle = glowColor;
    ctx.shadowColor = glowColor;
    ctx.shadowBlur = glowSize * 2.5;
    ctx.font = `${fontSize * zoom}px ${fontFamily}`;
    ctx.strokeText(text, 6, textHeight * 0.8);
  }

  if (outlineSize > 0) {
    ctx.lineJoin = 'round';
    ctx.lineWidth = outlineSize;
    ctx.strokeStyle = outlineColor;
    ctx.shadowBlur = 0;
    ctx.strokeText(text, 6, textHeight * 0.8);
  }

  ctx.fillStyle = color;
  ctx.shadowBlur = 0;
  ctx.font = `${fontSize * zoom}px ${fontFamily}`;
  ctx.fillText(text, 6, textHeight * 0.8);
  ctx.restore();

  if (block.isSelected) {
    ctx.save();
    ctx.strokeStyle = '#34d399';
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);
    ctx.restore();
  }
}

function drawPolygonMask(ctx, polygon) {
  if (!Array.isArray(polygon) || polygon.length < 3) return;
  ctx.beginPath();
  polygon.forEach(([px, py], index) => {
    if (index === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  });
  ctx.closePath();
}

function drawPageCanvas(page, canvas, index) {
  const ctx = canvas.getContext('2d');
  const img = new Image();
  img.onload = () => {
    canvas.width = img.naturalWidth || page.image_size?.[0] || 1200;
    canvas.height = img.naturalHeight || page.image_size?.[1] || 1600;
    const currentScale = state.zoom;
    const displayWidth = canvas.width * currentScale;
    const displayHeight = canvas.height * currentScale;
    canvas.style.width = `${displayWidth}px`;
    canvas.style.height = `${displayHeight}px`;
    canvas.style.maxWidth = '100%';

    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

    if (state.displayMode !== 0) {
      page.blocks.forEach((block) => {
        const blockVisible = (state.displayMode === 1 && !block.hidden) || state.displayMode >= 2;
        if (!blockVisible) return;

        const rect = normalizeRect(block.rect || block.bounds || {});
        if (!rect.width && !rect.height) return;
        const polygonMasks = Array.isArray(block.mask_polygons) ? block.mask_polygons : [];
        const rectMasks = Array.isArray(block.mask_rects) ? block.mask_rects : [];

        ctx.save();
        if (polygonMasks.length) {
          ctx.beginPath();
          polygonMasks.forEach((poly, polyIndex) => {
            if (!Array.isArray(poly) || poly.length < 3) return;
            if (polyIndex === 0) {
              ctx.moveTo(poly[0][0], poly[0][1]);
            }
            for (let i = 1; i < poly.length; i += 1) {
              ctx.lineTo(poly[i][0], poly[i][1]);
            }
            ctx.closePath();
          });
          if (polygonMasks.length > 1) {
            ctx.clip('evenodd');
          } else {
            ctx.clip();
          }
        } else if (rectMasks.length) {
          const firstMask = rectMasks[0];
          ctx.beginPath();
          ctx.rect(firstMask[0], firstMask[1], firstMask[2], firstMask[3]);
          ctx.clip();
        }

        const selected = state.selectedPageIndex === index && state.selectedBlockIndex === page.blocks.indexOf(block);
        if (selected) {
          ctx.strokeStyle = '#34d399';
          ctx.lineWidth = 2;
          ctx.strokeRect(rect.x, rect.y, rect.width, rect.height);
        }

        drawTextBlock(ctx, { ...block, isSelected: selected }, state.displayMode, 1);
        ctx.restore();
      });
    }
  };

  if (page.imageUrl) {
    img.src = page.imageUrl;
  } else {
    const placeholder = document.createElement('canvas');
    placeholder.width = 900;
    placeholder.height = 1200;
    const pctx = placeholder.getContext('2d');
    pctx.fillStyle = '#111827';
    pctx.fillRect(0, 0, placeholder.width, placeholder.height);
    pctx.fillStyle = '#e5edf7';
    pctx.font = '28px sans-serif';
    pctx.fillText('No image: ' + page.filename, 40, 80);
    canvas.width = placeholder.width;
    canvas.height = placeholder.height;
    ctx.drawImage(placeholder, 0, 0);
  }
}

function renderPages() {
  pageContainer.innerHTML = '';
  if (!state.pages.length) {
    pageContainer.innerHTML = '<div class="page-card"><div class="page-header"><strong>Chưa có dữ liệu</strong></div></div>';
    return;
  }

  state.pages.forEach((page, index) => {
    const card = document.createElement('div');
    card.className = `page-card ${state.currentPageIndex === index ? 'selected' : ''}`;

    const header = document.createElement('div');
    header.className = 'page-header';
    header.innerHTML = `<strong>${index + 1}. ${page.filename}</strong><span>${page.blocks.length} blocks</span>`;

    const wrap = document.createElement('div');
    wrap.className = 'page-canvas-wrap';

    const canvas = document.createElement('canvas');
    canvas.className = 'page-canvas';
    canvas.dataset.index = String(index);

    wrap.appendChild(canvas);
    card.appendChild(header);
    card.appendChild(wrap);
    pageContainer.appendChild(card);

    canvas.addEventListener('pointerdown', (event) => {
      const rect = canvas.getBoundingClientRect();
      const x = (event.clientX - rect.left) / state.zoom;
      const y = (event.clientY - rect.top) / state.zoom;
      const blockIndex = findBlockAtPosition(page, x, y);
      state.selectedPageIndex = index;
      state.currentPageIndex = index;
      state.selectedBlockIndex = blockIndex;
      if (state.editMode && blockIndex !== null) {
        openEditDialog(page, blockIndex);
      }
      renderPages();
    });

    drawPageCanvas(page, canvas, index);
  });
}

function findBlockAtPosition(page, x, y) {
  const blocks = Array.isArray(page.blocks) ? page.blocks : [];
  for (let i = blocks.length - 1; i >= 0; i -= 1) {
    const block = blocks[i];
    if (!block) continue;
    const rect = normalizeRect(block.rect || block.bounds || {});
    const left = rect.x;
    const top = rect.y;
    const right = rect.x + rect.width;
    const bottom = rect.y + rect.height;
    if (x >= left && x <= right && y >= top && y <= bottom) {
      return i;
    }
  }
  return null;
}

function openProjectFromFiles(files) {
  if (!files || !files.length) {
    setStatus('Chưa có file nào được chọn');
    return;
  }

  const jsonFiles = [...files].filter((file) => file.name.toLowerCase().endsWith('.json'));
  if (!jsonFiles.length) {
    setStatus('Không tìm thấy file JSON trong thư mục.');
    return;
  }

  const projectFile = jsonFiles[0];
  const projectFolder = projectFile.webkitRelativePath ? projectFile.webkitRelativePath.split('/').slice(0, -1).join('/') : projectFile.name;
  state.projectFolderName = projectFolder || 'Thư mục đã chọn';
  state.projectFileName = projectFile.name;

  readProjectAsJson(projectFile)
    .then((projectData) => {
      const inferredPages = inferProjectPages(projectData, files);
      state.pages = attachImageDataToPages(files, inferredPages);
      state.projectData = projectData;
      state.currentPageIndex = 0;
      state.selectedPageIndex = 0;
      state.selectedBlockIndex = null;
      setStatus(`Đã mở ${state.projectFolderName} với ${state.pages.length} trang.`);
      renderPages();
    })
    .catch((error) => {
      console.error(error);
      setStatus('Lỗi khi đọc file JSON.');
    });
}

function openEditDialog(page, blockIndex) {
  const block = page.blocks[blockIndex];
  if (!block) return;

  document.getElementById('blockTextInput').value = block.text || '';
  document.getElementById('blockTranslation1Input').value = block.translation_1 || block.trans_1 || block.translations?.[0] || '';
  document.getElementById('blockTranslation2Input').value = block.translation_2 || block.trans_2 || block.translations?.[1] || '';
  document.getElementById('blockFontInput').value = block.font_family || block.fontFamily || 'Segoe UI';
  document.getElementById('blockSizeInput').value = String(parseNumber(block.font_size ?? block.fontSize ?? 24, 24));
  document.getElementById('blockColorInput').value = block.text_color || block.color || '#ffffff';
  document.getElementById('blockOutlineInput').value = block.outline_color || '#000000';
  document.getElementById('blockGlowInput').value = block.glow_color || '#ffffff';
  document.getElementById('blockModeInput').value = String(parseNumber(block.text_render_mode ?? block.render_mode ?? 0, 0));
  document.getElementById('blockOutlineSizeInput').value = String(parseNumber(block.outline_size ?? block.outlineThickness ?? 0, 0));

  editModal.classList.remove('hidden');
  editModal.dataset.pageIndex = String(state.currentPageIndex);
  editModal.dataset.blockIndex = String(blockIndex);
}

function closeEditDialog() {
  editModal.classList.add('hidden');
}

function closeFindDialog() {
  findModal.classList.add('hidden');
}

function saveCurrentBlockFromDialog(event) {
  event.preventDefault();
  const pageIndex = Number(editModal.dataset.pageIndex ?? state.currentPageIndex);
  const blockIndex = Number(editModal.dataset.blockIndex ?? state.selectedBlockIndex ?? 0);
  const page = state.pages[pageIndex];
  if (!page || !page.blocks[blockIndex]) {
    return;
  }

  const block = page.blocks[blockIndex];
  block.text = document.getElementById('blockTextInput').value;
  block.translation_1 = document.getElementById('blockTranslation1Input').value;
  block.translation_2 = document.getElementById('blockTranslation2Input').value;
  block.font_family = document.getElementById('blockFontInput').value;
  block.font_size = Number(document.getElementById('blockSizeInput').value || 24);
  block.text_color = document.getElementById('blockColorInput').value;
  block.outline_color = document.getElementById('blockOutlineInput').value;
  block.glow_color = document.getElementById('blockGlowInput').value;
  block.text_render_mode = Number(document.getElementById('blockModeInput').value || 0);
  block.outline_size = Number(document.getElementById('blockOutlineSizeInput').value || 0);

  closeEditDialog();
  renderPages();
  setStatus(`Đã lưu khối ${blockIndex + 1} trên trang ${pageIndex + 1}.`);
}

function replaceAcrossAllPages() {
  const findText = document.getElementById('findTextInput').value;
  const replaceText = document.getElementById('replaceTextInput').value;
  if (!findText) {
    findResult.textContent = 'Nhập từ khóa cần tìm.';
    return;
  }

  let count = 0;
  state.pages.forEach((page) => {
    page.blocks.forEach((block) => {
      if ((block.text || '').includes(findText)) {
        block.text = (block.text || '').replaceAll(findText, replaceText);
        count += 1;
      }
      if ((block.translation_1 || '').includes(findText)) {
        block.translation_1 = block.translation_1.replaceAll(findText, replaceText);
      }
      if ((block.translation_2 || '').includes(findText)) {
        block.translation_2 = block.translation_2.replaceAll(findText, replaceText);
      }
    });
  });

  findResult.textContent = `Đã thay ${count} khối.`;
  renderPages();
  setStatus(`Thay thế xong: ${count} khối.`);
}

function downloadProjectJson() {
  if (!state.projectData) {
    setStatus('Chưa có dự án để lưu.');
    return;
  }

  const blob = new Blob([JSON.stringify(state.projectData, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = state.projectFileName || 'manga_project.json';
  a.click();
  URL.revokeObjectURL(url);
  setStatus(`Đã xuất ${a.download}.`);
}

function ensureProjectPagesHaveBlocks() {
  state.pages.forEach((page) => {
    if (!Array.isArray(page.blocks)) page.blocks = [];
  });
}

function attachButtonEvents() {
  openFolderBtn.addEventListener('click', () => folderPicker.click());
  refreshBtn.addEventListener('click', () => {
    if (!state.pages.length) {
      folderPicker.click();
      return;
    }
    renderPages();
    setStatus(`Tải lại ${state.projectFileName}.`);
  });

  saveBtn.addEventListener('click', () => downloadProjectJson());

  document.querySelectorAll('.mode-btn').forEach((button) => {
    button.addEventListener('click', () => {
      state.displayMode = Number(button.dataset.mode);
      document.querySelectorAll('.mode-btn').forEach((btn) => btn.classList.toggle('active', btn === button));
      renderPages();
    });
  });

  document.getElementById('editModeBtn').addEventListener('click', () => {
    state.editMode = !state.editMode;
    document.getElementById('editModeBtn').textContent = state.editMode ? 'Đang sửa' : 'Chỉnh sửa';
    setStatus(state.editMode ? 'Chế độ chỉnh sửa đang bật.' : 'Chế độ chỉnh sửa đã tắt.');
  });

  document.getElementById('findBtn').addEventListener('click', () => {
    findModal.classList.remove('hidden');
    document.getElementById('findTextInput').focus();
  });

  document.getElementById('closeEditModal').addEventListener('click', closeEditDialog);
  document.getElementById('cancelEditBtn').addEventListener('click', closeEditDialog);
  document.getElementById('closeFindModal').addEventListener('click', closeFindDialog);
  document.getElementById('cancelFindBtn').addEventListener('click', closeFindDialog);
  document.getElementById('applyFindBtn').addEventListener('click', replaceAcrossAllPages);
  document.getElementById('findModal').addEventListener('click', (event) => {
    if (event.target === findModal) closeFindDialog();
  });
  document.getElementById('editModal').addEventListener('click', (event) => {
    if (event.target === editModal) closeEditDialog();
  });
  editForm.addEventListener('submit', saveCurrentBlockFromDialog);

  folderPicker.addEventListener('change', (event) => {
    const files = event.target.files ? [...event.target.files] : [];
    if (!files.length) return;
    openProjectFromFiles(files);
  });

  zoomSlider.addEventListener('input', (event) => {
    const value = Number(event.target.value || 100);
    state.zoom = value / 100;
    updateZoomUI();
    renderPages();
  });

  document.getElementById('zoomInBtn').addEventListener('click', () => {
    state.zoom = Math.min(2.5, Number((state.zoom + 0.1).toFixed(2)));
    updateZoomUI();
    renderPages();
  });

  document.getElementById('zoomOutBtn').addEventListener('click', () => {
    state.zoom = Math.max(0.5, Number((state.zoom - 0.1).toFixed(2)));
    updateZoomUI();
    renderPages();
  });
}

attachButtonEvents();
updateZoomUI();
setStatus('Sẵn sàng. Mở thư mục manga để bắt đầu.');
