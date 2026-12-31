"""Fixture subset of serve/util/telemetry.py used by the static compatibility checks."""
GPU_KEYS = ("util", "mem_used", "mem_total", "temp", "power", "power_limit")


class Telemetry:
    def __init__(self):
        self.now = {"gpus": [], "cpu": None, "ram_used": None, "ram_total": None}

    def sample(self):
        s = {"gpus": []}
        for g in []:
            s["gpus"].append({"index": 0, **{k: g.get(k) for k in GPU_KEYS}})
        s["cpu"] = None
        s["ram_used"] = s["ram_total"] = None
        return s
