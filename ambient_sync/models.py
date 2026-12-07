"""Shared data types, state constants, and color definitions."""

from dataclasses import dataclass, field

RGB = tuple[int, int, int]

OLLAMA_STATES = ("ollama_ram", "ollama_fast", "ollama_heavy")
OLLAMA_DONE_STATES = ("local_done", "local_error")

STATE_PRIORITY = {
    "error": 7,
    "waiting": 6,
    "ollama_heavy": 5,
    "ollama_fast": 4,
    "ollama_ram": 3,
    "running": 2,
    "done": 1,
    "idle": 0,
}

KB_STATE_COLORS: dict[str, RGB] = {
    "running": (0, 190, 255),
    "waiting": (255, 165, 0),
    "error": (255, 0, 0),
    "done": (0, 255, 60),
    "ollama_ram": (0, 255, 220),
    "ollama_fast": (180, 0, 255),
    "ollama_heavy": (255, 0, 220),
    "local_done": (0, 255, 60),
    "local_error": (255, 0, 0),
}

IDLE_RGB: RGB = (240, 235, 225)


@dataclass(slots=True)
class SyncContext:
    """Snapshot passed from sources to outputs on each sync tick."""

    mode: str
    screen_rgb: tuple[float, float, float]
    has_screen_sample: bool
    conv_records: list[dict] = field(default_factory=list)
    local_items: dict[str, str] = field(default_factory=dict)
    local_reachable: bool = False
