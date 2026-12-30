"""Windows Startup manager supporting HKCU Run Registry Key with Startup Folder fallback."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional, Protocol

from app.config import APP_NAME
from app.logger import get_logger

logger = get_logger("startup_manager")

DEFAULT_RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class RegistryBackend(Protocol):
    """Protocol for registry read/write operations to support isolated unit testing."""

    def get_value(self, subkey: str, name: str) -> Optional[str]:
        ...

    def set_value(self, subkey: str, name: str, value: str) -> None:
        ...

    def delete_value(self, subkey: str, name: str) -> None:
        ...


class WinRegBackend:
    """Default Windows HKCU registry implementation via stdlib winreg."""

    def get_value(self, subkey: str, name: str) -> Optional[str]:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return str(value)
        except FileNotFoundError:
            return None

    def set_value(self, subkey: str, name: str, value: str) -> None:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete_value(self, subkey: str, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE
            ) as key:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass


def get_windows_startup_folder() -> Path:
    """Return the current user's Windows Startup folder path."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


class WindowsStartupManager:
    """Safely manages auto-start with Windows via HKCU Run key (primary) or Startup Folder (fallback)."""

    def __init__(
        self,
        app_name: str = APP_NAME,
        entry_script: Optional[Path] = None,
        registry_subkey: str = DEFAULT_RUN_SUBKEY,
        registry_backend: Optional[RegistryBackend] = None,
        startup_folder: Optional[Path] = None,
    ) -> None:
        self.app_name = app_name
        self.entry_script = entry_script
        self.registry_subkey = registry_subkey
        self._registry: RegistryBackend = registry_backend or WinRegBackend()
        self._startup_folder = startup_folder or get_windows_startup_folder()

    @property
    def startup_script_path(self) -> Path:
        return self._startup_folder / f"{self.app_name}.vbs"

    def build_launch_command(self) -> str:
        """Build the startup command line that launches Venv Manager silently in the tray."""
        if getattr(sys, "frozen", False):
            exe_path = Path(sys.executable).resolve()
            return f'"{exe_path}" --background'

        python_exe = Path(sys.executable).resolve()
        pythonw_exe = python_exe.with_name("pythonw.exe")
        launcher = pythonw_exe if pythonw_exe.exists() else python_exe
        script_path = (
            self.entry_script.resolve()
            if self.entry_script is not None
            else (Path(__file__).resolve().parents[2] / "main.py")
        )
        return f'"{launcher}" "{script_path}" --background'

    def get_registered_command(self) -> Optional[str]:
        """Return the active startup command from Registry Run Key or Startup Folder."""
        if os.name == "nt":
            try:
                val = self._registry.get_value(self.registry_subkey, self.app_name)
                if val and val.strip():
                    return val
            except OSError as exc:
                logger.debug("Could not read startup registry key: %s", exc)

        if self.startup_script_path.is_file():
            try:
                content = self.startup_script_path.read_text(encoding="utf-8", errors="ignore")
                return content.strip()
            except OSError:
                return str(self.startup_script_path)
        return None

    def is_enabled(self) -> bool:
        """Return True if Venv Manager is currently configured to start with Windows."""
        cmd = self.get_registered_command()
        return bool(cmd and cmd.strip())

    def enable(self, command: Optional[str] = None) -> bool:
        """Enable Start with Windows via HKCU Run key, falling back to Startup Folder if restricted."""
        launch_cmd = command or self.build_launch_command()

        if os.name == "nt":
            try:
                self._registry.set_value(self.registry_subkey, self.app_name, launch_cmd)
                # Remove fallback script if registry succeeded so app only launches once
                self._remove_startup_script()
                logger.info("Enabled Windows startup via HKCU Run key: %s", launch_cmd)
                return True
            except OSError as exc:
                logger.warning("HKCU Run key unavailable (%s); trying Startup Folder fallback.", exc)

        # Fallback: create silent VBScript launcher in Windows Startup folder
        try:
            self._startup_folder.mkdir(parents=True, exist_ok=True)
            escaped = launch_cmd.replace('"', '""')
            vbs_content = (
                'Set WshShell = CreateObject("WScript.Shell")\n'
                f'WshShell.Run "{escaped}", 0, False\n'
            )
            self.startup_script_path.write_text(vbs_content, encoding="utf-8")
            logger.info("Enabled Windows startup via Startup Folder: %s", self.startup_script_path)
            return True
        except OSError as exc:
            logger.error("Failed enabling Windows startup via Startup Folder: %s", exc)
            return False

    def disable(self) -> bool:
        """Disable Start with Windows from both HKCU Run key and Startup Folder."""
        registry_ok = True
        if os.name == "nt":
            try:
                self._registry.delete_value(self.registry_subkey, self.app_name)
            except OSError as exc:
                logger.debug("Could not delete HKCU Run key value: %s", exc)
                registry_ok = False

        script_ok = self._remove_startup_script()
        success = registry_ok or script_ok
        if success:
            logger.info("Disabled Windows startup.")
        return success

    def set_enabled(self, enabled: bool) -> bool:
        """Enable or disable Start with Windows."""
        return self.enable() if enabled else self.disable()

    def _remove_startup_script(self) -> bool:
        try:
            if self.startup_script_path.exists():
                self.startup_script_path.unlink()
            return True
        except OSError as exc:
            logger.warning("Could not remove startup folder script: %s", exc)
            return False
