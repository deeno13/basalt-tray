#!/usr/bin/env python3
"""Read-only compatibility check for stable Basalt and Basalt-Ada releases.

Resolves the latest stable GitHub release tag to an exact commit, fetches seven
fixed raw source files pinned to that commit, and checks them with ast/tomllib.
Upstream code is never imported, executed or installed and no server is contacted.
Exit codes: 0 pass, 1 contract drift, 2 upstream access error, 3 unverified layout.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

USER_AGENT = "basalt-tray-upstream-compat/2"
API_ROOT = "https://api.github.com"
RAW_ROOT = "https://raw.githubusercontent.com"
MAX_JSON_BYTES = 1024 * 1024
MAX_SOURCE_BYTES = 512 * 1024
TIMEOUT_S = 30

SOURCE_FILES = (
    "data/flags.toml", "serve/handler.py", "serve/handler_server.py", "serve/config.py",
    "serve/router.py", "serve/service_core.py", "serve/service_status.py",
    "serve/service_finish.py", "serve/util/telemetry.py",
)


@dataclass(frozen=True)
class EngineSpec:
    key: str
    label: str
    repo: str
    reviewed_tag: str
    requires_no_ui: bool = False


ENGINES = (
    EngineSpec("basalt", "Basalt", "jesdga95/basalt", "v0.12.0"),
    EngineSpec("ada", "Basalt-Ada", "KurrynDev13/Basalt-Ada", "v0.12.0-ada.3", requires_no_ui=True),
)


class AccessError(RuntimeError):
    """Release metadata, tag or raw source could not be read from GitHub."""


class UnverifiedError(RuntimeError):
    """Source was readable but expected files or definitions were not found."""


@dataclass
class Finding:
    level: str  # drift | unverified
    area: str
    message: str


@dataclass
class EngineResult:
    engine: EngineSpec
    status: str = "pass"
    release_tag: str = ""
    release_published: str = ""
    commit: str = ""
    review_note: str = ""
    access_error: str = ""
    findings: list[Finding] = field(default_factory=list)


class Report:
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def check(self, area: str, ok: bool, message: str) -> bool:
        if not ok:
            self.findings.append(Finding("drift", area, message))
        return ok

    def unverified(self, area: str, message: str) -> None:
        self.findings.append(Finding("unverified", area, message))


class Bundle:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self._ast: dict[str, ast.Module] = {}

    def ast(self, path: str) -> ast.Module:
        if path not in self._ast:
            text = self.files.get(path)
            if text is None:
                raise UnverifiedError(f"required upstream source file missing: {path}")
            try:
                self._ast[path] = ast.parse(text, filename=path)
            except SyntaxError as exc:
                raise UnverifiedError(f"{path}: could not parse Python source (line {exc.lineno})") from None
        return self._ast[path]

    def toml(self, path: str) -> dict[str, Any]:
        text = self.files.get(path)
        if text is None:
            raise UnverifiedError(f"required upstream source file missing: {path}")
        try:
            parsed = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise UnverifiedError(f"{path}: could not parse TOML ({exc})") from None
        if not isinstance(parsed, dict):
            raise UnverifiedError(f"{path}: TOML root is not a table")
        return parsed


# --- small AST helpers -----------------------------------------------------

def find_function(tree: ast.Module, name: str, class_name: str | None = None) -> ast.FunctionDef:
    if class_name is not None:
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name == class_name:
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == name:
                        return child
    else:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
    raise UnverifiedError(f"definition not found in upstream source: {class_name + '.' if class_name else ''}{name}")


def top_assignment(tree: ast.Module, name: str) -> ast.expr:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name and node.value:
            return node.value
    raise UnverifiedError(f"top-level assignment not found: {name}")


def const_str(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def strings(node: ast.AST) -> set[str]:
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def dict_entries(node: ast.Dict) -> dict[str, ast.expr]:
    return {name: value for key, value in zip(node.keys, node.values) if (name := const_str(key)) is not None}


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def has_call(node: ast.AST, names: str | set[str]) -> bool:
    wanted = {names} if isinstance(names, str) else names
    return any(isinstance(n, ast.Call) and call_name(n) in wanted for n in ast.walk(node))


def json_payloads(node: ast.AST, status: int | None = None) -> list[ast.expr]:
    return [
        n.args[1] for n in ast.walk(node)
        if isinstance(n, ast.Call) and len(n.args) >= 2 and call_name(n) == "_json"
        and (status is None or (isinstance(n.args[0], ast.Constant) and n.args[0].value == status))
    ]


def payload_keys(payloads: Iterable[ast.expr]) -> set[str]:
    return {
        key for payload in payloads for n in ast.walk(payload)
        if isinstance(n, ast.Dict) for key in dict_entries(n)
    }


def path_routes(test: ast.AST) -> set[str]:
    routes: set[str] = set()
    stack = [test]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.BoolOp):
            stack.extend(node.values)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            stack.append(node.operand)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1:
            left, op, right = node.left, node.ops[0], node.comparators[0]
            if isinstance(left, ast.Name) and left.id == "path" and isinstance(op, (ast.Eq, ast.In)):
                if isinstance(right, (ast.Tuple, ast.List, ast.Set)):
                    routes.update(s for e in right.elts if (s := const_str(e)) is not None)
                elif (s := const_str(right)) is not None:
                    routes.add(s)
    return routes


def route_branch(func: ast.AST, route: str) -> ast.If | None:
    return next((n for n in ast.walk(func) if isinstance(n, ast.If) and route in path_routes(n.test)), None)


def mentions_name(node: ast.AST, name: str) -> bool:
    return any(
        (isinstance(n, ast.Name) and n.id == name) or (isinstance(n, ast.Attribute) and n.attr == name)
        for n in ast.walk(node)
    )


def mentions_const(node: ast.AST, value: Any) -> bool:
    return any(
        isinstance(n, ast.Constant) and type(n.value) is type(value) and n.value == value for n in ast.walk(node)
    )


def simple_strings(func: ast.AST, expr: ast.AST) -> set[str]:
    """String literals in expr plus simple local assignments referenced by name."""
    found = strings(expr)
    names = {n.id for n in ast.walk(expr) if isinstance(n, ast.Name)}
    for node in ast.walk(func):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
            found |= strings(node.value)
    return found


def _literal_collection(node: ast.AST) -> set[str] | None:
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        values = {s for e in node.elts if (s := const_str(e)) is not None}
        return values if len(values) == len(node.elts) else None
    value = const_str(node)
    return {value} if value is not None else None


def _eval_path_expr(node: ast.AST, route: str) -> tuple[bool | None, bool, bool]:
    """Return (value, mentions_path, malformed) for simple `path` literal guards."""
    if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
        parts = [_eval_path_expr(v, route) for v in node.values]
        has_path = any(p[1] for p in parts)
        malformed = any(p[2] for p in parts)
        vals = [p[0] for p in parts]
        if isinstance(node.op, ast.And):
            value = False if any(v is False for v in vals) else True if all(v is True for v in vals) else None
        else:
            value = True if any(v is True for v in vals) else False if all(v is False for v in vals) else None
        return value, has_path, malformed
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        value, has_path, malformed = _eval_path_expr(node.operand, route)
        return (None if value is None else not value), has_path, malformed
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, op, right = node.left, node.ops[0], node.comparators[0]
        if isinstance(left, ast.Name) and left.id == "path":
            if isinstance(op, (ast.Eq, ast.NotEq)) and const_str(right) is not None:
                equal = const_str(right) == route
                return (equal if isinstance(op, ast.Eq) else not equal), True, False
            if isinstance(op, (ast.In, ast.NotIn)):
                literals = _literal_collection(right)
                if literals is not None:
                    present = route in literals
                    return (present if isinstance(op, ast.In) else not present), True, False
            return None, True, True
        if isinstance(right, ast.Name) and right.id == "path" and isinstance(op, (ast.Eq, ast.NotEq)) and const_str(left):
            equal = const_str(left) == route
            return (equal if isinstance(op, ast.Eq) else not equal), True, False
    if any(isinstance(n, ast.Name) and n.id == "path" for n in ast.walk(node)):
        return None, True, True
    return None, False, False


def reachable_calls(statements: list[ast.stmt], route: str) -> tuple[set[str], set[int]]:
    """Call names reachable for a literal route through simple path-literal If guards."""
    names: set[str] = set()
    unknown_lines: set[int] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.If):
            value, has_path, malformed = _eval_path_expr(node.test, route)
            if malformed:
                unknown_lines.add(getattr(node, "lineno", 0))
            if has_path and value is False:
                for stmt in node.orelse:
                    visit(stmt)
            elif has_path and value is True:
                for stmt in node.body:
                    visit(stmt)
            else:
                for stmt in [*node.body, *node.orelse]:
                    visit(stmt)
            return
        if isinstance(node, ast.Call):
            name = call_name(node)
            if name:
                names.add(name)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for statement in statements:
        visit(statement)
    return names, unknown_lines


def _literal_return_strings(expr: ast.AST | None) -> set[str] | None:
    if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
        return {expr.value}
    if isinstance(expr, ast.IfExp):
        body, other = _literal_return_strings(expr.body), _literal_return_strings(expr.orelse)
        return None if body is None or other is None else body | other
    return None


def _status_exprs_in(block: list[ast.stmt], call: str) -> list[ast.expr]:
    return [
        n.args[0] for stmt in block for n in ast.walk(stmt)
        if isinstance(n, ast.Call) and call_name(n) == call and n.args
    ]


def _make_handler_surfaces(block: list[ast.stmt]) -> tuple[set[str | None], bool]:
    """Return surfaces passed to make_handler() in block; None means shared/default."""
    surfaces: set[str | None] = set()
    unknown = False
    for stmt in block:
        for node in ast.walk(stmt):
            if not (isinstance(node, ast.Call) and call_name(node) == "make_handler"):
                continue
            if len(node.args) > 1:
                unknown = True
            kw = next((k for k in node.keywords if k.arg == "surface"), None)
            if kw is None:
                surfaces.add(None)
            else:
                value = const_str(kw.value)
                if value is None:
                    unknown = True
                else:
                    surfaces.add(value)
    return surfaces, unknown


# --- static contract checks ------------------------------------------------

def check_routes(rep: Report, bundle: Bundle) -> None:
    a = "routes"
    tree = bundle.ast("serve/handler.py")
    web = strings(top_assignment(tree, "WEB_PATHS"))
    required = {"", "/wake", "/pause", "/v1/load", "/v1/unload"}
    rep.check(a, required <= web, f"serve/handler.py WEB_PATHS is missing tray-used web paths: {', '.join(sorted(required - web))}")
    for path in ("/v1/models", "/metrics"):
        rep.check(a, path not in web, f"{path} must not be web-only in WEB_PATHS; it must answer on API-only/split listeners")
    serves = find_function(tree, "_serves")
    surface_none = any(
        isinstance(n, ast.Compare) and mentions_name(n, "surface") and mentions_const(n, None) for n in ast.walk(serves)
    )
    rep.check(
        a, mentions_name(serves, "WEB_PATHS") and mentions_const(serves, "web") and surface_none,
        "serve/handler.py _serves must keep single-socket access and invert WEB_PATHS visibility on surface=\"api\"",
    )
    do_get, do_post, do_options = find_function(tree, "do_GET"), find_function(tree, "do_POST"), find_function(tree, "do_OPTIONS")

    def branch(func: ast.AST, method: str, route: str) -> ast.If | None:
        found = route_branch(func, route)
        if found is None:
            rep.check(a, False, f"{method} {route} dispatch is missing from serve/handler.py")
        return found

    br = branch(do_get, "GET", "/v1/models")
    if br is not None:
        rep.check(a, "data" in payload_keys(json_payloads(br, 200)) and has_call(br, "models"),
                  "GET /v1/models must return HTTP 200 JSON with top-level `data` from router.models()")
    br = branch(do_get, "GET", "/metrics")
    if br is not None:
        rep.check(a, any(has_call(p, "metrics") for p in json_payloads(br, 200)),
                  "GET /metrics must return HTTP 200 JSON from router.metrics(...)")
    br = branch(do_get, "GET", "")
    if br is not None:
        rep.check(a, has_call(br, "page") or has_call(br, "web_files"),
                  "GET / must keep serving the Basalt Web UI page via web_files.page()")

    for route, desired, opposite, label in (
        ("/v1/load", {"load", "ensure_loaded"}, {"unload"}, "load/ensure_loaded"),
        ("/v1/unload", {"unload"}, {"load", "ensure_loaded"}, "unload"),
    ):
        br = branch(do_post, "POST", route)
        if br is None:
            continue
        calls, unknown_lines = reachable_calls(br.body, route)
        if unknown_lines:
            rep.unverified(
                a,
                f"could not evaluate path guard at serve/handler.py:{sorted(unknown_lines)[0]} for POST {route}; "
                "call routing unverified",
            )
            continue
        reads_model = any(
            isinstance(n, ast.Call) and call_name(n) == "get" and n.args and const_str(n.args[0]) == "model"
            for n in ast.walk(br)
        ) or any(isinstance(n, ast.Subscript) and const_str(n.slice) == "model" for n in ast.walk(br))
        if not calls & (desired | opposite):
            rep.unverified(a, f"could not identify a router {label} call reachable from POST {route}; structure unverified")
            continue
        rep.check(
            a,
            bool(calls & desired) and not (calls & opposite) and reads_model
            and "status" in payload_keys(json_payloads(br, 200)),
            f"POST {route} must reach router {label} (not {', '.join(sorted(opposite))}), read JSON `model` "
            f"and return HTTP 200 JSON `status`; reachable calls: {', '.join(sorted(calls))}",
        )

    br = branch(do_post, "POST", "/pause")
    if br is not None:
        reads_unload = any(
            isinstance(n, ast.Call) and call_name(n) == "get" and n.args and const_str(n.args[0]) == "unload"
            for n in ast.walk(br)
        ) or any(isinstance(n, ast.Subscript) and const_str(n.slice) == "unload" for n in ast.walk(br))
        rep.check(
            a, reads_unload and has_call(br, "pause") and "unload" in payload_keys(json_payloads(br, 200)),
            "POST /pause must read JSON `unload`, call router.pause and return HTTP 200 JSON with an `unload` result",
        )

    pause_fn = find_function(bundle.ast("serve/router.py"), "pause", "Router")
    pause_values: set[str] = set()
    pause_unknown = False
    pause_returns = False
    for node in ast.walk(pause_fn):
        if isinstance(node, ast.Return):
            pause_returns = True
            literals = _literal_return_strings(node.value)
            if literals is None:
                pause_unknown = True
            else:
                pause_values |= literals
    if pause_unknown or not pause_returns:
        rep.unverified(a, "could not inspect Router.pause return literals; successful pause values unverified")
    else:
        allowed_pause = {"paused", "busy", "unloaded", "not loaded"}
        rep.check(
            a,
            {"unloaded", "not loaded"} <= pause_values and pause_values <= allowed_pause,
            "Router.pause must return only paused/busy/unloaded/not loaded, including `not loaded` when idle "
            f"(found {', '.join(sorted(pause_values))})",
        )

    br = branch(do_post, "POST", "/wake")
    if br is not None:
        has_status = any(isinstance(n, ast.Dict) and "status" in dict_entries(n) for n in ast.walk(br))
        rep.check(a, (has_call(br, "sleep_control") or has_call(br, "sleep_model")) and has_status,
                  "POST /wake must wake models and return JSON with a `status` field")

    guard = next(
        (
            n for n in ast.walk(do_options)
            if isinstance(n, ast.If)
            and any(isinstance(c, ast.Call) and call_name(c) == "_serves" for c in ast.walk(n.test))
        ),
        None,
    )
    if guard is None:
        rep.check(a, False, "OPTIONS must reject unserved paths via a _serves() guard returning 404")
    else:
        test = guard.test
        negated = (
            isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
            and isinstance(test.operand, ast.Call) and call_name(test.operand) == "_serves"
        )
        positive = isinstance(test, ast.Call) and call_name(test) == "_serves"
        if not negated and not positive:
            rep.unverified(a, "OPTIONS _serves() guard shape is not a simple call/negation; 404/204 behavior unverified")
        else:
            not_served = guard.body if negated else guard.orelse
            status_exprs = _status_exprs_in(not_served, "_json")
            if not status_exprs:
                rep.unverified(a, "could not find OPTIONS rejected-path _json status; expected 404 unverified")
            else:
                codes = {n.value for n in status_exprs if isinstance(n, ast.Constant) and type(n.value) is int}
                if len(codes) != len(status_exprs):
                    rep.unverified(a, "OPTIONS rejected-path status is not a literal integer; expected 404 unverified")
                else:
                    rep.check(a, codes == {404},
                              f"OPTIONS rejected paths must return HTTP 404 via _json (found {sorted(codes)})")
            excluded = {id(n) for stmt in not_served for n in ast.walk(stmt)}
            responses = [
                n for n in ast.walk(do_options)
                if isinstance(n, ast.Call) and call_name(n) == "send_response" and n.args and id(n) not in excluded
            ]
            if not responses:
                rep.check(a, False, "OPTIONS must send 204 for served paths outside the rejected-path guard")
            else:
                served_codes = {
                    n.args[0].value for n in responses if isinstance(n.args[0], ast.Constant) and type(n.args[0].value) is int
                }
                if len(served_codes) != len(responses):
                    rep.unverified(a, "OPTIONS served-path status is not a literal integer; expected 204 unverified")
                else:
                    rep.check(a, 204 in served_codes,
                              f"OPTIONS served paths must return HTTP 204 (found {sorted(served_codes)})")


def check_server_layout(rep: Report, bundle: Bundle, spec: EngineSpec) -> None:
    a = "listener"
    serve_http = find_function(bundle.ast("serve/handler_server.py"), "serve_http")
    split_var = next(
        (
            node.targets[0].id for node in ast.walk(serve_http)
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and mentions_name(node.value, "web_port")
        ),
        None,
    )
    split_if = None
    split_in_body = False
    if split_var is None:
        rep.unverified(a, "could not locate serve_http web_port split setup; split listener layout unverified")
    else:
        for node in ast.walk(serve_http):
            if not isinstance(node, ast.If):
                continue
            positive = isinstance(node.test, ast.Name) and node.test.id == split_var
            negative = (
                isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not)
                and isinstance(node.test.operand, ast.Name) and node.test.operand.id == split_var
            )
            if not positive and not negative:
                continue
            body, orelse = node.body, node.orelse
            if not (has_call(node, "make_handler") or any(has_call(stmt, "make_handler") for stmt in [*body, *orelse])):
                continue
            split_if, split_in_body = node, positive
            break
        if split_if is None:
            rep.unverified(a, f"could not locate serve_http branch on {split_var}; split listener layout unverified")

    if split_if is not None:
        split_block = split_if.body if split_in_body else split_if.orelse
        single_block = split_if.orelse if split_in_body else split_if.body
        if not split_block:
            rep.check(a, False, "serve/handler_server.py split web_port branch is missing")
        else:
            surfaces, unknown = _make_handler_surfaces(split_block)
            if unknown:
                rep.unverified(a, "could not inspect make_handler surface arguments in split listener branch")
            else:
                shown = sorted(str(s) for s in surfaces)
                rep.check(a, {"api", "web"} <= surfaces,
                          f"split web_port listeners must keep separate surface=\"api\" and surface=\"web\" "
                          f"handlers (found {shown})")
        if not single_block:
            rep.check(a, False, "serve/handler_server.py shared single-port branch is missing")
        else:
            surfaces, unknown = _make_handler_surfaces(single_block)
            if unknown:
                rep.unverified(a, "could not inspect make_handler surface arguments in single-port branch")
            else:
                rep.check(a, None in surfaces, "single-port listener must keep the shared make_handler(router) path")

    if spec.requires_no_ui:
        no_ui_if = next(
            (n for n in ast.walk(serve_http) if isinstance(n, ast.If) and mentions_name(n.test, "no_ui")), None
        )
        if no_ui_if is None:
            rep.check(a, False, "Ada serve_http must keep a no_ui API-only listener branch")
        else:
            surfaces, unknown = _make_handler_surfaces(no_ui_if.body)
            if unknown or not surfaces:
                rep.unverified(a, "could not inspect Ada no_ui make_handler layout; API-only listener unverified")
            else:
                shown = sorted(str(s) for s in surfaces)
                rep.check(a, surfaces == {"api"},
                          f"Ada no_ui must build an API-only make_handler(router, surface=\"api\") handler (found {shown})")


def check_config(rep: Report, bundle: Bundle, spec: EngineSpec) -> None:
    a = "config"
    flags = bundle.toml("data/flags.toml").get("server")
    if not isinstance(flags, dict):
        rep.check(a, False, "data/flags.toml no longer has a [server] table")
        return

    def flag(key: str) -> dict[str, Any]:
        entry = flags.get(key)
        table = entry.get("flag") if isinstance(entry, dict) else None
        if not isinstance(table, dict):
            rep.check(a, False, f"data/flags.toml [server] is missing `{key}`")
            return {}
        return table

    port = flag("port")
    rep.check(a, port.get("type") == "int" and port.get("default") == 8080,
              "server.port must remain an integer with default 8080 (tray fallback)")
    flag("config")
    rep.check(a, flag("lazy").get("action") == "switch", "`lazy` must remain a boolean server switch for --lazy")
    rep.check(a, flag("web-port").get("type") == "int", "web-port must remain an integer server option")
    flag("web-host")
    if spec.requires_no_ui:
        rep.check(a, flag("no-ui").get("action") == "switch",
                  "Ada `no-ui` must remain a boolean server switch (server.no-ui / server.no_ui / --no-ui)")

    tree = bundle.ast("serve/config.py")
    server_flags = top_assignment(tree, "SERVER_FLAGS")
    rep.check(a, any(isinstance(n, ast.Subscript) and const_str(n.slice) == "server" and has_call(n.value, "load")
                     for n in ast.walk(server_flags)),
              "serve/config.py SERVER_FLAGS must load flags.toml's `server` table")
    parser = find_function(tree, "build_parser")
    adds_cli = False
    for n in ast.walk(parser):
        if not (isinstance(n, ast.For) and isinstance(n.iter, ast.Call) and call_name(n.iter) == "items"): continue
        f = n.iter.func
        if not (isinstance(f, ast.Attribute) and mentions_name(f.value, "SERVER_FLAGS")): continue
        for call in ast.walk(n):
            if not (isinstance(call, ast.Call) and call_name(call) == "add_argument" and call.args): continue
            arg = call.args[0]
            if isinstance(arg, ast.JoinedStr):
                texts = {const_str(v) for v in arg.values if isinstance(v, ast.Constant)}
                names = {v.value.id for v in arg.values if isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name)}
                adds_cli |= "--" in texts and "key" in names
    rep.check(a, adds_cli, "build_parser must keep adding --<key> CLI options from SERVER_FLAGS (--config/--lazy/--no-ui)")

    calls = [n for n in ast.walk(find_function(tree, "config_name")) if isinstance(n, ast.Call)]
    normalizes = (
        any(call_name(c) == "lower" for c in calls)
        and any(call_name(c) == "replace" and [const_str(x) for x in c.args] == ["_", "-"] for c in calls)
        and any(call_name(c) == "removeprefix" and [const_str(x) for x in c.args] == ["--"] for c in calls)
    )
    rep.check(a, normalizes, "config_name must lower-case, map `_` to `-` and strip `--` for server.no_ui / server.port")

    load_cfg = find_function(tree, "load_config_file")
    reads_server = any(
        isinstance(n, ast.Call) and call_name(n) == "items" and isinstance(n.func, ast.Attribute)
        and mentions_name(n.func.value, "server") for n in ast.walk(load_cfg)
    )
    rep.check(a, reads_server and has_call(load_cfg, "config_name") and has_call(load_cfg, "option_words"),
              "load_config_file must convert the JSON `server` object through config_name/option_words")
    rep.check(a, has_call(find_function(tree, "model_settings"), "load_config_file"),
              "model_settings must keep loading server settings from --config")


def check_models(rep: Report, bundle: Bundle) -> None:
    a = "models"
    entry = find_function(bundle.ast("serve/service_core.py"), "model_entry", "ServiceCore")
    rows = [
        entries for n in ast.walk(entry) if isinstance(n, ast.Dict)
        and {"id", "owned_by", "status"} <= set(entries := dict_entries(n))
    ]
    if not rep.check(a, bool(rows), "ServiceCore.model_entry must return a row with id, owned_by and status"):
        return
    entries = rows[0]
    rep.check(a, const_str(entries["owned_by"]) == "basalt", "model rows must keep owned_by == \"basalt\"")
    status = entries["status"]
    fields = dict_entries(status) if isinstance(status, ast.Dict) else {}
    values = simple_strings(entry, fields["value"]) if "value" in fields else set()
    rep.check(a, {"loading", "loaded", "unloaded"} <= values,
              "model rows must keep status.value producing loading, loaded and unloaded strings")


def check_telemetry(rep: Report, bundle: Bundle) -> None:
    a = "telemetry"
    telemetry = bundle.ast("serve/util/telemetry.py")
    keys = strings(top_assignment(telemetry, "GPU_KEYS"))
    required = {"util", "mem_used", "mem_total", "temp", "power", "power_limit"}
    rep.check(a, required <= keys, f"GPU_KEYS is missing: {', '.join(sorted(required - keys))}")
    sample = find_function(telemetry, "sample", "Telemetry")
    sample_keys = {const_str(n.slice) for n in ast.walk(sample) if isinstance(n, ast.Subscript) and const_str(n.slice)}
    rep.check(a, {"gpus", "cpu", "ram_used", "ram_total"} <= sample_keys and mentions_name(sample, "GPU_KEYS"),
              "Telemetry.sample must produce gpus (from GPU_KEYS), cpu, ram_used and ram_total")

    status = bundle.ast("serve/service_status.py")
    metrics = find_function(status, "metrics", "ServiceStatus")
    returned = [n.value for n in ast.walk(metrics) if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)]
    if not rep.check(a, bool(returned), "ServiceStatus.metrics must return a metrics dictionary"):
        top_fields = {}
    else:
        top = max(returned, key=lambda n: len(dict_entries(n)))
        top_fields = dict_entries(top)
        rep.check(a, {"live", "hardware", "requests", "totals"} <= set(top_fields),
                  "ServiceStatus.metrics must return top-level live, hardware, requests and totals")
        if "hardware" in top_fields:
            rep.check(a, has_call(top_fields["hardware"], "hardware_view"),
                      "ServiceStatus.metrics hardware must come from hardware_view(...)")
    run_fields = {k for n in ast.walk(find_function(status, "run_state", "ServiceStatus"))
                  if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict) for k in dict_entries(n.value)}
    rep.check(a, {"tok_s", "prefill_tok_s_mean"} <= run_fields,
              "ServiceStatus.run_state must expose live.tok_s and live.prefill_tok_s_mean")
    kv_fields = {k for n in ast.walk(find_function(status, "kv_cells", "ServiceStatus"))
                 if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict) for k in dict_entries(n.value)}
    rep.check(a, {"used_tokens", "capacity_tokens"} <= kv_fields,
              "ServiceStatus.kv_cells must expose live.kv.used_tokens and live.kv.capacity_tokens")
    rep.check(a, has_call(metrics, "run_state") and has_call(metrics, "kv_cells"),
              "ServiceStatus.metrics must keep wiring run_state() and kv_cells() into the telemetry response")

    finish = find_function(bundle.ast("serve/service_finish.py"), "_finish_request", "ServiceFinish")
    history = {"decode_tok_s", "prompt_tokens", "reused", "prompt_ms"}
    rep.check(a, any(isinstance(n, ast.Dict) and history <= set(dict_entries(n)) for n in ast.walk(finish)),
              "service_finish history rows must keep decode_tok_s, prompt_tokens, reused and prompt_ms")
    init = find_function(bundle.ast("serve/service_core.py"), "__init__", "ServiceCore")
    rep.check(a, any(
        isinstance(n, ast.Assign) and any(isinstance(t, ast.Attribute) and t.attr == "totals" for t in n.targets)
        and isinstance(n.value, ast.Dict) and {"prompt", "reused"} <= set(dict_entries(n.value))
        for n in ast.walk(init)),
        "ServiceCore.totals must keep accumulating prompt and reused counters")


def analyze_bundle(spec: EngineSpec, bundle: Bundle) -> list[Finding]:
    report = Report()
    checks = (
        ("routes", lambda: check_routes(report, bundle)),
        ("models", lambda: check_models(report, bundle)),
        ("telemetry", lambda: check_telemetry(report, bundle)),
        ("config", lambda: check_config(report, bundle, spec)),
        ("listener", lambda: check_server_layout(report, bundle, spec)),
    )
    for area, check in checks:
        try:
            check()
        except UnverifiedError as exc:
            report.unverified(area, str(exc))
        except Exception as exc:  # noqa: BLE001 - keep per-engine output, never silently pass
            report.unverified(area, f"could not inspect {area} ({type(exc).__name__}: {exc})")
    return report.findings


# --- safe GitHub reads ------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AccessError(f"refused HTTP {code} redirect while reading GitHub")


def _open_url(url: str, headers: dict[str, str] | None = None) -> Any:
    request = urllib.request.Request(url, headers=headers or {"User-Agent": USER_AGENT}, method="GET")
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=TIMEOUT_S)


def _read_bounded(response: Any, limit: int, label: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while chunk := response.read(65536):
        total += len(chunk)
        if total > limit:
            raise AccessError(f"{label} exceeds the {limit}-byte read limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _http_error_text(exc: urllib.error.HTTPError) -> str:
    reason = re.sub(r"\s+", " ", str(exc.reason or "")).strip()[:80]
    remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
    return f"HTTP {exc.code} {reason}".strip() + (f", rate limit remaining {remaining[:12]}" if remaining else "")


class GitHubClient:
    def __init__(self, token: str | None = None) -> None:
        self._token = token.strip() if token and token.strip() else None

    def _api_json(self, path: str) -> Any:
        url = f"{API_ROOT}{path}"
        if urllib.parse.urlparse(url).hostname != "api.github.com":
            raise AccessError("internal error: non-GitHub API URL")

        def attempt(with_token: bool) -> Any:
            headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": USER_AGENT}
            if with_token and self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            try:
                with _open_url(url, headers) as response:
                    body = _read_bounded(response, MAX_JSON_BYTES, f"GitHub API response for {path}")
            except urllib.error.HTTPError as exc:
                raise AccessError(f"GitHub API GET {path} failed: {_http_error_text(exc)}") from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise AccessError(f"GitHub API GET {path} failed: {type(exc).__name__}: {exc}") from None
            try:
                return json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise AccessError(f"GitHub API GET {path} returned invalid JSON ({type(exc).__name__})") from None

        try:
            return attempt(bool(self._token))
        except AccessError as first:
            if self._token and any(f"HTTP {code}" in str(first) for code in (401, 403, 404)):
                return attempt(False)  # read-scoped Actions token may not see another public repo
            raise

    def latest_release(self, repo: str) -> dict[str, str]:
        release = self._api_json(f"/repos/{repo}/releases/latest")
        if not isinstance(release, dict):
            raise AccessError(f"{repo}: latest release response is not an object")
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,120}", tag):
            raise AccessError(f"{repo}: latest stable release has an unexpected tag name")
        if release.get("draft") is True or release.get("prerelease") is True:
            raise AccessError(f"{repo}: latest release is not a stable published release")
        published = release.get("published_at")
        iso = published if isinstance(published, str) and re.fullmatch(r"[0-9T:Z.+-]{1,40}", published) else ""
        return {"tag": tag, "published_at": iso}

    def resolve_commit(self, repo: str, tag: str) -> str:
        base = f"/repos/{repo}"
        ref = self._api_json(f"{base}/git/ref/tags/{urllib.parse.quote(tag, safe='')}")
        obj = ref.get("object") if isinstance(ref, dict) else None
        if not isinstance(obj, dict):
            raise AccessError(f"{repo}: tag ref {tag} response has no object")
        for _ in range(4):
            sha, kind = obj.get("sha"), obj.get("type")
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                raise AccessError(f"{repo}: tag {tag} resolved to an invalid object SHA")
            sha = sha.lower()
            if kind == "commit":
                return sha
            if kind != "tag":
                raise AccessError(f"{repo}: tag {tag} points to unsupported object type {kind!r}")
            tag_obj = self._api_json(f"{base}/git/tags/{sha}")
            obj = tag_obj.get("object") if isinstance(tag_obj, dict) else None
            if not isinstance(obj, dict):
                raise AccessError(f"{repo}: annotated tag {tag} response has no object")
        raise AccessError(f"{repo}: tag {tag} has too many nested annotated tags")

    def fetch_file(self, repo: str, commit: str, path: str) -> str:
        url = f"{RAW_ROOT}/{repo}/{commit}/{urllib.parse.quote(path, safe='/')}"
        if urllib.parse.urlparse(url).hostname != "raw.githubusercontent.com":
            raise AccessError("internal error: non-raw GitHub URL")
        # Raw downloads carry no credentials; only api.github.com receives GITHUB_TOKEN.
        try:
            with _open_url(url) as response:
                body = _read_bounded(response, MAX_SOURCE_BYTES, f"{repo}:{path} raw source")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise UnverifiedError(f"{repo}: required upstream file missing at commit {commit[:12]}: {path}") from None
            raise AccessError(f"{repo}: raw source GET {path} failed: {_http_error_text(exc)}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AccessError(f"{repo}: raw source GET {path} failed: {type(exc).__name__}: {exc}") from None
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            raise UnverifiedError(f"{repo}: {path} is not valid UTF-8 at commit {commit[:12]}") from None


# --- orchestration and reporting -------------------------------------------

def check_engine(spec: EngineSpec, client: GitHubClient) -> EngineResult:
    result = EngineResult(engine=spec)
    try:
        release = client.latest_release(spec.repo)
        result.release_tag = release["tag"]
        result.release_published = release.get("published_at", "")
        result.commit = client.resolve_commit(spec.repo, result.release_tag)
        files = {path: client.fetch_file(spec.repo, result.commit, path) for path in SOURCE_FILES}
        result.findings = analyze_bundle(spec, Bundle(files))
    except AccessError as exc:
        result.status, result.access_error = "access_error", str(exc)
        return result
    except UnverifiedError as exc:
        result.status, result.findings = "unverified", [Finding("unverified", "source", str(exc))]
        return result
    except Exception as exc:  # noqa: BLE001 - isolate engines, never silently pass
        result.status = "unverified"
        result.findings = [Finding("unverified", "internal", f"unexpected failure ({type(exc).__name__}: {exc})")]
        return result
    if any(f.level == "drift" for f in result.findings):
        result.status = "drift"
    elif any(f.level == "unverified" for f in result.findings):
        result.status = "unverified"
    if result.release_tag != spec.reviewed_tag:
        result.review_note = (
            f"Latest stable release differs from the previously reviewed baseline ({spec.reviewed_tag}); "
            "static checks only, runtime behavior and baseline review remain unverified."
        )
    return result


def aggregate_exit_code(results: list[EngineResult]) -> int:
    for status, code in (("drift", 1), ("unverified", 3), ("access_error", 2)):
        if any(r.status == status for r in results):
            return code
    return 0


STATUS_LABEL = {"pass": "PASS (static)", "drift": "CONTRACT DRIFT", "unverified": "UNVERIFIED", "access_error": "UPSTREAM ACCESS ERROR"}


def _md(text: str) -> str:
    cleaned = "".join(ch if ch.isprintable() and ch != "\n" else " " for ch in text)
    return re.sub(r"\s+", " ", cleaned).strip()[:600].replace("`", "\\`").replace("|", "\\|")


def render_summary(results: list[EngineResult]) -> str:
    lines = [
        "## Upstream Basalt compatibility check", "",
        "Static tagged-source inspection only: no upstream code is executed, imported or installed, and no live "
        "server or model is contacted. Metadata and raw files are read from GitHub with read-only access; raw "
        "files are pinned to the inspected commit.", "",
        "| Engine | Latest stable | Inspected commit | Previously reviewed | Result |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in results:
        tag = f"`{_md(r.release_tag)}`" if r.release_tag else "—"
        commit = f"`{r.commit[:12]}`" if r.commit else "—"
        lines.append(f"| {r.engine.label} (`{r.engine.repo}`) | {tag} | {commit} | `{r.engine.reviewed_tag}` | **{STATUS_LABEL[r.status]}** |")
    lines.append("")
    for r in results:
        lines += [f"### {r.engine.label} (`{r.engine.repo}`) — {STATUS_LABEL[r.status]}", ""]
        lines.append(f"- Latest stable release: `{_md(r.release_tag)}`" if r.release_tag else "- Latest stable release: unavailable")
        if r.release_published:
            lines.append(f"- Published: `{_md(r.release_published)}`")
        lines.append(f"- Exact inspected commit: `{r.commit}`" if r.commit else "- Exact inspected commit: unavailable")
        lines.append(f"- Previously reviewed release: `{r.engine.reviewed_tag}`")
        lines.append(f"- Inspected files (raw, pinned to commit): {', '.join(f'`{p}`' for p in SOURCE_FILES)}")
        if r.review_note:
            lines.append(f"- Note: {_md(r.review_note)}")
        if r.access_error:
            lines.append(f"- Upstream access error (not a contract verdict): {_md(r.access_error)}")
        for f in r.findings:
            label = "CONTRACT DRIFT" if f.level == "drift" else "UNVERIFIED"
            lines.append(f"- **{label}** [`{_md(f.area)}`]: {_md(f.message)}")
        if r.status == "pass":
            lines.append("- Findings: none; routes, pause/listener layout, model fields, telemetry fields and config switches passed.")
        if r.engine.requires_no_ui:
            lines.append("- Ada-specific checks: `no-ui` / `server.no_ui` switch, API-only route visibility and listener layout.")
        lines.append("")
    return "\n".join(lines) + "\n"


def format_console(results: list[EngineResult]) -> str:
    lines = []
    for r in results:
        lines.append(
            f"{r.engine.label} ({r.engine.repo}): {STATUS_LABEL[r.status]} "
            f"[latest {r.release_tag or 'unavailable'} @ {r.commit or 'unavailable'}; reviewed {r.engine.reviewed_tag}]"
        )
        if r.review_note:
            lines.append(f"  NOTE: {r.review_note}")
        if r.access_error:
            lines.append(f"  ACCESS ERROR: {r.access_error}")
        lines += [f"  {f.level.upper()} [{f.area}]: {f.message}" for f in r.findings]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only upstream Basalt/Basalt-Ada compatibility check")
    parser.add_argument("--summary", help="Write Markdown report to this path (for $GITHUB_STEP_SUMMARY)")
    args = parser.parse_args(argv)
    client = GitHubClient(os.environ.get("GITHUB_TOKEN"))
    results: list[EngineResult] = []
    for spec in ENGINES:
        try:
            results.append(check_engine(spec, client))
        except Exception as exc:  # noqa: BLE001 - always report both engines
            result = EngineResult(engine=spec, status="unverified")
            result.findings = [Finding("unverified", "internal", f"unexpected failure ({type(exc).__name__}: {exc})")]
            results.append(result)
    print(format_console(results))
    if args.summary:
        try:
            Path(args.summary).write_text(render_summary(results), encoding="utf-8", newline="\n")
        except OSError as exc:
            print(f"warning: could not write summary to {args.summary}: {exc}", file=sys.stderr)
    return aggregate_exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
