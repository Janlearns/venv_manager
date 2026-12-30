"""Modal dialogs for Safe Deletion confirmation and Environment Inspection."""

from __future__ import annotations

import os
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.controller import ApplicationController
from app.database.models import DeletionValidationResult, VirtualEnvironment
from app.utils.storage_calculator import format_bytes


def open_folder_in_explorer(path: str) -> None:
    """Open a directory in Windows File Explorer safely."""
    if path and os.path.isdir(path):
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError:
            pass


class SafeDeletionDialog(QDialog):
    """Final multi-check confirmation dialog required before deleting any virtual environment."""

    def __init__(
        self,
        controller: ApplicationController,
        env: VirtualEnvironment,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.env = env
        self.validation: DeletionValidationResult = controller.validate_deletion(env.path)
        self.deleted_successfully = False

        self.setWindowTitle("Confirm Safe Virtual Environment Deletion")
        self.setMinimumWidth(560)
        self.setModal(True)

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        header = QLabel("Delete Virtual Environment")
        header.setObjectName("PageTitle")
        layout.addWidget(header)

        subtitle = QLabel(
            "Review every safety check below before confirming. "
            "Only the selected virtual environment directory will be removed."
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        # Details card
        details_card = QFrame()
        details_card.setObjectName("Card")
        form = QFormLayout(details_card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(8)

        name_lbl = QLabel(self.env.name)
        path_lbl = QLabel(self.validation.normalized_path or self.env.path)
        path_lbl.setObjectName("MonoPath")
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_lbl.setWordWrap(True)

        proj_text = self.env.project_directory or "Not detected (standalone environment)"
        proj_lbl = QLabel(f"{proj_text} (will NOT be deleted)")
        proj_lbl.setWordWrap(True)

        size_bytes = self.validation.estimated_bytes or self.env.disk_usage_bytes
        size_lbl = QLabel(f"{format_bytes(size_bytes)} ({size_bytes:,} bytes)")
        size_lbl.setStyleSheet("font-weight: 700;")

        form.addRow("Environment Folder:", name_lbl)
        form.addRow("Full Path:", path_lbl)
        form.addRow("Parent Project:", proj_lbl)
        form.addRow("Python Version:", QLabel(self.env.python_version))
        form.addRow("Estimated Space Freed:", size_lbl)
        layout.addWidget(details_card)

        # Safety validation report card
        if self.validation.is_valid:
            status_card = QFrame()
            status_card.setObjectName("AlertCard")
            s_lay = QVBoxLayout(status_card)
            s_lay.setContentsMargins(14, 12, 14, 12)
            checks_lbl = QLabel(
                "Pre-deletion safety checks passed:\n"
                "- Valid directory containing pyvenv.cfg\n"
                "- Not a root drive, system folder, or symbolic link\n"
                "- No running Python, Jupyter, or background processes detected\n"
                "- Recursive deletion will not follow symlinks or junctions"
            )
            checks_lbl.setWordWrap(True)
            s_lay.addWidget(checks_lbl)
            layout.addWidget(status_card)
        else:
            block_card = QFrame()
            block_card.setObjectName("DangerCard")
            b_lay = QVBoxLayout(block_card)
            b_lay.setContentsMargins(14, 12, 14, 12)
            reasons_text = "\n".join(f"- {r}" for r in self.validation.reasons)
            block_lbl = QLabel(f"Deletion blocked by safety checks:\n{reasons_text}")
            block_lbl.setWordWrap(True)
            b_lay.addWidget(block_lbl)
            layout.addWidget(block_card)

        # Explicit user acknowledgment checkbox
        self.confirm_checkbox = QCheckBox(
            "I confirm permanent deletion of this virtual environment folder only."
        )
        self.confirm_checkbox.setEnabled(self.validation.is_valid)
        self.confirm_checkbox.toggled.connect(self._update_delete_button_state)
        layout.addWidget(self.confirm_checkbox)

        # Action buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.recheck_btn = QPushButton("Re-verify Safety")
        self.recheck_btn.clicked.connect(self._recheck_safety)
        btn_row.addWidget(self.recheck_btn)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.delete_btn = QPushButton("Delete Virtual Environment")
        self.delete_btn.setObjectName("DangerButton")
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self._execute_delete)
        btn_row.addWidget(self.delete_btn)

        layout.addLayout(btn_row)

    def _update_delete_button_state(self) -> None:
        self.delete_btn.setEnabled(
            self.validation.is_valid and self.confirm_checkbox.isChecked()
        )

    def _recheck_safety(self) -> None:
        self.validation = self.controller.validate_deletion(self.env.path)
        self.confirm_checkbox.setEnabled(self.validation.is_valid)
        if not self.validation.is_valid:
            self.confirm_checkbox.setChecked(False)
            QMessageBox.warning(
                self,
                "Deletion Blocked",
                "\n".join(self.validation.reasons),
            )
        else:
            QMessageBox.information(
                self,
                "Safety Check Passed",
                "All pre-deletion safety checks passed and no active processes were detected.",
            )
        self._update_delete_button_state()

    def _execute_delete(self) -> None:
        if not (self.validation.is_valid and self.confirm_checkbox.isChecked()):
            return
        self.delete_btn.setEnabled(False)
        self.delete_btn.setText("Deleting...")
        result = self.controller.execute_safe_deletion(
            env_path=self.env.path,
            confirmed=True,
            env_id=self.env.id,
        )
        if result.success:
            self.deleted_successfully = True
            QMessageBox.information(self, "Environment Deleted", result.message)
            self.accept()
        else:
            self.delete_btn.setText("Delete Virtual Environment")
            self._update_delete_button_state()
            QMessageBox.critical(self, "Deletion Failed", result.message)


class EnvironmentDetailDialog(QDialog):
    """Inspection dialog showing full metadata, live processes, and quick actions."""

    def __init__(
        self,
        controller: ApplicationController,
        env: VirtualEnvironment,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.env = env

        self.setWindowTitle(f"Environment Details: {env.name}")
        self.setMinimumSize(640, 460)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        title = QLabel(self.env.name)
        title.setObjectName("PageTitle")
        layout.addWidget(title)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(16, 14, 16, 14)
        form.setSpacing(8)

        path_lbl = QLabel(self.env.path)
        path_lbl.setObjectName("MonoPath")
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_lbl.setWordWrap(True)

        form.addRow("Environment ID:", QLabel(self.env.id))
        form.addRow("Full Path:", path_lbl)
        form.addRow("Project Directory:", QLabel(self.env.project_directory or "Unknown"))
        form.addRow("Python Version:", QLabel(self.env.python_version))
        form.addRow("Status:", QLabel(self.env.status.value))
        form.addRow("Protected (Keep):", QLabel("Yes" if self.env.keep_protected else "No"))
        form.addRow("Storage Usage:", QLabel(format_bytes(self.env.disk_usage_bytes)))
        form.addRow("Created At:", QLabel(self.env.creation_date or "Unavailable"))
        form.addRow("Last Activity:", QLabel(self.env.last_detected_activity or "None recorded"))
        form.addRow("Last Active Time:", QLabel(self.env.last_active_timestamp or "Never observed"))
        layout.addWidget(card)

        proc_heading = QLabel("Live Processes Using This Environment")
        proc_heading.setObjectName("SectionHeading")
        layout.addWidget(proc_heading)

        live_procs = self.controller.process_monitor.check_environment_active_processes(self.env.path)
        table = QTableWidget(len(live_procs), 4)
        table.setHorizontalHeaderLabels(["PID", "Process", "Type", "Command Line"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)

        for row_idx, proc in enumerate(live_procs):
            table.setItem(row_idx, 0, QTableWidgetItem(str(proc.pid)))
            table.setItem(row_idx, 1, QTableWidgetItem(proc.name))
            table.setItem(row_idx, 2, QTableWidgetItem(proc.activity_type))
            table.setItem(row_idx, 3, QTableWidgetItem(proc.cmdline))

        if not live_procs:
            table.setRowCount(1)
            empty_item = QTableWidgetItem("No active processes currently detected for this environment.")
            table.setItem(0, 0, empty_item)
            table.setSpan(0, 0, 1, 4)

        layout.addWidget(table)

        btn_row = QHBoxLayout()
        open_btn = QPushButton("Open Folder")
        open_btn.clicked.connect(lambda: open_folder_in_explorer(self.env.path))
        btn_row.addWidget(open_btn)

        keep_label = "Remove Keep Protection" if self.env.keep_protected else "Keep Environment"
        keep_btn = QPushButton(keep_label)
        keep_btn.clicked.connect(self._toggle_keep)
        btn_row.addWidget(keep_btn)

        delete_btn = QPushButton("Safe Delete...")
        delete_btn.setObjectName("DangerButton")
        delete_btn.clicked.connect(self._open_delete)
        btn_row.addWidget(delete_btn)

        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _toggle_keep(self) -> None:
        self.controller.keep_environment(self.env.id, keep=not self.env.keep_protected)
        self.accept()

    def _open_delete(self) -> None:
        dlg = SafeDeletionDialog(self.controller, self.env, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.deleted_successfully:
            self.accept()
