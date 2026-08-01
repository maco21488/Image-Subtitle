import sys
from manga_editor.runtime_paths import configure_runtime_environment
from PyQt6.QtWidgets import QApplication, QSplashScreen, QMessageBox
from PyQt6.QtGui import QPixmap, QColor
from PyQt6.QtCore import Qt


def main():
    app = QApplication(sys.argv)
    layout, ok = configure_runtime_environment()
    if not ok and getattr(sys, "frozen", False):
        QMessageBox.critical(
            None,
            "Thiếu PyTorch/CUDA",
            "Ứng dụng đóng gói không thể tự cài đặt PyTorch/CUDA.\n"
            "Vui lòng chạy setup.bat hoặc setup.py bên ngoài để cài đặt dependencies."
        )
        sys.exit(1)

    splash_pix = QPixmap(480, 240)
    splash_pix.fill(QColor("#ffffff"))
    splash = QSplashScreen(splash_pix)
    splash.showMessage(
        "Đang khởi động ứng dụng...",
        Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom,
        QColor("#333333"),
    )
    splash.show()
    app.processEvents()

    from manga_editor.main_window import MangaEditorPro
    window = MangaEditorPro(splash=splash)
    window.showMaximized()
    splash.finish(window)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
 