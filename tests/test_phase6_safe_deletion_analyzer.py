"""Phase 6 unit tests: Safe Deletion security guarantees and Storage Analyzer metrics."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.core.environment_analyzer import EnvironmentAnalyzer
from app.core.environment_registry import EnvironmentRegistry
from app.core.process_monitor import ProcessMonitor, ProcessSnapshot
from app.core.safe_deletion import SafeDeletionService
from app.core.scanner import EnvironmentScanner
from app.database.database import DatabaseManager
from app.database.models import EnvironmentStatus
from tests.test_phase1_scanner_registry import create_mock_venv


class TestPhase6SafeDeletionAndAnalyzer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_manager = DatabaseManager(self.root / "registry.db")
        self.registry = EnvironmentRegistry(self.db_manager)
        self.scanner = EnvironmentScanner(self.registry)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_safe_deletion_requires_confirmation_and_preserves_parent_project(self) -> None:
        project_dir = self.root / "important_project"
        project_dir.mkdir()
        source_file = project_dir / "main.py"
        source_file.write_text("print('keep me safe')\n", encoding="utf-8")
        venv_dir = create_mock_venv(project_dir, ".venv", "3.11.9")

        self.scanner.scan_paths(roots=[self.root])
        env = self.registry.get_environment_by_path(str(venv_dir))
        assert env is not None

        monitor = ProcessMonitor(self.registry, process_provider=lambda: [])
        deleter = SafeDeletionService(self.registry, monitor)

        # Must refuse without explicit confirmation
        unconfirmed = deleter.delete_environment(str(venv_dir), confirmed=False, env_id=env.id)
        self.assertFalse(unconfirmed.success)
        self.assertTrue(venv_dir.exists())

        # Must refuse deleting parent project folder
        parent_attempt = deleter.delete_environment(str(project_dir), confirmed=True)
        self.assertFalse(parent_attempt.success)
        self.assertTrue(project_dir.exists())
        self.assertTrue(source_file.exists())

        # Must refuse deleting root drive
        root_attempt = deleter.delete_environment("C:\\", confirmed=True)
        self.assertFalse(root_attempt.success)

        # Confirmed deletion removes ONLY the venv and preserves parent project files
        confirmed = deleter.delete_environment(str(venv_dir), confirmed=True, env_id=env.id)
        self.assertTrue(confirmed.success, confirmed.message)
        self.assertFalse(venv_dir.exists())
        self.assertTrue(project_dir.exists())
        self.assertTrue(source_file.exists())
        self.assertGreater(confirmed.reclaimed_bytes, 0)

        updated = self.registry.get_environment(env.id)
        assert updated is not None
        self.assertEqual(updated.status, EnvironmentStatus.DELETED)

        history = self.registry.list_activity(event_type="DELETED")
        self.assertEqual(len(history), 1)

    def test_safe_deletion_blocks_when_process_is_active(self) -> None:
        proj = self.root / "running_app"
        proj.mkdir()
        venv_dir = create_mock_venv(proj, "venv")
        self.scanner.scan_paths(roots=[self.root])
        env = self.registry.get_environment_by_path(str(venv_dir))
        assert env is not None

        active_snapshot = [
            ProcessSnapshot(
                pid=9999,
                name="python.exe",
                exe=str(venv_dir / "Scripts" / "python.exe"),
                cmdline=[str(venv_dir / "Scripts" / "python.exe"), "app.py"],
            )
        ]
        monitor = ProcessMonitor(self.registry, process_provider=lambda: active_snapshot)
        deleter = SafeDeletionService(self.registry, monitor)

        validation = deleter.validate_for_deletion(str(venv_dir))
        self.assertFalse(validation.is_valid)
        self.assertEqual(len(validation.active_processes), 1)

        res = deleter.delete_environment(str(venv_dir), confirmed=True, env_id=env.id)
        self.assertFalse(res.success)
        self.assertTrue(venv_dir.exists())

    def test_safe_deletion_does_not_follow_junction_into_external_data(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows junction test")

        external_data = self.root / "external_precious_data"
        external_data.mkdir()
        precious_file = external_data / "do_not_delete.txt"
        precious_file.write_text("precious content", encoding="utf-8")

        proj = self.root / "junction_project"
        proj.mkdir()
        venv_dir = create_mock_venv(proj, ".venv")

        # Create a Windows directory junction inside the venv pointing to external_data
        junction_path = venv_dir / "linked_external"
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction_path), str(external_data)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            self.skipTest(f"Could not create junction in test environment: {proc.stderr}")

        self.scanner.scan_paths(roots=[self.root])
        env = self.registry.get_environment_by_path(str(venv_dir))
        assert env is not None

        monitor = ProcessMonitor(self.registry, process_provider=lambda: [])
        deleter = SafeDeletionService(self.registry, monitor)

        res = deleter.delete_environment(str(venv_dir), confirmed=True, env_id=env.id)
        self.assertTrue(res.success, res.message)
        self.assertFalse(venv_dir.exists())
        # External junction target MUST remain completely untouched!
        self.assertTrue(external_data.exists())
        self.assertTrue(precious_file.exists())

    def test_safe_rmtree_refuses_symlink_or_reparse_root(self) -> None:
        from unittest.mock import patch
        from app.core.safe_deletion import safe_rmtree_no_symlinks

        proj = self.root / "sym_guard_proj"
        proj.mkdir()
        venv_dir = create_mock_venv(proj, ".venv")

        with patch("app.core.safe_deletion.is_reparse_point_or_symlink", return_value=True):
            errors = safe_rmtree_no_symlinks(str(venv_dir))
            self.assertTrue(len(errors) > 0)
            self.assertTrue(venv_dir.exists())

    def test_storage_analyzer_metrics(self) -> None:
        p1 = self.root / "p1"
        p2 = self.root / "p2"
        p3 = self.root / "p3"
        for p in (p1, p2, p3):
            p.mkdir()

        v1 = create_mock_venv(p1, ".venv")
        v2 = create_mock_venv(p2, ".venv")
        v3 = create_mock_venv(p3, ".venv")
        # Make v2 significantly larger
        (v2 / "Lib" / "site-packages" / "big_blob.bin").write_bytes(b"\x01" * 100_000)

        self.scanner.scan_paths(roots=[self.root])
        e1 = self.registry.get_environment_by_path(str(v1))
        e2 = self.registry.get_environment_by_path(str(v2))
        e3 = self.registry.get_environment_by_path(str(v3))
        assert e1 and e2 and e3

        self.registry.repo.update_status(e1.id, EnvironmentStatus.ACTIVE)
        self.registry.repo.update_status(e2.id, EnvironmentStatus.INACTIVE)
        self.registry.mark_keep(e3.id, keep=True)

        analyzer = EnvironmentAnalyzer(self.registry)
        summary = analyzer.analyze()

        self.assertEqual(summary.total_environments, 3)
        self.assertEqual(summary.active_environments, 1)
        self.assertEqual(summary.inactive_environments, 1)
        self.assertEqual(summary.kept_environments, 1)
        self.assertEqual(summary.recoverable_storage_bytes, e2.disk_usage_bytes)
        self.assertEqual(summary.largest_environments[0].id, e2.id)
        self.assertGreater(summary.total_storage_bytes, 100_000)
        self.assertGreaterEqual(len(analyzer.storage_by_drive()), 1)


if __name__ == "__main__":
    unittest.main()
