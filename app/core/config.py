"""Application configuration.

Uses pydantic-settings. Runtime paths are resolved relative to the
project root so the app keeps working when packaged with PyInstaller
(frozen executables resolve to the bundle directory).
"""

from __future__ import annotations

from pathlib import Path
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


APP_NAME = "Mobix"
APP_VERSION = "1.0.0"
APP_SUBTITLE = "Offline Retail Intelligence & POS System"


class Paths:
    """Filesystem locations used by the application."""

    def __init__(self, base_dir: Path | None = None) -> None:
        if base_dir is None:
            base_dir = Path(__file__).resolve().parents[2]
        self.base_dir = base_dir
        self.data_dir = base_dir / "data"
        self.logs_dir = base_dir / "logs"
        self.assets_dir = base_dir / "assets"
        self.backups_dir = self.data_dir / "backups"
        self.invoices_dir = self.data_dir / "invoices"
        self.reports_dir = base_dir / "reports"
        self.exports_dir = base_dir / "exports"
        self.database_file = self.data_dir / "mobix.db"
        for folder in (self.data_dir, self.logs_dir, self.backups_dir, self.invoices_dir, self.reports_dir, self.exports_dir):
            folder.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Environment/config-file driven settings (prefixed MOBIX_)."""

    model_config = SettingsConfigDict(
        env_prefix="MOBIX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = APP_NAME
    app_version: str = APP_VERSION
    app_subtitle: str = APP_SUBTITLE
    log_level: str = "INFO"
    default_theme: str = "dark"
    database_file: str = ""


def get_paths() -> Paths:
    return Paths()


def get_settings() -> Settings:
    return Settings()


def database_url() -> str:
    settings = Settings()
    if settings.database_file:
        path = Path(settings.database_file)
    else:
        path = get_paths().database_file
    return f"sqlite:///{path.resolve().as_posix()}"
