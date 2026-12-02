"""Playwright browser session shared by the crawler and the list builder.

PCPartPicker sits behind Cloudflare. A real Chromium window (headed, under
Xvfb in Docker) with a persistent profile gets through far more reliably
than headless mode, because the clearance cookie survives between runs.
Only one browser can use the profile at a time, so everything goes through
``browser_lock``.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from ..config import Settings

log = logging.getLogger("manifest.browser")

browser_lock = threading.Lock()

STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['en-CA', 'en']});
window.chrome = window.chrome || {runtime: {}};
"""

CHALLENGE_TITLE_RE = re.compile(r"just a moment|attention required|checking your browser", re.I)


class BlockedError(RuntimeError):
    """Cloudflare (or similar) kept serving a challenge page."""


class BrowserBusyError(RuntimeError):
    """Another job is using the browser profile."""


@contextmanager
def browser_page(settings: Settings, block_assets: bool = True, wait_for_lock: bool = True) -> Iterator:
    """Yield a Playwright page in the persistent profile, holding the lock."""
    from playwright.sync_api import sync_playwright

    acquired = browser_lock.acquire(blocking=wait_for_lock)
    if not acquired:
        raise BrowserBusyError("The browser is busy (a scrape is probably running). Try again later.")
    try:
        settings.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            launch_kwargs = dict(
                user_data_dir=str(settings.browser_profile_dir),
                headless=settings.headless,
                viewport={"width": 1440, "height": 1000},
                locale="en-CA" if settings.region == "ca" else "en-US",
                args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"],
            )
            if settings.browser_executable:
                launch_kwargs["executable_path"] = settings.browser_executable
            elif settings.browser_channel:
                launch_kwargs["channel"] = settings.browser_channel
            if settings.proxy:
                launch_kwargs["proxy"] = {"server": settings.proxy}
            context = p.chromium.launch_persistent_context(**launch_kwargs)
            try:
                context.add_init_script(STEALTH_JS)
                page = context.pages[0] if context.pages else context.new_page()
                if block_assets:
                    page.route(
                        re.compile(r".*\.(png|jpe?g|gif|webp|avif|svg|woff2?|ttf|mp4)(\?.*)?$", re.I),
                        lambda route: route.abort(),
                    )
                page.set_default_timeout(45_000)
                yield page
            finally:
                context.close()
    finally:
        browser_lock.release()


def is_challenge(page) -> bool:
    try:
        title = page.title()
    except Exception:
        return False
    if CHALLENGE_TITLE_RE.search(title or ""):
        return True
    try:
        return page.query_selector("#challenge-form, #challenge-running, iframe[src*='challenges.cloudflare.com']") is not None
    except Exception:
        return False


def wait_past_challenge(page, timeout_s: float = 60) -> None:
    """Wait for a Cloudflare interstitial to clear itself, or raise BlockedError."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not is_challenge(page):
            return
        time.sleep(1.5)
    raise BlockedError(
        "PCPartPicker kept showing a Cloudflare challenge. Try running with SCRAPER_HEADLESS=false "
        "(the Docker image does this by default), slow the crawl down, or set SCRAPER_PROXY."
    )


def polite_sleep(settings: Settings) -> None:
    time.sleep(random.uniform(settings.page_delay_min, settings.page_delay_max))


def goto(page, url: str, settings: Settings, retries: int = 3) -> None:
    """Navigate with retries and challenge handling."""
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            page.goto(url, wait_until="domcontentloaded")
            wait_past_challenge(page)
            return
        except BlockedError:
            raise
        except Exception as exc:  # network blips, timeouts
            last_error = exc
            log.warning("goto %s failed (attempt %d/%d): %s", url, attempt, retries, exc)
            time.sleep(5 * attempt)
    raise RuntimeError(f"Could not load {url}: {last_error}")
