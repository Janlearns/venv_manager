"""Repository layer for CRUD access to environments, history, and settings."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.config import DEFAULT_SETTINGS
from app.database.database import DatabaseManager
from app.database.models import ActivityLogEntry, EnvironmentStatus, VirtualEnvironment


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class EnvironmentRepository:
    """Encapsulates all SQLite queries for virtual environments, history, and settings."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self.db = db_manager

    @staticmethod
    def _row_to_env(row) -> VirtualEnvironment:
        return VirtualEnvironment(
            id=row["id"],
            path=row["path"],
            name=row["name"],
            python_version=row["python_version"],
            creation_date=row["creation_date"],
            last_detected_activity=row["last_detected_activity"],
            last_active_timestamp=row["last_active_timestamp"],
            disk_usage_bytes=int(row["disk_usage_bytes"] or 0),
            status=EnvironmentStatus(row["status"]),
            project_directory=row["project_directory"],
            keep_protected=bool(row["keep_protected"]),
            inactive_since=row["inactive_since"],
            last_notified_at=row["last_notified_at"],
            first_seen_at=row["first_seen_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_activity(row) -> ActivityLogEntry:
        return ActivityLogEntry(
            id=row["id"],
            environment_id=row["environment_id"],
            environment_path=row["environment_path"],
            event_type=row["event_type"],
            details=row["details"],
            timestamp=row["timestamp"],
        )

    def upsert_environment(self, env: VirtualEnvironment) -> VirtualEnvironment:
        """Insert a new environment or update metadata of an existing one by path."""
        now = utc_now_iso()
        with self.db._lock:
            conn = self.db.connect()
            try:
                existing = conn.execute(
                    "SELECT * FROM environments WHERE LOWER(path) = LOWER(?)",
                    (env.path,),
                ).fetchone()

                if existing is None:
                    env_id = env.id or str(uuid.uuid4())
                    first_seen = env.first_seen_at or now
                    conn.execute(
                        """
                        INSERT INTO environments (
                            id, path, name, python_version, creation_date,
                            last_detected_activity, last_active_timestamp,
                            disk_usage_bytes, status, project_directory,
                            keep_protected, inactive_since, last_notified_at,
                            first_seen_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            env_id,
                            env.path,
                            env.name,
                            env.python_version,
                            env.creation_date,
                            env.last_detected_activity,
                            env.last_active_timestamp,
                            env.disk_usage_bytes,
                            env.status.value,
                            env.project_directory,
                            1 if env.keep_protected else 0,
                            env.inactive_since,
                            env.last_notified_at,
                            first_seen,
                            now,
                        ),
                    )
                    conn.commit()
                    row = conn.execute(
                        "SELECT * FROM environments WHERE id = ?", (env_id,)
                    ).fetchone()
                    return self._row_to_env(row)

                # Preserve user protection & active state if scan rediscovers an existing venv
                keep_protected = bool(existing["keep_protected"]) or env.keep_protected
                current_status = EnvironmentStatus(existing["status"])
                new_status = env.status
                if current_status == EnvironmentStatus.DELETED and env.status != EnvironmentStatus.DELETED:
                    new_status = env.status
                elif current_status in (
                    EnvironmentStatus.ACTIVE,
                    EnvironmentStatus.INACTIVE,
                    EnvironmentStatus.KEEP,
                ) and env.status == EnvironmentStatus.UNKNOWN:
                    new_status = current_status

                conn.execute(
                    """
                    UPDATE environments
                    SET name = ?,
                        python_version = ?,
                        creation_date = COALESCE(?, creation_date),
                        disk_usage_bytes = ?,
                        project_directory = COALESCE(?, project_directory),
                        status = ?,
                        keep_protected = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        env.name,
                        env.python_version,
                        env.creation_date,
                        env.disk_usage_bytes,
                        env.project_directory,
                        new_status.value,
                        1 if keep_protected else 0,
                        now,
                        existing["id"],
                    ),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM environments WHERE id = ?", (existing["id"],)
                ).fetchone()
                return self._row_to_env(row)
            finally:
                conn.close()

    def get_by_id(self, env_id: str) -> Optional[VirtualEnvironment]:
        with self.db._lock:
            conn = self.db.connect()
            try:
                row = conn.execute(
                    "SELECT * FROM environments WHERE id = ?", (env_id,)
                ).fetchone()
                return self._row_to_env(row) if row else None
            finally:
                conn.close()

    def get_by_path(self, path: str) -> Optional[VirtualEnvironment]:
        with self.db._lock:
            conn = self.db.connect()
            try:
                row = conn.execute(
                    "SELECT * FROM environments WHERE LOWER(path) = LOWER(?)", (path,)
                ).fetchone()
                return self._row_to_env(row) if row else None
            finally:
                conn.close()

    def list_environments(
        self,
        status: Optional[EnvironmentStatus] = None,
        include_deleted: bool = False,
        search: Optional[str] = None,
    ) -> list[VirtualEnvironment]:
        query = "SELECT * FROM environments WHERE 1=1"
        params: list[object] = []

        if status is not None:
            query += " AND status = ?"
            params.append(status.value)
        elif not include_deleted:
            query += " AND status != ?"
            params.append(EnvironmentStatus.DELETED.value)

        if search:
            pattern = f"%{search.strip()}%"
            query += " AND (name LIKE ? OR path LIKE ? OR python_version LIKE ? OR COALESCE(project_directory, '') LIKE ?)"
            params.extend([pattern, pattern, pattern, pattern])

        query += " ORDER BY disk_usage_bytes DESC, name ASC"

        with self.db._lock:
            conn = self.db.connect()
            try:
                rows = conn.execute(query, params).fetchall()
                return [self._row_to_env(r) for r in rows]
            finally:
                conn.close()

    def update_status(
        self,
        env_id: str,
        status: EnvironmentStatus,
        last_detected_activity: Optional[str] = None,
        last_active_timestamp: Optional[str] = None,
        inactive_since: Optional[str] = None,
        clear_inactive_since: bool = False,
        keep_protected: Optional[bool] = None,
        last_notified_at: Optional[str] = None,
    ) -> Optional[VirtualEnvironment]:
        now = utc_now_iso()
        with self.db._lock:
            conn = self.db.connect()
            try:
                existing = conn.execute(
                    "SELECT * FROM environments WHERE id = ?", (env_id,)
                ).fetchone()
                if not existing:
                    return None

                next_activity = (
                    last_detected_activity
                    if last_detected_activity is not None
                    else existing["last_detected_activity"]
                )
                next_active_ts = (
                    last_active_timestamp
                    if last_active_timestamp is not None
                    else existing["last_active_timestamp"]
                )
                if clear_inactive_since:
                    next_inactive_since = None
                elif inactive_since is not None:
                    next_inactive_since = inactive_since
                else:
                    next_inactive_since = existing["inactive_since"]

                next_keep = (
                    (1 if keep_protected else 0)
                    if keep_protected is not None
                    else existing["keep_protected"]
                )
                next_notified = (
                    last_notified_at
                    if last_notified_at is not None
                    else existing["last_notified_at"]
                )

                conn.execute(
                    """
                    UPDATE environments
                    SET status = ?,
                        last_detected_activity = ?,
                        last_active_timestamp = ?,
                        inactive_since = ?,
                        keep_protected = ?,
                        last_notified_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        status.value,
                        next_activity,
                        next_active_ts,
                        next_inactive_since,
                        next_keep,
                        next_notified,
                        now,
                        env_id,
                    ),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM environments WHERE id = ?", (env_id,)
                ).fetchone()
                return self._row_to_env(row)
            finally:
                conn.close()

    def update_disk_usage(self, env_id: str, disk_usage_bytes: int) -> None:
        now = utc_now_iso()
        with self.db._lock:
            conn = self.db.connect()
            try:
                conn.execute(
                    "UPDATE environments SET disk_usage_bytes = ?, updated_at = ? WHERE id = ?",
                    (disk_usage_bytes, now, env_id),
                )
                conn.commit()
            finally:
                conn.close()

    def mark_deleted(self, env_id: str) -> None:
        now = utc_now_iso()
        with self.db._lock:
            conn = self.db.connect()
            try:
                conn.execute(
                    """
                    UPDATE environments
                    SET status = ?,
                        disk_usage_bytes = 0,
                        inactive_since = NULL,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (EnvironmentStatus.DELETED.value, now, env_id),
                )
                conn.commit()
            finally:
                conn.close()

    def remove_missing_environment(self, env_id: str) -> None:
        """Delete a registry row for an environment removed externally."""
        with self.db._lock:
            conn = self.db.connect()
            try:
                conn.execute("DELETE FROM environments WHERE id = ?", (env_id,))
                conn.commit()
            finally:
                conn.close()

    def add_activity(
        self,
        environment_path: str,
        event_type: str,
        details: str = "",
        environment_id: Optional[str] = None,
    ) -> ActivityLogEntry:
        now = utc_now_iso()
        with self.db._lock:
            conn = self.db.connect()
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO activity_history (environment_id, environment_path, event_type, details, timestamp)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (environment_id, environment_path, event_type, details, now),
                )
                conn.commit()
                return ActivityLogEntry(
                    id=cursor.lastrowid,
                    environment_id=environment_id,
                    environment_path=environment_path,
                    event_type=event_type,
                    details=details,
                    timestamp=now,
                )
            finally:
                conn.close()

    def list_activity(
        self,
        limit: int = 200,
        event_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> list[ActivityLogEntry]:
        query = "SELECT * FROM activity_history WHERE 1=1"
        params: list[object] = []

        if event_type and event_type != "ALL":
            query += " AND event_type = ?"
            params.append(event_type)

        if search:
            pattern = f"%{search.strip()}%"
            query += " AND (environment_path LIKE ? OR details LIKE ? OR event_type LIKE ?)"
            params.extend([pattern, pattern, pattern])

        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self.db._lock:
            conn = self.db.connect()
            try:
                rows = conn.execute(query, params).fetchall()
                return [self._row_to_activity(r) for r in rows]
            finally:
                conn.close()

    def get_setting(self, key: str, default: Optional[str] = None) -> str:
        with self.db._lock:
            conn = self.db.connect()
            try:
                row = conn.execute(
                    "SELECT value FROM settings WHERE key = ?", (key,)
                ).fetchone()
                if row is not None:
                    return str(row["value"])
                if default is not None:
                    return default
                return DEFAULT_SETTINGS.get(key, "")
            finally:
                conn.close()

    def set_setting(self, key: str, value: str) -> None:
        with self.db._lock:
            conn = self.db.connect()
            try:
                conn.execute(
                    "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                    (key, str(value)),
                )
                conn.commit()
            finally:
                conn.close()

    def get_all_settings(self) -> dict[str, str]:
        result = dict(DEFAULT_SETTINGS)
        with self.db._lock:
            conn = self.db.connect()
            try:
                rows = conn.execute("SELECT key, value FROM settings").fetchall()
                for row in rows:
                    result[row["key"]] = str(row["value"])
            finally:
                conn.close()
        return result

    def get_excluded_paths(self) -> list[str]:
        raw = self.get_setting("excluded_paths", "[]")
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(p) for p in parsed if str(p).strip()]
        except json.JSONDecodeError:
            pass
        return []

    def set_excluded_paths(self, paths: list[str]) -> None:
        cleaned = [str(p).strip() for p in paths if str(p).strip()]
        self.set_setting("excluded_paths", json.dumps(cleaned))
