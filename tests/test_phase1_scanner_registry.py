"""Phase 1 unit tests: Environment scanner, path validator, storage calculator, and SQLite registry."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app.core.environment_registry import EnvironmentRegistry
from app.core.scanner import EnvironmentScanner
from app.database.database import DatabaseManager
from app.database.models import EnvironmentStatus
from app.utils.path_validator import (
    extract_python_version,
    has_pyvenv_cfg,
    infer_project_directory,
    is_root_drive,
    should_skip_directory,
    validate_venv_path_for_deletion,
)
from app.utils.storage_calculator import calculate_directory_size, format_bytes


def create_mock_venv(base_dir: Path, name: str = ".venv", version: str = "3.11.9") -> Path:
    """Create a realistic mock Python virtual environment directory."""
    venv_dir = base_dir / name
    scripts_dir = venv_dir / "Scripts"
    site_packages = venv_dir / "Lib" / "site-packages"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    site_packages.mkdir(parents=True, exist_ok=True)

    (venv_dir / "pyvenv.cfg").write_text(
        f"home = C:\\Python311\ninclude-system-site-packages = false\nversion = {version}\n",
        encoding="utf-8",
    )
    (scripts_dir / "python.exe").write_bytes(b"MZ" + b"\x00" * 1024)
    (site_packages / "sample_pkg.py").write_text("x = 1\n" * 200, encoding="utf-8")
    return venv_dir


class TestPhase1ScannerAndRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_path = self.root / "test_registry.db"
        self.db_manager = DatabaseManager(self.db_path)
        self.registry = EnvironmentRegistry(self.db_manager)
        self.scanner = EnvironmentScanner(self.registry)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_scan_detects_venvs_and_skips_excluded_dirs(self) -> None:
        proj_a = self.root / "project_alpha"
        proj_a.mkdir()
        (proj_a / "pyproject.toml").write_text("[project]\nname='alpha'\n", encoding="utf-8")
        venv_a = create_mock_venv(proj_a, ".venv", "3.11.9")

        proj_b = self.root / "project_beta"
        proj_b.mkdir()
        (proj_b / "requirements.txt").write_text("requests\n", encoding="utf-8")
        venv_b = create_mock_venv(proj_b, "venv", "3.12.4")

        # Excluded folders should never be scanned
        node_mod = self.root / "node_modules" / "fake_venv"
        create_mock_venv(node_mod.parent, "fake_venv", "3.11.0")
        winapps = self.root / "WindowsApps" / "hidden_venv"
        create_mock_venv(winapps.parent, "hidden_venv", "3.11.0")

        report = self.scanner.scan_paths(roots=[self.root])
        found_paths = {os.path.normcase(e.path) for e in report.found_environments}

        self.assertEqual(len(report.found_environments), 2)
        self.assertIn(os.path.normcase(str(venv_a)), found_paths)
        self.assertIn(os.path.normcase(str(venv_b)), found_paths)
        self.assertEqual(report.newly_registered, 2)

        saved_a = self.registry.get_environment_by_path(str(venv_a))
        self.assertIsNotNone(saved_a)
        assert saved_a is not None
        self.assertEqual(saved_a.python_version, "3.11.9")
        self.assertEqual(saved_a.status, EnvironmentStatus.UNKNOWN)
        self.assertEqual(os.path.normcase(saved_a.project_directory or ""), os.path.normcase(str(proj_a)))
        self.assertGreater(saved_a.disk_usage_bytes, 1000)

        # Re-scanning should not duplicate entries
        report2 = self.scanner.scan_paths(roots=[self.root])
        self.assertEqual(report2.newly_registered, 0)
        self.assertEqual(len(self.registry.list_environments()), 2)

    def test_reconcile_missing_environment(self) -> None:
        proj = self.root / "temp_proj"
        proj.mkdir()
        venv_dir = create_mock_venv(proj, ".venv")

        self.scanner.scan_paths(roots=[self.root])
        self.assertEqual(len(self.registry.list_environments()), 1)

        # Remove pyvenv.cfg externally
        (venv_dir / "pyvenv.cfg").unlink()
        report = self.scanner.scan_paths(roots=[self.root])
        self.assertEqual(report.missing_removed, 1)
        self.assertEqual(len(self.registry.list_environments(include_deleted=False)), 0)
        all_envs = self.registry.list_environments(include_deleted=True)
        self.assertEqual(all_envs[0].status, EnvironmentStatus.DELETED)

    def test_database_backup(self) -> None:
        proj = self.root / "backup_proj"
        proj.mkdir()
        create_mock_venv(proj, ".venv")
        self.scanner.scan_paths(roots=[self.root])

        backup_file = self.registry.backup_database(self.root / "backup.db")
        self.assertTrue(backup_file.exists())
        backup_db = DatabaseManager(backup_file)
        backup_registry = EnvironmentRegistry(backup_db)
        self.assertEqual(len(backup_registry.list_environments()), 1)

    def test_path_validator_and_storage_helpers(self) -> None:
        self.assertTrue(is_root_drive("C:\\"))
        self.assertFalse(is_root_drive(str(self.root)))
        self.assertTrue(should_skip_directory(self.root / "$Recycle.Bin", "$Recycle.Bin"))
        self.assertTrue(should_skip_directory(self.root / "WindowsApps", "WindowsApps"))

        proj = self.root / "validator_proj"
        proj.mkdir()
        (proj / "main.py").write_text("print('hi')", encoding="utf-8")
        venv = create_mock_venv(proj, "venv", "3.11.5")

        self.assertTrue(has_pyvenv_cfg(venv))
        self.assertEqual(extract_python_version(venv), "3.11.5")
        self.assertEqual(os.path.normcase(infer_project_directory(venv) or ""), os.path.normcase(str(proj)))

        valid, _, reasons = validate_venv_path_for_deletion(venv)
        self.assertTrue(valid, reasons)

        # Parent project must fail deletion validation
        valid_parent, _, parent_reasons = validate_venv_path_for_deletion(proj)
        self.assertFalse(valid_parent)
        self.assertTrue(any("pyvenv.cfg" in r for r in parent_reasons))

        # Root drive must fail deletion validation
        valid_root, _, _ = validate_venv_path_for_deletion("C:\\")
        self.assertFalse(valid_root)

        size = calculate_directory_size(venv)
        self.assertGreater(size, 1000)
        self.assertIn("KB", format_bytes(size))


if __name__ == "__main__":
    unittest.main()
