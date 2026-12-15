import os
import sys

# The embedded Python of the portable release may not put the script folder on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if sys.stderr is None or sys.stdout is None:  # pythonw.exe: keep errors in a log instead of losing them
    _log_dir = os.environ.get("MANGA_EDITOR_HOME") or os.path.dirname(os.path.abspath(__file__))
    os.makedirs(_log_dir, exist_ok=True)
    _log = open(os.path.join(_log_dir, "app.log"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or _log
    sys.stderr = sys.stderr or _log

from manga_editor import i18n
from manga_editor.i18n import tr

i18n.init_from_settings("MyMangaTool", "MangaEditor")  # before the UI modules: their class-level texts are translated on import
from manga_editor.runtime_paths import configure_runtime_environment
from PyQt6.QtWidgets import QApplication, QMessageBox

# Qt asks DirectWrite for the bitmap-only "MS Sans Serif" and logs a harmless failure.
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts=false")


def main():
    from manga_editor.app_icon import apply_app_icon, EDITOR_ICON, EDITOR_APP_ID
    app = QApplication(sys.argv)
    apply_app_icon(app, EDITOR_ICON, EDITOR_APP_ID)
    from manga_editor.splash import LoadingSplash
    from manga_editor.theme import apply_app_theme, enable_dark_title_bar
    apply_app_theme(app)
    splash = LoadingSplash()
    splash.show()
    splash.set_step(tr("Đang kiểm tra môi trường (CUDA, thư viện AI)..."), 0.08)

    layout, ok = configure_runtime_environment()
    if not ok and getattr(sys, "frozen", False):
        splash.close()
        QMessageBox.critical(
            None,
            tr("Thiếu PyTorch/CUDA"),
            tr("Ứng dụng đóng gói không thể tự cài đặt PyTorch/CUDA.\n"
               "Vui lòng chạy setup.bat hoặc setup.py bên ngoài để cài đặt dependencies.")
        )
        sys.exit(1)

    splash.set_step(tr("Đang tải thư viện (có thể mất vài giây lần đầu)..."), 0.2)
    from manga_editor.main_window import MangaEditorPro
    splash.set_step(tr("Đang khởi tạo cửa sổ..."), 0.35)
    window = MangaEditorPro(splash=splash)
    enable_dark_title_bar(window)
    splash.set_step(tr("Sắp xong..."), 1.0)
    window.showMaximized()
    splash.finish(window)
    window.schedule_update_check()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
 