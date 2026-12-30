"""Main PySide6 Dashboard window with 7 navigation sections and System Tray hide-on-close."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import __app_name__, __version__
from app.core.controller import ApplicationController
from app.database.models import EnvironmentStatus, VirtualEnvironment
from app.ui.dialogs import EnvironmentDetailDialog, SafeDeletionDialog
from app.ui.environment_view import EnvironmentListView
from app.ui.history_view import ActivityHistoryView
from app.ui.icons import create_app_icon, render_app_pixmap
from app.ui.settings import SettingsView
from app.ui.storage_view import MetricCard, StorageAnalyzerView
from app.utils.storage_calculator import format_bytes


class OverviewView(QWidget):
    """Dashboard Overview showing health KPIs, quick scan controls, inactive alerts, and top storage."""

    navigate_requested = Signal(str)
    scan_requested = Signal()
    incremental_scan_requested = Signal()

    def __init__(self, controller: ApplicationController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._inactive_envs: list[VirtualEnvironment] = []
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

        # Header & primary actions
        head_row = QHBoxLayout()
        head_col = QVBoxLayout()
        title = QLabel("Overview")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Live summary of Python virtual environments across all Windows fixed drives.")
        subtitle.setObjectName("PageSubtitle")
        head_col.addWidget(title)
        head_col.addWidget(subtitle)
        head_row.addLayout(head_col)
        head_row.addStretch()

        self.check_proc_btn = QPushButton("Check Processes")
        self.check_proc_btn.clicked.connect(self.controller.trigger_process_check)
        head_row.addWidget(self.check_proc_btn)

        self.inc_scan_btn = QPushButton("Quick Refresh")
        self.inc_scan_btn.clicked.connect(self.incremental_scan_requested.emit)
        head_row.addWidget(self.inc_scan_btn)

        self.full_scan_btn = QPushButton("Scan All Drives")
        self.full_scan_btn.setObjectName("PrimaryButton")
        self.full_scan_btn.clicked.connect(self.scan_requested.emit)
        head_row.addWidget(self.full_scan_btn)
        layout.addLayout(head_row)

        # KPI Grid
        grid = QGridLayout()
        grid.setSpacing(12)
        self.card_total = MetricCard("Total Environments", "0")
        self.card_active = MetricCard("Active Now", "0", "Processes detected")
        self.card_inactive = MetricCard("Inactive Environments", "0", "Eligible for review")
        self.card_storage = MetricCard("Total Disk Usage", "0 B")
        self.card_recoverable = MetricCard("Recoverable Storage", "0 B", "Inactive venv disk usage")

        grid.addWidget(self.card_total, 0, 0)
        grid.addWidget(self.card_active, 0, 1)
        grid.addWidget(self.card_inactive, 0, 2)
        grid.addWidget(self.card_storage, 1, 0, 1, 2)
        grid.addWidget(self.card_recoverable, 1, 2)
        layout.addLayout(grid)

        # Inactive environments requiring review
        inactive_header = QHBoxLayout()
        inact_title = QLabel("Inactive Environments Ready for Review")
        inact_title.setObjectName("SectionHeading")
        inactive_header.addWidget(inact_title)
        inactive_header.addStretch()
        view_all_inact = QPushButton("Open Inactive View")
        view_all_inact.clicked.connect(lambda: self.navigate_requested.emit("inactive"))
        inactive_header.addWidget(view_all_inact)
        layout.addLayout(inactive_header)

        self.inactive_table = QTableWidget(0, 5)
        self.inactive_table.setHorizontalHeaderLabels(
            ["Folder", "Full Path", "Python", "Size", "Actions"]
        )
        self.inactive_table.setAlternatingRowColors(True)
        self.inactive_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.inactive_table.verticalHeader().setVisible(False)
        self.inactive_table.verticalHeader().setDefaultSectionSize(42)
        self.inactive_table.setMinimumHeight(180)
        ih = self.inactive_table.horizontalHeader()
        ih.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        ih.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        ih.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ih.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        ih.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.inactive_table.setColumnWidth(4, 225)
        layout.addWidget(self.inactive_table)

        # Top space consumers
        top_header = QHBoxLayout()
        top_title = QLabel("Largest Virtual Environments")
        top_title.setObjectName("SectionHeading")
        top_header.addWidget(top_title)
        top_header.addStretch()
        open_analyzer = QPushButton("Open Storage Analyzer")
        open_analyzer.clicked.connect(lambda: self.navigate_requested.emit("storage"))
        top_header.addWidget(open_analyzer)
        layout.addLayout(top_header)

        self.top_table = QTableWidget(0, 4)
        self.top_table.setHorizontalHeaderLabels(["Folder", "Full Path", "Status", "Storage Usage"])
        self.top_table.setAlternatingRowColors(True)
        self.top_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.top_table.verticalHeader().setVisible(False)
        self.top_table.verticalHeader().setDefaultSectionSize(38)
        self.top_table.setMinimumHeight(180)
        th = self.top_table.horizontalHeader()
        th.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        th.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.top_table)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def refresh_data(self) -> None:
        summary = self.controller.get_summary(top_n=5)
        self.card_total.set_value(
            str(summary.total_environments),
            f"{summary.unknown_environments} unknown, {summary.kept_environments} kept",
        )
        self.card_active.set_value(str(summary.active_environments), "Live processes running")
        self.card_inactive.set_value(str(summary.inactive_environments), "Never auto-deleted")
        self.card_storage.set_value(format_bytes(summary.total_storage_bytes))
        self.card_recoverable.set_value(
            format_bytes(summary.recoverable_storage_bytes),
            f"{summary.inactive_environments} inactive environment(s)",
        )

        # Populate inactive table
        self._inactive_envs = self.controller.analyzer.get_recoverable_environments()[:8]
        self.inactive_table.clearContents()
        if not self._inactive_envs:
            self.inactive_table.setRowCount(1)
            item = QTableWidgetItem(
                "No inactive environments waiting for action. Previously active environments appear here after their grace period."
            )
            self.inactive_table.setItem(0, 0, item)
            self.inactive_table.setSpan(0, 0, 1, 5)
        else:
            self.inactive_table.clearSpans()
            self.inactive_table.setRowCount(len(self._inactive_envs))
            for idx, env in enumerate(self._inactive_envs):
                self.inactive_table.setItem(idx, 0, QTableWidgetItem(env.name))
                p_item = QTableWidgetItem(env.path)
                p_item.setToolTip(env.path)
                self.inactive_table.setItem(idx, 1, p_item)
                self.inactive_table.setItem(idx, 2, QTableWidgetItem(env.python_version))
                s_item = QTableWidgetItem(format_bytes(env.disk_usage_bytes))
                s_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.inactive_table.setItem(idx, 3, s_item)

                wrap = QWidget()
                wrap.setObjectName("CellWrapper")
                wl = QHBoxLayout(wrap)
                wl.setContentsMargins(4, 3, 4, 3)
                wl.setSpacing(6)
                rev_btn = QPushButton("Review")
                rev_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
                rev_btn.clicked.connect(lambda _=False, e=env: self._open_detail(e))
                keep_btn = QPushButton("Keep")
                keep_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
                keep_btn.clicked.connect(lambda _=False, eid=env.id: self.controller.keep_environment(eid, True))
                del_btn = QPushButton("Delete")
                del_btn.setObjectName("DangerButton")
                del_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
                del_btn.clicked.connect(lambda _=False, e=env: self._open_delete(e))
                wl.addWidget(rev_btn)
                wl.addWidget(keep_btn)
                wl.addWidget(del_btn)
                self.inactive_table.setCellWidget(idx, 4, wrap)

        # Populate largest environments table
        top_envs = summary.largest_environments
        if not top_envs:
            self.top_table.setRowCount(1)
            self.top_table.setItem(
                0, 0, QTableWidgetItem("No virtual environments indexed yet. Click 'Scan All Drives' to begin.")
            )
            self.top_table.setSpan(0, 0, 1, 4)
        else:
            self.top_table.clearSpans()
            self.top_table.setRowCount(len(top_envs))
            for idx, env in enumerate(top_envs):
                self.top_table.setItem(idx, 0, QTableWidgetItem(env.name))
                p_item = QTableWidgetItem(env.path)
                p_item.setToolTip(env.path)
                self.top_table.setItem(idx, 1, p_item)
                self.top_table.setItem(idx, 2, QTableWidgetItem(env.status.value))
                sz = QTableWidgetItem(format_bytes(env.disk_usage_bytes))
                sz.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.top_table.setItem(idx, 3, sz)

    def _open_detail(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        EnvironmentDetailDialog(self.controller, fresh, parent=self).exec()

    def _open_delete(self, env: VirtualEnvironment) -> None:
        fresh = self.controller.get_environment(env.id) or env
        SafeDeletionDialog(self.controller, fresh, parent=self).exec()


class DashboardWindow(QMainWindow):
    """Main desktop window with 7 sidebar pages; closing hides to System Tray."""

    NAV_ITEMS = [
        ("overview", "Overview"),
        ("all", "All Environments"),
        ("active", "Active Environments"),
        ("inactive", "Inactive Environments"),
        ("storage", "Storage Analyzer"),
        ("history", "Activity History"),
        ("settings", "Settings"),
    ]

    def __init__(self, controller: ApplicationController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self._allow_quit = False
        self._nav_buttons: dict[str, QPushButton] = {}
        self._page_indices: dict[str, int] = {}

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(create_app_icon())
        self.resize(1180, 740)
        self.setMinimumSize(940, 600)

        self._build_ui()
        self._connect_signals()
        self._setup_shortcuts()
        self.navigate_to("overview")
        self.refresh_all_views()

    def allow_quit(self) -> None:
        """Allow the main window to close permanently (invoked only from Tray -> Exit)."""
        self._allow_quit = True

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._allow_quit:
            event.accept()
            return
        # Per PRD: closing the dashboard keeps the app running silently in the system tray
        event.ignore()
        self.hide()

    def _build_ui(self) -> None:
        central = QWidget()
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Left Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(14, 18, 14, 16)
        side_lay.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_app_pixmap(34))
        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand_title = QLabel("Venv Manager")
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel("Windows Guardian")
        brand_sub.setObjectName("BrandSubtitle")
        brand_col.addWidget(brand_title)
        brand_col.addWidget(brand_sub)
        brand_row.addWidget(icon_lbl)
        brand_row.addLayout(brand_col)
        brand_row.addStretch()
        side_lay.addLayout(brand_row)
        side_lay.addSpacing(14)

        for key, label in self.NAV_ITEMS:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self.navigate_to(k))
            side_lay.addWidget(btn)
            self._nav_buttons[key] = btn

        side_lay.addStretch()

        self.sidebar_status_lbl = QLabel("Guardian Active in Tray")
        self.sidebar_status_lbl.setObjectName("BrandSubtitle")
        side_lay.addWidget(self.sidebar_status_lbl)

        root_layout.addWidget(sidebar)

        # Main right pane: Scan Banner + Page Stack
        right_pane = QWidget()
        right_lay = QVBoxLayout(right_pane)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        # Non-blocking background scan progress banner
        self.scan_banner = QFrame()
        self.scan_banner.setObjectName("Card")
        self.scan_banner.setVisible(False)
        banner_lay = QHBoxLayout(self.scan_banner)
        banner_lay.setContentsMargins(16, 8, 16, 8)
        banner_lay.setSpacing(12)

        self.scan_status_label = QLabel("Scanning drives...")
        self.scan_progress_bar = QProgressBar()
        self.scan_progress_bar.setRange(0, 0)  # Indeterminate progress while traversing drives
        self.scan_progress_bar.setFixedWidth(180)
        self.cancel_scan_btn = QPushButton("Cancel Scan")
        self.cancel_scan_btn.clicked.connect(self.controller.cancel_scan)

        banner_lay.addWidget(self.scan_status_label, stretch=1)
        banner_lay.addWidget(self.scan_progress_bar)
        banner_lay.addWidget(self.cancel_scan_btn)
        right_lay.addWidget(self.scan_banner)

        # Stacked Views (7 sections)
        self.stack = QStackedWidget()

        self.overview_view = OverviewView(self.controller)
        self.all_view = EnvironmentListView(
            self.controller,
            title="All Environments",
            subtitle="Every Python virtual environment indexed across all fixed drives.",
            fixed_status=None,
        )
        self.active_view = EnvironmentListView(
            self.controller,
            title="Active Environments",
            subtitle="Virtual environments currently used by live Python, Jupyter, or background processes.",
            fixed_status=EnvironmentStatus.ACTIVE,
        )
        self.inactive_view = EnvironmentListView(
            self.controller,
            title="Inactive Environments",
            subtitle="Previously active environments with no running processes after grace period verification.",
            fixed_status=EnvironmentStatus.INACTIVE,
        )
        self.storage_view = StorageAnalyzerView(self.controller)
        self.history_view = ActivityHistoryView(self.controller)
        self.settings_view = SettingsView(self.controller)

        pages = [
            ("overview", self.overview_view),
            ("all", self.all_view),
            ("active", self.active_view),
            ("inactive", self.inactive_view),
            ("storage", self.storage_view),
            ("history", self.history_view),
            ("settings", self.settings_view),
        ]
        for key, widget in pages:
            idx = self.stack.addWidget(widget)
            self._page_indices[key] = idx

        right_lay.addWidget(self.stack, stretch=1)
        root_layout.addWidget(right_pane, stretch=1)
        self.setCentralWidget(central)

        # Status bar
        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        status_bar.showMessage("Ready. Monitoring running in background.")

    def _connect_signals(self) -> None:
        self.overview_view.navigate_requested.connect(self.navigate_to)
        self.overview_view.scan_requested.connect(self.controller.start_full_scan)
        self.overview_view.incremental_scan_requested.connect(self.controller.start_incremental_scan)
        self.all_view.scan_requested.connect(self.controller.start_full_scan)
        self.active_view.scan_requested.connect(self.controller.start_full_scan)
        self.inactive_view.scan_requested.connect(self.controller.start_full_scan)
        self.storage_view.scan_requested.connect(self.controller.start_full_scan)

        self.controller.data_changed.connect(self._on_data_changed)
        self.controller.scan_started.connect(self._on_scan_started)
        self.controller.scan_progress.connect(self._on_scan_progress)
        self.controller.scan_finished.connect(self._on_scan_finished)
        self.controller.scan_failed.connect(self._on_scan_failed)
        self.controller.status_message.connect(self.statusBar().showMessage)

        self.controller.toast_review_requested.connect(self.open_review_for_environment)

    def _setup_shortcuts(self) -> None:
        for idx, (key, _) in enumerate(self.NAV_ITEMS, start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{idx}"), self)
            sc.activated.connect(lambda k=key: self.navigate_to(k))

        search_sc = QShortcut(QKeySequence("Ctrl+F"), self)
        search_sc.activated.connect(self._focus_current_search)

        refresh_sc = QShortcut(QKeySequence("F5"), self)
        refresh_sc.activated.connect(self.controller.trigger_process_check)

    def _focus_current_search(self) -> None:
        current = self.stack.currentWidget()
        if isinstance(current, EnvironmentListView):
            current.focus_search()
        elif isinstance(current, ActivityHistoryView):
            current.search_input.setFocus()

    def navigate_to(self, page_key: str) -> None:
        if page_key not in self._page_indices:
            return
        self.stack.setCurrentIndex(self._page_indices[page_key])
        for key, btn in self._nav_buttons.items():
            btn.setProperty("active", "true" if key == page_key else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.refresh_all_views()

    def show_and_raise(self, page_key: Optional[str] = None) -> None:
        """Show dashboard window, restore if minimized, and bring to foreground."""
        if page_key:
            self.navigate_to(page_key)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_review_for_environment(self, env_id: str) -> None:
        """Triggered by Windows Toast 'Review Environment' button."""
        self.show_and_raise("all")
        self.all_view.highlight_environment(env_id)
        env = self.controller.get_environment(env_id)
        if env:
            self.controller.registry.record_activity(
                environment_path=env.path,
                event_type="USER_REVIEW",
                details="Opened environment review from notification.",
                environment_id=env.id,
            )
            EnvironmentDetailDialog(self.controller, env, parent=self).exec()

    def _on_data_changed(self) -> None:
        # Hidden most of the time; show_and_raise() refreshes when it is opened
        if self.isVisible():
            self.refresh_all_views()

    def refresh_all_views(self) -> None:
        summary = self.controller.get_summary(top_n=5)
        self._nav_buttons["active"].setText(f"Active Environments ({summary.active_environments})")
        self._nav_buttons["inactive"].setText(f"Inactive Environments ({summary.inactive_environments})")
        self._nav_buttons["all"].setText(f"All Environments ({summary.total_environments})")

        self.overview_view.refresh_data()
        self.all_view.refresh_data()
        self.active_view.refresh_data()
        self.inactive_view.refresh_data()
        self.storage_view.refresh_data()
        self.history_view.refresh_data()

    def _on_scan_started(self, incremental: bool) -> None:
        mode = "Incremental scan" if incremental else "Full fixed-drive scan"
        self.scan_status_label.setText(f"{mode} in progress...")
        self.scan_banner.setVisible(True)

    def _on_scan_progress(self, current_path: str, visited: int, found: int) -> None:
        short_path = current_path if len(current_path) <= 68 else "..." + current_path[-65:]
        self.scan_status_label.setText(
            f"Scanning ({visited:,} folders, {found} venv found): {short_path}"
        )

    def _on_scan_finished(self, _report) -> None:
        self.scan_banner.setVisible(False)
        self.refresh_all_views()

    def _on_scan_failed(self, error_msg: str) -> None:
        self.scan_banner.setVisible(False)
        self.statusBar().showMessage(f"Scan error: {error_msg}")
