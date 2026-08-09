"""Mobix entry point.

Usage:
    python -m app.main
"""

from __future__ import annotations

import sys

from app.core.application import build_application
from app.ui.main_window import MainWindow


def main() -> int:
    app = build_application(sys.argv)
    window = MainWindow(app)
    window.show()
    exit_code = app.exec()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
