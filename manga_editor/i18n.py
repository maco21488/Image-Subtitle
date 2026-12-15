"""Interface language: `tr()` maps the Vietnamese source text of the UI to the chosen language (Vietnamese stays as written)."""

DEFAULT = "vi"
LANGUAGES = (("vi", "Tiếng Việt"), ("en", "English"))
SETTINGS_KEY = "ui_language"

_current = DEFAULT
_table = {}
_reverse = None


def set_language(code):
    global _current, _table, _reverse
    _current = code if code in dict(LANGUAGES) else DEFAULT
    _reverse = None
    if _current == "en":
        from .i18n_en import STRINGS

        _table = STRINGS
    else:
        _table = {}


def language():
    return _current


def init_from_settings(organization, application):
    """Pick the saved language; call before any UI module is imported, as class-level texts are translated on import."""
    import os

    from PyQt6.QtCore import QSettings

    saved = str(QSettings(organization, application).value(SETTINGS_KEY, "") or "")
    set_language(os.environ.get("MANGA_UI_LANGUAGE") or saved)


def save_language(settings, code):
    settings.setValue(SETTINGS_KEY, code if code in dict(LANGUAGES) else DEFAULT)


def tr(text):
    return _table.get(text) or text


def untr(text):
    """The Vietnamese source of a displayed text, for texts that are also used as keys (combo entries and the like)."""
    global _reverse
    if not _table:
        return text
    if _reverse is None:
        _reverse = {}
        for source, shown in _table.items():
            _reverse.setdefault(shown, source)
    return _reverse.get(text, text)
