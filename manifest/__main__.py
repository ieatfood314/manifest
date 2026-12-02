"""Command line entry point.

    python -m manifest serve            run the web portal (and scheduler)
    python -m manifest scrape [cats..]  run one scrape in the foreground
    python -m manifest demo             load the bundled demo prices
    python -m manifest unmatched        list scraped parts the tier files don't cover
    python -m manifest sheets           re-download the SSD spreadsheets now
    python -m manifest generate 1500    print a build for a budget (quick test)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="manifest")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    sc = sub.add_parser("scrape")
    sc.add_argument("categories", nargs="*")
    sub.add_parser("demo")
    sub.add_parser("unmatched")
    sub.add_parser("sheets")
    gen = sub.add_parser("generate")
    gen.add_argument("budget", type=float)
    gen.add_argument("--ram", type=int, default=32)
    gen.add_argument("--storage", type=int, default=1000)
    gen.add_argument("--res", type=int, default=1440)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    from .config import settings

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("manifest.api:app", host=settings.host, port=settings.port, log_level="info")
        return 0

    from .service import Service
    service = Service(settings)

    if args.cmd == "scrape":
        from .scraper.crawl import run_scrape
        result = run_scrape(settings, service.db, args.categories or None,
                            lambda msg, detail: None)
        print(json.dumps(result, indent=2))
        return 0 if result["status"] in ("ok", "partial") else 1
    if args.cmd == "demo":
        print(json.dumps(service.load_demo(), indent=2))
        return 0
    if args.cmd == "sheets":
        print(json.dumps(service.refresh_ssd_sheets(), indent=2))
        return 0
    if args.cmd == "unmatched":
        for category, items in service.unmatched().items():
            print(f"== {category} ({len(items)})")
            for item in items[:40]:
                print(f"  {item['count']:>3}x  from {item['min_price']:>8.2f}  {item['key']}")
        return 0
    if args.cmd == "generate":
        from .engine import GenerateError
        try:
            result = service.generate({"budget": args.budget, "ram_gb": args.ram,
                                       "storage_gb": args.storage, "resolution": args.res})
        except GenerateError as exc:
            print(exc, file=sys.stderr)
            return 1
        build = result["build"]
        for part in build["parts"]:
            print(f"{part['role']:<13} {part['price']:>9.2f}  {part['name']}  ({part['note']})")
        print(f"{'Total':<13} {build['total']:>9.2f}  ~{build['fps']} fps at {build['resolution']}p, {build['limited_by']}-limited")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
