"""Glue between storage, tier data and the generator, with caching."""

from __future__ import annotations

import gzip
import json
import logging
import threading
import time
from pathlib import Path

from .config import CATEGORIES, Settings
from .db import Database
from .engine import BuildRequest, generate
from . import ssd_sheet
from .tiers import Catalog, TierData, build_catalog

log = logging.getLogger("manifest.service")

DEMO_FILE = Path(__file__).resolve().parent.parent / "demo" / "demo_products.json.gz"


class Service:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.db = Database(settings.db_path)
        self.db.mark_stale_runs()
        self._lock = threading.Lock()
        self._catalog: Catalog | None = None
        self._catalog_key: tuple | None = None
        self._tiers: TierData | None = None
        self._tiers_mtime: float = 0
        self.scrape_progress: dict = {"running": False, "message": "", "started": None}
        self.sheet_status: dict = {}

    # ---- SSD spreadsheets ----

    def refresh_ssd_sheets(self, max_age_s: float = 0) -> dict:
        self.sheet_status = ssd_sheet.refresh(self.settings.data_dir, self.settings.ssd_sheets, max_age_s)
        return self.sheet_status

    def refresh_ssd_sheets_background(self, max_age_s: float = 12 * 3600) -> None:
        threading.Thread(target=self.refresh_ssd_sheets, args=(max_age_s,), name="ssd-sheets", daemon=True).start()

    # ---- tier data (reloaded when the YAML files change) ----

    def tiers(self) -> TierData:
        directory = Path(self.settings.tier_dir)
        mtime = max(p.stat().st_mtime for p in directory.glob("*.yaml"))
        if self._tiers is None or mtime > self._tiers_mtime:
            self._tiers = TierData.load(directory)
            self._tiers_mtime = mtime
        return self._tiers

    def catalog(self) -> Catalog:
        tiers = self.tiers()
        sheets, sheets_mtime = ssd_sheet.load(self.settings.data_dir, self.settings.ssd_sheets)
        key = (self.db.data_version(), self._tiers_mtime, sheets_mtime)
        with self._lock:
            if self._catalog is None or key != self._catalog_key:
                started = time.time()
                products = {c: self.db.products(c) for c in CATEGORIES}
                self._catalog = build_catalog(tiers, products, sheets if len(sheets) else None)
                self._catalog_key = key
                log.info("catalog rebuilt in %.2fs", time.time() - started)
            return self._catalog

    # ---- actions ----

    def generate(self, payload: dict) -> dict:
        req = BuildRequest.from_dict(payload)
        result = generate(self.catalog(), self.tiers(), req)
        result["data"] = self.freshness()
        return result

    def freshness(self) -> dict:
        states = self.db.category_states()
        sources = {s["source"] for s in states.values()}
        oldest = min((s["updated_at"] for s in states.values()), default=None)
        return {"sources": sorted(sources), "oldest_update": oldest, "region": self.settings.region}

    def load_demo(self) -> dict:
        with gzip.open(DEMO_FILE, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        host = self.settings.pcpp_host
        counts = {}
        for category, items in data["categories"].items():
            rows = []
            for item in items:
                query = item["name"].replace(" ", "+")
                rows.append({**item, "url": f"{host}/search/?q={query}"})
            counts[category] = self.db.replace_category(category, rows, source="demo")
        return counts

    def status(self) -> dict:
        catalog = self.catalog()
        states = self.db.category_states()
        return {
            "region": self.settings.region,
            "pcpp_host": self.settings.pcpp_host,
            "categories": [
                {
                    "category": c,
                    **states.get(c, {"updated_at": None, "item_count": 0, "priced_count": 0, "source": None}),
                    "usable": catalog.counts.get(c, {}).get("usable", 0),
                }
                for c in CATEGORIES
            ],
            "runs": self.db.recent_runs(8),
            "scrape": self.scrape_progress,
            "schedule": self.settings.scrape_at if self.settings.scheduler_enabled else None,
            "ssd_sheets": self.ssd_sheet_info(),
        }

    def ssd_sheet_info(self) -> list[dict]:
        out = []
        for ref in self.settings.ssd_sheets:
            path = ssd_sheet.cache_path(self.settings.data_dir, ref)
            sid = ssd_sheet.sheet_id(ref)
            info = {"id": sid, "url": f"https://docs.google.com/spreadsheets/d/{sid}/",
                    "cached_at": path.stat().st_mtime if path.exists() else None,
                    "last_attempt": self.sheet_status.get(ref)}
            out.append(info)
        return out

    def unmatched(self) -> dict:
        return self.catalog().unmatched

    def cases(self) -> list[dict]:
        catalog = self.catalog()
        seen = {}
        for c in catalog.cases:
            info = c["case"]
            entry = seen.setdefault(info["id"], {"id": info["id"], "name": info["name"], "size": info["size"],
                                                 "style": info["style"], "min_price": c["price"], "colors": set()})
            entry["min_price"] = min(entry["min_price"], c["price"])
            entry["colors"].add(c["color"])
        out = []
        for e in sorted(seen.values(), key=lambda e: (e["size"], e["min_price"])):
            e["colors"] = sorted(e["colors"])
            out.append(e)
        return out
