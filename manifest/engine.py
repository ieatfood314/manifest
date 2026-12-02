"""The build generator.

For each candidate case, every (CPU, GPU) pair is costed as a full build:
CPU + motherboard + RAM + cooler (the "platform"), GPU, SSD, PSU, case and
fans. Each build gets an estimated frame rate from a simple bottleneck model
and the generator keeps the fastest one that fits the budget. With a value
tolerance above zero it then takes the cheapest build that is within that
percentage of the fastest, so it won't spend $300 for 1% more fps.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .tiers import SSD_TIER_VALUE, Catalog, TierData, grade_value

RESOLUTIONS = {1080: 0, 1440: 1, 2160: 2}
PLATFORM_LABELS = {"AM5": "AM5", "AM4": "AM4", "LGA1700": "LGA1700", "LGA1851": "LGA1851"}


@dataclass
class BuildRequest:
    budget: float
    ram_gb: int = 32
    storage_gb: int = 1000
    form_factor: str = "atx"          # atx | matx | itx
    case_color: str = "any"           # any | black | white
    case_style: str = "any"           # any | airflow | showcase | quiet | compact
    case_id: str | None = None        # pin a specific curated case
    extra_fans: int = 0
    premium_fans: bool = False
    wifi: bool = False
    gpu_vendor: str = "any"           # any | nvidia | amd | intel
    cpu_vendor: str = "any"           # any | amd | intel
    platforms: list[str] = field(default_factory=lambda: ["AM5", "AM4", "LGA1700", "LGA1851"])
    resolution: int = 1440
    rt_weight: float = 0.2            # 0..1 share of ray tracing in the GPU score
    nvidia_bonus: float = 0.0         # percent added to NVIDIA GPU scores (DLSS etc.)
    value_tolerance: float = 2.0      # percent of fps you'd give up to save money
    alternatives: int = 6
    pin_cpu: str | None = None        # tier id, e.g. "r9800x3d", to force a CPU
    pin_gpu: str | None = None        # tier id, e.g. "rtx5070ti", to force a GPU

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BuildRequest":
        known = {f for f in cls.__dataclass_fields__}
        clean = {k: v for k, v in data.items() if k in known and v is not None}
        req = cls(**clean)
        req.budget = float(req.budget)
        req.ram_gb = int(req.ram_gb)
        req.storage_gb = int(req.storage_gb)
        req.extra_fans = max(0, int(req.extra_fans))
        req.resolution = int(req.resolution)
        if req.resolution not in RESOLUTIONS:
            req.resolution = 1440
        req.rt_weight = min(1.0, max(0.0, float(req.rt_weight)))
        req.nvidia_bonus = float(req.nvidia_bonus)
        req.value_tolerance = min(25.0, max(0.0, float(req.value_tolerance)))
        req.case_id = req.case_id or None
        req.pin_cpu = req.pin_cpu or None
        req.pin_gpu = req.pin_gpu or None
        return req


class GenerateError(ValueError):
    pass


# ------------------------------------------------------------------ scoring


def gpu_score(entry: dict, req: BuildRequest) -> float:
    idx = RESOLUTIONS[req.resolution]
    raster = entry["raster"][idx]
    rt_1440 = entry.get("rt", raster)
    rt = rt_1440 * (entry["raster"][idx] / entry["raster"][1]) if entry["raster"][1] else rt_1440
    score = raster * (1 - req.rt_weight) + rt * req.rt_weight
    if entry["vendor"] == "nvidia" and req.nvidia_bonus:
        score *= 1 + req.nvidia_bonus / 100
    return score


def estimate_fps(gpu_entry: dict, cpu_entry: dict, req: BuildRequest, model: dict) -> dict:
    gpu_fps = gpu_score(gpu_entry, req) / 100 * model["gpu_top_fps"][req.resolution]
    cpu_fps = cpu_entry["gaming"] / 100 * model["cpu_top_fps"]
    p = model.get("sharpness", 4)
    fps = (gpu_fps ** -p + cpu_fps ** -p) ** (-1 / p)
    return {"fps": fps, "gpu_fps": gpu_fps, "cpu_fps": cpu_fps}


def build_tier(gpu_entry: dict, rules: dict) -> str:
    score = gpu_entry["raster"][1]
    if score >= rules["build_tiers"]["high"]:
        return "high"
    if score >= rules["build_tiers"]["mid"]:
        return "mid"
    return "low"


def psu_size_needed(cpu_power: float, gpu_power: float, rules: dict) -> int:
    sizing = rules["psu_sizing"]
    raw = (cpu_power + gpu_power + sizing["rest_of_system_w"]) * sizing["headroom"]
    raw = max(raw, sizing.get("min_w", 0))
    for size in sizing["sizes"]:
        if raw <= size * 1.02:
            return size
    return sizing["sizes"][-1]


# ------------------------------------------------------------------ pickers


def _prefer_color(options: list[dict], color: str, max_premium: float = 0.12) -> dict | None:
    """Cheapest option, unless one in the wanted colour costs at most a little more."""
    if not options:
        return None
    cheapest = min(options, key=lambda o: o["price"])
    if color in ("any", None):
        return cheapest
    matching = [o for o in options if o.get("color") == color]
    if not matching:
        return cheapest
    best = min(matching, key=lambda o: o["price"])
    if best["price"] <= cheapest["price"] * (1 + max_premium) or best["price"] - cheapest["price"] <= 10:
        return best
    return cheapest


class Picker:
    """Cached cheapest-part lookups for one catalog + request."""

    def __init__(self, catalog: Catalog, tiers: TierData, req: BuildRequest):
        self.cat = catalog
        self.tiers = tiers
        self.rules = tiers.rules
        self.req = req
        self._cache: dict[tuple, Any] = {}

    def _cached(self, key: tuple, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def board(self, socket: str, memory: str | None, sizes: tuple[str, ...], heavy: bool) -> dict | None:
        def find():
            mb_rules = self.rules["motherboard"]["chipsets"].get(socket)
            if not mb_rules:
                return None
            allowed = set(mb_rules["heavy" if heavy else "normal"])
            options = [
                b for b in self.cat.boards
                if b["socket"] == socket
                and b["chipset"] in allowed
                and b["spec"]["form_factor"] in sizes
                and (memory is None or b["memory"] == memory)
                and (b["wifi"] or not self.req.wifi)
                and (b["spec"].get("memory_slots") or 2) >= 2
            ]
            return min(options, key=lambda b: b["price"]) if options else None
        return self._cached(("board", socket, memory, sizes, heavy), find)

    def ram(self, ddr: str, tier: str) -> tuple[dict | None, str | None]:
        """Cheapest kit meeting the tier's speed rule; relaxes the rule if nothing matches."""
        def find():
            ladder = ["high", "mid", "low"]
            start = ladder.index(tier)
            for t in ladder[start:]:
                rule = self.rules["memory"][ddr][t]
                options = [
                    m for m in self.cat.memory
                    if m["spec"]["ddr"] == ddr
                    and m["spec"]["total_gb"] == self.req.ram_gb
                    and m["spec"]["speed"] >= rule["min_speed"]
                    and (m["spec"]["cas"] or 99) <= rule["max_cas"]
                ]
                if options:
                    pick = _prefer_color([dict(o, color=_color(o)) for o in options], self.req.case_color)
                    note = None if t == tier else f"no {tier}-tier kit in stock, used {t}-tier speed rule"
                    return pick, note
            options = [m for m in self.cat.memory if m["spec"]["ddr"] == ddr and m["spec"]["total_gb"] == self.req.ram_gb]
            if options:
                return min(options, key=lambda m: m["price"]), "no kit met the speed rules; picked the cheapest kit"
            return None, None
        return self._cached(("ram", ddr, tier), find)

    def cooler(self, cpu_power: float, socket: str, case: dict) -> tuple[dict | None, str | None]:
        def find():
            need = cpu_power * 0.9
            fits = []
            for c in self.cat.coolers:
                info = c["cooler"]
                if socket not in info.get("sockets", []):
                    continue
                if info["type"] == "air" and info["height_mm"] > case["case"]["cooler_mm"]:
                    continue
                if info["type"] == "aio" and info["rad"] > case["case"].get("rad", 0):
                    continue
                fits.append(c)
            strong = [c for c in fits if c["cooler"]["capacity_w"] >= need]
            if strong:
                return _prefer_color(strong, self.req.case_color), None
            if fits:
                best = max(fits, key=lambda c: (c["cooler"]["capacity_w"], -c["price"]))
                return best, f"no listed cooler is rated for {int(cpu_power)} W in this case; picked the strongest that fits"
            return None, None
        return self._cached(("cooler", round(cpu_power), socket, case["pcpp_id"]), find)

    def gpu_options(self, case: dict) -> list[dict]:
        """Cheapest card per GPU model that fits the case."""
        def find():
            limit = case["case"]["gpu_mm"]
            best: dict[str, dict] = {}
            for g in self.cat.gpus:
                if self.req.gpu_vendor != "any" and g["tier"]["vendor"] != self.req.gpu_vendor:
                    continue
                if self.req.pin_gpu and g["tier"]["id"] != self.req.pin_gpu:
                    continue
                length = g["spec"].get("length")
                if length and length > limit:
                    continue
                key = g["tier"]["id"]
                if key not in best or g["price"] < best[key]["price"]:
                    best[key] = g
            return list(best.values())
        return self._cached(("gpus", case["pcpp_id"]), find)

    def cpu_options(self) -> list[dict]:
        def find():
            best: dict[str, dict] = {}
            for c in self.cat.cpus:
                t = c["tier"]
                if self.req.cpu_vendor != "any" and t["vendor"] != self.req.cpu_vendor:
                    continue
                if t["socket"] not in self.req.platforms:
                    continue
                if self.req.pin_cpu and t["id"] != self.req.pin_cpu:
                    continue
                if t["id"] not in best or c["price"] < best[t["id"]]["price"]:
                    best[t["id"]] = c
            return list(best.values())
        return self._cached(("cpus",), find)

    def ssd(self, tier: str) -> dict | None:
        def find():
            allowed = self.rules["ssd_tiers"][tier]
            want = self.req.storage_gb
            options = [
                s for s in self.cat.ssds
                if s["tier"] in allowed and want <= s["spec"]["capacity_gb"] <= max(want * 2, want + 1000)
            ]
            if not options:
                return None
            # smallest capacity that satisfies the request, then cheapest
            smallest = min(s["spec"]["capacity_gb"] for s in options)
            options = [s for s in options if s["spec"]["capacity_gb"] == smallest]
            return min(options, key=lambda s: (s["price"], -SSD_TIER_VALUE[s["tier"]]))
        return self._cached(("ssd", tier), find)

    def psu(self, watts: int, tier: str, form: str = "ATX") -> dict | None:
        def find():
            min_grade = grade_value(self.rules["psu_min_grade"][tier])
            options = [
                p for p in self.cat.psus
                if p["grade_value"] >= min_grade
                and (p["spec"]["wattage"] or 0) >= watts
                and p["spec"]["form"].upper().startswith(form)
            ]
            return min(options, key=lambda p: (p["price"], -p["grade_value"])) if options else None
        return self._cached(("psu", watts, tier, form), find)

    def fans(self) -> tuple[dict | None, int]:
        def find():
            n = self.req.extra_fans
            if n <= 0:
                return None, 0
            best = None
            for f in self.cat.fans:
                info = f["fan"]
                if info.get("premium") and not self.req.premium_fans:
                    continue
                if self.req.premium_fans and not info.get("premium"):
                    continue
                packs = math.ceil(n / info["count"])
                cost = packs * f["price"]
                if best is None or cost < best[2]:
                    best = (f, packs, cost)
            if best is None:
                return None, 0
            return best[0], best[1]
        return self._cached(("fans",), find)


def _color(item: dict) -> str:
    from .tiers import color_family
    return color_family(item["spec"].get("color"))


# ------------------------------------------------------------------ generate


BOARD_SIZES = {"atx": ("atx", "matx"), "matx": ("matx",), "itx": ("itx",)}


def candidate_cases(catalog: Catalog, req: BuildRequest) -> list[dict]:
    options = []
    for c in catalog.cases:
        info = c["case"]
        if req.case_id and info["id"] != req.case_id:
            continue
        if not req.case_id:
            if info["size"] != req.form_factor:
                continue
            if req.case_style != "any" and info["style"] != req.case_style:
                continue
        if req.case_color != "any" and c["color"] != req.case_color:
            continue
        options.append(c)
    # cheapest listing per curated case, then the cheapest few cases
    best: dict[str, dict] = {}
    for c in options:
        key = c["case"]["id"]
        if key not in best or c["price"] < best[key]["price"]:
            best[key] = c
    return sorted(best.values(), key=lambda c: c["price"])[:6]


def generate(catalog: Catalog, tiers: TierData, req: BuildRequest) -> dict:
    rules = tiers.rules
    model = rules["perf_model"]
    picker = Picker(catalog, tiers, req)

    cases = candidate_cases(catalog, req)
    if not cases:
        raise GenerateError("No case matches those preferences in the current price data. Loosen the case filters.")
    cpus = picker.cpu_options()
    if not cpus:
        raise GenerateError("No priced CPUs match your platform and brand filters.")
    fan_pick, fan_packs = picker.fans()
    fan_cost = fan_pick["price"] * fan_packs if fan_pick else 0.0
    heavy_w = rules["motherboard"]["heavy_cpu_w"]

    builds: list[dict] = []
    cheapest_seen = math.inf
    for case in cases:
        sizes = BOARD_SIZES[case["case"]["size"]]
        gpus = picker.gpu_options(case)
        for cpu in cpus:
            ct = cpu["tier"]
            heavy = ct["power"] > heavy_w
            mems = ["ddr5", "ddr4"] if ct["mem"] == "either" else [ct["mem"]]
            cooler, cooler_note = picker.cooler(ct["power"], ct["socket"], case)
            if cooler is None:
                continue
            for gpu in gpus:
                gt = gpu["tier"]
                tier = build_tier(gt, rules)
                # cheapest memory flavour for this platform
                plat = None
                for mem in mems:
                    board = picker.board(ct["socket"], mem, sizes, heavy)
                    ram, ram_note = picker.ram(mem, tier)
                    if board is None or ram is None:
                        continue
                    cost = board["price"] + ram["price"]
                    if plat is None or cost < plat[0]:
                        plat = (cost, board, ram, ram_note)
                if plat is None:
                    continue
                ssd = picker.ssd(tier)
                watts = psu_size_needed(ct["power"], gt["power"], rules)
                psu = picker.psu(watts, tier)
                if ssd is None or psu is None:
                    continue
                total = (cpu["price"] + plat[0] + cooler["price"] + gpu["price"] + ssd["price"]
                         + psu["price"] + case["price"] + fan_cost)
                cheapest_seen = min(cheapest_seen, total)
                if total > req.budget:
                    continue
                perf = estimate_fps(gt, ct, req, model)
                builds.append({
                    "total": total, "perf": perf, "tier": tier, "case": case, "cpu": cpu, "gpu": gpu,
                    "board": plat[1], "ram": plat[2], "cooler": cooler, "ssd": ssd, "psu": psu,
                    "psu_watts": watts, "notes": [n for n in (plat[3], cooler_note) if n],
                })

    if not builds:
        if math.isfinite(cheapest_seen):
            raise GenerateError(
                f"Nothing fits a ${req.budget:,.0f} budget with these settings. "
                f"The cheapest complete build found costs ${cheapest_seen:,.0f}."
            )
        raise GenerateError(
            "Couldn't assemble any complete build. Some part category is probably missing "
            "price data (check the status page) or your filters exclude everything."
        )

    best_fps = max(b["perf"]["fps"] for b in builds)
    floor = best_fps * (1 - req.value_tolerance / 100)
    eligible = [b for b in builds if b["perf"]["fps"] >= floor]
    chosen = min(eligible, key=lambda b: (b["total"], -b["perf"]["fps"]))

    # alternatives: best build for each distinct (cpu, gpu) pair, fastest first
    seen = set()
    alternatives = []
    for b in sorted(builds, key=lambda b: (-b["perf"]["fps"], b["total"])):
        key = (b["cpu"]["tier"]["id"], b["gpu"]["tier"]["id"])
        if key in seen:
            continue
        seen.add(key)
        if b is chosen:
            continue
        alternatives.append(b)
        if len(alternatives) >= req.alternatives:
            break

    return {
        "build": describe(chosen, req, fan_pick, fan_packs, best_fps),
        "alternatives": [summary(b, best_fps) for b in alternatives],
        "considered": len(builds),
    }


# ------------------------------------------------------------------ output


def _line(role: str, part: dict, note: str, qty: int = 1, **extra) -> dict:
    out = {
        "role": role,
        "name": part["name"],
        "price": round(part["price"] * qty, 2),
        "unit_price": round(part["price"], 2),
        "qty": qty,
        "url": part["url"],
        "pcpp_id": part["pcpp_id"],
        "source": part.get("source", "scrape"),
        "note": note,
    }
    out.update(extra)
    return out


def describe(b: dict, req: BuildRequest, fan_pick: dict | None, fan_packs: int, best_fps: float) -> dict:
    ct, gt = b["cpu"]["tier"], b["gpu"]["tier"]
    ram = b["ram"]["spec"]
    ssd = b["ssd"]
    case_info = b["case"]["case"]
    perf = b["perf"]
    limit = "GPU" if perf["gpu_fps"] < perf["cpu_fps"] else "CPU"
    gpu_len = b["gpu"]["spec"].get("length")

    lines = [
        _line("CPU", b["cpu"], f"{ct['gaming']:.0f}/100 gaming score, {ct['socket']}, {ct['power']} W max"),
        _line("CPU Cooler", b["cooler"], f"rated ~{b['cooler']['cooler']['capacity_w']} W sustained"),
        _line("Motherboard", b["board"], f"{b['board']['chipset']}, {b['board']['spec']['form_factor'].upper()}"
              + (", Wi-Fi" if b["board"]["wifi"] else "")),
        _line("Memory", b["ram"], f"{ram['total_gb']} GB {ram['ddr'].upper()}-{ram['speed']} CL{ram['cas']}"),
        _line("Storage", ssd, f"tier {ssd['tier']} ({ssd.get('tier_why') or 'Manifest SSD rules'}), {ssd['spec']['capacity_gb'] // 1000 if ssd['spec']['capacity_gb'] >= 1000 else ssd['spec']['capacity_gb']}"
              + (" TB" if ssd['spec']['capacity_gb'] >= 1000 else " GB") + f", {ssd['spec']['interface']}"),
        _line("Video Card", b["gpu"], f"{gt['chipset']}: {gt['raster'][RESOLUTIONS[req.resolution]]:.0f}/100 raster at {req.resolution}p"
              + (f", {gpu_len} mm" if gpu_len else "")),
        _line("Case", b["case"], f"{case_info['style']}, GPU up to {case_info['gpu_mm']} mm, {case_info['fans']} fans included"),
        _line("Power Supply", b["psu"], f"SPL tier {b['psu']['grade']}, {b['psu']['spec']['wattage']} W "
              f"(needs {b['psu_watts']} W), {b['psu']['spec']['efficiency'] or ''}".rstrip(", ")),
    ]
    if fan_pick:
        count = fan_pick["fan"]["count"] * fan_packs
        lines.append(_line("Case Fans", fan_pick, f"{count} extra fans", qty=fan_packs))

    total = sum(l["price"] for l in lines)
    notes = list(b["notes"])
    if any(l["source"] == "demo" for l in lines):
        notes.append("Prices are DEMO data, not live PCPartPicker prices. Run a scrape for real numbers.")
    if not gpu_len:
        notes.append("This card's length isn't listed; check it fits the case.")

    return {
        "parts": lines,
        "total": round(total, 2),
        "tier": b["tier"],
        "fps": round(perf["fps"]),
        "gpu_fps": round(perf["gpu_fps"]),
        "cpu_fps": round(perf["cpu_fps"]),
        "limited_by": limit,
        "best_possible_fps": round(best_fps),
        "resolution": req.resolution,
        "notes": notes,
        "balance": balance_text(perf, req),
    }


def balance_text(perf: dict, req: BuildRequest) -> str:
    g, c = perf["gpu_fps"], perf["cpu_fps"]
    ratio = g / c
    if ratio < 0.75:
        return (f"GPU-bound at {req.resolution}p: the CPU could drive ~{c:.0f} fps but the GPU tops out near {g:.0f}. "
                "That's the right way round; money went where it shows.")
    if ratio > 1.15:
        return (f"CPU-bound at {req.resolution}p: the GPU could reach ~{g:.0f} fps but the CPU holds it near {c:.0f}. "
                "Normal at 1080p high refresh; at higher resolutions a cheaper GPU may make sense.")
    return f"Well balanced at {req.resolution}p: GPU ~{g:.0f} fps vs CPU ~{c:.0f} fps."


def summary(b: dict, best_fps: float) -> dict:
    return {
        "cpu": b["cpu"]["name"],
        "gpu": b["gpu"]["tier"]["chipset"] + (f" {b['gpu']['tier']['vram']}GB" if b["gpu"]["tier"].get("vram") else ""),
        "total": round(b["total"], 2),
        "fps": round(b["perf"]["fps"]),
        "relative": round(b["perf"]["fps"] / best_fps * 100, 1),
        "case": b["case"]["case"]["name"],
        "cpu_id": b["cpu"]["tier"]["id"],
        "gpu_id": b["gpu"]["tier"]["id"],
    }
