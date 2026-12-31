# Upstream compatibility check

`tools/check_upstream_compat.py` is a standalone, read-only static check for new stable releases of
[jesdga95/basalt](https://github.com/jesdga95/basalt) and
[KurrynDev13/Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada). It compares the latest stable
GitHub release with the previously reviewed baselines (`v0.12.0` for Basalt and `v0.12.0-ada.3` for
Basalt-Ada) and records the exact commit inspected.

## What it checks

The checker reads release metadata from the public GitHub API, resolves the release tag to its
commit, downloads the bounded source archive from GitHub, and parses only selected tagged files
with Python's standard-library `ast` and `tomllib`. It never executes, imports or installs upstream
code, never loads a model, and never contacts a live server.

- **Routes:** `GET /v1/models` (including top-level `data`), `GET /metrics` JSON, the Web UI root,
  `POST /v1/load` and `POST /v1/unload` (`model` request field), `POST /pause` (`unload` request and
  response fields plus `unloaded` / `not loaded` results), `POST /wake`, and `OPTIONS` `204`/`404`
  probing used to identify API-only listeners.
- **Model rows:** `id`, `owned_by == "basalt"`, and `status.value` values (`loading`, `loaded`,
  `unloaded`, plus startup `starting` / `failed`) that the tray reads.
- **Telemetry:** `/metrics` top-level `live`, `hardware`, `requests` and `totals`, including live
  rates, KV tokens, queued requests, GPU/CPU/RAM fields, request history fields and accumulated
  totals.
- **Configuration:** `data/flags.toml` and `serve/config.py` wiring for `server.port`, `--config`,
  `--lazy`, split `web-port`/`web-host`, underscore/hyphen key normalization, and Ada's
  `--no-ui` / `server.no-ui` / `server.no_ui` switch and API-only listener branch.

Access errors (GitHub API/network/archive failures) are reported separately from contract drift.
Source layouts that cannot be inspected (for example, a required upstream file moved or changed
shape) are reported as unverified rather than silently passed. Static checks do not establish
runtime or GPU behavior.

## Workflow

`.github/workflows/upstream-compat.yml` runs the fixture tests and then the checker with
`permissions: contents: read`. It has a manual `workflow_dispatch` trigger and a daily schedule
(04:23 UTC). Both triggers are dormant until the workflow is merged to the default branch. It makes
no writes, opens no pull requests or issues, and deploys nothing. Forked pull requests are not
checked by this workflow.

## Run locally

```bash
python3 -m unittest -v tools/tests/test_check_upstream_compat.py
python3 tools/check_upstream_compat.py --summary upstream-compat-summary.md
```

The tests are offline and use the fixture tree under `tools/fixtures/upstream_compat/`. Negative
fixture tests cover changed routes, response fields and server config switches.

The checker uses public unauthenticated GitHub reads by default. When `GITHUB_TOKEN` is set (as in
the workflow, with `contents: read`), it is sent only to `api.github.com`; source archives are
downloaded from codeload without credentials. Remote data is bounded and never interpolated into
shell commands. To read exit codes:

| Code | Meaning |
| :--- | :--- |
| `0` | Static contract checks passed for every checked engine |
| `1` | Contract drift found |
| `2` | Upstream access error (metadata, tag or archive unavailable) |
| `3` | Unverified source layout or analyzer coverage |

A latest stable release newer than the reviewed baseline still runs the static checks and is
clearly marked as differing from the baseline; live runtime behavior remains unverified. After
reviewing a new release, update the `reviewed_tag` values in `ENGINES` in
`tools/check_upstream_compat.py`.
