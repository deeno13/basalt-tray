# Basalt Tray

Basalt Tray is a native Windows x64 app for managing a local Basalt-Ada server from the notification area. It targets Basalt-Ada 0.11.0-ada.3. Blood owns the menu, state, config, JSON, HTTP and command handling. `win32.c` binds the Windows SDK structures, notification callback, worker queue and process APIs. The executable uses the Windows GUI subsystem and the Visual C++ runtime.

## Setup

The tray looks for `bin\basalt.exe` and `basalt_config.json` under `C:\Basalt-Ada`. If you installed Basalt-Ada elsewhere, set `BASALT_TRAY_ROOT` to the absolute installation directory before starting the tray. For example, in PowerShell you can run

```powershell
$env:BASALT_TRAY_ROOT = 'C:\Program Files\Basalt-Ada'
.\basalt-tray.exe
```

For automatic startup, set the same variable in your Windows user environment. Keep your local configuration and logs outside the repository.

The tray reads `server.port` from `basalt_config.json` for each poll, command and Web UI launch. If the file is unreadable or the port is missing or invalid, it uses the [Basalt-Ada default](https://github.com/KurrynDev13/Basalt-Ada/blob/v0.11.0-ada.3/docs/configuration/index.md#server) of `8080`. Connections always use `127.0.0.1`, regardless of the server's bind address.

## Usage

Starting the tray only polls the server. Click the icon to open the Web UI (by default, http://127.0.0.1:8080/) or right-click for commands. Gray means stopped or unreachable, amber means idle, and green means a model is loaded. The tooltip distinguishes a failed response from a stopped listener.

- Every three seconds a worker sends `GET /v1/models` and, best-effort, `GET /metrics`. Only `data[].status.value == "loaded"` marks an alias active. A second worker handles commands without blocking the menu.
- The menu lists the web UI's headline figures under the status line: VRAM and RAM used over total (summed over the cards), and the decode and prefill rates — the live rate while busy, the newest request's otherwise, a prompt read under 512 new tokens having no rate. The tooltip carries VRAM, RAM and the decode rate. A server that answers `/v1/models` but not `/metrics` keeps its state with the figures hidden.
- Opening the menu rereads `models[].alias` from `basalt_config.json`. Restart Basalt after editing its config so it knows the new aliases.
- **Start Server (Idle)** runs `bin\basalt.exe serve --config <absolute config path> --lazy` in the installation directory. The server keeps its configured bind address. The tray talks only to loopback. Server output goes to `%USERPROFILE%\.cache\basalt\tray-server.log` alongside Basalt's engine log directories.
- **Load Model** starts the lazy server if necessary and waits for readiness. Load and unload send `POST /v1/load` and `POST /v1/unload` with `{"model":"<alias>"}`. Unloading leaves the listener running.
- **Stop Server** requires a matching local Python `-m serve.server` listener with this installation's engine and config arguments. It requests unload first, then `POST /pause` with `{"unload":true}` to prevent further work. This release lacks an HTTP shutdown route. After Basalt confirms unload or no loaded model, Windows terminates only the verified listener. A failed pause or stop triggers `POST /wake` with `{}` to resume admission. An unverified listener is left alone.
- **Exit Tray (Keep Server)** removes only the icon and tray process. It leaves any sign-in entry unchanged.

## Build and verify

Install [Blood 0.0.25 for Windows x86-64](https://github.com/anomalyco/blood/releases/tag/v0.0.25), LLVM with Clang and LLD, Visual Studio C++ Build Tools and the Windows SDK. Run these commands from the repository root in PowerShell. Adjust the example tool paths to match your installation.

```powershell
$blood = "$env:LOCALAPPDATA\Programs\blood-0.0.25-windows-x86_64\bin\blood.exe"
$env:Path = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin;$env:Path"
$env:BLOOD_CC = "$env:LOCALAPPDATA\Programs\LLVM-21.1.8\bin\clang.exe"
& $blood check
& $blood lint
& $blood test --release
clang.exe -Wall -Wextra -Werror -fuse-ld=lld tests\callbacks.c -o "$env:TEMP\tray-callbacks.exe" -luser32 -lshell32 -lgdi32 -liphlpapi
& "$env:TEMP\tray-callbacks.exe"
& $blood build --release --opt z -o "$env:TEMP\basalt-tray.exe"
```

Blood tests use JSON fixtures. The native test exercises direct and queued Windows callbacks on a hidden test window. Neither test sends server commands.

To update, exit the running tray first, then replace your installed copy of `basalt-tray.exe` with the verified build. The single-instance mutex is local to the Windows session.

After restarting the tray, right-click the actual icon, hover over **Load Model** to check the aliases, then click outside to dismiss. Left-click once and confirm the browser opens the local Web UI. Icon registration alone cannot verify click delivery.

## Optional sign-in startup

To launch the tray at sign-in, create a string value named `BasaltAdaTray` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`. Set its data to the full path of the installed `basalt-tray.exe` in double quotes. Remove that value to disable automatic startup.
