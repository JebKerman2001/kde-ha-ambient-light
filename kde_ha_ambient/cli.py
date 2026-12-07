"""CLI dispatcher for kde-ha-ambient."""

from __future__ import annotations

import argparse
import logging
import signal
import socket
import sys

from .config import load_config


def run_off(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    from .home_assistant import turn_off_home_assistant

    turn_off_home_assistant(cfg.home_assistant)
    return 0


def run_status(config_path: str | None = None) -> int:
    cfg = load_config(config_path)
    print(f"Config file: {cfg.config_path} ({'exists' if cfg.config_path.is_file() else 'using defaults'})")
    token_state = "set" if cfg.home_assistant.token else "MISSING"
    print(
        f"Home Assistant: {cfg.home_assistant.url} | "
        f"entity={cfg.home_assistant.entity_id} | token={token_state}"
    )
    print(
        f"Screen: interval={cfg.screen.sample_interval_sec}s | output={cfg.screen.output_name}"
    )
    return 0


def run_daemon(config_path: str | None = None, debug: bool = False) -> int:
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="[%(levelname)s] %(name)s: %(message)s",
    )

    from PyQt6.QtCore import QSocketNotifier
    from PyQt6.QtWidgets import QApplication

    from .app import AmbientApp

    lock_socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    try:
        lock_socket.bind("\0kde_ha_ambient_single_instance_lock")
    except OSError:
        print("Another instance is already running. Exiting.")
        return 0

    cfg = load_config(config_path)
    app = QApplication(sys.argv)
    app.setApplicationName("kde-ha-ambient")
    app.setQuitOnLastWindowClosed(False)
    controller = AmbientApp(app, cfg)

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kde-ha-ambient",
        description="KDE Wayland/X11 ambient screen-color sync for Home Assistant.",
    )
    parser.add_argument("--config", help="Path to TOML configuration file.")
    parser.add_argument("--off", action="store_true", help="Turn off the light and exit.")
    parser.add_argument("--status", action="store_true", help="Print resolved configuration.")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging.")
    args = parser.parse_args(argv)

    if args.off:
        return run_off(args.config)
    if args.status:
        return run_status(args.config)
    return run_daemon(config_path=args.config, debug=args.debug)
