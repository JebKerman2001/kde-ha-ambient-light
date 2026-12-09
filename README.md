# kde-ha-ambient-light

Native Rust KDE Wayland (`org.kde.KWin.ScreenShot2`) ambient screen-color sync for Home Assistant RGB light strips.

## Features
- **Zero screencast indicator**: Captures directly via KWin `ScreenShot2` DBus into RAM without creating an XDG screencast session or triggering KDE's recording dot.
- **Smooth O(1) rolling average**: Averages sampled screen colors over a configurable window (`5.0s` default) with optional pastel blending and threshold/rate-limit gating.
- **Clean sleep/shutdown handling**: Uses `systemd-logind` `PrepareForSleep`/`PrepareForShutdown` with a `"delay"` inhibitor lock and provides `--off` for `ExecStopPost`.

## Quickstart

```bash
mkdir -p ~/.config/kde-ha-ambient
cp config.example.toml ~/.config/kde-ha-ambient/config.toml
chmod 600 ~/.config/kde-ha-ambient/config.toml
cargo build --release
./target/release/kde-ha-ambient --status
./target/release/kde-ha-ambient
```

## Tests

```bash
cargo test
```
