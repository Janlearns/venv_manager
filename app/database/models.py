"""Data models for virtual environments, activity history, and process matches."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class EnvironmentStatus(str, Enum):
    """Lifecycle status of a tracked Python virtual environment."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    UNKNOWN = "UNKNOWN"
    KEEP = "KEEP"
    DELETED = "DELETED"


@dataclass
class VirtualEnvironment:
    """Represents a Python virtual environment stored in the SQLite registry."""

    id: str
    path: str
    name: str
    python_version: str = "Unknown"
    creation_date: Optional[str] = None
    last_detected_activity: Optional[str] = None
    last_active_timestamp: Optional[str] = None
    disk_usage_bytes: int = 0
    status: EnvironmentStatus = EnvironmentStatus.UNKNOWN
    project_directory: Optional[str] = None
    keep_protected: bool = False
    inactive_since: Optional[str] = None
    last_notified_at: Optional[str] = None
    first_seen_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class ActivityLogEntry:
    """Audit record for environment scans, status changes, notifications, and deletions."""

    id: Optional[int]
    environment_id: Optional[str]
    environment_path: str
    event_type: str
    details: str
    timestamp: str


@dataclass
class ProcessMatch:
    """Active OS process linked to a specific virtual environment."""

    pid: int
    name: str
    exe: str
    cmdline: str
    activity_type: str
    venv_path: str


@dataclass
class DeletionValidationResult:
    """Result of safety checks before deleting a virtual environment."""

    is_valid: bool
    normalized_path: str
    estimated_bytes: int = 0
    reasons: list[str] = field(default_factory=list)
    active_processes: list[ProcessMatch] = field(default_factory=list)


@dataclass
class DeletionResult:
    """Outcome of a safe deletion attempt."""

    success: bool
    path: str
    reclaimed_bytes: int = 0
    message: str = ""
    errors: list[str] = field(default_factory=list)


@dataclass
class StorageSummary:
    """Aggregated storage and environment health metrics."""

    total_environments: int = 0
    active_environments: int = 0
    inactive_environments: int = 0
    unknown_environments: int = 0
    kept_environments: int = 0
    total_storage_bytes: int = 0
    recoverable_storage_bytes: int = 0
    largest_environments: list[VirtualEnvironment] = field(default_factory=list)
