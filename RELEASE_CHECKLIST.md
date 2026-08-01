# Release Checklist (No-Build for End Users)

## 1. Pre-release

- Ensure app runs locally from source at least once.
- Update version number and changelog notes.
- Commit all required code changes.

## 2. Build

- Run:

```powershell
./build_release.ps1 -Version vX.Y.Z -Clean
```

- Confirm archive is created at:
  - `release/MangaEditor-win64-vX.Y.Z.zip`

## 3. Smoke test on clean machine

- Extract zip.
- Run `MangaEditor.exe` from extracted folder.
- Verify these flows:
  - Open image/folder
  - OCR and mask rendering
  - Save/load JSON
  - Translate / edit text
  - Ctrl+Scroll zoom

## 4. GitHub Release

- Create tag `vX.Y.Z`.
- Open GitHub -> Releases -> Draft a new release.
- Title: `MangaEditor vX.Y.Z`
- Upload `MangaEditor-win64-vX.Y.Z.zip`.
- Paste notes from `RELEASE_NOTES_TEMPLATE.md` and edit details.
- Publish release.

## 5. Post-release verification

- Download release zip from GitHub as a normal user.
- Re-test launch and key workflows.
- Pin known issues in release notes if needed.

## Optional (recommended)

- Bundle OCR model cache for offline-first experience.
- Add a short `README_run.txt` in release zip with launch and troubleshooting tips.
