"""Background scraping: one job at a time, daily schedule, manual trigger."""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time

from .scraper.crawl import run_scrape
from .service import Service

log = logging.getLogger("manifest.scheduler")


class ScrapeJobs:
    def __init__(self, service: Service):
        self.service = service
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, categories: list[str] | None = None) -> bool:
        """Start a scrape in the background. Returns False if one is already running."""
        if self.running:
            return False
        progress = self.service.scrape_progress
        progress.update({"running": True, "message": "starting browser", "started": time.time()})

        def work():
            try:
                def on_progress(message: str, detail: dict) -> None:
                    progress["message"] = message
                result = run_scrape(self.service.settings, self.service.db, categories, on_progress)
                progress["message"] = f"{result['status']}: {result['message']}"
            except Exception as exc:  # never let the thread die silently
                log.exception("scrape thread crashed")
                progress["message"] = f"crashed: {exc}"
            finally:
                progress["running"] = False

        self._thread = threading.Thread(target=work, name="scrape", daemon=True)
        self._thread.start()
        return True

    # ---- daily schedule ----

    def run_schedule(self) -> None:
        settings = self.service.settings
        if not settings.scheduler_enabled:
            log.info("scheduler disabled")
            return
        try:
            hour, minute = (int(x) for x in settings.scrape_at.split(":"))
        except ValueError:
            log.error("SCRAPE_AT must look like 04:00, got %r; scheduler off", settings.scrape_at)
            return

        def loop():
            while not self._stop.is_set():
                now = dt.datetime.now()
                target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if target <= now:
                    target += dt.timedelta(days=1)
                log.info("next scheduled scrape at %s", target.isoformat(timespec="minutes"))
                if self._stop.wait((target - now).total_seconds()):
                    return
                if not self.start():
                    log.info("scheduled scrape skipped: one is already running")

        threading.Thread(target=loop, name="schedule", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
