"""Fixture subset of serve/engine/console.py used by the static compatibility checks."""


def hardware_view(now, static, info, cards, l3):
    hw = dict(now)
    gpus = []
    for g in hw.get("gpus") or []:
        gpu = {**g, "expert_slots": None, "vram_parts": None}
        gpus.append(gpu)
    hw["gpus"] = gpus
    return hw
