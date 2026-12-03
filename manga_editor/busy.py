"""Progress window and background run for steps that would otherwise make the app look frozen."""

import contextlib
import threading

from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtWidgets import QApplication, QProgressDialog


@contextlib.contextmanager
def busy_dialog(parent, title, label, maximum=0):
    """Modal progress (maximum 0 = no known total) with a wait cursor; the yielded dialog takes setValue/setLabelText."""
    dialog = QProgressDialog(label, None, 0, max(0, int(maximum)), parent)
    dialog.setWindowTitle(title)
    dialog.setMinimumDuration(0)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    dialog.setCancelButton(None)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    dialog.setValue(0)
    dialog.show()
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    QApplication.processEvents()
    try:
        yield dialog
    finally:
        QApplication.restoreOverrideCursor()
        dialog.close()
        dialog.deleteLater()
        QApplication.processEvents()


def run_blocking(parent, fn):
    """Run `fn` (no Qt objects inside) on a plain thread while the window keeps repainting; returns its result."""
    box = {"value": None, "error": None}

    def target():
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised on the calling thread
            box["error"] = exc

    thread = threading.Thread(target=target, name="busy-call", daemon=True)
    loop = QEventLoop(parent)
    poll = QTimer(loop)
    poll.setInterval(20)
    poll.timeout.connect(lambda: loop.quit() if not thread.is_alive() else None)
    thread.start()
    poll.start()
    if thread.is_alive():
        loop.exec()
    poll.stop()
    thread.join()
    if box["error"] is not None:
        raise box["error"]
    return box["value"]
