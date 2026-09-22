"""Backup & Data page: backup/restore, auto-backup config and import/export."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.config import get_paths
from ...core.database import create_session, clear_business_data
from ...core.exceptions import MobixError
from ...services.backup_service import BackupService
from ...services.import_export_service import ImportExportService
from ..dialogs.base import confirm, show_error, show_info
from .base import BasePage


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def _cell(text: str) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    return item


class DataManagementPage(BasePage):
    def __init__(self, parent=None, current_user=None):
        super().__init__(
            "Backup / Data",
            "Create and restore backups, schedule automatic backups, and "
            "import/export catalog data.",
            parent=parent,
        )
        self.current_user = current_user
        self.session = create_session()
        self.backup_service = BackupService(self.session, self.current_user)
        self.can_backup = self.backup_service.has_permission("BACKUP_MANAGE")

        self.tabs = QTabWidget()
        self.content_layout.addWidget(self.tabs)
        self.tabs.addTab(self._build_backup_tab(), "Backup & Restore")
        self.tabs.addTab(self._build_transfer_tab(), "Import / Export")
        self.tabs.addTab(self._build_danger_tab(), "Danger Zone")

        self._load_settings()
        self._reload_backups()

    # ---- Backup & restore tab -------------------------------------------
    def _build_backup_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        self.create_btn = QPushButton("Create backup now")
        self.create_btn.setProperty("class", "primary")
        self.refresh_btn = QPushButton("Refresh")
        self.destination_label = QLabel()
        self.destination_label.setObjectName("cardTitle")
        self.create_btn.clicked.connect(self._create_backup)
        self.refresh_btn.clicked.connect(self._reload_backups)
        toolbar.addWidget(self.destination_label, 1)
        toolbar.addWidget(self.refresh_btn)
        toolbar.addWidget(self.create_btn)
        layout.addLayout(toolbar)

        config = QWidget()
        config.setObjectName("statCard")
        config_layout = QFormLayout(config)
        config_layout.setContentsMargins(18, 14, 18, 14)
        self.auto_enabled = QCheckBox("Enable automatic backups")
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 8760)
        self.interval_spin.setSuffix(" hours")
        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(0, 1000)
        self.retention_spin.setSuffix(" backups")
        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText("Leave empty for the default backup folder")
        self.browse_btn = QPushButton("Browse")
        self.browse_btn.clicked.connect(self._browse_dir)
        self.save_config_btn = QPushButton("Save")
        self.save_config_btn.setProperty("class", "primary")
        self.save_config_btn.clicked.connect(self._save_settings)

        dir_row = QHBoxLayout()
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(self.browse_btn)
        dir_row.addWidget(self.save_config_btn)

        config_layout.addRow(self.auto_enabled)
        config_layout.addRow("Interval", self.interval_spin)
        config_layout.addRow("Retention", self.retention_spin)
        config_layout.addRow("Backup folder", dir_row)
        layout.addWidget(config)

        self.backup_table = _make_table(["File", "Size", "Created"])
        layout.addWidget(self.backup_table, 1)

        actions = QHBoxLayout()
        self.restore_btn = QPushButton("Restore selected")
        self.delete_btn = QPushButton("Delete selected")
        self.restore_btn.clicked.connect(self._restore_backup)
        self.delete_btn.clicked.connect(self._delete_backup)
        actions.addStretch(1)
        actions.addWidget(self.delete_btn)
        actions.addWidget(self.restore_btn)
        layout.addLayout(actions)

        self.backup_status = QLabel()
        self.backup_status.setObjectName("cardTitle")
        layout.addWidget(self.backup_status)

        if not self.can_backup:
            for widget in (
                self.create_btn, self.refresh_btn, self.restore_btn,
                self.delete_btn, self.save_config_btn, self.browse_btn,
                self.auto_enabled, self.interval_spin, self.retention_spin,
                self.dir_edit,
            ):
                widget.setEnabled(False)
            self.backup_status.setText(
                "Backup and restore require the 'Backup and restore' "
                "permission (Owner)."
            )
        return tab

    # ---- Import / export tab ---------------------------------------------
    def _build_transfer_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        export_box = QWidget()
        export_box.setObjectName("statCard")
        export_layout = QVBoxLayout(export_box)
        export_layout.setContentsMargins(18, 14, 18, 14)
        export_title = QLabel("Export")
        export_title.setObjectName("statTitle")
        export_layout.addWidget(export_title)

        export_row = QHBoxLayout()
        self.export_entity = QComboBox()
        self.export_entity.addItems(["Products", "Customers", "Suppliers"])
        self.export_format = QComboBox()
        self.export_format.addItems(["CSV", "Excel (.xlsx)"])
        self.export_btn = QPushButton("Export...")
        self.export_btn.setProperty("class", "primary")
        self.export_btn.clicked.connect(self._export)
        export_row.addWidget(QLabel("Data"))
        export_row.addWidget(self.export_entity)
        export_row.addWidget(QLabel("Format"))
        export_row.addWidget(self.export_format)
        export_row.addStretch(1)
        export_row.addWidget(self.export_btn)
        export_layout.addLayout(export_row)
        layout.addWidget(export_box)

        import_box = QWidget()
        import_box.setObjectName("statCard")
        import_layout = QVBoxLayout(import_box)
        import_layout.setContentsMargins(18, 14, 18, 14)
        import_title = QLabel("Import")
        import_title.setObjectName("statTitle")
        import_layout.addWidget(import_title)

        import_row = QHBoxLayout()
        self.import_entity = QComboBox()
        self.import_entity.addItems(["Products", "Customers", "Suppliers"])
        self.import_btn = QPushButton("Choose file & import...")
        self.import_btn.setProperty("class", "primary")
        self.import_btn.clicked.connect(self._import)
        import_row.addWidget(QLabel("Data"))
        import_row.addWidget(self.import_entity)
        import_row.addStretch(1)
        import_row.addWidget(self.import_btn)
        import_layout.addLayout(import_row)

        hint = QLabel(
            "Imports upsert by natural key (SKU for products, code for "
            "customers/suppliers). Rows with errors are skipped and reported "
            "without affecting the rest of the file."
        )
        hint.setObjectName("statCaption")
        hint.setWordWrap(True)
        import_layout.addWidget(hint)
        layout.addWidget(import_box)

        self.transfer_status = QLabel()
        self.transfer_status.setObjectName("cardTitle")
        layout.addWidget(self.transfer_status)
        layout.addStretch(1)
        return tab

    # ---- Danger zone tab ---------------------------------------------------
    def _build_danger_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        warning = QLabel(
            "These actions are irreversible. A backup is strongly "
            "recommended before proceeding."
        )
        warning.setObjectName("statCaption")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        danger_box = QWidget()
        danger_box.setObjectName("statCard")
        danger_layout = QVBoxLayout(danger_box)
        danger_layout.setContentsMargins(18, 14, 18, 14)

        clear_title = QLabel("Clear all business data")
        clear_title.setObjectName("statTitle")
        danger_layout.addWidget(clear_title)

        clear_desc = QLabel(
            "Deletes all products, customers, suppliers, sales, purchases, "
            "repairs, expenses, inventory records, and other transactional "
            "data.\n\nYour user accounts, roles, permissions and settings are "
            "preserved."
        )
        clear_desc.setObjectName("statCaption")
        clear_desc.setWordWrap(True)
        danger_layout.addWidget(clear_desc)

        clear_row = QHBoxLayout()
        self.clear_password_edit = QLineEdit()
        self.clear_password_edit.setPlaceholderText("Enter your password to confirm")
        self.clear_password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.clear_password_edit.setMinimumHeight(42)
        self.clear_btn = QPushButton("Clear database")
        self.clear_btn.setProperty("class", "danger")
        self.clear_btn.setMinimumHeight(42)
        self.clear_btn.setEnabled(False)
        self.clear_password_edit.textChanged.connect(self._on_clear_text_changed)
        self.clear_btn.clicked.connect(self._clear_database)
        clear_row.addWidget(self.clear_password_edit, 1)
        clear_row.addWidget(self.clear_btn)
        danger_layout.addLayout(clear_row)

        self.clear_status = QLabel()
        self.clear_status.setObjectName("cardTitle")
        danger_layout.addWidget(self.clear_status)

        layout.addWidget(danger_box)
        layout.addStretch(1)

        if not self.can_backup:
            self.clear_btn.setEnabled(False)
            self.clear_password_edit.setEnabled(False)

        return tab

    def _on_clear_text_changed(self, text: str) -> None:
        self.clear_btn.setEnabled(len(text.strip()) > 0)

    def _clear_database(self) -> None:
        password = self.clear_password_edit.text().strip()
        if not password:
            return
        try:
            from ...services.auth_service import AuthService
            AuthService(self.session).authenticate(
                self.current_user.username, password
            )
        except Exception:
            show_error(self, "Wrong password", "The password you entered is incorrect.")
            return
        if not confirm(
            self,
            "Clear all business data",
            "This will permanently delete ALL business data "
            "(products, sales, purchases, customers, etc.).\n\n"
            "User accounts and settings will be kept.\n\n"
            "This action cannot be undone.",
            destructive=True,
        ):
            return
        try:
            clear_business_data()
            self.clear_status.setText("Business data cleared successfully.")
            self.clear_password_edit.clear()
            self._notify("Database cleared")
        except Exception as exc:
            show_error(self, "Clear failed", str(exc))

    # ---- Backup actions ---------------------------------------------------
    def _selected_backup(self) -> Path | None:
        row = self.backup_table.currentRow()
        if row < 0:
            return None
        path = self.backup_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if not path:
            return None
        return Path(path)

    def _create_backup(self) -> None:
        try:
            info = self.backup_service.create_backup()
            self.session.commit()
            self._reload_backups()
            self._notify(f"Backup created: {info.name}")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Backup failed", str(exc))

    def _restore_backup(self) -> None:
        backup = self._selected_backup()
        if backup is None:
            show_info(self, "No selection", "Select a backup to restore.")
            return
        if not confirm(
            self,
            "Restore database",
            f"Restore the database from '{backup.name}'?\n\n"
            "All current data will be replaced by the backup snapshot.",
            destructive=True,
        ):
            return
        try:
            self.backup_service.restore_backup(backup)
            self.session.commit()
            self._notify("Database restored")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Restore failed", str(exc))

    def _delete_backup(self) -> None:
        backup = self._selected_backup()
        if backup is None:
            show_info(self, "No selection", "Select a backup to delete.")
            return
        if not confirm(self, "Delete backup", f"Delete '{backup.name}'?", destructive=True):
            return
        try:
            self.backup_service.delete_backup(backup)
            self.session.commit()
            self._reload_backups()
            self._notify("Backup deleted")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Delete failed", str(exc))

    def _reload_backups(self) -> None:
        self.backup_table.setRowCount(0)
        try:
            backups = self.backup_service.list_backups()
        except MobixError as exc:
            show_error(self, "Backup list failed", str(exc))
            return
        for backup in backups:
            row = self.backup_table.rowCount()
            self.backup_table.insertRow(row)
            name_item = _cell(backup.name)
            name_item.setData(Qt.ItemDataRole.UserRole, str(backup.path))
            cells = [
                name_item,
                _cell(self._human_size(backup.size)),
                _cell(backup.created.strftime("%d %b %Y  %I:%M %p")),
            ]
            for col, item in enumerate(cells):
                self.backup_table.setItem(row, col, item)
        self.destination_label.setText(f"Folder: {backups[0].path.parent if backups else '—'}")

    # ---- Auto-backup settings ----------------------------------------------
    def _load_settings(self) -> None:
        from ...services.settings_service import SettingsService

        settings = SettingsService(self.session, self.current_user)
        self.auto_enabled.setChecked(settings.get_bool("backup_auto_enabled", False))
        self.interval_spin.setValue(settings.get_int("backup_auto_interval_hours", 24))
        self.retention_spin.setValue(settings.get_int("backup_retention_count", 10))
        self.dir_edit.setText(settings.get("backup_directory"))

    def _save_settings(self) -> None:
        from ...services.settings_service import SettingsService

        try:
            settings = SettingsService(self.session, self.current_user)
            settings.set_many(
                {
                    "backup_auto_enabled": "1" if self.auto_enabled.isChecked() else "0",
                    "backup_auto_interval_hours": str(self.interval_spin.value()),
                    "backup_retention_count": str(self.retention_spin.value()),
                    "backup_directory": self.dir_edit.text().strip(),
                },
                category="backup",
            )
            self.session.commit()
            self._notify("Backup settings saved")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Settings failed", str(exc))

    def _browse_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Select backup folder", self.dir_edit.text() or str(get_paths().backups_dir)
        )
        if directory:
            self.dir_edit.setText(directory)

    # ---- Import / export actions --------------------------------------------
    def _entity(self, combo: QComboBox) -> str:
        return str(combo.currentText()).lower()

    def _export(self) -> None:
        entity = self._entity(self.export_entity)
        fmt = "xlsx" if self.export_format.currentIndex() == 1 else "csv"
        default = get_paths().exports_dir / f"{entity}.{fmt}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export to file", str(default),
            "Comma-separated values (*.csv);;Excel workbook (*.xlsx)",
        )
        if not path:
            return
        try:
            result = ImportExportService(self.session, self.current_user).export(
                entity, fmt, path
            )
            self.session.commit()
            self.transfer_status.setText(f"Exported to {result}")
            self._notify("Export complete")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Export failed", str(exc))

    def _import(self) -> None:
        entity = self._entity(self.import_entity)
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose file to import", "",
            "Data files (*.csv *.xlsx)",
        )
        if not path:
            return
        try:
            result = ImportExportService(self.session, self.current_user).import_data(
                entity, path
            )
            self.session.commit()
            lines = [
                f"Imported {result.imported} new, updated {result.updated}.",
            ]
            if result.errors:
                lines.append(f"{len(result.errors)} row(s) skipped:")
                lines += [
                    f"  Row {row_number}: {message}"
                    for row_number, message in result.errors[:20]
                ]
            self.transfer_status.setText("\n".join(lines))
            self._notify("Import complete")
        except MobixError as exc:
            self.session.rollback()
            show_error(self, "Import failed", str(exc))

    # ---- Misc ---------------------------------------------------------------
    @staticmethod
    def _human_size(size: int) -> str:
        value = float(size)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024
        return f"{size} B"

    def on_show(self) -> None:
        self._reload_backups()

    def _notify(self, message: str) -> None:
        window = self.window()
        if hasattr(window, "notify"):
            window.notify(message)
