"""Simple point-in-time backtest of the screen vs SPY.

No look-ahead in fundamentals: at each rebalance date only EDGAR facts *filed* on/before that date are used,
and prices up to that date. Holdings: top-N ranked stocks, equal weight, held one year (total return via
adjusted closes), then rebalanced.

Honest caveats (shown in the UI): the universe is today's constituents (survivorship bias), DCF assumptions
are today's config, liquidity/market-cap filters can't be applied historically, and a handful of yearly
rebalances is far too few observations to conclude anything statistically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING

from warren.engine import analyze_bundle, score_universe
from warren.metrics.calc import adj_price_at

if TYPE_CHECKING:
    from warren.engine import Engine

log = logging.getLogger(__name__)

CAVEATS = [
    "Survivorship bias: the universe is *today's* list, so past losers that left the index are missing (flatters results).",
    "Today's DCF assumptions and weights are applied to the past.",
    "Liquidity and market-cap filters can't be applied historically and are skipped.",
    "Only one rebalance per year: very few observations; differences can be pure luck.",
    "Not a prediction of future returns.",
]


@dataclass
class YearResult:
    as_of: date
    picks: list[str]
    portfolio_return: float | None
    spy_return: float | None
    pick_returns: dict[str, float | None] = field(default_factory=dict)


@dataclass
class BacktestResult:
    years: list[YearResult]
    top_n: int
    universe_size: int
    caveats: list[str] = field(default_factory=lambda: list(CAVEATS))

    def cumulative(self) -> list[tuple[date, float, float]]:
        p, s = 1.0, 1.0
        out = []
        if self.years:
            out.append((self.years[0].as_of, 1.0, 1.0))
        for y in self.years:
            if y.portfolio_return is None or y.spy_return is None:
                continue
            p *= 1 + y.portfolio_return
            s *= 1 + y.spy_return
            out.append((date(y.as_of.year + 1, y.as_of.month, 1), p, s))
        return out

    def summary_text(self) -> str:
        lines = [f"Backtest: top {self.top_n} of {self.universe_size} tickers, yearly rebalance (equal weight)", ""]
        for y in self.years:
            pr = f"{y.portfolio_return:+.1%}" if y.portfolio_return is not None else "n/a"
            sr = f"{y.spy_return:+.1%}" if y.spy_return is not None else "n/a"
            lines.append(f"{y.as_of}  Warren {pr:>8}  SPY {sr:>8}  picks: {', '.join(y.picks)}")
        cum = self.cumulative()
        if len(cum) > 1:
            lines.append(f"\nGrowth of $1: Warren ${cum[-1][1]:.2f} vs SPY ${cum[-1][2]:.2f}")
        lines.append("\nCaveats:")
        lines += [f"- {c}" for c in self.caveats]
        return "\n".join(lines)


def run_backtest(engine: Engine, tickers: list[str], top_n: int = 10, start_year: int = 2016,
                 month: int = 4, progress=None) -> BacktestResult:
    raws = {t: engine.hub.load(t) for t in tickers}
    raws = {t: r for t, r in raws.items() if r.facts and r.yahoo and r.yahoo.get("history")}
    try:
        spy_hist = engine.hub.yahoo.spy_history()
    except Exception as exc:
        log.warning("SPY history unavailable: %s", exc)
        spy_hist = []
    sectors = engine._sectors
    today = date.today()
    years: list[YearResult] = []
    year_list = [y for y in range(start_year, today.year) if date(y + 1, month, 1) <= today]
    for i, yr in enumerate(year_list):
        # Monthly bars are dated the 1st but hold that month's *close*, so rebalance on the last day of the prior
        # month: the bar used is then a close that was actually known on the decision date.
        as_of = date(yr, month, 1) - timedelta(days=1)
        end = date(yr + 1, month, 1) - timedelta(days=1)
        if progress:
            progress(i, len(year_list), as_of)
        analyses = []
        for t, raw in raws.items():
            try:
                a = analyze_bundle(raw, engine.settings, None, as_of=as_of, sector_fallback=sectors)
            except Exception as exc:
                log.debug("backtest %s %s failed: %s", t, as_of, exc)
                continue
            if a.price:
                analyses.append(a)
        ranked = [a for a in score_universe(analyses, engine.settings) if not a.excluded][:top_n]
        rets: dict[str, float | None] = {}
        for a in ranked:
            hist = raws[a.ticker].yahoo["history"]
            p0, p1 = adj_price_at(hist, as_of), adj_price_at(hist, end)
            rets[a.ticker] = (p1 / p0 - 1) if p0 and p1 else None
        valid = [r for r in rets.values() if r is not None]
        port = sum(valid) / len(valid) if valid else None
        s0, s1 = adj_price_at(spy_hist, as_of), adj_price_at(spy_hist, end)
        spy = (s1 / s0 - 1) if s0 and s1 else None
        years.append(YearResult(as_of, [a.ticker for a in ranked], port, spy, rets))
    return BacktestResult(years, top_n, len(raws))
