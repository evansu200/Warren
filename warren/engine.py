"""The core engine. CLI and UI both call this; the UI never re-implements any logic.

analyze_bundle()  -> one ticker from cached raw data (no network), optionally "as of" a past date.
score_universe()  -> sector-relative metrics, hard filters, scores, verdicts, ranking.
Engine            -> convenience wrapper holding settings + data hub.
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import statistics
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

from warren.config import Secrets, Settings, load_secrets, load_settings
from warren.data.fundamentals import build_annual
from warren.data.hub import DataHub, RawBundle
from warren.data.queue import QueueResult, run_queue
from warren.data.universe import load_universe, sp500_sectors
from warren.fmt import big, money, mult, pct
from warren.metrics.build import MarketData, Metrics, compute_metrics
from warren.metrics.calc import is_num, price_at
from warren.scoring.filters import hard_filters
from warren.scoring.score import ScoreResult, score_metrics
from warren.scoring.thesis import Thesis, build_thesis
from warren.scoring.verdicts import EXCLUDED, Verdict, verdict_for
from warren.valuation.dcf import DCFInputs, DCFResult, run_dcf

log = logging.getLogger(__name__)


@dataclass
class StockAnalysis:
    ticker: str
    name: str
    sector: str
    industry: str
    sic: int | None
    sic_description: str | None
    price: float | None
    annual: pd.DataFrame
    metrics: Metrics
    dcf: DCFResult
    dcf_inputs: DCFInputs | None
    exclusions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    green_flags: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    score: ScoreResult | None = None
    verdict: Verdict = EXCLUDED
    rank: int | None = None
    timestamps: dict[str, float] = field(default_factory=dict)
    business_summary: str | None = None
    qualitative: dict[str, Any] | None = None
    thesis: Thesis | None = None

    @property
    def m(self) -> dict[str, Any]:
        return self.metrics.summary

    @property
    def excluded(self) -> bool:
        return bool(self.exclusions)

    @property
    def total_score(self) -> float | None:
        return self.score.total if self.score else None

    def oldest_timestamp(self) -> float | None:
        return min(self.timestamps.values()) if self.timestamps else None

    def row(self) -> dict[str, Any]:
        m = self.m
        comps = self.score.component_scores() if self.score else {}
        return {
            "rank": self.rank,
            "ticker": self.ticker,
            "company": self.name,
            "sector": self.sector,
            "score": round(self.total_score, 1) if self.total_score is not None else None,
            "verdict": f"{self.verdict.icon} {self.verdict.label}",
            "excluded": self.excluded,
            "exclusion_reasons": " | ".join(self.exclusions),
            "business_quality": round(comps.get("business_quality", 0), 1) if comps else None,
            "financial_strength": round(comps.get("financial_strength", 0), 1) if comps else None,
            "capital_allocation": round(comps.get("capital_allocation", 0), 1) if comps else None,
            "valuation": round(comps.get("valuation", 0), 1) if comps else None,
            "price": self.price,
            "iv_bear": self.dcf.iv("bear"),
            "iv_base": self.dcf.iv("base"),
            "iv_bull": self.dcf.iv("bull"),
            "margin_of_safety": self.dcf.mos("base"),
            "roe_median": m.get("roe_median"),
            "roic_median": m.get("roic_median"),
            "gross_margin_median": m.get("gross_margin_median"),
            "operating_margin_median": m.get("operating_margin_median"),
            "revenue_cagr": m.get("revenue_cagr"),
            "eps_cagr": m.get("eps_cagr"),
            "debt_to_equity": m.get("debt_to_equity"),
            "net_debt_to_ebitda": m.get("net_debt_to_ebitda"),
            "interest_coverage": m.get("interest_coverage"),
            "share_cagr": m.get("share_cagr"),
            "pe": m.get("pe"),
            "p_fcf": m.get("p_fcf"),
            "ev_ebit": m.get("ev_ebit"),
            "owner_earnings_yield": m.get("owner_earnings_yield"),
            "market_cap": m.get("market_cap"),
            "years_of_data": m.get("years_of_data"),
            "warnings": len(self.warnings),
        }


# ---------------------------------------------------------------------------
# Single-ticker analysis (pure: cached data in, analysis out)
# ---------------------------------------------------------------------------
def analyze_bundle(
    raw: RawBundle,
    settings: Settings,
    treasury_10y: float | None = None,
    as_of: date | None = None,
    sector_fallback: dict[str, str] | None = None,
) -> StockAnalysis:
    t = raw.ticker
    y = raw.yahoo or {}
    info = y.get("info") or {}
    sub = raw.submissions or {}
    warnings: list[str] = []

    history = y.get("history") or []
    if as_of is not None:
        history = [h for h in history if h[0] <= as_of.isoformat()]
        price = price_at(history, as_of)
        market = MarketData(price=price, market_cap=None, avg_volume=None, history=history)
    else:
        price = raw.price
        mcap = info.get("marketCap") or (raw.fmp or {}).get("marketCap")
        vol = info.get("averageVolume") or (raw.fmp or {}).get("averageVolume")
        market = MarketData(price=price, market_cap=mcap, avg_volume=vol, history=history)
        if not raw.yahoo or not raw.yahoo.get("price"):
            if raw.fmp and raw.fmp.get("price"):
                warnings.append("Price from Financial Modeling Prep (yfinance unavailable).")
            elif raw.av_price:
                warnings.append("Price from Alpha Vantage (yfinance unavailable).")
        for e in y.get("errors", []):
            if e.startswith(("stale", "price")):
                warnings.append(f"yfinance: {e}")

    annual = build_annual(raw.facts or {}, y.get("splits"), as_of=as_of)
    warnings.extend(annual.warnings)
    metrics = compute_metrics(annual.table, market)
    warnings.extend(metrics.notes)
    m = metrics.summary

    if as_of is None:
        warnings.extend(crosscheck(annual.table, y.get("xcheck") or {}, settings.crosscheck_tolerance))
        if m.get("latest_fiscal_year") and m["latest_fiscal_year"] < date.today().year - 2:
            warnings.append(f"Latest annual data is FY{m['latest_fiscal_year']}: filings may be stale or the company changed filers.")

    # ---- DCF ----
    growth_candidates = [g for g in (m.get("revenue_cagr"), m.get("owner_earnings_cagr")) if g is not None]
    hist_growth = min(growth_candidates) if growth_candidates else None
    base_oe = m.get("owner_earnings_avg3") if settings.dcf.base_earnings == "avg3" else m.get("owner_earnings_latest")
    net_debt = m.get("net_debt_latest")
    dcf_inputs = None
    if not is_num(net_debt):
        net_debt = 0.0
        warnings.append("Net debt unknown: DCF treats it as zero (optimistic if the company has unreported debt).")
    dcf_inputs = DCFInputs(base_owner_earnings=base_oe, shares=m.get("shares_current"), net_debt=float(net_debt),
                           historical_growth=hist_growth, history_years=m.get("years_of_data") or 0,
                           price=price, treasury_10y=None if as_of else treasury_10y)
    dcf = run_dcf(dcf_inputs, settings.dcf)
    m["mos_base"] = dcf.mos("base")
    m["mos_bear"] = dcf.mos("bear")

    # GICS (bundled S&P list) first so sector medians compare like with like
    sector = (sector_fallback or {}).get(t) or info.get("sector") or (raw.fmp or {}).get("sector") or sub.get("sic_description") or "Unknown"
    exclusions = hard_filters(m, sub.get("sic"), sub.get("sic_description"), settings.filters, has_price=bool(price))
    if not raw.facts:
        exclusions.insert(0, "No SEC EDGAR fundamentals cached yet (still loading, or not an SEC filer).")

    a = StockAnalysis(
        ticker=t,
        name=info.get("longName") or info.get("shortName") or sub.get("name") or (raw.facts or {}).get("entity") or t,
        sector=sector,
        industry=info.get("industry") or (raw.fmp or {}).get("industry") or sub.get("sic_description") or "",
        sic=sub.get("sic"),
        sic_description=sub.get("sic_description"),
        price=price,
        annual=annual.table,
        metrics=metrics,
        dcf=dcf,
        dcf_inputs=dcf_inputs,
        exclusions=exclusions,
        warnings=warnings,
        timestamps=dict(raw.fetched_at),
        business_summary=info.get("longBusinessSummary"),
    )
    a.green_flags, a.red_flags = flags(a)
    a.risks = what_could_go_wrong(a, treasury_10y)
    return a


def crosscheck(annual: pd.DataFrame, xc: dict[str, dict[str, float | None]], tol: float) -> list[str]:
    out = []
    if annual is None or annual.empty or not xc:
        return out
    for yr, vals in xc.items():
        try:
            fy = int(yr)
        except ValueError:
            continue
        if fy not in annual.index:
            continue
        for k, label in (("revenue", "Revenue"), ("net_income", "Net income")):
            e, yv = annual.at[fy, k], vals.get(k)
            if is_num(e) and is_num(yv) and e != 0:
                diff = abs(e - yv) / abs(e)
                if diff > tol:
                    out.append(f"Cross-check FY{fy} {label}: EDGAR {big(e)} vs yfinance {big(yv)} ({diff:.0%} apart).")
    return out


def flags(a: StockAnalysis) -> tuple[list[str], list[str]]:
    m = a.m
    g, r = [], []

    def v(k):
        x = m.get(k)
        return x if is_num(x) else None

    if (x := v("roic_median")) is not None:
        (g if x >= 0.15 else r if x < 0.08 else []).append(f"ROIC median {pct(x)}" + (" (moat-like)" if x >= 0.15 else " (below cost of capital)"))
    if (x := v("roe_pct_years_above_15")) is not None and x >= 0.8 and not m.get("negative_equity"):
        g.append(f"ROE above 15% in {pct(x, 0)} of years")
    if (x := v("gross_margin_median")) is not None and x >= 0.4 and (v("gross_margin_std") or 1) < 0.04:
        g.append(f"High, stable gross margin ({pct(x)}): pricing power")
    if (x := v("operating_margin_std")) is not None and x > 0.06:
        r.append(f"Volatile operating margins (std {pct(x)})")
    if (x := v("revenue_cagr")) is not None:
        if x < 0:
            r.append(f"Revenue shrinking ({pct(x)}/yr)")
        elif x >= 0.08:
            g.append(f"Revenue compounding at {pct(x)}/yr")
    if (x := v("net_debt_latest")) is not None and x < 0:
        g.append(f"Net cash of {big(-x)}")
    if (x := v("net_debt_to_ebitda")) is not None and x > 2.5:
        r.append(f"Net debt/EBITDA {mult(x)}")
    if (x := v("interest_coverage")) is not None and x < 5:
        r.append(f"Thin interest coverage ({mult(x)})")
    if (x := v("share_cagr")) is not None:
        if x <= -0.01:
            g.append(f"Shrinking share count ({pct(x)}/yr): buybacks")
        elif x >= 0.01:
            r.append(f"Dilution: share count growing {pct(x)}/yr")
    if (x := v("fcf_positive_years_frac")) is not None and x == 1.0:
        g.append("Positive free cash flow every year on record")
    if (x := v("fcf_conversion_median")) is not None and x < 0.7:
        r.append(f"Low FCF conversion ({pct(x, 0)} of net income)")
    if (x := v("payout_ratio_fcf")) is not None and x > 1.0:
        r.append(f"Dividend exceeds free cash flow ({pct(x, 0)} payout)")
    if (x := v("pe_vs_history")) is not None:
        if x > 1.3:
            r.append(f"P/E {pct(x - 1, 0)} above its own 10y median")
        elif x < 0.8:
            g.append(f"P/E {pct(1 - x, 0)} below its own 10y median")
    if (x := v("retained_earnings_test")) is not None:
        if x >= 1.5:
            g.append(f"Each retained $1 became {money(x)} of market value")
        elif x < 0.8:
            r.append(f"Each retained $1 became only {money(x)} of market value")
    mos = a.dcf.mos("base")
    if mos is not None and mos >= 0.25:
        g.append(f"Margin of safety {pct(mos, 0)} vs base-case value")
    elif mos is not None and mos < -0.25:
        r.append(f"Price {pct(-mos, 0)} above base-case intrinsic value")
    if m.get("negative_equity"):
        r.append("Negative shareholders' equity (buybacks/debt exceed book)")
    # the bull case is optimistic by design; only flags that touch the base/bear view are red flags
    for f in a.dcf.aggressive_flags:
        if not f.startswith("bull:"):
            r.append(f"Valuation: {f}")
    return g, r


def what_could_go_wrong(a: StockAnalysis, treasury: float | None) -> list[str]:
    m = a.m
    out = []
    lom, mom = m.get("operating_margin_latest"), m.get("operating_margin_median")
    if is_num(lom) and is_num(mom) and mom > 0 and lom > mom * 1.2:
        out.append(f"Margins may mean-revert: latest operating margin {pct(lom)} vs 10y median {pct(mom)}.")
    base = a.dcf.scenarios.get("base")
    bear = a.dcf.scenarios.get("bear")
    if base and bear and bear.intrinsic_value_per_share is not None:
        out.append(
            f"Growth disappoints: base case assumes {pct(base.growth)}/yr; at the bear case ({pct(bear.growth)}/yr, "
            f"{pct(bear.discount_rate)} discount) value falls to {money(bear.intrinsic_value_per_share)}."
        )
    if is_num(m.get("net_debt_to_ebitda")) and m["net_debt_to_ebitda"] > 1.5:
        out.append(f"Leverage ({mult(m['net_debt_to_ebitda'])} net debt/EBITDA) amplifies any downturn"
                   + (f"; 10y Treasury is {pct(treasury)}." if treasury else "."))
    if is_num(m.get("buybacks_total")) and is_num(m.get("pe_vs_history")) and m["pe_vs_history"] > 1.2 and m["buybacks_total"] > 0:
        out.append("Buybacks done at above-average multiples transfer value to selling shareholders.")
    if is_num(m.get("revenue_growth_std")) and m["revenue_growth_std"] > 0.15:
        out.append("Revenue is cyclical/lumpy: a 10-year average may hide a deep trough.")
    out.append(f"Data lag: analysis uses fiscal-year data through FY{m.get('latest_fiscal_year', '?')}; anything since is not reflected.")
    out.append("Owner earnings assume maintenance capex = min(capex, D&A); true reinvestment needs may be higher.")
    out.append("Moat erosion, regulation, customer concentration, and management changes are invisible in the numbers: read the 10-K risk factors.")
    if a.warnings:
        out.append(f"{len(a.warnings)} data-quality warning(s) for this ticker; see the warnings list.")
    return out


def reprice(a: StockAnalysis, price: float) -> StockAnalysis:
    """Copy of an analysis at a new market price. Intrinsic values are unchanged (they come from filings);
    margin of safety, multiples, and yields are recomputed. Re-run score_universe to re-score and re-rank."""
    old = a.price
    live = copy.copy(a)
    live.price = price
    m = dict(a.m)
    if old and price and old > 0:
        k = price / old
        for key in ("pe", "p_fcf", "pe_vs_history", "p_fcf_vs_history"):
            if is_num(m.get(key)):
                m[key] = m[key] * k
        for key in ("owner_earnings_yield", "fcf_yield"):
            if is_num(m.get(key)):
                m[key] = m[key] / k
        if is_num(m.get("market_cap")):
            new_cap = m["market_cap"] * k
            if is_num(m.get("enterprise_value")):
                ev = m["enterprise_value"] + new_cap - m["market_cap"]
                if is_num(m.get("ev_ebit")) and m["enterprise_value"]:
                    m["ev_ebit"] = m["ev_ebit"] * ev / m["enterprise_value"]
                    if is_num(m.get("ev_ebit_hist_median")) and m["ev_ebit_hist_median"]:
                        m["ev_ebit_vs_history"] = m["ev_ebit"] / m["ev_ebit_hist_median"]
                m["enterprise_value"] = ev
            m["market_cap"] = new_cap
        if is_num(m.get("avg_dollar_volume")):
            m["avg_dollar_volume"] = m["avg_dollar_volume"] * k
    m["price"] = price
    scen = {}
    for name, s in a.dcf.scenarios.items():
        iv = s.intrinsic_value_per_share
        scen[name] = dataclasses.replace(s, margin_of_safety=(iv - price) / iv if iv and iv > 0 else -1.0)
    live.dcf = dataclasses.replace(a.dcf, scenarios=scen)
    m["mos_base"], m["mos_bear"] = live.dcf.mos("base"), live.dcf.mos("bear")
    live.metrics = dataclasses.replace(a.metrics, summary=m)
    if a.dcf_inputs:
        live.dcf_inputs = dataclasses.replace(a.dcf_inputs, price=price)
    return live


# ---------------------------------------------------------------------------
# Universe scoring
# ---------------------------------------------------------------------------
def score_universe(analyses: list[StockAnalysis], settings: Settings, weights: dict[str, float] | None = None,
                   qual_adjustments: dict[str, float] | None = None) -> list[StockAnalysis]:
    weights = weights or settings.weights.model_dump()
    by_sector: dict[str, list[float]] = {}
    for a in analyses:
        ev = a.m.get("ev_ebit")
        if not a.excluded and is_num(ev) and ev > 0:
            by_sector.setdefault(a.sector, []).append(ev)
    for a in analyses:
        peers = by_sector.get(a.sector, [])
        ev = a.m.get("ev_ebit")
        a.m["sector_ev_ebit_median"] = statistics.median(peers) if len(peers) >= 3 else None
        a.m["sector_peer_count"] = len(peers)
        a.m["ev_ebit_vs_sector"] = (ev / a.m["sector_ev_ebit_median"]) if is_num(ev) and a.m["sector_ev_ebit_median"] else None
        a.score = score_metrics(a.m, weights, settings.missing_metric_points)
        if qual_adjustments and settings.llm_provider != "none" and a.ticker in qual_adjustments:
            cap = settings.qualitative_max_adjustment
            a.score.qual_adjustment = max(-cap, min(cap, qual_adjustments[a.ticker]))
        c = a.score.component_scores()
        a.verdict = verdict_for(a.score.total, c["business_quality"], c["valuation"], a.dcf.mos("base"), a.excluded)
    ranked = sorted([a for a in analyses if not a.excluded], key=lambda a: a.score.total, reverse=True)
    for i, a in enumerate(ranked, 1):
        a.rank = i
    for i, a in enumerate(ranked):
        a.thesis = build_thesis(
            a, settings.dcf, len(ranked),
            above=ranked[i - 1] if i > 0 else None,
            below=ranked[i + 1] if i + 1 < len(ranked) else None,
            treasury=a.dcf_inputs.treasury_10y if a.dcf_inputs else None,
        )
    for a in analyses:
        if a.excluded:
            a.rank = None
            a.thesis = None
    return ranked + sorted([a for a in analyses if a.excluded], key=lambda a: a.ticker)


@dataclass
class RunResult:
    analyses: list[StockAnalysis]
    universe: list[str]
    queue: QueueResult | None
    not_loaded: list[str]
    macro: dict[str, Any]
    generated_at: datetime
    settings: Settings

    @property
    def ranked(self) -> list[StockAnalysis]:
        return [a for a in self.analyses if not a.excluded]

    @property
    def excluded(self) -> list[StockAnalysis]:
        return [a for a in self.analyses if a.excluded]


class Engine:
    def __init__(self, settings: Settings | None = None, secrets: Secrets | None = None):
        self.settings = settings or load_settings()
        self.secrets = secrets or load_secrets()
        self.hub = DataHub(self.settings, self.secrets)
        self._sectors = sp500_sectors()

    @property
    def cache(self):
        return self.hub.cache

    def universe(self, name: str | None = None) -> list[str]:
        return load_universe(name or self.settings.universe)

    def fetch(self, tickers: list[str], max_fetch: int | None = None, force: bool = False, **kw) -> QueueResult:
        return run_queue(self.hub, tickers, max_fetch=max_fetch, force=force, **kw)

    def treasury(self) -> float | None:
        try:
            return self.hub.fred.ten_year()
        except Exception:
            return None

    def macro(self) -> dict[str, Any]:
        try:
            return self.hub.fred.snapshot()
        except Exception as exc:
            log.warning("Macro snapshot failed: %s", exc)
            return {}

    def analyze(self, ticker: str, treasury: float | None = None) -> StockAnalysis:
        return analyze_bundle(self.hub.load(ticker), self.settings, treasury, sector_fallback=self._sectors)

    def analyze_loaded(self, tickers: list[str], treasury: float | None = None) -> tuple[list[StockAnalysis], list[str]]:
        out, not_loaded = [], []
        for t in tickers:
            raw = self.hub.load(t)
            if not raw.facts and not raw.yahoo:
                not_loaded.append(t)
                continue
            try:
                out.append(analyze_bundle(raw, self.settings, treasury, sector_fallback=self._sectors))
            except Exception as exc:  # never let one ticker kill the run
                log.exception("Analysis failed for %s", t)
                self.cache.queue_set(t, "failed", f"analysis error: {type(exc).__name__}: {exc}")
                not_loaded.append(t)
        return out, not_loaded

    def run(self, universe: str | list[str] | None = None, fetch: bool = True, max_fetch: int | None = None,
            weights: dict[str, float] | None = None, record: bool = True) -> RunResult:
        tickers = universe if isinstance(universe, list) else self.universe(universe)
        q = None
        if fetch:
            q = self.fetch(tickers, max_fetch=max_fetch if max_fetch is not None else self.settings.rate_limits.fetch_batch_size)
        macro = self.macro()
        treasury = (macro.get("DGS10", {}).get("value") or 0) / 100 or None
        analyses, not_loaded = self.analyze_loaded(tickers, treasury)
        quals = self.load_qualitative([a.ticker for a in analyses]) if self.settings.llm_provider != "none" else None
        analyses = score_universe(analyses, self.settings, weights, quals)
        if record:
            self.record(analyses)
        return RunResult(analyses, tickers, q, not_loaded, macro, datetime.now(), self.settings)

    def record(self, analyses: list[StockAnalysis]) -> None:
        self.cache.record_scores([
            {"ticker": a.ticker, "score": a.total_score, "margin_of_safety": a.dcf.mos("base"), "price": a.price,
             "verdict": a.verdict.label}
            for a in analyses if a.score
        ])

    def load_qualitative(self, tickers: list[str]) -> dict[str, float]:
        out = {}
        for t in tickers:
            q = self.cache.get_any("llm_assessment", f"{self.settings.llm_provider}:{t}")
            if q and isinstance(q[0], dict) and is_num(q[0].get("score_adjustment")):
                out[t] = float(q[0]["score_adjustment"])
        return out


def ts_str(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "never"


def now_ts() -> float:
    return time.time()
