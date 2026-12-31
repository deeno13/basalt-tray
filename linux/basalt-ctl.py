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
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_PORT = 8080
GET_TIMEOUT_S = 2.5
POST_TIMEOUT_S = 120.0
POLL_DEADLINE_S = 5.0
START_WAIT_S = 90.0
START_DEADLINE_S = START_WAIT_S
WAKE_WAIT_S = 30.0
STOP_WAIT_S = 5.0
STOP_STEP_TIMEOUT_S = 15.0
STOP_DEADLINE_S = 45.0
WAKE_RESERVE_S = 5.0
LOAD_DEADLINE_S = 180.0
UNLOAD_DEADLINE_S = 30.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024
MAX_CONFIG_BYTES = 1 * 1024 * 1024
MAX_MODELS = 128
MAX_GPUS = 32
MAX_REQUESTS = 1000
MAX_ALIAS_LEN = 160
GIB = 1073741824.0

# Result codes matching contract.blood / server.blood (13-14 are Linux helper extensions)
OK = 0
UNREACHABLE = 1
REFUSED = 2
NO_PICKER = 3
UNVERIFIED = 10
NOT_STOPPED = 11
STILL_PAUSED = 12
OVERSIZE = 13
TIMED_OUT = 14
API_ONLY = 15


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
        data = json.loads(strip_json_comments(text.removeprefix("\ufeff")))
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


def _config_port(value: Any) -> int | None:
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError:
            return None
    return value if type(value) is int and 0 <= value <= 65535 else None


def _option_name(key: str) -> str:
    return key.strip().lower().replace("_", "-").removeprefix("--")


def server_port_from_config(cfg: dict[str, Any]) -> int:
    server = cfg.get("server")
    if isinstance(server, dict):
        for key, value in server.items():
            if _option_name(key) == "port":
                return _config_port(value) or DEFAULT_PORT
    return DEFAULT_PORT


def api_only_from_config(cfg: dict[str, Any]) -> bool:
    server = cfg.get("server")
    if not isinstance(server, dict):
        return False
    for key, value in server.items():
        name = _option_name(key)
        if name == "no-ui" and value is True:
            return True
        if name == "web-port":
            port = _config_port(value)
            if port is not None and port != server_port_from_config(cfg):
                return True
    return False


def model_choices(cfg: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    models = cfg.get("models")
    if not isinstance(models, list):
        return [], {}
    aliases: list[str] = []
    bases: dict[str, str] = {}
    for entry in models[:MAX_MODELS]:
        if isinstance(entry, dict):
            alias = entry.get("alias")
            if isinstance(alias, str) and 0 < len(alias) <= MAX_ALIAS_LEN:
                aliases.append(alias)
                base = entry.get("base")
                if isinstance(base, str) and 0 < len(base) <= MAX_ALIAS_LEN:
                    bases[alias] = base
    return aliases, bases


class _DeadlineRawIO(io.RawIOBase):
    """Socket reader that clamps every recv_into call to an overall wall-clock deadline."""

    def __init__(self, wrapper: _DeadlineSocket) -> None:
        self._wrapper = wrapper

    def readable(self) -> bool:
        return True

    def readinto(self, b: bytearray | memoryview) -> int:
        return self._wrapper.recv_into(b)

    def close(self) -> None:
        if not self.closed:
            super().close()
            self._wrapper._release_io()


class _DeadlineSocket:
    """Thin socket wrapper enforcing an overall deadline across send, headers, and body reads."""

    def __init__(self, sock: socket.socket, deadline: float, now_fn=time.monotonic) -> None:
        self._sock = sock
        self._deadline = deadline
        self._now = now_fn
        self._io_refs = 0
        self._closed = False

    def _arm(self) -> None:
        rem = self._deadline - self._now()
        if rem <= 0:
            raise TimeoutError("request deadline exceeded")
        self._sock.settimeout(rem)

    def send(self, data: bytes, flags: int = 0) -> int:
        self._arm()
        return self._sock.send(data, flags)

    def sendall(self, data: bytes, flags: int = 0) -> None:
        view = memoryview(data)
        sent = 0
        total = len(view)
        while sent < total:
            self._arm()
            n = self._sock.send(view[sent:], flags)
            if n <= 0:
                raise OSError("socket connection broken")
            sent += n

    def recv(self, bufsize: int, flags: int = 0) -> bytes:
        self._arm()
        return self._sock.recv(bufsize, flags)

    def recv_into(self, buffer: Any, nbytes: int = 0, flags: int = 0) -> int:
        self._arm()
        return self._sock.recv_into(buffer, nbytes, flags)

    def makefile(self, mode: str = "r", buffering: int | None = None, *args: Any, **kwargs: Any) -> Any:
        if "b" in mode and "r" in mode:
            self._io_refs += 1
            return io.BufferedReader(_DeadlineRawIO(self))
        return self._sock.makefile(mode, buffering, *args, **kwargs)

    def _release_io(self) -> None:
        self._io_refs = max(0, self._io_refs - 1)
        if self._closed and self._io_refs == 0:
            self._sock.close()

    def close(self) -> None:
        self._closed = True
        if self._io_refs == 0:
            self._sock.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._sock, name)


class _DeadlineHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection bound to an absolute monotonic deadline."""

    def __init__(self, host: str, port: int, *, timeout: float, deadline: float, now_fn=time.monotonic) -> None:
        super().__init__(host, port, timeout=timeout)
        self._deadline = deadline
        self._now = now_fn

    def connect(self) -> None:
        rem = self._deadline - self._now()
        if rem <= 0:
            raise TimeoutError("request deadline exceeded")
        self.timeout = rem
        super().connect()
        if self.sock is not None:
            self.sock = _DeadlineSocket(self.sock, self._deadline, self._now)


class LoopbackClient:
    """Direct 127.0.0.1 HTTP client (no proxy, no redirects, streaming size & deadline bounds)."""

    def __init__(self, configured_api_only: bool = False) -> None:
        self.configured_api_only = configured_api_only

    def api_only(self, port: int, deadline: float, now_fn=time.monotonic) -> bool:
        # OPTIONS is filtered by listener before any model lookup. A server
        # rejecting all preflights tells us nothing about its Web UI.
        status, _ = self.request(port, "/v1/load", options=True, deadline=deadline, now_fn=now_fn)
        if status == 204:
            return False
        if self.configured_api_only or status != 404:
            return self.configured_api_only
        status, _ = self.request(port, "/v1/models", options=True, deadline=deadline, now_fn=now_fn)
        return status == 204

    def request(
        self,
        port: int,
        path: str,
        body: str = "",
        timeout: float | None = None,
        *,
        options: bool = False,
        deadline: float | None = None,
        max_bytes: int = MAX_RESPONSE_BYTES,
        chunk_size: int = READ_CHUNK_BYTES,
        now_fn=time.monotonic,
    ) -> tuple[int, str]:
        is_post = bool(body)
        base_timeout = timeout if timeout is not None else (POST_TIMEOUT_S if is_post else GET_TIMEOUT_S)
        now = now_fn()
        if deadline is not None:
            remaining = deadline - now
            if remaining <= 0 or base_timeout <= 0:
                return TIMED_OUT, ""
            effective_timeout = min(base_timeout, remaining)
            req_deadline = min(now + effective_timeout, deadline)
        else:
            if base_timeout <= 0:
                return TIMED_OUT, ""
            effective_timeout = base_timeout
            req_deadline = now + effective_timeout

        conn = _DeadlineHTTPConnection(
            "127.0.0.1",
            port,
            timeout=effective_timeout,
            deadline=req_deadline,
            now_fn=now_fn,
        )
        resp: http.client.HTTPResponse | None = None
        try:
            headers = {
                "User-Agent": "Basalt-Tray-Linux",
                "Accept-Encoding": "identity",
            }
            if is_post:
                headers["Content-Type"] = "application/json"
                payload = body.encode("utf-8")
                conn.request("POST", path, body=payload, headers=headers)
            else:
                conn.request("OPTIONS" if options else "GET", path, headers=headers)
            resp = conn.getresponse()
            if options:
                return resp.status, ""
            if resp.status != 200:
                return REFUSED, ""

            cl_header = resp.getheader("Content-Length")
            if cl_header is not None:
                try:
                    if int(cl_header.strip()) > max_bytes:
                        return OVERSIZE, ""
                except ValueError:
                    pass

            chunks: list[bytes] = []
            total = 0
            step_size = max(1, chunk_size)
            while True:
                if req_deadline - now_fn() <= 0:
                    return TIMED_OUT, ""
                to_read = min(step_size, (max_bytes + 1) - total)
                if to_read <= 0:
                    return OVERSIZE, ""
                chunk = resp.read1(to_read)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    return OVERSIZE, ""
                chunks.append(chunk)

            raw = b"".join(chunks)
            try:
                return OK, raw.decode("utf-8")
            except UnicodeDecodeError:
                return REFUSED, ""
        except TimeoutError:
            return TIMED_OUT, ""
        except (OSError, http.client.HTTPException):
            if req_deadline - now_fn() <= 0:
                return TIMED_OUT, ""
            return UNREACHABLE, ""
        finally:
            if resp is not None:
                resp.close()
            conn.close()


def _request_bounded(
    client: Any,
    port: int,
    path: str,
    body: str,
    step_timeout: float,
    deadline: float,
    now_fn=time.monotonic,
) -> tuple[int, str]:
    remaining = deadline - now_fn()
    if remaining <= 0:
        return TIMED_OUT, ""
    effective = min(step_timeout, remaining)
    if isinstance(client, LoopbackClient):
        return client.request(port, path, body, timeout=effective, deadline=deadline, now_fn=now_fn)
    code, resp_body = client.request(port, path, body, timeout=effective)
    if code == OK and now_fn() > deadline:
        return TIMED_OUT, ""
    return code, resp_body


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


def loaded_engines(rows: list[dict[str, Any]]) -> list[str]:
    # Use only the running server's relationships. Config edits take effect on restart.
    bases = {row["id"] for row in rows if not row.get("parent")}
    engines = {}
    for row in rows:
        if row["status"]["value"] == "loaded":
            parent = row.get("parent")
            name = parent if isinstance(parent, str) and parent and parent in bases else row["id"]
            engines[name] = None
    return list(engines)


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

    for g in gpus[:MAX_GPUS]:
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
    reqs = reqs[:MAX_REQUESTS]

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


def _proc_entries(path: Path, deadline: float):
    # Stream both processes and descriptors. Never use a partial owner match
    # when the termination window expires during either scan.
    try:
        directory = os.scandir(path)
    except OSError:
        return  # A process may be inaccessible or already gone.
    with directory as entries:
        for entry in entries:
            if time.monotonic() >= deadline:
                raise TimeoutError
            yield entry


class LinuxProcessControl:
    """Linux /proc port-owner lookup, detached server launch, and SIGTERM stop."""

    def __init__(self, proc_root: Path = Path("/proc")) -> None:
        self.proc_root = proc_root

    def port_owner(self, port: int, deadline: float = float("inf")) -> int | None:
        inodes: set[str] = set()
        for rel, is_v6 in (("net/tcp", False), ("net/tcp6", True)):
            if time.monotonic() >= deadline:
                return None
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
            for entry in _proc_entries(self.proc_root, deadline):
                if not entry.name.isdigit():
                    continue
                for fd in _proc_entries(Path(entry.path) / "fd", deadline):
                    try:
                        if os.readlink(fd) not in targets:
                            continue
                    except OSError:
                        continue
                    pid = int(entry.name)
                    if owner is not None and owner != pid:
                        return None  # ambiguous listener
                    owner = pid
                    break
        except OSError:
            return None
        return owner if time.monotonic() < deadline else None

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

    def kill(self, pid: int, port: int, deadline: float) -> bool:
        if self.port_owner(port, deadline) != pid or time.monotonic() >= deadline:
            return False
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return self.port_owner(port, deadline) != pid and time.monotonic() < deadline
        except OSError:
            return False
        while (remaining := deadline - time.monotonic()) > 0:
            if not (self.proc_root / str(pid)).exists():
                return True
            time.sleep(min(0.1, remaining))
        return not (self.proc_root / str(pid)).exists()


def ensure_ready(
    port: int,
    root: Path,
    client: LoopbackClient,
    proc: LinuxProcessControl,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
    deadline_s: float = START_DEADLINE_S,
    deadline: float | None = None,
) -> int:
    total_deadline = deadline if deadline is not None else (now_fn() + deadline_s)
    code, body = _request_bounded(client, port, "/v1/models", "", GET_TIMEOUT_S, total_deadline, now_fn)
    if code == OK:
        mcode, _ = parse_models_response(body)
        return OK if mcode == OK else REFUSED
    if code in (REFUSED, OVERSIZE, TIMED_OUT):
        return code

    if now_fn() >= total_deadline:
        return TIMED_OUT

    if not proc.launch(root, engine_path_for(root), config_path_for(root)):
        return REFUSED

    saw_timeout = False
    while True:
        rem = total_deadline - now_fn()
        if rem <= 0:
            break
        sleep_fn(min(0.5, rem))
        rem = total_deadline - now_fn()
        if rem <= 0:
            break
        pcode, pbody = _request_bounded(client, port, "/v1/models", "", GET_TIMEOUT_S, total_deadline, now_fn)
        if pcode == OK:
            mcode, _ = parse_models_response(pbody)
            if mcode == OK:
                return OK
        elif pcode == OVERSIZE:
            return OVERSIZE
        elif pcode == TIMED_OUT:
            saw_timeout = True
    return TIMED_OUT if saw_timeout else UNREACHABLE


def load_model(
    port: int,
    root: Path,
    alias: str,
    client: LoopbackClient,
    proc: LinuxProcessControl,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
    deadline_s: float = LOAD_DEADLINE_S,
) -> int:
    deadline = now_fn() + deadline_s
    # Avoid launching for a disabled load, but let a live Web UI override the file.
    if client.configured_api_only and client.api_only(port, deadline, now_fn):
        return API_ONLY
    start_deadline = min(deadline, now_fn() + START_DEADLINE_S)
    code = ensure_ready(
        port,
        root,
        client,
        proc,
        sleep_fn=sleep_fn,
        now_fn=now_fn,
        deadline=start_deadline,
    )
    if code != OK:
        return code
    if not client.configured_api_only and client.api_only(port, deadline, now_fn):
        return API_ONLY
    rem = deadline - now_fn()
    if rem <= 0:
        return TIMED_OUT
    code, _ = _request_bounded(
        client,
        port,
        "/v1/load",
        json.dumps({"model": alias}),
        rem,
        deadline,
        now_fn,
    )
    return code


def unload_unsupported(body: str) -> bool:
    try:
        reply = json.loads(body)
    except (ValueError, RecursionError):
        return False
    return isinstance(reply, dict) and reply.get("status") == "unsupported"


def unload_model(
    port: int,
    alias: str,
    client: LoopbackClient,
    now_fn=time.monotonic,
    deadline_s: float = UNLOAD_DEADLINE_S,
) -> int:
    deadline = now_fn() + deadline_s
    if client.api_only(port, deadline, now_fn):
        return API_ONLY
    code, body = _request_bounded(
        client,
        port,
        "/v1/unload",
        json.dumps({"model": alias}),
        deadline_s,
        deadline,
        now_fn,
    )
    return REFUSED if code == OK and unload_unsupported(body) else code


def stop_server(
    port: int,
    root: Path,
    client: LoopbackClient,
    proc: LinuxProcessControl,
    sleep_fn=time.sleep,
    now_fn=time.monotonic,
    deadline_s: float = STOP_DEADLINE_S,
) -> int:
    deadline = now_fn() + deadline_s
    pid = proc.claim(port, engine_path_for(root), config_path_for(root))
    if pid is None:
        return UNVERIFIED
    if client.api_only(port, deadline, now_fn):
        return API_ONLY

    code, body = _request_bounded(client, port, "/v1/models", "", GET_TIMEOUT_S, deadline, now_fn)
    if code in (TIMED_OUT, OVERSIZE):
        return code
    if code != OK:
        return UNVERIFIED
    mcode, rows = parse_models_response(body)
    if mcode != OK:
        return UNVERIFIED

    if any(row["status"]["value"] == "loading" for row in rows):
        return NOT_STOPPED
    for name in loaded_engines(rows):
        payload = json.dumps({"model": name})
        ucode, ubody = _request_bounded(
            client,
            port,
            "/v1/unload",
            payload,
            STOP_STEP_TIMEOUT_S,
            deadline,
            now_fn,
        )
        if ucode == TIMED_OUT:
            return TIMED_OUT
        if ucode != OK or not ubody or unload_unsupported(ubody):
            return NOT_STOPPED

    # Even a lost /pause response can mean admission is closed. Keep time
    # for /wake inside the original deadline, including after a failed kill.
    stop_deadline = deadline - WAKE_RESERVE_S
    if now_fn() >= stop_deadline:
        return TIMED_OUT
    pcode, pbody = _request_bounded(
        client,
        port,
        "/pause",
        '{"unload":true}',
        STOP_STEP_TIMEOUT_S,
        stop_deadline,
        now_fn,
    )
    unload_state = "unknown"
    if pcode == OK and pbody:
        try:
            parsed = json.loads(pbody)
            if isinstance(parsed, dict) and isinstance(parsed.get("unload"), str):
                unload_state = parsed["unload"]
        except (ValueError, RecursionError):
            pass

    if unload_state in ("unloaded", "not loaded") and now_fn() < stop_deadline:
        if proc.kill(pid, port, min(stop_deadline, now_fn() + STOP_WAIT_S)):
            return OK

    wake_deadline = min(deadline, now_fn() + WAKE_WAIT_S)
    while now_fn() < wake_deadline:
        rem = wake_deadline - now_fn()
        if rem <= 0:
            break
        wcode, wbody = _request_bounded(
            client,
            port,
            "/wake",
            "{}",
            min(GET_TIMEOUT_S, rem),
            wake_deadline,
            now_fn,
        )
        if wcode == OK and wbody:
            return NOT_STOPPED
        rem = wake_deadline - now_fn()
        if rem <= 0:
            break
        sleep_fn(min(1.0, rem))
    return STILL_PAUSED


def poll_status(
    port: int,
    client: LoopbackClient,
    now_fn=time.monotonic,
    deadline_s: float = POLL_DEADLINE_S,
) -> dict[str, Any]:
    deadline = now_fn() + deadline_s
    code, body = _request_bounded(client, port, "/v1/models", "", GET_TIMEOUT_S, deadline, now_fn)
    if code == UNREACHABLE:
        return {"code": UNREACHABLE, "phase": "stopped", "loaded": "", "figures": None, "message": ""}
    if code in (OVERSIZE, TIMED_OUT):
        return {
            "code": code,
            "phase": "unavailable",
            "loaded": "",
            "figures": None,
            "message": error_message(code),
        }
    if code != OK:
        return {"code": REFUSED, "phase": "unavailable", "loaded": "", "figures": None, "message": ""}
    mcode, rows = parse_models_response(body)
    if mcode != OK:
        return {"code": REFUSED, "phase": "unavailable", "loaded": "", "figures": None, "message": ""}

    engines = loaded_engines(rows)
    name = engines[0] if engines else ""
    figures = blank_figures(name)
    fcode, fbody = _request_bounded(client, port, "/metrics", "", GET_TIMEOUT_S, deadline, now_fn)
    metrics_msg = ""
    if fcode == OK and fbody:
        try:
            figures = poll_figures(fbody, name)
        except (ValueError, KeyError, TypeError):
            figures = blank_figures(name)
    elif fcode in (OVERSIZE, TIMED_OUT):
        metrics_msg = error_message(fcode)
    return {
        "code": OK,
        "metrics_code": fcode,
        "phase": "loaded" if name else "idle",
        "loaded": name,
        "shared": any(name and row.get("parent") == name for row in rows),
        "figures": figures,
        "message": metrics_msg,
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
        headline = f"Shared engine loaded: {loaded}" if status.get("shared") else f"Loaded: {loaded}"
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
    if status.get("message"):
        lines.append(str(status["message"]))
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
        API_ONLY: "This port is API-only. To use the Web UI, change models or stop safely, restart Basalt without --no-ui or --web-port.",
        UNVERIFIED: "Could not verify this Basalt installation owns the configured port. Nothing was stopped.",
        NOT_STOPPED: "Could not stop safely. Check for active requests and try again.",
        STILL_PAUSED: "Basalt may still be paused. Resume it in the Web UI after active requests finish.",
        UNREACHABLE: "Could not reach Basalt. Check the server log and configured port.",
        OVERSIZE: "Basalt returned an oversized response. Check the configured port and server.",
        TIMED_OUT: "Basalt took too long to respond. Controls were unlocked; check the server logs.",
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
    client = LoopbackClient(api_only_from_config(cfg))
    proc = LinuxProcessControl()

    if args.cmd == "config-info":
        aliases, bases = model_choices(cfg)
        info = {
            "root": str(root),
            "rootSource": root_source,
            "configPath": str(cfg_path),
            "enginePath": str(eng_path),
            "logDir": str(logs),
            "port": port,
            "models": aliases,
            "modelBases": bases,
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
        if status["code"] in (OVERSIZE, TIMED_OUT):
            return status["code"]
        if status.get("metrics_code") in (OVERSIZE, TIMED_OUT):
            return status["metrics_code"]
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
        code = load_model(port, root, args.alias, client, proc)
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "unload":
        code = unload_model(port, args.alias, client)
        print(json.dumps({"code": code, "message": error_message(code)}))
        return code

    if args.cmd == "open-web":
        if client.api_only(port, time.monotonic() + POLL_DEADLINE_S):
            print(json.dumps({"code": API_ONLY, "message": error_message(API_ONLY)}))
            return API_ONLY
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
