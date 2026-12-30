"""Disk usage calculation without following symbolic links or junctions."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from app.utils.path_validator import is_reparse_point_or_symlink, normalize_path


def calculate_directory_size(
    path: str | Path,
    cancel_check: Optional[callable] = None,
) -> int:
    """Recursively compute total disk usage in bytes without following symlinks/junctions."""
    root = normalize_path(path)
    if not root or not os.path.isdir(root) or is_reparse_point_or_symlink(root):
        return 0

    total = 0
    stack = [root]
    while stack:
        if cancel_check and cancel_check():
            break
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not is_reparse_point_or_symlink(entry.path):
                                stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a clean human-readable string."""
    size = float(max(0, int(num_bytes)))
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"
