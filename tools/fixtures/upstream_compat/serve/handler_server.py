"""Fixture subset of serve/handler_server.py used by the static compatibility checks."""


def serve_http(
    target,
    *,
    make_handler,
    api_origin_script,
    host="127.0.0.1",
    port=8080,
    web_host="127.0.0.1",
    web_port=None,
    sock=None,
    no_ui=False,
):
    router = target
    split = web_port is not None and not no_ui
    if no_ui:
        httpd = _server((host, port), make_handler(router, surface="api"), sock)
    elif not split:
        httpd = _server((host, port), make_handler(router), sock)
        httpd.ui_state = object()
    else:
        httpd = _server((host, port), make_handler(router, surface="api", web_port=web_port), sock)
        web = Server((web_host, web_port), make_handler(router, surface="web"))
        httpd.web = web
    return httpd
