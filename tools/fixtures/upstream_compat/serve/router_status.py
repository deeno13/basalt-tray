"""Fixture subset of serve/router_status.py used by the static compatibility checks."""


class RouterStatus:
    def metrics(self, svc, include_slots=False, *, model_queue=False, combined=False):
        m = svc.metrics(include_slots=include_slots)
        return {**m, "models": self.models(), "swap": None}
