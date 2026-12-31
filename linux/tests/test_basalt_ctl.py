"""Unit tests for linux/basalt-ctl.py mirroring tests.blood and server_tests.blood."""
from __future__ import annotations

import importlib.util
import io
import json
import socket
import tempfile
import threading
import time
import unittest
from contextlib import nullcontext, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

CTL_PATH = Path(__file__).resolve().parents[1] / "basalt-ctl.py"
SPEC = importlib.util.spec_from_file_location("basalt_ctl", CTL_PATH)
assert SPEC and SPEC.loader
ctl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ctl)


class FakeServer:
    configured_api_only = False

    def __init__(
        self,
        *,
        up: bool = True,
        launches: bool = True,
        boot: int | None = 0,
        owned: bool = True,
        dies: bool = True,
        rows: list[dict] | None = None,
        unload: str | None = "{}",
        pause: str | None = '{"unload":"not loaded"}',
        wakes: int | None = 0,
        metrics: str | None = None,
    ) -> None:
        self.up = up
        self.launches = launches
        self.boot = boot
        self.owned = owned
        self.dies = dies
        self.rows = rows if rows is not None else []
        self.unload = unload
        self.pause = pause
        self.wakes = wakes
        self.metrics = metrics
        self.clock = 0.0
        self.log: list[str] = []

    def _spent(self, attr: str) -> bool:
        val = getattr(self, attr)
        if val is None:
            return False
        if val == 0:
            return True
        setattr(self, attr, val - 1)
        return False

    def request(self, port: int, path: str, body: str = "", timeout: float | None = None):
        if not self.up and "launch" in self.log and self._spent("boot"):
            self.up = True
        self.log.append(f"{path} {body}" if body else path)
        if not self.up:
            return ctl.UNREACHABLE, ""
        if path == "/v1/models":
            return ctl.OK, json.dumps({"data": self.rows})
        if path == "/metrics":
            return (ctl.OK, self.metrics) if self.metrics is not None else (ctl.REFUSED, "")
        if path == "/v1/load":
            return ctl.OK, "{}"
        if path == "/v1/unload":
            return (ctl.OK, self.unload) if self.unload is not None else (ctl.REFUSED, "")
        if path == "/pause":
            return (ctl.OK, self.pause) if self.pause is not None else (ctl.REFUSED, "")
        if path == "/wake":
            return (ctl.OK, "{}") if self._spent("wakes") else (ctl.REFUSED, "")
        return ctl.REFUSED, ""

    def api_only(self, port, deadline, now_fn):
        return False

    def launch(self, root: Path, engine: Path, config: Path) -> bool:
        self.log.append("launch")
        return self.launches

    def claim(self, port: int, engine: Path, config: Path) -> int | None:
        self.log.append("claim")
        return 4242 if self.owned else None

    def kill(self, pid: int, port: int, deadline: float) -> bool:
        self.log.append(f"kill {pid}")
        return self.dies

    def sleep(self, sec: float) -> None:
        self.clock += sec

    def now(self) -> float:
        return self.clock


def row(name: str, status: str, owned_by: str = "basalt") -> dict:
    return {"id": name, "owned_by": owned_by, "status": {"value": status}}


class RootDiscoveryAndPrefsTests(unittest.TestCase):
    def test_root_precedence_setting_env_saved_auto_default(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            c1 = base / "empty"
            c2 = base / "found"
            c1.mkdir()
            c2.mkdir()
            (c2 / "basalt_config.json").write_text("{}", encoding="utf-8")

            root, src = ctl.resolve_install_root_with_source(
                "/explicit/dir/", env_root="/env/dir", saved_root="/saved/dir", candidates=[c1, c2]
            )
            self.assertEqual((root, src), (Path("/explicit/dir"), "setting"))

            root, src = ctl.resolve_install_root_with_source(
                "", env_root="/env/dir/", saved_root="/saved/dir", candidates=[c1, c2]
            )
            self.assertEqual((root, src), (Path("/env/dir"), "env"))

            root, src = ctl.resolve_install_root_with_source(
                "", env_root="", saved_root="/saved/dir/", candidates=[c1, c2]
            )
            self.assertEqual((root, src), (Path("/saved/dir"), "saved"))

            root, src = ctl.resolve_install_root_with_source(
                "", env_root="", saved_root="", candidates=[c1, c2]
            )
            self.assertEqual((root, src), (c2, "auto"))

            root, src = ctl.resolve_install_root_with_source(
                "", env_root="", saved_root="", candidates=[c1]
            )
            self.assertEqual((root, src), (c1, "default"))

    def test_apply_selected_root_validates_and_saves_prefs(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            pref_file = base / "xdg" / "basalt-tray" / "config.json"
            missing_code, missing_res = ctl.apply_selected_root(str(base / "nope"), pref_file)
            self.assertEqual(missing_code, ctl.REFUSED)
            self.assertEqual(missing_res["status"], "error")

            empty_dir = base / "empty-dir"
            empty_dir.mkdir()
            ok_code, ok_res = ctl.apply_selected_root(str(empty_dir), pref_file)
            self.assertEqual(ok_code, ctl.OK)
            self.assertTrue(ok_res["warning"])
            self.assertEqual(ctl.load_prefs(pref_file)["root"], str(empty_dir.resolve()))

            (empty_dir / "basalt_config.json").write_text("{}", encoding="utf-8")
            ok_code2, ok_res2 = ctl.apply_selected_root(str(empty_dir), pref_file)
            self.assertEqual(ok_code2, ctl.OK)
            self.assertEqual(ok_res2["warning"], "")
            self.assertTrue(ok_res2["configExists"])

    def test_pick_folder_handles_missing_picker_and_cancel(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            code, res = ctl.pick_folder_interactive(root, which_fn=lambda _: None)
            self.assertEqual(code, ctl.NO_PICKER)
            self.assertEqual(res["status"], "no-picker")

            code2, res2 = ctl.pick_folder_interactive(
                root,
                which_fn=lambda name: "/usr/bin/zenity" if name == "zenity" else None,
                run_fn=lambda *a, **kw: SimpleNamespace(returncode=1, stdout=""),
            )
            self.assertEqual(code2, ctl.OK)
            self.assertEqual(res2["status"], "cancelled")


class ConfigAndTelemetryTests(unittest.TestCase):
    def test_strip_json_comments_preserves_urls_in_strings(self):
        raw = """{
            // server comment
            "server": { "host": "127.0.0.1", "port": 9123 }, // trailing
            "models": [
                { "alias": "http://not-a-comment", "model": "models/a.basalt" }
            ]
        }"""
        cfg = ctl.parse_config_text(raw)
        self.assertEqual(ctl.server_port_from_config(cfg), 9123)
        self.assertEqual(ctl.model_choices(cfg), (["http://not-a-comment"], {}))

    def test_config_keeps_aliases_and_only_supplies_base_names(self):
        cfg = {"models": [
            {"alias": "Variant", "base": "Q", "adapter": ["a.gguf"]},
            {"alias": "Q", "model": "q.basalt", "adapter": "always.gguf"},
            {"alias": "Other", "base": "x" * (ctl.MAX_ALIAS_LEN + 1)},
        ]}
        self.assertEqual(ctl.model_choices(cfg), (["Variant", "Q", "Other"], {"Variant": "Q"}))

    def test_no_ui_is_a_server_switch(self):
        for key in ("no-ui", "no_ui", " --NO_UI "):
            self.assertTrue(ctl.api_only_from_config({"server": {key: True}}))
        for value in (False, None, "true", 1):
            self.assertFalse(ctl.api_only_from_config({"server": {"no-ui": value}}))
        self.assertFalse(ctl.api_only_from_config({"no-ui": True, "engine": {"no-ui": True}}))

    def test_split_port_with_bom_and_comments(self):
        cfg = ctl.parse_config_text('\ufeff{ // header\n"server":{"port":9123," --WEB_PORT ":"9124"},'
                                    '"models":[{"alias":"https://example.org"}]}')
        self.assertEqual(ctl.server_port_from_config(cfg), 9123)
        self.assertEqual(ctl.model_choices(cfg), (["https://example.org"], {}))
        self.assertTrue(ctl.api_only_from_config(cfg))
        self.assertTrue(ctl.api_only_from_config({"server": {"web-port": 0}}))
        for invalid in (True, False, 65536, -1, "oops", 8080):
            self.assertFalse(ctl.api_only_from_config({"server": {"web-port": invalid}}))

    def test_port_fallback(self):
        for text in ("", "{}", '{"server":{}}', '{"server":{"port":0}}', '{"server":{"port":65536}}', '{"server":{"port":"bad"}}'):
            self.assertEqual(ctl.server_port_from_config(ctl.parse_config_text(text)), 8080)
        for invalid in (True, False, "0", "-1", "65536", "1.5"):
            self.assertEqual(ctl.server_port_from_config({"server": {"port": invalid}}), 8080)

    def test_string_api_port_does_not_target_the_web_listener(self):
        for key in ("port", " --PORT "):
            cfg = {"server": {key: "9123", "web-port": 8080}}
            self.assertEqual(ctl.server_port_from_config(cfg), 9123)
            self.assertTrue(ctl.api_only_from_config(cfg))
            cfg["server"]["web-port"] = "9123"
            self.assertFalse(ctl.api_only_from_config(cfg))

    def test_poll_figures_idle_fallback_and_multi_gpu(self):
        body = json.dumps({
            "live": {"state": "idle", "tok_s": None, "prefill_tok_s_mean": None, "queued": 1,
                     "kv": {"used_tokens": 1200, "capacity_tokens": 262144}},
            "hardware": {
                "cpu": 18.5,
                "gpus": [
                    {"mem_used": 1000, "mem_total": 2000, "util": 85, "temp": 40, "power": 32.5, "power_limit": 220},
                    {"mem_used": 100, "mem_total": 200, "util": 10, "temp": 65, "power": 12, "power_limit": 180},
                ],
                "ram_used": 1024,
                "ram_total": 2048,
            },
            "requests": [{"decode_tok_s": 9.5, "prompt_tokens": 6000, "reused": 500, "prompt_ms": 1000.0}],
            "totals": {"requests": 298, "prompt": 400, "reused": 300},
        })
        figs = ctl.poll_figures(body, "M")
        self.assertTrue(figs["ok"])
        self.assertEqual(figs["vram_used"], 1100)
        self.assertEqual(figs["vram_total"], 2200)
        self.assertEqual(figs["gpu"], 85.0)
        self.assertEqual(figs["temperature"], 65.0)
        self.assertEqual(figs["watts"], 44.5)
        self.assertEqual(figs["watts_cap"], 400.0)
        self.assertEqual(figs["decode"], 9.5)
        self.assertEqual(figs["prefill"], 5500.0)
        self.assertTrue(figs["decode_last"])
        self.assertTrue(figs["prefill_last"])
        self.assertEqual(figs["reuse"], 75.0)
        self.assertEqual(figs["context"], 1200)
        self.assertEqual(figs["context_cap"], 262144)

    def test_prefill_requires_512_new_tokens(self):
        body = json.dumps({
            "live": {"tok_s": None, "prefill_tok_s_mean": None},
            "hardware": {"gpus": []},
            "requests": [{"decode_tok_s": 9.5, "prompt_tokens": 100, "reused": 200, "prompt_ms": 1000.0}],
        })
        figs = ctl.poll_figures(body, "M")
        self.assertIsNone(figs["prefill"])
        self.assertEqual(figs["decode"], 9.5)

    def test_config_and_models_bounds(self):
        cfg = {
            "models": [{"alias": f"m-{i}"} for i in range(ctl.MAX_MODELS + 25)]
            + [{"alias": "x" * (ctl.MAX_ALIAS_LEN + 1)}]
        }
        aliases, _ = ctl.model_choices(cfg)
        self.assertEqual(len(aliases), ctl.MAX_MODELS)

        too_many = json.dumps({
            "data": [row(f"m-{i}", "unloaded") for i in range(ctl.MAX_MODELS + 1)]
        })
        self.assertEqual(ctl.parse_models_response(too_many)[0], ctl.REFUSED)

        too_long = json.dumps({
            "data": [row("a" * (ctl.MAX_ALIAS_LEN + 1), "loaded")]
        })
        self.assertEqual(ctl.parse_models_response(too_long)[0], ctl.REFUSED)


class ProcAndCmdlineVerificationTests(unittest.TestCase):
    def test_proc_net_tcp_parsing_v4_and_v6(self):
        tcp4 = "\n".join([
            "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode",
            "   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 12345 1 0",
            "   1: 00000000:1F90 00000000:0000 01 00000000:00000000 00:00000000 00:00000000  1000        0 99999 1 0",
            "   2: 0A000001:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00:00000000  1000        0 77777 1 0",
        ])
        self.assertEqual(ctl._parse_proc_net_inodes(tcp4, 8080, ipv6=False), {"12345"})

        tcp6 = "\n".join([
            "  sl  local_address                         remote_address                        st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode",
            "   0: 00000000000000000000000001000000:1F90 00000000000000000000000000000000:0000 0A 00000000:00000000 00:00000000 00000000  1000 0 54321 1 0",
        ])
        self.assertEqual(ctl._parse_proc_net_inodes(tcp6, 8080, ipv6=True), {"54321"})

    def test_cmdline_verification(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            engine = root / "bin" / "basalt"
            config = root / "basalt_config.json"
            good = ["python3", "-m", "serve.server", "--engine-bin", str(engine), "--config", str(config), "--lazy"]
            good_eq = ["python3", "-m", "serve.server", f"--engine-bin={engine}", f"--config={config}"]
            wrong_cfg = ["python3", "-m", "serve.server", "--engine-bin", str(engine), "--config", "/tmp/other.json"]
            wrong_mod = ["python3", "-m", "http.server", "--engine-bin", str(engine), "--config", str(config)]
            self.assertTrue(ctl.cmdline_matches_basalt(good, engine, config))
            self.assertTrue(ctl.cmdline_matches_basalt(good_eq, engine, config))
            self.assertFalse(ctl.cmdline_matches_basalt(wrong_cfg, engine, config))
            self.assertFalse(ctl.cmdline_matches_basalt(wrong_mod, engine, config))


class ServerControlStateMachineTests(unittest.TestCase):
    def test_start_launches_and_waits(self):
        fake = FakeServer(up=False, boot=2, rows=[row("A", "unloaded")])
        code = ctl.ensure_ready(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.OK)
        self.assertEqual(fake.log, ["/v1/models", "launch", "/v1/models", "/v1/models", "/v1/models"])
        self.assertAlmostEqual(fake.clock, 1.5)

    def test_start_timeout(self):
        fake = FakeServer(up=False, boot=None)
        code = ctl.ensure_ready(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.UNREACHABLE)
        self.assertAlmostEqual(fake.clock, 90.0)

    def test_stop_unverified_sends_nothing(self):
        fake = FakeServer(owned=False, rows=[row("A", "loaded")])
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.UNVERIFIED)
        self.assertEqual(fake.log, ["claim"])

    def test_stop_unloads_pauses_then_kills(self):
        fake = FakeServer(rows=[row("A", "loaded")], pause='{"unload":"unloaded"}')
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.OK)
        self.assertEqual(
            fake.log,
            ["claim", "/v1/models", '/v1/unload {"model": "A"}', '/pause {"unload":true}', "kill 4242"],
        )

    def test_shared_engine_poll_and_verified_stop(self):
        rows = [dict(row("Variant", "loaded"), parent="Q"), row("Other", "loaded"),
                row("Q", "loaded"), dict(row("Second", "loaded"), parent="Q")]
        fake = FakeServer(rows=rows, metrics='{"hardware":{"gpus":[]},"live":{"tok_s":5},"requests":[]}')
        status = ctl.poll_status(8080, fake)
        self.assertEqual(fake.log, ["/v1/models", "/metrics"])
        self.assertEqual(status["loaded"], "Q")
        wb = ctl.format_waybar(status, 8080, show_rate=True)
        self.assertIn("Shared engine loaded: Q", wb["tooltip"])
        self.assertIn("5.0 t/s", wb["text"])
        self.assertEqual(ctl.loaded_engines(rows[:1]), ["Variant"])
        fake.log.clear()
        self.assertEqual(ctl.stop_server(8080, Path("/opt/basalt"), fake, fake), ctl.OK)
        self.assertEqual(fake.log, ["claim", "/v1/models", '/v1/unload {"model": "Q"}',
                                    '/v1/unload {"model": "Other"}', '/pause {"unload":true}', "kill 4242"])
        for reply in (None, '{"status":"unsupported","loaded":true}'):
            with self.subTest(unload=reply):
                fake = FakeServer(rows=rows, unload=reply)
                self.assertEqual(ctl.unload_model(8080, "Variant", fake), ctl.REFUSED)
                self.assertEqual(ctl.stop_server(8080, Path("/opt/basalt"), fake, fake), ctl.NOT_STOPPED)
                self.assertEqual(fake.log, ['/v1/unload {"model": "Variant"}', "claim", "/v1/models",
                                            '/v1/unload {"model": "Q"}'])
        rows[-1]["status"]["value"] = "loading"
        fake = FakeServer(rows=rows)
        self.assertEqual(ctl.stop_server(8080, Path("/opt/basalt"), fake, fake), ctl.NOT_STOPPED)
        self.assertEqual(fake.log, ["claim", "/v1/models"])

    def test_stop_refuses_when_loading(self):
        fake = FakeServer(rows=[row("A", "unloaded"), row("B", "loading")])
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.NOT_STOPPED)
        self.assertEqual(fake.log, ["claim", "/v1/models"])

    def test_unsupported_unload_prevents_pause_and_kill(self):
        fake = FakeServer(rows=[row("A", "loaded")], unload='{"status":"unsupported","loaded":true}')
        self.assertEqual(ctl.unload_model(8080, "A", fake), ctl.REFUSED)
        self.assertEqual(ctl.stop_server(8080, Path("/opt/basalt"), fake, fake), ctl.NOT_STOPPED)
        self.assertEqual(fake.log, ['/v1/unload {"model": "A"}', "claim", "/v1/models", '/v1/unload {"model": "A"}'])
        for reply in ('{"status":"unloaded"}', '{"status":"not loaded"}', '{}'):
            self.assertEqual(ctl.unload_model(8080, "A", FakeServer(unload=reply)), ctl.OK)

    def test_slow_stop_reserves_wake_after_late_pause_or_failed_kill(self):
        class SlowStop(FakeServer):
            def api_only(self, port, deadline, now_fn):
                self.sleep(2)
                return False

            def request(self, port, path, body="", timeout=None):
                result = super().request(port, path, body, timeout)
                if path == "/v1/unload":
                    self.sleep(14)
                if path == "/pause":
                    self.sleep(min(timeout, self.pause_delay))
                    if self.pause_delay > timeout:
                        return ctl.TIMED_OUT, ""
                return result

            def kill(self, pid, port, deadline):
                self.clock = deadline
                return super().kill(pid, port, deadline)

        for delay, wakes, expected in [(15, 0, ctl.NOT_STOPPED), (15, None, ctl.STILL_PAUSED), (9, 0, ctl.NOT_STOPPED)]:
            with self.subTest(delay=delay, wakes=wakes):
                fake = SlowStop(rows=[row("A", "loaded"), row("B", "loaded")], wakes=wakes, dies=False)
                fake.pause_delay = delay
                code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, fake.sleep, fake.now)
                self.assertEqual(code, expected)
                self.assertEqual("kill 4242" in fake.log, delay == 9)
                self.assertEqual(fake.log[-1], "/wake {}")
                self.assertEqual(fake.clock, 45 if wakes is None else 40)

    def test_slow_owner_rescan_abandons_partial_match_and_wakes(self):
        proc = ctl.LinuxProcessControl(Path("/fixture"))
        tcp = "header\n0: 0100007F:1F90 0:0 0A 0 0 0 0 0 12345\n"

        for slow in ("processes", "fds"):
            with self.subTest(slow=slow):
                fake = FakeServer(rows=[row("A", "unloaded")])

                def claim(*args):
                    fake.sleep(35)
                    return 4242

                def entries(path):
                    if path == proc.proc_root:
                        yield SimpleNamespace(name="4242", path="/fixture/4242")
                        yield SimpleNamespace(name="5555", path="/fixture/5555")
                        if slow != "processes":
                            return
                    elif str(path) == "/fixture/4242/fd":
                        yield "owner"
                        return
                    elif slow != "fds":
                        return
                    for _ in range(12):
                        fake.sleep(1)
                        yield SimpleNamespace(name="other")

                with (
                    patch.object(proc, "claim", claim),
                    patch.object(Path, "read_text", return_value=tcp),
                    patch.object(ctl.os, "scandir", lambda path: nullcontext(entries(path))),
                    patch.object(ctl.os, "readlink", lambda fd: "socket:[12345]" if fd == "owner" else ""),
                    patch.object(ctl.time, "monotonic", fake.now),
                    patch.object(ctl.os, "kill") as kill,
                ):
                    code = ctl.stop_server(8080, Path("/fixture"), fake, proc, fake.sleep, fake.now)
                kill.assert_not_called()
                self.assertEqual(code, ctl.NOT_STOPPED)
                self.assertEqual(fake.log[-1], "/wake {}")
                self.assertEqual(fake.clock, 40)

    def test_stop_busy_pause_wakes_without_killing(self):
        fake = FakeServer(rows=[row("A", "unloaded")], pause='{"unload":"busy"}', wakes=2)
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.NOT_STOPPED)
        self.assertEqual(
            fake.log,
            ["claim", "/v1/models", '/pause {"unload":true}', "/wake {}", "/wake {}", "/wake {}"],
        )
        self.assertAlmostEqual(fake.clock, 2.0)

    def test_stop_still_paused_after_30s(self):
        fake = FakeServer(rows=[row("A", "unloaded")], pause='{"unload":"busy"}', wakes=None)
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.STILL_PAUSED)
        self.assertAlmostEqual(fake.clock, 30.0)

    def test_waybar_output(self):
        fake = FakeServer(
            rows=[row("Qwen4", "loaded")],
            metrics=json.dumps({
                "live": {"tok_s": 47.4, "prefill_tok_s_mean": 1539.0},
                "hardware": {"gpus": [{"mem_used": 9800000000, "mem_total": 12878610432}], "ram_used": 21000000000, "ram_total": 33376534528},
                "requests": [],
            }),
        )
        status = ctl.poll_status(8080, fake)
        wb = ctl.format_waybar(status, 8080, show_rate=True)
        self.assertEqual(wb["class"], "loaded")
        self.assertIn("47.4 t/s", wb["text"])
        self.assertIn("Loaded: Qwen4", wb["tooltip"])

    def test_multi_request_actions_clamp_per_request_timeout_to_remaining_deadline(self):
        class TimedFake(FakeServer):
            def __init__(self, step_cost: float, **kw):
                super().__init__(**kw)
                self.step_cost = step_cost
                self.timeouts: list[tuple[str, float | None]] = []

            def request(self, port: int, path: str, body: str = "", timeout: float | None = None):
                self.timeouts.append((path, timeout))
                self.clock += self.step_cost
                return super().request(port, path, body, timeout)

        # load_model shares one overall deadline across ensure_ready + /v1/load
        fake_load = TimedFake(
            step_cost=2.0,
            up=False,
            boot=1,
            rows=[row("A", "unloaded")],
        )
        code = ctl.load_model(
            8080,
            Path("/opt/basalt"),
            "A",
            fake_load,
            fake_load,
            sleep_fn=fake_load.sleep,
            now_fn=fake_load.now,
            deadline_s=10.0,
        )
        self.assertEqual(code, ctl.OK)
        self.assertEqual([p for p, _ in fake_load.timeouts], ["/v1/models", "/v1/models", "/v1/models", "/v1/load"])
        # After 3 probes * 2.0s + 2 sleeps * 0.5s = 7.0s spent, /v1/load gets <= 3.0s remaining
        load_timeout = fake_load.timeouts[-1][1]
        self.assertIsNotNone(load_timeout)
        self.assertAlmostEqual(load_timeout, 3.0)

        # stop_server shares one overall deadline across /v1/models + N*/v1/unload + /pause + /wake
        fake_stop = TimedFake(
            step_cost=3.0,
            rows=[row("A", "loaded"), row("B", "loaded")],
            pause='{"unload":"busy"}',
            wakes=None,
        )
        stop_code = ctl.stop_server(
            8080,
            Path("/opt/basalt"),
            fake_stop,
            fake_stop,
            sleep_fn=fake_stop.sleep,
            now_fn=fake_stop.now,
            deadline_s=8.0,
        )
        self.assertEqual(stop_code, ctl.TIMED_OUT)
        self.assertLessEqual(fake_stop.clock, 9.0)
        # Second /v1/unload should have had its timeout clamped to remaining <= 2.0s
        unload_timeouts = [t for p, t in fake_stop.timeouts if p == "/v1/unload"]
        self.assertEqual(len(unload_timeouts), 2)
        self.assertLessEqual(unload_timeouts[1], 2.0)


class ListenerCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.web = self.api = 204
        self.aliases = ['A "small"', "B & C"]
        self.loaded = ""
        self.posts = []
        self.options = []
        self.starting = True
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, data=None):
                self.send_response(status)
                self.end_headers()
                if data is not None:
                    self.wfile.write(json.dumps(data).encode())

            def do_OPTIONS(self):
                fixture.options.append(self.path)
                self.reply(fixture.api if self.path == "/v1/models" else fixture.web)

            def do_GET(self):
                if self.path == "/v1/models":
                    self.reply(200, {"data": [row(a, "loaded" if a == fixture.loaded else "unloaded")
                                              for a in fixture.aliases]})
                elif self.path == "/metrics" and fixture.starting:
                    fixture.starting = False
                    self.reply(503, {"error": {"type": "server_error"}})
                elif self.path == "/metrics":
                    self.reply(200, {"hardware": {"gpus": []}, "live": {"tok_s": 5}})
                else:
                    self.reply(404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fixture.posts.append((self.path, body))
                if body.get("model") not in fixture.aliases:
                    return self.reply(404, {"error": {"message": "model not found"}})
                fixture.loaded = body["model"] if self.path == "/v1/load" else ""
                self.reply(200, {})

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.proc = FakeServer()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(ctl, "load_prefs", return_value={}))
        self.opened = self.enterContext(patch.object(ctl, "open_target", return_value=ctl.OK))

    def command(self, *args, no_ui=False, **settings):
        server = {"port": self.port, "no-ui": no_ui, **settings}
        (self.root / "basalt_config.json").write_text(json.dumps({"server": server}))
        out = io.StringIO()
        with redirect_stdout(out):
            code = ctl.main(["--root", str(self.root), *args])
        return code, json.loads(out.getvalue() or "{}")

    def test_cli_only_listener_blocks_controls_but_start_and_metrics_recover(self):
        self.web = 404
        self.loaded = self.aliases[0]
        for args in [("open-web",), ("load", "B & C"), ("unload", self.loaded)]:
            code, payload = self.command(*args)
            self.assertEqual(code, ctl.API_ONLY)
            self.assertIn("--no-ui", payload["message"])
        self.assertEqual(ctl.stop_server(self.port, self.root, ctl.LoopbackClient(), self.proc), ctl.API_ONLY)
        self.assertEqual(self.proc.log, ["claim"])
        self.assertEqual(self.command("start")[0], ctl.OK)
        _, first = self.command("status")
        _, second = self.command("status")
        self.assertEqual(first["loaded"], self.loaded)
        self.assertFalse(first["figures"]["ok"])
        self.assertEqual(second["figures"]["decode"], 5)
        self.assertEqual(self.options, ["/v1/load", "/v1/models"] * 4)
        self.assertEqual(self.posts, [])
        self.opened.assert_not_called()

    def test_config_fallback_and_live_override(self):
        self.web = 501
        self.assertEqual(self.command("open-web", no_ui=True)[0], ctl.API_ONLY)
        self.assertEqual(self.command("load", "B & C", no_ui=True)[0], ctl.API_ONLY)
        self.assertEqual(self.posts, [])
        self.web = 204
        self.assertEqual(self.command("open-web", no_ui=True)[0], ctl.OK)
        self.opened.assert_called_once_with(f"http://127.0.0.1:{self.port}/")

    def test_picker_preserves_adapter_alias_as_one_argument(self):
        alias = '--variant "A" & B'
        self.aliases.append(alias)
        for action in ("load", "unload"):
            self.assertEqual(self.command(action, "--", alias)[0], ctl.OK)
            self.assertEqual(self.posts[-1], (f"/v1/{action}", {"model": alias}))

    def test_offline_split_port_blocks_implicit_launch_but_allows_start_and_live_override(self):
        with patch.object(ctl.LoopbackClient, "request", return_value=(ctl.UNREACHABLE, "")) as request, \
             patch.object(ctl.LinuxProcessControl, "launch", return_value=False) as launch:
            for args in [("open-web",), ("load", "B & C"), ("unload", "B & C")]:
                self.assertEqual(self.command(*args, port="9123", web_port=8080)[0], ctl.API_ONLY)
                self.assertEqual(request.call_args.args[0], 9123)
            self.opened.assert_not_called()
            launch.assert_not_called()
            self.assertEqual(self.command("start", web_port=9001)[0], ctl.REFUSED)
            launch.assert_called_once()
        self.assertEqual(self.command("load", "B & C", web_port=9001)[0], ctl.OK)

    def test_alias_round_trip_and_unrelated_404s(self):
        a, b = self.aliases
        for action, alias, expected in [("load", a, a), ("unload", a, ""), ("load", b, b)]:
            self.assertEqual(self.command(action, alias)[0], ctl.OK)
            self.assertEqual(self.command("status")[1]["loaded"], expected)
        self.assertEqual(self.posts, [("/v1/load", {"model": a}), ("/v1/unload", {"model": a}),
                                      ("/v1/load", {"model": b})])
        self.assertEqual(self.command("load", "missing")[0], ctl.REFUSED)
        self.web = self.api = 404
        self.assertEqual(self.command("unload", b)[0], ctl.OK)


def _start_raw_server(handler):
    """Run a single-purpose loopback TCP server on an ephemeral port."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    srv.settimeout(0.2)
    port = srv.getsockname()[1]
    stop_evt = threading.Event()
    threads: list[threading.Thread] = []

    def accept_loop():
        while not stop_evt.is_set():
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            t = threading.Thread(target=_handle_conn, args=(conn,), daemon=True)
            threads.append(t)
            t.start()

    def _handle_conn(conn: socket.socket):
        try:
            conn.settimeout(2.0)
            req = b""
            while b"\r\n\r\n" not in req and len(req) < 8192:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                req += chunk
            first_line = req.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
            parts = first_line.split(" ")
            path = parts[1] if len(parts) >= 2 else "/"
            handler(conn, path, stop_evt)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    accept_thread = threading.Thread(target=accept_loop, daemon=True)
    accept_thread.start()

    def close():
        stop_evt.set()
        try:
            srv.close()
        except OSError:
            pass
        accept_thread.join(timeout=2.0)
        for t in threads:
            t.join(timeout=1.0)

    return port, close


def _send_chunk(conn: socket.socket, data: bytes) -> None:
    conn.sendall(f"{len(data):x}\r\n".encode("ascii") + data + b"\r\n")


class StreamingLimitAndDeadlineRegressionTests(unittest.TestCase):
    def test_rejects_oversize_content_length_before_reading_body(self):
        body_bytes_sent = 0
        declared_size = 64 * 1024 * 1024

        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            nonlocal body_bytes_sent
            conn.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Length: {declared_size}\r\nConnection: close\r\n\r\n".encode("ascii")
            )
            payload = b"A" * 16384
            for _ in range(declared_size // len(payload)):
                if stop_evt.is_set():
                    break
                try:
                    conn.sendall(payload)
                    body_bytes_sent += len(payload)
                except OSError:
                    break

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            code, body = client.request(port, "/v1/models", timeout=2.0, max_bytes=4096, chunk_size=1024)
            self.assertEqual(code, ctl.OVERSIZE)
            self.assertEqual(body, "")
            # Client closed immediately upon seeing Content-Length without draining 64 MiB.
            self.assertLess(body_bytes_sent, 2 * 1024 * 1024)
        finally:
            close()

    def test_rejects_oversize_chunked_slow_drip_without_buffering_all(self):
        chunks_sent = 0
        total_chunks = 400  # 200 KiB if fully streamed

        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            nonlocal chunks_sent
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            )
            piece = b"x" * 512
            for _ in range(total_chunks):
                if stop_evt.is_set():
                    break
                try:
                    _send_chunk(conn, piece)
                    chunks_sent += 1
                    time.sleep(0.005)
                except OSError:
                    break
            try:
                conn.sendall(b"0\r\n\r\n")
            except OSError:
                pass

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            t0 = time.monotonic()
            code, body = client.request(port, "/metrics", timeout=5.0, max_bytes=2048, chunk_size=512)
            elapsed = time.monotonic() - t0
            self.assertEqual(code, ctl.OVERSIZE)
            self.assertEqual(body, "")
            # Stopped right after exceeding 2048 bytes, never buffered anywhere near all 400 chunks.
            self.assertLess(chunks_sent, 40)
            self.assertLess(elapsed, 1.5)
        finally:
            close()

    def test_accepts_exact_max_bytes_chunked_and_content_length(self):
        exact = b"z" * 4096

        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            if path == "/chunked":
                conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
                for i in range(0, len(exact), 1024):
                    _send_chunk(conn, exact[i : i + 1024])
                conn.sendall(b"0\r\n\r\n")
            else:
                conn.sendall(
                    f"HTTP/1.1 200 OK\r\nContent-Length: {len(exact)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + exact
                )

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            code1, body1 = client.request(port, "/exact", timeout=2.0, max_bytes=4096, chunk_size=1024)
            code2, body2 = client.request(port, "/chunked", timeout=2.0, max_bytes=4096, chunk_size=1024)
            self.assertEqual((code1, len(body1)), (ctl.OK, 4096))
            self.assertEqual((code2, len(body2)), (ctl.OK, 4096))
        finally:
            close()

    def test_trickling_body_and_headers_fail_within_overall_deadline(self):
        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            if path == "/slow-headers":
                raw = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"
                for i in range(len(raw)):
                    if stop_evt.is_set():
                        break
                    try:
                        conn.sendall(raw[i : i + 1])
                        time.sleep(0.03)
                    except OSError:
                        break
                return
            conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for _ in range(200):
                if stop_evt.is_set():
                    break
                try:
                    _send_chunk(conn, b"a")
                    time.sleep(0.03)
                except OSError:
                    break

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            for endpoint in ("/slow-body", "/slow-headers"):
                t0 = time.monotonic()
                code, body = client.request(port, endpoint, timeout=0.35)
                elapsed = time.monotonic() - t0
                self.assertEqual(code, ctl.TIMED_OUT, f"expected TIMED_OUT for {endpoint}")
                self.assertEqual(body, "")
                self.assertLess(elapsed, 1.2, f"{endpoint} exceeded deadline budget ({elapsed:.2f}s)")
        finally:
            close()

    def test_load_unload_and_stop_fail_within_overall_deadline_on_trickling_server(self):
        models_json = json.dumps({"data": [row("A", "loaded")]}).encode("utf-8")

        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            if path == "/v1/models":
                conn.sendall(
                    f"HTTP/1.1 200 OK\r\nContent-Length: {len(models_json)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + models_json
                )
                return
            # Trickle responses on /v1/load, /v1/unload, /pause
            conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for _ in range(200):
                if stop_evt.is_set():
                    break
                try:
                    _send_chunk(conn, b" ")
                    time.sleep(0.03)
                except OSError:
                    break

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            fake_proc = FakeServer(owned=True)

            t0 = time.monotonic()
            load_code = ctl.load_model(port, Path("/opt/basalt"), "A", client, fake_proc, deadline_s=0.45)
            self.assertEqual(load_code, ctl.TIMED_OUT)
            self.assertLess(time.monotonic() - t0, 1.5)

            t1 = time.monotonic()
            unload_code = ctl.unload_model(port, "A", client, deadline_s=0.4)
            self.assertEqual(unload_code, ctl.TIMED_OUT)
            self.assertLess(time.monotonic() - t1, 1.5)

            t2 = time.monotonic()
            stop_code = ctl.stop_server(port, Path("/opt/basalt"), client, fake_proc, deadline_s=0.45)
            self.assertEqual(stop_code, ctl.TIMED_OUT)
            self.assertLess(time.monotonic() - t2, 1.5)
        finally:
            close()

    def test_start_fails_within_overall_deadline_on_trickling_models(self):
        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for _ in range(200):
                if stop_evt.is_set():
                    break
                try:
                    _send_chunk(conn, b" ")
                    time.sleep(0.03)
                except OSError:
                    break

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            fake_proc = FakeServer(launches=True)
            t0 = time.monotonic()
            code = ctl.ensure_ready(port, Path("/opt/basalt"), client, fake_proc, deadline_s=0.4)
            self.assertEqual(code, ctl.TIMED_OUT)
            self.assertLess(time.monotonic() - t0, 1.5)
            self.assertNotIn("launch", fake_proc.log)
        finally:
            close()

    def test_poll_status_reports_oversize_metrics_without_buffering_all(self):
        models_json = json.dumps({"data": [row("A", "loaded")]}).encode("utf-8")

        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            if path == "/v1/models":
                conn.sendall(
                    f"HTTP/1.1 200 OK\r\nContent-Length: {len(models_json)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + models_json
                )
                return
            conn.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Length: {ctl.MAX_RESPONSE_BYTES + 4096}\r\nConnection: close\r\n\r\n".encode(
                    "ascii"
                )
            )

        port, close = _start_raw_server(handler)
        try:
            client = ctl.LoopbackClient()
            status = ctl.poll_status(port, client, deadline_s=2.0)
            self.assertEqual(status["code"], ctl.OK)
            self.assertEqual(status["metrics_code"], ctl.OVERSIZE)
            self.assertEqual(status["phase"], "loaded")
            self.assertEqual(status["loaded"], "A")
            self.assertFalse(status["figures"]["ok"])
            self.assertIn("oversized", status["message"].lower())
        finally:
            close()

    def test_cli_status_reports_oversize_with_nonzero_exit_and_clear_message(self):
        def handler(conn: socket.socket, path: str, stop_evt: threading.Event):
            conn.sendall(
                f"HTTP/1.1 200 OK\r\nContent-Length: {ctl.MAX_RESPONSE_BYTES + 1024}\r\nConnection: close\r\n\r\n".encode(
                    "ascii"
                )
            )

        port, close = _start_raw_server(handler)
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                (root / "basalt_config.json").write_text(
                    json.dumps({"server": {"port": port}, "models": [{"alias": "A"}]}),
                    encoding="utf-8",
                )
                buf = io.StringIO()
                with redirect_stdout(buf):
                    exit_code = ctl.main(["--root", str(root), "status"])
                payload = json.loads(buf.getvalue())
                self.assertEqual(exit_code, ctl.OVERSIZE)
                self.assertEqual(payload["code"], ctl.OVERSIZE)
                self.assertEqual(payload["phase"], "unavailable")
                self.assertIn("oversized", payload["message"].lower())
        finally:
            close()


if __name__ == "__main__":
    unittest.main()
