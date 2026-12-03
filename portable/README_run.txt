MANGA EDITOR
============

Run MangaEditor.exe (MangaEditor.bat does the same and is kept as a fallback).

The first launch downloads what is not packed in this folder:
  - Python 3.12 (about 10 MB)
  - PyTorch and the OCR / translation packages (several GB, 10-20 minutes)
Keep the window open until it finishes; later launches start immediately.
OCR models are downloaded the first time each engine is used.

Everything is stored in %LOCALAPPDATA%\MangaEditor, so you can delete or replace this folder
with a newer release without downloading it again. Delete %LOCALAPPDATA%\MangaEditor to uninstall.

If the app does not open, see %LOCALAPPDATA%\MangaEditor\app.log.
If Windows SmartScreen appears, choose "More info" -> "Run anyway".
