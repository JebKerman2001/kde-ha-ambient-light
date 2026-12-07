"""Typed TOML configuration loader with environment variable overrides."""

from __future__ import annotations

import logging
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import RGB

log = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "ambient-sync" / "config.toml"


@dataclass(slots=True)
class HomeAssistantConfig:
    enabled: bool = False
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
    enabled: bool = True
    sample_interval_sec: float = 0.5
    output_name: str = "auto"


@dataclass(slots=True)
class AgentsConfig:
    enabled: bool = True
    waiting_debounce_ms: int = 700
    notification_timeout_sec: int = 15
    stale_agent_timeout_sec: int = 45
    local_stale_timeout_sec: int = 390


@dataclass(slots=True)
class LlamaServerConfig:
    enabled: bool = True
    url: str = "http://127.0.0.1:8080"
    poll_active_sec: float = 0.25
    poll_loaded_sec: float = 0.5
    poll_idle_sec: float = 1.5
    poll_unreachable_sec: float = 5.0


@dataclass(slots=True)
class K104KeyboardConfig:
    enabled: bool = True
    base_color: RGB = (255, 255, 255)
    refresh_interval_sec: float = 3.0
    neon_keys: tuple[str, ...] = ("num+", "numenter")
    argon_carbon_keys: tuple[str, ...] = ("num0",)
    hydrogen_keys: tuple[str, ...] = ("numlock", "num/", "num*", "num-")
    local_keys: tuple[str, ...] = (
        "num1", "num2", "num3", "num4", "num5",
        "num6", "num7", "num8", "num9", "num.",
    )


@dataclass(slots=True)
class AppConfig:
    home_assistant: HomeAssistantConfig = field(default_factory=HomeAssistantConfig)
    screen: ScreenConfig = field(default_factory=ScreenConfig)
    agents: AgentsConfig = field(default_factory=AgentsConfig)
    llama_server: LlamaServerConfig = field(default_factory=LlamaServerConfig)
    k104_keyboard: K104KeyboardConfig = field(default_factory=K104KeyboardConfig)
    config_path: Path = DEFAULT_CONFIG_PATH


def resolve_config_path(explicit_path: str | Path | None = None) -> Path:
    """Resolve config file path from explicit arg, AMBIENT_SYNC_CONFIG, or default."""
    if explicit_path:
        return Path(explicit_path).expanduser()
    env_path = os.environ.get("AMBIENT_SYNC_CONFIG", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_CONFIG_PATH


def _parse_rgb(raw: Any, default: RGB) -> RGB:
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        try:
            return (
                max(0, min(255, int(raw[0]))),
                max(0, min(255, int(raw[1]))),
                max(0, min(255, int(raw[2]))),
            )
        except (TypeError, ValueError):
            pass
    return default


def _parse_keys(raw: Any, default: tuple[str, ...]) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(str(k).strip().lower() for k in raw if str(k).strip())
    return default


def _apply_section(dc: Any, data: dict[str, Any]) -> None:
    for key, val in data.items():
        if not hasattr(dc, key):
            continue
        cur = getattr(dc, key)
        if key == "base_color":
            setattr(dc, key, _parse_rgb(val, cur))
        elif key.endswith("_keys"):
            setattr(dc, key, _parse_keys(val, cur))
        elif isinstance(cur, bool):
            setattr(dc, key, bool(val))
        elif isinstance(cur, int):
            setattr(dc, key, int(val))
        elif isinstance(cur, float):
            setattr(dc, key, float(val))
        elif isinstance(cur, str):
            setattr(dc, key, str(val))


def load_config(explicit_path: str | Path | None = None) -> AppConfig:
    """Load configuration from TOML file and apply environment overrides."""
    path = resolve_config_path(explicit_path)
    cfg = AppConfig(config_path=path)

    if path.is_file():
        try:
            with path.open("rb") as f:
                raw = tomllib.load(f)
            if isinstance(raw, dict):
                for section_name in (
                    "home_assistant",
                    "screen",
                    "agents",
                    "llama_server",
                    "k104_keyboard",
                ):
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
    if env_llama := os.environ.get("LLAMA_SERVER_URL", "").strip():
        cfg.llama_server.url = env_llama

    return cfg
