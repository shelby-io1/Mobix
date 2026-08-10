"""Service base class: session + optional current-user context."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..core.database import create_session
from ..core.exceptions import PermissionDeniedError
from ..models.user import User


class ServiceBase:
    """Services own business rules and transactions.

    ``current_user`` is optional; when present the service can enforce
    permissions and attribute audit entries to the user.
    """

    def __init__(self, session: Session | None = None, current_user: User | None = None):
        self._owns_session = session is None
        self.session = session or create_session()
        self.current_user = current_user

    def begin_nested(self):
        """Start a SAVEPOINT block that behaves correctly on SQLite.

        pysqlite begins the underlying SQLite transaction lazily before the
        first DML statement, so a SAVEPOINT issued first would implicitly
        begin (and, on RELEASE, COMMIT) the whole transaction. Forcing a
        real BEGIN first makes SAVEPOINT/RELEASE/ROLLBACK honour the outer
        transaction, so a failed atomic block never leaks partial rows.
        """
        dbapi = self.session.connection().connection
        if hasattr(dbapi, "in_transaction") and not dbapi.in_transaction:
            dbapi.execute("BEGIN")
            dbapi.in_transaction = True
        return self.session.begin_nested()

    def close(self) -> None:
        if self._owns_session:
            self.session.close()

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.commit()
        finally:
            self.close()

    def require_permission(self, code: str) -> None:
        """Raise if the current user's role lacks the given permission."""
        if self.current_user is None:
            return
        if not self.has_permission(code):
            raise PermissionDeniedError(
                f"You do not have permission to perform this action ({code})."
            )

    def has_permission(self, code: str) -> bool:
        """True when the current user's role grants ``code`` (None user = True)."""
        if self.current_user is None:
            return True
        user = self.session.get(User, self.current_user.id)
        if user is None or not user.active:
            return False
        permissions = {p.code for p in user.role.permissions} if user.role else set()
        return code in permissions
