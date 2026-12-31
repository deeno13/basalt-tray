"""Fixture subset of serve/startup.py used by the static compatibility checks."""
STARTING, READY, FAILED = "starting", "ready", "failed"


class Registry:
    def placeholder(self, slot, created):
        status = {"value": FAILED, "error": slot.error} if slot.state == FAILED else {"value": STARTING}
        row = {
            "id": slot.name,
            "object": "model",
            "created": int(created),
            "owned_by": "basalt",
            "status": status,
        }
        return row
