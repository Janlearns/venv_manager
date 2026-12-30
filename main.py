"""Entry point for Venv Manager - Windows Virtual Environment Guardian."""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from app import __app_name__
from app.core.controller import ApplicationController
from app.logger import get_logger, setup_logging
from app.ui.dashboard import DashboardWindow
from app.ui.icons import create_app_icon, ensure_app_icon_file
from app.ui.system_tray import VenvSystemTray
from app.ui.theme import build_stylesheet
from app.utils.single_instance import SingleInstanceGuard


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Venv Manager - Windows Virtual Environment Guardian")
    parser.add_argument(
        "--background",
        action="store_true",
        help="Start silently in the Windows System Tray without showing the active venv popup.",
    )
    parser.add_argument(
        "--scan-now",
        action="store_true",
        help="Trigger a full fixed-drive scan immediately after launch.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    logger = get_logger("main")
    args = parse_args(argv if argv is not None else sys.argv[1:])

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName(__app_name__)
    qt_app.setWindowIcon(create_app_icon())
    # Critical: keep running in background when dashboard window is closed
    qt_app.setQuitOnLastWindowClosed(False)

    # Prevent multiple application instances
    instance_guard = SingleInstanceGuard()
    wake_cmd = "NONE" if args.background else "SHOW_DASHBOARD"
    if not instance_guard.try_acquire(notify_payload=wake_cmd):
        logger.info("Another instance of Venv Manager is already running. Exiting.")
        return 0

    icon_file = ensure_app_icon_file()
    controller = ApplicationController(
        icon_path=str(icon_file) if icon_file else None,
        register_aumid=True,
    )

    initial_theme = controller.registry.get_setting("theme", "dark")
    qt_app.setStyleSheet(build_stylesheet(initial_theme))
    controller.theme_changed.connect(lambda t: qt_app.setStyleSheet(build_stylesheet(t)))

    dashboard = DashboardWindow(controller)
    tray = VenvSystemTray(controller, dashboard)
    tray.show()

    def _on_ipc_activation(cmd: str) -> None:
        if cmd == "SHOW_DASHBOARD":
            tray.popup.show_list()

    instance_guard.activation_requested.connect(_on_ipc_activation)

    def _clean_exit() -> None:
        logger.info("User requested Exit from System Tray.")
        dashboard.allow_quit()
        dashboard.close()
        tray.hide()
        controller.shutdown()
        instance_guard.release()
        qt_app.quit()

    tray.exit_requested.connect(_clean_exit)

    controller.start_background_services(initial_scan_if_empty=True)
    if args.scan_now:
        controller.start_full_scan()

    if not args.background:
        tray.popup.show_list()
    else:
        logger.info("Started Venv Manager in silent background mode (System Tray).")

    return qt_app.exec()


if __name__ == "__main__":
    sys.exit(main())
