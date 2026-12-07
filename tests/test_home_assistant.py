"""Tests for ambient_sync.outputs.home_assistant."""

import unittest

from ambient_sync.config import HomeAssistantConfig
from ambient_sync.models import SyncContext
from ambient_sync.outputs.home_assistant import HomeAssistantLightOutput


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

        ctx = SyncContext(mode="agy", screen_rgb=(100.0, 100.0, 100.0), has_screen_sample=True)
        out.update(ctx, now_tick=1.0)
        self.assertEqual(len(sender.sent), 1)
        # Pastel: 100*0.75 + 240*0.25 = 135, 135, 136
        self.assertEqual(sender.sent[0], (135, 135, 136, 0.5))

        # Too soon -> gated by dispatch_interval_sec
        ctx2 = SyncContext(mode="agy", screen_rgb=(0.0, 0.0, 0.0), has_screen_sample=True)
        out.update(ctx2, now_tick=1.2)
        self.assertEqual(len(sender.sent), 1)

        # After dispatch interval and enough delta -> sends
        out.update(ctx2, now_tick=2.0)
        self.assertEqual(len(sender.sent), 2)

        out.on_wake()
        self.assertEqual(out._last_r, -1)


if __name__ == "__main__":
    unittest.main()
