"""Windows System Tray controller with exact PRD menu items and live state synchronization."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app import __app_name__
from app.core.controller import ApplicationController
from app.ui.active_popup import ActiveVenvPopup
from app.ui.dashboard import DashboardWindow
from app.ui.icons import create_app_icon


class VenvSystemTray(QSystemTrayIcon):
    """Persistent Windows System Tray icon keeping Venv Manager running in background."""

    exit_requested = Signal()

    def __init__(
        self,
        controller: ApplicationController,
        dashboard: DashboardWindow,
        parent=None,
    ) -> None:
        super().__init__(create_app_icon(), parent)
        self.controller = controller
        self.dashboard = dashboard
        self.popup = ActiveVenvPopup(controller)

        self.setToolTip(f"{__app_name__} - Background Guardian")
        self._build_menu()
        self._connect_signals()
        self.refresh_counts()

    def _build_menu(self) -> None:
        self.menu = QMenu()

        self.act_open = QAction("Open Dashboard", self.menu)
        self.act_open.triggered.connect(lambda: self.dashboard.show_and_raise("overview"))
        self.menu.addAction(self.act_open)

        self.act_scan = QAction("Scan All Drives", self.menu)
        self.act_scan.triggered.connect(self.controller.start_full_scan)
        self.menu.addAction(self.act_scan)

        self.menu.addSeparator()

        self.act_active = QAction("Active Environments (0)", self.menu)
        self.act_active.triggered.connect(lambda: self.dashboard.show_and_raise("active"))
        self.menu.addAction(self.act_active)

        self.act_inactive = QAction("Inactive Environments (0)", self.menu)
        self.act_inactive.triggered.connect(lambda: self.dashboard.show_and_raise("inactive"))
        self.menu.addAction(self.act_inactive)

        self.menu.addSeparator()

        self.act_settings = QAction("Settings", self.menu)
        self.act_settings.triggered.connect(lambda: self.dashboard.show_and_raise("settings"))
        self.menu.addAction(self.act_settings)

        self.act_startup = QAction("Start with Windows", self.menu)
        self.act_startup.setCheckable(True)
        self.act_startup.setChecked(self.controller.is_start_with_windows_enabled())
        self.act_startup.triggered.connect(self.controller.set_start_with_windows)
        self.menu.addAction(self.act_startup)

        self.menu.addSeparator()

        self.act_exit = QAction("Exit", self.menu)
        self.act_exit.triggered.connect(self._on_exit_clicked)
        self.menu.addAction(self.act_exit)

        self.setContextMenu(self.menu)

    def _connect_signals(self) -> None:
        self.activated.connect(self._on_tray_activated)
        self.controller.data_changed.connect(self.refresh_counts)
        self.controller.startup_status_changed.connect(self._sync_startup_action)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.popup.show_list()

    def _sync_startup_action(self, enabled: bool) -> None:
        self.act_startup.blockSignals(True)
        self.act_startup.setChecked(enabled)
        self.act_startup.blockSignals(False)

    def refresh_counts(self) -> None:
        summary = self.controller.get_summary(top_n=1)
        self.act_active.setText(f"Active Environments ({summary.active_environments})")
        self.act_inactive.setText(f"Inactive Environments ({summary.inactive_environments})")
        self.setToolTip(
            f"{__app_name__}: {summary.total_environments} total | "
            f"{summary.active_environments} active | {summary.inactive_environments} inactive"
        )

    def _on_exit_clicked(self) -> None:
        self.exit_requested.emit()
