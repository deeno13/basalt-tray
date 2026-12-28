<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-dark.png">
    <img src="docs/img/logo-light.png" alt="Basalt Tray" width="72">
  </picture>
</p>

<h1 align="center">Basalt Tray</h1>

<p align="center">
  A lightweight Windows system tray companion for <a href="https://github.com/jesdga95/basalt">Basalt</a> and <a href="https://github.com/KurrynDev13/Basalt-Ada">Basalt-Ada</a>.<br>
  Monitor inference speeds and memory, switch models, and control your local server from the notification area.
</p>

<p align="center">
  <a href="https://github.com/deeno13/basalt-tray/releases/latest"><img src="https://img.shields.io/github/v/release/deeno13/basalt-tray?style=flat-square" alt="Latest release"></a>
  <a href="https://github.com/deeno13/basalt-tray/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/deeno13/basalt-tray/ci.yml?branch=main&style=flat-square&label=CI" alt="CI status"></a>
  <img src="https://img.shields.io/badge/platform-Windows%20x64-0078D6?style=flat-square" alt="Windows x64">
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
- **Zero-terminal setup** — Automatically finds your Basalt folder (or pick it in Explorer via **More → Choose Basalt folder…**), and toggle **More → Start with Windows** with one click.
- **Native Windows craft** — Drawn locally with Win32 (~320 KB, no browser runtime), automatically follows Windows dark/light themes, per-monitor DPI scaling, keyboard navigation, and Windows reduced-motion settings.
- **Local and cautious** — Talks strictly over `127.0.0.1` and verifies the exact Basalt server process before stopping it.

### Tray icon states

The top layer of the notification icon reflects your server at a glance (hover for live VRAM, RAM, and decode rate):

| Icon | State | Meaning |
| :---: | :--- | :--- |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-off-dark.png"><img src="docs/img/status-off-light.png" width="22" alt="Stopped"></picture> | **Stopped** | Server is stopped or unreachable (the tooltip distinguishes a failed response from a stopped listener) |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-idle-dark.png"><img src="docs/img/status-idle-light.png" width="22" alt="Idle"></picture> | **Idle** | Server is running with no model loaded |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/img/status-loaded-dark.png"><img src="docs/img/status-loaded-light.png" width="22" alt="Loaded"></picture> | **Loaded** | A model is loaded and ready for inference |

## Quick start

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

Basalt Tray follows your Windows app theme automatically and remembers whether you prefer **Simple** or **Advanced** view.

<p align="center">
  <img src="docs/img/themes.png" alt="Basalt Tray in Windows dark mode (Advanced view) and light mode (model switcher open)" width="760">
</p>

## Configuration & tips

- **Basalt folder:** Automatically resolved in order — saved folder from **More → Choose Basalt folder…**, the folder containing `basalt-tray.exe`, `C:\Basalt-Ada`, or `C:\Basalt`.
- **Start with Windows:** Toggle **More → Start with Windows** (adds or removes a standard per-user sign-in entry for `basalt-tray.exe`).
- **Server port:** Automatically read from `server.port` in `basalt_config.json` on each poll, command, and Web UI launch (falls back to `8080` if missing or unreadable).
- **Rates & multi-GPU:** Decode and prefill show live throughput when active, or the most recent usable request labeled **Last** (prefill requires at least 512 new prompt tokens; a dash means no reading yet). On multi-GPU systems, VRAM, power, and power limits are summed across GPUs, while utilization and temperature report the highest GPU.

### Keyboard navigation

| Keys | Action |
| :--- | :--- |
| `Tab` / Arrow keys | Move focus between controls or list items |
| `Enter` / `Space` | Activate the focused button or model |
| `Esc` | Close an open list, then close the panel |

Clicking outside the panel also dismisses it. Turning off **Animation effects** in Windows Settings disables panel motion.

<details>
<summary>Advanced: override the Basalt folder via environment variable</summary>

For scripts or testing multiple installations, setting `BASALT_TRAY_ROOT` overrides the saved and auto-detected folder for that session:

```powershell
$env:BASALT_TRAY_ROOT = 'C:\Program Files\Basalt-Ada'
.\basalt-tray.exe
```

</details>

## Trust and privacy

- **No admin rights, no drivers, no background services:** Runs as a normal Windows user process.
- **Zero telemetry and strictly local:** Connects only to `127.0.0.1` with proxies and HTTP redirects disabled. It never phones home or sends data off your machine.
- **Clean removal:** Uncheck **More → Start with Windows**, exit the tray, and delete the extracted folder.
- **Verifiable builds:** Release archives include `SHA256SUMS.txt` and GitHub build provenance attestations (`gh attestation verify <archive>.zip -R deeno13/basalt-tray`), or you can compile the executable yourself from this repository.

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
- **Starting the server:** **Start server** launches `bin\basalt.exe serve --config <absolute config path> --lazy` in your Basalt folder. Server output is logged to `%USERPROFILE%\.cache\basalt\tray-server.log` alongside Basalt's engine logs.
- **Loading & unloading:** Sends `POST /v1/load` and `POST /v1/unload` with `{"model":"<alias>"}`. Unloading keeps the listener running.
- **Stopping the server safely:** Because this Basalt release has no HTTP shutdown route, **Stop server** verifies a matching local Python `-m serve.server` process with your installation's engine and config arguments. It requests unload, sends `POST /pause` with `{"unload":true}`, waits for confirmation, and only then terminates the verified listener. If pause or stop fails, it sends `POST /wake` with `{}` to resume admission; unverified listeners are left untouched.
- **Preferences & single instance:** Stores view and folder preferences under `HKCU\Software\BasaltTray`, optional sign-in startup under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\BasaltAdaTray`, and enforces one tray instance per Windows session.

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
