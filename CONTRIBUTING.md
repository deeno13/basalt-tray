# Contributing to Basalt Tray

Thank you for your interest in contributing! Bug reports, upstream Basalt testing notes, and pull requests are all welcome.

## Project layout

| File / Folder | Role |
| :--- | :--- |
| `main.blood`, `state.blood`, `server.blood`, `host.blood` | Tray state machine, polling, config reading, and HTTP/server control in [Blood](https://github.com/anomalyco/blood) |
| `win32.c`, `panel.h`, `layout.h` | Native Win32 notification icon, owner-drawn flyout panel, layout math, and animations |
| `contract.blood`, `contract.h` | Shared constants and structs across the Blood / C boundary |
| `tests.blood`, `server_tests.blood`, `contract_tests.blood` | Blood unit tests (JSON fixtures, in-memory HTTP server, contract parity) |
| `tests/layout.c`, `tests/callbacks.c` | C tests for panel layout, hit testing, Windows callbacks, keyboard focus, and offscreen rendering |
| `tools/` | Offline UI rendering, fake server, automation, flicker checks, and README media generation |

## Prerequisites

- [Blood 0.0.25 for Windows x86-64](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
- LLVM with `clang.exe` and `lld`
- Visual Studio C++ Build Tools and the Windows SDK
- Optional: Python 3 (for `tools/fake_server.py`) and `ffmpeg` with `libwebp_anim` (for regenerating README animations via `tools/demo.c`)

## Build and verify

Run these commands from the repository root in PowerShell. Ensure `blood.exe` and `clang.exe` are on your `PATH`, or point `$blood` and `$env:BLOOD_CC` to your local installations:

```powershell
# Example if Blood and LLVM are installed under %LOCALAPPDATA%\Programs:
# $blood = "$env:LOCALAPPDATA\Programs\blood-0.0.25-windows-x86_64\bin\blood.exe"
# $env:Path = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin;$env:Path"
# $env:BLOOD_CC = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin\clang.exe"

$blood = "blood.exe"

& $blood check
& $blood lint
& $blood test --release

clang.exe -Wall -Wextra -Werror -fuse-ld=lld tests\callbacks.c -o "$env:TEMP\tray-callbacks.exe" -luser32 -lshell32 -lgdi32 -liphlpapi -ladvapi32 -lgdiplus -lole32
& "$env:TEMP\tray-callbacks.exe"

clang.exe -Wall -Wextra -Werror -fuse-ld=lld tests\layout.c -o "$env:TEMP\tray-layout.exe" -luser32
& "$env:TEMP\tray-layout.exe"

& $blood build --release --opt z -o "$env:TEMP\basalt-tray.exe"
```

### What the test suite covers

- **Blood tests** use JSON fixtures and an in-memory HTTP server, covering starting, stopping, polling, and loading without touching a real Basalt installation. They also verify that `contract.h` and `contract.blood` stay in sync.
- **`tests/layout.c`** verifies panel lists, layout coordinates, and hit testing without opening a window.
- **`tests/callbacks.c`** exercises Windows callbacks, keyboard focus, and a drawn frame on a hidden test window.
- No automated test sends commands to a live server.

## Visual and interactive testing tools

The scripts in `tools/` let you inspect panel rendering and motion without a GPU or a live Basalt server.

### Render state sheets (`tools/sheet.c`)

Draws every panel state and mid-animation frames in both dark and light themes to PNG files without opening a window, and reports per-frame render time and GDI object counts:

```powershell
$pictures = New-Item -ItemType Directory -Force "$env:TEMP\tray-pictures"
clang.exe -O2 -Wall -Wextra -Werror -fuse-ld=lld tools\sheet.c -o "$env:TEMP\tray-sheet.exe" -luser32 -lshell32 -lgdi32 -liphlpapi -ladvapi32 -lgdiplus -lole32
& "$env:TEMP\tray-sheet.exe" $pictures
```

### Drive a build against a fake server (`tools/fake_server.py`)

Run `tools\fake_server.py` with Python 3 and leave it open. It listens on port `18099` with synthetic models and telemetry, and prints a temporary folder to use as `BASALT_TRAY_ROOT`. In another PowerShell window, exit any running tray and launch your build:

```powershell
$env:BASALT_TRAY_ROOT = "$env:TEMP\basalt-tray-fake"
$tray = Start-Process "$env:TEMP\basalt-tray.exe" -PassThru
.\tools\drive.ps1 -ProcId $tray.Id -Clicks 1,3 -Out "$env:TEMP\tray-panel.png" -Esc
.\tools\flicker.ps1 -ProcId $tray.Id
```

- **`drive.ps1`** opens the panel, clicks the controls you list, prints accessibility text, and saves a screenshot (including whatever is behind the panel).
- **`flicker.ps1`** requires Windows apps in dark mode and fails if a button flashes bright while the panel transitions. Keep the mouse still while it runs.

### Regenerate README screenshots and demos (`tools/demo.c`)

When you change the panel design, you can regenerate the icons, dark/light showcase, and animated WebP demos in `docs/img/`:

```powershell
$raw = New-Item -ItemType Directory -Force "$env:TEMP\tray-demo"
clang.exe -O2 -Wall -Wextra -Werror -fuse-ld=lld tools\demo.c -o "$env:TEMP\tray-demo.exe" -luser32 -lshell32 -lgdi32 -liphlpapi -ladvapi32 -lgdiplus -lole32
& "$env:TEMP\tray-demo.exe" "docs\img" $raw.FullName

foreach ($mode in @('dark', 'light')) {
  ffmpeg -y -f rawvideo -pix_fmt bgra -s 550x885 -r 30 -i "$($raw.FullName)\demo-$mode.bgra" `
    -c:v libwebp_anim -lossless 1 -compression_level 4 -q:v 75 -loop 0 "docs\img\demo-$mode.webp"
}
```

## Updating and smoke-testing an installed copy

To replace an installed binary, exit the running tray first (the single-instance mutex `Local\BasaltAdaTray` is local to the Windows session), then swap in the verified `basalt-tray.exe`.

After restarting:

1. Right-click the tray icon, toggle between **Simple** and **Advanced**, and confirm the charts update.
2. Open the model selector to verify aliases from `basalt_config.json`, then press `Esc` twice to dismiss the list and panel.
3. Reopen the panel to confirm your selected view was remembered.
4. Left-click the tray icon once and confirm your browser opens the local Web UI (icon registration alone does not verify click delivery).

## Upstream Basalt testing

Basalt Tray is developed and tested against [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) on Windows x64. If you run upstream [Basalt](https://github.com/jesdga95/basalt) on NVIDIA Blackwell (Windows x64), please open an issue with your Basalt version, whether status polling and model loading work, and whether **Stop server** detects and terminates the listener cleanly.
