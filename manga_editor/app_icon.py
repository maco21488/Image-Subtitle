import os
import sys

EDITOR_ICON = "MangaEditor.ico"
READER_ICON = "MangaReader.ico"
EDITOR_APP_ID = "MyMangaTool.MangaEditor"
READER_APP_ID = "MyMangaTool.MangaReader"


def _icon_path(name):
    roots = [getattr(sys, "_MEIPASS", None)]
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(sys.executable))
    roots.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for root in roots:
        if root and os.path.isfile(os.path.join(root, name)):
            return os.path.join(root, name)
    return None


def apply_app_icon(app, icon_name, app_id):
    """Set the window/taskbar icon; the AppUserModelID stops Windows grouping the app under python.exe."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except Exception:
            pass
    path = _icon_path(icon_name)
    if path:
        from PyQt6.QtGui import QIcon
        app.setWindowIcon(QIcon(path))
