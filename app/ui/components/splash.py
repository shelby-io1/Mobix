"""Centered brand splash that fades in, holds, then fades out."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QLabel,
    QVBoxLayout,
    QWidget,
)


class SplashOverlay(QWidget):
    """Full-window overlay showing the Mobix brand with a fade animation.

    The brand fades in, pauses, then fades out so the window underneath is
    revealed. ``finished`` is emitted once the animation completes.
    """

    finished = Signal()

    _DURATION_MS = 2800

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("splashOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.brand = QLabel("Mobix")
        self.brand.setObjectName("splashBrand")
        self.brand.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.subtitle = QLabel("Retail Intelligence & POS")
        self.subtitle.setObjectName("splashSubtitle")
        self.subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addStretch(1)
        layout.addWidget(self.brand)
        layout.addWidget(self.subtitle)
        layout.addStretch(1)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)

        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(self._DURATION_MS)
        self._anim.setStartValue(0.0)
        self._anim.setKeyValueAt(0.0, 0.0)
        self._anim.setKeyValueAt(0.15, 1.0)
        self._anim.setKeyValueAt(0.80, 1.0)
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._anim.finished.connect(self._on_finished)

    def play(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.resize(parent.size())
        self._effect.setOpacity(0.0)
        self.show()
        self.raise_()
        self._anim.start()

    def _on_finished(self) -> None:
        self.hide()
        self.finished.emit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            self.resize(parent.size())
