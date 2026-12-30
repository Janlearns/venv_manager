"""Application configuration and AppData path management."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "VenvManager"
DISPLAY_NAME = "Venv Manager"
APP_USER_MODEL_ID = "VenvManager.WindowsGuardian.1"
SINGLE_INSTANCE_KEY = "VenvManager_SingleInstance_IPC_v1"
MUTEX_NAME = "Global\\VenvManager_SingleInstance_Mutex_v1"

DEFAULT_SETTINGS: dict[str, str] = {
    "grace_period_seconds": "5",
    "monitor_interval_seconds": "2",
    "scan_interval_minutes": "60",
    "notifications_enabled": "true",
    "theme": "dark",
    "excluded_paths": "[]",
}


def get_app_data_dir() -> Path:
    """Return the user AppData directory for Venv Manager, creating it if needed."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / APP_NAME
    else:
        base = Path.home() / "AppData" / "Roaming" / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_database_path() -> Path:
    """Return the default SQLite registry path inside user AppData."""
    return get_app_data_dir() / "venv_registry.db"


def get_log_dir() -> Path:
    """Return the log directory inside user AppData."""
    log_dir = get_app_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir


def get_backup_dir() -> Path:
    """Return the default database backup directory inside user AppData."""
    backup_dir = get_app_data_dir() / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir
