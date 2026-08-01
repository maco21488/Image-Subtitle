__all__ = ["MangaEditorPro"]


def __getattr__(name):
    if name == "MangaEditorPro":
        import importlib
        # Use importlib to prevent PyInstaller from statically following this import
        mod = importlib.import_module(".main_window", package=__name__)
        return mod.MangaEditorPro
    raise AttributeError(name)
