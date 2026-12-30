"""Activity History audit log view with search and event type filtering."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.controller import ApplicationController
from app.ui.environment_view import format_timestamp_short

EVENT_FILTERS = [
    ("All Events", "ALL"),
    ("Discovered (SCAN_FOUND)", "SCAN_FOUND"),
    ("Became Active", "BECAME_ACTIVE"),
    ("Became Inactive", "BECAME_INACTIVE"),
    ("Notification Sent", "NOTIFICATION_SENT"),
    ("Kept by User", "USER_KEEP"),
    ("Safely Deleted", "DELETED"),
    ("Deletion Blocked", "DELETE_BLOCKED"),
    ("Database Backups", "BACKUP_CREATED"),
    ("Settings Updated", "SETTINGS_UPDATED"),
]


class ActivityHistoryView(QWidget):
    """Displays timestamped audit trail of detections, alerts, and safe deletions."""

    def __init__(self, controller: ApplicationController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        head_row = QHBoxLayout()
        head_col = QVBoxLayout()
        title = QLabel("Activity History")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Complete audit log of environment detections, status transitions, notifications, and deletions.")
        subtitle.setObjectName("PageSubtitle")
        head_col.addWidget(title)
        head_col.addWidget(subtitle)
        head_row.addLayout(head_col)
        head_row.addStretch()

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_data)
        head_row.addWidget(refresh_btn)
        layout.addLayout(head_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search activity by path, event type, or details...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.refresh_data)
        filter_row.addWidget(self.search_input, stretch=3)

        self.event_combo = QComboBox()
        for label, code in EVENT_FILTERS:
            self.event_combo.addItem(label, code)
        self.event_combo.currentIndexChanged.connect(self.refresh_data)
        filter_row.addWidget(self.event_combo, stretch=1)
        layout.addLayout(filter_row)

        self.stack = QStackedWidget()

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Timestamp (UTC)", "Event", "Target Path", "Details"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)

        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 290)
        self.stack.addWidget(self.table)

        empty_card = QFrame()
        empty_card.setObjectName("Card")
        e_lay = QVBoxLayout(empty_card)
        e_lbl = QLabel("No activity records match the current filter.")
        e_lbl.setObjectName("PageSubtitle")
        e_lay.addWidget(e_lbl)
        self.stack.addWidget(empty_card)

        layout.addWidget(self.stack, stretch=1)

    def refresh_data(self) -> None:
        event_code = self.event_combo.currentData()
        search = self.search_input.text().strip() or None
        entries = self.controller.registry.list_activity(limit=300, event_type=event_code, search=search)

        if not entries:
            self.stack.setCurrentIndex(1)
            return

        self.stack.setCurrentIndex(0)
        self.table.setRowCount(len(entries))
        for idx, entry in enumerate(entries):
            self.table.setItem(idx, 0, QTableWidgetItem(format_timestamp_short(entry.timestamp)))
            self.table.setItem(idx, 1, QTableWidgetItem(entry.event_type))
            path_item = QTableWidgetItem(entry.environment_path)
            path_item.setToolTip(entry.environment_path)
            self.table.setItem(idx, 2, path_item)
            det_item = QTableWidgetItem(entry.details)
            det_item.setToolTip(entry.details)
            self.table.setItem(idx, 3, det_item)
