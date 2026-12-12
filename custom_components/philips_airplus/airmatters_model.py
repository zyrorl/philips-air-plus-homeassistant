"""Mappings observed in the Air+ cloud shadow, per cloud device type.

The AC2221 (cloud type \"Cobra\") uses the Unicorn register layout; this was reported
working on a real AC2221/13 in issue #16 and is not independently verified here.

Two older families use their own registers in the same AWS shadow, checked on real
devices (an AC3033/74 and an AC1715/70): the shadow reports them, and power and
preset writes to the desired state were confirmed by the purifiers within a second.
- "AC3033" (Series 3000i): the classic DiComm keys (pwr, mode, om, pm25, iaql, ...).
- "Nala" (AC1715): the "D0x-yy" keys (D03-02 power, D03-12 mode, ...).

A profile gives:
- power: (register, on value, off value)
- modes: preset name -> registers to write; a preset is current when every
  non-power register in it matches the reported state.
- properties / sensors: as for the other backends.
- filters: (kind, nominal register, remaining register) for filter_info.
- switches: switch key -> (register, on value, off value); only these may be written.
- speeds: presets that are manual fan speeds, slowest first (the fan's speed steps).
"""
from __future__ import annotations

from copy import deepcopy
import math

_UNICORN = {
    "modes": {"Auto": 0, "Sleep": 17, "Turbo": 18, "Medium": 19,
              "Speed1": 1, "Speed2": 2, "Speed3": 3, "Speed4": 4, "Speed5": 5},
    "properties": {"power": "D03102", "mode": "D0310C", "fan_level": "D0310D",
                   "pm25": "D03221", "allergen_index": "D03120",
                   "humidity": "D03125", "temperature": "D03224",
                   "filter_clean_nominal": "D05207", "filter_clean_remaining": "D0520D",
                   "filter_replace_nominal": "D05408", "filter_replace_remaining": "D0540E"},
    "sensors": ["pm25", "allergen_index", "fan_level", "humidity", "temperature",
                "filter_clean_percentage", "filter_clean_hours_remaining",
                "filter_replace_percentage", "filter_replace_hours_remaining"],
    # Reset commands are not verified for this backend; do not guess lifetimes.
    "buttons": [], "switches": [],
    "power": ("D03102", 1, 0),
    "filters": [("clean", "D05207", "D0520D"), ("replace", "D05408", "D0540E")],
}

# Series 3000i. Presets as the local integration writes them for AC303x.
_AC3033 = {
    "modes": {
        "Auto": {"pwr": "1", "mode": "AG"},
        "Sleep": {"pwr": "1", "mode": "S", "om": "s"},
        "Speed 1": {"pwr": "1", "mode": "M", "om": "1"},
        "Speed 2": {"pwr": "1", "mode": "M", "om": "2"},
        "Turbo": {"pwr": "1", "mode": "T", "om": "t"},
    },
    "properties": {"power": "pwr", "mode": "mode", "fan_level": "om",
                   "pm25": "pm25", "allergen_index": "iaql", "gas_index": "tvoc",
                   "led_on": "aqil", "child_lock": "cl"},
    "sensors": ["pm25", "allergen_index", "gas_index", "fan_level",
                "filter_clean_percentage", "filter_clean_hours_remaining",
                "filter_replace_percentage", "filter_replace_hours_remaining"],
    "buttons": [],
    "switches": ["led", "child_lock"],
    # Manual fan speeds, slowest first: the fan entity's speed steps. Auto and Sleep
    # are modes of their own on the 3000i.
    "speeds": ["Speed 1", "Speed 2", "Turbo"],
    "power": ("pwr", "1", "0"),
    "filters": [("clean", "flttotal0", "fltsts0"), ("replace", "flttotal1", "fltsts1")],
    "switch_registers": {"led": ("aqil", 100, 0), "child_lock": ("cl", True, False)},
}

# AC1715 ("Nala"). Mode names are the strings the purifier reports in D03-12.
_NALA = {
    "modes": {
        "Auto": {"D03-02": "ON", "D03-12": "Auto General"},
        "Sleep": {"D03-02": "ON", "D03-12": "Sleep"},
        "Speed 1": {"D03-02": "ON", "D03-12": "Gentle/Speed 1"},
        "Speed 2": {"D03-02": "ON", "D03-12": "Speed 2"},
        "Turbo": {"D03-02": "ON", "D03-12": "Turbo"},
    },
    "properties": {"power": "D03-02", "mode": "D03-12", "fan_level": "D03-13",
                   "pm25": "D03-33", "allergen_index": "D03-32", "led_on": "D03-05"},
    "sensors": ["pm25", "allergen_index", "fan_level",
                "filter_clean_percentage", "filter_clean_hours_remaining",
                "filter_replace_percentage", "filter_replace_hours_remaining"],
    "buttons": [],
    "switches": ["led"],
    # On the AC1715, Sleep is its slowest fan speed.
    "speeds": ["Sleep", "Speed 1", "Speed 2", "Turbo"],
    "power": ("D03-02", "ON", "OFF"),
    "filters": [("clean", "D05-07", "D05-13"), ("replace", "D05-08", "D05-14")],
    "switch_registers": {"led": ("D03-05", 100, 0)},
}


# cloud type -> {accepted model prefix: device name}. Type and model must match as a pair.
_SUPPORTED = {
    "Unicorn": {
        "AC3210/": "Philips PureProtect 3200 Series",
        "AC3220/": "Philips PureProtect 3200i",
        "AC3221/": "Philips PureProtect 3200i",
        # Issue #24: the Air+ account reports AC3420/10 as type Unicorn. Experimental: the
        # 3200i register layout is assumed until diagnostics from a real device confirm it.
        "AC3420/": "Philips PureProtect Water",
        "AC3421/": "Philips PureProtect Water",
    },
    "Cobra": {"AC2221/": "Philips PureProtect Quiet 2200 Series"},
    "AC3033": {"AC3033/": "Philips Series 3000i"},
    "Nala": {"AC1715/": "Philips Series 1000i"},
}

_PROFILES = {"AC3033": _AC3033, "Nala": _NALA}


def model_config(model: str, device_type: str) -> dict:
    supported = _SUPPORTED.get(device_type) if isinstance(device_type, str) else None
    if not supported or not isinstance(model, str):
        return {}
    name = next((n for prefix, n in supported.items() if model.startswith(prefix)), None)
    if name is None:
        return {}
    config = deepcopy(_PROFILES.get(device_type, _UNICORN))
    config["name"] = f"{name} ({model})"
    return config


def mode_payload(config: dict, mode: str) -> dict | None:
    """Registers to write for a preset, or None if the preset is unknown."""
    value = config.get("modes", {}).get(mode)
    if value is None:
        return None
    if isinstance(value, dict):
        return dict(value)
    return {config["properties"]["mode"]: value}


def current_mode(config: dict, state: dict) -> str | None:
    """The preset whose registers all match the reported state, if any."""
    power_key = config.get("power", ("",))[0]
    for name in config.get("modes", {}):
        payload = mode_payload(config, name) or {}
        checks = {k: v for k, v in payload.items() if k != power_key}
        if checks and all(state.get(k) == v for k, v in checks.items()):
            return name
    return None


def power_is_on(config: dict, state: dict) -> bool | None:
    key, on, _off = config.get("power", (None, None, None))
    value = state.get(key) if key else None
    return None if value is None else value == on


def allowed_writes(config: dict) -> dict[str, set]:
    """Every register and value this profile may write: power, presets, switches.

    Values are kept with their type, so 1 and True (or "1" and 1) stay distinct.
    """
    allowed: dict[str, set] = {}
    def add(register, *values):
        allowed.setdefault(register, set()).update((type(v), v) for v in values)
    add(*config["power"])
    for name in config.get("modes", {}):
        for register, value in (mode_payload(config, name) or {}).items():
            add(register, value)
    for register, on, off in config.get("switch_registers", {}).values():
        add(register, on, off)
    return allowed


UNICORN_WRITES = allowed_writes(_UNICORN)


def filter_info(state: dict, filters=None) -> dict:
    output = {}
    for kind, nominal, remaining in filters or _UNICORN["filters"]:
        try:
            total, left = float(state[nominal]), float(state[remaining])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(total) or not math.isfinite(left) or total <= 0 or left < 0:
            continue
        output.update({f"{kind}_hours_total": total, f"{kind}_hours_remaining": left,
                       f"{kind}_percentage": round(min(100, left / total * 100), 1)})
    return output
