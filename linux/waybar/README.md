# Waybar integration for Basalt Tray

`linux/basalt-ctl.py` outputs Waybar custom-module JSON (`text`, `tooltip`, `class`, `alt`) using the exact same loopback polling and `/proc`-verified server controls as the Omarchy plugin.

With Basalt 0.12 adapters, the tooltip names the shared base engine. The rate comes from a single server metrics sample. A client selects an adapter for each request. Loading or unloading any alias controls its whole engine group.

## Waybar module configuration (`~/.config/waybar/config.jsonc`)

```jsonc
"custom/basalt": {
  "exec": "python3 /path/to/basalt-tray/linux/basalt-ctl.py status --waybar",
  "return-type": "json",
  "interval": 3,
  "on-click": "python3 /path/to/basalt-tray/linux/basalt-ctl.py open-web",
  "on-click-right": "python3 /path/to/basalt-tray/linux/basalt-ctl.py stop",
  "on-click-middle": "python3 /path/to/basalt-tray/linux/basalt-ctl.py start"
}
```

Pass `--rate` to `status --waybar --rate` to show live decode `tok/s` beside the icon when a model is loaded, and `--root /path/to/basalt` (or export `BASALT_TRAY_ROOT`) if Basalt is not in a default location.

## Styling (`~/.config/waybar/style.css`)

```css
#custom-basalt.loaded {
  color: @accent;
}

#custom-basalt.idle {
  color: @warning;
}

#custom-basalt.stopped {
  opacity: 0.55;
}
```

## CLI subcommands

| Command | Effect |
| :--- | :--- |
| `python3 linux/basalt-ctl.py status` | Full JSON status & telemetry snapshot |
| `python3 linux/basalt-ctl.py status --waybar [--rate]` | Waybar custom-module JSON |
| `python3 linux/basalt-ctl.py start` | Launch `bin/basalt serve --config ... --lazy` if stopped |
| `python3 linux/basalt-ctl.py stop` | Verify `/proc` owner, unload, `/pause`, `SIGTERM`, `/wake` on failure |
| `python3 linux/basalt-ctl.py load <alias>` | Start lazy server if needed, then `POST /v1/load` |
| `python3 linux/basalt-ctl.py unload <alias>` | `POST /v1/unload` (keeps listener running) |
| `python3 linux/basalt-ctl.py open-web` | Open `http://127.0.0.1:<port>/` via `xdg-open` |
| `python3 linux/basalt-ctl.py open-config` | Open `basalt_config.json` via `xdg-open` |
| `python3 linux/basalt-ctl.py open-logs` | Open `${XDG_CACHE_HOME:-~/.cache}/basalt` via `xdg-open` |
