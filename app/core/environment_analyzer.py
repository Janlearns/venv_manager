"""Storage analyzer and virtual environment metrics aggregator."""

from __future__ import annotations

import os
from collections import defaultdict

from app.core.environment_registry import EnvironmentRegistry
from app.database.models import EnvironmentStatus, StorageSummary, VirtualEnvironment


class EnvironmentAnalyzer:
    """Computes disk consumption, recoverable space, drive breakdown, and largest venvs."""

    def __init__(self, registry: EnvironmentRegistry) -> None:
        self.registry = registry

    def analyze(self, top_n: int = 10) -> StorageSummary:
        """Compute full storage and lifecycle metrics across all non-deleted environments."""
        envs = self.registry.list_environments(include_deleted=False)
        summary = StorageSummary(total_environments=len(envs))

        for env in envs:
            summary.total_storage_bytes += max(0, env.disk_usage_bytes)
            if env.status == EnvironmentStatus.ACTIVE:
                summary.active_environments += 1
            elif env.status == EnvironmentStatus.INACTIVE:
                summary.inactive_environments += 1
                summary.recoverable_storage_bytes += max(0, env.disk_usage_bytes)
            elif env.status == EnvironmentStatus.KEEP:
                summary.kept_environments += 1
            else:
                summary.unknown_environments += 1

        sorted_envs = sorted(envs, key=lambda e: e.disk_usage_bytes, reverse=True)
        summary.largest_environments = sorted_envs[:top_n] if top_n > 0 else sorted_envs
        return summary

    def storage_by_drive(self) -> list[tuple[str, int, int]]:
        """Return [(drive_label, env_count, total_bytes)] sorted by total_bytes descending."""
        envs = self.registry.list_environments(include_deleted=False)
        drive_bytes: dict[str, int] = defaultdict(int)
        drive_counts: dict[str, int] = defaultdict(int)

        for env in envs:
            drive, _ = os.path.splitdrive(env.path)
            label = (drive.upper() + "\\") if drive else "Other"
            drive_bytes[label] += max(0, env.disk_usage_bytes)
            drive_counts[label] += 1

        rows = [(drv, drive_counts[drv], total) for drv, total in drive_bytes.items()]
        rows.sort(key=lambda item: item[2], reverse=True)
        return rows

    def get_recoverable_environments(self) -> list[VirtualEnvironment]:
        """Return INACTIVE environments ordered by disk usage descending."""
        envs = self.registry.list_environments(status=EnvironmentStatus.INACTIVE)
        return sorted(envs, key=lambda e: e.disk_usage_bytes, reverse=True)
