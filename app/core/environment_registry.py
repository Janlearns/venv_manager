"""High-level SQLite virtual environment registry service."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from app.database.database import DatabaseManager
from app.database.models import ActivityLogEntry, EnvironmentStatus, VirtualEnvironment
from app.database.repository import EnvironmentRepository
from app.logger import get_logger
from app.utils.path_validator import has_pyvenv_cfg, normalize_path

logger = get_logger("registry")


class EnvironmentRegistry:
    """Coordinates persistence, reconciliation, settings, and backups for virtual environments."""

    def __init__(self, db_manager: Optional[DatabaseManager] = None) -> None:
        self.db_manager = db_manager or DatabaseManager()
        self.repo = EnvironmentRepository(self.db_manager)

    def register_discovered_environment(self, env: VirtualEnvironment) -> tuple[VirtualEnvironment, bool]:
        """Store or refresh a scanned virtual environment. Returns (saved_env, is_new)."""
        env.path = normalize_path(env.path)
        existing = self.repo.get_by_path(env.path)
        is_new = existing is None
        saved = self.repo.upsert_environment(env)
        if is_new:
            self.repo.add_activity(
                environment_path=saved.path,
                event_type="SCAN_FOUND",
                details=f"Discovered Python {saved.python_version} virtual environment ({saved.disk_usage_bytes} bytes).",
                environment_id=saved.id,
            )
            logger.info("Registered new virtual environment: %s", saved.path)
        return saved, is_new

    def reconcile_missing_environments(self, scanned_roots: Optional[list[str]] = None) -> list[VirtualEnvironment]:
        """Mark or prune environments that no longer exist on disk under the scanned roots."""
        removed: list[VirtualEnvironment] = []
        current_envs = self.repo.list_environments(include_deleted=False)
        norm_roots = [normalize_path(r) for r in (scanned_roots or []) if r]

        for env in current_envs:
            if norm_roots:
                in_scope = any(
                    env.path.lower().startswith(root.lower())
                    for root in norm_roots
                )
                if not in_scope:
                    continue
            # A locked or disconnected drive does not mean its environments were deleted
            if not os.path.exists(os.path.splitdrive(env.path)[0] + os.sep):
                continue
            if not has_pyvenv_cfg(env.path):
                self.repo.mark_deleted(env.id)
                self.repo.add_activity(
                    environment_path=env.path,
                    event_type="MISSING_ON_DISK",
                    details="Virtual environment was no longer found on disk during scan.",
                    environment_id=env.id,
                )
                removed.append(env)
                logger.info("Marked missing environment as DELETED: %s", env.path)
        return removed

    def get_environment(self, env_id: str) -> Optional[VirtualEnvironment]:
        return self.repo.get_by_id(env_id)

    def get_environment_by_path(self, path: str) -> Optional[VirtualEnvironment]:
        return self.repo.get_by_path(normalize_path(path))

    def list_environments(
        self,
        status: Optional[EnvironmentStatus] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
    ) -> list[VirtualEnvironment]:
        return self.repo.list_environments(
            status=status,
            include_deleted=include_deleted,
            search=search,
        )

    def mark_keep(self, env_id: str, keep: bool = True) -> Optional[VirtualEnvironment]:
        """Protect or unprotect an environment from inactive notifications."""
        env = self.repo.get_by_id(env_id)
        if not env:
            return None
        new_status = EnvironmentStatus.KEEP if keep else EnvironmentStatus.UNKNOWN
        updated = self.repo.update_status(
            env_id=env_id,
            status=new_status,
            keep_protected=keep,
            clear_inactive_since=True,
        )
        self.repo.add_activity(
            environment_path=env.path,
            event_type="USER_KEEP" if keep else "USER_UNKEEP",
            details=(
                "User marked environment as Keep (protected from inactive alerts)."
                if keep
                else "User removed Keep protection from environment."
            ),
            environment_id=env_id,
        )
        return updated

    def record_activity(
        self,
        environment_path: str,
        event_type: str,
        details: str = "",
        environment_id: Optional[str] = None,
    ) -> ActivityLogEntry:
        return self.repo.add_activity(
            environment_path=environment_path,
            event_type=event_type,
            details=details,
            environment_id=environment_id,
        )

    def list_activity(
        self,
        limit: int = 200,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list[ActivityLogEntry]:
        return self.repo.list_activity(limit=limit, event_type=event_type, search=search)

    def get_setting(self, key: str, default: Optional[str] = None) -> str:
        return self.repo.get_setting(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self.repo.set_setting(key, value)

    def get_all_settings(self) -> dict[str, str]:
        return self.repo.get_all_settings()

    def get_grace_period_seconds(self) -> int:
        try:
            return max(5, int(self.repo.get_setting("grace_period_seconds", "5")))
        except ValueError:
            return 5

    def get_monitor_interval_seconds(self) -> int:
        try:
            return max(2, int(self.repo.get_setting("monitor_interval_seconds", "2")))
        except ValueError:
            return 2

    def get_scan_interval_minutes(self) -> int:
        try:
            return max(5, int(self.repo.get_setting("scan_interval_minutes", "60")))
        except ValueError:
            return 60

    def get_notifications_enabled(self) -> bool:
        return self.repo.get_setting("notifications_enabled", "true").lower() in ("true", "1", "yes")

    def get_excluded_paths(self) -> list[str]:
        return self.repo.get_excluded_paths()

    def set_excluded_paths(self, paths: list[str]) -> None:
        self.repo.set_excluded_paths(paths)

    def backup_database(self, destination_path: Optional[Path] = None) -> Path:
        backup_path = self.db_manager.backup_database(destination_path)
        self.repo.add_activity(
            environment_path=str(backup_path),
            event_type="BACKUP_CREATED",
            details=f"Registry database backed up to {backup_path}.",
        )
        return backup_path
