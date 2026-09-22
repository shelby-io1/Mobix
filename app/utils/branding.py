"""Brand assets: login background image/video helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QPixmap

from ..core.config import get_paths


def login_background_pixmap() -> QPixmap:
    """Return the login screen background image (or a null pixmap if missing)."""
    path = get_paths().assets_dir / "login_bg.png"
    pixmap = QPixmap(str(path))
    return pixmap if not pixmap.isNull() else QPixmap()


def login_background_video() -> Path | None:
    """Return the login screen background video path, or None if missing."""
    path = get_paths().assets_dir / "login_bg.mp4"
    return path if path.is_file() else None
