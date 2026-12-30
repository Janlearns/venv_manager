"""Single-instance lock using Windows Named Mutex + Qt LocalSocket IPC."""

from __future__ import annotations

import ctypes
import os
from typing import Callable, Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from app.config import MUTEX_NAME, SINGLE_INSTANCE_KEY
from app.logger import get_logger

logger = get_logger("single_instance")

ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard(QObject):
    """Prevents multiple running instances and forwards activation requests to the live instance."""

    activation_requested = Signal(str)

    def __init__(
        self,
        server_name: str = SINGLE_INSTANCE_KEY,
        mutex_name: str = MUTEX_NAME,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self.mutex_name = mutex_name
        self._mutex_handle = None
        self._server: Optional[QLocalServer] = None
        self._is_primary = False

    @property
    def is_primary(self) -> bool:
        return self._is_primary

    def try_acquire(self, notify_payload: str = "SHOW_DASHBOARD") -> bool:
        """Acquire primary instance ownership.

        If another instance is already running, notifies it via IPC and returns False.
        """
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.CreateMutexW(None, False, self.mutex_name)
            last_error = kernel32.GetLastError()
            if handle:
                self._mutex_handle = handle
                if last_error == ERROR_ALREADY_EXISTS:
                    self._send_message_to_existing(notify_payload)
                    self.release()
                    return False

        # Start local IPC server for subsequent launches to wake this instance
        QLocalServer.removeServer(self.server_name)
        server = QLocalServer(self)
        if not server.listen(self.server_name):
            # Another server may already be listening
            self._send_message_to_existing(notify_payload)
            return False

        server.newConnection.connect(self._on_new_connection)
        self._server = server
        self._is_primary = True
        return True

    def _send_message_to_existing(self, payload: str) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.server_name)
        if socket.waitForConnected(1000):
            socket.write(payload.encode("utf-8"))
            socket.flush()
            socket.waitForBytesWritten(1000)
            socket.disconnectFromServer()
            logger.info("Signaled existing Venv Manager instance with '%s'.", payload)
            return True
        return False

    def _on_new_connection(self) -> None:
        if not self._server:
            return
        client = self._server.nextPendingConnection()
        if not client:
            return

        def _read_ready() -> None:
            data = bytes(client.readAll()).decode("utf-8", errors="ignore").strip()
            client.disconnectFromServer()
            client.deleteLater()
            if data:
                self.activation_requested.emit(data)

        if client.bytesAvailable() > 0:
            _read_ready()
        else:
            client.readyRead.connect(_read_ready)

    def release(self) -> None:
        """Cleanly release IPC server and Windows mutex handle."""
        if self._server is not None:
            self._server.close()
            self._server = None
        if os.name == "nt" and self._mutex_handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        self._is_primary = False
