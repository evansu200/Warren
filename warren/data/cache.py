"""SQLite-backed cache with TTLs, free-tier budget tracking, a persistent fetch queue,
score history, and the watchlist. One file, shared by the CLI and the UI.

Payloads are JSON, zlib-compressed. Connections are short-lived so the cache is safe to use
from the UI's background fetch thread and the Streamlit script thread at the same time.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

# Sources that never change a score (live quotes, headlines, filing text): excluded from data versions and
# "new data loaded" detection so a chat lookup doesn't trigger a universe re-score.
_SCORED_ONLY = ("source NOT IN ('yahoo_live', 'yahoo_news', 'finnhub_news', 'llm_assessment') "
                "AND source NOT LIKE 'edgar_10k_text%'")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    source TEXT NOT NULL,
    key TEXT NOT NULL,
    fetched_at REAL NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (source, key)
);
CREATE TABLE IF NOT EXISTS budget (
    source TEXT NOT NULL,
    day TEXT NOT NULL,
    calls INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (source, day)
);
CREATE TABLE IF NOT EXISTS fetch_queue (
    ticker TEXT PRIMARY KEY,
    status TEXT NOT NULL,          -- pending | fetching | done | partial | failed
    detail TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS score_history (
    ticker TEXT NOT NULL,
    ts REAL NOT NULL,
    score REAL,
    margin_of_safety REAL,
    price REAL,
    verdict TEXT,
    PRIMARY KEY (ticker, ts)
);
CREATE TABLE IF NOT EXISTS watchlist (
    ticker TEXT PRIMARY KEY,
    added_at REAL NOT NULL
);
"""


class Cache:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=30)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                yield conn
                conn.commit()
            finally:
                conn.close()

    # ---------------- key/value with TTL ----------------
    def get(self, source: str, key: str, ttl_seconds: float | None = None) -> Any | None:
        """Return cached payload if present and (when ttl given) still fresh."""
        row = self._row(source, key)
        if row is None:
            return None
        fetched_at, blob = row
        if ttl_seconds is not None and time.time() - fetched_at > ttl_seconds:
            return None
        return json.loads(zlib.decompress(blob))

    def get_any(self, source: str, key: str) -> tuple[Any, float] | None:
        """Return (payload, fetched_at) regardless of age (stale fallback when the network fails)."""
        row = self._row(source, key)
        if row is None:
            return None
        return json.loads(zlib.decompress(row[1])), row[0]

    def fetched_at(self, source: str, key: str) -> float | None:
        with self._conn() as c:
            r = c.execute("SELECT fetched_at FROM kv WHERE source=? AND key=?", (source, key)).fetchone()
        return r[0] if r else None

    def is_fresh(self, source: str, key: str, ttl_seconds: float) -> bool:
        ts = self.fetched_at(source, key)
        return ts is not None and time.time() - ts <= ttl_seconds

    def put(self, source: str, key: str, payload: Any) -> None:
        blob = zlib.compress(json.dumps(payload, default=str).encode("utf-8"), 6)
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO kv(source, key, fetched_at, payload) VALUES (?,?,?,?)",
                (source, key, time.time(), blob),
            )

    def _row(self, source: str, key: str) -> tuple[float, bytes] | None:
        with self._conn() as c:
            return c.execute("SELECT fetched_at, payload FROM kv WHERE source=? AND key=?", (source, key)).fetchone()

    def latest_fetch_time(self, source: str | None = None) -> float | None:
        with self._conn() as c:
            if source:
                r = c.execute("SELECT MAX(fetched_at) FROM kv WHERE source=?", (source,)).fetchone()
            else:
                r = c.execute(f"SELECT MAX(fetched_at) FROM kv WHERE {_SCORED_ONLY}").fetchone()
        return r[0] if r and r[0] else None

    def fetch_times(self, source: str, keys: list[str]) -> dict[str, float]:
        if not keys:
            return {}
        with self._conn() as c:
            q = f"SELECT key, fetched_at FROM kv WHERE source=? AND key IN ({','.join('?' * len(keys))})"
            return dict(c.execute(q, (source, *keys)).fetchall())

    def versions(self, keys: list[str]) -> dict[str, float]:
        """Latest fetch time per key across all sources (used to invalidate per-ticker UI caches)."""
        if not keys:
            return {}
        with self._conn() as c:
            q = (f"SELECT key, MAX(fetched_at) FROM kv WHERE key IN ({','.join('?' * len(keys))}) AND {_SCORED_ONLY} "
                 "GROUP BY key")
            return dict(c.execute(q, keys).fetchall())

    # ---------------- daily budgets (free tiers) ----------------
    def budget_used(self, source: str, day: str | None = None) -> int:
        day = day or date.today().isoformat()
        with self._conn() as c:
            r = c.execute("SELECT calls FROM budget WHERE source=? AND day=?", (source, day)).fetchone()
        return int(r[0]) if r else 0

    def try_spend(self, source: str, limit: int) -> bool:
        """Atomically reserve one call against today's budget. False if the budget is exhausted."""
        day = date.today().isoformat()
        with self._conn() as c:
            r = c.execute("SELECT calls FROM budget WHERE source=? AND day=?", (source, day)).fetchone()
            used = int(r[0]) if r else 0
            if used >= limit:
                return False
            c.execute(
                "INSERT INTO budget(source, day, calls) VALUES (?,?,1) "
                "ON CONFLICT(source, day) DO UPDATE SET calls = calls + 1",
                (source, day),
            )
        return True

    # ---------------- fetch queue ----------------
    def queue_set(self, ticker: str, status: str, detail: str | None = None, bump_attempt: bool = False) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT INTO fetch_queue(ticker, status, detail, attempts, updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(ticker) DO UPDATE SET status=excluded.status, detail=excluded.detail, "
                "attempts = fetch_queue.attempts + ?, updated_at=excluded.updated_at",
                (ticker, status, detail, 1 if bump_attempt else 0, time.time(), 1 if bump_attempt else 0),
            )

    def queue_status(self, tickers: list[str] | None = None) -> dict[str, dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT ticker, status, detail, attempts, updated_at FROM fetch_queue").fetchall()
        out = {r[0]: {"status": r[1], "detail": r[2], "attempts": r[3], "updated_at": r[4]} for r in rows}
        if tickers is not None:
            out = {t: out.get(t, {"status": "pending", "detail": None, "attempts": 0, "updated_at": None}) for t in tickers}
        return out

    # ---------------- score history & watchlist ----------------
    def record_scores(self, rows: list[dict[str, Any]]) -> None:
        ts = time.time()
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO score_history(ticker, ts, score, margin_of_safety, price, verdict) "
                "VALUES (?,?,?,?,?,?)",
                [(r["ticker"], ts, r.get("score"), r.get("margin_of_safety"), r.get("price"), r.get("verdict")) for r in rows],
            )

    def score_history(self, ticker: str) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT ts, score, margin_of_safety, price, verdict FROM score_history WHERE ticker=? ORDER BY ts",
                (ticker,),
            ).fetchall()
        return [
            {"ts": datetime.fromtimestamp(r[0]), "score": r[1], "margin_of_safety": r[2], "price": r[3], "verdict": r[4]}
            for r in rows
        ]

    def last_snapshot_time(self) -> float | None:
        with self._conn() as c:
            r = c.execute("SELECT MAX(ts) FROM score_history").fetchone()
        return r[0] if r and r[0] else None

    def watchlist(self) -> list[str]:
        with self._conn() as c:
            return [r[0] for r in c.execute("SELECT ticker FROM watchlist ORDER BY added_at").fetchall()]

    def watch(self, ticker: str) -> None:
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO watchlist(ticker, added_at) VALUES (?,?)", (ticker.upper(), time.time()))

    def unwatch(self, ticker: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM watchlist WHERE ticker=?", (ticker.upper(),))
