"""Fixture subset of serve/router.py used by the static compatibility checks."""


class Router(RouterStatus):
    def models(self):
        return [
            self._row(svc) if ready else self.registry.placeholder(slot, created)
            for svc, slot, ready, created in self.rows()
        ]

    def _row(self, svc):
        model = svc.model_entry()
        if svc.loading:
            model["status"] = {"value": "loading"}
        elif svc.loaded():
            model["status"] = {"value": "loaded"}
        why = self.errors.get(id(svc))
        if why and model["status"]["value"] == "unloaded":
            model["status"] = {"value": "failed", "error": why}
        return model

    def pause(self, unload=False):
        if not unload:
            return "paused"
        results = [self.unload(svc) for svc in self.loaded_models()]
        if "busy" in results:
            return "busy"
        return "unloaded" if "unloaded" in results else "not loaded"
