"""Theme system: load and apply reusable QSS styles (dark/light)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

STYLES_DIR = Path(__file__).resolve().parent.parent / "ui" / "styles"
AVAILABLE_THEMES = ("dark", "light")

_current_theme = "dark"


def is_dark_theme() -> bool:
    """Current active theme name (shared across all ThemeManager instances)."""
    return _current_theme == "dark"


class ThemeManager:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self._styles: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        for name in AVAILABLE_THEMES:
            path = STYLES_DIR / f"{name}.qss"
            if path.exists():
                self._styles[name] = path.read_text(encoding="utf-8")

    def apply(self, name: str | None = None) -> str:
        global _current_theme
        name = name or _current_theme
        if name not in self._styles:
            name = "dark"
        self.app.setStyleSheet(self._styles.get(name, ""))
        _current_theme = name
        return name

    def is_dark(self) -> bool:
        return is_dark_theme()

    def toggle(self) -> str:
        next_theme = "light" if is_dark_theme() else "dark"
        return self.apply(next_theme)
