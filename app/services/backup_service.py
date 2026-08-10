"""Backup & restore service.

Creates consistent SQLite snapshots using the SQLite online-backup API
(safe under WAL mode), validates candidate backups, restores them into
the live database, prunes old backups and supports scheduled automatic
backups driven by settings.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..core.config import Settings, get_paths
from ..core.constants import AUDIT_BACKUP_CREATED, AUDIT_RESTORE_PERFORMED
from ..core.exceptions import BackupError
from .audit_service import AuditService
from .base import ServiceBase
from .settings_service import SettingsService

BACKUP_EXTENSION = ".mobixbak"
BACKUP_PREFIX = "mobix_backup_"


@dataclass
class BackupInfo:
    path: Path
    name: str
    size: int
    created: datetime


def _db_path() -> Path:
    """Resolve the live SQLite database file (honours MOBIX_DATABASE_FILE)."""
    settings = Settings()
    if settings.database_file:
        return Path(settings.database_file).resolve()
    return get_paths().database_file.resolve()


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


class BackupService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.settings = SettingsService(self.session, self.current_user)

    # ---- Paths ---------------------------------------------------------
    def backup_directory(self, directory: str | None = None) -> Path:
        chosen = directory or self.settings.get("backup_directory") or ""
        base = Path(chosen).expanduser() if chosen else get_paths().backups_dir
        base.mkdir(parents=True, exist_ok=True)
        return base

    # ---- Create --------------------------------------------------------
    def create_backup(self, directory: str | None = None) -> BackupInfo:
        """Snapshot the live database and return backup metadata.

        The online-backup API captures a consistent snapshot even when the
        live database is in WAL mode with uncheckpointed frames.
        """
        self.require_permission("BACKUP_MANAGE")
        db_file = _db_path()
        if not db_file.exists():
            raise BackupError(f"Database file not found: {db_file}")

        out_dir = self.backup_directory(directory)
        now = datetime.now()
        name = f"{BACKUP_PREFIX}{now.strftime('%Y%m%d_%H%M%S')}{BACKUP_EXTENSION}"
        target = out_dir / name
        if target.exists():
            name = f"{BACKUP_PREFIX}{now.strftime('%Y%m%d_%H%M%S_%f')}{BACKUP_EXTENSION}"
            target = out_dir / name

        try:
            source = sqlite3.connect(str(db_file))
            try:
                destination = sqlite3.connect(str(target))
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            finally:
                source.close()
        except sqlite3.Error as exc:
            raise BackupError(f"Backup failed: {exc}") from exc

        info = self._info_for(target)
        AuditService(self.session, self.current_user).log(
            AUDIT_BACKUP_CREATED,
            "Backup",
            info.name,
            f"Created backup {info.name} ({info.size} bytes)",
        )
        self._prune_from_settings()
        self.session.flush()
        return info

    # ---- List / inspect ------------------------------------------------
    def list_backups(self, directory: str | None = None) -> list[BackupInfo]:
        out_dir = self.backup_directory(directory)
        backups = [
            self._info_for(path)
            for path in out_dir.glob(f"{BACKUP_PREFIX}*{BACKUP_EXTENSION}")
        ]
        return sorted(backups, key=lambda b: b.created, reverse=True)

    def _info_for(self, path: Path) -> BackupInfo:
        stat = path.stat()
        return BackupInfo(
            path=path,
            name=path.name,
            size=stat.st_size,
            created=datetime.fromtimestamp(stat.st_mtime),
        )

    def validate_backup(self, path: str | Path) -> BackupInfo:
        """Check a candidate file is a valid SQLite database."""
        path = Path(path)
        if not path.exists() or not path.is_file():
            raise BackupError(f"Backup file not found: {path}")
        if path.stat().st_size < 100:
            raise BackupError(f"'{path.name}' is not a valid SQLite database (too small).")
        try:
            with path.open("rb") as handle:
                if handle.read(16) != b"SQLite format 3\x00":
                    raise BackupError(f"'{path.name}' is not a SQLite database.")
            connection = sqlite3.connect(str(path))
            try:
                if connection.execute("PRAGMA schema_version").fetchone() is None:
                    raise BackupError(f"'{path.name}' is not a valid SQLite database.")
                check = connection.execute("PRAGMA integrity_check").fetchone()
                if check is None or check[0] != "ok":
                    raise BackupError(f"'{path.name}' failed integrity check.")
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise BackupError(f"'{path.name}' is not a valid database: {exc}") from exc
        return self._info_for(path)

    # ---- Restore -------------------------------------------------------
    def restore_backup(self, path: str | Path) -> BackupInfo:
        """Replace the live database with a validated backup snapshot.

        Uses the SQLite online-backup API so the swap is transactional and
        safe even when the destination connection is open in WAL mode.
        """
        self.require_permission("BACKUP_MANAGE")
        info = self.validate_backup(path)
        target = _db_path()
        if info.path.resolve() == target.resolve():
            raise BackupError("Refusing to restore a backup onto itself.")

        try:
            source = sqlite3.connect(str(info.path))
            try:
                destination = sqlite3.connect(str(target))
                try:
                    source.backup(destination)
                finally:
                    destination.close()
            finally:
                source.close()
        except sqlite3.Error as exc:
            raise BackupError(f"Restore failed: {exc}") from exc

        # Discard stale WAL frames so readers never see pre-restore data.
        for suffix in ("-wal", "-shm"):
            stale = Path(str(target) + suffix)
            if stale.exists():
                try:
                    stale.unlink()
                except OSError:
                    pass

        AuditService(self.session, self.current_user).log(
            AUDIT_RESTORE_PERFORMED,
            "Database",
            None,
            f"Restored database from {info.name}",
        )
        self.session.flush()
        return info

    # ---- Delete / retention --------------------------------------------
    def delete_backup(self, path: str | Path) -> bool:
        self.require_permission("BACKUP_MANAGE")
        path = Path(path)
        if not path.exists() or not path.is_file():
            return False
        path.unlink()
        return True

    def prune_backups(self, keep: int, directory: str | None = None) -> int:
        """Delete oldest backups beyond ``keep``. Returns count removed."""
        if keep < 0:
            raise BackupError("Retention count cannot be negative.")
        backups = self.list_backups(directory)
        removed = 0
        for backup in backups[keep:]:
            try:
                backup.path.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def _prune_from_settings(self) -> None:
        keep = self.settings.get_int("backup_retention_count", 10)
        self.prune_backups(keep)

    # ---- Scheduled automatic backups -----------------------------------
    def auto_backup_if_due(self, now: datetime | None = None) -> BackupInfo | None:
        """Create a backup when automatic backups are enabled and due.

        Returns the created backup metadata, or None when not enabled/due.
        """
        now = now or datetime.now()
        if not self.settings.get_bool("backup_auto_enabled", False):
            return None

        interval_hours = self.settings.get_int("backup_auto_interval_hours", 24)
        last = _parse_datetime(self.settings.get("backup_last_run"))
        if last is not None:
            due_at = last + timedelta(hours=interval_hours)
            if now < due_at:
                return None

        info = self.create_backup()
        self.settings.set(
            "backup_last_run",
            now.isoformat(timespec="seconds"),
            category="backup",
        )
        self.session.flush()
        return info
