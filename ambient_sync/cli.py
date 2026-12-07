"""CLI dispatcher for ambient-sync (--hook, --off, --status, daemon)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import socket
import sys
import urllib.request
from pathlib import Path

from .config import load_config


def run_off(config_path: str | None = None) -> int:
    """Fast synchronous turn-off for enabled outputs (zero Qt/requests imports)."""
    cfg = load_config(config_path)
    if cfg.k104_keyboard.enabled:
        from .outputs.k104_driver import turn_off_k104

        turn_off_k104()
    if cfg.home_assistant.enabled:
        from .outputs.home_assistant import turn_off_home_assistant

        turn_off_home_assistant(cfg.home_assistant)
    return 0


def run_status(config_path: str | None = None) -> int:
    """Print resolved configuration, active outputs, and live hardware/server probes."""
    cfg = load_config(config_path)
    print(f"Config file: {cfg.config_path} ({'exists' if cfg.config_path.is_file() else 'using defaults'})")
    print(
        f"Sources: screen={cfg.screen.enabled}, agents={cfg.agents.enabled}, "
        f"llama_server={cfg.llama_server.enabled}"
    )
    print(
        f"Outputs: k104_keyboard={cfg.k104_keyboard.enabled}, "
        f"home_assistant={cfg.home_assistant.enabled}"
    )

    if cfg.k104_keyboard.enabled:
        from .outputs.k104_driver import find_device

        try:
            dev = find_device()
            print(f"K104 hidraw: {dev}")
        except FileNotFoundError as exc:
            print(f"K104 hidraw: not found ({exc})")

    if cfg.llama_server.enabled:
        base_url = cfg.llama_server.url.strip().rstrip("/")
        if "://" not in base_url:
            base_url = f"http://{base_url}"
        try:
            with urllib.request.urlopen(f"{base_url}/v1/models", timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            models = [
                f"{m.get('id')} ({(m.get('status') or {}).get('value', '?')})"
                for m in data.get("data", [])
                if isinstance(m, dict)
            ]
            print(f"llama-server ({base_url}): reachable, {len(models)} model(s)")
            for m in models:
                print(f"  - {m}")
        except Exception as exc:
            print(f"llama-server ({base_url}): unreachable ({exc})")

    if cfg.home_assistant.enabled:
        token_state = "set" if cfg.home_assistant.token else "MISSING"
        print(
            f"Home Assistant: {cfg.home_assistant.url} | "
            f"entity={cfg.home_assistant.entity_id} | token={token_state}"
        )

    return 0


def run_daemon(
    config_path: str | None = None,
    debug: bool = False,
    launcher_path: str | None = None,
) -> int:
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="[%(levelname)s] %(name)s: %(message)s",
    )

    from PyQt6.QtCore import QSocketNotifier
    from PyQt6.QtWidgets import QApplication

    from .app import MonitorSyncApp
    from .platform.setup import (
        ensure_agy_hooks_installed,
        ensure_desktop_file_installed,
        ensure_kde_dnd_disabled,
        ensure_systemd_dropin_installed,
    )

    target = launcher_path or os.path.abspath(sys.argv[0])
    if Path(target).is_file():
        ensure_agy_hooks_installed(f"{sys.executable} {target} --hook")
        ensure_desktop_file_installed(f"{sys.executable} {target}")
        ensure_systemd_dropin_installed(f"{sys.executable} {target} --off")
    ensure_kde_dnd_disabled()

    lock_socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        lock_socket.bind("\0ha_monitor_sync_single_instance_lock")
    except OSError:
        print("Another instance is already running. Exiting.")
        return 0

    cfg = load_config(config_path)
    app = QApplication(sys.argv)
    app.setApplicationName("ha-monitor-sync")
    app.setDesktopFileName("ha-monitor-sync")
    app.setQuitOnLastWindowClosed(False)
    controller = MonitorSyncApp(app, cfg)

    app.aboutToQuit.connect(controller.cleanup)

    sig_r, sig_w = socket.socketpair()
    sig_r.setblocking(False)
    sig_w.setblocking(False)
    signal.set_wakeup_fd(sig_w.fileno(), warn_on_full_buffer=False)

    sig_notifier = QSocketNotifier(sig_r.fileno(), QSocketNotifier.Type.Read, app)

    def on_signal_wakeup() -> None:
        try:
            sig_r.recv(16)
        except OSError:
            pass
        controller.cleanup()
        app.quit()

    sig_notifier.activated.connect(on_signal_wakeup)

    def handle_signal(sig, frame) -> None:
        pass

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGHUP, handle_signal)

    return app.exec()


def main(argv: list[str] | None = None, launcher_path: str | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    if raw_args and raw_args[0] == "--hook":
        from .hooks import main as hooks_main

        return hooks_main(raw_args[1:])

    parser = argparse.ArgumentParser(
        prog="ambient-sync",
        description="Modular ambient light and peripheral status sync daemon.",
    )
    parser.add_argument("--config", help="Path to TOML configuration file.")
    parser.add_argument("--off", action="store_true", help="Turn off enabled outputs and exit.")
    parser.add_argument("--status", action="store_true", help="Print status of config, hardware, and servers.")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging.")
    args = parser.parse_args(raw_args)

    if args.off:
        return run_off(args.config)
    if args.status:
        return run_status(args.config)
    return run_daemon(config_path=args.config, debug=args.debug, launcher_path=launcher_path)
