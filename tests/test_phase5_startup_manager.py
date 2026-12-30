"""Phase 5 unit tests: Windows Startup Manager and Single Instance Guard."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QCoreApplication

from app.core.startup_manager import WindowsStartupManager
from app.utils.single_instance import SingleInstanceGuard


class InMemoryRegistryBackend:
    """Isolated HKCU Run key double for deterministic testing."""

    def __init__(self, fail_writes: bool = False) -> None:
        self.store: dict[tuple[str, str], str] = {}
        self.fail_writes = fail_writes

    def get_value(self, subkey: str, name: str) -> Optional[str]:
        return self.store.get((subkey, name))

    def set_value(self, subkey: str, name: str, value: str) -> None:
        if self.fail_writes:
            raise PermissionError("Simulated HKCU policy restriction")
        self.store[(subkey, name)] = value

    def delete_value(self, subkey: str, name: str) -> None:
        self.store.pop((subkey, name), None)


class TestPhase5StartupAndSingleInstance(unittest.TestCase):
    def test_startup_manager_registry_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = InMemoryRegistryBackend()
            mgr = WindowsStartupManager(
                app_name="VenvManagerTest",
                entry_script=Path(r"D:\venv_manager\main.py"),
                registry_backend=backend,
                startup_folder=Path(tmp),
            )
            self.assertFalse(mgr.is_enabled())

            cmd = mgr.build_launch_command()
            self.assertIn("--background", cmd)
            self.assertIn("main.py", cmd)

            self.assertTrue(mgr.enable())
            self.assertTrue(mgr.is_enabled())
            self.assertEqual(mgr.get_registered_command(), cmd)

            self.assertTrue(mgr.disable())
            self.assertFalse(mgr.is_enabled())
            self.assertIsNone(mgr.get_registered_command())

    def test_startup_manager_folder_fallback_when_registry_restricted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = InMemoryRegistryBackend(fail_writes=True)
            mgr = WindowsStartupManager(
                app_name="VenvManagerFallbackTest",
                entry_script=Path(r"D:\venv_manager\main.py"),
                registry_backend=backend,
                startup_folder=Path(tmp),
            )
            self.assertFalse(mgr.is_enabled())
            self.assertTrue(mgr.enable())
            self.assertTrue(mgr.is_enabled())
            self.assertTrue(mgr.startup_script_path.is_file())
            self.assertIn("--background", mgr.startup_script_path.read_text(encoding="utf-8"))

            self.assertTrue(mgr.disable())
            self.assertFalse(mgr.is_enabled())
            self.assertFalse(mgr.startup_script_path.exists())

    def test_single_instance_prevents_second_instance(self) -> None:
        app = QCoreApplication.instance() or QCoreApplication([])
        _ = app
        guard1 = SingleInstanceGuard(
            server_name="VenvManager_Test_IPC_Unique_001",
            mutex_name="Local\\VenvManager_Test_Mutex_Unique_001",
        )
        guard2 = SingleInstanceGuard(
            server_name="VenvManager_Test_IPC_Unique_001",
            mutex_name="Local\\VenvManager_Test_Mutex_Unique_001",
        )
        try:
            self.assertTrue(guard1.try_acquire())
            self.assertTrue(guard1.is_primary)

            self.assertFalse(guard2.try_acquire())
            self.assertFalse(guard2.is_primary)
        finally:
            guard2.release()
            guard1.release()


if __name__ == "__main__":
    unittest.main()
