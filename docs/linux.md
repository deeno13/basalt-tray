# Basalt Tray on Linux

Basalt Tray ships with first-class native menu-bar integration for **Omarchy (4.5 / 4.6+)** and a shared zero-dependency Linux control helper (`linux/basalt-ctl.py`) that also powers **Waybar** and CLI workflows on other distros.

## Omarchy (Native `omarchy-shell` Plugin)

The Omarchy plugin runs directly inside `omarchy-shell` (no second Quickshell process), adapts live to every Omarchy theme and transparent bar via `Commons.Color` and `Style` tokens, and polls `127.0.0.1` in-process with zero subprocess spawning per tick.

### Dependencies

- Omarchy 4.5 / 4.6+ (`omarchy-shell` / Quickshell)
- Python 3 (standard library only; used by `linux/basalt-ctl.py` for detached server launch, `/proc` listener verification, and opening files/Web UI)
- `xdg-utils` (`xdg-open`, installed by default on Omarchy)
- A local installation of [Basalt](https://github.com/jesdga95/basalt) or [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada)

### Install

```bash
omarchy plugin add https://github.com/deeno13/basalt-tray.git --enable
```

For local development from a checkout:

```bash
ln -s /path/to/basalt-tray ~/.config/omarchy/plugins/io.github.deeno13.basalt-tray
omarchy-shell shell rescanPlugins
omarchy plugin enable io.github.deeno13.basalt-tray
```

### Validate locally

```bash
omarchy plugin validate .
qmllint -I "$OMARCHY_PATH/shell" linux/omarchy/*.qml
```

### Usage & Shortcuts

- **Left-click** the bar emblem to open the live telemetry & model-switcher panel.
- **Right-click** (or middle-click) to open the Basalt Web UI (`http://127.0.0.1:<port>/`).
- **Keyboard inside the panel:** `m` toggles the model list, `j`/`k` or `Up`/`Down` moves through items, `Enter`/`Space` activates, `s`/`1` switches to Simple view, `a`/`2` switches to Advanced view, `w` opens Web UI, `r` refreshes, and `Esc` closes the open list or panel.
- **IPC toggle:** `omarchy-shell shell toggle io.github.deeno13.basalt-tray`

### Widget Settings (`~/.config/omarchy/shell.json`)

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `installRoot` | string | `""` | Absolute path to Basalt/Basalt-Ada (defaults to `BASALT_TRAY_ROOT`, then probes `~/Basalt-Ada`, `~/basalt-ada`, `~/Basalt`, `~/basalt`, `/opt/basalt-ada`, `/opt/basalt`) |
| `pollIntervalSec` | integer (`1–30`) | `3` | Telemetry poll interval in seconds |
| `barDisplay` | `icon` \| `rate` \| `vram` | `icon` | Show emblem only, or pair it with decode `tok/s` or VRAM% on horizontal bars |
| `defaultView` | `simple` \| `advanced` | `simple` | Initial panel density |

### Remove

```bash
omarchy plugin remove io.github.deeno13.basalt-tray
```

## Waybar & Other Wayland Bars (Hyprland / Sway / Niri)

See [linux/waybar/README.md](../linux/waybar/README.md) for a drop-in `custom/basalt` Waybar configuration backed by `linux/basalt-ctl.py`.

## Safety & Linux Process Verification

- All HTTP calls connect strictly to `127.0.0.1:<port>` with no proxy and no HTTP redirects.
- **Start server** launches `<root>/bin/basalt serve --config <abs_config> --lazy` detached from the UI, appending output to `${XDG_CACHE_HOME:-~/.cache}/basalt/tray-server.log`.
- **Stop server** resolves the listening socket inode from `/proc/net/tcp` and `/proc/net/tcp6`, maps it to a unique PID via `/proc/<pid>/fd/*`, and verifies `/proc/<pid>/cmdline` contains `-m serve.server`, `--engine-bin <engine>`, and `--config <config>` before running `/v1/unload` → `/pause {"unload":true}` → `SIGTERM` (with `/wake {}` recovery if anything refuses or stays busy).

## Phase 2 Roadmap: Cross-Distro Desktop Tray (GNOME / KDE / COSMIC / X11)

For full non-Omarchy desktop environments that do not run `omarchy-shell` or Waybar, Phase 2 adds a native compiled Linux binary reusing the Blood core (`state.blood`, `server.blood`, `contract.blood`) with:

1. A `linux` FFI link target in `package.blood` backed by `linux.c` (POSIX loopback sockets + `/proc` listener verification).
2. A StatusNotifierItem (D-Bus) system tray icon compatible with KDE Plasma, GNOME (AppIndicator), COSMIC, and Sway/Hyprland trays.
3. A lightweight GTK4/Cairo flyout panel (`gtk4-layer-shell` on Wayland, normal popup fallback on X11) matching the Windows/Omarchy visual layout.
