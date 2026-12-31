"""Fixture subset of serve/server.py used by the static compatibility checks."""
import sys


def main():
    ap = build_parser()
    settings = model_settings(ap, sys.argv[1:])
    a = settings[0][0]
    if not a.lazy:
        start_loaded()
    httpd = serve(
        router,
        host=a.host,
        port=a.port,
        web_host=a.web_host,
        web_port=a.web_port,
        no_ui=bool(getattr(a, "no_ui", False)),
    )
    return httpd, 0
