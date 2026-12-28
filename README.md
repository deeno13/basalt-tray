<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-dark.png">
    <img src="docs/img/logo-light.png" alt="Basalt Tray" width="72">
  </picture>
</p>

<h1 align="center">Basalt Tray</h1>

<p align="center">
  A lightweight system tray &amp; menu-bar companion for <a href="https://github.com/jesdga95/basalt">Basalt</a> and <a href="https://github.com/KurrynDev13/Basalt-Ada">Basalt-Ada</a> on Windows and Linux (Omarchy &amp; Waybar).<br>
  Monitor inference speeds and memory, switch models, and control your local server from your desktop bar.
</p>

<p align="center">
  <a href="https://github.com/deeno13/basalt-tray/releases/latest"><img src="https://img.shields.io/github/v/release/deeno13/basalt-tray?style=flat-square" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Linux%20(Omarchy)-0078D6?style=flat-square" alt="Windows x64 and Linux (Omarchy)">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4c1?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#themes-and-views">Themes &amp; views</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#compatibility">Compatibility</a> ·
  <a href="#building-from-source">Build from source</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/demo-dark.webp">
    <img src="docs/img/demo-light.webp" alt="Basalt Tray animated demo showing live decode and prefill charts, hexagonal VRAM and RAM meters, model switching, Simple and Advanced views, and the More menu" width="390">
  </picture>
</p>

Basalt Tray connects to a separate local installation of Basalt or Basalt-Ada and bundles no inference engine or model weights.

## Features

- **Live inference telemetry** — Glance at decode and prefill speeds (`tok/s`) alongside hexagonal VRAM and system RAM meters. Expand to **Advanced** for rolling 40-poll charts of decode, prefill, GPU and CPU utilization, plus GPU temperature, power draw against limit, queued requests, KV context usage, cache reuse, and total requests served.
- **Two-click model switching** — Pick any model alias from your `basalt_config.json` to load, swap, or unload directly from the panel. Loading a model starts the lazy server automatically if it isn't running yet.
- **Instant Web UI & server control** — Left-click the tray icon to open the Basalt Web UI; right-click for the live panel, server start/stop, config file, logs folder, or exiting the tray without stopping the server.
- **Native Windows craft** — Drawn locally with Win32 (no browser runtime), automatically follows Windows dark/light themes, per-monitor DPI scaling, keyboard navigation, and Windows reduced-motion settings.
- **Local and cautious** — Talks strictly over `127.0.0.1` and verifies the exact Basalt server process before stopping it.

### Tray icon states

The top layer of the notification icon reflects your server at a glance (hover for live VRAM, RAM, and decode rate):

| Icon | State | Meaning |
| :---: | :--- | :--- |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-off-dark.png"><img src="docs/img/status-off-light.png" width="22" alt="Stopped"></picture> | **Stopped** | Server is stopped or unreachable (the tooltip distinguishes a failed response from a stopped listener) |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-idle-dark.png"><img src="docs/img/status-idle-light.png" width="22" alt="Idle"></picture> | **Idle** | Server is running with no model loaded |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-loaded-dark.png"><img src="docs/img/status-loaded-light.png" width="22" alt="Loaded"></picture> | **Loaded** | A model is loaded and ready for inference |

## Quick start

### Linux — Omarchy (4.5 / 4.6+)

**Dependencies:** Omarchy 4.5 / 4.6+ (`omarchy-shell`), Python 3 (stdlib only), `xdg-open`, and a local [Basalt](https://github.com/jesdga95/basalt) or [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) installation.

```bash
omarchy plugin add https://github.com/deeno13/basalt-tray.git --enable
```

Left-click the bar emblem to open the telemetry & model-switcher panel; right-click to open the Basalt Web UI. Configure `installRoot`, `pollIntervalSec`, `barDisplay` (`icon` | `rate` | `vram`), or `defaultView` (`simple` | `advanced`) in your Omarchy widget settings.

To remove the plugin:

```bash
omarchy plugin remove io.github.deeno13.basalt-tray
```

See [docs/linux.md](docs/linux.md) and [linux/waybar/README.md](linux/waybar/README.md) for Waybar integration, local plugin validation, and the cross-distro Linux roadmap.

### Windows

**Prerequisites:** Windows 10/11 x64 and a working local installation of [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) (or [Basalt](https://github.com/jesdga95/basalt)).

1. **Get `basalt-tray.exe`** — Download the latest archive from [Releases](https://github.com/deeno13/basalt-tray/releases) (or [build from source](#building-from-source)).
2. **Launch the tray** — Run `basalt-tray.exe`. Starting the tray only polls your server; it won't launch or load anything until you ask.
   - By default it looks for `bin\basalt.exe` and `basalt_config.json` under `C:\Basalt-Ada`. If you installed elsewhere, set `BASALT_TRAY_ROOT` (see [Configuration](#configuration)).
3. **Click the tray icon** — **Left-click** to open the Basalt Web UI (`http://127.0.0.1:8080/` by default), or **right-click** to open the live panel.

## Themes and views

Basalt Tray follows your Windows app theme automatically and remembers whether you prefer **Simple** or **Advanced** view.

<p align="center">
  <img src="docs/img/themes.png" alt="Basalt Tray in Windows dark mode (Advanced view) and light mode (model switcher open)" width="760">
</p>

## Configuration

### Custom install location

If Basalt-Ada (or Basalt) is not installed in `C:\Basalt-Ada`, set `BASALT_TRAY_ROOT` to the absolute installation folder before launching the tray:

```powershell
$env:BASALT_TRAY_ROOT = 'C:\Program Files\Basalt-Ada'
.\basalt-tray.exe
```

If you start the tray automatically at sign-in, set `BASALT_TRAY_ROOT` as a Windows user environment variable so it applies across sessions. Keep your local config and logs outside this repository.

### Port detection & telemetry notes

- **Server port:** Read from `server.port` in `basalt_config.json` on each poll, command, and Web UI launch (falls back to `8080` if missing or unreadable). Connections always use `127.0.0.1`, regardless of the server's bind address.
- **Rates:** Decode and prefill show live throughput when active, or the most recent usable request labeled **Last** (prefill requires at least 512 new prompt tokens; a dash means no reading yet).
- **Multi-GPU systems:** VRAM, power, and power limits are summed across GPUs, while utilization and temperature report the highest GPU.

### Start with Windows (optional)

Press `Win + R`, run `shell:startup`, and place a shortcut to `basalt-tray.exe` in the folder that opens.

<details>
<summary>Alternative: register via Windows Registry (<code>HKCU\...\Run</code>)</summary>

Create a string value named `BasaltAdaTray` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` with its data set to the full path of `basalt-tray.exe` in double quotes. Delete that value to disable automatic startup.

</details>

### Keyboard navigation

| Keys | Action |
| :--- | :--- |
| `Tab` / Arrow keys | Move focus between controls or list items |
| `Enter` / `Space` | Activate the focused button or model |
| `Esc` | Close an open list, then close the panel |

Clicking outside the panel also dismisses it. Turning off **Animation effects** in Windows Settings disables panel motion.

## Compatibility

| Engine | Status | Notes |
| :--- | :--- | :--- |
| [Basalt-Ada v0.11.0-ada.3](https://github.com/KurrynDev13/Basalt-Ada/releases/tag/v0.11.0-ada.3) | **Tested** | Verified on Windows x64 |
| [Basalt v0.11.0](https://github.com/jesdga95/basalt/tree/v0.11.0) | **Unverified** | Matching [HTTP routes](https://github.com/jesdga95/basalt/blob/v0.11.0/serve/handler.py) and [config options](https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/index.md); Windows process detection and shutdown need testing |

> [!NOTE]
> **Using upstream Basalt on Blackwell (Windows x64)?** Community testing is welcome — if you try Basalt Tray against upstream Basalt, please [open an issue](https://github.com/deeno13/basalt-tray/issues) with what works or needs adjustment.

The tray expects the local API and Web UI on the same port without authentication.

<details>
<summary>How Basalt Tray communicates with the server</summary>

- **Polling:** Every 3 seconds, a background worker requests `GET /v1/models` and (best-effort) `GET /metrics`. Only `data[].status.value == "loaded"` marks an alias active. A second worker runs commands without blocking the UI.
- **Starting the server:** **Start server** launches `bin\basalt.exe serve --config <absolute config path> --lazy` in your install directory. Server output is logged to `%USERPROFILE%\.cache\basalt\tray-server.log` alongside Basalt's engine logs.
- **Loading & unloading:** Sends `POST /v1/load` and `POST /v1/unload` with `{"model":"<alias>"}`. Unloading keeps the listener running.
- **Stopping the server safely:** Because this Basalt release has no HTTP shutdown route, **Stop server** verifies a matching local Python `-m serve.server` process with your installation's engine and config arguments. It requests unload, sends `POST /pause` with `{"unload":true}`, waits for confirmation, and only then terminates the verified listener. If pause or stop fails, it sends `POST /wake` with `{}` to resume admission; unverified listeners are left untouched.
- **Preferences & single instance:** Remembers Simple vs. Advanced in `HKCU\Software\BasaltTray\Advanced`, and enforces one tray instance per Windows session.

</details>

## Building from source

Install [Blood 0.0.25 for Windows x86-64](https://github.com/anomalyco/blood/releases/tag/v0.0.25), LLVM (with Clang and LLD), Visual Studio C++ Build Tools, and the Windows SDK. With `blood.exe` and `clang.exe` on your `PATH` (and `BLOOD_CC` pointing to `clang.exe` if needed), run:

```powershell
blood check
blood test --release
blood build --release --opt z -o "$env:TEMP\basalt-tray.exe"
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full verification suite (C callback and layout tests, offline panel renderer, fake server, flicker checks, and regenerating README media).

## Credits and license

- [Basalt](https://github.com/jesdga95/basalt) by Jesús Gulfo and contributors is the upstream inference engine whose console inspired the tray's ember palette, monospaced readouts, and hexagonal memory meters.
- [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) by KurrynDev13 and contributors adapts Basalt for NVIDIA Ada Lovelace GPUs.
- [Blood](https://github.com/anomalyco/blood) by Anomaly powers server communication and command handling; the panel and layered icon are drawn locally with Win32.

This is an independent community project, unaffiliated with either engine team. Their names identify the software the tray targets, and neither project's logo is bundled.

Basalt Tray is licensed under the [MIT License](LICENSE). [Basalt](https://github.com/jesdga95/basalt/blob/v0.11.0/LICENSE) and [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.11.0-ada.3/LICENSE) share the same [upstream MIT notice](notices/basalt-MIT.txt) and must be installed separately under their own terms.

When redistributing `basalt-tray.exe`, include `LICENSE` and the `notices/` directory, which preserves the [Blood license](notices/blood/LICENSE), [Unicode license](notices/blood/UNICODE-LICENSE.txt), and [third-party notices](notices/blood/THIRD-PARTY-NOTICES.md) from the Blood 0.0.25 toolchain.
