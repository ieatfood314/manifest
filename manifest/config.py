"""Settings, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = [
    "cpu",
    "video-card",
    "motherboard",
    "memory",
    "internal-hard-drive",
    "power-supply",
    "case",
    "cpu-cooler",
    "case-fan",
]


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    region: str = field(default_factory=lambda: os.environ.get("PCPP_REGION", "ca").strip().lower())
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("MANIFEST_DATA_DIR", "./var")))
    tier_dir: Path = field(default_factory=lambda: Path(os.environ.get("MANIFEST_TIER_DIR", Path(__file__).parent / "data")))
    host: str = field(default_factory=lambda: os.environ.get("MANIFEST_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: _int("MANIFEST_PORT", 8044))
    scrape_at: str = field(default_factory=lambda: os.environ.get("SCRAPE_AT", "04:00"))
    scrape_on_start_if_empty: bool = field(default_factory=lambda: _bool("SCRAPE_ON_START_IF_EMPTY", True))
    scheduler_enabled: bool = field(default_factory=lambda: _bool("SCHEDULER_ENABLED", True))
    headless: bool = field(default_factory=lambda: _bool("SCRAPER_HEADLESS", False))
    page_delay_min: float = field(default_factory=lambda: _float("SCRAPER_DELAY_MIN", 4.0))
    page_delay_max: float = field(default_factory=lambda: _float("SCRAPER_DELAY_MAX", 9.0))
    max_pages: int = field(default_factory=lambda: _int("SCRAPER_MAX_PAGES", 150))
    browser_executable: str | None = field(default_factory=lambda: os.environ.get("SCRAPER_BROWSER_EXECUTABLE") or None)
    browser_channel: str | None = field(default_factory=lambda: os.environ.get("SCRAPER_BROWSER_CHANNEL") or None)
    base_url_override: str | None = field(default_factory=lambda: os.environ.get("PCPP_BASE_URL") or None)
    proxy: str | None = field(default_factory=lambda: os.environ.get("SCRAPER_PROXY") or None)
    ssd_sheets: list[str] = field(
        default_factory=lambda: [s.strip() for s in os.environ.get(
            "SSD_SHEETS",
            # NewMaxx's current SSD spreadsheet, then the archived one for older drives
            "1ExFofRZOk9BP2-gp0jtMHPmnStkHlkG_3KmqQNgwyBc,1B27_j9NDPU3cNlj2HKcrfpJKHkOf-Oi1DbuuQva2gT4",
        ).split(",") if s.strip()]
    )
    categories: list[str] = field(
        default_factory=lambda: [c.strip() for c in os.environ.get("SCRAPER_CATEGORIES", ",".join(CATEGORIES)).split(",") if c.strip()]
    )

    @property
    def pcpp_host(self) -> str:
        if self.base_url_override:
            return self.base_url_override.rstrip("/")
        if self.region in ("", "us"):
            return "https://pcpartpicker.com"
        return f"https://{self.region}.pcpartpicker.com"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "manifest.db"

    @property
    def browser_profile_dir(self) -> Path:
        return self.data_dir / "browser-profile"


settings = Settings()
