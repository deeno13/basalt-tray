# Basalt Tray on Linux

Basalt Tray ships with first-class native menu-bar integration for **Omarchy (4.5 / 4.6+)** and a shared zero-dependency Linux control helper (`linux/basalt-ctl.py`) that also powers **Waybar** and CLI workflows on other distros.

## Omarchy (Native `omarchy-shell` Plugin)

The Omarchy plugin runs directly inside `omarchy-shell` (no second Quickshell process), adapts live to every Omarchy theme and transparent bar via `Commons.Color` and `Style` tokens, and polls `127.0.0.1` via `linux/basalt-ctl.py` with streaming response size caps and per-action deadlines.

### Dependencies

- Omarchy 4.5 / 4.6+ (`omarchy-shell` / Quickshell)
- Python 3 (standard library only; used by `linux/basalt-ctl.py` for detached server launch, `/proc` listener verification, XDG preferences, and opening files/Web UI)
- `xdg-utils` (`xdg-open`, installed by default on Omarchy)
- Optional: `zenity`, `kdialog`, or `yad` for the native folder picker dialog (falls back cleanly to an inline path input inside the panel if none is installed)
- A local installation of [Basalt](https://github.com/jesdga95/basalt) or [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada)

### Install

```bash
omarchy plugin add https://github.com/deeno13/basalt-tray.git --enable
```

Enabling the plugin automatically starts it with `omarchy-shell` on every login — no separate autostart unit is needed.

For local development from a checkout:

```bash
ln -s /path/to/basalt-tray ~/.config/omarchy/plugins/io.github.deeno13.basalt-tray
omarchy-shell shell rescanPlugins
omarchy plugin enable io.github.deeno13.basalt-tray
```

### Basalt Folder Auto-Detection & Picker

Basalt Tray resolves your installation folder automatically in order:

1. Widget `installRoot` setting in `~/.config/omarchy/shell.json` (if set)
2. `BASALT_TRAY_ROOT` environment variable
3. Saved folder from **More → Choose Basalt folder…** (`${XDG_CONFIG_HOME:-~/.config}/basalt-tray/config.json`)
4. Auto-detected from `basalt` on `PATH`, then `~/Basalt-Ada`, `~/basalt-ada`, `~/Basalt`, `~/basalt`, `~/.local/share/basalt-ada`, `~/.local/share/basalt`, `/opt/basalt-ada`, `/opt/basalt`, `/usr/local/share/basalt`

When no Basalt folder is found automatically, click the model selector or **More → Choose Basalt folder…** to pick it via your desktop folder dialog (or the built-in inline path field if no dialog tool is installed).

### Validate Locally

```bash
omarchy plugin validate .
qmllint -I "$OMARCHY_PATH/shell" linux/omarchy/*.qml
python3 -m unittest -v linux/tests/test_basalt_ctl.py
```

### Usage & Shortcuts

- **Left-click** the bar emblem to open the live telemetry & model-switcher panel.
- **Right-click** (or middle-click) to open the Basalt Web UI (`http://127.0.0.1:<port>/`).
- **Simple / Advanced view:** Toggling inside the panel is remembered across `omarchy-shell` restarts in `${XDG_CONFIG_HOME:-~/.config}/basalt-tray/config.json` (unless `defaultView` is pinned to `simple` or `advanced` in `shell.json`).
- **Keyboard inside the panel:** `m` toggles the model list, `j`/`k` or `Up`/`Down` moves through items, `Enter`/`Space` activates, `s`/`1` switches to Simple view, `a`/`2` switches to Advanced view, `w` opens Web UI, `r` refreshes, and `Esc` closes the open drawer or panel.
- **IPC toggle:** `omarchy-shell io.github.deeno13.basalt-tray toggle`

### Adapter aliases

Omarchy lists each **Adapter** below its base, even if it comes first in `basalt_config.json`. Click an alias or select it with the keyboard to load the shared engine. The checkmark stays on the base. **Unload shared engine** affects every alias on that base. Your client chooses the adapter per request with the `model` field.

The helper keeps the original `config-info` list of `models` and adds `modelBases`, a mapping from adapter aliases to base names. For live status and verified stop, it uses the server’s `parent` links to listed bases. Stop checks for loading rows before requesting one unload per loaded engine.

### Widget Settings (`~/.config/omarchy/shell.json`)

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `installRoot` | string | `""` | Optional override path (leave blank to auto-detect or pick via **More → Choose Basalt folder…**) |
| `pollIntervalSec` | integer (`1–30`) | `3` | Telemetry poll interval in seconds |
| `barDisplay` | `icon` \| `rate` \| `vram` | `icon` | Show emblem only, or pair it with decode `tok/s` or VRAM% on horizontal bars |
| `defaultView` | `auto` \| `simple` \| `advanced` | `auto` | Remember last toggled view (`auto`), or always open in a fixed view |

### Remove

```bash
omarchy plugin remove io.github.deeno13.basalt-tray
rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/basalt-tray"
```

## Waybar & Other Wayland Bars (Hyprland / Sway / Niri)

See [linux/waybar/README.md](../linux/waybar/README.md) for a drop-in `custom/basalt` Waybar configuration backed by `linux/basalt-ctl.py`. Because Waybar starts with your compositor session, no extra startup daemon is required.

## Safety & Linux Process Verification

- All HTTP calls connect strictly to `127.0.0.1:<port>` with no proxy and no HTTP redirects.
- **API-only ports** still support start and monitoring. The helper reports code `15` for unavailable Web UI, load, unload and verified stop actions. Omarchy shows the message in the panel. See [restoring shared-port controls](../README.md#api-only-mode). The 0.12 Linux checks use a loopback fixture without a GPU or running Omarchy desktop.
- **Start server** launches `<root>/bin/basalt serve --config <abs_config> --lazy` detached from the UI, appending output to `${XDG_CACHE_HOME:-~/.cache}/basalt/tray-server.log`.
- **Stop server** resolves the listening socket inode from `/proc/net/tcp` and `/proc/net/tcp6`, maps it to a unique PID via `/proc/<pid>/fd/*`, and verifies `/proc/<pid>/cmdline` contains `-m serve.server`, `--engine-bin <engine>`, and `--config <config>` before running `/v1/unload` → `/pause {"unload":true}` → `SIGTERM`. An unsupported unload ends the attempt before pause. The helper reserves five seconds of the 45-second stop deadline for `/wake` if pause or termination fails. If recovery cannot be confirmed, the helper warns that the server may still be paused.

## Phase 2 Roadmap: Cross-Distro Desktop Tray (GNOME / KDE / COSMIC / X11)

For full non-Omarchy desktop environments that do not run `omarchy-shell` or Waybar, Phase 2 adds a native compiled Linux binary reusing the Blood core (`state.blood`, `server.blood`, `contract.blood`) with:

1. A `linux` FFI link target in `package.blood` backed by `linux.c` (POSIX loopback sockets + `/proc` listener verification).
2. A StatusNotifierItem (D-Bus) system tray icon compatible with KDE Plasma, GNOME (AppIndicator), COSMIC, and Sway/Hyprland trays.
3. A lightweight GTK4/Cairo flyout panel (`gtk4-layer-shell` on Wayland, normal popup fallback on X11) matching the Windows/Omarchy visual layout.
