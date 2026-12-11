"""yfinance wrapper. yfinance is unofficial: cache aggressively, be slow, and degrade gracefully."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

from warren.data.cache import Cache
from warren.data.http import FetchError

log = logging.getLogger(__name__)

DAY = 86400.0
INFO_FIELDS = [
    "longName", "shortName", "sector", "industry", "currentPrice", "regularMarketPrice", "previousClose",
    "marketCap", "enterpriseValue", "averageVolume", "averageDailyVolume10Day", "trailingPE", "forwardPE",
    "dividendYield", "beta", "currency", "country", "sharesOutstanding", "longBusinessSummary", "quoteType",
    "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "website",
]


def _clean(v: Any) -> Any:
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v


def quotes_from_bars(frames: dict[str, Any], fetched_at: float) -> dict[str, dict[str, Any]]:
    """Quotes from per-ticker intraday bar frames: last trade, day range/volume, and the prior session's last trade."""
    out: dict[str, dict[str, Any]] = {}
    for t, bars in frames.items():
        bars = bars.dropna(subset=["Close"])
        if bars.empty:
            continue
        last = bars.index[-1]
        dates = bars.index.date
        today = bars[dates == last.date()]
        prior = bars[dates < last.date()]
        tz = str(getattr(bars.index, "tz", "") or "")
        tz_label = {"America/New_York": "ET", "America/Chicago": "CT"}.get(tz, tz)
        q = {
            "ticker": t, "fetched_at": fetched_at, "price": float(bars["Close"].iloc[-1]),
            "quote_time": last.isoformat(), "quote_ts": float(last.timestamp()),
            "quote_time_display": f"{last.strftime('%b %d, %Y %H:%M')} {tz_label}".strip(),
            "day_high": float(today["High"].max()), "day_low": float(today["Low"].min()),
            "day_volume": float(today["Volume"].sum()),
        }
        if not prior.empty:
            q["previous_close"] = float(prior["Close"].iloc[-1])
            q["change_pct"] = q["price"] / q["previous_close"] - 1
        out[t] = q
    return out


class YahooClient:
    def __init__(self, cache: Cache, delay_seconds: float = 1.5, prices_ttl_days: float = 1,
                 fundamentals_ttl_days: float = 7):
        self.cache = cache
        self.delay = delay_seconds
        self.prices_ttl = prices_ttl_days * DAY
        self.fund_ttl = fundamentals_ttl_days * DAY
        self._last_call = 0.0

    def _pace(self) -> None:
        wait = self.delay - (time.monotonic() - self._last_call)
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()

    def bundle(self, ticker: str, force: bool = False) -> dict[str, Any]:
        """Price/info/history/splits (1-day TTL) + income statement cross-check (7-day TTL)."""
        key = ticker.upper()
        if not force:
            cached = self.cache.get("yahoo", key, self.prices_ttl)
            if cached is not None:
                return cached
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover
            raise FetchError("yfinance not installed") from exc

        self._pace()
        t = yf.Ticker(key)
        out: dict[str, Any] = {"ticker": key, "errors": []}

        try:
            info = t.info or {}
            out["info"] = {k: _clean(info.get(k)) for k in INFO_FIELDS}
        except Exception as exc:  # yfinance raises many types; never crash the run
            out["info"] = {}
            out["errors"].append(f"info: {type(exc).__name__}: {str(exc)[:120]}")

        try:
            hist = t.history(period="max", interval="1mo", auto_adjust=False, actions=False)
            if hist is not None and not hist.empty:
                hist = hist.dropna(subset=["Close"])
                out["history"] = [
                    [idx.strftime("%Y-%m-%d"), float(r["Close"]), float(r.get("Adj Close", r["Close"]))]
                    for idx, r in hist.iterrows()
                ]
        except Exception as exc:
            out["errors"].append(f"history: {type(exc).__name__}: {str(exc)[:120]}")

        try:
            splits = t.splits
            out["splits"] = [[d.strftime("%Y-%m-%d"), float(r)] for d, r in splits.items()] if splits is not None else []
        except Exception as exc:
            out["splits"] = []
            out["errors"].append(f"splits: {type(exc).__name__}")

        price = out["info"].get("currentPrice") or out["info"].get("regularMarketPrice")
        if not price:
            try:
                fi = t.fast_info
                price = _clean(float(fi["lastPrice"]))
                out["info"].setdefault("marketCap", _clean(float(fi["marketCap"])))
            except Exception:
                pass
        if not price and out.get("history"):
            price = out["history"][-1][1]
            out["errors"].append("price: using last monthly close (live quote unavailable)")
        out["price"] = price

        # income statement cross-check is slow-changing; reuse if fresh
        xc = None if force else self.cache.get("yahoo_xcheck", key, self.fund_ttl)
        if xc is None:
            xc = {}
            try:
                inc = t.income_stmt
                if inc is not None and not inc.empty:
                    for col in inc.columns:
                        yr = int(col.year) - (1 if col.month == 1 else 0)
                        rev = inc.loc["Total Revenue", col] if "Total Revenue" in inc.index else None
                        ni = inc.loc["Net Income", col] if "Net Income" in inc.index else None
                        xc[str(yr)] = {"revenue": _clean(float(rev)) if rev is not None else None,
                                       "net_income": _clean(float(ni)) if ni is not None else None}
                self.cache.put("yahoo_xcheck", key, xc)
            except Exception as exc:
                out["errors"].append(f"income_stmt: {type(exc).__name__}")
        out["xcheck"] = xc

        if not out.get("price") and not out.get("history"):
            stale = self.cache.get_any("yahoo", key)
            if stale:
                log.warning("%s: yfinance failed, using stale cached quote", key)
                data = stale[0]
                data.setdefault("errors", []).append("stale: yfinance unavailable, showing older cached data")
                return data
            raise FetchError(f"{key}: yfinance returned no price data ({'; '.join(out['errors'])[:200]})")
        self.cache.put("yahoo", key, out)
        return out

    def live_quote(self, ticker: str, ttl_seconds: float = 60) -> dict[str, Any]:
        """Latest trade from intraday 1-minute bars (free Yahoo data; may lag the exchange by up to ~15 minutes)."""
        key = ticker.upper()
        cached = self.cache.get("yahoo_live", key, ttl_seconds)
        if cached is not None:
            return cached
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover
            raise FetchError("yfinance not installed") from exc
        t = yf.Ticker(key)
        out: dict[str, Any] = {"ticker": key, "fetched_at": time.time()}
        try:
            bars = t.history(period="5d", interval="1m", auto_adjust=False, actions=False, prepost=False)
            bars = bars.dropna(subset=["Close"]) if bars is not None else bars
            if bars is not None and not bars.empty:
                last = bars.index[-1]
                out["price"] = float(bars["Close"].iloc[-1])
                out["quote_time"] = last.isoformat()
                out["quote_ts"] = float(last.timestamp())
                tz = str(getattr(bars.index, "tz", "") or "")
                tz_label = {"America/New_York": "ET", "America/Chicago": "CT"}.get(tz, tz)
                out["quote_time_display"] = f"{last.strftime('%b %d, %Y %H:%M')} {tz_label}".strip()
                today = bars[bars.index.date == last.date()]
                out["day_high"] = float(today["High"].max())
                out["day_low"] = float(today["Low"].min())
                out["day_volume"] = float(today["Volume"].sum())
        except Exception as exc:
            out["error"] = f"intraday: {type(exc).__name__}: {str(exc)[:120]}"
        try:
            fi = t.fast_info
            out["previous_close"] = _clean(float(fi["previousClose"]))
            out["market_cap"] = _clean(float(fi["marketCap"]))
            out["currency"] = fi["currency"]
            if "price" not in out:
                out["price"] = _clean(float(fi["lastPrice"]))
        except Exception as exc:
            out.setdefault("error", f"fast_info: {type(exc).__name__}")
        if not out.get("price"):
            raise FetchError(f"{key}: no live quote available ({out.get('error', 'unknown')})")
        if out.get("previous_close"):
            out["change_pct"] = out["price"] / out["previous_close"] - 1
        self.cache.put("yahoo_live", key, out)
        return out

    def live_quotes(self, tickers: list[str]) -> dict[str, dict[str, Any]]:
        """Latest trade for many tickers in one batched request (1-minute bars). Missing tickers are omitted."""
        if not tickers:
            return {}
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover
            raise FetchError("yfinance not installed") from exc
        syms = [t.upper() for t in tickers]
        try:
            df = yf.download(syms, period="5d", interval="1m", group_by="ticker", auto_adjust=False, prepost=False,
                             threads=True, progress=False)
        except Exception as exc:
            raise FetchError(f"batch quote failed: {type(exc).__name__}: {str(exc)[:120]}") from exc
        if df is None or df.empty:
            raise FetchError("batch quote returned no data")
        frames = {t: df[t] for t in syms if t in df.columns.get_level_values(0)} if df.columns.nlevels > 1 else {syms[0]: df}
        out = quotes_from_bars(frames, time.time())
        for t, q in out.items():
            self.cache.put("yahoo_live", t, q)
        return out

    def news(self, ticker: str, ttl_hours: float = 12) -> list[dict[str, Any]]:
        key = ticker.upper()
        cached = self.cache.get("yahoo_news", key, ttl_hours * 3600)
        if cached is not None:
            return cached
        items: list[dict[str, Any]] = []
        try:
            import yfinance as yf

            self._pace()
            for n in (yf.Ticker(key).news or [])[:10]:
                c = n.get("content", n)
                items.append({
                    "headline": c.get("title"),
                    "source": (c.get("provider") or {}).get("displayName") if isinstance(c.get("provider"), dict) else c.get("publisher"),
                    "date": c.get("pubDate") or c.get("providerPublishTime"),
                    "url": ((c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else c.get("link")),
                })
            items = [i for i in items if i["headline"]]
            self.cache.put("yahoo_news", key, items)
        except Exception as exc:
            log.info("%s: yfinance news unavailable (%s)", key, exc)
        return items

    def spy_history(self) -> list[list]:
        return self.bundle("SPY").get("history", [])
