"""Fixture subset of serve/config.py used by the static compatibility checks."""
import argparse
from pathlib import Path

SERVER_FLAGS = flag_table.load()["server"]


def server_options(ap):
    return {o[2:]: act for act in ap._actions for o in act.option_strings if o[2:] in SERVER_FLAGS and o[2:] != "config"}


def config_name(key):
    return str(key).strip().lower().replace("_", "-").removeprefix("--")


def option_words(where, key, value, act, here):
    name = config_name(key)
    flag = "--" + name
    if act.nargs == 0:
        if not isinstance(value, bool):
            raise ValueError(f"{where}.{key}: true or false")
        return [flag] if value else []
    return [flag, str(value)]


def load_config_file(path, ap, errors=None, text=None):
    raw = read_config(path, text)
    server = raw.get("server", {})
    known = server_options(ap)
    server_argv = []
    for key, value in server.items():
        name = config_name(key)
        if name not in known:
            raise ValueError(f"server.{key}: not a server option")
        server_argv += option_words("server", key, value, known[name], Path(path).parent)
    return ConfigFile(server_argv, [])


def one_settings(ap):
    return ap


def parse_settings(ap, cli, server_argv=(), model_argv=(), words=()):
    parsed = ap.parse_known_args([*server_argv, *cli])[0]
    return parsed, [*server_argv, *cli], [], []


def model_settings(ap, cli, refused=None, text=None):
    a_cli = ap.parse_known_args(cli)[0]
    if not a_cli.config:
        return [parse_settings(ap, cli)]
    cfg = load_config_file(a_cli.config, ap, text=text)
    return [parse_settings(ap, cli, cfg.server_argv)]


def build_parser():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    for key, entry in SERVER_FLAGS.items():
        ap.add_argument(f"--{key}", **parser_arguments(key, entry))
    return ap
