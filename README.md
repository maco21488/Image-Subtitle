# Manga OCR Subtitle Editor

A modular PyQt6 application for manga/image OCR, bubble detection, subtitle editing, and style presets.

## Features

- **OCR Support**: Vietnamese, English, and Japanese text recognition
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
  - `fonts/` - custom fonts (`.ttf`, `.otf`, `.ttc`) loaded by app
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

- Build release package:

```powershell
./build_release.ps1 -Version vX.Y.Z -Clean
```

- Upload `release/MangaEditor-win64-vX.Y.Z.zip` to GitHub Releases.
- End users only need to download zip, extract, and run `MangaEditor.exe`.

- Recommended docs for release flow:
  - `RELEASE_CHECKLIST.md`
  - `RELEASE_NOTES_TEMPLATE.md`

## Install dependencies

```bash
pip install -r requirements.txt
```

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
- **Double-click**: Open text box edit dialog
- **Right-click**: Context menu (Bring to Front/Send to Back)

Click the "Phím Tắt" button in the toolbar to view this list.
