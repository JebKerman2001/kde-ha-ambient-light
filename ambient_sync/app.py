"""Main PyQt6 tray controller orchestrating enabled sources and outputs."""

from __future__ import annotations

import logging

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtGui import QAction, QActionGroup, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .config import AppConfig, load_config
from .models import SyncContext
from .outputs import Output
from .outputs.home_assistant import HomeAssistantLightOutput
from .outputs.k104_keyboard import K104KeyboardOutput
from .platform.power import PowerManager
from .sources.agents import AgentStatusReader
from .sources.llama_server import LlamaServerMonitor
from .sources.screen import ScreenSampler

log = logging.getLogger(__name__)

TICK_INTERVAL_MS = 100


class MonitorSyncApp(QObject):
    """Coordinates sources, pluggable outputs, power events, and the system tray."""

    def __init__(self, app: QApplication, cfg: AppConfig):
        super().__init__()
        self.app = app
        self._cfg = cfg
        self.mode = "agy"
        self.is_suspended = False
        self._cleaned_up = False

        self.sampler: ScreenSampler | None = None
        self.agent_reader: AgentStatusReader | None = None
        self.llama_monitor: LlamaServerMonitor | None = None
        self.k104_output: K104KeyboardOutput | None = None
        self.ha_output: HomeAssistantLightOutput | None = None
        self.outputs: list[Output] = []

        self._init_components(cfg)
        self._setup_tray()
        self.power = PowerManager(
            on_sleep=self.on_prepare_for_sleep,
            on_shutdown=self.on_prepare_for_shutdown,
            parent=self,
        )
        self.set_mode("agy")

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.sync_tick)
        self.timer.start(TICK_INTERVAL_MS)

    def _init_components(self, cfg: AppConfig) -> None:
        if cfg.screen.enabled and self.sampler is None:
            self.sampler = ScreenSampler(
                sample_interval_sec=cfg.screen.sample_interval_sec,
                output_name=cfg.screen.output_name,
            )
            self.sampler.start()
        elif not cfg.screen.enabled and self.sampler is not None:
            self.sampler.stop()
            self.sampler = None
        elif self.sampler is not None:
            self.sampler.update_config(cfg.screen.sample_interval_sec, cfg.screen.output_name)

        if cfg.agents.enabled and self.agent_reader is None:
            self.agent_reader = AgentStatusReader()
        elif not cfg.agents.enabled:
            self.agent_reader = None

        if cfg.llama_server.enabled and self.llama_monitor is None:
            self.llama_monitor = LlamaServerMonitor(
                cfg.llama_server,
                notification_timeout_sec=cfg.agents.notification_timeout_sec,
            )
            self.llama_monitor.start()
        elif not cfg.llama_server.enabled and self.llama_monitor is not None:
            self.llama_monitor.stop()
            self.llama_monitor = None
        elif self.llama_monitor is not None:
            self.llama_monitor.update_config(cfg.llama_server, cfg.agents.notification_timeout_sec)

        if cfg.k104_keyboard.enabled and self.k104_output is None:
            self.k104_output = K104KeyboardOutput(cfg.k104_keyboard, cfg.agents)
        elif not cfg.k104_keyboard.enabled and self.k104_output is not None:
            self.k104_output.close()
            self.k104_output = None
        elif self.k104_output is not None:
            self.k104_output.update_config(cfg.k104_keyboard, cfg.agents)

        if cfg.home_assistant.enabled and self.ha_output is None:
            self.ha_output = HomeAssistantLightOutput(cfg.home_assistant)
        elif not cfg.home_assistant.enabled and self.ha_output is not None:
            self.ha_output.close()
            self.ha_output = None
        elif self.ha_output is not None:
            self.ha_output.update_config(cfg.home_assistant)

        # Keep fast local outputs (K104) before network outputs (Home Assistant)
        self.outputs = [out for out in (self.k104_output, self.ha_output) if out is not None]

    def reload_config(self) -> None:
        new_cfg = load_config(self._cfg.config_path)
        self._cfg = new_cfg
        self._init_components(new_cfg)
        self._refresh_tray_labels()
        self.set_mode(self.mode)
        log.info("Reloaded config from %s", new_cfg.config_path)

    def _turn_off_outputs(self) -> None:
        for out in self.outputs:
            out.turn_off()

    def on_prepare_for_sleep(self, going_to_sleep: bool) -> None:
        if going_to_sleep:
            self.is_suspended = True
            if self.sampler is not None:
                self.sampler.set_paused(True)
            self._turn_off_outputs()
            self.power.release_inhibit_lock()
        else:
            self.power.acquire_inhibit_lock()
            self.is_suspended = False
            for out in self.outputs:
                out.on_wake()
            if self.sampler is not None and self.mode != "off":
                self.sampler.set_paused(False)

    def on_prepare_for_shutdown(self, going_to_shutdown: bool) -> None:
        if going_to_shutdown:
            self.is_suspended = True
            if self.sampler is not None:
                self.sampler.set_paused(True)
            self._turn_off_outputs()
            self.power.release_inhibit_lock()

    def cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self.is_suspended = True
        self.timer.stop()
        if self.sampler is not None:
            self.sampler.stop()
        if self.llama_monitor is not None:
            self.llama_monitor.stop()
        for out in self.outputs:
            out.close()
        self.power.release_inhibit_lock()

    def _setup_tray(self) -> None:
        icon = QIcon.fromTheme("monitor-symbolic", QIcon.fromTheme("monitor"))
        self.tray = QSystemTrayIcon(icon, self.app)
        menu = QMenu()

        self.act_outputs = QAction("", self)
        self.act_outputs.setEnabled(False)
        menu.addAction(self.act_outputs)
        menu.addSeparator()

        mode_menu = menu.addMenu("Mode")
        self.mode_group = QActionGroup(self)
        self.mode_group.setExclusive(True)

        self.act_screen = QAction("Screen Sync", self, checkable=True)
        self.act_agy = QAction("Antigravity", self, checkable=True)
        self.act_off = QAction("Off", self, checkable=True)

        self.act_screen.triggered.connect(lambda: self.set_mode("screen"))
        self.act_agy.triggered.connect(lambda: self.set_mode("agy"))
        self.act_off.triggered.connect(lambda: self.set_mode("off"))

        for act in (self.act_screen, self.act_agy, self.act_off):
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
        self._refresh_tray_labels()
        self.tray.show()

    def _refresh_tray_labels(self) -> None:
        names = ", ".join(out.name for out in self.outputs) if self.outputs else "none"
        self.act_outputs.setText(f"Outputs: {names}")

    def set_mode(self, new_mode: str) -> None:
        self.mode = new_mode
        if new_mode == "screen":
            self.act_screen.setChecked(True)
            if self.sampler is not None:
                self.sampler.set_paused(False)
        elif new_mode == "agy":
            self.act_agy.setChecked(True)
            if self.sampler is not None:
                self.sampler.set_paused(False)
        elif new_mode == "off":
            self.act_off.setChecked(True)
            if self.sampler is not None:
                self.sampler.set_paused(True)
            self._turn_off_outputs()

        self.tray.setToolTip(f"Ambient Sync — {self.mode.upper()}")

    def sync_tick(self) -> None:
        try:
            self._sync_tick_impl()
        except Exception as exc:
            log.warning("Sync tick error: %s", exc)

    def _sync_tick_impl(self) -> None:
        if self.mode == "off" or self.is_suspended:
            return

        conv_records = (
            self.agent_reader.read_records()
            if (self.mode == "agy" and self.agent_reader is not None)
            else []
        )
        local_reachable = False
        local_items: dict[str, str] = {}
        if self.mode == "agy" and self.llama_monitor is not None:
            local_reachable, local_items = self.llama_monitor.get_snapshot()

        if self.sampler is not None:
            has_sample = self.sampler.has_sample
            screen_rgb = self.sampler.get_color()
        else:
            has_sample = False
            screen_rgb = (128.0, 128.0, 128.0)

        ctx = SyncContext(
            mode=self.mode,
            screen_rgb=screen_rgb,
            has_screen_sample=has_sample,
            conv_records=conv_records,
            local_items=local_items,
            local_reachable=local_reachable,
        )
        for out in self.outputs:
            out.update(ctx)
