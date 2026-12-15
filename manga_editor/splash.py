"""Start-up screen: dark like the app, naming the step being loaded and how far along it is."""

from .i18n import tr
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QSplashScreen

from .theme import ACCENT, BODY_BG, LINE_LIGHT, PANEL_BG, TEXT, TEXT_BRIGHT, TEXT_MUTED

SIZE = QSize(560, 300)


class LoadingSplash(QSplashScreen):
    def __init__(self):
        pixmap = QPixmap(SIZE)
        pixmap.fill(QColor(PANEL_BG))
        super().__init__(pixmap, Qt.WindowType.WindowStaysOnTopHint)
        self._message = tr("Đang khởi động...")
        self._progress = 0.0

    def set_step(self, message, progress=None):
        """Show what is loading now; `progress` (0..1) only ever moves forward."""
        self._message = message
        if progress is not None:
            self._progress = max(self._progress, min(1.0, float(progress)))
        self.repaint()
        QApplication.processEvents()

    def showMessage(self, message, alignment=0, color=None):  # keeps the QSplashScreen API
        self.set_step(str(message))

    def drawContents(self, painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width, height = SIZE.width(), SIZE.height()
        painter.setPen(QPen(QColor(LINE_LIGHT), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(0, 0, width - 1, height - 1)

        painter.setPen(QColor(TEXT_BRIGHT))
        title = QFont()
        title.setPixelSize(30)
        title.setBold(True)
        painter.setFont(title)
        painter.drawText(QRectF(0, 70, width, 44), Qt.AlignmentFlag.AlignCenter, "AI Manga Editor")
        subtitle = QFont()
        subtitle.setPixelSize(14)
        painter.setFont(subtitle)
        painter.setPen(QColor(TEXT_MUTED))
        painter.drawText(QRectF(0, 114, width, 24), Qt.AlignmentFlag.AlignCenter, "Pro Edition")

        bar = QRectF(60, 200, width - 120, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(BODY_BG))
        painter.drawRoundedRect(bar, 4, 4)
        if self._progress > 0:
            painter.setBrush(QColor(ACCENT))
            painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * self._progress, bar.height()), 4, 4)

        painter.setPen(QColor(TEXT))
        status = QFont()
        status.setPixelSize(13)
        painter.setFont(status)
        painter.drawText(QRectF(40, 222, width - 80, 24), Qt.AlignmentFlag.AlignCenter, self._message)
