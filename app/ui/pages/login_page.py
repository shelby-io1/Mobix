"""Full-window login screen shown inside the main window (single-window flow).

The background is a muted video that plays once and stops; the static image is
used as a fallback when the video is unavailable. Video frames are drawn into a
plain QLabel so the login card can be overlaid on top of them.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.database import create_session
from ...core.exceptions import AuthenticationError, MobixError
from ...models.user import User
from ...services.auth_service import AuthService
from ...utils.branding import login_background_pixmap, login_background_video


class LoginPage(QWidget):
    """A centered login card filling the whole application window.

    Emits ``login_succeeded`` with the authenticated user, or ``quit_requested``
    when the user chooses to leave.
    """

    login_succeeded = Signal(object)
    quit_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("loginPage")
        self.user: User | None = None
        self._session = None

        self._video_path = login_background_video()
        self._bg_pixmap = login_background_pixmap()
        self._bg_cached: QPixmap | None = None
        self._frame_pixmap = self._bg_pixmap

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ---- Background (video frames in a QLabel, or painted image fallback) ----
        self._video_label = QLabel(self)
        self._video_label.setObjectName("loginVideo")
        self._video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._video_label, 0, 0)

        self._player: QMediaPlayer | None = None
        if self._video_path is not None:
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._audio.setMuted(True)
            self._player.setAudioOutput(self._audio)
            sink = QVideoSink(self)
            sink.videoFrameChanged.connect(self._on_video_frame)
            self._player.setVideoSink(sink)
            self._player.setSource(QUrl.fromLocalFile(str(self._video_path)))
            self._player.setLoops(QMediaPlayer.Loops.Once)

        # ---- Centered login card (overlay on top of the background) ----
        self.card_overlay = QWidget(self)
        card_area = QVBoxLayout(self.card_overlay)
        card_area.setContentsMargins(0, 0, 0, 0)
        card_area.addStretch(1)

        card = QWidget()
        card.setObjectName("card")
        card.setFixedWidth(400)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 30, 28, 26)
        card_layout.setSpacing(10)

        brand = QLabel("Mobix")
        brand.setObjectName("loginBrand")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("RETAIL INTELLIGENCE & POS")
        subtitle.setObjectName("loginBrandSubtitle")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hint = QLabel("Sign in to continue")
        hint.setObjectName("pageSubtitle")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("Username")
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("Password")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)

        self.error_label = QLabel()
        self.error_label.setObjectName("loginError")
        self.error_label.setWordWrap(True)
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.hide()

        self.login_button = QPushButton("Login")
        self.login_button.setProperty("class", "primary")
        self.login_button.setCursor(Qt.CursorShape.PointingHandCursor)

        self.quit_button = QPushButton("Quit")
        self.quit_button.setProperty("class", "ghost")
        self.quit_button.setCursor(Qt.CursorShape.PointingHandCursor)

        card_layout.addWidget(brand)
        card_layout.addWidget(subtitle)
        card_layout.addSpacing(8)
        card_layout.addWidget(hint)
        card_layout.addWidget(self.username_edit)
        card_layout.addWidget(self.password_edit)
        card_layout.addWidget(self.error_label)
        card_layout.addSpacing(6)
        card_layout.addWidget(self.login_button)
        card_layout.addWidget(self.quit_button)

        center_row = QHBoxLayout()
        center_row.addStretch(1)
        center_row.addWidget(card)
        center_row.addStretch(1)
        card_area.addLayout(center_row)

        card_area.addStretch(1)
        layout.addWidget(self.card_overlay, 0, 0)
        self.card_overlay.raise_()

        self.username_edit.returnPressed.connect(self.password_edit.setFocus)
        self.password_edit.returnPressed.connect(self._try_login)
        self.login_button.clicked.connect(self._try_login)
        self.quit_button.clicked.connect(self.quit_requested.emit)
        self.username_edit.setFocus()

    # ---- Video playback lifecycle ----

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._player is not None and self._player.source() is not None:
            self._player.play()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        if (
            self._player is not None
            and self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        ):
            self._player.pause()

    def _on_video_frame(self, frame) -> None:
        if not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        self._frame_pixmap = QPixmap.fromImage(image)
        self._update_video_pixmap()

    def _update_video_pixmap(self) -> None:
        if self._frame_pixmap is None or self._frame_pixmap.isNull():
            return
        size = self._video_label.size()
        if size.isEmpty():
            return
        scaled = self._frame_pixmap.scaled(
            size,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (scaled.width() - size.width()) // 2
        y = (scaled.height() - size.height()) // 2
        self._video_label.setPixmap(scaled.copy(x, y, size.width(), size.height()))

    # ---- Form behaviour ----

    def focus_login(self) -> None:
        self.username_edit.setFocus()

    def reset(self) -> None:
        """Clear the form and close the previous session (used on logout)."""
        self.username_edit.clear()
        self.password_edit.clear()
        self.error_label.hide()
        self.user = None
        self.shutdown()

    def _try_login(self) -> None:
        username = self.username_edit.text().strip()
        password = self.password_edit.text()
        if not username or not password:
            self._show_error("Please enter both username and password.")
            return
        if self._session is None:
            self._session = create_session()
        try:
            user = AuthService(self._session).authenticate(username, password)
            self._session.commit()
        except (AuthenticationError, MobixError) as exc:
            self._session.rollback()
            self._show_error(str(exc))
            return
        self.user = user
        self.error_label.hide()
        self.login_succeeded.emit(user)

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()

    # ---- Static image fallback ----

    def _bg_pixmap_for_size(self, size) -> QPixmap:
        if self._bg_pixmap.isNull():
            return QPixmap()
        if self._bg_cached is None or self._bg_cached.size() != size:
            scaled = self._bg_pixmap.scaled(
                size,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (scaled.width() - size.width()) // 2
            y = (scaled.height() - size.height()) // 2
            self._bg_cached = scaled.copy(x, y, size.width(), size.height())
        return self._bg_cached

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        if self._video_path is not None:
            return  # video covers the background
        pixmap = self._bg_pixmap_for_size(self.size())
        if not pixmap.isNull():
            painter = QPainter(self)
            painter.drawPixmap(0, 0, pixmap)
            painter.end()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._bg_cached = None
        self._update_video_pixmap()

    def shutdown(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
