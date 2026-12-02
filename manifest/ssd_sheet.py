"""SSD tiers from NewMaxx's SSD spreadsheets.

Manifest downloads each configured Google Sheet as CSV (the first tab),
caches it under the data directory, and matches PCPartPicker drive names
against the Brand and Model columns. The sheet's category becomes Manifest's
SSD tier. Sheets are checked in order, so the current spreadsheet wins over
the archived one. Drives no sheet covers fall back to manifest/data/ssds.yaml.

Two layouts are understood:
  * the current sheet (header "Brand, Model, Interface, ..., Category, ...")
  * the archived sheet (header "Brand, Model, ..., Categories, ...")
The header row is found by looking for "Brand" and "Model", so banner rows
above it are skipped.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("manifest.ssd_sheet")

# Sheet category -> Manifest SSD tier (S best, D never picked).
CATEGORY_TIERS = {
    # current spreadsheet
    "gen5 flagship": "S",
    "flagship": "A",
    "gen5 mid-grade": "A",
    "mid-grade": "B",
    "entry-level": "C",
    "trash": "D",
    # archived spreadsheet
    "high-end nvme": "A",
    "mid-range nvme": "B",
    "entry-level nvme": "C",
    "garbage": "D",
}

BRAND_ALIASES = {
    "wd": ["western digital", "wd", "sandisk"],
    "western digital": ["western digital", "wd", "sandisk"],
    "sandisk": ["sandisk", "western digital"],
    "teamgroup": ["teamgroup", "team group", "team"],
    "team group": ["teamgroup", "team group", "team"],
    "sk hynix": ["sk hynix", "hynix", "sk"],
    "hynix": ["sk hynix", "hynix"],
    "pny": ["pny"],
}

TOKEN_RE = re.compile(r"[a-z0-9]+")

# A sheet model followed by one of these words in the product name is a
# different drive ("A440" vs "A440 Lite", "990 EVO" vs "990 EVO Plus").
VARIANT_WORDS = {"lite", "plus", "pro", "max", "elite", "core", "xt", "evo", "se", "g5", "gen5",
                 "ultra", "mini", "micro", "blade", "storm", "q", "l", "s", "m", "r2"}


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower().replace("_", " "))


def sheet_id(ref: str) -> str:
    m = re.search(r"/d/([A-Za-z0-9_-]{20,})", ref)
    return m.group(1) if m else ref.strip()


def export_url(ref: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sheet_id(ref)}/export?format=csv"


@dataclass
class SheetEntry:
    brand: str
    model: str
    category: str
    tier: str
    model_tokens: tuple[str, ...]
    brand_names: tuple[tuple[str, ...], ...]
    nand: str
    dram: str
    interface: str
    notes: str
    sheet: str


def _find(header: list[str], *needles: str, exclude: str | None = None) -> int | None:
    for i, h in enumerate(header):
        low = h.strip().lower()
        if all(n in low for n in needles) and not (exclude and exclude in low):
            return i
    return None


def _model_variants(model: str) -> list[list[str]]:
    """'Legend 960/Max' -> [legend 960], [legend 960 max]; 'SU630/SU635' -> [su630], [su635]."""
    parts = [p.strip() for p in model.split("/") if p.strip()]
    if not parts:
        return []
    first = tokens(parts[0])
    out = [first]
    for alt in parts[1:]:
        alt_tokens = tokens(alt)
        if len(alt_tokens) == 1 and len(first) >= 2 and not re.search(r"\d", alt_tokens[0]):
            out.append(first + alt_tokens)        # suffix like "Max", "Pro"
        elif alt_tokens:
            out.append(alt_tokens)
    return [v for v in out if v]


def parse_sheet(text: str, label: str) -> list[SheetEntry]:
    rows = list(csv.reader(io.StringIO(text)))
    header_idx = None
    for i, row in enumerate(rows[:30]):
        low = [c.strip().lower() for c in row]
        if "brand" in low and "model" in low:
            header_idx = i
            break
    if header_idx is None:
        raise ValueError(f"{label}: no header row with Brand and Model")
    header = rows[header_idx]
    col_brand = _find(header, "brand", exclude="nand")
    col_model = _find(header, "model")
    col_cat = _find(header, "categor")
    if col_brand is None or col_model is None or col_cat is None:
        raise ValueError(f"{label}: missing Brand, Model or Category column")
    col_nand = _find(header, "nand", "type")
    if col_nand is None:
        col_nand = next((i for i, h in enumerate(header) if h.strip().lower() == "nand"), None)
    col_dram = _find(header, "dram")
    col_iface = _find(header, "interface")
    col_notes = _find(header, "notes")

    def cell(row, idx):
        return row[idx].strip() if idx is not None and idx < len(row) else ""

    entries = []
    last_brand = ""
    for row in rows[header_idx + 1:]:
        brand = cell(row, col_brand) or last_brand
        model = cell(row, col_model)
        if not model:
            continue
        last_brand = brand
        category = cell(row, col_cat)
        tier = CATEGORY_TIERS.get(category.lower())
        if not tier:
            continue  # uncategorised or a SATA/USB category
        iface = cell(row, col_iface)
        if iface and not re.search(r"pcie|nvme", iface, re.I):
            continue
        b = brand.lower().strip()
        names = BRAND_ALIASES.get(b, [b])
        for variant in _model_variants(model):
            entries.append(SheetEntry(
                brand=brand, model=model, category=category, tier=tier,
                model_tokens=tuple(variant),
                brand_names=tuple(tuple(tokens(n)) for n in names),
                nand=cell(row, col_nand), dram=cell(row, col_dram), interface=iface,
                notes=cell(row, col_notes), sheet=label,
            ))
    return entries


def _contains(seq: list[str], sub: tuple[str, ...]) -> bool:
    """True if sub appears in seq and isn't immediately followed by a variant word."""
    n = len(sub)
    for i in range(len(seq) - n + 1):
        if tuple(seq[i:i + n]) == sub:
            nxt = seq[i + n] if i + n < len(seq) else None
            if nxt not in VARIANT_WORDS:
                return True
    return False


class SheetTiers:
    """Ordered list of parsed sheets; first sheet with a match wins."""

    def __init__(self, sheets: list[tuple[str, list[SheetEntry]]]):
        self.sheets = sheets

    def __len__(self) -> int:
        return sum(len(e) for _, e in self.sheets)

    def match(self, product_name: str) -> SheetEntry | None:
        name_tokens = tokens(product_name)
        for _, entries in self.sheets:
            best = None
            for e in entries:
                brand_len = None
                for b in e.brand_names:
                    if tuple(name_tokens[:len(b)]) == b:
                        brand_len = len(b)
                        break
                if brand_len is None:
                    continue
                if not _contains(name_tokens[brand_len:], e.model_tokens):
                    continue
                if best is None or len(e.model_tokens) > len(best.model_tokens):
                    best = e
            if best:
                return best
        return None


# ---------------------------------------------------------------- fetching


def cache_path(data_dir: Path, ref: str) -> Path:
    return Path(data_dir) / "ssd-sheets" / f"{sheet_id(ref)}.csv"


def refresh(data_dir: Path, refs: list[str], max_age_s: float = 0, timeout: float = 30) -> dict[str, str]:
    """Download each sheet unless its cache is younger than max_age_s. Failures keep the cache."""
    results = {}
    for ref in refs:
        path = cache_path(data_dir, ref)
        if max_age_s and path.exists() and time.time() - path.stat().st_mtime < max_age_s:
            results[ref] = "cached"
            continue
        try:
            req = urllib.request.Request(export_url(ref), headers={"User-Agent": "Mozilla/5.0 (Manifest)"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                text = resp.read().decode("utf-8", errors="replace")
            parse_sheet(text, sheet_id(ref))  # refuse to cache something unparseable
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            results[ref] = "downloaded"
        except Exception as exc:
            log.warning("SSD sheet %s: download failed (%s)%s", sheet_id(ref), exc,
                        "; using cached copy" if path.exists() else "")
            results[ref] = f"failed: {exc}"
    return results


def load(data_dir: Path, refs: list[str]) -> tuple[SheetTiers, float]:
    """Parse cached sheets. Returns the matcher and the newest cache mtime (for cache keys)."""
    sheets = []
    newest = 0.0
    for ref in refs:
        path = cache_path(data_dir, ref)
        if not path.exists():
            continue
        try:
            entries = parse_sheet(path.read_text(encoding="utf-8"), sheet_id(ref))
            sheets.append((sheet_id(ref), entries))
            newest = max(newest, path.stat().st_mtime)
        except Exception as exc:
            log.warning("SSD sheet %s: cached copy unreadable (%s)", sheet_id(ref), exc)
    return SheetTiers(sheets), newest
