"""A stand-in for Basalt, for trying the tray without a GPU or a real server.

It writes a config for itself and prints the folder to use as BASALT_TRAY_ROOT.
"""
import json
import random
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 18099
MODELS = ["Example-35B-A3B Long-Name-LoRA NVFP4", "Example-35B-A3B Base NVFP4", "Sample-30B STQ-2.00bpw"]
LOAD_SECONDS = 5
loaded = None


def models():
    return {"data": [{"id": name, "owned_by": "basalt",
                      "status": {"value": "loaded" if name == loaded else "unloaded"}} for name in MODELS]}


def metrics():
    on = loaded is not None
    return {
        "live": {"tok_s": 40 + random.random() * 9 if on else None, "prefill_tok_s_mean": None, "queued": 0,
                 "kv": {"used_tokens": 48200 if on else 0, "capacity_tokens": 262144 if on else None}},
        "hardware": {"gpus": [{"util": random.randint(50, 90) if on else 4,
                               "mem_used": 9800000000 if on else 3500000000, "mem_total": 12878610432,
                               "temp": 58, "power": 151.0, "power_limit": 220.0}],
                     "cpu": 20.0, "ram_used": 21000000000, "ram_total": 33376534528},
        "requests": [{"decode_tok_s": 46.8, "prompt_tokens": 6000, "reused": 0, "prompt_ms": 4800.0}],
        "totals": {"requests": 298, "prompt": 30744569, "reused": 30278566},
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer(models() if self.path == "/v1/models" else metrics())

    def do_POST(self):
        global loaded
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        print(self.path, body, flush=True)
        if self.path == "/v1/load":
            time.sleep(LOAD_SECONDS)
            loaded = body["model"]
        elif self.path in ("/v1/unload", "/pause"):
            loaded = None
        self.answer({"ok": 1})


root = Path(tempfile.gettempdir()) / "basalt-tray-fake"
root.mkdir(exist_ok=True)
config = {"server": {"port": PORT}, "models": [{"alias": name} for name in MODELS]}
(root / "basalt_config.json").write_text(json.dumps(config))
print(root, flush=True)
ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
