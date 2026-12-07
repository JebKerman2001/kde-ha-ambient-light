# kde-ha-ambient-light

Low-overhead KDE Wayland (`org.kde.KWin.ScreenShot2`) and X11 (`mss`) ambient screen-color sync for Home Assistant RGB light strips.

## Features
- **Zero screencast indicator**: Captures directly via KWin `ScreenShot2` DBus into RAM without creating an XDG screencast session or triggering KDE's recording dot.
- **Smooth O(1) rolling average**: Averages sampled screen colors over a configurable window (`5.0s` default) with optional pastel blending and threshold/rate-limit gating.
- **Clean sleep/shutdown handling**: Uses `systemd-logind` `PrepareForSleep`/`PrepareForShutdown` with a `"delay"` inhibitor lock and provides `--off` for `ExecStopPost`.

## Quickstart

```bash
mkdir -p ~/.config/kde-ha-ambient
cp config.example.toml ~/.config/kde-ha-ambient/config.toml
chmod 600 ~/.config/kde-ha-ambient/config.toml
python3 -m kde_ha_ambient --status
python3 -m kde_ha_ambient
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```
