"""Safe virtual environment deletion service with strict multi-step validation."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Optional

from app.core.environment_registry import EnvironmentRegistry
from app.core.process_monitor import ProcessMonitor
from app.database.models import DeletionResult, DeletionValidationResult
from app.logger import get_logger
from app.utils.path_validator import (
    is_reparse_point_or_symlink,
    is_same_or_subpath,
    normalize_path,
    validate_venv_path_for_deletion,
)
from app.utils.storage_calculator import calculate_directory_size, format_bytes

logger = get_logger("safe_deletion")


def _make_writable(path: str) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def safe_rmtree_no_symlinks(target_root: str) -> list[str]:
    """Delete a validated directory tree without ever following symlinks or NTFS junctions.

    Returns a list of non-fatal error strings (empty if completely removed).
    """
    root = normalize_path(target_root)
    errors: list[str] = []

    if is_reparse_point_or_symlink(root):
        return ["Refused to recursively delete a symbolic link or junction root."]

    # Depth-first post-order traversal without following symlinks/junctions
    dirs_to_visit: list[tuple[str, bool]] = [(root, False)]

    while dirs_to_visit:
        current, expanded = dirs_to_visit.pop()
        if not is_same_or_subpath(current, root):
            errors.append(f"Blocked out-of-scope path: {current}")
            continue

        if expanded:
            try:
                os.rmdir(current)
            except PermissionError:
                _make_writable(current)
                try:
                    os.rmdir(current)
                except OSError as exc:
                    errors.append(f"Failed to remove directory {current}: {exc}")
            except OSError as exc:
                errors.append(f"Failed to remove directory {current}: {exc}")
            continue

        dirs_to_visit.append((current, True))
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    entry_path = normalize_path(entry.path)
                    if not is_same_or_subpath(entry_path, root):
                        errors.append(f"Blocked out-of-scope entry: {entry_path}")
                        continue

                    try:
                        # Handle symbolic links and NTFS junctions WITHOUT recursing into targets
                        if entry.is_symlink() or is_reparse_point_or_symlink(entry_path):
                            try:
                                os.unlink(entry_path)
                            except OSError:
                                # On Windows, directory junctions are removed via os.rmdir without touching target
                                os.rmdir(entry_path)
                            continue

                        if entry.is_dir(follow_symlinks=False):
                            dirs_to_visit.append((entry_path, False))
                        else:
                            try:
                                os.unlink(entry_path)
                            except PermissionError:
                                _make_writable(entry_path)
                                os.unlink(entry_path)
                    except OSError as exc:
                        errors.append(f"Failed to remove {entry_path}: {exc}")
        except OSError as exc:
            errors.append(f"Failed to scan {current}: {exc}")

    return errors


class SafeDeletionService:
    """Enforces every security and safety check required before deleting a virtual environment."""

    def __init__(
        self,
        registry: EnvironmentRegistry,
        process_monitor: ProcessMonitor,
    ) -> None:
        self.registry = registry
        self.process_monitor = process_monitor

    def validate_for_deletion(self, env_path: str) -> DeletionValidationResult:
        """Run all pre-deletion checks:
        1. Valid normalized path
        2. Directly contains pyvenv.cfg
        3. Not a root drive, system folder, or symlink/junction
        4. No live processes currently using the environment
        5. Compute estimated disk space to be freed
        """
        is_path_valid, norm_path, reasons = validate_venv_path_for_deletion(env_path)
        active_procs = []

        if norm_path and os.path.isdir(norm_path):
            active_procs = self.process_monitor.check_environment_active_processes(norm_path)
            if active_procs:
                proc_list = ", ".join(f"{p.name} (PID {p.pid})" for p in active_procs[:3])
                reasons.append(
                    f"Environment is currently in use by active process(es): {proc_list}."
                )

        estimated = calculate_directory_size(norm_path) if is_path_valid else 0

        return DeletionValidationResult(
            is_valid=(is_path_valid and len(active_procs) == 0),
            normalized_path=norm_path,
            estimated_bytes=estimated,
            reasons=reasons,
            active_processes=active_procs,
        )

    def delete_environment(
        self,
        env_path: str,
        confirmed: bool = False,
        env_id: Optional[str] = None,
    ) -> DeletionResult:
        """Safely delete a validated virtual environment after explicit user confirmation."""
        norm_path = normalize_path(env_path)
        env_record = (
            self.registry.get_environment(env_id)
            if env_id
            else self.registry.get_environment_by_path(norm_path)
        )
        record_id = env_record.id if env_record else env_id

        if not confirmed:
            msg = "Deletion aborted: explicit user confirmation is required."
            self.registry.record_activity(
                environment_path=norm_path,
                event_type="DELETE_BLOCKED",
                details=msg,
                environment_id=record_id,
            )
            return DeletionResult(success=False, path=norm_path, message=msg, errors=[msg])

        validation = self.validate_for_deletion(norm_path)
        if not validation.is_valid:
            reason_text = "; ".join(validation.reasons)
            self.registry.record_activity(
                environment_path=norm_path,
                event_type="DELETE_BLOCKED",
                details=f"Safe deletion blocked: {reason_text}",
                environment_id=record_id,
            )
            logger.warning("Blocked deletion of %s: %s", norm_path, reason_text)
            return DeletionResult(
                success=False,
                path=norm_path,
                message=reason_text,
                errors=validation.reasons,
            )

        reclaimed_estimate = validation.estimated_bytes
        errors = safe_rmtree_no_symlinks(validation.normalized_path)
        still_exists = Path(validation.normalized_path).exists()

        if errors or still_exists:
            detail = "; ".join(errors) if errors else "Directory could not be completely removed."
            self.registry.record_activity(
                environment_path=validation.normalized_path,
                event_type="DELETE_FAILED",
                details=detail,
                environment_id=record_id,
            )
            logger.error("Failed deleting %s: %s", validation.normalized_path, detail)
            return DeletionResult(
                success=False,
                path=validation.normalized_path,
                reclaimed_bytes=0,
                message=detail,
                errors=errors or [detail],
            )

        if record_id:
            self.registry.repo.mark_deleted(record_id)

        self.registry.record_activity(
            environment_path=validation.normalized_path,
            event_type="DELETED",
            details=(
                f"Safely deleted virtual environment after user confirmation. "
                f"Reclaimed approximately {format_bytes(reclaimed_estimate)}."
            ),
            environment_id=record_id,
        )
        logger.info(
            "Successfully deleted virtual environment %s (reclaimed %s)",
            validation.normalized_path,
            format_bytes(reclaimed_estimate),
        )
        return DeletionResult(
            success=True,
            path=validation.normalized_path,
            reclaimed_bytes=reclaimed_estimate,
            message=f"Deleted successfully. Reclaimed {format_bytes(reclaimed_estimate)}.",
        )
