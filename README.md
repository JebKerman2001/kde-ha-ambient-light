# ambient-sync

Modular ambient screen-color and AI agent status sync for Linux/KDE.

Each input source and output peripheral is isolated behind a clean config toggle and interface, so you can enable only the hardware you own (Home Assistant light strip, Thunderobot K104 RGB keyboard, or both) or add your own output sink.

## Architecture

```
Sources                          Core Context               Outputs (pluggable)
───────                          ────────────               ───────────────────
ScreenSampler (KWin/X11)  ──┐                          ┌──► HomeAssistantLightOutput
AgentStatusReader (hooks) ──┼──► SyncContext (100ms) ──┤
LlamaServerMonitor        ──┘                          └──► K104KeyboardOutput
```

- `ambient_sync/config.py` — Typed TOML config loader (`~/.config/ambient-sync/config.toml`) with environment overrides (`HA_URL`, `HA_TOKEN`, `HA_ENTITY`, `LLAMA_SERVER_URL`).
- `ambient_sync/hooks.py` — Stdlib-only Antigravity hook handler (`--hook`), zero Qt/requests overhead (~15ms).
- `ambient_sync/sources/` — `ScreenSampler` (KWin Wayland `ScreenShot2` or X11 `mss`), `AgentStatusReader` (`/tmp/agy_status/*.json` on tmpfs), `LlamaServerMonitor` (adaptive `/v1/models` + `/slots` poller).
- `ambient_sync/outputs/` — `Output` protocol with `HomeAssistantLightOutput` (O(1) rolling average + serialized HTTP worker) and `K104KeyboardOutput` (sticky numpad slot allocator + periodic HID keepalive).
- `ambient_sync/platform/` — `systemd-logind` `PrepareForSleep`/`PrepareForShutdown` listener with `"delay"` inhibitor lock and desktop/hook auto-setup.

## Quickstart

1. Copy the example config and edit it for your setup:
   ```bash
   mkdir -p ~/.config/ambient-sync
   cp config.example.toml ~/.config/ambient-sync/config.toml
   chmod 600 ~/.config/ambient-sync/config.toml
   ```
2. Disable any module you do not use by setting `enabled = false` in `config.toml`.
3. Check detected hardware and config:
   ```bash
   python3 -m ambient_sync --status
   ```
4. Run the tray daemon:
   ```bash
   python3 -m ambient_sync
   ```

## Thunderobot K104 (`258a:0049`) udev Rule

To allow non-root access to `/dev/hidrawN`:
```udev
KERNEL=="hidraw*", ATTRS{idVendor}=="258a", ATTRS{idProduct}=="0049", MODE="0660", GROUP="wheel", TAG+="uaccess"
```
Save to `/etc/udev/rules.d/99-thunderobot-k104.rules` and run `sudo udevadm control --reload-rules && sudo udevadm trigger`.

## Adding a New Output

Implement the `Output` protocol from `ambient_sync/outputs/__init__.py`:
- `name: str`
- `update(ctx: SyncContext) -> None`
- `turn_off() -> None`
- `on_wake() -> None`
- `close() -> None`

Register your output in `MonitorSyncApp._init_components()` in `ambient_sync/app.py`.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
