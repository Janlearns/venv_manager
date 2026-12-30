"""Settings view for Windows Startup, grace period, monitoring intervals, exclusions, theme, and backups."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.controller import ApplicationController


class SettingsView(QWidget):
    """Configures runtime behavior, startup registration, exclusions, theme, and registry backups."""

    def __init__(self, controller: ApplicationController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._build_ui()
        self.controller.startup_status_changed.connect(self._sync_startup_checkbox)
        self.load_from_registry()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName("ScrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Configure Windows startup, inactive grace period, monitoring cadence, exclusions, and database backups.")
        subtitle.setObjectName("PageSubtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # Card 1: Startup & Notifications
        startup_card = QFrame()
        startup_card.setObjectName("Card")
        s_lay = QVBoxLayout(startup_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(10)

        s_heading = QLabel("Windows Startup & Notifications")
        s_heading.setObjectName("SectionHeading")
        s_lay.addWidget(s_heading)

        self.startup_checkbox = QCheckBox("Start Venv Manager automatically when Windows starts (runs silently in System Tray)")
        self.startup_checkbox.toggled.connect(self._on_startup_toggled)
        s_lay.addWidget(self.startup_checkbox)

        notif_row = QHBoxLayout()
        self.notif_checkbox = QCheckBox("Show Windows Toast notifications when a virtual environment becomes inactive")
        notif_row.addWidget(self.notif_checkbox)
        notif_row.addStretch()
        self.test_notif_btn = QPushButton("Send Test Notification")
        self.test_notif_btn.clicked.connect(self.controller.send_test_notification)
        notif_row.addWidget(self.test_notif_btn)
        s_lay.addLayout(notif_row)
        layout.addWidget(startup_card)

        # Card 2: Monitoring & Grace Period
        monitor_card = QFrame()
        monitor_card.setObjectName("Card")
        m_lay = QVBoxLayout(monitor_card)
        m_lay.setContentsMargins(16, 14, 16, 14)
        m_lay.setSpacing(10)

        m_heading = QLabel("Monitoring & Inactive Detection")
        m_heading.setObjectName("SectionHeading")
        m_lay.addWidget(m_heading)

        form = QFormLayout()
        form.setSpacing(10)

        self.grace_spin = QSpinBox()
        self.grace_spin.setRange(5, 86400)
        self.grace_spin.setSuffix(" seconds")
        self.grace_spin.setToolTip(
            "Wait duration after the last Python process exits before re-checking and alerting."
        )
        form.addRow("Inactive Grace Period:", self.grace_spin)

        self.monitor_spin = QSpinBox()
        self.monitor_spin.setRange(2, 3600)
        self.monitor_spin.setSuffix(" seconds")
        form.addRow("Process Check Interval:", self.monitor_spin)

        self.scan_spin = QSpinBox()
        self.scan_spin.setRange(5, 1440)
        self.scan_spin.setSuffix(" minutes")
        form.addRow("Incremental Auto-Scan Interval:", self.scan_spin)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark Mode (Default)", "dark")
        self.theme_combo.addItem("Light Mode", "light")
        form.addRow("Interface Theme:", self.theme_combo)

        m_lay.addLayout(form)
        layout.addWidget(monitor_card)

        # Card 3: Excluded Directories
        excl_card = QFrame()
        excl_card.setObjectName("Card")
        e_lay = QVBoxLayout(excl_card)
        e_lay.setContentsMargins(16, 14, 16, 14)
        e_lay.setSpacing(10)

        e_heading = QLabel("Additional Excluded Folders")
        e_heading.setObjectName("SectionHeading")
        e_desc = QLabel(
            "Windows system folders, Recycle Bin, System Volume Information, and WindowsApps are always excluded automatically."
        )
        e_desc.setObjectName("PageSubtitle")
        e_desc.setWordWrap(True)
        e_lay.addWidget(e_heading)
        e_lay.addWidget(e_desc)

        self.excluded_list = QListWidget()
        self.excluded_list.setMaximumHeight(120)
        e_lay.addWidget(self.excluded_list)

        excl_btns = QHBoxLayout()
        add_excl_btn = QPushButton("Add Folder...")
        add_excl_btn.clicked.connect(self._add_excluded_folder)
        remove_excl_btn = QPushButton("Remove Selected")
        remove_excl_btn.clicked.connect(self._remove_excluded_folder)
        excl_btns.addWidget(add_excl_btn)
        excl_btns.addWidget(remove_excl_btn)
        excl_btns.addStretch()
        e_lay.addLayout(excl_btns)
        layout.addWidget(excl_card)

        # Card 4: SQLite Registry & Backup
        db_card = QFrame()
        db_card.setObjectName("Card")
        d_lay = QVBoxLayout(db_card)
        d_lay.setContentsMargins(16, 14, 16, 14)
        d_lay.setSpacing(10)

        d_heading = QLabel("SQLite Registry Database")
        d_heading.setObjectName("SectionHeading")
        d_lay.addWidget(d_heading)

        self.db_path_label = QLabel(str(self.controller.registry.db_manager.db_path))
        self.db_path_label.setObjectName("MonoPath")
        self.db_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.db_path_label.setWordWrap(True)
        d_lay.addWidget(self.db_path_label)

        db_btns = QHBoxLayout()
        quick_backup_btn = QPushButton("Backup Database to AppData")
        quick_backup_btn.clicked.connect(self._quick_backup)
        export_backup_btn = QPushButton("Save Backup As...")
        export_backup_btn.clicked.connect(self._export_backup)
        db_btns.addWidget(quick_backup_btn)
        db_btns.addWidget(export_backup_btn)
        db_btns.addStretch()
        d_lay.addLayout(db_btns)
        layout.addWidget(db_card)

        # Save bar
        save_row = QHBoxLayout()
        self.save_feedback = QLabel("")
        self.save_feedback.setObjectName("PageSubtitle")
        save_row.addWidget(self.save_feedback)
        save_row.addStretch()

        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.clicked.connect(self._save_settings)
        save_row.addWidget(self.save_btn)
        layout.addLayout(save_row)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def load_from_registry(self) -> None:
        self._sync_startup_checkbox(self.controller.is_start_with_windows_enabled())
        self.grace_spin.setValue(self.controller.registry.get_grace_period_seconds())
        self.monitor_spin.setValue(self.controller.registry.get_monitor_interval_seconds())
        self.scan_spin.setValue(self.controller.registry.get_scan_interval_minutes())
        self.notif_checkbox.setChecked(self.controller.registry.get_notifications_enabled())

        theme = self.controller.registry.get_setting("theme", "dark")
        idx = self.theme_combo.findData(theme)
        self.theme_combo.setCurrentIndex(idx if idx >= 0 else 0)

        self.excluded_list.clear()
        for path in self.controller.registry.get_excluded_paths():
            self.excluded_list.addItem(path)

    def _sync_startup_checkbox(self, enabled: bool) -> None:
        self.startup_checkbox.blockSignals(True)
        self.startup_checkbox.setChecked(enabled)
        self.startup_checkbox.blockSignals(False)

    def _on_startup_toggled(self, checked: bool) -> None:
        self.controller.set_start_with_windows(checked)

    def _add_excluded_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Exclude from Scanning")
        if folder:
            existing = [
                self.excluded_list.item(i).text().lower()
                for i in range(self.excluded_list.count())
            ]
            if folder.lower() not in existing:
                self.excluded_list.addItem(folder)

    def _remove_excluded_folder(self) -> None:
        for item in self.excluded_list.selectedItems():
            row = self.excluded_list.row(item)
            self.excluded_list.takeItem(row)

    def _quick_backup(self) -> None:
        try:
            dest = self.controller.backup_database()
            QMessageBox.information(
                self,
                "Backup Created",
                f"Registry database backed up successfully to:\n{dest}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Backup Failed", str(exc))

    def _export_backup(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save SQLite Registry Backup",
            "venv_registry_backup.db",
            "SQLite Database (*.db)",
        )
        if not file_path:
            return
        try:
            dest = self.controller.backup_database(Path(file_path))
            QMessageBox.information(
                self,
                "Backup Saved",
                f"Registry database saved to:\n{dest}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Backup Failed", str(exc))

    def _save_settings(self) -> None:
        excluded = [
            self.excluded_list.item(i).text() for i in range(self.excluded_list.count())
        ]
        self.controller.save_settings(
            grace_period_seconds=self.grace_spin.value(),
            monitor_interval_seconds=self.monitor_spin.value(),
            scan_interval_minutes=self.scan_spin.value(),
            notifications_enabled=self.notif_checkbox.isChecked(),
            excluded_paths=excluded,
            theme=str(self.theme_combo.currentData() or "dark"),
        )
        self.save_feedback.setText("Settings saved and applied.")
