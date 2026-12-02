"""Crawl PCPartPicker product lists into the database."""

from __future__ import annotations

import logging
import time
from typing import Callable

from ..config import Settings
from ..db import Database
from .browser import BlockedError, browser_page, goto, polite_sleep
from .parse import RawProduct, parse_page_count, parse_product_rows

log = logging.getLogger("manifest.crawl")

# A category crawl that returns fewer products than this is treated as a
# failure and the previous data is kept.
MIN_PRODUCTS = 20

# Stop paging once this many pages in a row have no prices, after prices
# have been seen. Unpriced products are useless to the generator.
EMPTY_PAGE_STOP = 4

FIRST_ROW_JS = """
() => {
  const a = document.querySelector('tr.tr__product td.td__name a[href*="/product/"]');
  return a ? a.getAttribute('href') : null;
}
"""


def _first_href(page) -> str | None:
    try:
        return page.evaluate(FIRST_ROW_JS)
    except Exception:
        return None


def _wait_for_rows(page, previous_first: str | None, timeout_s: float = 30) -> bool:
    """Wait until product rows exist and (when paging) differ from the last page."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        first = _first_href(page)
        if first and first != previous_first:
            # give the table a moment to finish rendering every row
            time.sleep(0.8)
            return True
        time.sleep(0.5)
    return False


def crawl_category(page, settings: Settings, category: str, progress: Callable[[str], None] | None = None) -> list[RawProduct]:
    base = settings.pcpp_host
    url = f"{base}/products/{category}/"
    goto(page, url, settings)
    if not _wait_for_rows(page, None):
        raise RuntimeError(f"No product rows appeared on {url}")

    html = page.content()
    total_pages = parse_page_count(html) or 1
    limit = min(total_pages, settings.max_pages)
    products: dict[str, RawProduct] = {}
    seen_priced = False
    empty_streak = 0

    for page_no in range(1, limit + 1):
        if page_no > 1:
            before = _first_href(page)
            polite_sleep(settings)
            page.goto(f"{url}#page={page_no}", wait_until="domcontentloaded")
            if not _wait_for_rows(page, before):
                # one retry with a full reload of that page
                goto(page, f"{url}#page={page_no}", settings)
                if not _wait_for_rows(page, None):
                    log.warning("%s page %d never rendered; stopping category early", category, page_no)
                    break
            html = page.content()

        rows = parse_product_rows(html, base)
        priced = sum(1 for r in rows if r.price)
        for row in rows:
            products[row.pcpp_id] = row

        if priced:
            seen_priced = True
            empty_streak = 0
        elif seen_priced:
            empty_streak += 1
            if empty_streak >= EMPTY_PAGE_STOP:
                log.info("%s: %d unpriced pages in a row, stopping at page %d", category, empty_streak, page_no)
                break

        if progress:
            progress(f"{category}: page {page_no}/{limit}, {len(products)} products")

    return list(products.values())


def run_scrape(settings: Settings, db: Database, categories: list[str] | None = None,
               progress: Callable[[str, dict], None] | None = None) -> dict:
    """Crawl the given categories. Each category is saved as soon as it finishes."""
    categories = categories or settings.categories
    run_id = db.start_run()
    try:
        from .. import ssd_sheet
        ssd_sheet.refresh(settings.data_dir, settings.ssd_sheets)
    except Exception as exc:  # never block a price scrape on the spreadsheet
        log.warning("SSD sheet refresh failed: %s", exc)
    detail: dict[str, dict] = {}
    status = "ok"
    message = ""

    def report(msg: str) -> None:
        db.update_run(run_id, msg, detail)
        if progress:
            progress(msg, detail)
        log.info(msg)

    try:
        with browser_page(settings) as page:
            goto(page, settings.pcpp_host + "/", settings)
            for category in categories:
                started = time.time()
                try:
                    rows = crawl_category(page, settings, category, progress=report)
                    priced = sum(1 for r in rows if r.price)
                    if len(rows) < MIN_PRODUCTS or priced == 0:
                        raise RuntimeError(f"only {len(rows)} products ({priced} priced); keeping previous data")
                    db.replace_category(
                        category,
                        [{"pcpp_id": r.pcpp_id, "name": r.name, "url": r.url, "price": r.price, "specs": r.specs} for r in rows],
                    )
                    detail[category] = {"ok": True, "products": len(rows), "priced": priced,
                                        "seconds": round(time.time() - started)}
                    report(f"{category}: saved {len(rows)} products ({priced} priced)")
                except BlockedError:
                    raise
                except Exception as exc:
                    status = "partial"
                    detail[category] = {"ok": False, "error": str(exc)}
                    report(f"{category}: failed: {exc}")
    except BlockedError as exc:
        status = "blocked"
        message = str(exc)
    except Exception as exc:
        status = "error"
        message = f"{type(exc).__name__}: {exc}"
        log.exception("scrape failed")

    if not message:
        good = sum(1 for d in detail.values() if d.get("ok"))
        message = f"{good}/{len(categories)} categories updated"
    db.finish_run(run_id, status, message, detail)
    return {"run_id": run_id, "status": status, "message": message, "detail": detail}
