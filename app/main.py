"""Mobix entry point.

Usage:
    python -m app.main
"""

from __future__ import annotations

import sys

from app.core.application import build_application
from app.core.database import create_session
from app.services.auth_service import AuthService
from app.ui.dialogs.owner_setup_dialog import OwnerSetupDialog
from app.ui.main_window import MainWindow


def main() -> int:
    app = build_application(sys.argv)

    session = create_session()
    try:
        has_users = AuthService(session).has_users()
    finally:
        session.close()

    window = MainWindow(app)

    if not has_users:
        setup = OwnerSetupDialog()
        if setup.exec() != setup.DialogCode.Accepted or setup.user is None:
            return 0
        window.complete_setup(setup.user)

    window.show()
    exit_code = app.exec()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
