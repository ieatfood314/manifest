"""Build a real PCPartPicker part list from a generated build (experimental).

PCPartPicker has no API for this, so the browser does what a person would:
open each product page, press "Add to Part List", then read the list's
permalink. The anonymous list lives in PCPartPicker's session cookie, so the
session cookies are cleared first (Cloudflare cookies are kept) to start
from an empty list.
"""

from __future__ import annotations

import logging
import re
import time

from ..config import Settings
from .browser import browser_page, goto, wait_past_challenge
from .parse import find_list_permalink

log = logging.getLogger("manifest.pcpp_list")

ADD_TEXT_RE = re.compile(r"^\s*(\+\s*)?Add( to (Part )?List)?\s*$", re.I)


def _reset_session(page) -> None:
    context = page.context
    keep = [c for c in context.cookies() if c["name"].startswith(("cf_", "__cf"))]
    context.clear_cookies()
    if keep:
        context.add_cookies(keep)


def _click_add(page) -> bool:
    candidates = [
        page.get_by_role("link", name=ADD_TEXT_RE),
        page.get_by_role("button", name=ADD_TEXT_RE),
        page.locator("a.button--add, button.button--add, a[class*='add-to-list'], .pp_add_part"),
    ]
    for locator in candidates:
        try:
            if locator.count() > 0 and locator.first.is_visible():
                locator.first.click()
                return True
        except Exception:
            continue
    return False


def create_part_list(settings: Settings, product_urls: list[str]) -> dict:
    """Add each product to a fresh anonymous list and return its permalink."""
    added: list[str] = []
    failed: list[str] = []
    with browser_page(settings, block_assets=True, wait_for_lock=False) as page:
        goto(page, settings.pcpp_host + "/", settings)
        _reset_session(page)
        for url in product_urls:
            try:
                goto(page, url, settings)
                if not _click_add(page):
                    failed.append(url)
                    continue
                try:
                    page.wait_for_url(re.compile(r".*/list/.*"), timeout=20_000)
                except Exception:
                    pass
                wait_past_challenge(page)
                added.append(url)
                time.sleep(1.5)
            except Exception as exc:
                log.warning("could not add %s: %s", url, exc)
                failed.append(url)

        goto(page, settings.pcpp_host + "/list/", settings)
        permalink = None
        try:
            field = page.locator("input[value*='pcpartpicker.com/list/']")
            if field.count():
                permalink = field.first.input_value()
        except Exception:
            pass
        if not permalink:
            permalink = find_list_permalink(page.content())

    return {"permalink": permalink, "added": added, "failed": failed}
