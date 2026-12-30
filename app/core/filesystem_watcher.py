"""Watchdog filesystem observer that registers venvs created anywhere on the fixed drives."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from app.core.environment_registry import EnvironmentRegistry
from app.core.scanner import EnvironmentScanner
from app.logger import get_logger
from app.utils.path_validator import (
    get_fixed_drives,
    has_pyvenv_cfg,
    normalize_path,
    should_skip_directory,
)

logger = get_logger("filesystem_watcher")


class _PyVenvEventHandler(FileSystemEventHandler):
    """Reacts to pyvenv.cfg creation or deletion inside watched project roots."""

    def __init__(
        self,
        on_venv_created: Callable[[str], None],
        on_venv_removed: Callable[[str], None],
    ) -> None:
        super().__init__()
        self._on_venv_created = on_venv_created
        self._on_venv_removed = on_venv_removed

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        if os.path.basename(event.src_path).lower() == "pyvenv.cfg":
            venv_dir = normalize_path(os.path.dirname(event.src_path))
            self._run(self._on_venv_created, venv_dir)

    # pyvenv.cfg is created empty first; its version line only arrives with the write
    on_modified = on_created

    def on_deleted(self, event: FileSystemEvent) -> None:
        if os.path.basename(event.src_path).lower() == "pyvenv.cfg":
            venv_dir = normalize_path(os.path.dirname(event.src_path))
            self._run(self._on_venv_removed, venv_dir)

    @staticmethod
    def _run(callback: Callable[[str], None], venv_dir: str) -> None:
        # An exception escaping a handler would end the observer thread for good
        try:
            callback(venv_dir)
        except Exception:
            logger.exception("Failed handling pyvenv.cfg change in %s", venv_dir)


class VenvFilesystemWatcher:
    """Watches every fixed drive for pyvenv.cfg being created or removed."""

    def __init__(
        self,
        registry: EnvironmentRegistry,
        scanner: EnvironmentScanner,
        on_change: Optional[Callable[[], None]] = None,
    ) -> None:
        self.registry = registry
        self.scanner = scanner
        self.on_change = on_change
        self._observer: Optional[Observer] = None
        self._watched_dirs: set[str] = set()
        self._lock = threading.RLock()  # start() calls stop() while holding it

    def start(self, watch_dirs: Optional[list[str]] = None) -> None:
        """Start observing the given directories (default: all fixed drives)."""
        with self._lock:
            if self._observer is not None:
                self.stop()

            targets = watch_dirs if watch_dirs is not None else get_fixed_drives()
            if not targets:
                return

            observer = Observer()
            observer.daemon = True
            # Started first so a drive that cannot be watched fails alone in the loop below
            observer.start()
            self._observer = observer
            handler = _PyVenvEventHandler(
                on_venv_created=self.handle_venv_created,
                on_venv_removed=self._handle_venv_removed,
            )

            scheduled = 0
            for path in targets:
                norm = normalize_path(path)
                if not norm or not os.path.isdir(norm):
                    continue
                try:
                    observer.schedule(handler, norm, recursive=True)
                    self._watched_dirs.add(os.path.normcase(norm))
                    scheduled += 1
                except OSError as exc:
                    logger.warning("Skipping watch on %s: %s", norm, exc)

            logger.info("Filesystem watcher started on %d directories.", scheduled)

    def stop(self) -> None:
        """Stop the watchdog observer cleanly."""
        with self._lock:
            if self._observer is not None:
                try:
                    self._observer.stop()
                    self._observer.join(timeout=3.0)
                except Exception as exc:
                    logger.debug("Error stopping filesystem watcher: %s", exc)
                finally:
                    self._observer = None
                    self._watched_dirs.clear()

    def _is_excluded(self, venv_dir: str) -> bool:
        """Apply the scanner's skip rules to every folder between the watched root and the venv."""
        excluded = self.registry.get_excluded_paths()
        current = Path(venv_dir)
        while os.path.normcase(current) not in self._watched_dirs and current != current.parent:
            if should_skip_directory(current, current.name, excluded):
                return True
            current = current.parent
        return False

    def handle_venv_created(self, venv_dir: str) -> None:
        if has_pyvenv_cfg(venv_dir) and not self._is_excluded(venv_dir):
            meta = self.scanner.build_environment_metadata(venv_dir)
            if meta is not None:
                self.registry.register_discovered_environment(meta)
                if self.on_change:
                    self.on_change()

    def _handle_venv_removed(self, venv_dir: str) -> None:
        existing = self.registry.get_environment_by_path(venv_dir)
        if existing and not has_pyvenv_cfg(venv_dir):
            self.registry.repo.mark_deleted(existing.id)
            self.registry.record_activity(
                environment_path=existing.path,
                event_type="MISSING_ON_DISK",
                details="Detected pyvenv.cfg removal via filesystem watcher.",
                environment_id=existing.id,
            )
            if self.on_change:
                self.on_change()
