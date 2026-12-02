"""Full crawl + list creation against the fake site. Needs a Chromium build."""

import os
import shutil
import tempfile

import pytest

CHROME = os.environ.get("SCRAPER_BROWSER_EXECUTABLE") or shutil.which("google-chrome") or shutil.which("chromium")
pytestmark = pytest.mark.skipif(not CHROME, reason="no Chrome/Chromium available")


def test_crawl_and_list():
    import fake_pcpp
    from manifest.config import Settings
    from manifest.scraper.crawl import run_scrape
    from manifest.scraper.pcpp_list import create_part_list
    from manifest.service import Service

    server = fake_pcpp.serve(0)
    port = server.server_address[1]
    os.environ.update(
        MANIFEST_DATA_DIR=tempfile.mkdtemp(), PCPP_BASE_URL=f"http://127.0.0.1:{port}", SCRAPER_HEADLESS="true",
        SCRAPER_BROWSER_EXECUTABLE=CHROME, SCRAPER_DELAY_MIN="0.1", SCRAPER_DELAY_MAX="0.2",
        SCRAPER_CATEGORIES="cpu,power-supply",
    )
    try:
        settings = Settings()
        svc = Service(settings)
        result = run_scrape(settings, svc.db)
        assert result["status"] == "ok", result
        assert result["detail"]["cpu"]["priced"] == 450
        urls = [p["url"] for p in svc.db.products("cpu")[:3]]
        out = create_part_list(settings, urls)
        assert out["permalink"] and len(out["added"]) == 3
    finally:
        server.shutdown()
        for key in ("PCPP_BASE_URL", "SCRAPER_CATEGORIES", "SCRAPER_BROWSER_EXECUTABLE"):
            os.environ.pop(key, None)
