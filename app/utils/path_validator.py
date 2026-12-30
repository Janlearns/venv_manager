"""Path validation, Windows fixed-drive discovery, and symlink/system path guards."""

from __future__ import annotations

import ctypes
import os
import stat
from pathlib import Path
from typing import Optional

DRIVE_FIXED = 3

EXCLUDED_ROOT_FOLDERS: frozenset[str] = frozenset(
    {
        "windows",
        "$recycle.bin",
        "system volume information",
        "recovery",
        "perflogs",
        "$winreagent",
        "msocache",
        "config.msi",
        "programdata",
        "program files",
        "program files (x86)",
        "intel",
        "amd",
        "nvidia",
        "boot",
        "efi",
        "oneDriveTemp".lower(),
    }
)

EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        "windowsapps",
        "node_modules",
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        "winsxs",
        "servicing",
        "installer",
        "assembly",
        "system32",
        "syswow64",
    }
)

PROJECT_MARKER_FILES: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "requirements.txt",
        "setup.py",
        "setup.cfg",
        "pipfile",
        "poetry.lock",
        "manage.py",
        "main.py",
        "app.py",
        "readme.md",
        ".git",
        "package.json",
    }
)

GENERIC_VENV_CONTAINER_NAMES: frozenset[str] = frozenset(
    {
        "venvs",
        "virtualenvs",
        "envs",
        ".virtualenvs",
        "conda",
        "miniconda3",
        "anaconda3",
    }
)


def normalize_path(path: str | Path) -> str:
    """Return an absolute, normalized filesystem path without trailing slash (except drive root)."""
    raw = str(path).strip()
    if not raw:
        return ""
    return os.path.normpath(os.path.abspath(raw))


def is_same_or_subpath(child: str | Path, parent: str | Path) -> bool:
    """Return True if child is equal to parent or resides inside parent (case-insensitive on Windows)."""
    norm_child = normalize_path(child)
    norm_parent = normalize_path(parent)
    if not norm_child or not norm_parent:
        return False
    try:
        common = os.path.commonpath([os.path.normcase(norm_child), os.path.normcase(norm_parent)])
        return common == os.path.normcase(norm_parent)
    except ValueError:
        return False


def is_root_drive(path: str | Path) -> bool:
    """Return True if the path is a filesystem root or Windows drive root (e.g. C:\\)."""
    norm = normalize_path(path)
    if not norm:
        return True
    drive, tail = os.path.splitdrive(norm)
    return tail in ("", "\\", "/") or Path(norm).parent == Path(norm)


def is_reparse_point_or_symlink(path: str | Path) -> bool:
    """Return True if path is a symbolic link or Windows NTFS junction/reparse point."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        return bool(attrs & reparse_flag)
    except OSError:
        return False


def get_fixed_drives() -> list[str]:
    """Return all available Windows fixed drives (e.g. ['C:\\\\', 'D:\\\\'])."""
    if os.name != "nt":
        return ["/"]

    drives: list[str] = []
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx in range(26):
            if bitmask & (1 << idx):
                letter = chr(ord("A") + idx)
                root = f"{letter}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == DRIVE_FIXED:
                    if os.path.exists(root):
                        drives.append(root)
    except Exception:
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            root = f"{letter}:\\"
            if os.path.exists(root):
                drives.append(root)
    return drives


def is_protected_system_path(path: str | Path) -> bool:
    """Return True if path is a Windows system directory, drive root, or user home root."""
    norm = normalize_path(path)
    if not norm or is_root_drive(norm):
        return True

    lower_norm = os.path.normcase(norm)

    # Protect user profile root and system root directly
    protected_roots = []
    for env_key in ("SystemRoot", "WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "USERPROFILE"):
        val = os.environ.get(env_key)
        if val:
            protected_roots.append(os.path.normcase(normalize_path(val)))

    for root in protected_roots:
        if lower_norm == root:
            return True
        # Never allow deleting anything inside SystemRoot / Program Files / ProgramData
        if env_is_system_tree(root) and is_same_or_subpath(norm, root):
            return True

    parts = [p.lower() for p in Path(norm).parts]
    if len(parts) >= 2 and parts[1] in EXCLUDED_ROOT_FOLDERS:
        return True

    for part in parts:
        if part in ("$recycle.bin", "system volume information", "windowsapps"):
            return True

    return False


def env_is_system_tree(normcase_root: str) -> bool:
    """Check whether a protected env root represents a system directory tree (not USERPROFILE)."""
    user_profile = os.environ.get("USERPROFILE")
    if user_profile and normcase_root == os.path.normcase(normalize_path(user_profile)):
        return False
    return True


def should_skip_directory(
    dir_path: str | Path,
    dir_name: str,
    user_excluded_paths: Optional[list[str]] = None,
) -> bool:
    """Return True if the scanner should skip descending into dir_path."""
    lower_name = dir_name.lower()
    if lower_name in EXCLUDED_DIR_NAMES:
        return True

    norm = normalize_path(dir_path)
    parts = [p.lower() for p in Path(norm).parts]
    if len(parts) == 2 and parts[1] in EXCLUDED_ROOT_FOLDERS:
        return True

    # Skip WindowsApps and noisy OS cache folders when encountered during traversal
    lower_full = os.path.normcase(norm)
    if (
        lower_full.endswith("\\appdata\\local\\microsoft\\windowsapps")
        or lower_full.endswith("\\appdata\\local\\temp")
        or lower_full.endswith("\\appdata\\local\\packages")
        or lower_full.endswith("\\uv\\cache")
    ):
        return True

    if user_excluded_paths:
        for excluded in user_excluded_paths:
            if excluded and is_same_or_subpath(norm, excluded):
                return True

    if is_reparse_point_or_symlink(norm):
        return True

    return False


def has_pyvenv_cfg(path: str | Path) -> bool:
    """Return True if the directory directly contains a valid pyvenv.cfg file."""
    try:
        cfg = Path(normalize_path(path)) / "pyvenv.cfg"
        return cfg.is_file() and not is_reparse_point_or_symlink(cfg)
    except OSError:
        return False


def parse_pyvenv_cfg(venv_path: str | Path) -> dict[str, str]:
    """Read key-value metadata from pyvenv.cfg without modifying anything."""
    cfg_path = Path(normalize_path(venv_path)) / "pyvenv.cfg"
    data: dict[str, str] = {}
    try:
        with cfg_path.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                key, value = stripped.split("=", 1)
                data[key.strip().lower()] = value.strip()
    except OSError:
        pass
    return data


def extract_python_version(venv_path: str | Path) -> str:
    """Determine Python version string from pyvenv.cfg metadata."""
    cfg = parse_pyvenv_cfg(venv_path)
    for key in ("version", "version_info"):
        val = cfg.get(key)
        if val:
            return val.split()[0]
    home = cfg.get("home", "")
    if home:
        for token in Path(home).parts:
            low = token.lower()
            if low.startswith("python") and any(ch.isdigit() for ch in low):
                return token
    return "Unknown"


def infer_project_directory(venv_path: str | Path) -> Optional[str]:
    """Identify the parent project directory if the venv sits inside a recognizable project."""
    norm = Path(normalize_path(venv_path))
    parent = norm.parent
    if is_root_drive(parent):
        return None

    user_profile = os.environ.get("USERPROFILE")
    if user_profile and os.path.normcase(str(parent)) == os.path.normcase(normalize_path(user_profile)):
        return None

    if parent.name.lower() in GENERIC_VENV_CONTAINER_NAMES:
        return None

    try:
        with os.scandir(parent) as entries:
            for entry in entries:
                if entry.name.lower() in PROJECT_MARKER_FILES:
                    return str(parent)
    except OSError:
        return None

    # Common conventional venv names inside a project folder
    if norm.name.lower() in {"venv", ".venv", "env", ".env", "virtualenv"}:
        return str(parent)

    return None


def validate_venv_path_for_deletion(path: str | Path) -> tuple[bool, str, list[str]]:
    """Run strict static path safety checks before allowing deletion.

    Returns (is_valid, normalized_path, error_reasons).
    """
    reasons: list[str] = []
    if not path or not str(path).strip():
        return False, "", ["Path is empty."]

    norm = normalize_path(path)
    p = Path(norm)

    if is_root_drive(norm):
        reasons.append("Target path cannot be a root drive.")

    if is_protected_system_path(norm):
        reasons.append("Target path is a protected system or root directory.")

    if is_reparse_point_or_symlink(norm):
        reasons.append("Target path is a symbolic link or junction and cannot be recursively deleted.")

    if not p.exists():
        reasons.append("Target path does not exist.")
    elif not p.is_dir():
        reasons.append("Target path is not a directory.")
    elif not has_pyvenv_cfg(norm):
        reasons.append("Target folder does not contain pyvenv.cfg and is not a valid virtual environment.")

    return len(reasons) == 0, norm, reasons
