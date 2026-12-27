# Basalt Tray

Basalt Tray is an independent Windows x64 companion for [Basalt](https://github.com/jesdga95/basalt) users. Monitor inference, switch models and manage a local server from the notification area. The tray connects to a separate installation and includes no inference engine or model weights.

## Compatibility and credits

- [Basalt](https://github.com/jesdga95/basalt) by Jesús Gulfo and contributors is the upstream inference engine. Its console inspired the tray's ember palette, monospaced readings and hexagonal memory meters.
- [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) by KurrynDev13 and contributors adapts Basalt for NVIDIA Ada Lovelace GPUs. The tray has been tested with [Basalt-Ada v0.11.0-ada.3](https://github.com/KurrynDev13/Basalt-Ada/releases/tag/v0.11.0-ada.3) on Windows x64.
- Upstream [Basalt v0.11.0](https://github.com/jesdga95/basalt/tree/v0.11.0) has corresponding [HTTP routes](https://github.com/jesdga95/basalt/blob/v0.11.0/serve/handler.py) and [configuration options](https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/index.md). Runtime compatibility, including Windows process detection and shutdown, remains unverified. The tray expects the local API and Web UI on the same port without authentication.
- [Blood](https://github.com/anomalyco/blood) by Anomaly handles server communication and commands. The panel and its layered icon are original and drawn locally with Win32.

This community project is independent of both engine teams. Their names identify the software the tray targets. Neither project's logo is bundled.

## Setup

The tray looks for `bin\basalt.exe` and `basalt_config.json` under `C:\Basalt-Ada`. If you installed Basalt-Ada elsewhere, set `BASALT_TRAY_ROOT` to the absolute installation directory before starting the tray. For example, in PowerShell you can run

```powershell
$env:BASALT_TRAY_ROOT = 'C:\Program Files\Basalt-Ada'
.\basalt-tray.exe
```

For automatic startup, set the same variable in your Windows user environment. Keep your local configuration and logs outside the repository.

The tray reads `server.port` from `basalt_config.json` for each poll, command and Web UI launch. If the file is unreadable or the port is missing or invalid, it uses the [Basalt-Ada default](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.11.0-ada.3/docs/configuration/index.md#server) of `8080`. Connections always use `127.0.0.1`, regardless of the server's bind address.

## Usage

Starting the tray only polls the server. Click the icon to open the Web UI (by default, http://127.0.0.1:8080/) or right-click to open the live panel. The icon's top layer shows the state: gray means stopped or unreachable, orange means idle, and green means a model is loaded. The tooltip distinguishes a failed response from a stopped listener.

- Every three seconds a worker sends `GET /v1/models` and, best-effort, `GET /metrics`. Only `data[].status.value == "loaded"` marks an alias active. A second worker handles commands without blocking the panel.
- **Simple** shows decode and prefill rates, plus VRAM and system RAM in GiB. The hexagons show the fraction in use. Rates use live data when available and otherwise the most recent usable request, marked **Last**. Prefill needs at least 512 new prompt tokens. A dash means no reading.
- **Advanced** adds charts of the last 40 polls for decode, prefill, GPU and CPU, plus GPU temperature, GPU power against its limit, queued requests, context tokens in use, cache reuse and requests served. Cache reuse is the share of prompt tokens the server reports as reused. On multi-GPU systems the tray sums VRAM, power and power limits, and shows the highest utilization and temperature. The tray saves the view in `HKCU\Software\BasaltTray\Advanced`.
- Select the model name at the top of the panel to load another alias from the current config or unload the current one. **More** offers the server, config, logs and exit commands that apply to the current state. Tab or the arrow keys move focus, and Enter or Space activates a button. Escape closes an open list, then the panel. Clicking outside also closes the panel. Turning off **Animation effects** in Windows settings also turns off the panel's motion.
- **Start server** runs `bin\basalt.exe serve --config <absolute config path> --lazy` in the installation directory. The server keeps its configured bind address. The tray talks only to loopback. Server output goes to `%USERPROFILE%\.cache\basalt\tray-server.log` alongside Basalt's engine log directories.
- Loading a model starts the lazy server if necessary and waits for readiness. Load and unload send `POST /v1/load` and `POST /v1/unload` with `{"model":"<alias>"}`. Unloading leaves the listener running.
- **Stop server** requires a matching local Python `-m serve.server` listener with this installation's engine and config arguments. It requests unload first, then `POST /pause` with `{"unload":true}` to prevent further work. This release lacks an HTTP shutdown route. After Basalt confirms unload or no loaded model, Windows terminates only the verified listener. A failed pause or stop triggers `POST /wake` with `{}` to resume admission. An unverified listener is left alone.
- **Exit tray, keep server** removes only the icon and tray process. It leaves any sign-in entry unchanged.

## Build and verify

Install [Blood 0.0.25 for Windows x86-64](https://github.com/anomalyco/blood/releases/tag/v0.0.25), LLVM with Clang and LLD, Visual Studio C++ Build Tools and the Windows SDK. Run these commands from the repository root in PowerShell. Adjust the example tool paths to match your installation.

```powershell
$blood = "$env:LOCALAPPDATA\Programs\blood-0.0.25-windows-x86_64\bin\blood.exe"
$env:Path = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin;$env:Path"
$env:BLOOD_CC = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin\clang.exe"
& $blood check
& $blood lint
& $blood test --release
clang.exe -Wall -Wextra -Werror -fuse-ld=lld tests\callbacks.c -o "$env:TEMP\tray-callbacks.exe" -luser32 -lshell32 -lgdi32 -liphlpapi -ladvapi32 -lgdiplus
& "$env:TEMP\tray-callbacks.exe"
clang.exe -Wall -Wextra -Werror -fuse-ld=lld tests\layout.c -o "$env:TEMP\tray-layout.exe" -luser32
& "$env:TEMP\tray-layout.exe"
& $blood build --release --opt z -o "$env:TEMP\basalt-tray.exe"
```

Blood tests use JSON fixtures and an in-memory server, so they cover starting, stopping and loading without touching a real one. They also check that `contract.h` and `contract.blood`, the names and numbers that the C and Blood sides share, still match. `tests\layout.c` covers the panel's lists, layout and hit testing without opening a window. `tests\callbacks.c` exercises Windows callbacks, keyboard focus and one drawn frame on a hidden test window. No test sends commands to a server.

### Look at the panel

The files in `tools\` help when you change how the panel looks or moves. `tools\sheet.c` draws its states and animations in both themes to PNG files without opening a window, and prints the time per frame.

```powershell
$pictures = New-Item -ItemType Directory -Force "$env:TEMP\tray-pictures"
clang.exe -O2 -Wall -Wextra -Werror -fuse-ld=lld tools\sheet.c -o "$env:TEMP\tray-sheet.exe" -luser32 -lshell32 -lgdi32 -liphlpapi -ladvapi32 -lgdiplus
& "$env:TEMP\tray-sheet.exe" $pictures
```

To try a build without a GPU or a real server, run `tools\fake_server.py` with Python 3 and leave it open. It answers on port 18099 with made-up models and readings. In another window, exit any running tray, then start the build with the folder the server printed:

```powershell
$env:BASALT_TRAY_ROOT = "$env:TEMP\basalt-tray-fake"
$tray = Start-Process "$env:TEMP\basalt-tray.exe" -PassThru
.\tools\drive.ps1 -ProcId $tray.Id -Clicks 1,3 -Out "$env:TEMP\tray-panel.png" -Esc
.\tools\flicker.ps1 -ProcId $tray.Id
```

`drive.ps1` opens the panel, clicks the controls you list and saves a screenshot, which includes whatever is behind the panel. `flicker.ps1` needs the dark theme and fails if a button flashes bright while the panel changes. Keep the mouse still while they run.

### Update an installed copy

To update, exit the running tray first, then replace your installed copy of `basalt-tray.exe` with the verified build. The single-instance mutex is local to the Windows session.

After restarting the tray, right-click the icon, switch views and watch the chart update. Open the model selector to check the aliases, then dismiss the list and panel. Reopen the panel to check that the view was remembered. Left-click once and confirm the browser opens the local Web UI. Icon registration alone cannot verify click delivery.

## Optional sign-in startup

To launch the tray at sign-in, create a string value named `BasaltAdaTray` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. Set its data to the full path of the installed `basalt-tray.exe` in double quotes. Remove that value to disable automatic startup.

## License and notices

Basalt Tray is available under the [MIT license](LICENSE). [Basalt](https://github.com/jesdga95/basalt/blob/v0.11.0/LICENSE) and [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.11.0-ada.3/LICENSE) carry the same [upstream MIT notice](notices/basalt-MIT.txt). Install either engine separately under its own terms.

When distributing the tray executable, include `LICENSE` and the `notices/` directory. It preserves the [Blood license](notices/blood/LICENSE), [Unicode license](notices/blood/UNICODE-LICENSE.txt) and [third-party notices](notices/blood/THIRD-PARTY-NOTICES.md) from the Blood 0.0.25 toolchain. The toolchain's full notice list covers components beyond those used by this tray.
