"""Phase 4 unit/integration tests: PySide6 Dashboard, System Tray, Dialogs, and Theme."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from app.core.controller import ApplicationController
from app.core.environment_registry import EnvironmentRegistry
from app.core.process_monitor import MonitorCycleResult
from app.core.startup_manager import WindowsStartupManager
from app.database.database import DatabaseManager
from app.database.models import EnvironmentStatus
from app.ui.dashboard import DashboardWindow
from app.ui.dialogs import SafeDeletionDialog
from app.ui.system_tray import VenvSystemTray
from app.ui.theme import build_stylesheet
from tests.test_phase1_scanner_registry import create_mock_venv
from tests.test_phase5_startup_manager import InMemoryRegistryBackend


class TestPhase4DashboardAndTray(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_manager = DatabaseManager(self.root / "ui_test.db")
        self.registry = EnvironmentRegistry(self.db_manager)
        self.startup_mgr = WindowsStartupManager(
            app_name="VenvManagerUITest",
            registry_backend=InMemoryRegistryBackend(),
            startup_folder=self.root / "startup",
        )
        self.controller = ApplicationController(
            registry=self.registry,
            startup_manager=self.startup_mgr,
            register_aumid=False,
        )
        # Seed two mock environments
        p1 = self.root / "alpha"
        p2 = self.root / "beta"
        p1.mkdir()
        p2.mkdir()
        self.v1 = create_mock_venv(p1, ".venv", "3.11.9")
        self.v2 = create_mock_venv(p2, "venv", "3.12.2")
        self.controller.scanner.scan_paths(roots=[self.root])

        e1 = self.registry.get_environment_by_path(str(self.v1))
        e2 = self.registry.get_environment_by_path(str(self.v2))
        assert e1 and e2
        self.e1 = self.registry.repo.update_status(e1.id, EnvironmentStatus.ACTIVE)
        self.e2 = self.registry.repo.update_status(e2.id, EnvironmentStatus.INACTIVE)

        self.dashboard = DashboardWindow(self.controller)
        self.tray = VenvSystemTray(self.controller, self.dashboard)

    def tearDown(self) -> None:
        self.dashboard.allow_quit()
        self.dashboard.close()
        self.controller.shutdown()
        self.tmp_dir.cleanup()

    def test_all_seven_navigation_sections_and_search_filter(self) -> None:
        self.assertEqual(len(self.dashboard.NAV_ITEMS), 7)
        for key, _ in self.dashboard.NAV_ITEMS:
            self.dashboard.navigate_to(key)
            self.assertEqual(self.dashboard.stack.currentIndex(), self.dashboard._page_indices[key])

        # Verify table population and search filtering on All Environments
        self.dashboard.navigate_to("all")
        self.assertEqual(self.dashboard.all_view.table.rowCount(), 2)

        self.dashboard.all_view.search_input.setText("3.12.2")
        self.assertEqual(self.dashboard.all_view.table.rowCount(), 1)

        self.dashboard.all_view.search_input.clear()
        self.assertEqual(self.dashboard.all_view.table.rowCount(), 2)

        # Verify Active and Inactive filtered views
        self.dashboard.navigate_to("active")
        self.assertEqual(self.dashboard.active_view.table.rowCount(), 1)

        self.dashboard.navigate_to("inactive")
        self.assertEqual(self.dashboard.inactive_view.table.rowCount(), 1)

    def test_close_hides_to_tray_until_exit_allowed(self) -> None:
        self.dashboard.show()
        self.assertTrue(self.dashboard.isVisible())

        # Closing window hides it instead of quitting
        self.dashboard.close()
        self.assertFalse(self.dashboard.isVisible())

        # Tray menu has all required PRD actions
        action_texts = [a.text() for a in self.tray.menu.actions() if not a.isSeparator()]
        self.assertTrue(any("Open Dashboard" in t for t in action_texts))
        self.assertTrue(any("Scan All Drives" in t for t in action_texts))
        self.assertTrue(any("Active Environments (1)" in t for t in action_texts))
        self.assertTrue(any("Inactive Environments (1)" in t for t in action_texts))
        self.assertTrue(any("Settings" in t for t in action_texts))
        self.assertTrue(any("Start with Windows" in t for t in action_texts))
        self.assertTrue(any("Exit" == t for t in action_texts))

        # Sync Start with Windows between Tray and Settings
        self.tray.act_startup.trigger()
        self.assertTrue(self.startup_mgr.is_enabled())
        self.assertTrue(self.dashboard.settings_view.startup_checkbox.isChecked())

    def test_safe_deletion_dialog_requires_checkbox_confirmation(self) -> None:
        assert self.e2 is not None
        dlg = SafeDeletionDialog(self.controller, self.e2)
        self.assertTrue(dlg.validation.is_valid)
        self.assertFalse(dlg.delete_btn.isEnabled())

        dlg.confirm_checkbox.setChecked(True)
        self.assertTrue(dlg.delete_btn.isEnabled())
        dlg.reject()

    def test_notification_delete_only_removes_env_that_is_still_inactive(self) -> None:
        self.controller.process_monitor._process_provider = lambda: []
        results = []
        self.controller.deletion_finished.connect(results.append)

        self.controller._run_notification_deletion(self.e1.id)  # ACTIVE
        self.assertTrue(self.v1.exists())
        self.assertFalse(results[-1].success)

        self.controller._run_notification_deletion(self.e2.id)  # INACTIVE
        self.assertFalse(self.v2.exists())
        self.assertTrue(self.v2.parent.exists())
        self.assertTrue(results[-1].success)

    def test_popup_lists_active_envs(self) -> None:
        self.tray.popup.show_list()
        self.assertTrue(self.tray.popup.isVisible())
        self.assertIn("alpha", self.tray.popup.rows.text())
        self.assertNotIn("beta", self.tray.popup.rows.text())
        self.tray.popup.hide()

    def test_popup_prompt_answers(self) -> None:
        deleted = []
        self.controller.delete_from_notification = deleted.append
        popup = self.tray.popup

        def click(name: str) -> None:
            self.controller.inactive_prompt_requested.emit(self.e2)
            buttons = popup._prompts[self.e2.id].findChildren(QPushButton)
            next(b for b in buttons if b.text() == name).click()
            self.assertEqual(popup._prompts, {})

        click("Biarkan")
        self.assertEqual(deleted, [])
        click("Hapus")
        self.assertEqual(deleted, [self.e2.id])

        # Used again before answering: the question goes away
        self.controller.inactive_prompt_requested.emit(self.e2)
        self.registry.repo.update_status(self.e2.id, EnvironmentStatus.ACTIVE)
        self.controller.monitor_finished.emit(MonitorCycleResult())
        self.assertEqual(popup._prompts, {})
        popup.hide()

    def test_both_dark_and_light_stylesheets_build_cleanly(self) -> None:
        dark_qss = build_stylesheet("dark")
        light_qss = build_stylesheet("light")
        self.assertIn("#0F1218", dark_qss)
        self.assertIn("#F8FAFC", light_qss)
        self.assertNotEqual(dark_qss, light_qss)


if __name__ == "__main__":
    unittest.main()
