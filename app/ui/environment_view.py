"""Searchable, filterable virtual environment table view with empty, loading, and error states."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.controller import ApplicationController
from app.database.models import EnvironmentStatus, VirtualEnvironment
from app.ui.dialogs import EnvironmentDetailDialog, SafeDeletionDialog, open_folder_in_explorer
from app.ui.theme import get_palette
from app.utils.storage_calculator import format_bytes


def format_timestamp_short(iso_ts: Optional[str]) -> str:
    if not iso_ts:
        return "Never"
    return iso_ts.replace("T", " ")[:19]


class EnvironmentListView(QWidget):
    """Displays environments with search, status filtering, sorting, and per-row actions."""

    scan_requested = Signal()

    def __init__(
        self,
        controller: ApplicationController,
        title: str,
        subtitle: str,
        fixed_status: Optional[EnvironmentStatus] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.fixed_status = fixed_status
        self._environments: list[VirtualEnvironment] = []
        self._current_theme = self.controller.registry.get_setting("theme", "dark")

        self._build_ui(title, subtitle)
        self.controller.theme_changed.connect(self._on_theme_changed)

    def _build_ui(self, title: str, subtitle: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header row
        header_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("PageSubtitle")
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.subtitle_label)
        header_row.addLayout(title_box)
        header_row.addStretch()

        self.refresh_btn = QPushButton("Check Processes")
        self.refresh_btn.clicked.connect(self.controller.trigger_process_check)
        header_row.addWidget(self.refresh_btn)

        self.scan_btn = QPushButton("Scan All Drives")
        self.scan_btn.setObjectName("PrimaryButton")
        self.scan_btn.clicked.connect(self.scan_requested.emit)
        header_row.addWidget(self.scan_btn)
        root.addLayout(header_row)

        # Filter toolbar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by folder name, full path, project, or Python version...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self.refresh_data)
        filter_row.addWidget(self.search_input, stretch=3)

        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", None)
        self.status_filter.addItem("Active", EnvironmentStatus.ACTIVE)
        self.status_filter.addItem("Inactive", EnvironmentStatus.INACTIVE)
        self.status_filter.addItem("Unknown", EnvironmentStatus.UNKNOWN)
        self.status_filter.addItem("Kept (Protected)", EnvironmentStatus.KEEP)
        self.status_filter.currentIndexChanged.connect(self.refresh_data)
        if self.fixed_status is not None:
            self.status_filter.setVisible(False)
        filter_row.addWidget(self.status_filter, stretch=1)

        self.sort_combo = QComboBox()
        self.sort_combo.addItem("Sort: Largest Size", "size_desc")
        self.sort_combo.addItem("Sort: Smallest Size", "size_asc")
        self.sort_combo.addItem("Sort: Name (A-Z)", "name_asc")
        self.sort_combo.addItem("Sort: Recently Active", "active_desc")
        self.sort_combo.currentIndexChanged.connect(self.refresh_data)
        filter_row.addWidget(self.sort_combo, stretch=1)

        self.count_label = QLabel("0 environments")
        self.count_label.setObjectName("PageSubtitle")
        filter_row.addWidget(self.count_label)
        root.addLayout(filter_row)

        # Content stack: Table / Empty State / Error State
        self.stack = QStackedWidget()

        # Page 0: Table
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            [
                "Folder Name",
                "Full Path",
                "Python Version",
                "Storage Usage",
                "Last Activity",
                "Status",
                "Actions",
            ]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_context_menu)
        self.table.cellDoubleClicked.connect(self._on_row_double_clicked)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 130)
        self.table.setColumnWidth(4, 180)
        self.table.setColumnWidth(5, 110)
        self.table.setColumnWidth(6, 225)
        self.stack.addWidget(self.table)

        # Page 1: Empty state
        empty_card = QFrame()
        empty_card.setObjectName("Card")
        empty_lay = QVBoxLayout(empty_card)
        empty_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.setSpacing(10)
        self.empty_title = QLabel("No matching virtual environments")
        self.empty_title.setObjectName("SectionHeading")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_desc = QLabel(
            "Run a drive scan to detect Python virtual environments or clear your search filter."
        )
        self.empty_desc.setObjectName("PageSubtitle")
        self.empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_desc.setWordWrap(True)
        empty_btn = QPushButton("Scan All Drives Now")
        empty_btn.setObjectName("PrimaryButton")
        empty_btn.clicked.connect(self.scan_requested.emit)
        empty_lay.addWidget(self.empty_title)
        empty_lay.addWidget(self.empty_desc)
        empty_lay.addWidget(empty_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(empty_card)

        # Page 2: Error state
        error_card = QFrame()
        error_card.setObjectName("DangerCard")
        err_lay = QVBoxLayout(error_card)
        err_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label = QLabel("Unable to load environment registry.")
        self.error_label.setWordWrap(True)
        retry_btn = QPushButton("Retry")
        retry_btn.clicked.connect(self.refresh_data)
        err_lay.addWidget(self.error_label)
        err_lay.addWidget(retry_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(error_card)

        root.addWidget(self.stack, stretch=1)

    def _on_theme_changed(self, theme: str) -> None:
        self._current_theme = theme
        self.refresh_data()

    def focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def highlight_environment(self, env_id: str) -> None:
        """Select and scroll to a specific environment row if present."""
        self.search_input.clear()
        if self.fixed_status is None:
            self.status_filter.setCurrentIndex(0)
        self.refresh_data()
        for row_idx, env in enumerate(self._environments):
            if env.id == env_id:
                self.table.selectRow(row_idx)
                self.table.scrollToItem(self.table.item(row_idx, 0))
                break

    def refresh_data(self) -> None:
        try:
            active_status = (
                self.fixed_status
                if self.fixed_status is not None
                else self.status_filter.currentData()
            )
            search_text = self.search_input.text().strip() or None
            envs = self.controller.list_environments(status=active_status, search=search_text)

            sort_mode = self.sort_combo.currentData()
            if sort_mode == "size_asc":
                envs.sort(key=lambda e: e.disk_usage_bytes)
            elif sort_mode == "name_asc":
                envs.sort(key=lambda e: e.name.lower())
            elif sort_mode == "active_desc":
                envs.sort(key=lambda e: e.last_active_timestamp or "", reverse=True)
            else:
                envs.sort(key=lambda e: e.disk_usage_bytes, reverse=True)

            self._environments = envs
            total_size = sum(e.disk_usage_bytes for e in envs)
            self.count_label.setText(f"{len(envs)} environment(s) | {format_bytes(total_size)}")

            if not envs:
                self.stack.setCurrentIndex(1)
                return

            self.stack.setCurrentIndex(0)
            self._populate_table(envs)
        except Exception as exc:
            self.error_label.setText(f"Failed loading environments: {exc}")
            self.stack.setCurrentIndex(2)

    def _populate_table(self, envs: list[VirtualEnvironment]) -> None:
        p = get_palette(self._current_theme)
        self.table.clearContents()
        self.table.setRowCount(len(envs))

        for row_idx, env in enumerate(envs):
            name_item = QTableWidgetItem(env.name)
            name_item.setData(Qt.ItemDataRole.UserRole, env.id)
            self.table.setItem(row_idx, 0, name_item)

            path_item = QTableWidgetItem(env.path)
            path_item.setToolTip(env.path)
            self.table.setItem(row_idx, 1, path_item)

            py_item = QTableWidgetItem(env.python_version)
            self.table.setItem(row_idx, 2, py_item)

            size_item = QTableWidgetItem(format_bytes(env.disk_usage_bytes))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row_idx, 3, size_item)

            activity_text = env.last_detected_activity or format_timestamp_short(env.last_active_timestamp)
            act_item = QTableWidgetItem(activity_text)
            act_item.setToolTip(
                f"Activity: {env.last_detected_activity or 'None'}\n"
                f"Last Active: {format_timestamp_short(env.last_active_timestamp)}"
            )
            self.table.setItem(row_idx, 4, act_item)

            status_badge = self._build_status_badge(env.status, p)
            self.table.setCellWidget(row_idx, 5, status_badge)

            actions_widget = self._build_row_actions(env)
            self.table.setCellWidget(row_idx, 6, actions_widget)

    @staticmethod
    def _build_status_badge(status: EnvironmentStatus, p: dict[str, str]) -> QWidget:
        wrapper = QWidget()
        wrapper.setObjectName("CellWrapper")
        lay = QHBoxLayout(wrapper)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        color_map = {
            EnvironmentStatus.ACTIVE: (p["success"], p["success_soft"], "ACTIVE"),
            EnvironmentStatus.INACTIVE: (p["warning"], p["warning_soft"], "INACTIVE"),
            EnvironmentStatus.KEEP: (p["info"], p["info_soft"], "KEEP"),
            EnvironmentStatus.UNKNOWN: (p["unknown"], p["unknown_soft"], "UNKNOWN"),
            EnvironmentStatus.DELETED: (p["danger"], p["danger_soft"], "DELETED"),
        }
        fg, bg, text = color_map.get(status, (p["unknown"], p["unknown_soft"], status.value))

        lbl = QLabel(text)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(
            f"background-color: {bg}; color: {fg}; border: 1px solid {fg}; "
            "border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
        )
        lay.addWidget(lbl)
        return wrapper

    def _build_row_actions(self, env: VirtualEnvironment) -> QWidget:
        wrapper = QWidget()
        wrapper.setObjectName("CellWrapper")
        lay = QHBoxLayout(wrapper)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(6)

        inspect_btn = QPushButton("Inspect")
        inspect_btn.setToolTip("View environment metadata and live processes")
        inspect_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
        inspect_btn.clicked.connect(lambda _=False, e=env: self._open_detail_dialog(e))

        keep_btn = QPushButton("Unkeep" if env.keep_protected else "Keep")
        keep_btn.setToolTip("Protect or unprotect from inactive alerts")
        keep_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
        keep_btn.clicked.connect(
            lambda _=False, eid=env.id, k=not env.keep_protected: self.controller.keep_environment(eid, keep=k)
        )

        del_btn = QPushButton("Delete")
        del_btn.setObjectName("DangerButton")
        del_btn.setToolTip("Open safe deletion confirmation dialog")
        del_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
        del_btn.clicked.connect(lambda _=False, e=env: self._open_delete_dialog(e))

        lay.addWidget(inspect_btn)
        lay.addWidget(keep_btn)
        lay.addWidget(del_btn)
        return wrapper

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._environments):
            self._open_detail_dialog(self._environments[row])

    def _open_context_menu(self, pos) -> None:
        row = self.table.rowAt(pos.y())
        if row < 0 or row >= len(self._environments):
            return
        env = self._environments[row]
        menu = QMenu(self)

        inspect_act = QAction("Inspect Environment", self)
        inspect_act.triggered.connect(lambda: self._open_detail_dialog(env))
        menu.addAction(inspect_act)

        open_act = QAction("Open Folder in Explorer", self)
        open_act.triggered.connect(lambda: open_folder_in_explorer(env.path))
        menu.addAction(open_act)

        copy_act = QAction("Copy Full Path", self)
        copy_act.triggered.connect(lambda: QGuiApplication.clipboard().setText(env.path))
        menu.addAction(copy_act)

        menu.addSeparator()

        keep_act = QAction("Remove Keep Protection" if env.keep_protected else "Keep Environment", self)
        keep_act.triggered.connect(
            lambda: self.controller.keep_environment(env.id, keep=not env.keep_protected)
        )
        menu.addAction(keep_act)

        del_act = QAction("Safe Delete Environment...", self)
        del_act.triggered.connect(lambda: self._open_delete_dialog(env))
        menu.addAction(del_act)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _open_detail_dialog(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        dlg = EnvironmentDetailDialog(self.controller, fresh, parent=self)
        dlg.exec()

    def _open_delete_dialog(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        dlg = SafeDeletionDialog(self.controller, fresh, parent=self)
        dlg.exec()
