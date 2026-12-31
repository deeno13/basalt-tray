"""Fixture subset of serve/service_core.py used by the static compatibility checks."""


class ServiceCore:
    def __init__(self):
        self.totals = {"prompt": 0, "reused": 0, "written": 0, "prompt_ms": 0.0, "decode_ms": 0.0}

    def model_entry(self):
        value = "loading" if self.loading else "loaded" if self.loaded() else "unloaded"
        row = {
            "id": self.model,
            "object": "model",
            "owned_by": "basalt",
            "status": {"value": value},
        }
        return row
