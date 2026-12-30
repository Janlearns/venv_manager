"""Process monitoring via psutil and grace-period inactive environment detection."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

import psutil

from app.core.environment_registry import EnvironmentRegistry
from app.database.models import EnvironmentStatus, ProcessMatch, VirtualEnvironment
from app.database.repository import utc_now_iso
from app.logger import get_logger
from app.utils.path_validator import has_pyvenv_cfg, is_same_or_subpath, normalize_path

logger = get_logger("process_monitor")

PYTHON_EXECUTABLE_NAMES: frozenset[str] = frozenset(
    {
        "python.exe",
        "pythonw.exe",
        "python3.exe",
        "python3.11.exe",
        "python3.12.exe",
        "python3.13.exe",
        "py.exe",
        "jupyter.exe",
        "jupyter-lab.exe",
        "jupyter-notebook.exe",
        "ipython.exe",
        "uvicorn.exe",
        "celery.exe",
        "pytest.exe",
        "flask.exe",
        "gunicorn.exe",
    }
)


# An activated venv lives in the shell's VIRTUAL_ENV even when no Python is running.
# shortcut: Git Bash keeps variables internal, so its idle activated venvs are not seen; add a shell hook if needed
SHELL_NAMES: frozenset[str] = frozenset({"cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe"})


@dataclass
class ProcessSnapshot:
    """Lightweight immutable snapshot of a running OS process."""

    pid: int
    name: str
    exe: str
    cmdline: list[str]
    environ_venv: str = ""
    username: str = ""


@dataclass
class MonitorCycleResult:
    """Outcome of a single process monitoring cycle."""

    active_matches: dict[str, list[ProcessMatch]] = field(default_factory=dict)
    newly_active_ids: list[str] = field(default_factory=list)
    newly_inactive_envs: list[VirtualEnvironment] = field(default_factory=list)
    access_denied_count: int = 0
    total_processes_inspected: int = 0
    skipped_duplicate_cycle: bool = False


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def classify_process_activity(proc: ProcessSnapshot) -> str:
    """Classify the kind of Python workload using a virtual environment."""
    name_low = (proc.name or "").lower()
    joined_cmd = " ".join(proc.cmdline).lower()

    if "ipykernel" in joined_cmd or "jupyter" in joined_cmd or "jupyter" in name_low:
        return "Jupyter Kernel"
    if "windowsservice" in joined_cmd or "pythonservice" in name_low or "nssm" in joined_cmd:
        return "Python Service"
    if "schtasks" in joined_cmd or "celery" in joined_cmd or "apscheduler" in joined_cmd:
        return "Scheduled / Worker Task"
    if name_low == "pythonw.exe":
        return "Background Python Process"
    if any(srv in joined_cmd for srv in ("uvicorn", "gunicorn", "flask", "manage.py runserver", "streamlit")):
        return "Python Server / App"
    if name_low in SHELL_NAMES:
        return "Terminal"
    return "Python Process"


def is_venv_creation(proc: ProcessSnapshot) -> bool:
    """Return True for `python -m venv` / virtualenv and the ensurepip processes they spawn."""
    cmd = " ".join(proc.cmdline).lower()
    return any(s in cmd for s in ("-m venv ", "-m virtualenv ", "-m ensurepip", 'run_module("pip"'))


class ProcessMonitor:
    """Detects live Python processes using registered venvs and tracks inactive transitions."""

    def __init__(
        self,
        registry: EnvironmentRegistry,
        process_provider: Optional[Callable[[], Iterable[ProcessSnapshot]]] = None,
        clock: Optional[Callable[[], datetime]] = None,
        on_inactive_detected: Optional[Callable[[VirtualEnvironment], None]] = None,
        on_unregistered_venv: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.registry = registry
        self._process_provider = process_provider or self._default_process_provider
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.on_inactive_detected = on_inactive_detected
        self.on_unregistered_venv = on_unregistered_venv
        self._cycle_lock = threading.Lock()
        self._last_matches: dict[str, list[ProcessMatch]] = {}
        self._last_access_denied = 0

    def _default_process_provider(self) -> list[ProcessSnapshot]:
        """Collect running processes safely using psutil."""
        snapshots: list[ProcessSnapshot] = []
        denied = 0
        for proc in psutil.process_iter(attrs=["pid", "name", "exe", "cmdline"]):
            try:
                info = proc.info
                pid = int(info.get("pid") or 0)
                name = str(info.get("name") or "")
                exe = str(info.get("exe") or "")
                raw_cmd = info.get("cmdline") or []
                cmdline = [str(arg) for arg in raw_cmd if arg is not None]

                # Only probe environ for Python-like processes and shells to keep overhead minimal
                environ_venv = ""
                name_low = name.lower()
                if (
                    name_low in PYTHON_EXECUTABLE_NAMES
                    or name_low in SHELL_NAMES
                    or name_low.startswith("python")
                    or "python" in exe.lower()
                ):
                    try:
                        env_map = proc.environ()
                        environ_venv = str(env_map.get("VIRTUAL_ENV") or "")
                    except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
                        pass

                snapshots.append(
                    ProcessSnapshot(
                        pid=pid,
                        name=name,
                        exe=exe,
                        cmdline=cmdline,
                        environ_venv=environ_venv,
                    )
                )
            except psutil.AccessDenied:
                denied += 1
                continue
            except (psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
                continue

        self._last_access_denied = denied
        return snapshots

    def find_processes_for_environments(
        self,
        environments: list[VirtualEnvironment],
        snapshots: Optional[list[ProcessSnapshot]] = None,
    ) -> dict[str, list[ProcessMatch]]:
        """Match running OS processes against a list of registered virtual environments."""
        if not environments:
            return {}

        proc_list = list(snapshots) if snapshots is not None else list(self._process_provider())
        matches: dict[str, list[ProcessMatch]] = {env.id: [] for env in environments}

        # Precompute normalized paths for fast case-insensitive matching
        env_index: list[tuple[VirtualEnvironment, str, str]] = []
        for env in environments:
            norm = normalize_path(env.path)
            norm_case = os.path.normcase(norm)
            env_index.append((env, norm, norm_case))

        for proc in proc_list:
            exe_norm = normalize_path(proc.exe) if proc.exe else ""
            env_venv_norm = normalize_path(proc.environ_venv) if proc.environ_venv else ""
            cmdline_str = " ".join(proc.cmdline)
            cmdline_low = os.path.normcase(cmdline_str)

            for env, norm_venv, norm_venv_case in env_index:
                matched = False

                # 1. Executable resides directly inside the venv (e.g. venv\Scripts\python.exe)
                if exe_norm and is_same_or_subpath(exe_norm, norm_venv):
                    matched = True

                # 2. VIRTUAL_ENV points to this venv
                if not matched and env_venv_norm and is_same_or_subpath(env_venv_norm, norm_venv):
                    matched = True

                # 3. Command-line invokes a script, kernel, or binary inside this venv
                if not matched and cmdline_low:
                    prefix_sep = norm_venv_case + os.sep
                    if prefix_sep in cmdline_low or (
                        norm_venv_case in cmdline_low
                        and (
                            "python" in (proc.name or "").lower()
                            or "ipykernel" in cmdline_low
                            or "jupyter" in cmdline_low
                        )
                    ):
                        matched = True

                if matched:
                    matches[env.id].append(
                        ProcessMatch(
                            pid=proc.pid,
                            name=proc.name or os.path.basename(exe_norm) or "python.exe",
                            exe=exe_norm,
                            cmdline=cmdline_str[:300],
                            activity_type=classify_process_activity(proc),
                            venv_path=env.path,
                        )
                    )

        return matches

    def check_environment_active_processes(self, env_path: str) -> list[ProcessMatch]:
        """Run an immediate point-in-time process check for a single virtual environment path."""
        norm = normalize_path(env_path)
        temp_env = VirtualEnvironment(id="__single__", path=norm, name=os.path.basename(norm))
        result = self.find_processes_for_environments([temp_env])
        return result.get("__single__", [])

    def get_cached_matches(self, env_id: str) -> list[ProcessMatch]:
        """Return the latest detected ProcessMatch entries for an environment."""
        return list(self._last_matches.get(env_id, []))

    def _register_unknown_venvs(self, snapshots: list[ProcessSnapshot]) -> None:
        """Register venvs in use that the filesystem watcher missed (e.g. created while the app was off)."""
        if self.on_unregistered_venv is None:
            return
        candidates = {normalize_path(s.environ_venv) for s in snapshots if s.environ_venv}
        candidates |= {
            os.path.dirname(os.path.dirname(normalize_path(s.exe)))
            for s in snapshots
            if s.exe and s.name.lower().startswith("python")
        }
        for path in candidates:
            known = self.registry.get_environment_by_path(path)
            if (known is None or known.status == EnvironmentStatus.DELETED) and has_pyvenv_cfg(path):
                self.on_unregistered_venv(path)

    def run_cycle(self) -> MonitorCycleResult:
        """Execute one full process inspection + grace-period inactive evaluation cycle.

        Uses a non-blocking lock to prevent duplicate overlapping monitor cycles.
        """
        if not self._cycle_lock.acquire(blocking=False):
            return MonitorCycleResult(skipped_duplicate_cycle=True)

        try:
            now = self._clock()
            now_iso = now.isoformat(timespec="seconds")
            grace_seconds = self.registry.get_grace_period_seconds()
            snapshots = list(self._process_provider())
            self._register_unknown_venvs(snapshots)
            # Deleting via Explorer only reports the top folder, so the watcher can miss it
            self.registry.reconcile_missing_environments()
            environments = self.registry.list_environments(include_deleted=False)
            # Creating a venv is not using it; otherwise every new venv is offered for deletion
            in_use = [s for s in snapshots if not is_venv_creation(s)]
            matches = self.find_processes_for_environments(environments, snapshots=in_use)
            self._last_matches = matches

            result = MonitorCycleResult(
                active_matches=matches,
                access_denied_count=self._last_access_denied,
                total_processes_inspected=len(snapshots),
            )

            # If process inspection could not read any process at all due to permissions,
            # do not mark any environment inactive.
            unreliable_inspection = len(snapshots) == 0 and self._last_access_denied > 0

            for env in environments:
                env_matches = matches.get(env.id, [])

                if env_matches:
                    primary = env_matches[0]
                    activity_desc = (
                        f"{primary.activity_type}: {primary.name} (PID {primary.pid})"
                        if len(env_matches) == 1
                        else f"{primary.activity_type}: {primary.name} (+{len(env_matches) - 1} more)"
                    )
                    was_active = env.status == EnvironmentStatus.ACTIVE
                    self.registry.repo.update_status(
                        env_id=env.id,
                        status=EnvironmentStatus.ACTIVE,
                        last_detected_activity=activity_desc,
                        last_active_timestamp=now_iso,
                        clear_inactive_since=True,
                    )
                    if not was_active:
                        result.newly_active_ids.append(env.id)
                        self.registry.record_activity(
                            environment_path=env.path,
                            event_type="BECAME_ACTIVE",
                            details=f"Detected {len(env_matches)} active process(es): {activity_desc}.",
                            environment_id=env.id,
                        )
                    continue

                # No matching processes found for this environment
                if unreliable_inspection:
                    if env.status != EnvironmentStatus.KEEP:
                        self.registry.repo.update_status(
                            env_id=env.id,
                            status=EnvironmentStatus.UNKNOWN,
                            clear_inactive_since=True,
                        )
                    continue

                if env.keep_protected or env.status == EnvironmentStatus.KEEP:
                    # Protected: no notification, but it must stop counting as in use
                    if env.status == EnvironmentStatus.ACTIVE:
                        self.registry.repo.update_status(env.id, EnvironmentStatus.KEEP)
                    continue

                if env.status == EnvironmentStatus.ACTIVE:
                    # Environment was previously active: start or evaluate grace period
                    inactive_start = _parse_iso(env.inactive_since)
                    if inactive_start is None:
                        self.registry.repo.update_status(
                            env_id=env.id,
                            status=EnvironmentStatus.ACTIVE,
                            inactive_since=now_iso,
                        )
                        logger.debug(
                            "Started %ds grace period for previously active venv: %s",
                            grace_seconds,
                            env.path,
                        )
                        continue

                    elapsed = (now - inactive_start).total_seconds()
                    if elapsed < grace_seconds:
                        continue

                    # Grace period elapsed -> perform explicit re-check before marking INACTIVE
                    recheck_matches = self.check_environment_active_processes(env.path)
                    if recheck_matches:
                        primary = recheck_matches[0]
                        self.registry.repo.update_status(
                            env_id=env.id,
                            status=EnvironmentStatus.ACTIVE,
                            last_detected_activity=f"{primary.activity_type}: {primary.name} (PID {primary.pid})",
                            last_active_timestamp=now_iso,
                            clear_inactive_since=True,
                        )
                        self._last_matches[env.id] = recheck_matches
                        continue

                    updated = self.registry.repo.update_status(
                        env_id=env.id,
                        status=EnvironmentStatus.INACTIVE,
                        last_notified_at=now_iso,
                    )
                    if updated is not None:
                        self.registry.record_activity(
                            environment_path=updated.path,
                            event_type="BECAME_INACTIVE",
                            details=(
                                f"No active Python processes detected after {grace_seconds}s grace period "
                                f"and re-verification."
                            ),
                            environment_id=updated.id,
                        )
                        result.newly_inactive_envs.append(updated)
                        if self.on_inactive_detected:
                            try:
                                self.on_inactive_detected(updated)
                            except Exception as exc:
                                logger.error("Error in on_inactive_detected callback: %s", exc)
                elif env.status == EnvironmentStatus.UNKNOWN:
                    # Per PRD: if usage cannot be determined (never seen active), remain UNKNOWN rather than UNUSED
                    continue

            return result
        finally:
            self._cycle_lock.release()
