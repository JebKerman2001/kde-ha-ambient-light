"""Screen color sampler via KWin Wayland ScreenShot2 DBus or X11 mss."""

from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger(__name__)


class ScreenSampler:
    """Samples display colors in RAM without disk writes or XDG screencast dots."""

    def __init__(self, sample_interval_sec: float = 0.5, output_name: str = "auto"):
        self.latest_rgb = (128.0, 128.0, 128.0)
        self.has_sample = False
        self.lock = threading.Lock()
        self.started = False
        self.running = True
        self.paused = False
        self.sample_interval_sec = max(0.05, float(sample_interval_sec))
        self.output_name = output_name or "auto"
        self.session_type = os.environ.get("XDG_SESSION_TYPE", "wayland").lower()
        self.screen_name = "DP-3"

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def update_config(self, sample_interval_sec: float, output_name: str) -> None:
        self.sample_interval_sec = max(0.05, float(sample_interval_sec))
        self.output_name = output_name or "auto"

    def start(self) -> None:
        if self.started:
            return
        self.started = True
        target = self._wayland_loop if self.session_type == "wayland" else self._x11_loop
        threading.Thread(target=target, daemon=True, name="screen-sampler").start()

    def stop(self) -> None:
        self.running = False
        self.paused = True

    def get_color(self) -> tuple[float, float, float]:
        with self.lock:
            return self.latest_rgb

    def _get_target_screen(self, bus) -> str:
        if self.output_name and self.output_name.lower() != "auto":
            return self.output_name
        try:
            kwin_obj = bus.get_object("org.kde.KWin", "/KWin")
            active = str(kwin_obj.activeOutputName(dbus_interface="org.kde.KWin"))
            if active:
                return active
        except Exception as exc:
            log.debug("Failed to query KWin activeOutputName: %s", exc)
        return "DP-3"

    @staticmethod
    def _build_sample_offsets(w_px: int, h_px: int, stride: int) -> tuple[int, ...]:
        grid_x, grid_y = 16, 9
        offsets = []
        for gy in range(1, grid_y + 1):
            row_off = int((gy - 0.5) * h_px / grid_y) * stride
            for gx in range(1, grid_x + 1):
                offsets.append(row_off + int((gx - 0.5) * w_px / grid_x) * 4)
        return tuple(offsets)

    def _wayland_loop(self) -> None:
        import dbus

        bus = None
        iface = None
        buf = bytearray()
        mv = memoryview(buf)
        cached_dims = (0, 0, 0)
        offsets: tuple[int, ...] = ()

        while self.running:
            if self.paused:
                time.sleep(0.25)
                continue
            try:
                if bus is None or iface is None:
                    bus = dbus.SessionBus()
                    kwin = bus.get_object("org.kde.KWin", "/org/kde/KWin/ScreenShot2")
                    iface = dbus.Interface(kwin, "org.kde.KWin.ScreenShot2")
                    self.screen_name = self._get_target_screen(bus)

                r, w = os.pipe()
                try:
                    res = iface.CaptureScreen(self.screen_name, {}, dbus.types.UnixFd(w))
                finally:
                    os.close(w)

                stride = int(res.get("stride", 0))
                w_px = int(res.get("width", 0))
                h_px = int(res.get("height", 0))
                expected = stride * h_px

                if expected > 0:
                    dims = (w_px, h_px, stride)
                    if dims != cached_dims:
                        buf = bytearray(expected)
                        mv = memoryview(buf)
                        offsets = self._build_sample_offsets(w_px, h_px, stride)
                        cached_dims = dims

                    pos = 0
                    with os.fdopen(r, "rb", buffering=0) as rf:
                        while pos < expected:
                            n = rf.readinto(mv[pos:])
                            if not n:
                                break
                            pos += n

                    if pos == expected and offsets:
                        tot_r = tot_g = tot_b = 0
                        for idx in offsets:
                            tot_b += buf[idx]
                            tot_g += buf[idx + 1]
                            tot_r += buf[idx + 2]

                        n_samples = len(offsets)
                        with self.lock:
                            self.latest_rgb = (
                                tot_r / n_samples,
                                tot_g / n_samples,
                                tot_b / n_samples,
                            )
                            self.has_sample = True
                else:
                    os.close(r)
            except Exception as exc:
                log.debug("Wayland ScreenShot2 capture error: %s", exc)
                bus = None
                iface = None
                time.sleep(1.0)
                continue

            time.sleep(self.sample_interval_sec)

    def _x11_loop(self) -> None:
        try:
            import mss

            with mss.mss() as sct:
                mon = sct.monitors[0]
                w, h = mon["width"], mon["height"]
                steps = 10
                while self.running:
                    if self.paused:
                        time.sleep(0.25)
                        continue
                    img = sct.grab(mon)
                    raw = img.rgb
                    total_r = total_g = total_b = count = 0
                    for iy in range(1, steps + 1):
                        sy = int((iy - 0.5) * h / steps)
                        for ix in range(1, steps + 1):
                            sx = int((ix - 0.5) * w / steps)
                            idx = (sy * w + sx) * 3
                            if idx + 2 < len(raw):
                                total_r += raw[idx]
                                total_g += raw[idx + 1]
                                total_b += raw[idx + 2]
                                count += 1
                    if count > 0:
                        with self.lock:
                            self.latest_rgb = (
                                total_r / count,
                                total_g / count,
                                total_b / count,
                            )
                            self.has_sample = True
                    time.sleep(self.sample_interval_sec)
        except Exception as exc:
            log.warning("X11 Sampler error: %s", exc)
