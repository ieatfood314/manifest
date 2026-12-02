# Manifest

A self-hosted PC part list generator. You give it a budget and a few preferences, and it gives you a complete, compatible PCPartPicker list:

- **GPU and CPU are picked together**, using real benchmark data, to get the most frames for the money at your resolution.
- **Everything else comes off tier lists.** Storage from NewMaxx's SSD spreadsheet, the power supply from SPL's PSU tier list, plus curated coolers, cases and fans. The tier you get depends on how high-end the build is.
- **Prices are live.** A Playwright scraper crawls PCPartPicker (Canada by default) once a day and stores the results in SQLite.
- **One click makes a real PCPartPicker list** (experimental), or you can copy the list as a Reddit table.

It runs as a single Docker container: a FastAPI web portal plus the background scraper.

![Manifest generating a build](docs/screenshot.png)

## Quick start

```sh
git clone https://github.com/ieatfood314/manifest.git
cd manifest
cp .env.example .env
docker compose up -d --build
```

Open `http://<host>:8044`. To keep it on your tailnet only, set `MANIFEST_BIND` to the machine's Tailscale IP in your shell or in `.env` before starting it:

```sh
MANIFEST_BIND=100.x.y.z docker compose up -d
```

On first start it loads a bundled **demo price snapshot** so the portal works right away, then starts a full scrape. The pill in the top right says `demo prices` until live data arrives. Click it to see per-category status, recent scrapes, a **Scrape now** button, and the unmatched-parts report.

A full crawl is a few hundred pages with a 4 to 9 second pause between pages, so expect it to take roughly 30 to 60 minutes. Each category is saved as soon as it finishes, so builds start using live prices partway through.

## How a build is chosen

For each candidate case, every CPU and GPU pair is costed as a complete build:

| Part | How it's picked |
|---|---|
| GPU | Cheapest listing of each GPU model that fits the case. Scored with the Tom's Hardware 2026 GPU hierarchy (raster, blended with ray tracing by the RT weight slider). |
| CPU | Cheapest listing of each CPU model, scored with the Tom's Hardware 2026 CPU gaming hierarchy. |
| Motherboard | Cheapest board with the right socket, memory type and size for the case. Big CPUs (over 170 W) skip entry chipsets like A620 and H610. Optional Wi-Fi filter. |
| Memory | Cheapest 2-stick kit at your capacity that meets the tier's speed rule (DDR5-6000 CL30 for high-end, for example). |
| Cooler | Cheapest curated cooler rated for the CPU's power that fits the case. Always added. |
| SSD | Cheapest drive from the allowed SSD tiers at your capacity: S/A for high-end, A/B for mid, B/C for low-end. Tiers come from NewMaxx's SSD spreadsheet (see below). |
| PSU | Sized from CPU + GPU power with 20% headroom, then the cheapest unit that meets the SPL grade for the build: A- for high-end, B for mid, C for low-end. |
| Case | Cheapest curated case matching your size, colour and style, or the one you pin. |

Each build gets an estimated frame rate from a simple bottleneck model. The GPU score becomes a GPU-limited fps, the CPU score becomes a CPU-limited fps, and the build's fps is a soft minimum of the two. That's what makes the pairing balanced: a $2,000 GPU on a slow CPU doesn't score well at 1080p, but it does at 4K.

The generator keeps the fastest build under budget. With **value tolerance** above zero (default 2%), it then takes the cheapest build within that percentage of the fastest, so it won't spend $150 for 1% more fps. Set it to 0 to spend the whole budget.

The **Alternatives** table shows the best build for other CPU and GPU pairs. **View** pins that pair.

The build's tier (high, mid or low) comes from the GPU's 1440p score and decides the SSD, PSU and memory rules. All thresholds are in `manifest/data/rules.yaml`.

## SSD tiers from NewMaxx's spreadsheet

Manifest downloads NewMaxx's SSD spreadsheets as CSV on startup (if the cached copy is over 12 hours old) and at the start of every scrape, and caches them in `./var/ssd-sheets/`. A failed download keeps the cached copy. Drive names from PCPartPicker are matched against each sheet's Brand and Model columns, and the sheet's category becomes the tier:

| Sheet category | Manifest tier |
|---|---|
| Gen5 Flagship | S |
| Flagship, Gen5 Mid-Grade | A |
| Mid-Grade | B |
| Entry-Level | C |
| Trash | D (never picked) |

Two sheets are checked in order. The [current spreadsheet](https://docs.google.com/spreadsheets/d/1ExFofRZOk9BP2-gp0jtMHPmnStkHlkG_3KmqQNgwyBc/) comes first. The [archived spreadsheet](https://docs.google.com/spreadsheets/d/1B27_j9NDPU3cNlj2HKcrfpJKHkOf-Oi1DbuuQva2gT4/), which NewMaxx deprecated on March 24, 2026, fills in older drives the new one dropped. Its categories map the same way (High-End NVMe is A, Mid-Range NVMe is B, Entry-Level NVMe is C, Garbage is D). SATA and USB rows are ignored. Drives neither sheet covers fall back to `manifest/data/ssds.yaml`. Each SSD line in a build says which source set its tier.

Change the sheets with `SSD_SHEETS` (comma-separated sheet IDs or URLs, first match wins). Re-download them now with `python -m manifest sheets`.

## Tier data

Everything the generator knows lives in YAML under `manifest/data/`:

| File | Contents |
|---|---|
| `gpus.yaml` | GPU scores (Tom's Hardware 2026 hierarchy), board power, PCPartPicker chipset names |
| `cpus.yaml` | CPU gaming scores (Tom's Hardware 2026), socket, memory type, max power |
| `psus.yaml` | SPL PSU tier list as name-matching rules |
| `ssds.yaml` | Fallback SSD rules for drives the spreadsheets don't cover |
| `cases.yaml` | Curated cases with GPU clearance, cooler height, radiator support, included fans |
| `coolers.yaml` | Curated coolers with sustained power capacity |
| `fans.yaml` | Curated case fans and packs |
| `rules.yaml` | Build tier thresholds, PSU sizing, memory speed rules, chipset rules, fps model constants |

Docker Compose mounts this folder into the container read-only, and the app reloads it when a file changes. Edit, save, and the next generated list uses the change. No rebuild needed.

**Anything not in these files is never picked.** That's on purpose: an unknown PSU or SSD shouldn't sneak into a list because it's cheap. The status dialog's **Show unmatched parts** button (or `python -m manifest unmatched`) lists the CPUs, GPUs, PSUs and SSDs the scraper found that aren't covered, with how many listings and the lowest price, so you can see what's worth adding.

Rows marked `source: estimate` were placed by hand relative to measured parts from the same family. Replace them when you find better data.

## Configuration

Set these in `.env`:

| Variable | Default | Meaning |
|---|---|---|
| `PCPP_REGION` | `ca` | PCPartPicker region (`ca`, `us`, `uk`, `au`...) |
| `TZ` | `America/Vancouver` | Time zone for the schedule |
| `SCRAPE_AT` | `04:00` | Daily scrape time (24h, local) |
| `SCHEDULER_ENABLED` | `true` | Turn the daily scrape on or off |
| `SCRAPE_ON_START_IF_EMPTY` | `true` | Scrape at startup when there's no live data yet |
| `SCRAPER_DELAY_MIN` / `_MAX` | `4` / `9` | Seconds between pages |
| `SCRAPER_MAX_PAGES` | `150` | Page cap per category |
| `SCRAPER_HEADLESS` | `false` | The container runs a real Chromium on a virtual display, which gets past Cloudflare far more often than headless mode |
| `SCRAPER_PROXY` | empty | Optional proxy for the browser |
| `SCRAPER_CATEGORIES` | all | Comma-separated subset of categories to crawl |
| `SSD_SHEETS` | NewMaxx current, then archived | Google Sheet IDs or URLs for SSD tiers, in priority order |
| `MANIFEST_PORT` | `8044` | Port |

Data (SQLite database and the browser profile with its Cloudflare cookies) lives in `./var`.

## Command line

Inside the container (`docker compose exec manifest ...`) or a local venv:

```sh
python -m manifest serve             # web portal plus scheduler
python -m manifest scrape            # one full scrape in the foreground
python -m manifest scrape cpu memory # just some categories
python -m manifest demo              # reload the demo price snapshot
python -m manifest unmatched         # parts the tier files don't cover
python -m manifest sheets            # re-download the SSD spreadsheets
python -m manifest generate 1800     # quick text build for a budget
```

## Running without Docker

```sh
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
playwright install chromium          # or set SCRAPER_BROWSER_CHANNEL=chrome
MANIFEST_DATA_DIR=./var python -m manifest serve
```

To use an installed Chrome instead of Playwright's Chromium, set `SCRAPER_BROWSER_EXECUTABLE=/usr/bin/google-chrome` or `SCRAPER_BROWSER_CHANNEL=chrome`.

## Tests

```sh
python -m pytest -q
```

`tests/fake_pcpp.py` is a small stand-in for PCPartPicker that serves the same row markup, hash-based pagination and add-to-list flow the scraper relies on. The end-to-end test crawls it with a real browser and builds a list. It's skipped if no Chrome or Chromium is installed. You can also run it by hand (`python tests/fake_pcpp.py 8099`) and point the app at it with `PCPP_BASE_URL=http://127.0.0.1:8099`.

## Caveats

- **PCPartPicker has no public API** and is behind Cloudflare. The scraper goes slowly, uses a persistent browser profile and runs a real (virtual-display) browser, but Cloudflare can still block it. If that happens, the run is marked `blocked`, the previous prices are kept, and the status dialog says so. Slowing the crawl or setting a proxy usually helps.
- **Scraping is against PCPartPicker's terms of service.** This is meant for personal use at a gentle crawl rate. Don't run it as a public service.
- The scraper targets PCPartPicker's product-list markup (`tr.tr__product` rows, `td.td__spec` cells, `#page=N` pagination). If they change it, parsing will come back empty and the run is marked failed instead of wiping your data. `manifest/scraper/parse.py` is the only file that would need updating.
- **Create PCPartPicker list** drives the site the way a person would: it opens each product page, presses "Add to Part List" and reads the permalink. It's experimental. If it fails, the part links and the Reddit table still work.
- The fps numbers are relative estimates for comparing builds, not benchmarks.

## Data sources and credits

- GPU scores: Tom's Hardware GPU benchmarks hierarchy (2026 retest)
- CPU scores: Tom's Hardware CPU benchmarks hierarchy (2026 refresh)
- PSU grades: SPL's PSU Tier List (psutierlist.org)
- SSD tiers: NewMaxx's SSD spreadsheets (borecraft.com), with hand-written fallback rules
- Demo prices and scraper reference: [docyx/pc-part-dataset](https://github.com/docyx/pc-part-dataset) (MIT), a July 2025 US snapshot. Rebuild it with `scripts/build_demo.py`.

MIT licensed.
