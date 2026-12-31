# Upstream compatibility check

`tools/check_upstream_compat.py` is a standalone, read-only static check for new stable releases
of [jesdga95/basalt](https://github.com/jesdga95/basalt) and
[KurrynDev13/Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada). It compares the latest stable
GitHub release with the previously reviewed baselines (`v0.12.0` and `v0.12.0-ada.3`) and records
the exact commit inspected.

## What it checks

The checker resolves the release tag to its commit, fetches nine fixed raw source files pinned to
that commit, and inspects them with `ast` and `tomllib` only. It never imports or runs upstream
code, loads a model, or contacts a live server.

- **Routes:** `GET /v1/models`, `GET /metrics`, Web UI `/`, `POST /v1/load` / `/v1/unload`
  (`model` field, path-specific load/unload call reachability), `POST /pause` (`unload` field plus
  `unloaded` / `not loaded` success values), `POST /wake`, and `OPTIONS` `404` rejection / `204`
  served API-only detection.
- **Listener layout:** split `web-port` listeners keep distinct `surface="api"` / `surface="web"`
  handlers, single-port stays shared, and Ada `--no-ui` keeps its API-only handler.
- **Model rows:** `id`, `owned_by == "basalt"`, and `status.value` (`loading`, `loaded`,
  `unloaded`).
- **Telemetry:** `live`, `hardware`, `requests` and `totals` fields plus GPU/RAM readings, KV
  tokens, request history and total counters the tray reads.
- **Config:** `server.port`, `--config`, `--lazy`, split `web-port`/`web-host`, key normalization,
  and Ada's `no-ui` / `server.no_ui` switch and API-only route visibility.

Access errors (GitHub metadata/raw fetch failures) are kept separate from contract drift.
Unsupported path guards, unknown guard shapes and non-literal status/return structures are reported
as unverified rather than passed. Static checks do not verify runtime or GPU behavior. A newer
stable release still runs the checks and is noted as differing from the reviewed baseline.

## Workflow

`.github/workflows/upstream-compat.yml` runs the offline tests and checker with
`permissions: contents: read`, on manual `workflow_dispatch` and a daily schedule (04:23 UTC).
Both triggers stay dormant until the workflow is merged to the default branch. It performs no
writes and opens no pull requests or issues. Public GitHub reads work unauthenticated; if
`GITHUB_TOKEN` is set, it is sent only to `api.github.com`, never to raw file downloads. Redirects
are refused and response sizes are bounded.

## Run locally

```bash
python3 -m unittest -v tools/tests/test_check_upstream_compat.py
python3 tools/check_upstream_compat.py --summary upstream-compat-summary.md
```

Tests use compact source snippets in `tools/tests/test_check_upstream_compat.py`, including
negative cases for changed routes, field/config switches, reversed load/unload dispatch, OPTIONS
403, shared split/Ada no-ui handlers, idle pause values and unknown structures. Exit codes: `0`
pass, `1` contract drift, `2` upstream access error, `3` unverified layout. After reviewing a new
release, update the `reviewed_tag` values in `ENGINES` in `tools/check_upstream_compat.py`.
