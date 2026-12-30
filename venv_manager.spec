# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for Venv Manager (Windows desktop executable)."""

from pathlib import Path

project_root = Path(SPECPATH)
ico_file = project_root / "assets" / "venv_manager.ico"

hidden_imports = [
    "winsdk.windows.ui.notifications",
    "winsdk.windows.data.xml.dom",
    "watchdog.observers.read_directory_changes",
    "watchdog.observers.winapi",
    "PySide6.QtNetwork",
]

a = Analysis(
    [str(project_root / "main.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[],
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "numpy", "torch", "cv2"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="VenvManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ico_file) if ico_file.exists() else None,
)
