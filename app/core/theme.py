"""Theme system: load and apply reusable QSS styles (dark/light)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

STYLES_DIR = Path(__file__).resolve().parent.parent / "ui" / "styles"
AVAILABLE_THEMES = ("dark", "light")


class ThemeManager:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.current = "dark"
        self._styles: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        for name in AVAILABLE_THEMES:
            path = STYLES_DIR / f"{name}.qss"
            if path.exists():
                self._styles[name] = path.read_text(encoding="utf-8")

    def apply(self, name: str | None = None) -> str:
        name = name or self.current
        if name not in self._styles:
            name = "dark"
        self.app.setStyleSheet(self._styles.get(name, ""))
        self.current = name
        return name

    def is_dark(self) -> bool:
        return self.current == "dark"

    def toggle(self) -> str:
        next_theme = "light" if self.current == "dark" else "dark"
        return self.apply(next_theme)
