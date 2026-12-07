"""Linux/KDE platform integration helpers for ambient-sync."""

from .power import PowerManager
from .setup import (
    ensure_agy_hooks_installed,
    ensure_desktop_file_installed,
    ensure_kde_dnd_disabled,
    ensure_systemd_dropin_installed,
)

__all__ = [
    "PowerManager",
    "ensure_agy_hooks_installed",
    "ensure_desktop_file_installed",
    "ensure_kde_dnd_disabled",
    "ensure_systemd_dropin_installed",
]
