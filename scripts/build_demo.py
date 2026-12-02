"""Build demo/demo_products.json.gz from the docyx/pc-part-dataset (MIT).

That dataset is a July 2025 PCPartPicker (US) snapshot. Manifest uses it only
so the web UI works before the first real scrape. Usage:

    git clone https://github.com/docyx/pc-part-dataset /tmp/pcpd
    python scripts/build_demo.py /tmp/pcpd/data/json
"""

import gzip
import hashlib
import json
import sys
from pathlib import Path


def fmt_num(v):
    if v is None:
        return None
    if isinstance(v, list):
        v = v[-1]
    return str(int(v)) if float(v).is_integer() else str(v)


def specs_for(cat, x):
    s = {}
    def put(label, value):
        if value is not None and value != "":
            s[label] = str(value)
    if cat == "cpu":
        put("Core Count", x.get("core_count"))
        put("TDP", f"{x['tdp']} W" if x.get("tdp") else None)
        put("Integrated Graphics", x.get("graphics") or "None")
    elif cat == "video-card":
        put("Chipset", x.get("chipset"))
        put("Memory", f"{fmt_num(x['memory'])} GB" if x.get("memory") else None)
        put("Length", f"{x['length']} mm" if x.get("length") else None)
        put("Color", x.get("color"))
    elif cat == "motherboard":
        put("Socket / CPU", x.get("socket"))
        put("Form Factor", x.get("form_factor"))
        put("Memory Max", f"{x['max_memory']} GB" if x.get("max_memory") else None)
        put("Memory Slots", x.get("memory_slots"))
        put("Color", x.get("color"))
    elif cat == "memory":
        sp, mod = x.get("speed"), x.get("modules")
        if sp:
            put("Speed", f"DDR{sp[0]}-{sp[1]}")
        if mod:
            put("Modules", f"{mod[0]} x {mod[1]}GB")
        put("CAS Latency", x.get("cas_latency"))
        put("Color", x.get("color"))
    elif cat == "internal-hard-drive":
        cap = x.get("capacity")
        if cap:
            put("Capacity", f"{cap/1000:g} TB" if cap >= 1000 else f"{cap:g} GB")
        put("Type", x.get("type"))
        put("Form Factor", x.get("form_factor"))
        put("Interface", x.get("interface"))
    elif cat == "case":
        put("Type", x.get("type"))
        put("Color", x.get("color"))
        put("Side Panel", x.get("side_panel"))
    elif cat == "power-supply":
        eff = x.get("efficiency")
        put("Type", x.get("type"))
        put("Efficiency Rating", "80+" if eff == "plus" else f"80+ {str(eff).title()}" if eff else None)
        put("Wattage", f"{x['wattage']} W" if x.get("wattage") else None)
        put("Modular", {True: "Full", False: "No"}.get(x.get("modular"), x.get("modular")))
        put("Color", x.get("color"))
    elif cat == "cpu-cooler":
        put("Color", x.get("color"))
        put("Radiator Size", f"{x['size']} mm" if x.get("size") else None)
    elif cat == "case-fan":
        put("Size", f"{x['size']} mm" if x.get("size") else None)
        put("Color", x.get("color"))
        put("PWM", "Yes" if x.get("pwm") else "No")
    return s


def keep(cat, x):
    if not x.get("price"):
        return False
    if cat == "memory":
        return bool(x.get("modules")) and x["modules"][0] == 2
    if cat == "internal-hard-drive":
        return x.get("type") == "SSD" and str(x.get("form_factor", "")).startswith("M.2")
    return True


def main(src):
    src = Path(src)
    out = {}
    for cat in ["cpu", "video-card", "motherboard", "memory", "internal-hard-drive",
                "power-supply", "case", "cpu-cooler", "case-fan"]:
        rows = json.loads((src / f"{cat}.json").read_text())
        items = []
        for x in rows:
            if not keep(cat, x):
                continue
            specs = specs_for(cat, x)
            digest = hashlib.sha1(json.dumps([cat, x], sort_keys=True).encode()).hexdigest()[:10]
            items.append({"pcpp_id": f"demo-{digest}", "name": x["name"], "price": x["price"], "specs": specs})
        out[cat] = items
        print(cat, len(items))
    target = Path(__file__).resolve().parent.parent / "demo" / "demo_products.json.gz"
    with gzip.open(target, "wt", encoding="utf-8") as fh:
        json.dump({"note": "July 2025 PCPartPicker US snapshot from docyx/pc-part-dataset (MIT). Demo only.",
                   "categories": out}, fh)
    print("wrote", target, target.stat().st_size, "bytes")


if __name__ == "__main__":
    main(sys.argv[1])
