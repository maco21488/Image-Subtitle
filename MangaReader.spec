# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['MangaReader.py'],
    pathex=[],
    binaries=[],
    datas=[('HL Fonts (Unicode)', 'HL Fonts (Unicode)'), ('MangaReader.ico', '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'torch', 'torchvision', 'tensorflow', 'cv2', 'easyocr', 'paddle', 'paddleocr',
        'matplotlib', 'scipy', 'pandas', 'tkinter', 'pymupdf', 'fitz',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MangaReader',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['MangaReader.ico'],
)
