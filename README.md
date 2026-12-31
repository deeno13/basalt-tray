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
  <a href="https://github.com/deeno13/basalt-tray/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/deeno13/basalt-tray/ci.yml?branch=main&style=flat-square&label=CI" alt="CI status"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20x64%20%7C%20Linux%20(Omarchy)-0078D6?style=flat-square" alt="Windows x64 and Linux (Omarchy)">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-4c1?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#features">Features</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#themes-and-views">Themes &amp; views</a> ·
  <a href="#trust-and-privacy">Trust &amp; privacy</a> ·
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
- **Zero-terminal setup** — Automatically finds your Basalt folder on both Windows and Linux (or pick it via **More → Choose Basalt folder…**). Starts at login automatically when enabled on Omarchy, or via one-click **More → Start with Windows**.
- **Native desktop craft** — Drawn locally with Win32 (~320 KB, no browser runtime) on Windows and runs natively inside `omarchy-shell` on Omarchy (following every Omarchy theme, transparent bar, font scale, and reduced-motion setting).
- **Local and cautious** — Talks strictly over `127.0.0.1` and verifies the exact Basalt server process before stopping it.

### Tray icon states

The top layer of the bar/tray emblem reflects your server at a glance (hover for live VRAM, RAM, and decode rate):

| Icon | State | Meaning |
| :---: | :--- | :--- |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-off-dark.png"><img src="docs/img/status-off-light.png" width="22" alt="Stopped"></picture> | **Stopped** | Server is stopped or unreachable (the tooltip distinguishes a failed response from a stopped listener) |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-idle-dark.png"><img src="docs/img/status-idle-light.png" width="22" alt="Idle"></picture> | **Idle** | Server is running with no model loaded |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-loaded-dark.png"><img src="docs/img/status-loaded-light.png" width="22" alt="Loaded"></picture> | **Loaded** | A model is loaded and ready for inference |

## Quick start

### Linux — Omarchy (4.5 / 4.6+)

**Dependencies:** Omarchy 4.5 / 4.6+ (`omarchy-shell`), Python 3 (standard library only), `xdg-open`, and a local [Basalt](https://github.com/jesdga95/basalt) or [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) installation.

1. **Install and enable:**
   ```bash
   omarchy plugin add https://github.com/deeno13/basalt-tray.git --enable
   ```
   Enabling the plugin starts it automatically with `omarchy-shell` on every login and polls your server without launching anything until you ask.
2. **Select your Basalt folder (only if not auto-detected):**
   - Click the Basalt emblem in the bar and choose **More → Choose Basalt folder…** (uses your desktop folder picker or an inline path input, saved to `~/.config/basalt-tray/config.json`).
3. **Use from the bar:**
   - **Left-click** the emblem to open the live panel, switch models, or toggle **Simple** / **Advanced** view.
   - **Right-click** (or middle-click) to open the Basalt Web UI (`http://127.0.0.1:8080/` by default).

To remove the plugin:

```bash
omarchy plugin remove io.github.deeno13.basalt-tray
```

See [docs/linux.md](docs/linux.md) and [linux/waybar/README.md](linux/waybar/README.md) for Omarchy widget settings (`barDisplay`, `pollIntervalSec`, `installRoot`, `defaultView`), Waybar integration, and the cross-distro Linux roadmap.

### Windows

**Prerequisites:** Windows 10/11 x64 and a working local installation of [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) (or [Basalt](https://github.com/jesdga95/basalt)).

1. **Download** the latest `basalt-tray-v*-windows-x64.zip` from [Releases](https://github.com/deeno13/basalt-tray/releases) and extract it anywhere (or right inside your Basalt folder).
2. **Run `basalt-tray.exe`.** Starting the tray only checks your server; it never launches or loads anything until you ask.
   - If your Basalt installation isn't in the same folder, `C:\Basalt-Ada`, or `C:\Basalt`, right-click the tray icon and choose **More → Choose Basalt folder…** to select it once.
3. **Use from the notification area:**
   - **Left-click** the tray icon to open the Basalt Web UI (`http://127.0.0.1:8080/` by default).
   - **Right-click** the tray icon to open the live panel, switch models, or toggle **More → Start with Windows**.

> [!NOTE]
> **Windows SmartScreen:** Because releases are currently unsigned indie binaries, Windows may show *"Windows protected your PC"* on first launch. Every release starting from `v0.2.0` is built directly from this public repository by GitHub Actions with `SHA256SUMS.txt` and verifiable [build provenance attestations](#trust-and-privacy).

## Themes and views

Basalt Tray follows your Windows or Omarchy theme automatically and remembers whether you prefer **Simple** or **Advanced** view.

<p align="center">
  <img src="docs/img/themes.png" alt="Basalt Tray in Windows dark mode (Advanced view) and light mode (model switcher open)" width="760">
</p>

## Configuration & tips

- **Basalt folder:** Automatically resolved in order:
  - **Linux / Omarchy:** Widget `installRoot` setting (if set), `BASALT_TRAY_ROOT`, saved folder from **More → Choose Basalt folder…** (`~/.config/basalt-tray/config.json`), `basalt` on `PATH`, or standard locations (`~/Basalt-Ada`, `~/basalt-ada`, `~/Basalt`, `~/basalt`, `~/.local/share/basalt*`, `/opt/basalt*`).
  - **Windows:** `BASALT_TRAY_ROOT`, saved folder from **More → Choose Basalt folder…**, the folder containing `basalt-tray.exe`, `C:\Basalt-Ada`, or `C:\Basalt`.
- **Autostart:** Enabled automatically with `omarchy-shell` on Omarchy; on Windows, toggle **More → Start with Windows**.
- **Server port:** Automatically read from `server.port` in `basalt_config.json` on each poll, command, and Web UI launch (falls back to `8080` if missing or unreadable).
- **Rates & multi-GPU:** Decode and prefill show live throughput when active, or the most recent usable request labeled **Last** (prefill requires at least 512 new prompt tokens; a dash means no reading yet). On multi-GPU systems, VRAM, power, and power limits are summed across GPUs, while utilization and temperature report the highest GPU.

### Keyboard navigation

| Keys | Action |
| :--- | :--- |
| `Tab` / Arrow keys (`j`/`k` on Omarchy) | Move focus between controls or list items |
| `Enter` / `Space` | Activate the focused button or model |
| `Esc` | Close an open list, then close the panel |

Clicking outside the panel also dismisses it. Turning off animations in Windows Settings or Omarchy (`omarchy toggle animations`) disables panel motion.

<details>
<summary>Advanced: override the Basalt folder via environment variable</summary>

For scripts or testing multiple installations, setting `BASALT_TRAY_ROOT` overrides the saved and auto-detected folder for that session:

```powershell
# Windows
$env:BASALT_TRAY_ROOT = 'C:\Program Files\Basalt-Ada'
.\basalt-tray.exe
```

```bash
# Linux
BASALT_TRAY_ROOT="$HOME/Basalt" python3 linux/basalt-ctl.py status
```

</details>

## Trust and privacy

- **No admin rights, no drivers, no background services:** Runs as a normal user process (or directly inside `omarchy-shell` on Omarchy).
- **Zero telemetry and strictly local:** Connects only to `127.0.0.1` with proxies and HTTP redirects disabled. It never phones home or sends data off your machine.
- **Clean removal:** On Omarchy, run `omarchy plugin remove io.github.deeno13.basalt-tray` (and optionally delete `~/.config/basalt-tray`). On Windows, uncheck **More → Start with Windows**, exit the tray, and delete the extracted folder.
- **Verifiable builds:** Windows release archives include `SHA256SUMS.txt` and GitHub build provenance attestations (`gh attestation verify <archive>.zip -R deeno13/basalt-tray`), or you can compile the executable yourself from this repository.

## Compatibility

| Engine | Status | Notes |
| :--- | :--- | :--- |
| [Basalt-Ada v0.12.0-ada.3](https://github.com/KurrynDev13/Basalt-Ada/tree/v0.12.0-ada.3) | **Windows server checked** | Shared port and [API-only mode](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.12.0-ada.3/serve/handler_server.py#L109) via CLI and config. Simulated model switching. No live GPU test. |
| [Basalt v0.12.0](https://github.com/jesdga95/basalt/tree/v0.12.0) | **Source and fixtures** | [Listener routes](https://github.com/jesdga95/basalt/blob/v0.12.0/serve/handler.py#L109), model aliases and startup metrics recovery. No live GPU test. |
| [Basalt-Ada v0.11.0-ada.3](https://github.com/KurrynDev13/Basalt-Ada/releases/tag/v0.11.0-ada.3) | **Tested** | Verified on Windows x64; Linux helper & `/proc` verification unit-tested |
| [Basalt v0.11.0](https://github.com/jesdga95/basalt/tree/v0.11.0) | **Unverified** | Matching [HTTP routes](https://github.com/jesdga95/basalt/blob/v0.11.0/serve/handler.py) and [config options](https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/index.md); community testing welcome on Blackwell (Windows & Linux) |

Full control requires the local API and Web UI on the same port without authentication. The 0.12 checks include tagged source, an in-memory Windows test server and a Linux loopback fixture.

On Windows, we also ran the installed Ada server with `--lazy` on isolated loopback ports. The Python helper and separate WinHTTP probes confirmed routing and metrics recovery. The stock `--mock-engine` returned HTTP 200 with `"status":"unsupported"` on unload. A stateful test backend exercised load → unload → load with named aliases. These checks did not exercise the desktop UI or load GPU weights.

### Adapters and shared engines

On Windows and Omarchy, the picker indents [Basalt 0.12 adapter aliases](https://github.com/jesdga95/basalt/blob/v0.12.0/docs/configuration/adapters.md) under their configured `base`. Selecting **Qwen4-agent** sends that exact name to Basalt. If it shares **Qwen4**’s engine, the checkmark stays on **Qwen4**. **Unload shared engine** unloads it for every alias in the group.

Choose the adapter in each client request with `"model": "Qwen4-agent"`. Loading an alias in the tray does not change other requests. A model with its own always-on adapter and no `base` remains an ordinary model row.

### API-only mode

Basalt-Ada's `--no-ui` (or `"no-ui": true` in the `server` object of `basalt_config.json`) disables the dashboard and model controls. A separate `--web-port` also leaves these routes off the API port. When the server is stopped, the tray checks `server.no-ui` and `server.web-port` (also spelled `no_ui` and `web_port`) before starting it for a load. **Start server** and monitoring remain available. The tray explains why **Web UI**, **Load**, **Unload** and **Stop server** are unavailable. Safe stop requires the server's pause and unload routes.

To restore controls, let active requests finish and stop Basalt from the terminal or service that launched it. Remove `--no-ui` and set `server.no-ui` (also spelled `server.no_ui`) to `false` or remove it. For a split listener, remove `web-port` and `web-host` from the launch options and config. Restart with the Web UI and API on the same loopback port.

<details>
<summary>How Basalt Tray communicates with the server</summary>

- **Polling:** Every 3 seconds, polls `GET /v1/models` and (best-effort) `GET /metrics`. The first loaded row identifies the displayed engine. A listed `parent` identifies the shared base for status and safe stop. Rows without that link retain their own names, including on 0.11.x. The tray reads metrics once per poll. A startup `503` from `/metrics` leaves model status intact. The next poll retries automatically.
- **Checking controls:** Before opening the Web UI or using a control, the tray checks `OPTIONS /v1/load`. A `204` takes precedence over the config. A `404` paired with a `204` from `OPTIONS /v1/models` identifies an API-only port even when the flag was supplied on the command line. Inconclusive results fall back to the config.
- **Starting the server:** **Start server** launches `bin/basalt serve --config <absolute config path> --lazy` (`bin\basalt.exe` on Windows) in your Basalt folder. Server output is logged to `~/.cache/basalt/tray-server.log` (`%USERPROFILE%\.cache\basalt\tray-server.log` on Windows) alongside Basalt's engine logs.
- **Loading & unloading:** Sends `POST /v1/load` and `POST /v1/unload` with `{"model":"<alias>"}`. Unloading keeps the listener running. If the server reports an unsupported unload, the tray reports failure and a stop attempt ends before pause or termination.
- **Stopping the server safely:** Because this Basalt release has no HTTP shutdown route, **Stop server** verifies a matching local Python `-m serve.server` process with your installation's `--engine-bin` and `--config` arguments (via `/proc` on Linux or `GetExtendedTcpTable` + `NtQueryInformationProcess` on Windows). It requests unload, sends `POST /pause` with `{"unload":true}`, waits for confirmation, and only then terminates the verified listener (`SIGTERM` on Linux). If pause or stop fails, it sends `POST /wake` with `{}` to resume admission; unverified listeners are left untouched.
- **Preferences & single instance:** Stores view and folder preferences under `~/.config/basalt-tray/config.json` on Linux (XDG) or `HKCU\Software\BasaltTray` on Windows.

</details>

## Building from source

Install [Blood 0.0.25 for Windows x86-64](https://github.com/anomalyco/blood/releases/tag/v0.0.25), LLVM (with Clang and LLD), Visual Studio C++ Build Tools, and the Windows SDK. With `blood.exe` and `clang.exe` on your `PATH` (and `BLOOD_CC` pointing to `clang.exe` if needed), run:

```powershell
blood check
blood test --release
blood build --release --opt z -o "$env:TEMP\basalt-tray.exe"
```

For Linux unit tests:

```bash
python3 -m unittest -v linux/tests/test_basalt_ctl.py
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full verification suite and [docs/linux.md](docs/linux.md) for Omarchy validation commands.

## Credits and license

- [Basalt](https://github.com/jesdga95/basalt) by Jesús Gulfo and contributors is the upstream inference engine whose console inspired the tray's ember palette, monospaced readouts, and hexagonal memory meters.
- [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) by KurrynDev13 and contributors adapts Basalt for NVIDIA Ada Lovelace GPUs.
- [Blood](https://github.com/anomalyco/blood) by Anomaly powers Windows server communication and command handling; the Windows panel and layered icon are drawn locally with Win32, and the Omarchy plugin runs natively inside `omarchy-shell`.

This is an independent community project, unaffiliated with either engine team. Their names identify the software the tray targets, and neither project's logo is bundled.

Basalt Tray is licensed under the [MIT License](LICENSE). [Basalt](https://github.com/jesdga95/basalt/blob/v0.11.0/LICENSE) and [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.11.0-ada.3/LICENSE) share the same [upstream MIT notice](notices/basalt-MIT.txt) and must be installed separately under their own terms.

When redistributing `basalt-tray.exe`, include `LICENSE` and the `notices/` directory, which preserves the [Blood license](notices/blood/LICENSE), [Unicode license](notices/blood/UNICODE-LICENSE.txt), and [third-party notices](notices/blood/THIRD-PARTY-NOTICES.md) from the Blood 0.0.25 toolchain.
