"""Tests for ambient_sync.outputs.k104_keyboard."""

import types
import unittest

from ambient_sync.config import AgentsConfig, K104KeyboardConfig
from ambient_sync.models import KB_STATE_COLORS
from ambient_sync.outputs import k104_driver
from ambient_sync.outputs.k104_keyboard import K104KeyboardOutput


class K104KeyboardTests(unittest.TestCase):
    def _make_kb(self):
        sent = []
        fake_driver = types.SimpleNamespace(
            KEY_MAP=k104_driver.KEY_MAP,
            find_device=lambda: "/dev/null",
            send_frame=lambda fd, frame: sent.append((fd, list(frame))),
        )
        kb = K104KeyboardOutput(
            K104KeyboardConfig(refresh_interval_sec=3.0),
            AgentsConfig(waiting_debounce_ms=700, notification_timeout_sec=15),
            driver=fake_driver,
        )
        kb._fd = 999
        kb._close_fd = lambda: setattr(kb, "_fd", None)
        return kb, sent

    def test_periodic_refresh_and_on_wake(self):
        kb, sent = self._make_kb()
        white = [(255, 255, 255)] * 126

        kb.apply_frame(white, now_tick=1.0)
        self.assertEqual(len(sent), 1)

        kb.apply_frame(list(white), now_tick=2.0)
        self.assertEqual(len(sent), 1)

        kb.apply_frame(list(white), now_tick=4.1)
        self.assertEqual(len(sent), 2)

        kb.on_wake()
        kb._fd = 999
        kb.apply_frame(white, now_tick=4.2)
        self.assertEqual(len(sent), 3)

    def test_sticky_local_slots_and_cloud_buckets(self):
        kb, _ = self._make_kb()
        records = [
            {"id": "c1", "state": "running", "ts": 100.0, "model": "Gemini 4 Neon", "active_tools": {}},
            {"id": "c2", "state": "waiting", "ts": 99.0, "model": "Argon", "active_tools": {}},
        ]
        frame = kb.build_frame(
            records,
            now_unix=100.0,
            ollama_items={"slot-a": "ollama_fast", "slot-b": "ollama_heavy"},
            ollama_reachable=True,
        )
        km = k104_driver.KEY_MAP
        self.assertEqual(frame[km["num+"]], KB_STATE_COLORS["running"])
        self.assertEqual(frame[km["num0"]], KB_STATE_COLORS["waiting"])
        self.assertEqual(frame[km["num1"]], KB_STATE_COLORS["ollama_fast"])
        self.assertEqual(frame[km["num2"]], KB_STATE_COLORS["ollama_heavy"])

        # Freeing slot-a must not shift slot-b from num2
        frame2 = kb.build_frame(
            [],
            now_unix=101.0,
            ollama_items={"slot-b": "ollama_heavy"},
            ollama_reachable=True,
        )
        self.assertEqual(frame2[km["num1"]], (255, 255, 255))
        self.assertEqual(frame2[km["num2"]], KB_STATE_COLORS["ollama_heavy"])


if __name__ == "__main__":
    unittest.main()
