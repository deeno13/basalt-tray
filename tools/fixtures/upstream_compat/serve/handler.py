"""Fixture subset of serve/handler.py used by the static compatibility checks."""
WEB_PATHS = frozenset({
    "", "/api-monitor", "/status", "/load", "/unload", "/sleep", "/wake", "/pause",
    "/models/load", "/models/unload", "/v1/load", "/v1/unload",
})


def request_path(target):
    return target.split("?")[0].rstrip("/")


def _serves(path, surface):
    if surface is None or path in ("/health", "/api/health"):
        return True
    web = path in WEB_PATHS or path.startswith("/web/")
    return web if surface == "web" else not web


def make_handler(target, surface=None, web_port=None):
    router = target

    class Handler:
        def do_OPTIONS(self):
            if not _serves(request_path(self.path), surface):
                return self._json(404, {"error": {"message": "not found"}})
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            path = request_path(self.path)
            if path in ("", "/api-monitor"):
                return self._static(web_files.page(""))
            if path == "/metrics":
                shown = router.shown()
                return self._json(200, router.metrics(shown))
            if path in ("/v1/models", "/models"):
                models = router.models()
                return self._json(200, {"object": "list", "data": models, "models": models})
            return self._json(404, {"error": {"message": "not found"}})

        def do_POST(self):
            path = request_path(self.path)
            req, _ = _json_object(self._body())
            if path in ("/sleep", "/wake"):
                result = router.sleep_control(wake=path == "/wake")
                body = {"status": str(result)}
                self._json(200, body)
                return
            if path == "/pause":
                unload = bool(req.get("unload", False))
                result = router.pause(unload)
                self._json(200, {"status": "paused", "unload": result})
                return
            if path in ("/v1/load", "/v1/unload", "/models/load", "/models/unload"):
                target = router.service_for(req.get("model"))
                if path in ("/v1/unload", "/models/unload"):
                    result = router.unload(target)
                else:
                    router.load(target)
                    result = "loaded"
                self._json(200, {"status": result})
                return
            return self._json(404, {"error": {"message": "not found"}})

    return Handler


def serve(target, host="127.0.0.1", port=8080, web_host="127.0.0.1", web_port=None, sock=None, no_ui=False):
    return serve_http(
        target,
        make_handler=make_handler,
        api_origin_script=api_origin_script,
        host=host,
        port=port,
        web_host=web_host,
        web_port=web_port,
        sock=sock,
        no_ui=no_ui,
    )
