"""Fixture subset of serve/service_finish.py used by the static compatibility checks."""


class ServiceFinish:
    def _finish_request(self, st, last):
        self.history.append({
            "prompt_tokens": 0,
            "reused": 0,
            "prompt_ms": None,
            "decode_tok_s": None,
        })
