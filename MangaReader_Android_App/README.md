# MangaReader Android APK Project

This folder contains a standalone Android project for a mobile app that loads a manga reader UI and runs as a native Android app.

## Project structure

- `app/` — Android app module
- `build.gradle.kts` — root Gradle config
- `settings.gradle.kts` — project settings
- `gradle.properties` — Gradle options

## Important status

The project was scaffolded successfully, but an actual APK file cannot be generated in this environment yet because the Android SDK/command-line tools are not installed on the machine.

## To generate the APK on a Windows machine

1. Install Android Studio and Android SDK.
2. Open Android Studio.
3. Go to Tools > SDK Manager.
4. Install:
   - Android SDK Platform 34
   - Android SDK Build-Tools
   - Android SDK Platform-Tools
   - Android SDK Tools
5. Open a terminal in this folder and run:

```bash
gradlew.bat assembleRelease
```

6. The APK will be generated in:

```text
app\build\outputs\apk\release\
```

## Install on phone

- Transfer the APK to the phone.
- On Android, allow installation from unknown sources.
- Open the APK and install.

## Library

- The app opens on **Home**, in the style of a Kindle home screen, with two shelves: **Library** (all your books, A to Z) and **Recent** (books you have started, newest first). Each shelf shows three covers with a progress bar under each cover. Tap a shelf title or **Xem tất cả ›** to see the whole shelf as a list.
- In the list, each row shows the cover with its progress bar on the left, and the title, file path, file size and reading position on the right. The search box filters by title. Use **‹** (or the Android Back button) to return to Home.
- **+ Thư mục** adds a whole folder: every CBZ, CBR, ZIP and RAR inside it, including subfolders, goes into the Library without opening them. Covers are made in the background (RAR covers need the "all files access" permission, otherwise they appear after the first open). **⟳ Quét lại** rescans the added folders for new files.
- Tap a book to continue from the saved page. The reading mode is remembered per book: **Webtoon** (continuous scroll), **Comic →** (page by page, left to right) or **← Manga** (page by page, right to left).
- In Comic, swipe right-to-left or tap the right edge of the screen for the next page; do the opposite to go back. Manga is the mirror image: swipe left-to-right or tap the left edge for the next page.
- **Mở file nén** adds a single archive. Any book you open lands in the Library.
- In a list, tap the **✕** on a row, then **Xoá?**, to remove a book from the library. This does not delete the file, and a rescan will not bring it back; opening it again yourself does.
- In the reader, **Thư viện** in the toolbar (or the Android Back button) returns to Home; Back from Home exits the app.
- Only archives are kept in the library. Books opened from a plain folder via **Mở thư mục ảnh** are not listed.
- If a book can no longer be opened (file moved or access lost), the library shows a message; open it again with **Mở file nén**.

## Reading archives

- A JSON inside the archive takes precedence over a JSON next to it, unless you chose or saved a JSON yourself (**Tải JSON** / **Lưu**), which is remembered per book. Without a JSON, images are displayed in numeric filename order.
- The current page and its neighbors appear first; other images fill in progressively.
- **Lưu** never writes into the archive. A project opened from a JSON (or with none yet) is saved as `tên-file-nén.mgt` beside the archive (or in the granted folder) and used from then on; the next saves rewrite only that `.mgt`'s `project.json`. Beside-the-archive needs all-files access or a granted folder; otherwise saving fails with a message.
- A JSON you chose with **Tải JSON** is remembered per book until the first **Lưu**, which turns it into the book's `.mgt`.

## MangaText (.mgt) projects

- A `.mgt` is the editor's default project file: a zip with `project.json` and the inpaint layers (`inpaint/<page>.webp`, lossless WebP; older files use `.png`). The layers are drawn between the page image and the masks/text, and hidden in the original view like them.
- Open one with **Tải JSON**, or put `tên-file-nén.mgt` beside the archive (it is used automatically and wins over any JSON inside the archive). Plain `.json` projects keep working unchanged.
- **Lưu** on a project opened from a `.mgt` rewrites only its `project.json` inside that `.mgt`; the layers are copied untouched.
- The layer is stretched over the page, so a page with another resolution than the one used for inpainting still lines up.

## Fonts

- The app bundles the HL Comic fonts (`assets/fonts`, listed in `assets/fonts.css`; regenerate both with `py MangaReader_Android_App/sync_fonts.py` after changing `HL Fonts (Unicode)`). A project stores only the **font name** of each text box; no font file is ever written into a `.mgt`, JSON or export.
- Tap **Font** (reader toolbar) or **Nhập font** (Library) and pick one or more `.ttf` / `.otf` / `.woff` / `.woff2` files. Each is copied once into the app's private storage and loaded every time the app starts, so a project that names that font draws with it straight away. Files that are not fonts, or larger than 20 MB, are refused.
- A font nobody imported is drawn with the bundled HL-Comic1; the project keeps the font's name, so it looks right again as soon as the font is imported.
- Clearing the app's data or uninstalling it removes the imported fonts.
- `.mgt` files written by older editors may still carry fonts; the reader loads those but never writes them again.

## Notes

This version is a native Android wrapper that loads the reader UI in a WebView. It is suitable for direct installation and mobile use, but it is still a lightweight mobile app and not a full desktop-level advanced editor.
