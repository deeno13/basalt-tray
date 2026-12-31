"""Fixture subset of serve/service_status.py used by the static compatibility checks."""


class ServiceStatus:
    def run_state(self):
        state = "idle"
        return {
            "state": state,
            "tok_s": 0.0,
            "phase": None,
            "prefill_tok_s_mean": 0.0,
        }

    def kv_cells(self, rows, info):
        return {"used_tokens": 0, "capacity_tokens": None}

    def metrics(self, include_slots=False):
        hist = list(self.history)
        run = self.run_state()
        live = {**run, "load": None, "queued": 0, "kv": self.kv_cells([], {})}
        totals = {"since": 0, "requests": 0, **self.totals}
        return {
            "engine": {},
            "live": live,
            "requests": hist[::-1],
            "best": {},
            "totals": totals,
            "hardware": hardware_view({}, {}, {}, {}, []),
        }
