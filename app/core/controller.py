"""Qt application controller coordinating background threads, timers, watcher, and notifications."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from app.core.environment_analyzer import EnvironmentAnalyzer
from app.core.environment_registry import EnvironmentRegistry
from app.core.filesystem_watcher import VenvFilesystemWatcher
from app.core.process_monitor import MonitorCycleResult, ProcessMonitor
from app.core.safe_deletion import SafeDeletionService
from app.core.scanner import EnvironmentScanner, ScanReport
from app.core.startup_manager import WindowsStartupManager
from app.database.models import (
    DeletionResult,
    DeletionValidationResult,
    EnvironmentStatus,
    ProcessMatch,
    StorageSummary,
    VirtualEnvironment,
)
from app.logger import get_logger
from app.notifications.windows_notification import WindowsNotificationService
from app.utils.storage_calculator import calculate_directory_size

logger = get_logger("controller")


class ScanWorker(QThread):
    """Background worker thread for full or incremental virtual environment scanning."""

    progress = Signal(str, int, int)
    environment_found = Signal(object)
    completed = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        scanner: EnvironmentScanner,
        incremental: bool = False,
        roots: Optional[list[str]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.scanner = scanner
        self.incremental = incremental
        self.roots = roots

    def run(self) -> None:
        try:
            if self.incremental and self.roots is None:
                report = self.scanner.scan_incremental(
                    progress_callback=lambda p, v, f: self.progress.emit(p, v, f),
                    found_callback=lambda env: self.environment_found.emit(env),
                )
            else:
                report = self.scanner.scan_paths(
                    roots=self.roots,
                    reconcile_missing=True,
                    progress_callback=lambda p, v, f: self.progress.emit(p, v, f),
                    found_callback=lambda env: self.environment_found.emit(env),
                )
            self.completed.emit(report)
        except Exception as exc:
            logger.exception("Scan worker failed: %s", exc)
            self.failed.emit(str(exc))


class MonitorWorker(QThread):
    """Background worker thread for non-blocking psutil process monitoring."""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, monitor: ProcessMonitor, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.monitor = monitor

    def run(self) -> None:
        try:
            result = self.monitor.run_cycle()
            self.completed.emit(result)
        except Exception as exc:
            logger.exception("Process monitor worker failed: %s", exc)
            self.failed.emit(str(exc))


class ApplicationController(QObject):
    """Central facade bridging domain services and PySide6 UI views safely across threads."""

    data_changed = Signal()
    scan_started = Signal(bool)  # True if incremental, False if full scan
    scan_progress = Signal(str, int, int)
    scan_finished = Signal(object)
    scan_failed = Signal(str)
    monitor_finished = Signal(object)
    startup_status_changed = Signal(bool)
    theme_changed = Signal(str)
    status_message = Signal(str)

    # Thread-safe UI triggers fired by Windows Toast notification buttons
    toast_review_requested = Signal(str)
    deletion_finished = Signal(object)  # DeletionResult of a "Hapus" click
    inactive_prompt_requested = Signal(object)  # VirtualEnvironment, when Windows toasts are off

    def __init__(
        self,
        registry: Optional[EnvironmentRegistry] = None,
        startup_manager: Optional[WindowsStartupManager] = None,
        icon_path: Optional[str] = None,
        register_aumid: bool = True,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry or EnvironmentRegistry()
        self.scanner = EnvironmentScanner(self.registry)
        self.analyzer = EnvironmentAnalyzer(self.registry)
        self.startup_manager = startup_manager or WindowsStartupManager()

        self.notifications = WindowsNotificationService(
            on_review=self._emit_toast_review,
            on_delete=self.delete_from_notification,
            fallback=self.inactive_prompt_requested.emit,
            register_aumid=register_aumid,
            icon_path=icon_path,
        )
        self.process_monitor = ProcessMonitor(
            registry=self.registry,
            on_inactive_detected=self._handle_inactive_detected,
        )
        self.safe_deletion = SafeDeletionService(
            registry=self.registry,
            process_monitor=self.process_monitor,
        )
        self.watcher = VenvFilesystemWatcher(
            registry=self.registry,
            scanner=self.scanner,
            on_change=self._on_watcher_change,
        )
        self.process_monitor.on_unregistered_venv = self.watcher.handle_venv_created

        self._scan_worker: Optional[ScanWorker] = None
        self._monitor_worker: Optional[MonitorWorker] = None

        self._monitor_timer = QTimer(self)
        self._monitor_timer.timeout.connect(self.trigger_process_check)

        self._auto_scan_timer = QTimer(self)
        self._auto_scan_timer.timeout.connect(self.start_incremental_scan)


    def start_background_services(self, initial_scan_if_empty: bool = True) -> None:
        """Start periodic process monitoring, incremental auto-scan, and watchdog observer."""
        self.reload_timers()
        self.watcher.start()
        self.trigger_process_check()

        if initial_scan_if_empty and not self.registry.list_environments(include_deleted=False):
            QTimer.singleShot(1200, self.start_full_scan)

    def reload_timers(self) -> None:
        """Apply current monitor and scan intervals from SQLite settings."""
        monitor_ms = self.registry.get_monitor_interval_seconds() * 1000
        scan_ms = self.registry.get_scan_interval_minutes() * 60 * 1000
        self._monitor_timer.start(monitor_ms)
        self._auto_scan_timer.start(scan_ms)

    def shutdown(self) -> None:
        """Gracefully stop timers, background workers, and filesystem watcher."""
        self._monitor_timer.stop()
        self._auto_scan_timer.stop()
        self.scanner.cancel()
        self.watcher.stop()
        for worker in (self._scan_worker, self._monitor_worker):
            if worker is not None and worker.isRunning():
                worker.wait(3000)

    def is_scanning(self) -> bool:
        return self._scan_worker is not None and self._scan_worker.isRunning()

    def start_full_scan(self, roots: Optional[list[str]] = None) -> bool:
        """Launch a non-blocking full scan across all fixed drives (or custom roots)."""
        if self.is_scanning():
            self.status_message.emit("A scan is already running.")
            return False

        worker = ScanWorker(self.scanner, incremental=False, roots=roots, parent=self)
        worker.progress.connect(self.scan_progress.emit)
        worker.environment_found.connect(lambda _env: self.data_changed.emit())
        worker.completed.connect(self._on_scan_completed)
        worker.failed.connect(self._on_scan_failed)
        self._scan_worker = worker
        self.scan_started.emit(False)
        self.status_message.emit("Scanning fixed drives for Python virtual environments...")
        worker.start()
        return True

    def start_incremental_scan(self) -> bool:
        """Launch a lightweight incremental scan over known project parent directories."""
        if self.is_scanning():
            return False

        worker = ScanWorker(self.scanner, incremental=True, parent=self)
        worker.progress.connect(self.scan_progress.emit)
        worker.environment_found.connect(lambda _env: self.data_changed.emit())
        worker.completed.connect(self._on_scan_completed)
        worker.failed.connect(self._on_scan_failed)
        self._scan_worker = worker
        self.scan_started.emit(True)
        self.status_message.emit("Running incremental scan...")
        worker.start()
        return True

    def cancel_scan(self) -> None:
        if self.is_scanning():
            self.scanner.cancel()
            self.status_message.emit("Cancelling scan...")

    def _on_scan_completed(self, report: ScanReport) -> None:
        self._scan_worker = None
        self.data_changed.emit()
        self.scan_finished.emit(report)
        if report.cancelled:
            self.status_message.emit(
                f"Scan cancelled after visiting {report.directories_visited:,} folders."
            )
        else:
            self.status_message.emit(
                f"Scan finished: {len(report.found_environments)} environment(s) found "
                f"({report.newly_registered} new, {report.missing_removed} removed)."
            )
        # Immediately inspect processes for newly discovered environments
        self.trigger_process_check()

    def _on_scan_failed(self, error_msg: str) -> None:
        self._scan_worker = None
        self.scan_failed.emit(error_msg)
        self.status_message.emit(f"Scan failed: {error_msg}")

    def trigger_process_check(self) -> bool:
        """Run a non-blocking psutil process monitoring cycle."""
        if self._monitor_worker is not None and self._monitor_worker.isRunning():
            return False

        worker = MonitorWorker(self.process_monitor, parent=self)
        worker.completed.connect(self._on_monitor_completed)
        worker.failed.connect(self._on_monitor_failed)
        worker.finished.connect(worker.deleteLater)
        self._monitor_worker = worker
        worker.start()
        return True

    def _on_monitor_completed(self, result: MonitorCycleResult) -> None:
        self._monitor_worker = None
        if not result.skipped_duplicate_cycle:
            self.data_changed.emit()
            self.monitor_finished.emit(result)

    def _on_monitor_failed(self, error_msg: str) -> None:
        self._monitor_worker = None
        logger.error("Monitor cycle error: %s", error_msg)

    def _on_watcher_change(self) -> None:
        self.data_changed.emit()

    def _handle_inactive_detected(self, env: VirtualEnvironment) -> None:
        if not self.registry.get_notifications_enabled():
            return
        # The stored size dates from creation, before packages were installed
        env.disk_usage_bytes = calculate_directory_size(env.path)
        self.registry.repo.update_disk_usage(env.id, env.disk_usage_bytes)
        sent = self.notifications.notify_inactive_environment(env)
        if sent:
            self.registry.record_activity(
                environment_path=env.path,
                event_type="NOTIFICATION_SENT",
                details="Sent notification for inactive virtual environment.",
                environment_id=env.id,
            )

    def _emit_toast_review(self, env_id: str) -> None:
        self.toast_review_requested.emit(env_id)

    def delete_from_notification(self, env_id: str) -> None:
        # Off the UI thread, and non-daemon so quitting cannot leave a half-deleted venv
        threading.Thread(target=self._run_notification_deletion, args=(env_id,)).start()

    def _run_notification_deletion(self, env_id: str) -> None:
        env = self.registry.get_environment(env_id)
        if env is None:
            return
        # A notification can stay open long after the venv is back in use
        if env.status == EnvironmentStatus.INACTIVE:
            result = self.execute_safe_deletion(env.path, confirmed=True, env_id=env.id)
        else:
            result = DeletionResult(
                success=False,
                path=env.path,
                message="Venv ini sedang dipakai lagi, dilindungi, atau sudah dihapus.",
            )
        self.deletion_finished.emit(result)

    # ---- Query & Command Facade ----

    def get_summary(self, top_n: int = 10) -> StorageSummary:
        return self.analyzer.analyze(top_n=top_n)

    def list_environments(
        self,
        status: Optional[EnvironmentStatus] = None,
        search: Optional[str] = None,
    ) -> list[VirtualEnvironment]:
        return self.registry.list_environments(status=status, include_deleted=False, search=search)

    def get_environment(self, env_id: str) -> Optional[VirtualEnvironment]:
        return self.registry.get_environment(env_id)

    def get_active_processes(self, env_id: str) -> list[ProcessMatch]:
        return self.process_monitor.get_cached_matches(env_id)

    def keep_environment(self, env_id: str, keep: bool = True) -> Optional[VirtualEnvironment]:
        updated = self.registry.mark_keep(env_id, keep=keep)
        if updated:
            self.data_changed.emit()
            action_label = "Protected (Keep)" if keep else "Unprotected"
            self.status_message.emit(f"{updated.name}: marked as {action_label}.")
        return updated

    def validate_deletion(self, env_path: str) -> DeletionValidationResult:
        return self.safe_deletion.validate_for_deletion(env_path)

    def execute_safe_deletion(
        self,
        env_path: str,
        confirmed: bool,
        env_id: Optional[str] = None,
    ) -> DeletionResult:
        result = self.safe_deletion.delete_environment(
            env_path=env_path,
            confirmed=confirmed,
            env_id=env_id,
        )
        self.data_changed.emit()
        self.status_message.emit(result.message)
        return result

    def is_start_with_windows_enabled(self) -> bool:
        return self.startup_manager.is_enabled()

    def set_start_with_windows(self, enabled: bool) -> bool:
        ok = self.startup_manager.set_enabled(enabled)
        actual = self.startup_manager.is_enabled()
        self.startup_status_changed.emit(actual)
        self.registry.record_activity(
            environment_path="Windows Startup",
            event_type="SETTINGS_UPDATED",
            details=f"Start with Windows {'enabled' if actual else 'disabled'}.",
        )
        self.data_changed.emit()
        if ok:
            self.status_message.emit(
                "Start with Windows enabled." if actual else "Start with Windows disabled."
            )
        else:
            self.status_message.emit("Failed to update Start with Windows setting.")
        return ok

    def save_settings(
        self,
        grace_period_seconds: int,
        monitor_interval_seconds: int,
        scan_interval_minutes: int,
        notifications_enabled: bool,
        excluded_paths: list[str],
        theme: str,
    ) -> None:
        self.registry.set_setting("grace_period_seconds", str(max(5, grace_period_seconds)))
        self.registry.set_setting("monitor_interval_seconds", str(max(2, monitor_interval_seconds)))
        self.registry.set_setting("scan_interval_minutes", str(max(5, scan_interval_minutes)))
        self.registry.set_setting("notifications_enabled", "true" if notifications_enabled else "false")
        self.registry.set_excluded_paths(excluded_paths)
        clean_theme = "light" if theme == "light" else "dark"
        self.registry.set_setting("theme", clean_theme)

        self.reload_timers()
        self.theme_changed.emit(clean_theme)
        self.registry.record_activity(
            environment_path="Settings",
            event_type="SETTINGS_UPDATED",
            details=(
                f"Updated settings: grace={grace_period_seconds}s, "
                f"monitor={monitor_interval_seconds}s, scan={scan_interval_minutes}m, theme={clean_theme}."
            ),
        )
        self.data_changed.emit()
        self.status_message.emit("Settings saved.")

    def backup_database(self, destination_path: Optional[Path] = None) -> Path:
        path = self.registry.backup_database(destination_path)
        self.data_changed.emit()
        self.status_message.emit(f"Database backed up to {path}")
        return path

    def send_test_notification(self) -> bool:
        """Send a sample toast. Never uses a real env: its "Hapus" button deletes for real."""
        sample = VirtualEnvironment(
            id="test-preview",
            path=r"D:\Projects\example\venv",
            name="venv",
            python_version="3.11.9",
            disk_usage_bytes=85_000_000,
            status=EnvironmentStatus.INACTIVE,
        )
        ok = self.notifications.notify_inactive_environment(sample)
        self.status_message.emit(
            "Test Windows notification sent." if ok else "Could not dispatch Windows notification."
        )
        return ok
