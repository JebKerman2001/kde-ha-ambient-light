"""Tests for ambient_sync.config."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ambient_sync.config import load_config


class ConfigTests(unittest.TestCase):
    def test_missing_config_returns_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(Path(tmp) / "missing.toml")
        self.assertFalse(cfg.home_assistant.enabled)
        self.assertEqual(cfg.home_assistant.token, "")
        self.assertTrue(cfg.k104_keyboard.enabled)
        self.assertEqual(cfg.k104_keyboard.base_color, (255, 255, 255))

    def test_toml_loading_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_text(
                '[home_assistant]\nenabled = true\nurl = "http://127.0.0.1:8123"\n'
                'token = "abc"\nentity_id = "light.test"\n'
                '[k104_keyboard]\nbase_color = [10, 20, 300]\n',
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ,
                {"HA_TOKEN": "override_tok", "LLAMA_SERVER_URL": "http://127.0.0.1:9999"},
                clear=False,
            ):
                cfg = load_config(p)

        self.assertTrue(cfg.home_assistant.enabled)
        self.assertEqual(cfg.home_assistant.token, "override_tok")
        self.assertEqual(cfg.home_assistant.entity_id, "light.test")
        self.assertEqual(cfg.llama_server.url, "http://127.0.0.1:9999")
        self.assertEqual(cfg.k104_keyboard.base_color, (10, 20, 255))


if __name__ == "__main__":
    unittest.main()
