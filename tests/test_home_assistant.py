"""Tests for kde_ha_ambient.home_assistant."""

import unittest

from kde_ha_ambient.config import HomeAssistantConfig
from kde_ha_ambient.home_assistant import HomeAssistantLightOutput


class _FakeSender:
    def __init__(self):
        self.sent: list[tuple[int, int, int, float]] = []
        self.turned_off = 0

    def send_color(self, r: int, g: int, b: int, transition: float) -> None:
        self.sent.append((r, g, b, transition))

    def turn_off(self, stop_worker: bool = False) -> None:
        self.turned_off += 1

    def update_target(self, session, ha_url: str, entity: str) -> None:
        pass


class HomeAssistantOutputTests(unittest.TestCase):
    def test_pastel_smoothing_threshold_and_wake(self):
        sender = _FakeSender()
        cfg = HomeAssistantConfig(
            enabled=True,
            pastel=True,
            rolling_window_sec=0.5,
            dispatch_interval_sec=0.8,
            color_threshold=8,
            transition_sec=0.5,
        )
        out = HomeAssistantLightOutput(cfg, sender=sender)

        out.update((100.0, 100.0, 100.0), True, now_tick=1.0)
        self.assertEqual(len(sender.sent), 1)
        self.assertEqual(sender.sent[0], (135, 135, 136, 0.5))

        out.update((0.0, 0.0, 0.0), True, now_tick=1.2)
        self.assertEqual(len(sender.sent), 1)

        out.update((0.0, 0.0, 0.0), True, now_tick=2.0)
        self.assertEqual(len(sender.sent), 2)

        out.on_wake()
        self.assertEqual(out._last_r, -1)


if __name__ == "__main__":
    unittest.main()
