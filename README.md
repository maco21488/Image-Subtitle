# Manga OCR Subtitle Editor

A modular PyQt6 application for manga/image OCR, bubble detection, subtitle editing, and style presets.

## Features

- **OCR Support**: Vietnamese, English, Japanese, and Chinese text recognition
- **Manual Region Selection**: Draw custom areas for OCR processing
- **Text Box Editing**: Double-click to edit text, position, and styling
- **Advanced Background Options**:
  - Transparent, white, or custom colored backgrounds
  - Adjustable background opacity (0-100%)
  - Multiple shapes: rectangle, rounded rectangle, ellipse
- **Text Styling**: Font selection, size, color, outline, and glow effects
- **Style Presets**: Save and load custom text styling presets
- **Relative Scaling**: Text boxes and fonts scale proportionally when loading projects with different image sizes
- **Keyboard Shortcuts**: Comprehensive shortcut system for efficient workflow

## Project Structure

- `run.py` - application entrypoint
- `manga_editor/`
  - `__init__.py` - exposes `MangaEditorPro`
  - `main_window.py` - main editor window and workflow logic
  - `canvas.py` - image canvas, selection, move/resize/rotate handling
  - `dialogs.py` - text block edit dialog and style presets
  - `models.py` - `TextBlock` data model
  - `ocr_engine.py` - OCR loading, language selection, and manual region scanning
  - `project_io.py` - project save/load helpers
  - `utils.py` - utility helpers for image loading and geometry
- `resources/` (auto-created)
  - `fonts/` - your own fonts (`.ttf`, `.otf`, `.ttc`), loaded at every start. Add them with **Công cụ > Nhập font**. The app bundles the HL Comic set (`HL Fonts (Unicode)/`, used by the Editor, the desktop Reader and the Android Reader) but never writes any font file into a project, `.mgt`, CBZ or export: text boxes store only the font name. A font this computer lacks is drawn with HL-Comic1 and keeps its name, so it looks right again once that font is imported.
  - `models/`
    - `easyocr/` - EasyOCR model files
    - `bubble/` - YOLO bubble detector model (`manga_bubble_seg.onnx`)
    - `huggingface/` - Hugging Face models/cache for translator + MangaOCR
  - `cache/`
    - `torch/` - torch cache/checkpoints

## Portable Setup On New Machine

- App now stores AI resources inside `resources/` for easier backup/migration.
- In app menu: **Tools → Kiểm tra / Cài môi trường AI**
  - checks OCR dependencies + translator dependencies (all providers)
  - checks OCR models and all built-in HF translation models
  - checks Ollama local runtime (CLI + localhost:11434 server) for OpenAI-compatible local mode
  - on Windows, can auto-install Ollama via winget when missing
  - asks permission to auto-install missing packages/models

## Run

```bash
python run.py
```

## Share On GitHub (Users Do Not Need To Build)

- Build the portable release (about 1 MB; Python and the AI packages are downloaded on first launch):

```powershell
./build_portable_release.ps1 -Version vX.Y.Z
```

- Upload `release/MangaEditor-portable-vX.Y.Z.zip` to GitHub Releases.
- End users extract the zip and run `MangaEditor.exe` (`MangaEditor.bat` is a fallback that does the same). The first launch downloads Python and PyTorch/OCR packages into `%LOCALAPPDATA%\MangaEditor`.
- The older PyInstaller flow (`./build_release.ps1`) is still available but expects the AI packages to be bundled.

- Recommended docs for release flow:
  - `RELEASE_CHECKLIST.md`
  - `RELEASE_NOTES_TEMPLATE.md`

## Install dependencies

```bash
pip install -r requirements.txt
```

## Chinese OCR: PP-OCRv5 Server

- In the AI ribbon choose **Tiếng Trung (ngang)** or **Tiếng Trung (dọc phải→trái)**, then **OCR: Tự động theo ngôn ngữ** or **OCR: PaddleOCR**.
- Horizontal mode keeps the detector's normal reading order. Vertical mode groups recognized fragments into columns, reads the rightmost column first, and reads top-to-bottom within each column. Page/bubble reading direction defaults to left-to-right for horizontal mode and right-to-left for vertical mode; it remains adjustable in the direction selector.
- Both modes share the same cached server models and work for automatic and manual-region OCR. Legacy saved `Tiếng Trung` selections open as horizontal mode. If recognition geometry is missing or invalid, the text is preserved in its original order rather than discarded.
- This changes reading order, not character orientation: it does not rotate the whole bubble. If the detector merges several columns into one text result, ordering alone cannot split that result; select smaller regions for those cases. An actual two-column traditional/simplified Chinese sample was checked with PP-OCRv5 server.
- Chinese OCR explicitly uses `PP-OCRv6_medium_det` and `PP-OCRv6_medium_rec`, not package-version-dependent defaults. The unified recognition model handles simplified and traditional Chinese, Japanese, English, and Latin-script languages without separate models.
- PaddleOCR downloads the models on the first OCR invocation, so internet access and sufficient free disk space are required. The reader is reused for subsequent pages and manual regions. Selecting the language alone does not load the models.
- Requires **PaddleOCR 3.x and PaddlePaddle 3.x**. Existing 2.x installations still serve the older OCR paths, but Chinese PP-OCRv5 reports an upgrade requirement rather than silently using an English model.
- The adapter supports both legacy `ocr()` results and modern `predict()` results for the existing languages. The Chinese pipeline uses detection inside each selected region to recognize multiple text lines.
- Inference currently uses CPU, matching the previous PaddleOCR configuration. GPU installation/configuration is a separate step; do not install CPU PaddlePaddle over an existing GPU setup without checking that environment.

For a clean CPU environment, install the project dependencies and then:

```powershell
python -m pip install "paddleocr>=3,<4" "paddlepaddle>=3,<4"
```

Prefer a separate virtual environment when the current environment already contains PaddleOCR/PaddlePaddle 2.x or both CPU and GPU packages. The application does not automatically replace those packages.

### Verified Windows Setup (2026-10-08)

- The VS Code-selected Python 3.12 environment was upgraded to `paddleocr==3.7.0` and CPU `paddlepaddle==3.3.1`; these versions are pinned in `requirements.txt`. The overlapping Paddle 2.6 CPU/GPU distributions were removed. PyTorch CUDA remains available.
- Real-image smoke checks passed for PP-OCRv5 server Chinese (simplified and traditional), PaddleOCR English/Vietnamese/Japanese, EasyOCR, MangaOCR, and Vintern. These checks validate execution, not benchmark accuracy.
- Vintern's repo-qualified Python modules are now loaded from the cache containing its snapshot, rather than an unrelated default Hugging Face cache.
- Installed ComiQ 0.1.5 requires PaddleOCR/PaddlePaddle below 3.0. Use a separate environment for that older ComiQ version; it cannot satisfy its declared dependencies alongside this app's Paddle 3.x setup. Pre-existing non-app package conflicts reported by `pip check` were not changed.

## Keyboard Shortcuts

- **Ctrl + A**: Select all text boxes
- **Ctrl + M**: Toggle manual region selection mode
- **Ctrl + S**: Save project
- **Ctrl + O**: Open new image
- **Ctrl + Shift + O**: Load project JSON
- **Ctrl + Z**: Undo
- **G**: Group selected text boxes
- **Delete**: Remove selected text boxes
- **[**: Decrease font size of selected text boxes
- **]**: Increase font size of selected text boxes
- **Ctrl + Wheel**: Zoom in/out
- **Wheel at a page edge**: Stops on reaching the edge; another scroll in the same direction switches to the next/previous page. Going back opens the previous page at its bottom, preserving zoom.
- **Up / Down / Page Up / Page Down in the thumbnail panel**: Select the previous/next page.
- **Double-click**: Open text box edit dialog
- **Right-click**: Context menu (Bring to Front/Send to Back)

Click the "Phím Tắt" button in the toolbar to view this list.

## Saving Comic Archives

- When pages were opened from ZIP/CBZ/RAR/CBR, **Ctrl + S** saves the combined project JSON inside each original archive. It replaces the loaded project JSON entry, or adds `<archive-name>.json` when no project JSON was loaded.
- Image entry names and unrelated archive files are preserved. Updates are written to a temporary archive before replacing the original; an unsuccessful update leaves the original file unchanged.
- ZIP/CBZ writing needs no additional tool. Opening RAR/CBR requires 7-Zip; saving genuine RAR/CBR requires WinRAR's `Rar.exe` on PATH or in the standard WinRAR installation directory. Missing tools or write errors are reported rather than silently saving only to the extraction folder.
- Ordinary image projects keep their existing save behavior.
- CBZ export opens a thumbnail grid to select the cover page. The Browse button is above the grid; an external cover appears first and is automatically selected. A loaded cover page moves to the beginning of the export; an external cover is added as the first page.
