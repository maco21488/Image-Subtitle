"""Qt side of the updater: check GitHub, offer the update, download it with progress, install and restart."""
from .i18n import tr
import os
import shutil
import tempfile
import threading
import time

from PyQt6.QtCore import QObject, QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from . import updater
from .updater import UpdateCancelled, UpdateError

AUTO_CHECK_INTERVAL = 6 * 3600
AUTO_CHECK_DELAY_MS = 4000


class UpdateController(QObject):
    """One per main window; `window` is the parent of every dialog and is closed to restart."""

    _checked = pyqtSignal(object, str, bool)
    _progress = pyqtSignal(int, int)
    _downloaded = pyqtSignal(str, str)

    def __init__(self, window, settings, target):
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.target = target
        self._busy = False
        self._cancel = threading.Event()
        self._dialog = None
        self._temp_dir = None
        self._release = None
        self._checked.connect(self._on_checked)
        self._progress.connect(self._on_progress)
        self._downloaded.connect(self._on_downloaded)

    # ── Entry points ──────────────────────────────────────────────────────────────────────────
    def check_now(self):
        self._start_check(manual=True)

    def schedule_auto_check(self):
        if not self.settings.value("update/auto_check", True, type=bool):
            return
        last = self.settings.value("update/last_check", 0.0, type=float)
        if time.time() - last < AUTO_CHECK_INTERVAL:
            return
        QTimer.singleShot(AUTO_CHECK_DELAY_MS, lambda: self._start_check(manual=False))

    # ── Check ─────────────────────────────────────────────────────────────────────────────────
    def _start_check(self, manual):
        if self._busy:
            return
        self._busy = True
        if manual:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        def work():
            try:
                self._checked.emit(updater.fetch_latest_release(), "", manual)
            except UpdateError as error:
                self._checked.emit(None, str(error), manual)
            except Exception as error:  # a worker thread must never raise: the result goes back through the signal
                self._checked.emit(None, tr("Lỗi không mong muốn: {0}").format(error), manual)

        threading.Thread(target=work, daemon=True).start()

    def _on_checked(self, release, error, manual):
        if manual:
            QApplication.restoreOverrideCursor()
        self._busy = False
        if release is None:
            if manual:
                QMessageBox.warning(self.window, tr("Cập nhật"), error)
            return
        self.settings.setValue("update/last_check", time.time())
        asset = updater.find_asset(release, self.target.asset_prefix)
        if not updater.is_newer(release.tag, updater.current_version()):
            if manual:
                QMessageBox.information(
                    self.window, tr("Cập nhật"), tr("Bạn đang dùng bản mới nhất (v{0}).").format(updater.current_version()),
                )
            return
        if asset is None:
            if manual:
                QMessageBox.information(
                    self.window, tr("Cập nhật"), tr("Bản {0} chưa có gói cho {1}.").format(release.tag, self.target.name),
                )
            return
        if not manual and self.settings.value("update/skipped", "", type=str) == release.tag:
            return
        self._offer(release, asset)

    def _offer(self, release, asset):
        can_install = self.target.supported()
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(tr("Có bản cập nhật"))
        box.setText(tr("{0} {1} đã có (đang dùng v{2}).").format(self.target.name, release.tag, updater.current_version()))
        if release.notes:
            box.setDetailedText(release.notes)
        if can_install:
            box.setInformativeText(tr("Tải và cài đặt bây giờ?"))
            install = box.addButton(tr("Cập nhật ngay"), QMessageBox.ButtonRole.AcceptRole)
        else:
            box.setInformativeText(tr("Bản chạy từ mã nguồn không tự cập nhật được. Mở trang tải về?"))
            install = box.addButton(tr("Mở trang tải về"), QMessageBox.ButtonRole.AcceptRole)
        skip = box.addButton(tr("Bỏ qua bản này"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Để sau"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is skip:
            self.settings.setValue("update/skipped", release.tag)
        elif clicked is install:
            if can_install:
                self._release = release
                self._start_download(asset)
            else:
                QDesktopServices.openUrl(QUrl(release.page_url))

    # ── Download ──────────────────────────────────────────────────────────────────────────────
    def _start_download(self, asset):
        self._busy = True
        self._cancel.clear()
        self._temp_dir = tempfile.mkdtemp(prefix="manga_update_")
        dialog = QProgressDialog(tr("Đang tải {0}...").format(asset.name), tr("Hủy"), 0, 100, self.window)
        dialog.setWindowTitle(tr("Đang tải bản cập nhật"))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(self._cancel.set)
        dialog.show()
        self._dialog = dialog
        temp_dir = self._temp_dir

        def work():
            try:
                path = updater.download_asset(
                    asset, temp_dir, progress=lambda done, total: self._progress.emit(done, total),
                    cancelled=self._cancel.is_set,
                )
                self._downloaded.emit(path, "")
            except UpdateCancelled:
                self._downloaded.emit("", "")
            except UpdateError as error:
                self._downloaded.emit("", str(error))
            except Exception as error:
                self._downloaded.emit("", tr("Lỗi không mong muốn: {0}").format(error))

        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, done, total):
        if self._dialog is None:
            return
        if total > 0:
            self._dialog.setMaximum(total)
            self._dialog.setValue(min(done, total))
            self._dialog.setLabelText(tr("Đã tải {0:.1f} / {1:.1f} MB").format(done / 1048576, total / 1048576))

    def _on_downloaded(self, path, error):
        dialog, self._dialog = self._dialog, None
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        if not path:
            self._finish()
            if error:
                QMessageBox.warning(self.window, tr("Cập nhật"), error)
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.target.install(path)
        except UpdateError as install_error:
            QApplication.restoreOverrideCursor()
            self._finish()
            self._offer_manual(str(install_error))
            return
        QApplication.restoreOverrideCursor()
        self._finish()
        self.settings.setValue("update/skipped", "")
        self._offer_restart()

    def _finish(self):
        self._busy = False
        if self._temp_dir:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None

    def _offer_manual(self, message):
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(tr("Cập nhật thất bại"))
        box.setText(message)
        open_page = box.addButton(tr("Mở trang tải về"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Đóng"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_page:
            page = self._release.page_url if self._release else updater.RELEASES_URL
            QDesktopServices.openUrl(QUrl(page))

    # ── Restart ───────────────────────────────────────────────────────────────────────────────
    def _offer_restart(self):
        answer = QMessageBox.question(
            self.window, tr("Cập nhật xong"),
            tr("Đã cập nhật {0}. Khởi động lại ngay để dùng bản mới?").format(self.target.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        restart_window(self.window, self.target.relaunch_command())


def restart_window(window, command):
    """Close `window` and start `command` in its place; stays open when the window refuses to close (unsaved changes)."""
    window.close()
    if window.isVisible():
        return
    try:
        updater.relaunch(command, cwd=os.path.dirname(command[0]))
    except OSError as error:
        QMessageBox.warning(None, tr("Cập nhật"), tr("Không tự mở lại được ứng dụng: {0}").format(error))
    QApplication.quit()
