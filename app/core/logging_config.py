"""Logging configuration: file + console handlers, never plaintext secrets."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from .config import get_paths, get_settings

_configured = False


def setup_logging() -> None:
    global _configured
    if _configured:
        return
    paths = get_paths()
    settings = get_settings()

    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    )

    root = logging.getLogger()
    root.setLevel(level)

    file_handler = logging.FileHandler(paths.logs_dir / "mobix.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    root.addHandler(console_handler)

    _configured = True


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
