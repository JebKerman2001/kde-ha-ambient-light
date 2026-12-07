"""Typed TOML configuration loader for kde-ha-ambient."""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "kde-ha-ambient" / "config.toml"


@dataclass(slots=True)
class HomeAssistantConfig:
    enabled: bool = True
    url: str = "http://homeassistant.local:8123"
    token: str = ""
    entity_id: str = "light.ambient_strip"
    pastel: bool = True
    rolling_window_sec: float = 5.0
    dispatch_interval_sec: float = 0.8
    color_threshold: int = 8
    transition_sec: float = 0.5


@dataclass(slots=True)
class ScreenConfig:
    sample_interval_sec: float = 0.5
    output_name: str = "auto"


@dataclass(slots=True)
class AppConfig:
    home_assistant: HomeAssistantConfig = field(default_factory=HomeAssistantConfig)
    screen: ScreenConfig = field(default_factory=ScreenConfig)
    config_path: Path = DEFAULT_CONFIG_PATH


def resolve_config_path(explicit_path: str | Path | None = None) -> Path:
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("AMBIENT_SYNC_CONFIG", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_CONFIG_PATH


def _apply_section(dc: Any, data: dict[str, Any]) -> None:
    for key, val in data.items():
        if not hasattr(dc, key):
            continue
        cur = getattr(dc, key)
        if isinstance(cur, bool):
            setattr(dc, key, bool(val))
        elif isinstance(cur, int):
            setattr(dc, key, int(val))
        elif isinstance(cur, float):
            setattr(dc, key, float(val))
        elif isinstance(cur, str):
            setattr(dc, key, str(val))


def load_config(explicit_path: str | Path | None = None) -> AppConfig:
    path = resolve_config_path(explicit_path)
    cfg = AppConfig(config_path=path)

    if path.is_file():
        try:
            with path.open("rb") as f:
                raw = tomllib.load(f)
            if isinstance(raw, dict):
                for section_name in ("home_assistant", "screen"):
                    section_data = raw.get(section_name)
                    if isinstance(section_data, dict):
                        _apply_section(getattr(cfg, section_name), section_data)
        except Exception as exc:
            log.warning("Failed to parse config %s: %s", path, exc)

    if env_url := os.environ.get("HA_URL", "").strip():
        cfg.home_assistant.url = env_url
    if env_token := os.environ.get("HA_TOKEN", "").strip():
        cfg.home_assistant.token = env_token
    if env_entity := os.environ.get("HA_ENTITY", "").strip():
        cfg.home_assistant.entity_id = env_entity

    return cfg
