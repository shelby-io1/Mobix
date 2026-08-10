"""Password hashing utilities.

Uses bcrypt directly (modern, salted, deliberately slow) so plaintext
passwords are never persisted.
"""

from __future__ import annotations

import bcrypt

_PASSWORD_MAX_LENGTH = 72  # bcrypt ignores bytes past 72, so cap early


def hash_password(password: str) -> str:
    """Return a bcrypt hash string for the given password."""
    if password is None or len(password) > _PASSWORD_MAX_LENGTH:
        raise ValueError("Password must be at most 72 characters.")
    raw = password.encode("utf-8")
    return bcrypt.hashpw(raw, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Return True when the password matches the stored bcrypt hash."""
    if not password or not password_hash:
        return False
    try:
        expected = password_hash.encode("ascii")
        return bcrypt.checkpw(password.encode("utf-8"), expected)
    except (ValueError, TypeError):
        return False
