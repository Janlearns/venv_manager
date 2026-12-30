"""Phase 2 unit tests: Process monitoring, inactive grace period, and watchdog observer."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.core.environment_registry import EnvironmentRegistry
from app.core.filesystem_watcher import VenvFilesystemWatcher
from app.core.process_monitor import ProcessMonitor, ProcessSnapshot
from app.core.scanner import EnvironmentScanner
from app.database.database import DatabaseManager
from app.database.models import EnvironmentStatus, VirtualEnvironment
from tests.test_phase1_scanner_registry import create_mock_venv


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


class TestPhase2ProcessMonitor(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.db_manager = DatabaseManager(self.root / "registry.db")
        self.registry = EnvironmentRegistry(self.db_manager)
        self.scanner = EnvironmentScanner(self.registry)
        self.clock = FakeClock(datetime(2026, 12, 30, 12, 0, 0, tzinfo=timezone.utc))

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_detects_python_jupyter_and_service_processes(self) -> None:
        proj = self.root / "ml_app"
        proj.mkdir()
        venv = create_mock_venv(proj, ".venv", "3.11.9")
        self.scanner.scan_paths(roots=[self.root])
        env = self.registry.get_environment_by_path(str(venv))
        assert env is not None

        snapshots = [
            ProcessSnapshot(
                pid=101,
                name="python.exe",
                exe=str(venv / "Scripts" / "python.exe"),
                cmdline=[str(venv / "Scripts" / "python.exe"), "-m", "ipykernel_launcher", "-f", "kernel.json"],
            ),
            ProcessSnapshot(
                pid=102,
                name="pythonw.exe",
                exe=str(venv / "Scripts" / "pythonw.exe"),
                cmdline=[str(venv / "Scripts" / "pythonw.exe"), "worker.py"],
            ),
        ]

        monitor = ProcessMonitor(
            self.registry,
            process_provider=lambda: snapshots,
            clock=self.clock.now,
        )
        res = monitor.run_cycle()
        self.assertEqual(len(res.active_matches[env.id]), 2)
        self.assertEqual(res.active_matches[env.id][0].activity_type, "Jupyter Kernel")
        self.assertEqual(res.active_matches[env.id][1].activity_type, "Background Python Process")

        updated = self.registry.get_environment(env.id)
        assert updated is not None
        self.assertEqual(updated.status, EnvironmentStatus.ACTIVE)

    def test_grace_period_then_recheck_triggers_inactive_notification(self) -> None:
        self.registry.set_setting("grace_period_seconds", "60")
        proj = self.root / "web_api"
        proj.mkdir()
        venv = create_mock_venv(proj, "venv", "3.11.9")
        self.scanner.scan_paths(roots=[self.root])
        env = self.registry.get_environment_by_path(str(venv))
        assert env is not None

        current_procs: list[ProcessSnapshot] = [
            ProcessSnapshot(
                pid=2222,
                name="python.exe",
                exe=str(venv / "Scripts" / "python.exe"),
                cmdline=[str(venv / "Scripts" / "python.exe"), "server.py"],
            )
        ]
        notified: list[VirtualEnvironment] = []

        monitor = ProcessMonitor(
            self.registry,
            process_provider=lambda: list(current_procs),
            clock=self.clock.now,
            on_inactive_detected=lambda e: notified.append(e),
        )

        # Cycle 1: Active
        monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.ACTIVE)

        # Process exits -> Cycle 2 starts grace period (still ACTIVE, no notification yet)
        current_procs.clear()
        self.clock.advance(10)
        monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.ACTIVE)
        self.assertEqual(len(notified), 0)

        # Still inside grace period (30s < 60s)
        self.clock.advance(30)
        monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.ACTIVE)
        self.assertEqual(len(notified), 0)

        # Grace period expired (total 65s >= 60s) -> recheck confirms 0 procs -> INACTIVE + notification
        self.clock.advance(35)
        res = monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.INACTIVE)
        self.assertEqual(len(res.newly_inactive_envs), 1)
        self.assertEqual(len(notified), 1)
        self.assertEqual(notified[0].id, env.id)

    def test_keep_protected_and_unknown_stay_safe(self) -> None:
        self.registry.set_setting("grace_period_seconds", "10")
        proj1 = self.root / "never_active"
        proj1.mkdir()
        venv1 = create_mock_venv(proj1, ".venv")

        proj2 = self.root / "kept_proj"
        proj2.mkdir()
        venv2 = create_mock_venv(proj2, ".venv")

        self.scanner.scan_paths(roots=[self.root])
        env1 = self.registry.get_environment_by_path(str(venv1))
        env2 = self.registry.get_environment_by_path(str(venv2))
        assert env1 and env2

        self.registry.mark_keep(env2.id, keep=True)
        notified: list[VirtualEnvironment] = []
        monitor = ProcessMonitor(
            self.registry,
            process_provider=lambda: [],
            clock=self.clock.now,
            on_inactive_detected=lambda e: notified.append(e),
        )

        monitor.run_cycle()
        self.clock.advance(120)
        monitor.run_cycle()

        # Never-active environment stays UNKNOWN, never falsely flagged UNUSED/INACTIVE
        self.assertEqual(self.registry.get_environment(env1.id).status, EnvironmentStatus.UNKNOWN)
        # Keep-protected environment stays KEEP
        self.assertEqual(self.registry.get_environment(env2.id).status, EnvironmentStatus.KEEP)
        self.assertEqual(len(notified), 0)

    def test_watchdog_detects_new_venv_creation(self) -> None:
        watch_root = self.root / "watched_projects"
        watch_root.mkdir()
        changed = []
        watcher = VenvFilesystemWatcher(
            self.registry,
            self.scanner,
            on_change=lambda: changed.append(True),
        )
        watcher.start([str(watch_root)])
        try:
            proj = watch_root / "fresh_proj"
            proj.mkdir()
            venv = create_mock_venv(proj, ".venv", "3.11.8")

            deadline = time.time() + 5.0
            while time.time() < deadline and not changed:
                time.sleep(0.1)

            found = self.registry.get_environment_by_path(str(venv))
            self.assertIsNotNone(found)
        finally:
            watcher.stop()

    def test_watcher_restart_does_not_deadlock(self) -> None:
        watcher = VenvFilesystemWatcher(self.registry, self.scanner)

        def start_twice() -> None:
            watcher.start([str(self.root)])
            watcher.start([str(self.root)])

        t = threading.Thread(target=start_twice, daemon=True)
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), "watcher.start() deadlocked on restart")
        watcher.stop()

    def test_activated_shell_registers_unknown_venv_and_keep_is_restored(self) -> None:
        venv = create_mock_venv(self.root, "venv")
        shell = ProcessSnapshot(pid=1, name="powershell.exe", exe="", cmdline=[], environ_venv=str(venv))
        procs = [shell]
        watcher = VenvFilesystemWatcher(self.registry, self.scanner)
        watcher._watched_dirs.add(os.path.normcase(self.root))
        monitor = ProcessMonitor(
            self.registry,
            process_provider=lambda: list(procs),
            clock=self.clock.now,
            on_unregistered_venv=watcher.handle_venv_created,
        )
        monitor.run_cycle()
        env = self.registry.get_environment_by_path(str(venv))
        assert env is not None
        self.assertEqual(env.status, EnvironmentStatus.ACTIVE)

        # A protected env goes back to KEEP, not stuck ACTIVE, once the shell closes
        self.registry.mark_keep(env.id)
        monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.ACTIVE)
        procs.clear()
        monitor.run_cycle()
        self.assertEqual(self.registry.get_environment(env.id).status, EnvironmentStatus.KEEP)

    def test_creating_a_venv_does_not_count_as_using_it(self) -> None:
        venv = create_mock_venv(self.root, "venv")
        self.scanner.scan_paths(roots=[self.root])
        exe = str(venv / "Scripts" / "python.exe")
        cmds = [["python", "-m", "venv", str(venv)], [exe, "-m", "ensurepip", "--upgrade"],
                [exe, "-c", 'import runpy\nrunpy.run_module("pip")']]
        procs = [ProcessSnapshot(pid=i, name="python.exe", exe=exe, cmdline=c) for i, c in enumerate(cmds)]
        monitor = ProcessMonitor(self.registry, process_provider=lambda: procs, clock=self.clock.now)
        self.assertEqual(monitor.run_cycle().newly_active_ids, [])

    def test_old_default_timings_are_migrated_once(self) -> None:
        conn = self.db_manager.connect()
        conn.execute("UPDATE settings SET value='300' WHERE key='grace_period_seconds'")
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
        conn.close()
        DatabaseManager(self.root / "registry.db")
        self.assertEqual(self.registry.get_grace_period_seconds(), 5)
        self.registry.set_setting("grace_period_seconds", "300")
        DatabaseManager(self.root / "registry.db")
        self.assertEqual(self.registry.get_grace_period_seconds(), 300)


if __name__ == "__main__":
    unittest.main()
