"""Desktop, systemd user drop-in, KDE DND, and Antigravity hook auto-setup."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)


def ensure_agy_hooks_installed(hook_cmd: str) -> None:
    """Point ~/.gemini/config/hooks.json ha-light-sync entry to hook_cmd."""
    hooks_path = Path.home() / ".gemini" / "config" / "hooks.json"
    hooks_path.parent.mkdir(parents=True, exist_ok=True)

    existing: dict = {}
    if hooks_path.exists():
        try:
            loaded = json.loads(hooks_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception as exc:
            log.warning("Failed to parse existing %s: %s", hooks_path, exc)

    existing["ha-light-sync"] = {
        "enabled": True,
        "PreInvocation": [{"type": "command", "command": f"{hook_cmd} running", "timeout": 5}],
        "PostInvocation": [{"type": "command", "command": f"{hook_cmd} done", "timeout": 5}],
        "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f"{hook_cmd} pre_tool", "timeout": 5}]}],
        "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f"{hook_cmd} post_tool", "timeout": 5}]}],
        "Stop": [{"type": "command", "command": f"{hook_cmd} done", "timeout": 5}],
    }
    new_text = json.dumps(existing, indent=2)
    try:
        if not hooks_path.exists() or hooks_path.read_text(encoding="utf-8") != new_text:
            hooks_path.write_text(new_text, encoding="utf-8")
    except Exception as exc:
        log.warning("Hook auto-setup failed: %s", exc)


def ensure_kde_dnd_disabled() -> None:
    """Ensure KDE Plasma does not turn on Do Not Disturb when screencasting."""
    try:
        subprocess.run(
            [
                "kwriteconfig6",
                "--file", "plasmanotifyrc",
                "--group", "DoNotDisturb",
                "--key", "WhenScreenSharing", "false",
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        pass
    except Exception as exc:
        log.debug("kwriteconfig6 failed: %s", exc)


def ensure_desktop_file_installed(exec_cmd: str) -> None:
    """Ensure ha-monitor-sync.desktop is registered."""
    app_dir = Path.home() / ".local" / "share" / "applications"
    app_dir.mkdir(parents=True, exist_ok=True)
    desktop_file = app_dir / "ha-monitor-sync.desktop"
    content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=HA Monitor Sync\n"
        "Comment=Home Assistant Screen & Antigravity Ambient Light Sync\n"
        f"Exec={exec_cmd}\n"
        "Icon=monitor-symbolic\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "StartupWMClass=ha-monitor-sync\n"
    )
    if not desktop_file.exists() or desktop_file.read_text(encoding="utf-8") != content:
        try:
            desktop_file.write_text(content, encoding="utf-8")
            subprocess.run(
                ["update-desktop-database", str(app_dir)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            log.debug("Desktop file setup failed: %s", exc)


def ensure_systemd_dropin_installed(off_cmd: str) -> None:
    """Ensure systemd user drop-in runs --off after the autostart service stops."""
    dropin_dir = (
        Path.home()
        / ".config"
        / "systemd"
        / "user"
        / r"app-ha\x2dmonitor\x2dsync@autostart.service.d"
    )
    dropin_file = dropin_dir / "turnoff.conf"
    content = f"[Service]\nExecStopPost={off_cmd}\n"
    if not dropin_file.exists() or dropin_file.read_text(encoding="utf-8") != content:
        try:
            dropin_dir.mkdir(parents=True, exist_ok=True)
            dropin_file.write_text(content, encoding="utf-8")
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception as exc:
            log.debug("Systemd drop-in setup failed: %s", exc)
