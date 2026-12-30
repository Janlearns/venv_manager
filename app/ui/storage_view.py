"""Storage Analyzer view displaying disk consumption, recoverable space, and largest environments."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.controller import ApplicationController
from app.database.models import VirtualEnvironment
from app.ui.dialogs import EnvironmentDetailDialog, SafeDeletionDialog
from app.utils.storage_calculator import format_bytes


class MetricCard(QFrame):
    """Reusable KPI summary card."""

    def __init__(self, label: str, value: str = "0", subtext: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(4)

        self.label_widget = QLabel(label)
        self.label_widget.setObjectName("MetricLabel")
        self.value_widget = QLabel(value)
        self.value_widget.setObjectName("MetricValue")
        self.sub_widget = QLabel(subtext)
        self.sub_widget.setObjectName("PageSubtitle")
        self.sub_widget.setVisible(bool(subtext))

        lay.addWidget(self.label_widget)
        lay.addWidget(self.value_widget)
        lay.addWidget(self.sub_widget)

    def set_value(self, value: str, subtext: str = "") -> None:
        self.value_widget.setText(value)
        self.sub_widget.setText(subtext)
        self.sub_widget.setVisible(bool(subtext))


class StorageAnalyzerView(QWidget):
    """Visualizes total consumed storage, recoverable space, per-drive usage, and largest venvs."""

    scan_requested = Signal()

    def __init__(self, controller: ApplicationController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._largest: list[VirtualEnvironment] = []
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName("ScrollContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(18)

        # Header
        head_row = QHBoxLayout()
        head_col = QVBoxLayout()
        title = QLabel("Storage Analyzer")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Disk consumption across all detected Python virtual environments and recoverable space.")
        subtitle.setObjectName("PageSubtitle")
        head_col.addWidget(title)
        head_col.addWidget(subtitle)
        head_row.addLayout(head_col)
        head_row.addStretch()

        scan_btn = QPushButton("Re-scan Storage")
        scan_btn.setObjectName("PrimaryButton")
        scan_btn.clicked.connect(self.scan_requested.emit)
        head_row.addWidget(scan_btn)
        layout.addLayout(head_row)

        # KPI Cards Grid
        grid = QGridLayout()
        grid.setSpacing(12)
        self.card_total_envs = MetricCard("Total Environments", "0")
        self.card_active = MetricCard("Active Environments", "0")
        self.card_inactive = MetricCard("Inactive Environments", "0")
        self.card_total_storage = MetricCard("Total Storage Consumed", "0 B")
        self.card_recoverable = MetricCard("Potentially Recoverable", "0 B", "From inactive environments")

        grid.addWidget(self.card_total_envs, 0, 0)
        grid.addWidget(self.card_active, 0, 1)
        grid.addWidget(self.card_inactive, 0, 2)
        grid.addWidget(self.card_total_storage, 1, 0, 1, 2)
        grid.addWidget(self.card_recoverable, 1, 2)
        layout.addLayout(grid)

        # Per-drive breakdown card
        drive_card = QFrame()
        drive_card.setObjectName("Card")
        drive_outer = QVBoxLayout(drive_card)
        drive_outer.setContentsMargins(16, 14, 16, 14)
        drive_outer.setSpacing(10)
        drive_heading = QLabel("Storage by Drive")
        drive_heading.setObjectName("SectionHeading")
        drive_outer.addWidget(drive_heading)

        self.drive_rows_layout = QVBoxLayout()
        self.drive_rows_layout.setSpacing(8)
        drive_outer.addLayout(self.drive_rows_layout)
        layout.addWidget(drive_card)

        # Largest environments ranked table
        largest_heading = QLabel("Largest Virtual Environments")
        largest_heading.setObjectName("SectionHeading")
        layout.addWidget(largest_heading)

        self.largest_table = QTableWidget(0, 6)
        self.largest_table.setHorizontalHeaderLabels(
            ["Folder Name", "Full Path", "Status", "Size", "Share of Total", "Actions"]
        )
        self.largest_table.setAlternatingRowColors(True)
        self.largest_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.largest_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.largest_table.verticalHeader().setVisible(False)
        self.largest_table.verticalHeader().setDefaultSectionSize(42)
        self.largest_table.setMinimumHeight(280)

        h = self.largest_table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.largest_table.setColumnWidth(4, 150)
        self.largest_table.setColumnWidth(5, 160)
        layout.addWidget(self.largest_table)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def refresh_data(self) -> None:
        summary = self.controller.get_summary(top_n=15)
        self.card_total_envs.set_value(
            str(summary.total_environments),
            f"{summary.unknown_environments} unknown, {summary.kept_environments} kept",
        )
        self.card_active.set_value(str(summary.active_environments))
        self.card_inactive.set_value(str(summary.inactive_environments))
        self.card_total_storage.set_value(format_bytes(summary.total_storage_bytes))
        self.card_recoverable.set_value(
            format_bytes(summary.recoverable_storage_bytes),
            f"Across {summary.inactive_environments} inactive environment(s)",
        )

        # Rebuild drive breakdown rows
        while self.drive_rows_layout.count():
            item = self.drive_rows_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        drive_data = self.controller.analyzer.storage_by_drive()
        if not drive_data:
            empty_lbl = QLabel("No virtual environments indexed yet. Run a scan to analyze drive storage.")
            empty_lbl.setObjectName("PageSubtitle")
            self.drive_rows_layout.addWidget(empty_lbl)
        else:
            total = max(1, summary.total_storage_bytes)
            for drive_label, count, byte_size in drive_data:
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(12)

                lbl = QLabel(f"{drive_label}  ({count} env)")
                lbl.setFixedWidth(130)
                bar = QProgressBar()
                pct = int(round((byte_size / total) * 100))
                bar.setRange(0, 100)
                bar.setValue(pct)
                bar.setFormat(f"{pct}%")
                size_lbl = QLabel(format_bytes(byte_size))
                size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                size_lbl.setFixedWidth(95)

                row_l.addWidget(lbl)
                row_l.addWidget(bar, stretch=1)
                row_l.addWidget(size_lbl)
                self.drive_rows_layout.addWidget(row_w)

        # Populate largest environments table
        self._largest = summary.largest_environments
        self.largest_table.clearContents()
        self.largest_table.setRowCount(len(self._largest))
        total_bytes = max(1, summary.total_storage_bytes)

        for idx, env in enumerate(self._largest):
            self.largest_table.setItem(idx, 0, QTableWidgetItem(env.name))
            path_item = QTableWidgetItem(env.path)
            path_item.setToolTip(env.path)
            self.largest_table.setItem(idx, 1, path_item)
            self.largest_table.setItem(idx, 2, QTableWidgetItem(env.status.value))

            size_item = QTableWidgetItem(format_bytes(env.disk_usage_bytes))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.largest_table.setItem(idx, 3, size_item)

            share_pct = int(round((env.disk_usage_bytes / total_bytes) * 100))
            bar_wrap = QWidget()
            bar_wrap.setObjectName("CellWrapper")
            bar_lay = QHBoxLayout(bar_wrap)
            bar_lay.setContentsMargins(6, 8, 6, 8)
            pbar = QProgressBar()
            pbar.setRange(0, 100)
            pbar.setValue(share_pct)
            pbar.setFormat(f"{share_pct}%")
            bar_lay.addWidget(pbar)
            self.largest_table.setCellWidget(idx, 4, bar_wrap)

            act_wrap = QWidget()
            act_wrap.setObjectName("CellWrapper")
            act_lay = QHBoxLayout(act_wrap)
            act_lay.setContentsMargins(4, 3, 4, 3)
            act_lay.setSpacing(6)

            inspect_btn = QPushButton("Inspect")
            inspect_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
            inspect_btn.clicked.connect(lambda _=False, e=env: self._open_detail(e))

            del_btn = QPushButton("Delete")
            del_btn.setObjectName("DangerButton")
            del_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
            del_btn.clicked.connect(lambda _=False, e=env: self._open_delete(e))

            act_lay.addWidget(inspect_btn)
            act_lay.addWidget(del_btn)
            self.largest_table.setCellWidget(idx, 5, act_wrap)

    def _open_detail(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        EnvironmentDetailDialog(self.controller, fresh, parent=self).exec()

    def _open_delete(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        SafeDeletionDialog(self.controller, fresh, parent=self).exec()
