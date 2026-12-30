"""Small bottom-right popup listing venvs in use and asking about the ones just closed."""

from __future__ import annotations

from functools import partial
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.core.controller import ApplicationController
from app.core.process_monitor import MonitorCycleResult
from app.database.models import DeletionResult, EnvironmentStatus, VirtualEnvironment
from app.utils.storage_calculator import format_bytes

AUTO_HIDE_MS = 10_000
MAX_ROWS = 8


def _label(env: VirtualEnvironment) -> str:
    return f"<b>{escape(Path(env.path).parent.name)}\\{escape(env.name)}</b>"


class ActiveVenvPopup(QFrame):
    """Appears when a venv starts or stops being used, without stealing keyboard focus."""

    def __init__(self, controller: ApplicationController) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.controller = controller
        self.setObjectName("Card")
        self.setWindowTitle("Venv sedang dipakai")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(360)

        self.title = QLabel()
        close_btn = QPushButton("Tutup")
        close_btn.clicked.connect(self._close)
        header = QHBoxLayout()
        header.addWidget(self.title, stretch=1)
        header.addWidget(close_btn)

        self.rows = QLabel()
        self.rows.setTextFormat(Qt.TextFormat.RichText)
        self.rows.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addLayout(header)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        self._prompts: dict[str, QWidget] = {}
        self._prompt_layout = QVBoxLayout()
        layout.addLayout(self._prompt_layout)
        layout.addWidget(self.rows)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._close)
        controller.monitor_finished.connect(self._on_monitor_finished)
        controller.inactive_prompt_requested.connect(self._add_prompt)
        controller.deletion_finished.connect(self._on_deletion_finished)

    def _add_prompt(self, env: VirtualEnvironment) -> None:
        self._remove_prompt(env.id)
        text = QLabel(
            f"{_label(env)} sudah tidak dipakai<br>{escape(env.path)}<br>{format_bytes(env.disk_usage_bytes)}"
        )
        text.setWordWrap(True)
        delete_btn = QPushButton("Hapus")
        delete_btn.setObjectName("DangerButton")
        delete_btn.setAccessibleName(f"Hapus {env.path}")
        delete_btn.clicked.connect(partial(self._answer, env.id, True))
        keep_btn = QPushButton("Biarkan")
        keep_btn.setAccessibleName(f"Biarkan {env.path}")
        keep_btn.clicked.connect(partial(self._answer, env.id, False))
        buttons = QHBoxLayout()
        buttons.addWidget(delete_btn)
        buttons.addWidget(keep_btn)
        prompt = QWidget()
        box = QVBoxLayout(prompt)
        box.setContentsMargins(0, 0, 0, 8)
        box.addWidget(text)
        box.addLayout(buttons)
        self._prompts[env.id] = prompt
        self._prompt_layout.addWidget(prompt)
        self.show_list()

    def _remove_prompt(self, env_id: str) -> None:
        prompt = self._prompts.pop(env_id, None)
        if prompt is not None:
            self._prompt_layout.removeWidget(prompt)
            prompt.hide()
            prompt.deleteLater()

    def _answer(self, env_id: str, delete: bool, _checked: bool = False) -> None:
        self._remove_prompt(env_id)
        if delete:
            self.controller.delete_from_notification(env_id)
        self.show_list()

    def _on_deletion_finished(self, result: DeletionResult) -> None:
        title = "Venv dihapus" if result.success else "Venv gagal dihapus"
        self.message.setText(f"{title}: {result.path}\n{result.message}")
        self.message.show()
        self.show_list()

    def _close(self) -> None:
        for env_id in list(self._prompts):
            self._remove_prompt(env_id)
        self.message.hide()
        self.hide()

    def _on_monitor_finished(self, result: MonitorCycleResult) -> None:
        for env_id in list(self._prompts):
            env = self.controller.get_environment(env_id)
            if env is not None and env.status != EnvironmentStatus.INACTIVE:  # None: the Settings test sample
                self._remove_prompt(env_id)
        if result.newly_active_ids:
            self.show_list()
        elif self.isVisible():
            self._refresh()

    def show_list(self) -> None:
        self._refresh()
        self.show()
        # An open question waits for an answer
        if self._prompts:
            self._hide_timer.stop()
        else:
            self._hide_timer.start(AUTO_HIDE_MS)

    def _refresh(self) -> None:
        envs = self.controller.list_environments(status=EnvironmentStatus.ACTIVE)
        self.title.setText(f"Venv sedang dipakai ({len(envs)})")
        rows = [
            f"{_label(env)}<br>{escape(env.path)}<br>{escape(env.last_detected_activity or '')}"
            for env in envs[:MAX_ROWS]
        ]
        if len(envs) > MAX_ROWS:
            rows.append(f"+{len(envs) - MAX_ROWS} lagi")
        self.rows.setText("<br><br>".join(rows) or "Tidak ada venv yang sedang dipakai.")

        self.layout().activate()
        self.resize(self.width(), self.layout().totalHeightForWidth(self.width()))
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 12, area.bottom() - self.height() - 12)
