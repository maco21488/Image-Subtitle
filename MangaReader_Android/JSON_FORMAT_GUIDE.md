# JSON Format Guide for MangaReader Android

This document is the handoff reference for sessions that update the Android reader to read new or legacy Manga Editor JSON files. Keep it aligned with `manga_editor/models.py`, `manga_editor/project_io.py`, `manga_editor/sync_json_engine.py`, and the Android reader code.

Two Android codebases exist. The sections below describe the **APK app** in `MangaReader_Android_App/app/src/main/assets/` (`app.js` for loading/editing, `text-render.js` for drawing). The older web copy in `MangaReader_Android/app.js` has not been updated and still behaves as the pre-update notes described (no `font_sizes`, no per-slot rendering).

## Canonical Desktop Formats

### Single-page project

Written by the desktop `save_project()` function. The JSON root has no `type` and normally has no `filename`:

```json
{
  "image_size": [680, 1024],
  "blocks": [
    {
      "rect": [34, 49, 66, 69],
      "text": "Original text",
      "translations": ["Translation 1", "Translation 2"],
      "font_size": 12,
      "font_sizes": {"0": 12, "1": 10, "2": 11}
    }
  ]
}
```

`image_size` is `[width, height]` in pixels. `blocks` contains text-block objects. A legacy desktop file can instead be a JSON array of block objects without the envelope.

### Combined multi-page project

Written by `export_combined_project()` and CBZ export:

```json
{
  "type": "combined_project",
  "pages": [
    {
      "filename": "page01.jpg",
      "image_size": [680, 1024],
      "blocks": []
    }
  ]
}
```

Page filenames are used to pair JSON pages with image files. Desktop loading first matches by basename, then falls back to page order. Preserve page order and filenames when saving.

## Text Block Fields

`TextBlock.to_dict()` in the desktop app is the source of truth. Fields currently written include:

| Field | Meaning |
| --- | --- |
| `rect` | `[x, y, width, height]` textbox in source-image pixel coordinates |
| `text` | Original/OCR text, slot 0 |
| `translations` | Array: index 0 is Translation 1/slot 1; index 1 is Translation 2/slot 2 |
| `font_family` | Font family |
| `font_size` | Legacy shared-size field; currently mirrors slot 0 |
| `font_sizes` | Per-slot sizes keyed by `"0"`, `"1"`, `"2"`; new files may contain this |
| `vertical_text` | Legacy boolean or per-slot object keyed by slot |
| `h_align`, `v_align` | Horizontal and vertical alignment |
| `font_bold`, `font_italic`, `font_underline` | Text style flags |
| `angle` | Textbox rotation in degrees |
| `warp_type`, `warp_amount` | Text warp settings |
| `perspective_enabled`, `perspective_corners` | Perspective transform settings; corners are normalized `[x, y]` pairs |
| `background_transparent`, `background_color`, `background_opacity` | Textbox background |
| `shape`, `corner_radius` | Background shape settings |
| `text_color` | Text fill color |
| `has_outline`, `outline_color`, `outline_thickness` | Text outline |
| `has_glow`, `glow_color`, `glow_thickness` | Text glow |
| `mask_rects` | Array of `[x, y, width, height]` masks in source-image coordinates |
| `mask_polygons` | Array of polygons; each polygon is an array of absolute `[x, y]` image points |
| `mask_fill_color` | Color used to fill the source-text mask |
| `text_render_mode` | `0` always visible, `1` show outside mask, `2` show inside mask |
| `html_text` | Optional rich-text HTML per slot, keyed by `"0"`, `"1"`, `"2"` |

Missing optional values should use safe defaults. Unknown properties should be preserved when possible, rather than discarded by parsing and re-export.

## Formats Detected by the Android APK

`inferProjectPages(projectData, fileMap, jsonName)` in `app.js` is the boundary normalizer. It returns pages of `{ filename, image_size, blocks }` and handles:

- A root array of **pages** (items that have a `blocks` array).
- A root array of **block objects**: one page, as the desktop loads it.
- An object with a `pages` array, including `type: "combined_project"`.
- A single-page object with `blocks`, with or without `filename`. Without it, the page is the image named like the JSON (`book.json` goes to `book.<ext>`), else the first image.
- Some objects containing an array whose entries look like pages with `blocks`.
- No usable JSON: every image becomes a page with no blocks.

Page-to-image pairing (`buildPagesFromImages` for archives, `attachImageDataToPages` for folders) matches by basename first, then falls back to page order **only when no filename matches at all**, as the desktop does. Archive projects show one page per image in archive order; images the JSON does not list appear as empty pages. The normalizer keeps the original `blocks` arrays by reference, so edits are written back into the parsed root and unknown fields and the `type` envelope survive a save.

## Android Behavior and Known Gaps

- Display modes are image, original text, Translation 1, and Translation 2 (slots 0, 1, 2).
- **Font size is per slot.** `fontSizeForSlot()` reads `font_sizes[slot]`, then `font_size`/`fontSize`, then 12, the same fallback as `TextBlock.get_font_size()`. Sizes are Qt points and are drawn at 4/3 px per point. The edit dialog shows and changes only the size of the slot being viewed (its label says which). Saving writes all three keys of `font_sizes` as `"0"`, `"1"`, `"2"` and sets `font_size` to slot 0. A+/A- change only the viewed slot for every block.
- Translations are read from `translations[]`, falling back to `translation_1`/`trans_1` (and `_2`). Saving writes `translations[]` and removes the legacy keys.
- Textbox geometry accepts `rect` as `[x, y, w, h]` or a `rect`/`bounds` object. Malformed geometry draws nothing instead of a block at the origin.
- Drawing (`text-render.js`) follows `main_window.py`: outline and glow use `has_outline`/`has_glow` with `outline_thickness`/`glow_thickness`; bold/italic/underline; `h_align` incl. justify and `v_align`; vertical text per slot; `html_text` rich text per slot; `angle`; `warp_type`/`warp_amount`; perspective corners; textbox background and shape; mask fill; and `text_render_mode` clipping.
- Editing an original or translation text clears that slot's `html_text` so stale rich text is not shown.
- Known gaps: blocks are not rescaled when `image_size` differs from the real image (the desktop rescales rect, masks and font size); touch hit-testing ignores `angle`; fonts missing on the phone are replaced by a system font, so wrapping can differ slightly.

### Desktop Compatibility Cases (now handled)

1. Desktop single-page JSON `{ "image_size": [...], "blocks": [...] }` without `filename`.
2. Desktop `rect` arrays.
3. A root array of desktop block objects.
4. `font_sizes` giving the original and translations independent sizes.
5. Combined projects whose filenames match no image (page-order fallback).

## Extension Workflow for a New JSON Type

When a new JSON type/version appears:

1. Inspect a real sample and record its root keys, page keys, block keys, coordinate units, and version/type marker. Do not infer the schema from the filename alone.
2. Add a boundary normalizer in `app.js` that converts every supported input form into one internal shape: pages with `filename`, `image_size`, and `blocks`; blocks with canonical geometry and text fields. Keep rendering and editing code consuming only this normalized shape.
3. Normalize geometry explicitly. Support desktop `rect: [x, y, w, h]` as well as legacy object/bounds aliases. Do not silently treat malformed geometry as a valid origin rectangle.
4. Resolve translations and their sizes by display slot. For a new per-slot schema, read `font_sizes[slot]` first and fall back to legacy `font_size`/`fontSize`.
5. On edit/save, update the canonical fields the desktop app reads (`translations[]`, `font_sizes`, and existing style fields). If compatibility aliases are retained, update them together so the two copies cannot diverge.
6. Preserve unknown fields and the original envelope/type marker on round-trip. Do not replace a combined project with a single-page shape or drop page metadata.
7. Add fixtures/tests for: desktop single-page envelope, combined project, legacy block array, Android aliases, missing optional fields, and load-edit-export-reload. Assert text, coordinates, translations, and style values survive round-trip.
8. Update this guide with the new type, normalization rule, supported fields, and any remaining limitations.

## Relevant Implementation Files

- Desktop model and block schema: `manga_editor/models.py` (`TextBlock.to_dict()` / `from_dict()`).
- Desktop single/combined project I/O: `manga_editor/project_io.py` (`save_project()`, `load_project()`, `export_combined_project()`, `load_combined_project()`).
- Other desktop JSON normalization: `manga_editor/sync_json_engine.py` (`load_json_as_pages()`).
- Android APK import, normalization, display, editing, and export: `MangaReader_Android_App/app/src/main/assets/app.js` (`inferProjectPages()`, `buildPagesFromImages()`, `fontSizeForSlot()`/`setFontSizeForSlot()`, `saveCurrentBlockFromDialog()`, `downloadProjectJson()`) and `text-render.js` (`resolveBlockStyle()`, `drawBlockLayer()`).
- Older web copy (not updated): `MangaReader_Android/app.js`.
