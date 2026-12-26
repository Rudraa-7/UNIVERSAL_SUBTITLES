"""Always-on-top subtitle overlay. Clicks pass through to the app below."""

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class SubtitleOverlay(QWidget):
    """Frameless, click-through window that shows subtitle text at the bottom of a screen."""

    PAD_X = 26
    PAD_Y = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Subtitles")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self._box = QFrame(self)
        self._box.setObjectName("box")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._box)

        inner = QVBoxLayout(self._box)
        inner.setContentsMargins(self.PAD_X, self.PAD_Y, self.PAD_X, self.PAD_Y)

        self._label = QLabel(self._box)
        self._label.setObjectName("text")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        inner.addWidget(self._label)

        shadow = QGraphicsDropShadowEffect(self._label)
        shadow.setBlurRadius(8)
        shadow.setOffset(0, 2)
        shadow.setColor(QColor(0, 0, 0, 230))
        self._label.setGraphicsEffect(shadow)

        self.setStyleSheet(
            """
            #box { background-color: rgba(0, 0, 0, 175); border-radius: 14px; }
            #text { color: #ffffff; }
            """
        )

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    # ------------------------------------------------------------------ api
    def show_text(self, text: str, font_px: int, hold_ms: int, screen=None) -> None:
        """Show text on the given screen for hold_ms milliseconds."""
        screen = screen or QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()

        font = QFont("Segoe UI")
        font.setPixelSize(max(8, int(font_px)))
        font.setWeight(QFont.Weight.DemiBold)
        self._label.setFont(font)

        max_text_w = max(120, int(geo.width() * 0.78) - 2 * self.PAD_X)
        fm = QFontMetrics(font)
        rect = fm.boundingRect(
            QRect(0, 0, max_text_w, 100000),
            int(Qt.TextFlag.TextWordWrap.value),
            text,
        )

        self._label.setText(text)
        self._label.setFixedSize(
            QSize(min(max_text_w, rect.width() + 4), rect.height() + 4)
        )
        self._box.adjustSize()
        self.adjustSize()

        x = geo.x() + (geo.width() - self.width()) // 2
        bottom_margin = max(40, int(geo.height() * 0.05))
        y = geo.y() + geo.height() - self.height() - bottom_margin
        self.move(x, y)

        self._hide_timer.stop()
        self.show()
        self.raise_()
        self._hide_timer.start(max(500, int(hold_ms)))

    def hide_now(self) -> None:
        self._hide_timer.stop()
        self.hide()
