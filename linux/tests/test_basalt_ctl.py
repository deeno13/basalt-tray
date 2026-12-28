"""Unit tests for linux/basalt-ctl.py mirroring tests.blood and server_tests.blood."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

CTL_PATH = Path(__file__).resolve().parents[1] / "basalt-ctl.py"
SPEC = importlib.util.spec_from_file_location("basalt_ctl", CTL_PATH)
assert SPEC and SPEC.loader
ctl = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ctl)


class FakeServer:
    def __init__(
        self,
        *,
        up: bool = True,
        launches: bool = True,
        boot: int | None = 0,
        owned: bool = True,
        dies: bool = True,
        rows: list[dict] | None = None,
        unloads: bool = True,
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
        self.unloads = unloads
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
            return (ctl.OK, "{}") if self.unloads else (ctl.REFUSED, "")
        if path == "/pause":
            return (ctl.OK, self.pause) if self.pause is not None else (ctl.REFUSED, "")
        if path == "/wake":
            return (ctl.OK, "{}") if self._spent("wakes") else (ctl.REFUSED, "")
        return ctl.REFUSED, ""

    def launch(self, root: Path, engine: Path, config: Path) -> bool:
        self.log.append("launch")
        return self.launches

    def claim(self, port: int, engine: Path, config: Path) -> int | None:
        self.log.append("claim")
        return 4242 if self.owned else None

    def kill(self, pid: int, port: int) -> bool:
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
        self.assertEqual(ctl.model_aliases_from_config(cfg), ["http://not-a-comment"])

    def test_port_fallback(self):
        for text in ("", "{}", '{"server":{}}', '{"server":{"port":0}}', '{"server":{"port":65536}}', '{"server":{"port":"bad"}}'):
            self.assertEqual(ctl.server_port_from_config(ctl.parse_config_text(text)), 8080)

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
        aliases = ctl.model_aliases_from_config(cfg)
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

    def test_stop_refuses_when_loading(self):
        fake = FakeServer(rows=[row("A", "unloaded"), row("B", "loading")])
        code = ctl.stop_server(8080, Path("/opt/basalt"), fake, fake, sleep_fn=fake.sleep, now_fn=fake.now)
        self.assertEqual(code, ctl.NOT_STOPPED)
        self.assertEqual(fake.log, ["claim", "/v1/models"])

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


if __name__ == "__main__":
    unittest.main()
