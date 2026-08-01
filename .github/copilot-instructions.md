# AI Coding Guidelines for Manga OCR Subtitle Editor

## Project Overview
PyQt6 desktop application for extracting and editing text from manga images using EasyOCR. Supports Vietnamese and English text recognition with manual editing capabilities.

## Architecture
- **GUI Framework**: PyQt6 with QMainWindow, custom painting on QPixmap
- **OCR Engine**: EasyOCR Reader initialized with `['vi', 'en']` languages
- **Data Model**: 
  - Basic version: List of dicts with `{'rect': QRect, 'text': str, 'selected': bool}`
  - Advanced version: `TextBlock` class with styling properties (font, color, outline, glow)

## Key Patterns & Conventions

### Undo System
- Use `copy.deepcopy()` for history snapshots to avoid reference sharing
- Limit history to 20 steps to manage memory
- Save state before any destructive operation (extract, edit, merge, delete)

### Text Output Format
Tab-separated values: `{filename}\t{cx},{cy}\t{font}\t{width}x{height}\t{text}`
- Coordinates are bounding box center points
- Sorting: Right-to-left, then top-to-bottom (`key=lambda x: (-x['rect'].right(), x['rect'].top())`)

### UI Interactions
- **Mouse**: Single-click selects, double-click edits text
- **Keyboard**: 
  - `Ctrl+Z`: Undo
  - `G`: Merge selected blocks
  - `Delete`: Remove selected blocks
  - `Ctrl+Wheel`: Zoom (0.2x to 4.0x)

### OCR Integration
```python
self.reader = easyocr.Reader(['vi', 'en'])
results = self.reader.readtext(image_path)
# Process bbox coordinates: tl, br = bbox[0], bbox[2]
```

### File Operations
- Load: Parse tab-separated format back to QRect objects
- Save: Convert QRect to center coordinates and dimensions
- Default font: "Meiryo UI" at size 9

## Development Workflow
1. Run app: `python ExtractText_Ver2.py` (preferred) or `ExtractText.py`
2. Open manga image → Extract raw text → Edit/merge/delete → Save subtitles
3. Test with sample images in workspace root

## Dependencies
- PyQt6: GUI framework
- easyocr: OCR engine (auto-downloads models for vi/en)
- copy: Deep copy for undo system

## Code Style Notes
- Vietnamese comments and UI strings (bilingual project)
- QRect operations for bounding box calculations
- Custom painting with QPainter for text overlay rendering
- Event-driven architecture with Qt signals/slots</content>
<parameter name="filePath">d:\Python\Image Subtitle\.github\copilot-instructions.md