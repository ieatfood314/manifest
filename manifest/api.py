"""FastAPI app: the web portal and its JSON API."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import CATEGORIES, settings
from .engine import GenerateError
from .scheduler import ScrapeJobs
from .scraper.browser import BlockedError, BrowserBusyError
from .service import Service

log = logging.getLogger("manifest.api")
WEB_DIR = Path(__file__).parent / "web"

service = Service(settings)
jobs = ScrapeJobs(service)


@asynccontextmanager
async def lifespan(app: FastAPI):
    service.refresh_ssd_sheets_background()
    states = service.db.category_states()
    if not states:
        log.info("empty database: loading demo data so the portal works before the first scrape")
        service.load_demo()
    has_live = any(s["source"] == "scrape" for s in service.db.category_states().values())
    if settings.scrape_on_start_if_empty and not has_live:
        log.info("no live price data yet: starting a scrape")
        jobs.start()
    jobs.run_schedule()
    yield
    jobs.stop()


app = FastAPI(title="Manifest", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


class GenerateBody(BaseModel):
    budget: float = Field(gt=0)
    ram_gb: int = 32
    storage_gb: int = 1000
    form_factor: str = "atx"
    case_color: str = "any"
    case_style: str = "any"
    case_id: str | None = None
    extra_fans: int = 0
    premium_fans: bool = False
    wifi: bool = False
    gpu_vendor: str = "any"
    cpu_vendor: str = "any"
    platforms: list[str] = ["AM5", "AM4", "LGA1700", "LGA1851"]
    resolution: int = 1440
    rt_weight: float = 0.2
    nvidia_bonus: float = 0.0
    value_tolerance: float = 2.0
    pin_cpu: str | None = None
    pin_gpu: str | None = None


class ScrapeBody(BaseModel):
    categories: list[str] | None = None


class ListBody(BaseModel):
    urls: list[str]


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/status")
def status():
    data = service.status()
    data["scrape"]["running"] = jobs.running
    return data


@app.get("/api/options")
def options():
    return {"cases": service.cases(), "region": settings.region, "pcpp_host": settings.pcpp_host,
            "currency": "CAD" if settings.region == "ca" else ("GBP" if settings.region == "uk" else "USD")}


@app.post("/api/generate")
def generate(body: GenerateBody):
    try:
        return service.generate(body.model_dump())
    except GenerateError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@app.post("/api/scrape")
def scrape(body: ScrapeBody | None = None):
    categories = body.categories if body and body.categories else None
    if categories:
        bad = [c for c in categories if c not in CATEGORIES]
        if bad:
            raise HTTPException(status_code=400, detail=f"unknown categories: {bad}")
    started = jobs.start(categories)
    return {"started": started, "running": jobs.running}


@app.post("/api/demo")
def load_demo():
    if jobs.running:
        raise HTTPException(status_code=409, detail="A scrape is running; wait for it to finish.")
    return {"loaded": service.load_demo()}


@app.get("/api/unmatched")
def unmatched():
    return service.unmatched()


@app.post("/api/pcpp-list")
async def pcpp_list(body: ListBody):
    urls = [u for u in body.urls if "/product/" in u]
    if not urls:
        raise HTTPException(status_code=400, detail="These parts have no PCPartPicker product links (demo data?).")
    from .scraper.pcpp_list import create_part_list
    try:
        return await run_in_threadpool(create_part_list, settings, urls)
    except BrowserBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except BlockedError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        log.exception("list creation failed")
        raise HTTPException(status_code=500, detail=f"List creation failed: {exc}")
