"""Load the tier lists and match scraped products against them.

``build_catalog`` turns the raw product table into typed, tier-annotated
candidates for each part role. Products that should be rankable (CPUs,
GPUs, PSUs, SSDs) but match no tier entry are collected in ``unmatched`` so
the tier files can be extended.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .normalize import normalize

GRADE_ORDER = ["F", "E", "D-", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"]
GRADE_VALUE = {g: i for i, g in enumerate(GRADE_ORDER)}
SSD_TIER_VALUE = {"D": 0, "C": 1, "B": 2, "A": 3, "S": 4}


def grade_value(grade: str) -> int:
    return GRADE_VALUE.get(grade.strip().upper(), -1)


@dataclass
class TierData:
    gpus: list[dict]
    cpus: list[dict]
    psu_rules: list[dict]
    ssd_rules: list[dict]
    cases: list[dict]
    coolers: list[dict]
    fans: list[dict]
    rules: dict

    @classmethod
    def load(cls, directory: Path) -> "TierData":
        def read(name: str) -> Any:
            with open(Path(directory) / name, encoding="utf-8") as fh:
                return yaml.safe_load(fh)

        data = cls(
            gpus=read("gpus.yaml")["gpus"],
            cpus=read("cpus.yaml")["cpus"],
            psu_rules=read("psus.yaml")["rules"],
            ssd_rules=read("ssds.yaml")["rules"],
            cases=read("cases.yaml")["cases"],
            coolers=read("coolers.yaml")["coolers"],
            fans=read("fans.yaml")["fans"],
            rules=read("rules.yaml"),
        )
        for group in (data.psu_rules, data.ssd_rules, data.cases, data.coolers, data.fans):
            for item in group:
                item["_re"] = re.compile(item["match"], re.I)
                if item.get("exclude"):
                    item["_ex"] = re.compile(item["exclude"], re.I)
        data._gpu_index = {}
        for g in data.gpus:
            data._gpu_index.setdefault(norm_chipset(g["chipset"]), []).append(g)
        data._cpu_index = {f"{c['vendor']}:{str(m).lower()}": c for c in data.cpus for m in c["models"]}
        return data

    # ---- matchers ----

    def match_gpu(self, chipset: str, vram: int | None) -> dict | None:
        options = self._gpu_index.get(norm_chipset(chipset))
        if not options:
            return None
        for g in options:
            if g.get("vram") is None or g.get("vram") == vram:
                return g
        return None

    def match_cpu(self, name: str) -> dict | None:
        token = cpu_token(name)
        return self._cpu_index.get(token) if token else None

    def match_psu(self, name: str, wattage: int | None, efficiency: str | None) -> dict | None:
        for rule in self.psu_rules:
            if not rule["_re"].search(name):
                continue
            if rule.get("_ex") and rule["_ex"].search(name):
                continue
            if rule.get("min_w") and (wattage is None or wattage < rule["min_w"]):
                continue
            if rule.get("max_w") and (wattage is None or wattage > rule["max_w"]):
                continue
            if rule.get("eff") and efficiency not in rule["eff"]:
                continue
            return rule
        return None

    def match_ssd(self, name: str) -> dict | None:
        for rule in self.ssd_rules:
            if rule["_re"].search(name) and not (rule.get("_ex") and rule["_ex"].search(name)):
                return rule
        return None

    def match_curated(self, items: list[dict], name: str) -> dict | None:
        for item in items:
            if item["_re"].search(name) and not (item.get("_ex") and item["_ex"].search(name)):
                return item
        return None


# ---------------------------------------------------------------- helpers


def norm_chipset(text: str) -> str:
    t = (text or "").lower().strip()
    t = re.sub(r"^(nvidia|amd|intel)\s+", "", t)
    t = re.sub(r"\blhr\b", "", t)
    t = re.sub(r"\s*\d+\s*gb\b", "", t)
    return " ".join(t.split())


def cpu_token(name: str) -> str | None:
    n = name.lower()
    m = re.search(r"ryzen\s+\d\s+(?:pro\s+)?(\d{4}[a-z0-9]*)", n)
    if m:
        return "amd:" + m.group(1)
    m = re.search(r"core\s+ultra\s+\d\s+(\d{3}[a-z]*)(\s+plus)?", n)
    if m:
        return "intel:" + m.group(1) + ("plus" if m.group(2) else "")
    m = re.search(r"\bi\d-(\d{4,5}[a-z]*)", n)
    if m:
        return "intel:" + m.group(1)
    return None


MODERN_CPU_RE = re.compile(r"ryzen \d (pro )?[5-9]\d{3}|core ultra|i\d-1[2-9]\d{3}", re.I)
MODERN_GPU_RE = re.compile(r"rtx [3-9]0\d0|rx [6-9]\d{3}|arc [a-z]\d{3}", re.I)

BOARD_CHIPSET_RE = re.compile(r"(?<![A-Z0-9])([ABHXZ]\d{3})(E)?(?:M|I)?(?![0-9])")
WIFI_RE = re.compile(r"wi-?fi|\bax\b|\bwifi\d?\b", re.I)


def board_chipset(name: str) -> str | None:
    m = BOARD_CHIPSET_RE.search(name.upper())
    if not m:
        return None
    return m.group(1) + (m.group(2) or "")


def board_memory(socket: str, name: str) -> str | None:
    if socket == "AM4":
        return "ddr4"
    if socket in ("AM5", "LGA1851"):
        return "ddr5"
    if socket == "LGA1700":
        return "ddr4" if re.search(r"DDR4|\bD4\b", name, re.I) else "ddr5"
    return None


def brand_of(name: str) -> str:
    return name.split()[0].lower() if name.split() else ""


def color_family(color: str | None) -> str:
    c = (color or "").lower()
    if c.startswith("white") or c.startswith("silver / white"):
        return "white"
    if c.startswith("black") or c.startswith("gray") or c.startswith("grey"):
        return "black"
    return c.split("/")[0].strip() or "unknown"


# ---------------------------------------------------------------- catalog


@dataclass
class Catalog:
    cpus: list[dict] = field(default_factory=list)
    gpus: list[dict] = field(default_factory=list)
    boards: list[dict] = field(default_factory=list)
    memory: list[dict] = field(default_factory=list)
    ssds: list[dict] = field(default_factory=list)
    psus: list[dict] = field(default_factory=list)
    cases: list[dict] = field(default_factory=list)
    coolers: list[dict] = field(default_factory=list)
    fans: list[dict] = field(default_factory=list)
    unmatched: dict[str, list[dict]] = field(default_factory=dict)
    counts: dict[str, dict] = field(default_factory=dict)


def _part(product: dict, **extra) -> dict:
    out = {
        "pcpp_id": product["pcpp_id"],
        "name": product["name"],
        "url": product["url"],
        "price": float(product["price"]),
        "source": product.get("source", "scrape"),
    }
    out.update(extra)
    return out


def _note_unmatched(bucket: dict, key: str, product: dict) -> None:
    entry = bucket.setdefault(key, {"key": key, "count": 0, "min_price": None, "example": product["name"]})
    entry["count"] += 1
    price = product["price"]
    if entry["min_price"] is None or price < entry["min_price"]:
        entry["min_price"] = price


def build_catalog(tiers: TierData, products_by_category: dict[str, list[dict]], ssd_sheet=None) -> Catalog:
    cat = Catalog()
    rules = tiers.rules
    brands = set(b.lower() for b in rules["motherboard"]["brands"])
    blocked = set(b.lower() for b in rules.get("blocked_brands", []))
    avoid = [p.upper() for p in rules["motherboard"].get("avoid_patterns", [])]
    unmatched: dict[str, dict[str, dict]] = {"cpu": {}, "video-card": {}, "power-supply": {}, "internal-hard-drive": {}}

    for category, products in products_by_category.items():
        matched = 0
        for p in products:
            if not p.get("price"):
                continue
            if brand_of(p["name"]) in blocked:
                continue
            spec = normalize(category, p.get("specs", {}))

            if category == "cpu":
                entry = tiers.match_cpu(p["name"])
                if entry:
                    cat.cpus.append(_part(p, tier=entry, spec=spec))
                    matched += 1
                elif MODERN_CPU_RE.search(p["name"]):
                    _note_unmatched(unmatched["cpu"], p["name"], p)

            elif category == "video-card":
                entry = tiers.match_gpu(spec["chipset"], spec["vram"])
                if entry:
                    cat.gpus.append(_part(p, tier=entry, spec=spec))
                    matched += 1
                elif spec["chipset"] and MODERN_GPU_RE.search(spec["chipset"]):
                    key = spec["chipset"]
                    if spec["vram"] and "gb" not in key.lower():
                        key += f" {spec['vram']}GB"
                    _note_unmatched(unmatched["video-card"], key, p)

            elif category == "motherboard":
                socket = spec["socket"]
                chipset = board_chipset(p["name"])
                upper = p["name"].upper()
                if brand_of(p["name"]) not in brands or not chipset or any(a in upper for a in avoid):
                    continue
                cat.boards.append(_part(
                    p, spec=spec, chipset=chipset, socket=socket,
                    memory=board_memory(socket, p["name"]), wifi=bool(WIFI_RE.search(p["name"])),
                ))
                matched += 1

            elif category == "memory":
                if spec["ddr"] in ("ddr4", "ddr5") and spec["sticks"] == 2 and spec["total_gb"] and spec["speed"]:
                    cat.memory.append(_part(p, spec=spec))
                    matched += 1

            elif category == "internal-hard-drive":
                if spec["kind"] != "SSD" or not spec["nvme"] or not spec["m2_2280"] or not spec["capacity_gb"]:
                    continue
                entry = ssd_sheet.match(p["name"]) if ssd_sheet is not None else None
                if entry:
                    tier, why = entry.tier, f"NewMaxx sheet: {entry.brand} {entry.model}, {entry.category}"
                    if entry.nand:
                        why += f", {entry.nand}"
                else:
                    rule = tiers.match_ssd(p["name"])
                    tier, why = (rule["tier"], "Manifest SSD rules") if rule else (None, None)
                if tier and tier != "D":
                    cat.ssds.append(_part(p, spec=spec, tier=tier, tier_why=why))
                    matched += 1
                elif tier is None:
                    _note_unmatched(unmatched["internal-hard-drive"], p["name"], p)

            elif category == "power-supply":
                rule = tiers.match_psu(p["name"], spec["wattage"], spec["efficiency"])
                if rule and spec["wattage"]:
                    cat.psus.append(_part(p, spec=spec, grade=rule["tier"], grade_value=grade_value(rule["tier"])))
                    matched += 1
                elif not rule and spec["form"] in ("ATX", "SFX", "SFX-L"):
                    _note_unmatched(unmatched["power-supply"], p["name"], p)

            elif category == "case":
                entry = tiers.match_curated(tiers.cases, p["name"])
                if entry:
                    cat.cases.append(_part(p, spec=spec, case=entry, color=color_family(spec["color"])))
                    matched += 1

            elif category == "cpu-cooler":
                entry = tiers.match_curated(tiers.coolers, p["name"])
                if entry:
                    if entry.get("size_spec") and spec.get("radiator") not in (None, entry["size_spec"]):
                        continue
                    if entry.get("size_spec") and spec.get("radiator") is None and str(entry["size_spec"]) not in p["name"]:
                        continue
                    cat.coolers.append(_part(p, spec=spec, cooler=entry, color=color_family(spec["color"])))
                    matched += 1

            elif category == "case-fan":
                entry = tiers.match_curated(tiers.fans, p["name"])
                if entry:
                    cat.fans.append(_part(p, spec=spec, fan=entry, color=color_family(spec["color"])))
                    matched += 1

        cat.counts[category] = {"priced": sum(1 for p in products if p.get("price")), "usable": matched}

    cat.unmatched = {
        k: sorted(v.values(), key=lambda e: (-e["count"], e["key"]))
        for k, v in unmatched.items()
    }
    return cat
