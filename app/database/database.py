"""SQLite connection manager, schema migration, and safe hot backup."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.config import DEFAULT_SETTINGS, get_backup_dir, get_database_path
from app.logger import get_logger

logger = get_logger("database")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS environments (
    id TEXT PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    python_version TEXT NOT NULL DEFAULT 'Unknown',
    creation_date TEXT,
    last_detected_activity TEXT,
    last_active_timestamp TEXT,
    disk_usage_bytes INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'UNKNOWN',
    project_directory TEXT,
    keep_protected INTEGER NOT NULL DEFAULT 0,
    inactive_since TEXT,
    last_notified_at TEXT,
    first_seen_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_environments_status ON environments(status);
CREATE INDEX IF NOT EXISTS idx_environments_path ON environments(path);

CREATE TABLE IF NOT EXISTS activity_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    environment_id TEXT,
    environment_path TEXT NOT NULL,
    event_type TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_activity_timestamp ON activity_history(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_activity_env_id ON activity_history(environment_id);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class DatabaseManager:
    """Thread-safe SQLite database manager with WAL mode and backup support."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path: Path = Path(db_path) if db_path is not None else get_database_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        """Create a configured SQLite connection."""
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def initialize(self) -> None:
        """Create tables and seed default settings if missing."""
        with self._lock:
            conn = self.connect()
            try:
                conn.executescript(SCHEMA_SQL)
                # One-time move of untouched old defaults to the realtime ones
                if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
                    conn.execute("UPDATE settings SET value = '5' WHERE key = 'grace_period_seconds' AND value = '300'")
                    conn.execute("UPDATE settings SET value = '2' WHERE key = 'monitor_interval_seconds' AND value = '15'")
                    conn.execute("PRAGMA user_version = 1")
                for key, value in DEFAULT_SETTINGS.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                        (key, value),
                    )
                conn.commit()
            finally:
                conn.close()
        logger.debug("Database initialized at %s", self.db_path)

    def backup_database(self, destination_path: Optional[Path] = None) -> Path:
        """Create a consistent SQLite hot backup and return the backup file path."""
        with self._lock:
            if destination_path is None:
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
                destination_path = get_backup_dir() / f"venv_registry_backup_{stamp}.db"
            else:
                destination_path = Path(destination_path)
            destination_path.parent.mkdir(parents=True, exist_ok=True)

            source_conn = self.connect()
            dest_conn = sqlite3.connect(str(destination_path))
            try:
                source_conn.backup(dest_conn)
            finally:
                dest_conn.close()
                source_conn.close()

        logger.info("Registry database backed up to %s", destination_path)
        return destination_path
