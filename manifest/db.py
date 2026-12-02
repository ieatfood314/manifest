"""SQLite storage for scraped products and scrape runs."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    pcpp_id     TEXT NOT NULL,
    category    TEXT NOT NULL,
    name        TEXT NOT NULL,
    url         TEXT NOT NULL,
    price       REAL,
    specs       TEXT NOT NULL,
    scraped_at  REAL NOT NULL,
    source      TEXT NOT NULL DEFAULT 'scrape',
    PRIMARY KEY (category, pcpp_id)
);
CREATE INDEX IF NOT EXISTS products_category ON products(category);

CREATE TABLE IF NOT EXISTS scrape_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  REAL NOT NULL,
    finished_at REAL,
    status      TEXT NOT NULL,
    message     TEXT,
    detail      TEXT
);

CREATE TABLE IF NOT EXISTS category_state (
    category     TEXT PRIMARY KEY,
    updated_at   REAL NOT NULL,
    item_count   INTEGER NOT NULL,
    priced_count INTEGER NOT NULL,
    source       TEXT NOT NULL
);
"""

_lock = threading.Lock()


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---- products ----

    def replace_category(self, category: str, products: Iterable[dict[str, Any]], source: str = "scrape") -> int:
        """Swap a category's products for a fresh set, in one transaction."""
        rows = list(products)
        now = time.time()
        with _lock, self.connect() as conn:
            conn.execute("DELETE FROM products WHERE category = ?", (category,))
            conn.executemany(
                "INSERT OR REPLACE INTO products (pcpp_id, category, name, url, price, specs, scraped_at, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (p["pcpp_id"], category, p["name"], p["url"], p.get("price"), json.dumps(p.get("specs", {})), now, source)
                    for p in rows
                ],
            )
            priced = sum(1 for p in rows if p.get("price"))
            conn.execute(
                "INSERT OR REPLACE INTO category_state (category, updated_at, item_count, priced_count, source)"
                " VALUES (?, ?, ?, ?, ?)",
                (category, now, len(rows), priced, source),
            )
        return len(rows)

    def products(self, category: str, priced_only: bool = True) -> list[dict[str, Any]]:
        query = "SELECT * FROM products WHERE category = ?"
        if priced_only:
            query += " AND price IS NOT NULL AND price > 0"
        with self.connect() as conn:
            rows = conn.execute(query, (category,)).fetchall()
        return [
            {
                "pcpp_id": r["pcpp_id"],
                "category": r["category"],
                "name": r["name"],
                "url": r["url"],
                "price": r["price"],
                "specs": json.loads(r["specs"]),
                "scraped_at": r["scraped_at"],
                "source": r["source"],
            }
            for r in rows
        ]

    def category_states(self) -> dict[str, dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM category_state").fetchall()
        return {r["category"]: dict(r) for r in rows}

    def data_version(self) -> float:
        """Changes whenever any category is replaced. Used to cache matching."""
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(updated_at) AS v FROM category_state").fetchone()
        return float(row["v"] or 0)

    def is_empty(self) -> bool:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()
        return row["n"] == 0

    # ---- scrape runs ----

    def start_run(self) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO scrape_runs (started_at, status) VALUES (?, 'running')", (time.time(),)
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, message: str = "", detail: dict | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE scrape_runs SET finished_at = ?, status = ?, message = ?, detail = ? WHERE id = ?",
                (time.time(), status, message, json.dumps(detail or {}), run_id),
            )

    def update_run(self, run_id: int, message: str, detail: dict | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE scrape_runs SET message = ?, detail = ? WHERE id = ?",
                (message, json.dumps(detail or {}), run_id),
            )

    def recent_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM scrape_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["detail"] = json.loads(item["detail"]) if item.get("detail") else {}
            out.append(item)
        return out

    def mark_stale_runs(self) -> None:
        """Runs left 'running' by a crash or restart are marked as interrupted."""
        with self.connect() as conn:
            conn.execute(
                "UPDATE scrape_runs SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
                (time.time(),),
            )
