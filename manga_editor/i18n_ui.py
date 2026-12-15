"""Language picker shared by the Editor and the Reader: saves the choice and restarts the app so every text is rebuilt."""
import sys

from PyQt6.QtWidgets import QInputDialog, QMessageBox

from . import i18n, updater
from .i18n import tr
from .update_ui import restart_window


def restart_command(kind):
    """The command that starts this app again: the packaged exe, or the same script under the same Python."""
    if kind == "reader" and updater.reader_install_supported():
        return [updater.reader_exe_path()]
    if kind == "editor" and updater.editor_install_supported():
        return [updater.editor_launcher_path()]
    return [sys.executable, *sys.argv]


def choose_language(window, settings, kind):
    codes = [code for code, _name in i18n.LANGUAGES]
    names = [name for _code, name in i18n.LANGUAGES]
    title = tr("Ngôn ngữ giao diện")
    name, accepted = QInputDialog.getItem(
        window, title, tr("Chọn ngôn ngữ giao diện:"), names, codes.index(i18n.language()), False,
    )
    if not accepted or codes[names.index(name)] == i18n.language():
        return
    i18n.save_language(settings, codes[names.index(name)])
    answer = QMessageBox.question(
        window, title, tr("Cần khởi động lại để áp dụng ngôn ngữ mới. Khởi động lại ngay?"),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    if answer == QMessageBox.StandardButton.Yes:
        restart_window(window, restart_command(kind))
