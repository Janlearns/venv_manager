"""Generate the Windows .ico asset and build dist/VenvManager.exe via PyInstaller."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent
ASSETS_DIR = ROOT / "assets"
ICO_PATH = ASSETS_DIR / "venv_manager.ico"


def generate_ico() -> Path:
    """Render a multi-size Windows .ico file from the app's geometric icon."""
    from PySide6.QtGui import QGuiApplication

    from app.ui.icons import render_app_pixmap

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app

    # Export high-res PNG and convert to multi-size .ico via Pillow if available, else Qt save
    png_path = ASSETS_DIR / "venv_manager_256.png"
    pixmap = render_app_pixmap(256)
    pixmap.save(str(png_path), "PNG")

    try:
        from PIL import Image

        img = Image.open(png_path)
        img.save(
            ICO_PATH,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    except Exception:
        pixmap.save(str(ICO_PATH), "ICO")

    return ICO_PATH


def build_executable() -> int:
    ico = generate_ico()
    spec_file = ROOT / "venv_manager.spec"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(spec_file),
    ]
    print(f"Generated icon: {ico}")
    print(f"Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(ROOT), check=False)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(build_executable())
