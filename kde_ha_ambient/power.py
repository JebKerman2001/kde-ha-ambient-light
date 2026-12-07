"""Systemd-logind sleep/shutdown D-Bus listener and delay inhibitor lock."""

from __future__ import annotations

import logging
import os
from typing import Callable

from PyQt6.QtCore import QObject, pyqtSlot

log = logging.getLogger(__name__)


class PowerManager(QObject):
    """Connects login1 PrepareForSleep/PrepareForShutdown and manages a delay inhibitor."""

    def __init__(
        self,
        on_sleep: Callable[[bool], None],
        on_shutdown: Callable[[bool], None],
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._on_sleep = on_sleep
        self._on_shutdown = on_shutdown
        self._inhibit_fd: int | None = None
        self._setup()

    def _setup(self) -> None:
        try:
            from PyQt6.QtDBus import QDBusConnection

            bus = QDBusConnection.systemBus()
            bus.connect(
                "org.freedesktop.login1",
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                "PrepareForSleep",
                self._handle_sleep,
            )
            bus.connect(
                "org.freedesktop.login1",
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                "PrepareForShutdown",
                self._handle_shutdown,
            )
            self.acquire_inhibit_lock()
        except Exception as exc:
            log.warning("Power management setup failed: %s", exc)

    def acquire_inhibit_lock(self) -> None:
        if self._inhibit_fd is not None:
            return
        try:
            from PyQt6.QtDBus import (
                QDBusConnection,
                QDBusInterface,
                QDBusUnixFileDescriptor,
            )

            bus = QDBusConnection.systemBus()
            iface = QDBusInterface(
                "org.freedesktop.login1",
                "/org/freedesktop/login1",
                "org.freedesktop.login1.Manager",
                bus,
            )
            reply = iface.call(
                "Inhibit",
                "sleep:shutdown",
                "KDE HA Ambient Light",
                "Turn off ambient lights before sleep/shutdown",
                "delay",
            )
            args = reply.arguments()
            if args and isinstance(args[0], QDBusUnixFileDescriptor) and args[0].isValid():
                self._inhibit_fd = os.dup(args[0].fileDescriptor())
        except Exception as exc:
            log.warning("Failed to acquire login1 inhibit lock: %s", exc)

    def release_inhibit_lock(self) -> None:
        if self._inhibit_fd is not None:
            try:
                os.close(self._inhibit_fd)
            except OSError:
                pass
            self._inhibit_fd = None

    @pyqtSlot(bool)
    def _handle_sleep(self, going_to_sleep: bool) -> None:
        self._on_sleep(going_to_sleep)

    @pyqtSlot(bool)
    def _handle_shutdown(self, going_to_shutdown: bool) -> None:
        self._on_shutdown(going_to_shutdown)
