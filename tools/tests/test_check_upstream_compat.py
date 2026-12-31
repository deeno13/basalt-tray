"""Offline tests for tools/check_upstream_compat.py using compact source snippets."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "check_upstream_compat.py"
SPEC = importlib.util.spec_from_file_location("check_upstream_compat", SCRIPT)
assert SPEC and SPEC.loader
compat = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = compat
SPEC.loader.exec_module(compat)

BASALT = next(e for e in compat.ENGINES if e.key == "basalt")
ADA = next(e for e in compat.ENGINES if e.key == "ada")

SNIPPETS = {
    "data/flags.toml": """[server]
port.flag = { type = "int", default = 8080 }
config.flag = { value = "FILE", scope = "command-line" }
lazy.flag = { action = "switch" }
no-ui.flag = { action = "switch" }
web-port.flag = { type = "int" }
web-host.flag = { by_hand = true }
""",
    "serve/handler.py": """\
WEB_PATHS = frozenset({"", "/load", "/unload", "/sleep", "/wake", "/pause",
                       "/models/load", "/models/unload", "/v1/load", "/v1/unload"})

def _serves(path, surface):
    if surface is None:
        return True
    web = path in WEB_PATHS
    return web if surface == "web" else not web

def make_handler(router, surface=None):
    class Handler:
        def do_OPTIONS(self):
            if not _serves(path, surface):
                return self._json(404, {"error": {"message": "not found"}})
            self.send_response(204)

        def do_GET(self):
            path = request_path(self.path)
            if path in ("", "/api-monitor"):
                return self._static(web_files.page(""))
            if path == "/metrics":
                return self._json(200, router.metrics(shown))
            if path in ("/v1/models", "/models"):
                models = router.models()
                return self._json(200, {"data": models, "models": models})

        def do_POST(self):
            path = request_path(self.path)
            req = json_object(self._body())
            if path in ("/sleep", "/wake"):
                body = {"status": str(router.sleep_control(wake=path == "/wake"))}
                self._json(200, body)
            if path == "/pause":
                result = router.pause(req.get("unload", False))
                self._json(200, {"status": "paused", "unload": result})
            if path in ("/v1/load", "/v1/unload", "/models/load", "/models/unload"):
                target = router.service_for(req.get("model"))
                if path == "/v1/unload":
                    result = router.unload(target)
                else:
                    router.load(target)
                self._json(200, {"status": result})
    return Handler
""",
    "serve/handler_server.py": """\
def serve_http(target, *, make_handler, host="127.0.0.1", port=8080,
               web_host="127.0.0.1", web_port=None, sock=None, no_ui=False):
    router = target
    split = web_port is not None and not no_ui
    if no_ui:
        httpd = _server((host, port), make_handler(router, surface="api"), sock)
    elif not split:
        httpd = _server((host, port), make_handler(router), sock)
        httpd.ui_state = UIState(router)
    else:
        httpd = _server((host, port), make_handler(router, surface="api", web_port=web_port), sock)
        web = Server((web_host, web_port), make_handler(router, surface="web"))
        httpd.web = web
    return httpd
""",
    "serve/router.py": """\
class Router:
    def pause(self, unload=False):
        if not unload:
            return "paused"
        results = self.unload_loaded()
        if "busy" in results:
            return "busy"
        return "unloaded" if "unloaded" in results else "not loaded"
""",
    "serve/config.py": """\
SERVER_FLAGS = flag_table.load()["server"]

def config_name(key):
    return str(key).strip().lower().replace("_", "-").removeprefix("--")

def option_words(key, value, act):
    name = config_name(key)
    flag = "--" + name
    if act.nargs == 0:
        return [flag] if value else []
    return [flag, str(value)]

def load_config_file(raw, known):
    server = raw.get("server", {})
    for key, value in server.items():
        name = config_name(key)
        option_words(key, value, known[name])

def model_settings(ap, cli):
    cfg = load_config_file(raw, known)

def build_parser():
    ap = argparse.ArgumentParser()
    for key, entry in SERVER_FLAGS.items():
        ap.add_argument(f"--{key}")
    return ap
""",
    "serve/service_core.py": """\
class ServiceCore:
    def __init__(self):
        self.totals = {"prompt": 0, "reused": 0}

    def model_entry(self):
        value = "loading" if self.loading else "loaded" if self.loaded() else "unloaded"
        row = {"id": self.model, "owned_by": "basalt", "status": {"value": value}}
        return row
""",
    "serve/service_status.py": """\
class ServiceStatus:
    def run_state(self):
        return {"state": "idle", "tok_s": 0.0, "prefill_tok_s_mean": 0.0}

    def kv_cells(self):
        return {"used_tokens": 0, "capacity_tokens": None}

    def metrics(self):
        run = self.run_state()
        live = {**run, "queued": 0, "kv": self.kv_cells()}
        totals = {"requests": 0, **self.totals}
        return {"live": live, "hardware": hardware_view(), "requests": [], "totals": totals}
""",
    "serve/service_finish.py": """\
class ServiceFinish:
    def _finish_request(self, st):
        self.history.append({
            "decode_tok_s": None, "prompt_tokens": 0, "reused": 0, "prompt_ms": None,
        })
""",
    "serve/util/telemetry.py": """\
GPU_KEYS = ("util", "mem_used", "mem_total", "temp", "power", "power_limit")

class Telemetry:
    def sample(self):
        s = {"gpus": []}
        s["gpus"].append({"index": 0, **{k: g.get(k) for k in GPU_KEYS}})
        s["cpu"] = s["ram_used"] = s["ram_total"] = None
        return s
""",
}


def analyze(files: dict[str, str], engine: compat.EngineSpec) -> list[compat.Finding]:
    return compat.analyze_bundle(engine, compat.Bundle(files))


def changed(relpath: str, old: str, new: str) -> dict[str, str]:
    files = dict(SNIPPETS)
    assert old in files[relpath], f"missing mutation target in {relpath}"
    files[relpath] = files[relpath].replace(old, new, 1)
    return files


def assert_finding(case: unittest.TestCase, files: dict[str, str], engine: compat.EngineSpec,
                   area: str, needle: str) -> None:
    findings = analyze(files, engine)
    case.assertTrue(
        any(f.level == "drift" and f.area == area and needle in f.message for f in findings),
        f"expected drift in {area} containing {needle!r}, got {findings!r}",
    )


class FakeClient:
    def __init__(self, *, tags=None, files=None, errors=None):
        self.tags = tags or {}
        self.files = files or {}
        self.errors = errors or {}

    def latest_release(self, repo: str) -> dict[str, str]:
        if repo in self.errors:
            raise self.errors[repo]
        tag = self.tags.get(repo, next(e.reviewed_tag for e in compat.ENGINES if e.repo == repo))
        return {"tag": tag, "published_at": "2026-01-01T00:00:00Z"}

    def resolve_commit(self, repo: str, tag: str) -> str:
        return ("a" if repo.endswith("/basalt") else "b") * 40

    def fetch_file(self, repo: str, commit: str, path: str) -> str:
        files = self.files.get(repo, SNIPPETS)
        if isinstance(files, Exception):
            raise files
        if path not in files:
            raise compat.UnverifiedError(f"{repo}: required upstream file missing at commit: {path}")
        return files[path]


class ContractTests(unittest.TestCase):
    def test_snippets_pass_for_both_engines(self) -> None:
        self.assertEqual(analyze(SNIPPETS, BASALT), [])
        self.assertEqual(analyze(SNIPPETS, ADA), [])

    def test_base_does_not_require_ada_no_ui(self) -> None:
        files = dict(SNIPPETS)
        files["data/flags.toml"] = files["data/flags.toml"].replace("no-ui.flag = { action = \"switch\" }\n", "")
        self.assertEqual(analyze(files, BASALT), [])
        assert_finding(self, files, ADA, "config", "no-ui")

    def test_missing_models_route_is_flagged(self) -> None:
        files = changed("serve/handler.py", '("/v1/models", "/models")', '("/v1/model-list", "/models")')
        assert_finding(self, files, ADA, "routes", "GET /v1/models")

    def test_removed_v1_load_web_hiding_is_flagged(self) -> None:
        files = changed("serve/handler.py", '"/models/unload", "/v1/load", "/v1/unload"', '"/models/unload", "/v1/unload"')
        assert_finding(self, files, ADA, "routes", "WEB_PATHS")

    def test_removed_unused_web_aliases_does_not_fail(self) -> None:
        files = changed(
            "serve/handler.py",
            '{"", "/load", "/unload", "/sleep", "/wake", "/pause",\n                       "/models/load", "/models/unload", "/v1/load", "/v1/unload"}',
            '{"", "/wake", "/pause", "/v1/load", "/v1/unload"}',
        )
        self.assertEqual(analyze(files, BASALT), [])
        self.assertEqual(analyze(files, ADA), [])

    def test_changed_options_status_is_flagged(self) -> None:
        files = changed("serve/handler.py", "self.send_response(204)", "self.send_response(200)")
        assert_finding(self, files, BASALT, "routes", "OPTIONS")

    def test_reversed_load_unload_dispatch_is_flagged(self) -> None:
        files = changed("serve/handler.py", 'if path == "/v1/unload":', 'if path == "/v1/load":')
        for engine in (BASALT, ADA):
            findings = analyze(files, engine)
            self.assertTrue(
                any(f.level == "drift" and f.area == "routes" and "POST /v1/" in f.message for f in findings),
                findings,
            )

    def test_unknown_path_guard_is_unverified(self) -> None:
        files = changed("serve/handler.py", 'if path == "/v1/unload":', 'if path.startswith("/v1/unload"):')
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "unverified" and f.area == "routes" and "path guard" in f.message for f in findings))
        self.assertFalse(any(f.level == "drift" for f in findings))

    def test_options_rejection_403_is_flagged(self) -> None:
        files = changed("serve/handler.py", 'if not _serves(path, surface):\n                return self._json(404,',
                        'if not _serves(path, surface):\n                return self._json(403,')
        assert_finding(self, files, BASALT, "routes", "404")

    def test_unknown_options_guard_is_unverified(self) -> None:
        files = changed("serve/handler.py", "if not _serves(path, surface):", "if not _serves(path, surface) and True:")
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "unverified" and f.area == "routes" and "OPTIONS" in f.message for f in findings))
        self.assertFalse(any(f.level == "drift" for f in findings))

    def test_changed_pause_response_field_is_flagged(self) -> None:
        files = changed("serve/handler.py", '{"status": "paused", "unload": result}', '{"status": "paused", "unloaded": result}')
        assert_finding(self, files, BASALT, "routes", "unload")

    def test_pause_already_idle_is_flagged(self) -> None:
        files = changed("serve/router.py", 'else "not loaded"', 'else "already idle"')
        for engine in (BASALT, ADA):
            assert_finding(self, files, engine, "routes", "Router.pause")

    def test_unknown_pause_return_is_unverified(self) -> None:
        files = changed("serve/router.py", 'return "unloaded" if "unloaded" in results else "not loaded"', "return result")
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "unverified" and f.area == "routes" and "Router.pause" in f.message for f in findings))
        self.assertFalse(any(f.level == "drift" for f in findings))

    def test_split_listener_must_keep_api_and_web_surfaces(self) -> None:
        files = changed("serve/handler_server.py", 'make_handler(router, surface="api", web_port=web_port)',
                        'make_handler(router, web_port=web_port)')
        for engine in (BASALT, ADA):
            assert_finding(self, files, engine, "listener", "split web_port")
        files = changed("serve/handler_server.py", 'make_handler(router, surface="web")', 'make_handler(router)')
        assert_finding(self, files, ADA, "listener", "split web_port")

    def test_ada_no_ui_branch_must_stay_api_only(self) -> None:
        files = changed("serve/handler_server.py", "make_handler(router, surface=\"api\"), sock",
                        "make_handler(router), sock")
        assert_finding(self, files, ADA, "listener", "no_ui")
        self.assertEqual(analyze(files, BASALT), [])

    def test_unknown_listener_structure_is_unverified(self) -> None:
        files = changed("serve/handler_server.py", "elif not split:", "elif not ready:")
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "unverified" and f.area == "listener" for f in findings))
        self.assertFalse(any(f.level == "drift" for f in findings))

    def test_changed_model_status_field_is_flagged(self) -> None:
        files = changed("serve/service_core.py", '"status": {"value": value}', '"status": {"state": value}')
        assert_finding(self, files, BASALT, "models", "status.value")

    def test_changed_model_status_value_and_owner_are_flagged(self) -> None:
        files = changed("serve/service_core.py", '"loaded" if self.loaded()', '"ready" if self.loaded()')
        assert_finding(self, files, ADA, "models", "loaded")
        files = changed("serve/service_core.py", '"owned_by": "basalt"', '"owned_by": "other"')
        assert_finding(self, files, ADA, "models", "owned_by")

    def test_changed_telemetry_fields_are_flagged(self) -> None:
        files = changed("serve/util/telemetry.py", '"util", "mem_used"', '"util", "vram_used"')
        assert_finding(self, files, ADA, "telemetry", "mem_used")
        files = changed("serve/service_status.py", '"tok_s": 0.0', '"decode_tok_s": 0.0')
        assert_finding(self, files, BASALT, "telemetry", "tok_s")
        files = changed("serve/service_finish.py", '"decode_tok_s": None', '"decode_speed": None')
        assert_finding(self, files, BASALT, "telemetry", "decode_tok_s")

    def test_changed_config_switch_and_normalization_are_flagged(self) -> None:
        files = dict(SNIPPETS)
        files["data/flags.toml"] = files["data/flags.toml"].replace('lazy.flag = { action = "switch" }\n', "")
        assert_finding(self, files, BASALT, "config", "lazy")
        files = changed("data/flags.toml", "default = 8080", "default = 8090")
        assert_finding(self, files, BASALT, "config", "port")
        files = changed("serve/config.py", '.replace("_", "-")', '.replace("_", "_")')
        assert_finding(self, files, ADA, "config", "config_name")

    def test_missing_source_definition_is_unverified(self) -> None:
        files = dict(SNIPPETS)
        del files["serve/handler.py"]
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "unverified" and f.area == "routes" for f in findings))


class NetworkAndReportingTests(unittest.TestCase):
    class Response:
        def __init__(self, body: bytes):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, size=-1):
            chunk, self.body = self.body[:size], self.body[size:]
            return chunk

    def test_raw_fetch_carries_no_authorization_and_api_token_stays_on_api(self) -> None:
        calls: list[tuple[str, dict[str, str] | None]] = []

        def fake_open(url, headers=None):
            calls.append((url, headers))
            if "api.github.com" in url:
                return self.Response(json.dumps({"tag_name": "v1"}).encode())
            return self.Response(b"source text")

        with mock.patch.object(compat, "_open_url", side_effect=fake_open):
            client = compat.GitHubClient("secret-token")
            client._api_json("/repos/o/r/releases/latest")
            self.assertEqual(client.fetch_file("o/r", "a" * 40, "serve/handler.py"), "source text")
        self.assertEqual(calls[0][1]["Authorization"], "Bearer secret-token")
        self.assertTrue(calls[1][0].startswith("https://raw.githubusercontent.com/o/r/" + "a" * 40 + "/"))
        self.assertIsNone(calls[1][1])

    def test_redirects_are_refused_and_reads_are_bounded(self) -> None:
        handler = compat._NoRedirect()
        request = compat.urllib.request.Request("https://api.github.com/repos/a/b/releases/latest")
        with self.assertRaises(compat.AccessError):
            handler.redirect_request(request, None, 302, "Found", {}, "https://example.invalid/")
        with self.assertRaises(compat.AccessError):
            compat._read_bounded(io.BytesIO(b"x" * 20), 10, "test response")

    def test_pass_summary_records_version_and_exact_commit(self) -> None:
        results = [compat.check_engine(spec, FakeClient()) for spec in compat.ENGINES]
        self.assertEqual([r.status for r in results], ["pass", "pass"])
        summary = compat.render_summary(results)
        self.assertIn("v0.12.0", summary)
        self.assertIn("v0.12.0-ada.3", summary)
        self.assertIn("a" * 40, summary)
        self.assertIn("b" * 40, summary)
        self.assertIn("Static tagged-source inspection only", summary)

    def test_newer_stable_release_passes_with_unverified_note(self) -> None:
        result = compat.check_engine(BASALT, FakeClient(tags={"jesdga95/basalt": "v0.13.0"}))
        self.assertEqual(result.status, "pass")
        self.assertIn("v0.12.0", result.review_note)
        self.assertIn("runtime", result.review_note)

    def test_main_isolates_access_error_and_reports_both_engines(self) -> None:
        client = FakeClient(errors={"KurrynDev13/Basalt-Ada": compat.AccessError("HTTP 503 unavailable")})
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "summary.md"
            output = io.StringIO()
            with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(output):
                code = compat.main(["--summary", str(summary_path)])
            summary = summary_path.read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("Basalt (jesdga95/basalt): PASS", output.getvalue())
        self.assertIn("Basalt-Ada (KurrynDev13/Basalt-Ada): UPSTREAM ACCESS ERROR", output.getvalue())
        self.assertIn("UPSTREAM ACCESS ERROR", summary)

    def test_main_distinguishes_unverified_and_drift_exit_codes(self) -> None:
        missing = dict(SNIPPETS)
        del missing["serve/service_core.py"]
        client = FakeClient(files={"jesdga95/basalt": missing})
        with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(compat.main([]), 3)
        drift = changed("serve/handler.py", '("/v1/models", "/models")', '("/v1/model-list", "/models")')
        client = FakeClient(files={"KurrynDev13/Basalt-Ada": drift})
        with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(compat.main([]), 1)


if __name__ == "__main__":
    unittest.main()
