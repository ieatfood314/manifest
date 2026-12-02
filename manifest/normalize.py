"""Convert PCPartPicker spec text into typed fields.

Raw spec labels are the column headings PCPartPicker shows in its product
lists ("Chipset", "Wattage", "Speed" ...). Each category gets a small
function that pulls out the fields the generator needs. Anything that
can't be parsed comes back as None instead of raising.
"""

from __future__ import annotations

import re
from typing import Any

NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _num(text: str | None) -> float | None:
    if not text:
        return None
    match = NUM_RE.search(text.replace(",", ""))
    return float(match.group(0)) if match else None


def _int(text: str | None) -> int | None:
    value = _num(text)
    return int(value) if value is not None else None


def _color(specs: dict[str, str]) -> str | None:
    value = specs.get("Color")
    return value.strip() if value else None


def capacity_gb(text: str | None) -> int | None:
    """'2 TB' -> 2000, '500 GB' -> 500."""
    if not text:
        return None
    value = _num(text)
    if value is None:
        return None
    if "TB" in text.upper():
        return int(round(value * 1000))
    return int(round(value))


def norm_cpu(specs: dict[str, str]) -> dict[str, Any]:
    return {
        "cores": _int(specs.get("Core Count")),
        "tdp": _int(specs.get("TDP")),
        "igpu": (specs.get("Integrated Graphics") or "").strip().lower() not in ("", "none"),
    }


def norm_gpu(specs: dict[str, str]) -> dict[str, Any]:
    return {
        "chipset": (specs.get("Chipset") or "").strip(),
        "vram": _int(specs.get("Memory")),
        "length": _int(specs.get("Length")),
        "color": _color(specs),
    }


def norm_motherboard(specs: dict[str, str]) -> dict[str, Any]:
    form = (specs.get("Form Factor") or "").strip()
    form_l = form.lower().replace(" ", "")
    if form_l.startswith("microatx") or form_l == "matx":
        size = "matx"
    elif form_l.startswith("miniitx") or form_l == "itx":
        size = "itx"
    elif form_l in ("atx", "eatx") or form_l.startswith("atx"):
        size = "atx" if form_l != "eatx" else "eatx"
    else:
        size = form_l or None
    return {
        "socket": (specs.get("Socket / CPU") or "").strip(),
        "form_factor": size,
        "memory_slots": _int(specs.get("Memory Slots")),
        "memory_max": _int(specs.get("Memory Max")),
        "color": _color(specs),
    }


def norm_memory(specs: dict[str, str]) -> dict[str, Any]:
    speed_text = specs.get("Speed") or ""
    ddr = None
    speed = None
    m = re.search(r"DDR(\d)\s*-?\s*(\d{3,5})", speed_text, re.I)
    if m:
        ddr = f"ddr{m.group(1)}"
        speed = int(m.group(2))
    modules_text = specs.get("Modules") or ""
    sticks = None
    stick_gb = None
    m = re.search(r"(\d+)\s*x\s*(\d+)\s*GB", modules_text, re.I)
    if m:
        sticks = int(m.group(1))
        stick_gb = int(m.group(2))
    return {
        "ddr": ddr,
        "speed": speed,
        "sticks": sticks,
        "stick_gb": stick_gb,
        "total_gb": sticks * stick_gb if sticks and stick_gb else None,
        "cas": _int(specs.get("CAS Latency")),
        "color": _color(specs),
    }


def norm_storage(specs: dict[str, str]) -> dict[str, Any]:
    interface = (specs.get("Interface") or "").strip()
    form = (specs.get("Form Factor") or "").strip()
    return {
        "capacity_gb": capacity_gb(specs.get("Capacity")),
        "kind": (specs.get("Type") or "").strip(),
        "form_factor": form,
        "interface": interface,
        "nvme": "pcie" in interface.lower() or "nvme" in interface.lower(),
        "m2_2280": "2280" in form,
    }


def norm_case(specs: dict[str, str]) -> dict[str, Any]:
    return {
        "type": (specs.get("Type") or "").strip(),
        "color": _color(specs),
        "side_panel": (specs.get("Side Panel") or "").strip(),
    }


def norm_psu(specs: dict[str, str]) -> dict[str, Any]:
    eff_text = (specs.get("Efficiency Rating") or "").lower()
    eff = None
    for rating in ("titanium", "platinum", "gold", "silver", "bronze"):
        if rating in eff_text:
            eff = rating
            break
    if eff is None and "80+" in eff_text:
        eff = "plus"
    return {
        "form": (specs.get("Type") or "").strip(),
        "efficiency": eff,
        "wattage": _int(specs.get("Wattage")),
        "modular": (specs.get("Modular") or "").strip(),
        "color": _color(specs),
    }


def norm_cooler(specs: dict[str, str]) -> dict[str, Any]:
    rad = specs.get("Radiator Size") or specs.get("Water Cooled")
    return {
        "radiator": _int(rad) if rad and rad.strip().lower() not in ("none", "no", "") else None,
        "color": _color(specs),
    }


def norm_fan(specs: dict[str, str]) -> dict[str, Any]:
    return {
        "size": _int(specs.get("Size")),
        "color": _color(specs),
        "pwm": (specs.get("PWM") or "").strip().lower() in ("yes", "true"),
    }


NORMALIZERS = {
    "cpu": norm_cpu,
    "video-card": norm_gpu,
    "motherboard": norm_motherboard,
    "memory": norm_memory,
    "internal-hard-drive": norm_storage,
    "case": norm_case,
    "power-supply": norm_psu,
    "cpu-cooler": norm_cooler,
    "case-fan": norm_fan,
}


def normalize(category: str, specs: dict[str, str]) -> dict[str, Any]:
    fn = NORMALIZERS.get(category)
    return fn(specs) if fn else {}
