"""Background virtual environment scanner across all Windows fixed drives."""

from __future__ import annotations

import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from app.core.environment_registry import EnvironmentRegistry
from app.database.models import EnvironmentStatus, VirtualEnvironment
from app.logger import get_logger
from app.utils.path_validator import (
    extract_python_version,
    get_fixed_drives,
    has_pyvenv_cfg,
    infer_project_directory,
    normalize_path,
    should_skip_directory,
)
from app.utils.storage_calculator import calculate_directory_size

logger = get_logger("scanner")


@dataclass
class ScanReport:
    """Summary returned when a scan completes or is cancelled."""

    scanned_roots: list[str] = field(default_factory=list)
    directories_visited: int = 0
    found_environments: list[VirtualEnvironment] = field(default_factory=list)
    newly_registered: int = 0
    missing_removed: int = 0
    cancelled: bool = False
    errors: list[str] = field(default_factory=list)


class EnvironmentScanner:
    """Detects Python virtual environments by locating pyvenv.cfg safely across fixed drives."""

    def __init__(self, registry: EnvironmentRegistry) -> None:
        self.registry = registry
        self._cancel_event = threading.Event()
        self._scan_lock = threading.Lock()
        self._is_scanning = False

    @property
    def is_scanning(self) -> bool:
        return self._is_scanning

    def cancel(self) -> None:
        """Request cancellation of any active scan."""
        self._cancel_event.set()

    def build_environment_metadata(self, venv_path: str | Path) -> Optional[VirtualEnvironment]:
        """Inspect a directory containing pyvenv.cfg and construct a VirtualEnvironment record."""
        norm = normalize_path(venv_path)
        if not has_pyvenv_cfg(norm):
            return None

        p = Path(norm)
        creation_date: Optional[str] = None
        try:
            st = p.stat()
            ctime = getattr(st, "st_birthtime", st.st_ctime)
            creation_date = datetime.fromtimestamp(ctime, tz=timezone.utc).isoformat(timespec="seconds")
        except OSError:
            creation_date = None

        disk_bytes = calculate_directory_size(norm, cancel_check=self._cancel_event.is_set)
        return VirtualEnvironment(
            id=str(uuid.uuid4()),
            path=norm,
            name=p.name,
            python_version=extract_python_version(norm),
            creation_date=creation_date,
            disk_usage_bytes=disk_bytes,
            status=EnvironmentStatus.UNKNOWN,
            project_directory=infer_project_directory(norm),
        )

    def scan_paths(
        self,
        roots: Optional[list[str | Path]] = None,
        reconcile_missing: bool = True,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        found_callback: Optional[Callable[[VirtualEnvironment], None]] = None,
    ) -> ScanReport:
        """Scan specified root paths (or all fixed drives) for Python virtual environments.

        Guarantees each directory is visited at most once and never enters excluded system folders
        or already-detected virtual environments.
        """
        if not self._scan_lock.acquire(blocking=False):
            logger.warning("Scan requested while another scan is already running.")
            return ScanReport(errors=["A scan is already in progress."])

        self._is_scanning = True
        self._cancel_event.clear()
        report = ScanReport()

        try:
            target_roots = (
                [normalize_path(r) for r in roots if r]
                if roots is not None
                else get_fixed_drives()
            )
            report.scanned_roots = target_roots
            user_excluded = self.registry.get_excluded_paths()
            visited_dirs: set[str] = set()

            for root in target_roots:
                if self._cancel_event.is_set():
                    report.cancelled = True
                    break

                if not os.path.isdir(root):
                    continue

                stack = [root]
                while stack:
                    if self._cancel_event.is_set():
                        report.cancelled = True
                        break

                    current = stack.pop()
                    norm_current = os.path.normcase(normalize_path(current))
                    if norm_current in visited_dirs:
                        continue
                    visited_dirs.add(norm_current)
                    report.directories_visited += 1

                    if progress_callback and report.directories_visited % 50 == 0:
                        progress_callback(current, report.directories_visited, len(report.found_environments))

                    try:
                        entries = list(os.scandir(current))
                    except (PermissionError, OSError):
                        continue

                    has_cfg = False
                    subdirs: list[os.DirEntry] = []
                    for entry in entries:
                        try:
                            if entry.name.lower() == "pyvenv.cfg" and entry.is_file(follow_symlinks=False):
                                has_cfg = True
                            elif entry.is_dir(follow_symlinks=False) and not entry.is_symlink():
                                subdirs.append(entry)
                        except OSError:
                            continue

                    if has_cfg:
                        env_meta = self.build_environment_metadata(current)
                        if env_meta is not None:
                            saved, is_new = self.registry.register_discovered_environment(env_meta)
                            report.found_environments.append(saved)
                            if is_new:
                                report.newly_registered += 1
                            if found_callback:
                                found_callback(saved)
                            if progress_callback:
                                progress_callback(
                                    saved.path,
                                    report.directories_visited,
                                    len(report.found_environments),
                                )
                        # Do not descend inside a detected virtual environment
                        continue

                    for sub in subdirs:
                        if should_skip_directory(sub.path, sub.name, user_excluded):
                            continue
                        sub_key = os.path.normcase(normalize_path(sub.path))
                        if sub_key not in visited_dirs:
                            stack.append(sub.path)

            if reconcile_missing and not report.cancelled:
                removed = self.registry.reconcile_missing_environments(target_roots)
                report.missing_removed = len(removed)

            if progress_callback:
                progress_callback("Completed", report.directories_visited, len(report.found_environments))

            logger.info(
                "Scan finished: roots=%s visited=%d found=%d new=%d removed=%d cancelled=%s",
                report.scanned_roots,
                report.directories_visited,
                len(report.found_environments),
                report.newly_registered,
                report.missing_removed,
                report.cancelled,
            )
            return report
        finally:
            self._is_scanning = False
            self._scan_lock.release()

    def scan_incremental(
        self,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
        found_callback: Optional[Callable[[VirtualEnvironment], None]] = None,
    ) -> ScanReport:
        """Incrementally re-check known project parent directories and known venvs.

        Avoids expensive full-drive traversal when refreshing recently changed projects.
        """
        existing = self.registry.list_environments(include_deleted=False)
        candidate_roots: list[str] = []
        seen: set[str] = set()

        for env in existing:
            parent = env.project_directory or str(Path(env.path).parent)
            norm = os.path.normcase(normalize_path(parent))
            if norm not in seen and os.path.isdir(parent):
                seen.add(norm)
                candidate_roots.append(parent)

        if not candidate_roots:
            return self.scan_paths(
                roots=None,
                reconcile_missing=True,
                progress_callback=progress_callback,
                found_callback=found_callback,
            )

        return self.scan_paths(
            roots=candidate_roots,
            reconcile_missing=True,
            progress_callback=progress_callback,
            found_callback=found_callback,
        )
