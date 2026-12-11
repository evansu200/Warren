"""FRED macro context. Uses the free API key if present, else FRED's keyless CSV download."""

from __future__ import annotations

import io
import logging
from typing import Any

import pandas as pd

from warren.data.cache import Cache
from warren.data.http import FetchError, RateLimiter, get_json, get_text

log = logging.getLogger(__name__)

SERIES = {
    "DGS10": "10-Year Treasury yield",
    "DGS2": "2-Year Treasury yield",
    "FEDFUNDS": "Fed funds rate",
    "CPIAUCSL": "CPI (for YoY inflation)",
    "UNRATE": "Unemployment rate",
    "BAMLH0A0HYM2": "High-yield credit spread",
}
API = "https://api.stlouisfed.org/fred/series/observations"
CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"


class FredClient:
    def __init__(self, cache: Cache, api_key: str | None, ttl_days: float = 1):
        self.cache = cache
        self.key = api_key
        self.ttl = ttl_days * 86400
        self.limiter = RateLimiter(per_second=2)

    def series(self, sid: str) -> list[tuple[str, float]]:
        cached = self.cache.get("fred", sid, self.ttl)
        if cached is not None:
            return [tuple(x) for x in cached]
        try:
            if self.key:
                raw = get_json(API, params={"series_id": sid, "api_key": self.key, "file_type": "json",
                                            "observation_start": "2014-01-01"}, limiter=self.limiter, label=f"FRED {sid}")
                obs = [(o["date"], float(o["value"])) for o in raw.get("observations", []) if o["value"] not in (".", "")]
            else:
                txt = get_text(CSV, params={"id": sid, "cosd": "2014-01-01"}, limiter=self.limiter, label=f"FRED csv {sid}")
                df = pd.read_csv(io.StringIO(txt))
                df.columns = ["date", "value"]
                df["value"] = pd.to_numeric(df["value"], errors="coerce")
                obs = [(str(d), float(v)) for d, v in df.dropna().itertuples(index=False)]
            self.cache.put("fred", sid, obs)
            return obs
        except (FetchError, ValueError, KeyError) as exc:
            stale = self.cache.get_any("fred", sid)
            log.warning("FRED %s unavailable (%s)%s", sid, exc, "; using stale cache" if stale else "")
            return [tuple(x) for x in stale[0]] if stale else []

    def snapshot(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for sid in ("DGS10", "DGS2", "FEDFUNDS", "UNRATE", "BAMLH0A0HYM2"):
            s = self.series(sid)
            out[sid] = {"label": SERIES[sid], "value": s[-1][1] if s else None, "date": s[-1][0] if s else None,
                        "history": s[-260:] if sid == "DGS10" else s[-60:]}
        cpi = self.series("CPIAUCSL")
        if len(cpi) > 13:
            yoy = (cpi[-1][1] / cpi[-13][1] - 1) * 100
            out["CPI_YOY"] = {"label": "CPI inflation (YoY)", "value": round(yoy, 2), "date": cpi[-1][0],
                              "history": [(cpi[i][0], (cpi[i][1] / cpi[i - 12][1] - 1) * 100) for i in range(12, len(cpi))][-60:]}
        else:
            out["CPI_YOY"] = {"label": "CPI inflation (YoY)", "value": None, "date": None, "history": []}
        out["source"] = "FRED API" if self.key else "FRED public CSV (no key)"
        return out

    def ten_year(self) -> float | None:
        s = self.series("DGS10")
        return s[-1][1] / 100 if s else None
