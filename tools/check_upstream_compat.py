#!/usr/bin/env python3
"""Read-only compatibility check for stable Basalt and Basalt-Ada releases.

Fetches release metadata from the public GitHub API, resolves the release tag to
its exact commit, downloads the bounded source archive from codeload, and checks
the tagged Python source statically with ``ast``/``tomllib``. Upstream code is
never imported, executed or installed, and no live server is contacted.

Exit codes:
  0  static contract checks passed for every checked engine
  1  contract drift found (failing checks)
  2  upstream access error (metadata/tag/archive could not be read)
  3  unverified source layout (required files or structures could not be inspected)
"""
from __future__ import annotations

import argparse
import ast
import gzip
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11+ is required
    raise SystemExit("Python 3.11+ is required (tomllib)")

USER_AGENT = "basalt-tray-upstream-compat/1"
API_ROOT = "https://api.github.com"
CODELOAD_ROOT = "https://codeload.github.com"
ALLOWED_DOWNLOAD_HOSTS = frozenset({"codeload.github.com", "objects.githubusercontent.com", "github.com"})
MAX_API_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ARCHIVE_BYTES = 48 * 1024 * 1024
MAX_TAR_STREAM_BYTES = 256 * 1024 * 1024
MAX_TAR_MEMBERS = 25000
MAX_SOURCE_FILE_BYTES = 2 * 1024 * 1024
HTTP_TIMEOUT_S = 30
DOWNLOAD_TIMEOUT_S = 60

# Files inspected from each tagged source archive (paths relative to the repo root).
SOURCE_FILES = (
    "data/flags.toml",
    "serve/handler.py",
    "serve/handler_server.py",
    "serve/router.py",
    "serve/router_status.py",
    "serve/service_core.py",
    "serve/service_status.py",
    "serve/service_finish.py",
    "serve/startup.py",
    "serve/engine/console.py",
    "serve/util/telemetry.py",
    "serve/config.py",
    "serve/server.py",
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
    """Upstream metadata/tag/archive could not be obtained or parsed."""


class UnverifiedError(RuntimeError):
    """Tagged source was fetched, but the expected layout could not be inspected."""


@dataclass
class Finding:
    level: str  # "drift" or "unverified"
    area: str
    message: str


@dataclass
class EngineResult:
    engine: EngineSpec
    status: str = "pass"  # pass | drift | unverified | access_error
    release_tag: str = ""
    release_published: str = ""
    commit: str = ""
    archive_sha256: str = ""
    review_note: str = ""
    findings: list[Finding] = field(default_factory=list)
    access_error: str = ""

    @property
    def reviewed(self) -> str:
        return self.engine.reviewed_tag


class Report:
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def drift(self, area: str, message: str) -> None:
        self.findings.append(Finding("drift", area, message))

    def unverified(self, area: str, message: str) -> None:
        self.findings.append(Finding("unverified", area, message))

    def require(self, condition: bool, area: str, message: str) -> bool:
        if not condition:
            self.drift(area, message)
        return condition


class SourceBundle:
    """Selected upstream source files held in memory as text."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = dict(files)
        self._ast_cache: dict[str, ast.Module] = {}
        self._toml_cache: dict[str, dict[str, Any]] = {}

    def text(self, relpath: str) -> str:
        try:
            return self.files[relpath]
        except KeyError:
            raise UnverifiedError(f"required upstream source file missing: {relpath}") from None

    def ast(self, relpath: str) -> ast.Module:
        if relpath not in self._ast_cache:
            text = self.text(relpath)
            try:
                self._ast_cache[relpath] = ast.parse(text, filename=relpath)
            except SyntaxError as exc:
                raise UnverifiedError(
                    f"{relpath}: could not parse Python source (line {exc.lineno})"
                ) from None
        return self._ast_cache[relpath]

    def toml(self, relpath: str) -> dict[str, Any]:
        if relpath not in self._toml_cache:
            text = self.text(relpath)
            try:
                parsed = tomllib.loads(text)
            except tomllib.TOMLDecodeError as exc:
                raise UnverifiedError(f"{relpath}: could not parse TOML ({exc})") from None
            if not isinstance(parsed, dict):
                raise UnverifiedError(f"{relpath}: TOML root is not a table")
            self._toml_cache[relpath] = parsed
        return self._toml_cache[relpath]


# --------------------------------------------------------------------------------------
# Small AST helpers (no upstream code is ever executed)


def top_function(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise UnverifiedError(f"top-level function {name} not found")


def any_function(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise UnverifiedError(f"function {name} not found")


def find_class(tree: ast.Module, name: str) -> ast.ClassDef:
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise UnverifiedError(f"class {name} not found")


def class_method(cls: ast.ClassDef, name: str) -> ast.FunctionDef:
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise UnverifiedError(f"method {cls.name}.{name} not found")


def top_assignment_value(tree: ast.Module, name: str) -> ast.expr:
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            if node.value is not None:
                return node.value
    raise UnverifiedError(f"top-level assignment {name} not found")


def collect_strings(node: ast.AST) -> set[str]:
    return {
        n.value for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def dict_key_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    return const_str(node)


def dict_entries(node: ast.Dict) -> dict[str, ast.expr]:
    out: dict[str, ast.expr] = {}
    for key, value in zip(node.keys, node.values):
        name = dict_key_name(key)
        if name is not None:
            out[name] = value
    return out


def dict_has_starred(node: ast.Dict) -> bool:
    return any(key is None for key in node.keys)


def iter_calls(node: ast.AST) -> Iterable[ast.Call]:
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            yield child


def call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def has_call(node: ast.AST, names: set[str] | str) -> bool:
    wanted = {names} if isinstance(names, str) else names
    return any(call_name(call) in wanted for call in iter_calls(node))


def is_constant_value(node: ast.AST | None, value: Any) -> bool:
    return (
        isinstance(node, ast.Constant)
        and type(node.value) is type(value)
        and node.value == value
    )


def mentions_name(node: ast.AST, name: str) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id == name:
            return True
        if isinstance(child, ast.Attribute) and child.attr == name:
            return True
    return False


def mentions_constant(node: ast.AST, value: Any) -> bool:
    return any(is_constant_value(child, value) for child in ast.walk(node))


def returned_dicts(func: ast.AST) -> list[ast.Dict]:
    out: list[ast.Dict] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            out.append(node.value)
    return out


def find_dict_with_keys(node: ast.AST, keys: set[str]) -> list[tuple[ast.Dict, dict[str, ast.expr]]]:
    found: list[tuple[ast.Dict, dict[str, ast.expr]]] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Dict):
            entries = dict_entries(child)
            if keys <= set(entries):
                found.append((child, entries))
    return found


def local_assignment_map(func: ast.AST) -> dict[str, list[ast.expr]]:
    mapping: dict[str, list[ast.expr]] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    mapping.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            mapping.setdefault(node.target.id, []).append(node.value)
    return mapping


def module_string_constants(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name):
            value = const_str(node.value)
            if value is not None:
                out[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(node.value, (ast.Tuple, ast.List)):
            for name, value_expr in zip(target.elts, node.value.elts):
                if isinstance(name, ast.Name):
                    value = const_str(value_expr)
                    if value is not None:
                        out[name.id] = value
    return out


def function_parameters(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, ast.expr | None]:
    positional = [*func.args.posonlyargs, *func.args.args]
    defaults = list(func.args.defaults)
    first_default = len(positional) - len(defaults)
    out: dict[str, ast.expr | None] = {}
    for index, arg in enumerate(positional):
        out[arg.arg] = defaults[index - first_default] if index >= first_default else None
    for arg, default in zip(func.args.kwonlyargs, func.args.kw_defaults):
        out[arg.arg] = default
    if func.args.vararg:
        out[func.args.vararg.arg] = None
    if func.args.kwarg:
        out[func.args.kwarg.arg] = None
    return out


def possible_string_values(
    expr: ast.AST,
    local_map: dict[str, list[ast.expr]],
    module_consts: dict[str, str],
    depth: int = 0,
) -> set[str]:
    if depth > 6:
        return set()
    value = const_str(expr)
    if value is not None:
        return {value}
    if isinstance(expr, ast.Name):
        if expr.id in module_consts:
            return {module_consts[expr.id]}
        out: set[str] = set()
        for assigned in local_map.get(expr.id, []):
            out |= possible_string_values(assigned, local_map, module_consts, depth + 1)
        return out
    if isinstance(expr, ast.IfExp):
        return (
            possible_string_values(expr.body, local_map, module_consts, depth + 1)
            | possible_string_values(expr.orelse, local_map, module_consts, depth + 1)
        )
    if isinstance(expr, ast.Dict):
        out: set[str] = set()
        for key, entry in zip(expr.keys, expr.values):
            if dict_key_name(key) == "value":
                out |= possible_string_values(entry, local_map, module_consts, depth + 1)
        return out
    return set()


def _path_test_routes(test: ast.AST) -> set[str]:
    """Route strings compared against the local/path attribute named `path` in a test."""
    routes: set[str] = set()
    stack = [test]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.BoolOp):
            stack.extend(node.values)
            continue
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            stack.append(node.operand)
            continue
        if not isinstance(node, ast.Compare) or len(node.ops) != 1:
            continue
        left, op, right = node.left, node.ops[0], node.comparators[0]
        if not isinstance(op, (ast.Eq, ast.In)):
            continue

        def is_path(e: ast.AST) -> bool:
            return (isinstance(e, ast.Name) and e.id == "path") or (
                isinstance(e, ast.Attribute) and e.attr == "path"
            )

        if is_path(left):
            if isinstance(right, (ast.Tuple, ast.List, ast.Set)):
                for element in right.elts:
                    s = const_str(element)
                    if s is not None:
                        routes.add(s)
            else:
                s = const_str(right)
                if s is not None:
                    routes.add(s)
        elif isinstance(op, ast.Eq) and is_path(right):
            s = const_str(left)
            if s is not None:
                routes.add(s)
    return routes


def route_branches(func: ast.AST, route: str) -> list[ast.If]:
    return [
        node for node in ast.walk(func)
        if isinstance(node, ast.If) and route in _path_test_routes(node.test)
    ]


def json_payloads(node: ast.AST, status: int | None = None) -> list[ast.expr]:
    payloads: list[ast.expr] = []
    for call in iter_calls(node):
        if call_name(call) == "_json" and len(call.args) >= 2:
            if status is None or is_constant_value(call.args[0], status):
                payloads.append(call.args[1])
    return payloads


def payload_dicts(payloads: Iterable[ast.expr]) -> list[ast.Dict]:
    dicts: list[ast.Dict] = []
    for payload in payloads:
        dicts.extend(node for node in ast.walk(payload) if isinstance(node, ast.Dict))
    return dicts


def call_has_keyword(call: ast.Call, keyword: str, value: Any = ...) -> bool:
    for kw in call.keywords:
        if kw.arg != keyword:
            continue
        if value is ...:
            return True
        if isinstance(value, str) and const_str(kw.value) == value:
            return True
    return False


# --------------------------------------------------------------------------------------
# Contract checks


def check_config_switches(report: Report, bundle: SourceBundle, spec: EngineSpec) -> None:
    area = "config"
    flags = bundle.toml("data/flags.toml")
    server = flags.get("server")
    if not isinstance(server, dict):
        report.drift(area, "data/flags.toml no longer has a [server] table for shared server settings")
        return

    def flag_table(key: str) -> dict[str, Any] | None:
        entry = server.get(key)
        if not isinstance(entry, dict):
            report.drift(area, f"data/flags.toml [server] is missing the `{key}` server option")
            return None
        table = entry.get("flag")
        if not isinstance(table, dict):
            report.drift(area, f"data/flags.toml [server].{key} has no flag metadata")
            return None
        return table

    port = flag_table("port")
    if port is not None:
        report.require(
            port.get("type") == "int" and port.get("default") == 8080,
            area,
            "server.port must remain an integer port with default 8080; the tray falls back to 8080 "
            "when basalt_config.json omits it",
        )

    config = flag_table("config")
    if config is not None:
        report.require(
            config.get("scope") == "command-line",
            area,
            "`--config` must remain a server command-line option: the tray launches `basalt serve --config <path> --lazy`",
        )

    lazy = flag_table("lazy")
    if lazy is not None:
        report.require(
            lazy.get("action") == "switch",
            area,
            "`--lazy` must remain a boolean switch: the tray launches the server with `--lazy`",
        )

    for split_key in ("web-port", "web-host"):
        table = flag_table(split_key)
        if table is not None and split_key == "web-port":
            report.require(
                table.get("type") == "int",
                area,
                "web-port must remain an integer server option for split-port listener detection",
            )

    if spec.requires_no_ui:
        no_ui = flag_table("no-ui")
        if no_ui is not None:
            report.require(
                no_ui.get("action") == "switch",
                area,
                "Ada's `--no-ui` must remain a boolean server switch (also usable as server.no-ui / server.no_ui)",
            )

    tree = bundle.ast("serve/config.py")
    server_flags = top_assignment_value(tree, "SERVER_FLAGS")
    loads_server = False
    for node in ast.walk(server_flags):
        if isinstance(node, ast.Subscript) and const_str(node.slice) == "server":
            if isinstance(node.value, ast.Call) and call_name(node.value) == "load":
                loads_server = True
    report.require(
        loads_server,
        area,
        "serve/config.py SERVER_FLAGS no longer loads flags.toml's `server` table",
    )

    build_parser = top_function(tree, "build_parser")
    parser_ok = False
    for loop in ast.walk(build_parser):
        if not isinstance(loop, ast.For):
            continue
        if not isinstance(loop.iter, ast.Call) or call_name(loop.iter) != "items":
            continue
        func = loop.iter.func
        if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "SERVER_FLAGS"):
            continue
        for call in iter_calls(loop):
            if call_name(call) != "add_argument" or not call.args:
                continue
            arg = call.args[0]
            if isinstance(arg, ast.JoinedStr):
                texts = [const_str(v) for v in arg.values if isinstance(v, ast.Constant)]
                names = [
                    v.value.id for v in arg.values
                    if isinstance(v, ast.FormattedValue) and isinstance(v.value, ast.Name)
                ]
                if "--" in texts and "key" in names:
                    parser_ok = True
            elif isinstance(arg, ast.BinOp) and isinstance(arg.op, ast.Add):
                if const_str(arg.left) == "--" and isinstance(arg.right, ast.Name) and arg.right.id == "key":
                    parser_ok = True
    report.require(
        parser_ok,
        area,
        "serve/config.py build_parser must keep adding `--<key>` CLI options from SERVER_FLAGS "
        "(needed for --config, --lazy and Ada --no-ui)",
    )

    config_name = top_function(tree, "config_name")
    has_lower = any(
        isinstance(call, ast.Call) and call_name(call) == "lower"
        for call in iter_calls(config_name)
    )
    has_underscore = any(
        isinstance(call, ast.Call)
        and call_name(call) == "replace"
        and len(call.args) == 2
        and const_str(call.args[0]) == "_"
        and const_str(call.args[1]) == "-"
        for call in iter_calls(config_name)
    )
    has_prefix = any(
        isinstance(call, ast.Call)
        and call_name(call) == "removeprefix"
        and len(call.args) == 1
        and const_str(call.args[0]) == "--"
        for call in iter_calls(config_name)
    )
    report.require(
        has_lower and has_underscore and has_prefix,
        area,
        "serve/config.py config_name must normalize lower-case, `_` to `-`, and leading `--` so "
        "server.no_ui / server.no-ui and server.port are accepted",
    )

    load_config = top_function(tree, "load_config_file")
    has_server_items = any(
        isinstance(call, ast.Call)
        and call_name(call) == "items"
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "server"
        for call in iter_calls(load_config)
    )
    report.require(
        has_call(load_config, "config_name") and has_call(load_config, "option_words") and has_server_items,
        area,
        "serve/config.py load_config_file must still convert the JSON `server` object through config_name/option_words",
    )

    option_words = top_function(tree, "option_words")
    switch_nargs = any(
        isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Attribute)
        and node.left.attr == "nargs"
        and any(is_constant_value(c, 0) for c in node.comparators)
        for node in ast.walk(option_words)
    )
    switch_true_return = any(
        isinstance(node, ast.IfExp)
        and isinstance(node.test, ast.Name)
        and node.test.id == "value"
        and isinstance(node.body, (ast.List, ast.Tuple))
        and any(isinstance(e, ast.Name) and e.id == "flag" for e in node.body.elts)
        for node in ast.walk(option_words)
    )
    report.require(
        switch_nargs and switch_true_return,
        area,
        "serve/config.py option_words must keep mapping boolean true to its server flag word "
        "(needed for server.lazy=true and server.no-ui=true)",
    )

    model_settings = top_function(tree, "model_settings")
    report.require(
        has_call(model_settings, "load_config_file") and has_call(model_settings, "parse_settings"),
        area,
        "serve/config.py model_settings no longer reaches load_config_file/parse_settings",
    )
    parse_settings = top_function(tree, "parse_settings")
    report.require(
        has_call(parse_settings, "parse_known_args"),
        area,
        "serve/config.py parse_settings no longer parses CLI arguments (needed for --lazy/--config)",
    )


def check_server_wiring(report: Report, bundle: SourceBundle, spec: EngineSpec) -> None:
    area = "listener"
    server_tree = bundle.ast("serve/server.py")
    main = top_function(server_tree, "main")
    report.require(
        has_call(main, "model_settings"),
        area,
        "serve/server.py main no longer parses command-line/config settings via model_settings",
    )
    has_lazy = any(
        isinstance(node, ast.Attribute) and node.attr == "lazy"
        for node in ast.walk(main)
    )
    report.require(
        has_lazy,
        area,
        "serve/server.py main no longer reads the `lazy` setting used by `--lazy`",
    )

    handler = bundle.ast("serve/handler.py")
    make_handler = top_function(handler, "make_handler")
    handler_class = None
    for node in ast.walk(make_handler):
        if isinstance(node, ast.ClassDef) and node.name == "Handler":
            handler_class = node
            break
    if handler_class is None:
        raise UnverifiedError("serve/handler.py make_handler has no Handler class")
    methods = {
        node.name for node in handler_class.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    for method in ("do_GET", "do_POST", "do_OPTIONS"):
        report.require(
            method in methods,
            area,
            f"serve/handler.py Handler no longer defines {method} (required for tray HTTP requests)",
        )
    returns_handler = any(
        isinstance(node, ast.Return) and isinstance(node.value, ast.Name) and node.value.id == "Handler"
        for node in ast.walk(make_handler)
    )
    report.require(
        returns_handler,
        area,
        "serve/handler.py make_handler no longer returns the Handler class",
    )

    handler_server = bundle.ast("serve/handler_server.py")
    serve_http = top_function(handler_server, "serve_http")
    http_params = function_parameters(serve_http)
    for needed in ("host", "port", "web_host", "web_port", "sock"):
        report.require(
            needed in http_params,
            area,
            f"serve/handler_server.py serve_http no longer accepts `{needed}`",
        )
    calls = list(iter_calls(serve_http))
    make_handler_calls = [c for c in calls if call_name(c) == "make_handler"]
    call_modes = set()
    for call in make_handler_calls:
        surface = None
        for kw in call.keywords:
            if kw.arg == "surface":
                surface = const_str(kw.value)
        call_modes.add(surface)
    report.require(
        None in call_modes,
        area,
        "serve/handler_server.py must still build a single-socket Handler without a `surface` argument",
    )
    report.require(
        "api" in call_modes and "web" in call_modes,
        area,
        "serve/handler_server.py must still build split `surface=\"api\"` and `surface=\"web\"` listeners "
        "for web-port/web-host configurations",
    )
    split_web_port = any(
        isinstance(node, ast.Compare)
        and mentions_name(node, "web_port")
        and mentions_constant(node, None)
        and any(isinstance(op, ast.IsNot) for op in node.ops)
        for node in ast.walk(serve_http)
    )
    split_branch = any(
        isinstance(node, ast.If) and mentions_name(node.test, "split")
        for node in ast.walk(serve_http)
    )
    report.require(
        split_web_port and split_branch,
        area,
        "serve/handler_server.py serve_http no longer branches on web_port for split listeners",
    )

    if spec.requires_no_ui:
        default = http_params.get("no_ui")
        no_ui_default = "no_ui" in http_params and default is not None and is_constant_value(default, False)
        report.require(
            no_ui_default,
            "ada-no-ui",
            "serve/handler_server.py serve_http must keep the `no_ui=False` parameter",
        )
        no_ui_api_call = False
        for node in ast.walk(serve_http):
            if not isinstance(node, ast.If) or not mentions_name(node.test, "no_ui"):
                continue
            for call in iter_calls(node):
                if call_name(call) == "make_handler" and call_has_keyword(call, "surface", "api"):
                    no_ui_api_call = True
        report.require(
            no_ui_api_call,
            "ada-no-ui",
            "serve/handler_server.py no_ui branch must still create an API-only listener via "
            "make_handler(router, surface=\"api\")",
        )

        serve_fn = top_function(handler, "serve")
        serve_args = function_parameters(serve_fn)
        report.require(
            "no_ui" in serve_args,
            "ada-no-ui",
            "serve/handler.py serve() no longer accepts no_ui",
        )
        forwards_no_ui = any(
            call_name(call) == "serve_http"
            and call_has_keyword(call, "no_ui")
            for call in iter_calls(serve_fn)
        )
        report.require(
            forwards_no_ui,
            "ada-no-ui",
            "serve/handler.py serve() no longer forwards no_ui to serve_http",
        )
        main_serve_call = [
            call for call in iter_calls(main)
            if call_name(call) == "serve" and any(kw.arg == "no_ui" for kw in call.keywords)
        ]
        report.require(
            bool(main_serve_call),
            "ada-no-ui",
            "serve/server.py main no longer passes no_ui to serve()",
        )
        if main_serve_call:
            value = next(kw.value for kw in main_serve_call[0].keywords if kw.arg == "no_ui")
            report.require(
                mentions_name(value, "no_ui") or mentions_constant(value, "no_ui"),
                "ada-no-ui",
                "serve/server.py no_ui argument is no longer derived from the parsed no-ui setting",
            )


def check_routes(report: Report, bundle: SourceBundle) -> None:
    area = "routes"
    tree = bundle.ast("serve/handler.py")
    web_paths_expr = top_assignment_value(tree, "WEB_PATHS")
    web_paths = collect_strings(web_paths_expr)
    required_web_paths = {
        "", "/load", "/unload", "/sleep", "/wake", "/pause",
        "/models/load", "/models/unload", "/v1/load", "/v1/unload",
    }
    report.require(
        required_web_paths <= web_paths,
        area,
        "serve/handler.py WEB_PATHS must keep the web-page and model-control routes "
        f"({', '.join(sorted(required_web_paths - web_paths))} missing)",
    )
    for api_path in ("/v1/models", "/metrics"):
        report.require(
            api_path not in web_paths,
            area,
            f"serve/handler.py WEB_PATHS must not classify {api_path} as web-only; it must answer on "
            "the API listener (including Ada --no-ui and split API ports)",
        )

    serves = top_function(tree, "_serves")
    treats_single_socket = any(
        isinstance(node, ast.If)
        and mentions_name(node.test, "surface")
        and mentions_constant(node.test, None)
        and any(isinstance(stmt, ast.Return) and is_constant_value(stmt.value, True) for stmt in node.body)
        for node in ast.walk(serves)
    )
    uses_web_paths = any(
        isinstance(node, ast.Compare)
        and any(isinstance(c, ast.Name) and c.id == "WEB_PATHS" for c in node.comparators)
        for node in ast.walk(serves)
    )
    api_surface_logic = any(
        isinstance(node, ast.IfExp)
        and mentions_name(node.test, "surface")
        and mentions_constant(node.test, "web")
        and isinstance(node.orelse, ast.UnaryOp)
        and isinstance(node.orelse.op, ast.Not)
        for node in ast.walk(serves)
    )
    report.require(
        treats_single_socket and uses_web_paths and api_surface_logic,
        area,
        "serve/handler.py _serves must serve every route on a single socket (surface is None), consult "
        "WEB_PATHS, and invert visibility on surface=\"api\" so API-only/split listeners return 404 for web routes",
    )

    do_get = any_function(tree, "do_GET")
    # /v1/models
    branches = route_branches(do_get, "/v1/models")
    if not branches:
        report.drift(area, "GET /v1/models route dispatch is missing from serve/handler.py do_GET")
    else:
        branch = branches[0]
        payloads = json_payloads(branch, 200)
        payload_keys = {key for d in payload_dicts(payloads) for key in dict_entries(d)}
        report.require(
            "data" in payload_keys and has_call(branch, "models"),
            area,
            "GET /v1/models must return HTTP 200 JSON with a top-level `data` array from router.models()",
        )

    # /metrics
    branches = route_branches(do_get, "/metrics")
    if not branches:
        report.drift(area, "GET /metrics route dispatch is missing from serve/handler.py do_GET")
    else:
        branch = branches[0]
        payloads = json_payloads(branch, 200)
        has_metrics_call = any(
            isinstance(node, ast.Call) and call_name(node) == "metrics"
            for payload in payloads for node in ast.walk(payload)
        )
        report.require(
            bool(payloads) and has_metrics_call,
            area,
            "GET /metrics must keep returning HTTP 200 JSON from router.metrics(...) for telemetry polling",
        )

    # Web UI root page
    branches = route_branches(do_get, "")
    if not branches:
        report.drift(area, "GET / (web UI page) route dispatch is missing from serve/handler.py do_GET")
    else:
        branch = branches[0]
        report.require(
            has_call(branch, "page") or has_call(branch, "web_files"),
            area,
            "GET / must keep serving the Basalt Web UI page via web_files.page()",
        )

    do_post = any_function(tree, "do_POST")
    # /v1/load and /v1/unload
    load_branches = route_branches(do_post, "/v1/load")
    if not load_branches:
        report.drift(area, "POST /v1/load route dispatch is missing from serve/handler.py do_POST")
    else:
        branch = load_branches[0]
        routes_in_branch = _path_test_routes(branch.test)
        report.require(
            "/v1/unload" in routes_in_branch,
            area,
            "POST /v1/unload is no longer dispatched with /v1/load in serve/handler.py",
        )
        has_model_field = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and const_str(node.args[0]) == "model"
            for node in ast.walk(branch)
        ) or any(
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "req"
            and const_str(node.slice) == "model"
            for node in ast.walk(branch)
        )
        report.require(
            has_model_field,
            area,
            "POST /v1/load and /v1/unload must keep reading the JSON `model` field from the request body",
        )
        report.require(
            has_call(branch, "unload") and (has_call(branch, "load") or has_call(branch, "ensure_loaded")),
            area,
            "POST /v1/load and /v1/unload must keep calling router load/unload handlers",
        )
        payloads = json_payloads(branch, 200)
        payload_keys = {key for d in payload_dicts(payloads) for key in dict_entries(d)}
        report.require(
            "status" in payload_keys,
            area,
            "POST /v1/load and /v1/unload must keep returning HTTP 200 JSON with a `status` field",
        )

    # /pause
    branches = route_branches(do_post, "/pause")
    if not branches:
        report.drift(area, "POST /pause route dispatch is missing from serve/handler.py do_POST")
    else:
        branch = branches[0]
        reads_unload = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
            and const_str(node.args[0]) == "unload"
            for node in ast.walk(branch)
        ) or any(
            isinstance(node, ast.Subscript) and const_str(node.slice) == "unload"
            for node in ast.walk(branch)
        )
        payloads = json_payloads(branch, 200)
        payload_keys = {key for d in payload_dicts(payloads) for key in dict_entries(d)}
        report.require(
            reads_unload and has_call(branch, "pause") and "unload" in payload_keys,
            area,
            "POST /pause must keep reading JSON `unload` and returning HTTP 200 JSON containing "
            "`unload` (\"unloaded\" or \"not loaded\") for verified safe stop",
        )
    router_tree = bundle.ast("serve/router.py")
    router_cls = find_class(router_tree, "Router")
    pause_fn = class_method(router_cls, "pause")
    pause_returns = {
        const_str(child)
        for node in ast.walk(pause_fn)
        if isinstance(node, ast.Return)
        for child in ast.walk(node.value) if node.value is not None and isinstance(child, ast.Constant)
    }
    pause_returns = {s for s in pause_returns if s is not None}
    report.require(
        {"unloaded", "not loaded"} <= pause_returns,
        area,
        "serve/router.py Router.pause must keep returning \"unloaded\" or \"not loaded\" in its "
        "successful results so the tray confirms safe stop",
    )

    # /wake
    branches = route_branches(do_post, "/wake")
    if not branches:
        report.drift(area, "POST /wake route dispatch is missing from serve/handler.py do_POST")
    else:
        branch = branches[0]
        payload_keys = {
            key
            for node in ast.walk(branch)
            if isinstance(node, ast.Dict)
            for key in dict_entries(node)
        }
        wakes = has_call(branch, "sleep_control") or has_call(branch, "sleep_model")
        report.require(
            wakes and "status" in payload_keys,
            area,
            "POST /wake must keep waking/pausing models and returning JSON with a `status` field "
            "for stop recovery",
        )

    # OPTIONS / API-only probing
    do_options = any_function(tree, "do_OPTIONS")
    options_serves = has_call(do_options, "_serves")
    options_204 = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "send_response"
        and node.args
        and is_constant_value(node.args[0], 204)
        for node in ast.walk(do_options)
    )
    not_found_guard = any(
        isinstance(node, ast.If)
        and mentions_name(node.test, "_serves")
        and any(json_payloads(stmt, 404) for stmt in node.body)
        for node in ast.walk(do_options)
    )
    report.require(
        options_serves and options_204 and not_found_guard,
        area,
        "do_OPTIONS must keep returning 404 for _serves()-rejected paths and 204 for served paths "
        "(the tray detects API-only listeners through OPTIONS status)",
    )


def check_models_fields(report: Report, bundle: SourceBundle) -> None:
    area = "models"
    core_tree = bundle.ast("serve/service_core.py")
    core_cls = find_class(core_tree, "ServiceCore")
    model_entry = class_method(core_cls, "model_entry")
    local_map = local_assignment_map(model_entry)
    module_consts = module_string_constants(core_tree)
    rows = find_dict_with_keys(model_entry, {"id", "owned_by", "status"})
    if not rows:
        report.drift(
            area,
            "ServiceCore.model_entry no longer builds a model row containing `id`, `owned_by` and `status`",
        )
    else:
        _row_dict, entries = rows[0]
        report.require(
            const_str(entries["owned_by"]) == "basalt",
            area,
            "ServiceCore.model_entry row must keep `owned_by` equal to \"basalt\" (the tray rejects other owners)",
        )
        status_values = possible_string_values(entries["status"], local_map, module_consts)
        report.require(
            {"loading", "loaded", "unloaded"} <= status_values,
            area,
            "ServiceCore.model_entry `status.value` must keep producing \"loading\", \"loaded\" and "
            "\"unloaded\" (the tray reads status.value == \"loaded\"/\"loading\")",
        )

    startup_tree = bundle.ast("serve/startup.py")
    registry_cls = find_class(startup_tree, "Registry")
    placeholder = class_method(registry_cls, "placeholder")
    local_map = local_assignment_map(placeholder)
    module_consts = module_string_constants(startup_tree)
    rows = find_dict_with_keys(placeholder, {"id", "owned_by", "status"})
    if not rows:
        report.drift(
            area,
            "Registry.placeholder no longer builds a model row containing `id`, `owned_by` and `status`",
        )
    else:
        _row_dict, entries = rows[0]
        report.require(
            const_str(entries["owned_by"]) == "basalt",
            area,
            "Registry.placeholder row must keep `owned_by` equal to \"basalt\"",
        )
        status_values = possible_string_values(entries["status"], local_map, module_consts)
        report.require(
            {"starting", "failed"} <= status_values and status_values <= {"starting", "failed"},
            area,
            "Registry.placeholder `status.value` must keep reporting \"starting\"/\"failed\" strings "
            "(tray must not treat starting/failed models as loaded)",
        )

    router_tree = bundle.ast("serve/router.py")
    router_cls = find_class(router_tree, "Router")
    models_fn = class_method(router_cls, "models")
    report.require(
        has_call(models_fn, "_row") and has_call(models_fn, "placeholder"),
        area,
        "Router.models must keep returning both live model rows (_row) and startup placeholder rows",
    )
    row_fn = class_method(router_cls, "_row")
    report.require(
        has_call(row_fn, "model_entry"),
        area,
        "Router._row must keep building rows from ServiceCore.model_entry",
    )
    override_values: set[str] = set()
    for node in ast.walk(row_fn):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Subscript) and const_str(target.slice) == "status" and isinstance(node.value, ast.Dict):
                override_values |= possible_string_values(
                    node.value, local_assignment_map(row_fn), module_string_constants(router_tree)
                )
    report.require(
        {"loading", "loaded"} <= override_values,
        area,
        "Router._row status overrides must keep using `status.value` values \"loading\"/\"loaded\"",
    )

    # Router models are exposed by the /v1/models JSON payload.
    handler_tree = bundle.ast("serve/handler.py")
    do_get = any_function(handler_tree, "do_GET")
    branches = route_branches(do_get, "/v1/models")
    if branches:
        payloads = json_payloads(branches[0], 200)
        report.require(
            any("data" in dict_entries(d) for d in payload_dicts(payloads)),
            area,
            "/v1/models response must keep exposing rows under top-level `data`",
        )


def check_telemetry_shape(report: Report, bundle: SourceBundle) -> None:
    area = "telemetry"

    # Telemetry sampler fields that the tray reads through /metrics.hardware/live.
    telemetry_tree = bundle.ast("serve/util/telemetry.py")
    gpu_keys_expr = top_assignment_value(telemetry_tree, "GPU_KEYS")
    gpu_keys = collect_strings(gpu_keys_expr)
    required_gpu_keys = {"util", "mem_used", "mem_total", "temp", "power", "power_limit"}
    report.require(
        required_gpu_keys <= gpu_keys,
        area,
        "serve/util/telemetry.py GPU_KEYS must keep per-card fields mem_used, mem_total, util, temp, "
        f"power and power_limit ({', '.join(sorted(required_gpu_keys - gpu_keys))} missing)",
    )
    telemetry_cls = find_class(telemetry_tree, "Telemetry")
    init_fn = class_method(telemetry_cls, "__init__")
    now_keys: set[str] = set()
    for node in ast.walk(init_fn):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
            value = node.value
        else:
            continue
        if any(isinstance(t, ast.Attribute) and t.attr == "now" for t in targets) and isinstance(value, ast.Dict):
            now_keys |= set(dict_entries(value))
    report.require(
        {"gpus", "cpu", "ram_used", "ram_total"} <= now_keys,
        area,
        "Telemetry.now must keep initializing gpus, cpu, ram_used and ram_total fields",
    )
    sample_fn = class_method(telemetry_cls, "sample")
    sample_subscripts = {
        const_str(node.slice)
        for node in ast.walk(sample_fn)
        if isinstance(node, ast.Subscript) and const_str(node.slice) is not None
    }
    report.require(
        {"gpus", "cpu", "ram_used", "ram_total"} <= sample_subscripts,
        area,
        "Telemetry.sample must keep producing gpus, cpu, ram_used and ram_total readings",
    )
    gpu_dictcomp = any(
        isinstance(node, ast.DictComp) and mentions_name(node, "GPU_KEYS")
        for node in ast.walk(sample_fn)
    )
    report.require(
        gpu_dictcomp,
        area,
        "Telemetry.sample must keep building each GPU reading from GPU_KEYS",
    )

    console_tree = bundle.ast("serve/engine/console.py")
    hardware_view = top_function(console_tree, "hardware_view")
    hw_copies_now = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "hw" for t in node.targets)
        and isinstance(node.value, ast.Call)
        and call_name(node.value) == "dict"
        and node.value.args
        and isinstance(node.value.args[0], ast.Name)
        and node.value.args[0].id == "now"
        for node in ast.walk(hardware_view)
    )
    hw_sets_gpus = any(
        isinstance(node, ast.Assign)
        and any(
            isinstance(t, ast.Subscript)
            and isinstance(t.value, ast.Name)
            and t.value.id == "hw"
            and const_str(t.slice) == "gpus"
            for t in node.targets
        )
        for node in ast.walk(hardware_view)
    )
    gpu_star = any(
        isinstance(node, ast.Dict)
        and dict_has_starred(node)
        and any(mentions_name(v, "g") for k, v in zip(node.keys, node.values) if k is None)
        for node in ast.walk(hardware_view)
    )
    appends_gpu = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "append"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "gpus"
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "gpu"
        for node in ast.walk(hardware_view)
    )
    returns_hw = any(
        isinstance(node, ast.Return) and isinstance(node.value, ast.Name) and node.value.id == "hw"
        for node in ast.walk(hardware_view)
    )
    report.require(
        hw_copies_now and hw_sets_gpus and gpu_star and appends_gpu and returns_hw,
        area,
        "serve/engine/console.py hardware_view must keep copying telemetry.now, building GPU rows "
        "from per-card readings and publishing them under hardware.gpus",
    )

    status_tree = bundle.ast("serve/service_status.py")
    status_cls = find_class(status_tree, "ServiceStatus")
    run_state = class_method(status_cls, "run_state")
    run_dicts = returned_dicts(run_state)
    run_keys = {key for d in run_dicts for key in dict_entries(d)}
    report.require(
        {"tok_s", "prefill_tok_s_mean"} <= run_keys,
        area,
        "ServiceStatus.run_state must keep exposing live.tok_s and live.prefill_tok_s_mean",
    )
    kv_cells = class_method(status_cls, "kv_cells")
    kv_dicts = returned_dicts(kv_cells)
    kv_keys = {key for d in kv_dicts for key in dict_entries(d)}
    report.require(
        {"used_tokens", "capacity_tokens"} <= kv_keys,
        area,
        "ServiceStatus.kv_cells must keep exposing live.kv.used_tokens and live.kv.capacity_tokens",
    )
    metrics = class_method(status_cls, "metrics")
    metrics_dicts = returned_dicts(metrics)
    if not metrics_dicts:
        report.drift(area, "ServiceStatus.metrics no longer returns a metrics dictionary")
    else:
        top = max(metrics_dicts, key=lambda d: len(dict_entries(d)))
        entries = dict_entries(top)
        report.require(
            {"live", "hardware", "requests", "totals"} <= set(entries),
            area,
            "ServiceStatus.metrics must keep returning top-level live, hardware, requests and totals fields",
        )
        hardware_value = entries.get("hardware")
        report.require(
            hardware_value is not None and has_call(hardware_value, "hardware_view"),
            area,
            "ServiceStatus.metrics `hardware` must come from hardware_view(...)",
        )
    live_assign_ok = False
    totals_assign_ok = False
    run_assign_ok = False
    for node in ast.walk(metrics):
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if name == "run" and isinstance(node.value, ast.Call) and call_name(node.value) == "run_state":
            run_assign_ok = True
        if name == "live" and isinstance(node.value, ast.Dict):
            live_entries = dict_entries(node.value)
            kv_value = live_entries.get("kv")
            if (
                "queued" in live_entries
                and kv_value is not None
                and has_call(kv_value, "kv_cells")
            ):
                live_assign_ok = True
        if name == "totals" and isinstance(node.value, ast.Dict):
            entries = dict_entries(node.value)
            if "requests" in entries and dict_has_starred(node.value):
                totals_assign_ok = True
    report.require(
        run_assign_ok and live_assign_ok,
        area,
        "ServiceStatus.metrics live object must keep merging run_state() with queued and kv_cells()",
    )
    report.require(
        totals_assign_ok,
        area,
        "ServiceStatus.metrics totals object must keep including requests plus the accumulated totals",
    )

    finish_tree = bundle.ast("serve/service_finish.py")
    finish_cls = find_class(finish_tree, "ServiceFinish")
    finish_fn = class_method(finish_cls, "_finish_request")
    history_dicts = find_dict_with_keys(finish_fn, {"decode_tok_s", "prompt_tokens", "reused", "prompt_ms"})
    report.require(
        bool(history_dicts),
        area,
        "ServiceFinish._finish_request history rows must keep fields decode_tok_s, prompt_tokens, "
        "reused and prompt_ms for /metrics requests[]",
    )

    core_tree = bundle.ast("serve/service_core.py")
    core_cls = find_class(core_tree, "ServiceCore")
    init_fn = class_method(core_cls, "__init__")
    totals_ok = False
    for node in ast.walk(init_fn):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            targets = node.targets
            if any(isinstance(t, ast.Attribute) and t.attr == "totals" for t in targets):
                keys = set(dict_entries(node.value))
                if {"prompt", "reused"} <= keys:
                    totals_ok = True
        elif isinstance(node, ast.AnnAssign) and isinstance(node.value, ast.Dict) and isinstance(node.target, ast.Attribute):
            if node.target.attr == "totals" and {"prompt", "reused"} <= set(dict_entries(node.value)):
                totals_ok = True
    report.require(
        totals_ok,
        area,
        "ServiceCore.totals must keep accumulating prompt and reused counters for /metrics totals",
    )

    # Router wrapper must preserve the ServiceStatus metrics payload and reach /metrics.
    router_status_tree = bundle.ast("serve/router_status.py")
    router_status_cls = find_class(router_status_tree, "RouterStatus")
    router_metrics = class_method(router_status_cls, "metrics")
    report.require(
        has_call(router_metrics, "metrics"),
        area,
        "RouterStatus.metrics no longer calls the service metrics() builder",
    )
    merges_service_metrics = False
    for node in ast.walk(router_metrics):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            entries = dict_entries(node.value)
            if "models" in entries and any(k is None for k in node.value.keys):
                # Actual return spreads `**m` (service metrics), so preserve that specific spread.
                for key, value in zip(node.value.keys, node.value.values):
                    if key is None and isinstance(value, ast.Name) and value.id == "m":
                        merges_service_metrics = True
    report.require(
        merges_service_metrics,
        area,
        "RouterStatus.metrics must keep spreading the service metrics payload `**m` into its response",
    )
    router_tree = bundle.ast("serve/router.py")
    router_cls = find_class(router_tree, "Router")
    bases = {base.id if isinstance(base, ast.Name) else base.attr for base in router_cls.bases if isinstance(base, (ast.Name, ast.Attribute))}
    report.require(
        "RouterStatus" in bases,
        area,
        "Router must keep inheriting RouterStatus so /metrics and /v1/models use the checked report builders",
    )


def analyze_bundle(spec: EngineSpec, bundle: SourceBundle) -> list[Finding]:
    report = Report()
    checks: list[tuple[str, Callable[[], None]]] = [
        ("routes", lambda: check_routes(report, bundle)),
        ("models", lambda: check_models_fields(report, bundle)),
        ("telemetry", lambda: check_telemetry_shape(report, bundle)),
        ("config", lambda: check_config_switches(report, bundle, spec)),
        ("listener", lambda: check_server_wiring(report, bundle, spec)),
    ]
    for area, check in checks:
        try:
            check()
        except UnverifiedError as exc:
            report.unverified(area, str(exc))
        except Exception as exc:  # noqa: BLE001 - preserve per-engine output and avoid false pass
            report.unverified(area, f"analyzer could not inspect {area} ({type(exc).__name__}: {exc})")
    return report.findings


# --------------------------------------------------------------------------------------
# Safe GitHub reads and bounded archive parsing


def _sanitize_error_detail(text: str, limit: int = 200) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    cleaned = "".join(ch if ch.isprintable() else " " for ch in cleaned)
    return cleaned[:limit]


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or parsed.hostname not in self.allowed_hosts:
            raise AccessError(
                f"refusing redirect from {urllib.parse.urlparse(req.full_url).hostname} to disallowed host {parsed.hostname!r}"
            )
        if parsed.hostname != urllib.parse.urlparse(req.full_url).hostname:
            # Never forward credentials across hosts on a redirect.
            req.remove_header("Authorization")
            req.remove_header("authorization")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(request: urllib.request.Request, *, timeout: int, allowed_hosts: frozenset[str]) -> Any:
    opener = urllib.request.build_opener(_SafeRedirectHandler(allowed_hosts))
    return opener.open(request, timeout=timeout)


def _read_bounded(response: Any, max_bytes: int, label: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AccessError(f"{label} exceeds the {max_bytes}-byte safety limit")
        chunks.append(chunk)
    return b"".join(chunks)


class GitHubClient:
    def __init__(self, token: str | None = None) -> None:
        self._token = token.strip() if token and token.strip() else None

    def _api_get_json(self, path: str) -> Any:
        url = f"{API_ROOT}{path}"
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "api.github.com":
            raise AccessError("internal error: API URL is not api.github.com")

        def attempt(use_token: bool) -> Any:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            }
            if use_token and self._token:
                headers["Authorization"] = f"Bearer {self._token}"
            request = urllib.request.Request(url, headers=headers, method="GET")
            try:
                with _open_url(request, timeout=HTTP_TIMEOUT_S, allowed_hosts=frozenset({"api.github.com"})) as response:
                    body = _read_bounded(response, MAX_API_RESPONSE_BYTES, f"GitHub API response for {path}")
            except urllib.error.HTTPError as exc:
                rate_info = ""
                remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
                reset = exc.headers.get("X-RateLimit-Reset") if exc.headers else None
                if remaining is not None:
                    rate_info = f", rate limit remaining {_sanitize_error_detail(remaining, 20)}"
                if reset is not None:
                    rate_info += f", reset {_sanitize_error_detail(reset, 20)}"
                raise AccessError(
                    f"GitHub API GET {path} failed: HTTP {exc.code} {_sanitize_error_detail(str(exc.reason), 60)}"
                    f"{rate_info}"
                ) from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise AccessError(f"GitHub API GET {path} failed: {_sanitize_error_detail(str(exc), 140)}") from None
            try:
                return json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise AccessError(f"GitHub API GET {path} returned invalid JSON ({type(exc).__name__})") from None

        try:
            return attempt(bool(self._token))
        except AccessError as first_error:
            # A read-scoped Actions token may not see another public repository; retry once without it.
            if self._token and any(code in str(first_error) for code in ("HTTP 401", "HTTP 403", "HTTP 404")):
                return attempt(False)
            raise

    def release_info(self, repo: str) -> dict[str, str]:
        owner, name = repo.split("/", 1)
        stable = self._api_get_json(
            f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}/releases/latest"
        )
        if not isinstance(stable, dict):
            raise AccessError(f"{repo}: GitHub latest release response is not an object")
        if stable.get("draft") is True or stable.get("prerelease") is True:
            raise AccessError(f"{repo}: latest release is not a stable published release")
        tag = stable.get("tag_name")
        if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9._+-]{1,120}", tag):
            raise AccessError(f"{repo}: latest stable release has an unexpected tag name shape")
        published = stable.get("published_at")
        published_text = published if isinstance(published, str) and re.fullmatch(
            r"[0-9T:Z.+-]{1,40}", published
        ) else ""
        return {"tag": tag, "published_at": published_text}

    def resolve_commit(self, repo: str, tag: str) -> str:
        owner, name = repo.split("/", 1)
        base = f"/repos/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"
        quoted_tag = urllib.parse.quote(tag, safe="")
        ref = self._api_get_json(f"{base}/git/ref/tags/{quoted_tag}")
        if not isinstance(ref, dict) or not isinstance(ref.get("object"), dict):
            raise AccessError(f"{repo}: tag ref {tag} response has no object")
        obj = ref["object"]
        for _ in range(4):
            obj_type, sha = obj.get("type"), obj.get("sha")
            if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
                raise AccessError(f"{repo}: tag {tag} resolved to an invalid object SHA")
            sha = sha.lower()
            if obj_type == "commit":
                return sha
            if obj_type != "tag":
                raise AccessError(f"{repo}: tag {tag} points to unsupported object type {obj_type!r}")
            tag_obj = self._api_get_json(f"{base}/git/tags/{sha}")
            if not isinstance(tag_obj, dict) or not isinstance(tag_obj.get("object"), dict):
                raise AccessError(f"{repo}: annotated tag {tag} response has no object")
            obj = tag_obj["object"]
        raise AccessError(f"{repo}: tag {tag} has too many nested annotated tags")

    def download_tarball(self, repo: str, commit: str) -> bytes:
        owner, name = repo.split("/", 1)
        url = (
            f"{CODELOAD_ROOT}/{urllib.parse.quote(owner, safe='')}/{urllib.parse.quote(name, safe='')}"
            f"/tar.gz/{commit}"
        )
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "codeload.github.com":
            raise AccessError("internal error: tarball URL is not codeload.github.com")
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/gzip", "User-Agent": USER_AGENT},
            method="GET",
        )
        try:
            with _open_url(request, timeout=DOWNLOAD_TIMEOUT_S, allowed_hosts=ALLOWED_DOWNLOAD_HOSTS) as response:
                return _read_bounded(response, MAX_ARCHIVE_BYTES, f"{repo} source archive")
        except urllib.error.HTTPError as exc:
            raise AccessError(
                f"{repo}: source archive download failed: HTTP {exc.code} {_sanitize_error_detail(str(exc.reason), 60)}"
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AccessError(f"{repo}: source archive download failed: {_sanitize_error_detail(str(exc), 140)}") from None


class _BoundedRawStream(io.RawIOBase):
    """Caps total bytes decompressed from the archive stream."""

    def __init__(self, stream: Any, limit: int) -> None:
        self._stream = stream
        self._limit = limit
        self.consumed = 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._stream.read(len(buffer))
        if not data:
            return 0
        self.consumed += len(data)
        if self.consumed > self._limit:
            raise AccessError(f"decompressed upstream archive exceeds the {self._limit}-byte safety limit")
        buffer[: len(data)] = data
        return len(data)


def load_archive_bundle(data: bytes, expected_files: tuple[str, ...] = SOURCE_FILES) -> tuple[dict[str, str], str]:
    """Read only selected regular files from a bounded GitHub tarball without extracting to disk."""
    expected = set(expected_files)
    files: dict[str, str] = {}
    top_dir: str | None = None
    member_count = 0
    try:
        gzip_file = gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb")
        bounded = _BoundedRawStream(gzip_file, MAX_TAR_STREAM_BYTES)
        reader = io.BufferedReader(bounded)
        with tarfile.open(fileobj=reader, mode="r|") as archive:
            for member in archive:
                member_count += 1
                if member_count > MAX_TAR_MEMBERS:
                    raise AccessError(f"upstream archive exceeds the {MAX_TAR_MEMBERS}-member safety limit")
                name = member.name
                if not name or name.startswith("/") or "\\" in name:
                    continue
                parts = PurePosixPath(name).parts
                if not parts or any(part in ("..", "") for part in parts):
                    continue
                if len(parts) < 2:
                    # Top-level entry (directory or file). Record the expected single root directory.
                    if member.isdir() and top_dir is None:
                        top_dir = parts[0]
                    continue
                if top_dir is None:
                    top_dir = parts[0]
                if parts[0] != top_dir:
                    continue
                relpath = "/".join(parts[1:])
                if relpath not in expected or relpath in files or not member.isfile():
                    continue
                if member.size > MAX_SOURCE_FILE_BYTES:
                    raise UnverifiedError(
                        f"{relpath}: upstream source file is larger than the {MAX_SOURCE_FILE_BYTES}-byte inspection limit"
                    )
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                raw = extracted.read(MAX_SOURCE_FILE_BYTES + 1)
                if len(raw) > MAX_SOURCE_FILE_BYTES:
                    raise UnverifiedError(f"{relpath}: upstream source file exceeds inspection limit while reading")
                files[relpath] = raw.decode("utf-8")
                if len(files) == len(expected):
                    break
    except (OSError, EOFError, zlib.error, tarfile.TarError, UnicodeDecodeError) as exc:
        raise AccessError(f"upstream archive could not be read ({type(exc).__name__}: {_sanitize_error_detail(str(exc), 100)})") from None

    missing = sorted(expected - set(files))
    if missing:
        raise UnverifiedError(
            "upstream archive is missing expected tagged source files: " + ", ".join(missing)
        )
    return files, top_dir or "archive"


# --------------------------------------------------------------------------------------
# Engine orchestration and reporting


def check_engine(spec: EngineSpec, client: GitHubClient) -> EngineResult:
    result = EngineResult(engine=spec)
    try:
        release = client.release_info(spec.repo)
        result.release_tag = release["tag"]
        result.release_published = release.get("published_at", "")
        commit = client.resolve_commit(spec.repo, result.release_tag)
        result.commit = commit
        archive = client.download_tarball(spec.repo, commit)
        result.archive_sha256 = hashlib.sha256(archive).hexdigest()
        files, _top_dir = load_archive_bundle(archive)
        bundle = SourceBundle(files)
        findings = analyze_bundle(spec, bundle)
    except AccessError as exc:
        result.status = "access_error"
        result.access_error = str(exc)
        return result
    except UnverifiedError as exc:
        result.findings = [Finding("unverified", "source", str(exc))]
        result.status = "unverified"
        return result
    except Exception as exc:  # noqa: BLE001 - isolate engines and never silently pass
        result.findings = [Finding("unverified", "internal", f"unexpected analyzer failure ({type(exc).__name__}: {exc})")]
        result.status = "unverified"
        return result

    result.findings = findings
    if any(f.level == "drift" for f in findings):
        result.status = "drift"
    elif any(f.level == "unverified" for f in findings):
        result.status = "unverified"
    else:
        result.status = "pass"
    if result.release_tag and result.release_tag != spec.reviewed_tag:
        result.review_note = (
            f"Latest stable release differs from the previously reviewed baseline ({spec.reviewed_tag}); "
            "static contract checks only, runtime behavior and baseline review remain unverified."
        )
    return result


def _md_escape(text: str) -> str:
    return _sanitize_error_detail(text, 500).replace("`", "\\`").replace("|", "\\|")


def aggregate_exit_code(results: list[EngineResult]) -> int:
    if any(r.status == "drift" for r in results):
        return 1
    if any(r.status == "unverified" for r in results):
        return 3
    if any(r.status == "access_error" for r in results):
        return 2
    return 0


def _status_label(status: str) -> str:
    return {
        "pass": "PASS (static)",
        "drift": "CONTRACT DRIFT",
        "unverified": "UNVERIFIED",
        "access_error": "UPSTREAM ACCESS ERROR",
    }.get(status, status.upper())


def render_summary(results: list[EngineResult]) -> str:
    lines = [
        "## Upstream Basalt compatibility check",
        "",
        "Static tagged-source inspection only: no upstream code is executed, imported or installed, "
        "and no live server or model is contacted. Metadata and archives are read from public GitHub "
        "endpoints with read-only access.",
        "",
        "| Engine | Latest stable release | Inspected commit | Previously reviewed | Result |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in results:
        tag = f"`{_md_escape(r.release_tag)}`" if r.release_tag else "—"
        commit = f"`{r.commit[:12]}`" if r.commit else "—"
        lines.append(
            f"| {_md_escape(r.engine.label)} (`{_md_escape(r.engine.repo)}`) | {tag} | {commit} | "
            f"`{_md_escape(r.engine.reviewed_tag)}` | **{_status_label(r.status)}** |"
        )
    lines.append("")
    for r in results:
        lines.append(f"### {_md_escape(r.engine.label)} (`{_md_escape(r.engine.repo)}`) — {_status_label(r.status)}")
        lines.append("")
        lines.append(f"- Latest stable release tag: `{_md_escape(r.release_tag)}`" if r.release_tag else "- Latest stable release tag: unavailable")
        if r.release_published:
            lines.append(f"- Release published: `{_md_escape(r.release_published)}`")
        lines.append(f"- Exact inspected commit: `{_md_escape(r.commit)}`" if r.commit else "- Exact inspected commit: unavailable")
        if r.archive_sha256:
            lines.append(f"- Source archive SHA-256: `{r.archive_sha256}`")
        lines.append(f"- Previously reviewed release: `{_md_escape(r.engine.reviewed_tag)}`")
        if r.review_note:
            lines.append(f"- Note: {_md_escape(r.review_note)}")
        if r.access_error:
            lines.append(f"- Upstream access error (not a contract verdict): {_md_escape(r.access_error)}")
        if r.findings:
            lines.append("- Findings:")
            for f in r.findings:
                label = "CONTRACT DRIFT" if f.level == "drift" else "UNVERIFIED"
                lines.append(f"  - **{label}** [`{_md_escape(f.area)}`]: {_md_escape(f.message)}")
        elif r.status == "pass":
            lines.append("- Findings: none; routes, model fields, telemetry shape, config switches and listener wiring passed.")
        if r.engine.requires_no_ui:
            lines.append("- Ada-specific checks included: `--no-ui` / `server.no-ui` / `server.no_ui` and API-only listener routing.")
        lines.append("")
    return "\n".join(lines) + "\n"


def format_console(results: list[EngineResult]) -> str:
    lines = []
    for r in results:
        lines.append(
            f"{r.engine.label} ({r.engine.repo}): {_status_label(r.status)} "
            f"[latest {r.release_tag or 'unavailable'} @ {r.commit or 'unavailable'}; reviewed {r.engine.reviewed_tag}]"
        )
        if r.review_note:
            lines.append(f"  NOTE: {r.review_note}")
        if r.access_error:
            lines.append(f"  ACCESS ERROR: {r.access_error}")
        for f in r.findings:
            lines.append(f"  {f.level.upper()} [{f.area}]: {f.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only upstream Basalt/Basalt-Ada compatibility check")
    parser.add_argument("--summary", help="Write the Markdown report to this path (e.g. $GITHUB_STEP_SUMMARY)")
    args = parser.parse_args(argv)

    client = GitHubClient(os.environ.get("GITHUB_TOKEN"))
    results: list[EngineResult] = []
    for spec in ENGINES:
        try:
            results.append(check_engine(spec, client))
        except Exception as exc:  # noqa: BLE001 - always report every engine
            result = EngineResult(engine=spec, status="unverified")
            result.findings = [Finding("unverified", "internal", f"unexpected failure ({type(exc).__name__}: {exc})")]
            results.append(result)

    console = format_console(results)
    print(console)
    if args.summary:
        try:
            summary_path = Path(args.summary)
            summary_path.write_text(render_summary(results), encoding="utf-8", newline="\n")
        except OSError as exc:
            print(f"warning: could not write summary to {args.summary}: {exc}", file=sys.stderr)
    return aggregate_exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
