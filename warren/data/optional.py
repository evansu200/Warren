"""Optional free-tier sources, only used when a key is present in .env.

* Finnhub (~60 req/min): company news headlines.
* Financial Modeling Prep (250 calls/day): fills price/profile gaps. Daily budget tracked in SQLite.
* Alpha Vantage (25 calls/day): last-resort price quote.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from warren.data.cache import Cache
from warren.data.http import FetchError, RateLimiter, get_json

log = logging.getLogger(__name__)


class FinnhubClient:
    URL = "https://finnhub.io/api/v1/company-news"

    def __init__(self, cache: Cache, key: str | None, per_minute: int = 55, ttl_hours: float = 12):
        self.cache, self.key, self.ttl = cache, key, ttl_hours * 3600
        self.limiter = RateLimiter(per_minute=per_minute)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def news(self, ticker: str) -> list[dict[str, Any]]:
        if not self.key:
            return []
        cached = self.cache.get("finnhub_news", ticker, self.ttl)
        if cached is not None:
            return cached
        today = date.today()
        try:
            raw = get_json(self.URL, params={"symbol": ticker, "from": (today - timedelta(days=30)).isoformat(),
                                             "to": today.isoformat(), "token": self.key},
                           limiter=self.limiter, label=f"Finnhub news {ticker}")
        except FetchError as exc:
            log.info("Finnhub news failed for %s: %s", ticker, exc)
            return []
        items = [{"headline": n.get("headline"), "source": n.get("source"),
                  "date": date.fromtimestamp(n["datetime"]).isoformat() if n.get("datetime") else None, "url": n.get("url")}
                 for n in (raw or [])[:10]]
        self.cache.put("finnhub_news", ticker, items)
        return items


class FMPClient:
    BASE = "https://financialmodelingprep.com/stable"

    def __init__(self, cache: Cache, key: str | None, daily_budget: int = 250, ttl_days: float = 1):
        self.cache, self.key, self.budget, self.ttl = cache, key, daily_budget, ttl_days * 86400
        self.limiter = RateLimiter(per_second=2)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def used_today(self) -> int:
        return self.cache.budget_used("fmp")

    def profile(self, ticker: str) -> dict[str, Any] | None:
        if not self.key:
            return None
        cached = self.cache.get("fmp_profile", ticker, self.ttl)
        if cached is not None:
            return cached
        if not self.cache.try_spend("fmp", self.budget):
            log.warning("FMP daily budget (%d) exhausted; skipping %s", self.budget, ticker)
            return None
        try:
            raw = get_json(f"{self.BASE}/profile", params={"symbol": ticker, "apikey": self.key},
                           limiter=self.limiter, retries=2, label=f"FMP profile {ticker}")
        except FetchError as exc:
            log.info("FMP profile failed for %s: %s", ticker, exc)
            return None
        row = raw[0] if isinstance(raw, list) and raw else None
        if row:
            out = {"price": row.get("price"), "marketCap": row.get("marketCap") or row.get("mktCap"),
                   "sector": row.get("sector"), "industry": row.get("industry"), "name": row.get("companyName"),
                   "averageVolume": row.get("averageVolume") or row.get("volAvg")}
            self.cache.put("fmp_profile", ticker, out)
            return out
        return None


class AlphaVantageClient:
    URL = "https://www.alphavantage.co/query"

    def __init__(self, cache: Cache, key: str | None, daily_budget: int = 25):
        self.cache, self.key, self.budget = cache, key, daily_budget
        self.limiter = RateLimiter(per_minute=5)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def used_today(self) -> int:
        return self.cache.budget_used("alphavantage")

    def quote(self, ticker: str) -> float | None:
        if not self.key:
            return None
        cached = self.cache.get("av_quote", ticker, 86400)
        if cached is not None:
            return cached
        if not self.cache.try_spend("alphavantage", self.budget):
            log.warning("Alpha Vantage daily budget (%d) exhausted", self.budget)
            return None
        try:
            raw = get_json(self.URL, params={"function": "GLOBAL_QUOTE", "symbol": ticker, "apikey": self.key},
                           limiter=self.limiter, retries=1, label=f"AlphaVantage {ticker}")
            price = float(raw["Global Quote"]["05. price"])
        except (FetchError, KeyError, ValueError, TypeError) as exc:
            log.info("Alpha Vantage quote failed for %s: %s", ticker, exc)
            return None
        self.cache.put("av_quote", ticker, price)
        return price
