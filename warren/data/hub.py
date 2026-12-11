"""DataHub: one object wiring every source to the shared cache. Used by both CLI and UI."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from warren.config import Secrets, Settings
from warren.data.cache import Cache
from warren.data.certs import ensure_system_certs
from warren.data.edgar import FACTS_SOURCE, EdgarClient
from warren.data.fred import FredClient
from warren.data.http import FetchError
from warren.data.optional import AlphaVantageClient, FinnhubClient, FMPClient
from warren.data.yahoo import YahooClient

log = logging.getLogger(__name__)
DAY = 86400.0


@dataclass
class RawBundle:
    """Everything cached for a ticker (any age). Analysis never hits the network."""

    ticker: str
    facts: dict[str, Any] | None = None
    submissions: dict[str, Any] | None = None
    yahoo: dict[str, Any] | None = None
    fmp: dict[str, Any] | None = None
    av_price: float | None = None
    fetched_at: dict[str, float] = field(default_factory=dict)

    @property
    def complete(self) -> bool:
        return bool(self.facts and self.submissions and self.price)

    @property
    def price(self) -> float | None:
        if self.yahoo and self.yahoo.get("price"):
            return float(self.yahoo["price"])
        if self.fmp and self.fmp.get("price"):
            return float(self.fmp["price"])
        return self.av_price


class DataHub:
    def __init__(self, settings: Settings, secrets: Secrets, cache: Cache | None = None):
        self.settings, self.secrets = settings, secrets
        if settings.use_system_cert_store:
            ensure_system_certs(settings.data_path)
        self.cache = cache or Cache(settings.data_path / "warren_cache.sqlite")
        rl, ttl = settings.rate_limits, settings.cache
        self.edgar = EdgarClient(self.cache, secrets.sec_email, rl.edgar_requests_per_second, ttl.fundamentals_days,
                                 ttl.filings_text_days)
        self.yahoo = YahooClient(self.cache, rl.yahoo_delay_seconds, ttl.prices_days, ttl.fundamentals_days)
        self.fred = FredClient(self.cache, secrets.fred_key, ttl.macro_days)
        self.finnhub = FinnhubClient(self.cache, secrets.finnhub_key, rl.finnhub_per_minute, ttl.news_hours)
        self.fmp = FMPClient(self.cache, secrets.fmp_key, rl.fmp_daily_budget, ttl.prices_days)
        self.av = AlphaVantageClient(self.cache, secrets.alphavantage_key, rl.alphavantage_daily_budget)

    # ---------- freshness ----------
    def needs_fetch(self, ticker: str) -> bool:
        t = ticker.upper()
        ttl = self.settings.cache
        return not (
            self.cache.is_fresh(FACTS_SOURCE, t, ttl.fundamentals_days * DAY)
            and self.cache.is_fresh("edgar_submissions", t, ttl.fundamentals_days * DAY)
            and self.cache.is_fresh("yahoo", t, ttl.prices_days * DAY)
        )

    # ---------- fetching (network) ----------
    def fetch_ticker(self, ticker: str, force: bool = False) -> tuple[str, str]:
        """Fetch whatever is stale for one ticker. Returns (status, detail). Never raises."""
        t = ticker.upper()
        problems: list[str] = []
        try:
            self.edgar.facts(t, force=force)
            self.edgar.submissions(t, force=force)
        except FetchError as exc:
            problems.append(f"EDGAR: {exc}")
        except Exception as exc:  # defensive: bad data must not kill the queue
            log.exception("Unexpected EDGAR error for %s", t)
            problems.append(f"EDGAR: {type(exc).__name__}: {exc}")

        price_ok = False
        try:
            y = self.yahoo.bundle(t, force=force)
            price_ok = bool(y.get("price"))
            if y.get("errors"):
                log.info("%s yfinance notes: %s", t, "; ".join(y["errors"]))
        except FetchError as exc:
            problems.append(f"yfinance: {exc}")
        except Exception as exc:
            log.exception("Unexpected yfinance error for %s", t)
            problems.append(f"yfinance: {type(exc).__name__}: {exc}")

        if not price_ok and self.fmp.enabled:
            prof = self.fmp.profile(t)
            price_ok = bool(prof and prof.get("price"))
        if not price_ok and self.av.enabled:
            price_ok = self.av.quote(t) is not None

        raw = self.load(t)
        if raw.complete:
            return ("done", "; ".join(problems) or "ok")
        if raw.facts or raw.price:
            missing = [n for n, ok in (("fundamentals", raw.facts), ("filings index", raw.submissions), ("price", raw.price)) if not ok]
            return ("partial", f"missing {', '.join(missing)}. " + "; ".join(problems))
        return ("failed", "; ".join(problems) or "no data")

    # ---------- loading (cache only) ----------
    def load(self, ticker: str) -> RawBundle:
        t = ticker.upper()
        b = RawBundle(ticker=t)
        for src, attr in ((FACTS_SOURCE, "facts"), ("edgar_submissions", "submissions"), ("yahoo", "yahoo"),
                          ("fmp_profile", "fmp"), ("av_quote", "av_price")):
            hit = self.cache.get_any(src, t)
            if hit:
                setattr(b, attr, hit[0])
                b.fetched_at[src] = hit[1]
        return b

    def news(self, ticker: str) -> tuple[list[dict[str, Any]], str]:
        if self.finnhub.enabled:
            items = self.finnhub.news(ticker)
            if items:
                return items, "Finnhub"
        return self.yahoo.news(ticker, self.settings.cache.news_hours), "Yahoo Finance (via yfinance)"
