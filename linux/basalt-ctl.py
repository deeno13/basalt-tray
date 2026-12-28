#!/usr/bin/env python3
"""Linux control & telemetry helper for Basalt Tray (Omarchy, Waybar, CLI).

Talks strictly over 127.0.0.1 with no proxy and no HTTP redirects, parses
basalt_config.json (including // line comments), stores user preferences under
XDG_CONFIG_HOME/basalt-tray/config.json, and verifies the exact local
`python -m serve.server` process via /proc before stopping the server.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_PORT = 8080
START_WAIT_S = 90.0
WAKE_WAIT_S = 30.0
STOP_WAIT_S = 5.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_CONFIG_BYTES = 1 * 1024 * 1024
MAX_MODELS = 128
MAX_ALIAS_LEN = 160
GIB = 1073741824.0

# Result codes matching contract.blood / server.blood
OK = 0
UNREACHABLE = 1
REFUSED = 2
NO_PICKER = 3
UNVERIFIED = 10
NOT_STOPPED = 11
STILL_PAUSED = 12


def strip_json_comments(text: str) -> str:
    """Strip // line comments outside quoted JSON strings."""
    out: list[str] = []
    in_string = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "basalt"


def prefs_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "basalt-tray" / "config.json"


def load_prefs(path: Path | None = None) -> dict[str, Any]:
    target = path or prefs_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(updates: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    target = path or prefs_path()
    current = load_prefs(target)
    current.update(updates)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(current, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, target)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return current


def normalize_root(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        return ""
    expanded = os.path.expanduser(cleaned)
    return expanded.rstrip("/") or "/"


def config_path_for(root: Path) -> Path:
    return root / "basalt_config.json"


def engine_path_for(root: Path) -> Path:
    return root / "bin" / "basalt"


def has_basalt(root: Path) -> bool:
    return config_path_for(root).is_file() or engine_path_for(root).is_file()


def auto_detect_candidates(which_fn=shutil.which) -> list[Path]:
    home = Path.home()
    candidates: list[Path] = []
    found_bin = which_fn("basalt")
    if found_bin:
        try:
            resolved = Path(found_bin).resolve()
            if resolved.parent.name == "bin":
                candidates.append(resolved.parent.parent)
        except OSError:
            pass
    candidates.extend([
        home / "Basalt-Ada",
        home / "basalt-ada",
        home / "Basalt",
        home / "basalt",
        home / ".local" / "share" / "basalt-ada",
        home / ".local" / "share" / "basalt",
        Path("/opt/basalt-ada"),
        Path("/opt/basalt"),
        Path("/usr/local/share/basalt"),
    ])
    return candidates


def resolve_install_root_with_source(
    explicit: str = "",
    *,
    env_root: str | None = None,
    saved_root: str | None = None,
    candidates: list[Path] | None = None,
) -> tuple[Path, str]:
    """Resolve Basalt folder: explicit setting > BASALT_TRAY_ROOT > saved XDG pref > auto-detect > default."""
    norm_explicit = normalize_root(explicit)
    if norm_explicit:
        return Path(norm_explicit), "setting"

    raw_env = os.environ.get("BASALT_TRAY_ROOT", "") if env_root is None else env_root
    norm_env = normalize_root(raw_env)
    if norm_env:
        return Path(norm_env), "env"

    if saved_root is None:
        raw_saved = load_prefs().get("root", "")
        saved_root = raw_saved if isinstance(raw_saved, str) else ""
    norm_saved = normalize_root(saved_root)
    if norm_saved:
        return Path(norm_saved), "saved"

    probe = candidates if candidates is not None else auto_detect_candidates()
    for path in probe:
        if has_basalt(path):
            return path, "auto"

    return (probe[0] if probe else Path.home() / "Basalt-Ada"), "default"


def resolve_install_root(explicit: str = "") -> Path:
    root, _ = resolve_install_root_with_source(explicit)
    return root


def parse_config_text(text: str) -> dict[str, Any]:
    if not text.strip():
        return {}
    try:
        data = json.loads(strip_json_comments(text))
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def read_config(root: Path) -> dict[str, Any]:
    path = config_path_for(root)
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_CONFIG_BYTES + 1)
        if len(raw) > MAX_CONFIG_BYTES:
            return {}
        return parse_config_text(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError):
        return {}


def server_port_from_config(cfg: dict[str, Any]) -> int:
    server = cfg.get("server")
    if isinstance(server, dict):
        port = server.get("port")
        if isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535:
            return port
    return DEFAULT_PORT


def model_aliases_from_config(cfg: dict[str, Any]) -> list[str]:
    models = cfg.get("models")
    if not isinstance(models, list):
        return []
    aliases: list[str] = []
    for entry in models[:MAX_MODELS]:
        if isinstance(entry, dict):
            alias = entry.get("alias")
            if isinstance(alias, str) and 0 < len(alias) <= MAX_ALIAS_LEN:
                aliases.append(alias)
    return aliases


class LoopbackClient:
    """Direct 127.0.0.1 HTTP client (no proxy, no redirects)."""

    def request(self, port: int, path: str, body: str = "", timeout: float | None = None) -> tuple[int, str]:
        is_post = bool(body)
        effective_timeout = timeout if timeout is not None else (300.0 if is_post else 2.5)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=effective_timeout)
        try:
            headers = {"User-Agent": "Basalt-Tray-Linux"}
            if is_post:
                headers["Content-Type"] = "application/json"
                payload = body.encode("utf-8")
                conn.request("POST", path, body=payload, headers=headers)
            else:
                conn.request("GET", path, headers=headers)
            resp = conn.getresponse()
            if resp.status != 200:
                return REFUSED, ""
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                return REFUSED, ""
            try:
                return OK, raw.decode("utf-8")
            except UnicodeDecodeError:
                return REFUSED, ""
        except (OSError, http.client.HTTPException):
            return UNREACHABLE, ""
        finally:
            conn.close()


def parse_models_response(text: str) -> tuple[int, list[dict[str, Any]]]:
    try:
        parsed = json.loads(text)
    except ValueError:
        return REFUSED, []
    if not isinstance(parsed, dict):
        return REFUSED, []
    rows = parsed.get("data")
    if not isinstance(rows, list) or not rows or len(rows) > MAX_MODELS:
        return REFUSED, []
    valid: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            return REFUSED, []
        if row.get("owned_by") != "basalt":
            return REFUSED, []
        status = row.get("status")
        if not isinstance(status, dict) or not isinstance(status.get("value"), str):
            return REFUSED, []
        model_id = row.get("id")
        if not isinstance(model_id, str) or len(model_id) > MAX_ALIAS_LEN:
            return REFUSED, []
        valid.append(row)
    return OK, valid


def active_model(rows: list[dict[str, Any]]) -> str:
    for row in rows:
        if row["status"]["value"] == "loaded":
            return row["id"]
    return ""


def _num(val: Any) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val)
    return None


def _uint(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
        return val
    return None


def blank_figures(name: str = "") -> dict[str, Any]:
    return {
        "name": name,
        "ok": False,
        "vram_used": None,
        "vram_total": None,
        "ram_used": None,
        "ram_total": None,
        "decode": None,
        "prefill": None,
        "gpu": None,
        "cpu": None,
        "temperature": None,
        "watts": None,
        "watts_cap": None,
        "queued": None,
        "decode_last": False,
        "prefill_last": False,
        "context": None,
        "context_cap": None,
        "prompt": None,
        "reused": None,
        "reuse": None,
        "requests": None,
    }


def poll_figures(body: str, name: str) -> dict[str, Any]:
    """Parse /metrics identically to server.blood."""
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("metrics root must be object")
    live = data.get("live")
    hw = data.get("hardware")
    if not isinstance(live, dict) or not isinstance(hw, dict):
        raise ValueError("missing live or hardware")
    gpus = hw.get("gpus")
    if not isinstance(gpus, list):
        raise ValueError("missing gpus list")

    used = 0
    total = 0
    cards = 0
    gpu_max: float | None = None
    temp_max: float | None = None
    watts: float | None = None
    watts_cap: float | None = None

    for g in gpus:
        if not isinstance(g, dict):
            continue
        used += _uint(g.get("mem_used")) or 0
        total += _uint(g.get("mem_total")) or 0
        util = _num(g.get("util"))
        if util is not None and (gpu_max is None or util > gpu_max):
            gpu_max = util
        temp = _num(g.get("temp"))
        if temp is not None and (temp_max is None or temp > temp_max):
            temp_max = temp
        power = _num(g.get("power"))
        if power is not None:
            watts = (watts or 0.0) + power
        limit = _num(g.get("power_limit"))
        if limit is not None:
            watts_cap = (watts_cap or 0.0) + limit
        cards += 1

    reqs = data.get("requests")
    if not isinstance(reqs, list):
        reqs = []

    live_decode = _num(live.get("tok_s"))
    decode = live_decode if (live_decode is not None and live_decode > 0.0) else None
    decode_last = decode is None
    if decode_last:
        for row in reqs:
            if not isinstance(row, dict):
                continue
            val = _num(row.get("decode_tok_s"))
            if val is not None and val > 0.0:
                decode = val
                break

    live_prefill = _num(live.get("prefill_tok_s_mean"))
    prefill = live_prefill if (live_prefill is not None and live_prefill > 0.0) else None
    prefill_last = prefill is None
    if prefill_last:
        for row in reqs:
            if not isinstance(row, dict):
                continue
            ms = _num(row.get("prompt_ms")) or 0.0
            prompt_toks = _uint(row.get("prompt_tokens")) or 0
            reused_toks = _uint(row.get("reused")) or 0
            read = float(prompt_toks) - float(reused_toks)
            if ms > 0.0 and read >= 512.0:
                prefill = read / (ms / 1000.0)
                break

    kv = live.get("kv") if isinstance(live.get("kv"), dict) else {}
    totals = data.get("totals") if isinstance(data.get("totals"), dict) else {}
    prompt_total = _uint(totals.get("prompt"))
    reused_total = _uint(totals.get("reused"))
    reuse_pct = (
        (float(reused_total) / float(prompt_total) * 100.0)
        if (prompt_total is not None and prompt_total > 0 and reused_total is not None)
        else None
    )

    return {
        "name": name,
        "ok": True,
        "vram_used": used if cards > 0 else None,
        "vram_total": total if cards > 0 else None,
        "ram_used": _uint(hw.get("ram_used")),
        "ram_total": _uint(hw.get("ram_total")),
        "decode": decode,
        "prefill": prefill,
        "gpu": gpu_max,
        "cpu": _num(hw.get("cpu")),
        "temperature": temp_max,
        "watts": watts,
        "watts_cap": watts_cap,
        "queued": _uint(live.get("queued")),
        "decode_last": decode_last,
        "prefill_last": prefill_last,
        "context": _uint(kv.get("used_tokens")),
        "context_cap": _uint(kv.get("capacity_tokens")),
        "prompt": prompt_total,
        "reused": reused_total,
        "reuse": reuse_pct,
        "requests": _uint(totals.get("requests")),
    }


def _parse_proc_net_inodes(table_text: str, port: int, ipv6: bool = False) -> set[str]:
    """Return socket inodes listening on 127.0.0.1/0.0.0.0 (or ::1/::/::ffff:127.0.0.1) for port."""
    inodes: set[str] = set()
    port_hex = f"{port:04X}"
    allowed_addrs = (
        {
            "00000000000000000000000000000000",  # ::
            "00000000000000000000000001000000",  # ::1 (Linux /proc/net/tcp6 32-bit word LE)
            "0000000000000000FFFF00000100007F",  # ::ffff:127.0.0.1
            "0000000000000000FFFF000000000000",  # ::ffff:0.0.0.0
        }
        if ipv6
        else {"00000000", "0100007F"}  # 0.0.0.0, 127.0.0.1
    )
    lines = table_text.splitlines()
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 10:
            continue
        local_addr = parts[1]
        state = parts[3].upper()
        inode = parts[9]
        if state != "0A":  # TCP_LISTEN
            continue
        if ":" not in local_addr:
            continue
        addr_hex, p_hex = local_addr.split(":", 1)
        if p_hex.upper() == port_hex and addr_hex.upper() in allowed_addrs and inode != "0":
            inodes.add(inode)
    return inodes


def _matching_path(arg: str, target: Path) -> bool:
    try:
        arg_abs = os.path.abspath(arg)
        target_abs = os.path.abspath(str(target))
        if arg_abs == target_abs:
            return True
        return os.path.realpath(arg_abs) == os.path.realpath(target_abs)
    except OSError:
        return False


def cmdline_matches_basalt(argv: list[str], engine: Path, config: Path) -> bool:
    """Verify exact python -m serve.server --engine-bin <engine> --config <config>."""
    has_module = False
    has_engine = False
    has_config = False
    i = 1
    while i < len(argv):
        tok = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if tok == "-m" and nxt == "serve.server":
            has_module = True
            i += 2
            continue
        if tok == "--engine-bin" and nxt is not None:
            if _matching_path(nxt, engine):
                has_engine = True
            i += 2
            continue
        if tok.startswith("--engine-bin="):
            if _matching_path(tok.split("=", 1)[1], engine):
                has_engine = True
            i += 1
            continue
        if tok == "--config" and nxt is not None:
            if _matching_path(nxt, config):
                has_config = True
            i += 2
            continue
        if tok.startswith("--config="):
            if _matching_path(tok.split("=", 1)[1], config):
                has_config = True
            i += 1
            continue
        i += 1
    return has_module and has_engine and has_config


class LinuxProcessControl:
    """Linux /proc port-owner lookup, detached server launch, and SIGTERM stop."""

    def __init__(self, proc_root: Path = Path("/proc")) -> None:
        self.proc_root = proc_root

    def port_owner(self, port: int) -> int | None:
        inodes: set[str] = set()
        for rel, is_v6 in (("net/tcp", False), ("net/tcp6", True)):
            try:
                text = (self.proc_root / rel).read_text(encoding="utf-8", errors="ignore")
                inodes.update(_parse_proc_net_inodes(text, port, ipv6=is_v6))
            except OSError:
                pass
        if not inodes:
            return None

        targets = {f"socket:[{ino}]" for ino in inodes}
        owner: int | None = None
        try:
            entries = list(self.proc_root.iterdir())
        except OSError:
            return None
        for entry in entries:
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            fd_dir = entry / "fd"
            try:
                fds = list(fd_dir.iterdir())
            except OSError:
                continue
            matched = False
            for fd in fds:
                try:
                    if os.readlink(fd) in targets:
                        matched = True
                        break
                except OSError:
                    continue
            if matched:
                if owner is not None and owner != pid:
                    return None  # ambiguous listener
                owner = pid
        return owner

    def claim(self, port: int, engine: Path, config: Path) -> int | None:
        pid = self.port_owner(port)
        if pid is None:
            return None
        try:
            raw = (self.proc_root / str(pid) / "cmdline").read_bytes()
        except OSError:
            return None
        argv = [part.decode("utf-8", errors="surrogateescape") for part in raw.split(b"\x00") if part]
        if not cmdline_matches_basalt(argv, engine, config):
            return None
        if self.port_owner(port) != pid:
            return None
        return pid

    def launch(self, root: Path, engine: Path, config: Path) -> bool:
        if not engine.is_file() or not config.is_file():
            return False
        log_dir = cache_dir()
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "tray-server.log"
            with open(log_path, "ab") as log_file, open(os.devnull, "rb") as devnull:
                subprocess.Popen(
                    [str(engine), "serve", "--config", str(config.resolve()), "--lazy"],
                    cwd=str(root),
                    stdin=devnull,
                    stdout=log_file,
                    stderr=log_file,
                    start_new_session=True,
                    close_fds=True,
                )
            return True
        except OSError:
            return False

    def kill(self, pid: int, port: int) -> bool:
        if self.port_owner(port) != pid:
            return False
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return self.port_owner(port) != pid
        except OSError:
            return False
        deadline = time.monotonic() + STOP_WAIT_S
        while time.monotonic() < deadline:
            if not (self.proc_root / str(pid)).exists():
                return True
            time.sleep(0.1)
        return not (self.proc_root / str(pid)).exists()


def ensure_ready(
    port: int,
    root: Path,
    client: LoopbackClient,
    proc: LinuxProcessControl,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
) -> int:
    code, body = client.request(port, "/v1/models")
    if code == OK:
        mcode, _ = parse_models_response(body)
        return OK if mcode == OK else REFUSED
    if code == REFUSED:
        return REFUSED

    if not proc.launch(root, engine_path_for(root), config_path_for(root)):
        return REFUSED

    deadline = now_fn() + START_WAIT_S
    while now_fn() < deadline:
        sleep_fn(0.5)
        pcode, pbody = client.request(port, "/v1/models")
        if pcode == OK:
            mcode, _ = parse_models_response(pbody)
            if mcode == OK:
                return OK
    return UNREACHABLE


def stop_server(
    port: int,
    root: Path,
    client: LoopbackClient,
    proc: LinuxProcessControl,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
) -> int:
    pid = proc.claim(port, engine_path_for(root), config_path_for(root))
    if pid is None:
        return UNVERIFIED

    code, body = client.request(port, "/v1/models")
    if code != OK:
        return UNVERIFIED
    mcode, rows = parse_models_response(body)
    if mcode != OK:
        return UNVERIFIED

    for row in rows:
        status_val = row["status"]["value"]
        if status_val == "loading":
            return NOT_STOPPED
        if status_val == "loaded":
            payload = json.dumps({"model": row["id"]})
            ucode, ubody = client.request(port, "/v1/unload", payload)
            if ucode != OK or not ubody:
                return NOT_STOPPED

    pcode, pbody = client.request(port, "/pause", '{"unload":true}')
    unload_state = "unknown"
    if pcode == OK and pbody:
        try:
            parsed = json.loads(pbody)
            if isinstance(parsed, dict) and isinstance(parsed.get("unload"), str):
                unload_state = parsed["unload"]
        except ValueError:
            pass

    if unload_state in ("unloaded", "not loaded"):
        if proc.kill(pid, port):
            return OK

    deadline = now_fn() + WAKE_WAIT_S
    while now_fn() < deadline:
        wcode, wbody = client.request(port, "/wake", "{}")
        if wcode == OK and wbody:
            return NOT_STOPPED
        sleep_fn(1.0)
    return STILL_PAUSED


def poll_status(port: int, client: LoopbackClient) -> dict[str, Any]:
    code, body = client.request(port, "/v1/models")
    if code == UNREACHABLE:
        return {"code": UNREACHABLE, "phase": "stopped", "loaded": "", "figures": None}
    if code != OK:
        return {"code": REFUSED, "phase": "unavailable", "loaded": "", "figures": None}
    mcode, rows = parse_models_response(body)
    if mcode != OK:
        return {"code": REFUSED, "phase": "unavailable", "loaded": "", "figures": None}

    name = active_model(rows)
    figures = blank_figures(name)
    fcode, fbody = client.request(port, "/metrics")
    if fcode == OK and fbody:
        try:
            figures = poll_figures(fbody, name)
        except (ValueError, KeyError, TypeError):
            figures = blank_figures(name)
    return {
        "code": OK,
        "phase": "loaded" if name else "idle",
        "loaded": name,
        "figures": figures,
    }


def _fmt_gib(val: int | None) -> str:
    return f"{val / GIB:.1f}" if val is not None else "—"


def _fmt_rate(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:.0f}" if val >= 1000.0 else f"{val:.1f}"


def format_waybar(status: dict[str, Any], port: int, show_rate: bool = False) -> dict[str, Any]:
    phase = status["phase"]
    loaded = status.get("loaded") or ""
    figs = status.get("figures")

    if phase == "loaded":
        headline = f"Loaded: {loaded}"
        css_class = "loaded"
        icon = "◆"
    elif phase == "idle":
        headline = "Idle (no model loaded)"
        css_class = "idle"
        icon = "◇"
    elif phase == "unavailable":
        headline = "Server unavailable"
        css_class = "stopped"
        icon = "◈"
    else:
        headline = "Server stopped"
        css_class = "stopped"
        icon = "◈"

    text = icon
    if show_rate and phase == "loaded" and figs and figs.get("ok") and figs.get("decode") is not None:
        text = f"{icon} {_fmt_rate(figs['decode'])} t/s"

    lines = [f"Basalt ({port}) — {headline}"]
    if figs and figs.get("ok"):
        lines.append(
            f"VRAM {_fmt_gib(figs['vram_used'])}/{_fmt_gib(figs['vram_total'])} GiB  ·  "
            f"RAM {_fmt_gib(figs['ram_used'])}/{_fmt_gib(figs['ram_total'])} GiB"
        )
        dec_prefix = "Last decode" if figs.get("decode_last") else "Decode"
        pre_prefix = "Last prefill" if figs.get("prefill_last") else "Prefill"
        lines.append(
            f"{dec_prefix}: {_fmt_rate(figs['decode'])} tok/s  ·  "
            f"{pre_prefix}: {_fmt_rate(figs['prefill'])} tok/s"
        )

    return {
        "text": text,
        "tooltip": "\n".join(lines),
        "class": css_class,
        "alt": css_class,
    }


def error_message(code: int) -> str:
    return {
        OK: "",
        UNVERIFIED: "Could not verify this Basalt installation owns the configured port. Nothing was stopped.",
        NOT_STOPPED: "Could not stop safely. Check for active requests and try again.",
        STILL_PAUSED: "Basalt may still be paused. Resume it in the Web UI after active requests finish.",
        UNREACHABLE: "Could not reach Basalt. Check the server log and configured port.",
    }.get(code, "Basalt did not complete the request. Check the config and logs.")


def open_target(target: str) -> int:
    try:
        subprocess.Popen(
            ["xdg-open", target],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return OK
    except OSError:
        return REFUSED


def apply_selected_root(raw_path: str, pref_file: Path | None = None) -> tuple[int, dict[str, Any]]:
    norm = normalize_root(raw_path)
    if not norm:
        return REFUSED, {"status": "error", "message": "Folder path cannot be empty."}
    target = Path(norm)
    if not target.is_dir():
        return REFUSED, {"status": "error", "message": f"Folder does not exist: {target}"}
    resolved = target.resolve()
    try:
        save_prefs({"root": str(resolved)}, pref_file)
    except OSError as exc:
        return REFUSED, {"status": "error", "message": f"Could not save Basalt folder: {exc}"}
    cfg_ok = config_path_for(resolved).is_file()
    eng_ok = engine_path_for(resolved).is_file()
    warning = ""
    if not cfg_ok and not eng_ok:
        warning = (
            f"Saved {resolved}, but neither bin/basalt nor basalt_config.json was found there."
        )
    return OK, {
        "status": "selected",
        "root": str(resolved),
        "configExists": cfg_ok,
        "engineExists": eng_ok,
        "warning": warning,
    }


def pick_folder_interactive(initial: Path, which_fn=shutil.which, run_fn=subprocess.run) -> tuple[int, dict[str, Any]]:
    start = str(initial if initial.is_dir() else Path.home())
    commands: list[tuple[str, list[str]]] = [
        ("zenity", ["zenity", "--file-selection", "--directory", "--title=Select Basalt installation folder", f"--filename={start}/"]),
        ("kdialog", ["kdialog", "--getexistingdirectory", start, "--title", "Select Basalt installation folder"]),
        ("yad", ["yad", "--file", "--directory", "--title=Select Basalt installation folder", f"--filename={start}/"]),
    ]
    chosen_cmd: list[str] | None = None
    for binary, cmd in commands:
        if which_fn(binary):
            chosen_cmd = cmd
            break
    if chosen_cmd is None:
        return NO_PICKER, {"status": "no-picker", "message": "No desktop folder picker installed."}

    try:
        proc = run_fn(chosen_cmd, capture_output=True, text=True, check=False)
    except OSError:
        return NO_PICKER, {"status": "no-picker", "message": "Could not launch desktop folder picker."}

    if proc.returncode != 0:
        return OK, {"status": "cancelled"}
    picked = (proc.stdout or "").strip().splitlines()
    if not picked or not picked[0].strip():
        return OK, {"status": "cancelled"}
    return apply_selected_root(picked[0].strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Basalt Tray Linux helper")
    parser.add_argument("--root", default="", help="Basalt installation directory (overrides saved folder & BASALT_TRAY_ROOT)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("config-info", help="Print resolved root, config path, port, models, view pref, and logs directory as JSON")

    p_status = sub.add_parser("status", help="Poll Basalt /v1/models and /metrics")
    p_status.add_argument("--waybar", action="store_true", help="Emit Waybar custom-module JSON")
    p_status.add_argument("--rate", action="store_true", help="Include tok/s in Waybar text when loaded")

    sub.add_parser("start", help="Start Basalt server in --lazy mode if stopped")
    sub.add_parser("stop", help="Safely unload, pause, and stop the verified Basalt listener")

    p_load = sub.add_parser("load", help="Ensure server is running and load a model alias")
    p_load.add_argument("alias", help="Model alias from basalt_config.json")

    p_unload = sub.add_parser("unload", help="Unload a model alias without stopping the server")
    p_unload.add_argument("alias", help="Model alias to unload")

    p_set_root = sub.add_parser("set-root", help="Save the Basalt installation directory to XDG config")
    p_set_root.add_argument("path", help="Absolute or ~-prefixed path to the Basalt directory")

    sub.add_parser("pick-folder", help="Choose the Basalt directory with a desktop folder picker and save it")

    p_set_view = sub.add_parser("set-view", help="Persist preferred panel view (simple or advanced)")
    p_set_view.add_argument("view", choices=("simple", "advanced"))

    sub.add_parser("open-web", help="Open Basalt Web UI in default browser")
    sub.add_parser("open-config", help="Open basalt_config.json with xdg-open")
    sub.add_parser("open-logs", help="Open Basalt logs directory with xdg-open")

    args = parser.parse_args(argv)
    prefs = load_prefs()
    root, root_source = resolve_install_root_with_source(args.root)
    cfg_path = config_path_for(root)
    eng_path = engine_path_for(root)
    cfg = read_config(root)
    port = server_port_from_config(cfg)
    logs = cache_dir()
    client = LoopbackClient()
    proc = LinuxProcessControl()

    if args.cmd == "config-info":
        info = {
            "root": str(root),
            "rootSource": root_source,
            "configPath": str(cfg_path),
            "enginePath": str(eng_path),
            "logDir": str(logs),
            "port": port,
            "models": model_aliases_from_config(cfg),
            "configExists": cfg_path.is_file(),
            "engineExists": eng_path.is_file(),
            "advanced": bool(prefs.get("advanced", False)),
            "hasSavedView": isinstance(prefs.get("advanced"), bool),
        }
        print(json.dumps(info))
        return OK

    if args.cmd == "set-root":
        code, payload = apply_selected_root(args.path)
        print(json.dumps(payload))
        return code

    if args.cmd == "pick-folder":
        code, payload = pick_folder_interactive(root)
        print(json.dumps(payload))
        return code

    if args.cmd == "set-view":
        try:
            save_prefs({"advanced": args.view == "advanced"})
            print(json.dumps({"ok": True, "advanced": args.view == "advanced"}))
            return OK
        except OSError as exc:
            print(json.dumps({"ok": False, "message": str(exc)}))
            return REFUSED

    if args.cmd == "status":
        status = poll_status(port, client)
        status["port"] = port
        if args.waybar:
            print(json.dumps(format_waybar(status, port, show_rate=args.rate)))
            return OK
        print(json.dumps(status))
        return OK

    if args.cmd == "start":
        code = ensure_ready(port, root, client, proc)
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "stop":
        code = stop_server(port, root, client, proc)
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "load":
        code = ensure_ready(port, root, client, proc)
        if code == OK:
            code, _ = client.request(port, "/v1/load", json.dumps({"model": args.alias}))
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "unload":
        code, _ = client.request(port, "/v1/unload", json.dumps({"model": args.alias}))
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "open-web":
        return open_target(f"http://127.0.0.1:{port}/")

    if args.cmd == "open-config":
        if not cfg_path.is_file():
            print(json.dumps({"code": REFUSED, "message": f"Config not found: {cfg_path}"}))
            return REFUSED
        return open_target(str(cfg_path))

    if args.cmd == "open-logs":
        logs.mkdir(parents=True, exist_ok=True)
        return open_target(str(logs))

    return REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
