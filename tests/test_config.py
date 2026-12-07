"""Tests for kde_ha_ambient.config."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kde_ha_ambient.config import load_config


class ConfigTests(unittest.TestCase):
    def test_missing_config_returns_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(Path(tmp) / "missing.toml")
        self.assertTrue(cfg.home_assistant.enabled)
        self.assertEqual(cfg.home_assistant.token, "")
        self.assertEqual(cfg.screen.output_name, "auto")

    def test_toml_loading_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_text(
                '[home_assistant]\nurl = "http://127.0.0.1:8123"\n'
                'token = "abc"\nentity_id = "light.test"\n'
                '[screen]\noutput_name = "DP-1"\n',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"HA_TOKEN": "override_tok"}, clear=False):
                cfg = load_config(p)

        self.assertEqual(cfg.home_assistant.token, "override_tok")
        self.assertEqual(cfg.home_assistant.entity_id, "light.test")
        self.assertEqual(cfg.screen.output_name, "DP-1")


if __name__ == "__main__":
    unittest.main()
