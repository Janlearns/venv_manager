"""Windows Toast Notification engine with interactive Hapus / Biarkan buttons."""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlencode
from xml.sax.saxutils import escape as xml_escape

from app.config import APP_USER_MODEL_ID, DISPLAY_NAME
from app.database.models import VirtualEnvironment
from app.logger import get_logger
from app.utils.storage_calculator import format_bytes

logger = get_logger("notifications")

FALLBACK_POWERSHELL_AUMID = (
    "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
)


@dataclass
class NotificationPayload:
    """Structured content of an inactive environment notification."""

    env_id: str
    title: str
    message: str
    path: str
    size_label: str


def build_action_args(action: str, env_id: str) -> str:
    """Encode toast action button arguments into a query string."""
    return urlencode({"action": action, "env_id": env_id})


def parse_action_arguments(arguments: str) -> tuple[str, str]:
    """Parse toast activation arguments back into (action, env_id)."""
    parsed = parse_qs(arguments or "", keep_blank_values=False)
    action = (parsed.get("action") or ["review"])[0].strip().lower()
    env_id = (parsed.get("env_id") or [""])[0].strip()
    return action, env_id


def build_inactive_toast_xml(env: VirtualEnvironment) -> str:
    """Construct the toast shown when an environment is no longer in use."""
    title = "Venv sudah tidak dipakai"
    message = f"{Path(env.path).parent.name}\\{env.name}"
    size_str = format_bytes(env.disk_usage_bytes)
    path_line = f"Path: {env.path}"
    detail_line = f"Size: {size_str} | Python {env.python_version}"

    launch_args = xml_escape(build_action_args("review", env.id), {'"': "&quot;"})
    delete_args = xml_escape(build_action_args("delete", env.id), {'"': "&quot;"})

    return (
        f'<toast launch="{launch_args}" scenario="reminder">'
        f"  <visual>"
        f'    <binding template="ToastGeneric">'
        f"      <text>{xml_escape(title)}</text>"
        f"      <text>{xml_escape(message)}</text>"
        f"      <text>{xml_escape(path_line)}</text>"
        f"      <text>{xml_escape(detail_line)}</text>"
        f"    </binding>"
        f"  </visual>"
        f"  <actions>"
        f'    <action content="Hapus" arguments="{delete_args}" activationType="foreground" />'
        f'    <action content="Biarkan" arguments="dismiss" activationType="system" />'
        f"  </actions>"
        f"</toast>"
    )


def register_aumid_in_hkcu(
    aumid: str = APP_USER_MODEL_ID,
    display_name: str = DISPLAY_NAME,
    icon_path: Optional[str] = None,
) -> bool:
    """Register AppUserModelID under HKCU so Windows displays native interactive Toasts without admin rights."""
    if os.name != "nt":
        return False
    try:
        import winreg

        key_path = f"Software\\Classes\\AppUserModelId\\{aumid}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            if icon_path and os.path.exists(icon_path):
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon_path)
        return True
    except Exception as exc:
        logger.warning("Could not register AUMID in HKCU: %s", exc)
        return False


class WindowsNotificationService:
    """Dispatches interactive Windows Toast notifications and routes button actions."""

    def __init__(
        self,
        aumid: str = APP_USER_MODEL_ID,
        on_review: Optional[Callable[[str], None]] = None,
        on_delete: Optional[Callable[[str], None]] = None,
        fallback: Optional[Callable[[VirtualEnvironment], None]] = None,
        register_aumid: bool = True,
        icon_path: Optional[str] = None,
    ) -> None:
        self.aumid = aumid
        self.on_review = on_review
        self.on_delete = on_delete
        self.fallback = fallback
        # Keep strong references to active WinRT ToastNotification instances so callbacks stay alive
        self._active_toasts: deque[object] = deque(maxlen=50)
        self._aumid_registered = False

        if register_aumid:
            self._aumid_registered = register_aumid_in_hkcu(
                aumid=self.aumid,
                display_name=DISPLAY_NAME,
                icon_path=icon_path,
            )

    def dispatch_action(self, arguments: str) -> str:
        """Route a toast activation argument string to the matching action handler."""
        action, env_id = parse_action_arguments(arguments)
        logger.info("Toast action invoked: action=%s env_id=%s", action, env_id)

        if not env_id:
            return action

        if action == "review" and self.on_review:
            self.on_review(env_id)
        elif action == "delete" and self.on_delete:
            self.on_delete(env_id)
        elif self.on_review:
            self.on_review(env_id)

        return action

    def notify_inactive_environment(self, env: VirtualEnvironment) -> bool:
        """Display an interactive Windows Toast notification for an inactive environment."""
        xml_str = build_inactive_toast_xml(env)
        sent = self._show_winrt_toast(xml_str)
        if sent:
            logger.info("Windows Toast notification sent for %s", env.path)
            return True

        if self.fallback:
            self.fallback(env)
            logger.info("In-app notification sent for %s", env.path)
            return True
        return False

    def _show_winrt_toast(self, xml_str: str) -> bool:
        """Send a native WinRT Toast notification using winsdk and attach activated handler."""
        if os.name != "nt":
            return False
        try:
            import winsdk.windows.data.xml.dom as dom
            import winsdk.windows.ui.notifications as notifications

            xml_doc = dom.XmlDocument()
            xml_doc.load_xml(xml_str)
            toast = notifications.ToastNotification(xml_doc)

            def _on_activated(sender, event_args) -> None:
                try:
                    activated = notifications.ToastActivatedEventArgs._from(event_args)
                    args_str = activated.arguments
                except Exception:
                    args_str = getattr(event_args, "arguments", "")
                self.dispatch_action(str(args_str or ""))

            def _on_dismissed(sender, event_args) -> None:
                logger.debug("Windows Toast notification dismissed.")

            def _on_failed(sender, event_args) -> None:
                err = getattr(event_args, "error_code", "unknown")
                logger.warning("Windows Toast failed with error_code=%s", err)

            toast.add_activated(_on_activated)
            toast.add_dismissed(_on_dismissed)
            toast.add_failed(_on_failed)
            self._active_toasts.append(toast)

            notifier_id = self.aumid if self._aumid_registered else FALLBACK_POWERSHELL_AUMID
            try:
                notifier = notifications.ToastNotificationManager.create_toast_notifier(notifier_id)
                # With notifications switched off in Windows, show() succeeds but nothing appears
                if notifier.setting != notifications.NotificationSetting.ENABLED:
                    logger.info("Windows notifications are disabled (%s).", notifier.setting)
                    return False
                notifier.show(toast)
                return True
            except Exception as primary_exc:
                logger.warning("Primary AUMID toast failed (%s); retrying with fallback AUMID.", primary_exc)
                notifier = notifications.ToastNotificationManager.create_toast_notifier(
                    FALLBACK_POWERSHELL_AUMID
                )
                notifier.show(toast)
                return True
        except Exception as exc:
            logger.warning("WinRT Toast dispatch unavailable: %s", exc)
            return False
