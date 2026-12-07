"""PyQt6 tray application for KDE screen -> Home Assistant ambient light sync."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .config import AppConfig, load_config
from .home_assistant import HomeAssistantLightOutput
from .power import PowerManager
from .screen import ScreenSampler

log = logging.getLogger(__name__)

TICK_INTERVAL_MS = 100


class AmbientApp(QObject):
    """Coordinates screen sampling, Home Assistant updates, power events, and tray UI."""

    def __init__(self, app: QApplication, cfg: AppConfig):
        super().__init__()
        self.app = app
        self._cfg = cfg
        self.mode = "screen"
        self.is_suspended = False
        self._cleaned_up = False

        self.sampler = ScreenSampler(
            sample_interval_sec=cfg.screen.sample_interval_sec,
            output_name=cfg.screen.output_name,
        )
        self.sampler.start()
        self.output = HomeAssistantLightOutput(cfg.home_assistant)

        self._setup_tray()
        self.power = PowerManager(
            on_sleep=self.on_prepare_for_sleep,
            on_shutdown=self.on_prepare_for_shutdown,
            parent=self,
        )
        self.set_mode("screen")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync_tick)
        self.timer.start(TICK_INTERVAL_MS)

    def reload_config(self) -> None:
        new_cfg = load_config(self._cfg.config_path)
        self._cfg = new_cfg
        self.sampler.update_config(new_cfg.screen.sample_interval_sec, new_cfg.screen.output_name)
        self.output.update_config(new_cfg.home_assistant)
        log.info("Reloaded config from %s", new_cfg.config_path)

    def on_prepare_for_sleep(self, going_to_sleep: bool) -> None:
        if going_to_sleep:
            self.is_suspended = True
            self.sampler.set_paused(True)
            self.output.turn_off()
            self.power.release_inhibit_lock()
        else:
            self.power.acquire_inhibit_lock()
            self.is_suspended = False
            self.output.on_wake()
            if self.mode != "off":
                self.sampler.set_paused(False)

    def on_prepare_for_shutdown(self, going_to_shutdown: bool) -> None:
        if going_to_shutdown:
            self.is_suspended = True
            self.sampler.set_paused(True)
            self.output.turn_off()
            self.power.release_inhibit_lock()

    def cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self.is_suspended = True
        self.timer.stop()
        self.sampler.stop()
        self.output.close()
        self.power.release_inhibit_lock()

    def _setup_tray(self) -> None:
        icon = QIcon.fromTheme("monitor-symbolic", QIcon.fromTheme("monitor"))
        self.tray = QSystemTrayIcon(icon, self.app)
        menu = QMenu()

        mode_menu = menu.addMenu("Mode")
        self.mode_group = QActionGroup(self)
        self.mode_group.setExclusive(True)

        self.act_screen = QAction("Screen Sync", self, checkable=True)
        self.act_off = QAction("Off", self, checkable=True)
        self.act_screen.triggered.connect(lambda: self.set_mode("screen"))
        self.act_off.triggered.connect(lambda: self.set_mode("off"))

        for act in (self.act_screen, self.act_off):
            self.mode_group.addAction(act)
            mode_menu.addAction(act)

        reload_act = QAction("Reload Config", self)
        reload_act.triggered.connect(self.reload_config)
        menu.addAction(reload_act)

        menu.addSeparator()
        quit_act = QAction("Quit", self)
        quit_act.triggered.connect(self.app.quit)
        menu.addAction(quit_act)

        self.tray.setContextMenu(menu)
        self.tray.show()

    def set_mode(self, new_mode: str) -> None:
        self.mode = new_mode
        if new_mode == "screen":
            self.act_screen.setChecked(True)
            self.sampler.set_paused(False)
        elif new_mode == "off":
            self.act_off.setChecked(True)
            self.sampler.set_paused(True)
            self.output.turn_off()
        self.tray.setToolTip(f"KDE HA Ambient — {self.mode.upper()}")

    def sync_tick(self) -> None:
        if self.mode == "off" or self.is_suspended:
            return
        try:
            self.output.update(self.sampler.get_color(), self.sampler.has_sample)
        except Exception as exc:
            log.warning("Sync tick error: %s", exc)
