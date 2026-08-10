"""Mobix entry point.

Usage:
    python -m app.main
"""

from __future__ import annotations

import sys

from app.core.application import build_application
from app.core.database import create_session
from app.services.auth_service import AuthService
from app.ui.dialogs.login_dialog import LoginDialog
from app.ui.dialogs.owner_setup_dialog import OwnerSetupDialog
from app.ui.main_window import MainWindow


def main() -> int:
    app = build_application(sys.argv)

    session = create_session()
    try:
        has_users = AuthService(session).has_users()
    finally:
        session.close()

    user = None
    if has_users:
        dialog = LoginDialog()
        if dialog.exec() != dialog.DialogCode.Accepted or dialog.user is None:
            return 0
        user = dialog.user
    else:
        setup = OwnerSetupDialog()
        if setup.exec() != setup.DialogCode.Accepted or setup.user is None:
            return 0
        user = setup.user

    window = MainWindow(app, current_user=user)
    window.show()
    exit_code = app.exec()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
