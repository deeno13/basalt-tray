"""Offline unit tests for tools/check_upstream_compat.py using fixture tagged-source subsets.

These tests never touch the network and never execute or import fixture code.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
SCRIPT = TOOLS / "check_upstream_compat.py"
FIXTURE = TOOLS / "fixtures" / "upstream_compat"

SPEC = importlib.util.spec_from_file_location("check_upstream_compat", SCRIPT)
assert SPEC and SPEC.loader
compat = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = compat
SPEC.loader.exec_module(compat)

BASALT = next(e for e in compat.ENGINES if e.key == "basalt")
ADA = next(e for e in compat.ENGINES if e.key == "ada")


def fixture_files() -> dict[str, str]:
    return {
        relpath: (FIXTURE / relpath).read_text(encoding="utf-8")
        for relpath in compat.SOURCE_FILES
    }


def analyze(files: dict[str, str], engine: compat.EngineSpec) -> list[compat.Finding]:
    return compat.analyze_bundle(engine, compat.SourceBundle(files))


def mutate(files: dict[str, str], relpath: str, old: str, new: str) -> dict[str, str]:
    updated = dict(files)
    if old not in updated[relpath]:
        raise AssertionError(f"fixture mutation target not found in {relpath}: {old!r}")
    updated[relpath] = updated[relpath].replace(old, new, 1)
    return updated


def make_tar(files: dict[str, str], prefix: str = "repo-0.12.0") -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for relpath, text in files.items():
            payload = text.encode("utf-8")
            info = tarfile.TarInfo(f"{prefix}/{relpath}")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


class FakeGitHubClient:
    def __init__(self, *, tags: dict[str, str] | None = None, archives: dict[str, object] | None = None,
                 metadata_errors: dict[str, Exception] | None = None) -> None:
        self.tags = tags or {}
        self.archives = archives or {}
        self.metadata_errors = metadata_errors or {}

    def release_info(self, repo: str) -> dict[str, str]:
        if repo in self.metadata_errors:
            raise self.metadata_errors[repo]
        default = next(e.reviewed_tag for e in compat.ENGINES if e.repo == repo)
        return {"tag": self.tags.get(repo, default), "published_at": "2026-01-01T00:00:00Z"}

    def resolve_commit(self, repo: str, tag: str) -> str:
        return ("a" if repo.endswith("/basalt") else "b") * 40

    def download_tarball(self, repo: str, commit: str) -> bytes:
        archive = self.archives.get(repo, fixture_files())
        if isinstance(archive, Exception):
            raise archive
        if isinstance(archive, bytes):
            return archive
        return make_tar(archive)


class FixtureBaselineTests(unittest.TestCase):
    def test_fixture_passes_for_both_engines(self) -> None:
        files = fixture_files()
        self.assertEqual(analyze(files, BASALT), [])
        self.assertEqual(analyze(files, ADA), [])

    def test_base_engine_does_not_require_ada_no_ui(self) -> None:
        files = fixture_files()
        files["data/flags.toml"] = files["data/flags.toml"].replace(
            'no-ui.flag = { action = "switch", by_hand = true }\n', ""
        )
        self.assertEqual(analyze(files, BASALT), [])
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "config" and "no-ui" in f.message for f in findings))


class RouteFixtureDriftTests(unittest.TestCase):
    def test_changed_models_route_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/handler.py",
            'if path in ("/v1/models", "/models"):',
            'if path in ("/v1/model-list", "/models"):',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "routes" and "GET /v1/models" in f.message for f in findings))

    def test_changed_pause_response_field_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/handler.py",
            'self._json(200, {"status": "paused", "unload": result})',
            'self._json(200, {"status": "paused", "unloaded": result})',
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "routes" and "unload" in f.message for f in findings))

    def test_changed_pause_router_result_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/router.py",
            'return "unloaded" if "unloaded" in results else "not loaded"',
            'return "unloaded" if "unloaded" in results else "idle"',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "routes" and "not loaded" in f.message for f in findings))

    def test_changed_options_status_is_flagged(self) -> None:
        files = mutate(fixture_files(), "serve/handler.py", "self.send_response(204)", "self.send_response(200)")
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "routes" and "204" in f.message for f in findings))

    def test_removed_v1_load_from_web_paths_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/handler.py",
            '"/models/load", "/models/unload", "/v1/load", "/v1/unload",',
            '"/models/load", "/models/unload", "/v1/unload",',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "routes" and "/v1/load" in f.message for f in findings))


class FieldFixtureDriftTests(unittest.TestCase):
    def test_changed_model_status_field_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/service_core.py",
            '"status": {"value": value},',
            '"status": {"state": value},',
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "models" and "status.value" in f.message for f in findings))

    def test_changed_model_status_value_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/service_core.py",
            'value = "loading" if self.loading else "loaded" if self.loaded() else "unloaded"',
            'value = "loading" if self.loading else "ready" if self.loaded() else "unloaded"',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "models" and "loaded" in f.message for f in findings))

    def test_changed_placeholder_owner_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/startup.py",
            '"owned_by": "basalt",',
            '"owned_by": "someone-else",',
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "models" and "owned_by" in f.message for f in findings))

    def test_changed_telemetry_live_field_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/service_status.py",
            '"tok_s": 0.0,',
            '"decode_tok_s": 0.0,',
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "telemetry" and "tok_s" in f.message for f in findings))

    def test_changed_telemetry_gpu_field_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/util/telemetry.py",
            '"util", "mem_used", "mem_total"',
            '"util", "vram_used", "mem_total"',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "telemetry" and "mem_used" in f.message for f in findings))

    def test_changed_metrics_requests_field_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/service_finish.py",
            '"decode_tok_s": None,',
            '"decode_speed": None,',
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "telemetry" and "decode_tok_s" in f.message for f in findings))


class ConfigFixtureDriftTests(unittest.TestCase):
    def test_removed_lazy_switch_is_flagged(self) -> None:
        files = fixture_files()
        files["data/flags.toml"] = files["data/flags.toml"].replace(
            'lazy.flag = { action = "switch" }\n', ""
        )
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "config" and "lazy" in f.message for f in findings))

    def test_changed_lazy_action_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "data/flags.toml",
            'lazy.flag = { action = "switch" }',
            'lazy.flag = { action = "value" }',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "config" and "lazy" in f.message for f in findings))

    def test_changed_port_default_is_flagged(self) -> None:
        files = mutate(fixture_files(), "data/flags.toml", "default = 8080", "default = 8090")
        findings = analyze(files, BASALT)
        self.assertTrue(any(f.level == "drift" and f.area == "config" and "port" in f.message for f in findings))

    def test_changed_config_name_normalization_is_flagged(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/config.py",
            'return str(key).strip().lower().replace("_", "-").removeprefix("--")',
            'return str(key).strip().lower().replace("_", "_").removeprefix("--")',
        )
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "config" and "config_name" in f.message for f in findings))

    def test_changed_no_ui_listener_branch_is_flagged(self) -> None:
        files = mutate(fixture_files(), "serve/handler_server.py", "    if no_ui:", "    if False:")
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "ada-no-ui" for f in findings))
        self.assertEqual(analyze(files, BASALT), [])

    def test_removed_no_ui_forwarding_is_flagged(self) -> None:
        files = mutate(fixture_files(), "serve/handler.py", "        no_ui=no_ui,\n", "")
        findings = analyze(files, ADA)
        self.assertTrue(any(f.level == "drift" and f.area == "ada-no-ui" for f in findings))


class ArchiveAndOrchestrationTests(unittest.TestCase):
    def test_archive_extracts_only_selected_files_from_single_root(self) -> None:
        files = fixture_files()
        files["docs/unrelated.md"] = "ignored"
        data = make_tar(files, prefix="basalt-0.12.0")
        loaded, top = compat.load_archive_bundle(data)
        self.assertEqual(top, "basalt-0.12.0")
        self.assertEqual(set(loaded), set(compat.SOURCE_FILES))

    def test_archive_missing_required_file_is_unverified(self) -> None:
        files = fixture_files()
        del files["serve/router_status.py"]
        with self.assertRaises(compat.UnverifiedError) as ctx:
            compat.load_archive_bundle(make_tar(files))
        self.assertIn("serve/router_status.py", str(ctx.exception))

    def test_oversized_selected_file_is_rejected(self) -> None:
        files = fixture_files()
        with mock.patch.object(compat, "MAX_SOURCE_FILE_BYTES", 64):
            with self.assertRaises(compat.UnverifiedError):
                compat.load_archive_bundle(make_tar(files))

    def test_corrupt_archive_is_access_error(self) -> None:
        with self.assertRaises(compat.AccessError):
            compat.load_archive_bundle(b"not a gzip tarball")

    def test_bounded_reader_rejects_oversized_response(self) -> None:
        with self.assertRaises(compat.AccessError):
            compat._read_bounded(io.BytesIO(b"x" * 20), 10, "test response")

    def test_check_engine_records_release_commit_and_summary(self) -> None:
        client = FakeGitHubClient()
        results = [compat.check_engine(spec, client) for spec in compat.ENGINES]
        self.assertEqual([r.status for r in results], ["pass", "pass"])
        self.assertTrue(all(len(r.commit) == 40 for r in results))
        self.assertTrue(all(r.archive_sha256 for r in results))
        summary = compat.render_summary(results)
        self.assertIn("v0.12.0", summary)
        self.assertIn("v0.12.0-ada.3", summary)
        self.assertIn("a" * 12, summary)
        self.assertIn("b" * 12, summary)
        self.assertIn("Static tagged-source inspection only", summary)

    def test_newer_stable_release_passes_static_checks_with_review_note(self) -> None:
        client = FakeGitHubClient(tags={"jesdga95/basalt": "v0.13.0"})
        result = compat.check_engine(BASALT, client)
        self.assertEqual(result.status, "pass")
        self.assertIn("differs from the previously reviewed baseline", result.review_note)
        self.assertIn("v0.12.0", result.review_note)
        self.assertIn("runtime", result.review_note)

    def test_main_isolates_access_error_and_reports_both_engines(self) -> None:
        client = FakeGitHubClient(metadata_errors={"KurrynDev13/Basalt-Ada": compat.AccessError("HTTP 503 unavailable")})
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "summary.md"
            output = io.StringIO()
            with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(output):
                code = compat.main(["--summary", str(summary_path)])
            summary = summary_path.read_text(encoding="utf-8")
        self.assertEqual(code, 2)
        self.assertIn("Basalt (jesdga95/basalt): PASS", output.getvalue())
        self.assertIn("Basalt-Ada (KurrynDev13/Basalt-Ada): UPSTREAM ACCESS ERROR", output.getvalue())
        self.assertIn("HTTP 503 unavailable", output.getvalue())
        self.assertIn("UPSTREAM ACCESS ERROR", summary)
        self.assertIn("Basalt-Ada", summary)

    def test_main_reports_unverified_when_source_layout_misses_file(self) -> None:
        files = fixture_files()
        del files["serve/router_status.py"]
        client = FakeGitHubClient(archives={"KurrynDev13/Basalt-Ada": files})
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "summary.md"
            with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(io.StringIO()):
                code = compat.main(["--summary", str(summary_path)])
            summary = summary_path.read_text(encoding="utf-8")
        self.assertEqual(code, 3)
        self.assertIn("UNVERIFIED", summary)
        self.assertIn("serve/router_status.py", summary)

    def test_main_reports_drift_and_exit_one(self) -> None:
        files = mutate(
            fixture_files(),
            "serve/handler.py",
            'if path in ("/v1/models", "/models"):',
            'if path in ("/v1/model-list", "/models"):',
        )
        client = FakeGitHubClient(archives={"jesdga95/basalt": files})
        with mock.patch.object(compat, "GitHubClient", return_value=client), contextlib.redirect_stdout(io.StringIO()):
            code = compat.main([])
        self.assertEqual(code, 1)

    def test_redirect_handler_rejects_disallowed_host(self) -> None:
        handler = compat._SafeRedirectHandler(frozenset({"api.github.com"}))
        request = compat.urllib.request.Request("https://api.github.com/repos/a/b/releases/latest")
        with self.assertRaises(compat.AccessError):
            handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/path")


if __name__ == "__main__":
    unittest.main()
