"""Home Assistant ambient light strip output with O(1) rolling color smoothing."""

from __future__ import annotations

import itertools
import json
import logging
import queue
import threading
import time
import urllib.request
from collections import deque

import requests

from .config import HomeAssistantConfig

log = logging.getLogger(__name__)

TICK_INTERVAL_SEC = 0.1
IDLE_RGB = (240, 235, 225)


def turn_off_home_assistant(cfg: HomeAssistantConfig, timeout: float = 2.0) -> None:
    """Fast stdlib-only synchronous turn-off for --off CLI mode."""
    if not cfg.enabled or not cfg.url or not cfg.entity_id:
        return
    base_url = cfg.url.strip().rstrip("/")
    req = urllib.request.Request(
        f"{base_url}/api/services/light/turn_off",
        data=json.dumps({"entity_id": cfg.entity_id, "transition": 0}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {cfg.token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            pass
    except Exception as exc:
        log.debug("Home Assistant --off request failed: %s", exc)


class LightSender:
    """Dedicated single-thread worker serializing Home Assistant light commands."""

    def __init__(self, session: requests.Session, ha_url: str, entity: str):
        self.session = session
        self.ha_url = ha_url.strip().rstrip("/")
        self.entity = entity
        self.queue: queue.Queue[dict | None] = queue.Queue(maxsize=1)
        self.running = True
        self.thread = threading.Thread(target=self._worker, daemon=True, name="ha-light-sender")
        self.thread.start()

    def update_target(self, session: requests.Session, ha_url: str, entity: str) -> None:
        self.session = session
        self.ha_url = ha_url.strip().rstrip("/")
        self.entity = entity

    def send_color(self, r: int, g: int, b: int, transition: float) -> None:
        payload = {
            "entity_id": self.entity,
            "rgb_color": [r, g, b],
            "transition": transition,
        }
        try:
            self.queue.get_nowait()
        except queue.Empty:
            pass
        try:
            self.queue.put_nowait(payload)
        except queue.Full:
            pass

    def turn_off(self, stop_worker: bool = False) -> None:
        if stop_worker:
            self.running = False
        try:
            self.queue.get_nowait()
        except queue.Empty:
            pass
        if stop_worker:
            try:
                self.queue.put_nowait(None)
            except queue.Full:
                pass
            if self.thread.is_alive():
                self.thread.join(timeout=0.5)
        try:
            requests.post(
                f"{self.ha_url}/api/services/light/turn_off",
                json={"entity_id": self.entity, "transition": 0},
                headers=dict(self.session.headers),
                timeout=1.5,
            )
        except Exception as exc:
            log.debug("Home Assistant turn_off failed: %s", exc)

    def _worker(self) -> None:
        while self.running:
            try:
                payload = self.queue.get()
                if payload is None:
                    break
                self.session.post(
                    f"{self.ha_url}/api/services/light/turn_on",
                    json=payload,
                    timeout=2.0,
                )
            except Exception as exc:
                log.debug("Home Assistant turn_on failed: %s", exc)
            time.sleep(0.05)


class HomeAssistantLightOutput:
    """Drives a Home Assistant RGB light entity from sampled screen color."""

    name = "home_assistant"

    def __init__(self, cfg: HomeAssistantConfig, sender: LightSender | None = None):
        self._cfg = cfg
        self._session = requests.Session()
        self._apply_session_headers()
        self._sender = sender or LightSender(self._session, cfg.url, cfg.entity_id)

        window_size = self._compute_window_size(cfg.rolling_window_sec)
        self._color_history: deque[tuple[float, float, float]] = deque(maxlen=window_size)
        self._hist_sum_r = 0.0
        self._hist_sum_g = 0.0
        self._hist_sum_b = 0.0
        self._last_r = -1
        self._last_g = -1
        self._last_b = -1
        self._last_sent_tick = 0.0

    def _apply_session_headers(self) -> None:
        self._session.headers.update({
            "Authorization": f"Bearer {self._cfg.token}",
            "Content-Type": "application/json",
        })

    @staticmethod
    def _compute_window_size(rolling_window_sec: float) -> int:
        return max(1, int(round(max(0.1, rolling_window_sec) / TICK_INTERVAL_SEC)))

    def update_config(self, cfg: HomeAssistantConfig) -> None:
        old_window = self._color_history.maxlen
        self._cfg = cfg
        self._apply_session_headers()
        self._sender.update_target(self._session, cfg.url, cfg.entity_id)
        new_window = self._compute_window_size(cfg.rolling_window_sec)
        if new_window != old_window:
            self.on_wake()
            self._color_history = deque(maxlen=new_window)

    def compute_target_rgb(
        self,
        screen_rgb: tuple[float, float, float],
        has_sample: bool,
    ) -> tuple[float, float, float]:
        if not has_sample:
            return float(IDLE_RGB[0]), float(IDLE_RGB[1]), float(IDLE_RGB[2])
        raw_r, raw_g, raw_b = screen_rgb
        if self._cfg.pastel:
            raw_r = raw_r * 0.75 + 240.0 * 0.25
            raw_g = raw_g * 0.75 + 240.0 * 0.25
            raw_b = raw_b * 0.75 + 245.0 * 0.25
        return float(raw_r), float(raw_g), float(raw_b)

    def update(
        self,
        screen_rgb: tuple[float, float, float],
        has_sample: bool,
        now_tick: float | None = None,
    ) -> None:
        if not has_sample:
            return

        target_r, target_g, target_b = self.compute_target_rgb(screen_rgb, has_sample)
        window_size = self._color_history.maxlen or 1

        if not self._color_history:
            for _ in range(window_size):
                self._color_history.append((target_r, target_g, target_b))
            self._hist_sum_r = target_r * window_size
            self._hist_sum_g = target_g * window_size
            self._hist_sum_b = target_b * window_size
        else:
            if len(self._color_history) == window_size:
                old_r, old_g, old_b = self._color_history[0]
                self._hist_sum_r -= old_r
                self._hist_sum_g -= old_g
                self._hist_sum_b -= old_b
            self._color_history.append((target_r, target_g, target_b))
            self._hist_sum_r += target_r
            self._hist_sum_g += target_g
            self._hist_sum_b += target_b

        hist_len = len(self._color_history)
        n_use = max(1, min(hist_len, window_size))
        if n_use == hist_len:
            avg_r = self._hist_sum_r / n_use
            avg_g = self._hist_sum_g / n_use
            avg_b = self._hist_sum_b / n_use
        else:
            sr = sg = sb = 0.0
            for cr, cg, cb in itertools.islice(self._color_history, hist_len - n_use, hist_len):
                sr += cr
                sg += cg
                sb += cb
            avg_r = sr / n_use
            avg_g = sg / n_use
            avg_b = sb / n_use

        r = int(round(avg_r))
        g = int(round(avg_g))
        b = int(round(avg_b))

        tick = time.monotonic() if now_tick is None else now_tick
        time_since_last = tick - self._last_sent_tick
        color_delta = abs(r - self._last_r) + abs(g - self._last_g) + abs(b - self._last_b)

        if color_delta >= self._cfg.color_threshold and time_since_last >= self._cfg.dispatch_interval_sec:
            self._sender.send_color(r, g, b, self._cfg.transition_sec)
            self._last_r, self._last_g, self._last_b = r, g, b
            self._last_sent_tick = tick

    def turn_off(self) -> None:
        self._sender.turn_off()

    def on_wake(self) -> None:
        self._color_history.clear()
        self._hist_sum_r = 0.0
        self._hist_sum_g = 0.0
        self._hist_sum_b = 0.0
        self._last_r = -1
        self._last_g = -1
        self._last_b = -1

    def close(self) -> None:
        self._sender.turn_off(stop_worker=True)
