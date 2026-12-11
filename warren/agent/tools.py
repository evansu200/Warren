"""Data tools the chat agent can call. Every number an answer uses must come from one of these.

Each tool returns a JSON-serializable dict with a `source` and an `as_of` so answers can cite freshness.
Prices come from a live quote at question time; fundamentals come from Warren's cached SEC data.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from warren.engine import Engine, StockAnalysis, score_universe
from warren.engine import reprice as with_live_price
from warren.fmt import big, money, mult, pct
from warren.metrics.calc import is_num
from warren.scoring.score import RULES
from warren.scoring.thesis import build_thesis
from warren.valuation.dcf import implied_growth

log = logging.getLogger(__name__)

DELAY_NOTE = "Free Yahoo Finance data; quotes can lag the exchange by up to ~15 minutes."


def _ts(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else None


class Toolbox:
    def __init__(self, engine: Engine, analyses: Callable[[], list[StockAnalysis]], settings=None):
        self.engine = engine
        self.settings = settings or engine.settings
        self._analyses = analyses
        self._standalone: dict[str, StockAnalysis] = {}
        self.log: list[dict[str, Any]] = []  # every call made, for the UI's "data Warren looked up"

    # ----------------------------------------------------------------- helpers
    def ranked(self) -> list[StockAnalysis]:
        return [a for a in self._analyses() if not a.excluded]

    def all_loaded(self) -> list[StockAnalysis]:
        return self._analyses()

    def resolve(self, text: str) -> str | None:
        """Ticker from a ticker or company name."""
        if not text:
            return None
        q = text.strip().upper().lstrip("$").replace(".", "-")
        loaded = {a.ticker: a for a in self.all_loaded()}
        if q in loaded:
            return q
        try:
            tmap = self.engine.hub.edgar.ticker_map()
        except Exception:
            tmap = {}
        if q in tmap:
            return q
        name = text.strip().lower()
        for a in loaded.values():
            if name and name in a.name.lower():
                return a.ticker
        for t, v in tmap.items():
            if name and re.search(rf"\b{re.escape(name)}\b", v["name"].lower()):
                return t
        return None

    def analysis(self, ticker: str) -> StockAnalysis | None:
        for a in self.all_loaded():
            if a.ticker == ticker:
                return a
        if ticker in self._standalone:
            return self._standalone[ticker]
        hub = self.engine.hub
        if hub.needs_fetch(ticker):
            status, detail = hub.fetch_ticker(ticker)
            log.info("agent fetched %s: %s (%s)", ticker, status, detail)
        raw = hub.load(ticker)
        if not raw.facts and not raw.yahoo:
            return None
        a = self.engine.analyze(ticker, self.engine.treasury())
        score_universe([a], self.settings)
        self._standalone[ticker] = a
        return a

    def _quote(self, ticker: str) -> dict[str, Any] | None:
        try:
            return self.engine.hub.yahoo.live_quote(ticker, self.settings.live_quote_seconds)
        except Exception as exc:
            log.info("live quote failed for %s: %s", ticker, exc)
            return None

    @staticmethod
    def _quote_view(q: dict[str, Any] | None) -> dict[str, Any]:
        if not q:
            return {"live_quote": "unavailable (Yahoo did not respond); figures below use the last cached close"}
        age_min = (q["fetched_at"] - q["quote_ts"]) / 60 if q.get("quote_ts") and q.get("fetched_at") else None
        status = ("market closed or no recent trades: this is the last trade" if age_min is not None and age_min > 20
                  else "live (intraday)")
        return {
            "price": money(q["price"]),
            "change_today": pct(q.get("change_pct"), 2, signed=True) if q.get("change_pct") is not None else "—",
            "previous_close": money(q.get("previous_close")),
            "day_range": f"{money(q.get('day_low'))} – {money(q.get('day_high'))}" if q.get("day_low") else "—",
            "last_trade_time": q.get("quote_time_display") or q.get("quote_time", "unknown"),
            "status": status,
            "fetched_at": _ts(q.get("fetched_at")),
            "note": DELAY_NOTE,
        }

    def _live(self, a: StockAnalysis) -> tuple[StockAnalysis, dict[str, Any] | None]:
        q = self._quote(a.ticker)
        if q and q.get("price"):
            return with_live_price(a, q["price"]), q
        return a, None

    # ------------------------------------------------------------------- tools
    def get_live_quote(self, ticker: str) -> dict[str, Any]:
        t = self.resolve(ticker)
        if not t:
            return {"error": f"Unknown ticker or company: {ticker!r}"}
        q = self._quote(t)
        if not q:
            return {"ticker": t, "error": "No live quote available right now (Yahoo did not respond)."}
        return {"ticker": t, "source": "Yahoo Finance via yfinance (1-minute bars)", **self._quote_view(q)}

    def get_stock_analysis(self, ticker: str) -> dict[str, Any]:
        t = self.resolve(ticker)
        if not t:
            return {"error": f"Unknown ticker or company: {ticker!r}"}
        a = self.analysis(t)
        if a is None:
            return {"ticker": t, "error": "insufficient data: no SEC filings or market data could be loaded."}
        live, q = self._live(a)
        m = live.m
        out: dict[str, Any] = {
            "ticker": t, "company": a.name, "sector": a.sector, "industry": a.industry,
            "live_quote": self._quote_view(q),
            "fundamentals_source": f"SEC EDGAR 10-K data through FY{m.get('latest_fiscal_year')} "
                                   f"({m.get('years_of_data')} years), fetched {_ts(a.oldest_timestamp())}",
        }
        if a.excluded:
            out["warren_verdict"] = "Too Hard Pile (excluded by a hard filter)"
            out["exclusion_reasons"] = a.exclusions
            return out
        n = len(self.ranked())
        out["warren_score"] = {
            "score": f"{a.total_score:.1f}/100",
            "rank": f"#{a.rank} of {n}" if a.ticker in {x.ticker for x in self.ranked()} else "not in the loaded universe",
            "verdict": f"{a.verdict.icon} {a.verdict.label}",
            "components": {c.label: f"{c.score:.0f}/100 (data coverage {c.coverage:.0%})" for c in a.score.components.values()},
            "note": f"Score computed at the last cached close ({money(a.price)}); valuation below is re-priced at the live price.",
        }
        if live.dcf.valid:
            base = live.dcf.scenarios["base"]
            g = implied_growth(live.dcf_inputs, self.settings.dcf, base.discount_rate) if live.dcf_inputs else None
            out["valuation_at_live_price"] = {
                "intrinsic_value_per_share": {s.name: money(s.intrinsic_value_per_share) for s in live.dcf.scenarios.values()},
                "margin_of_safety": {s.name: pct(s.margin_of_safety, 0, signed=True) for s in live.dcf.scenarios.values()},
                "assumptions": {s.name: f"growth {pct(s.growth)} for {self.settings.dcf.high_growth_years}y, discount "
                                        f"{pct(s.discount_rate)}, terminal {pct(s.terminal_growth)}" for s in live.dcf.scenarios.values()},
                "growth_implied_by_price": pct(g) if g is not None else "outside -10%..40%/yr",
                "historical_growth": pct(live.dcf_inputs.historical_growth) if live.dcf_inputs else "—",
                "aggressive_assumption_flags": live.dcf.aggressive_flags,
            }
        else:
            out["valuation_at_live_price"] = "insufficient data: " + "; ".join(live.dcf.notes)
        out["key_metrics"] = {
            "ROIC (10y median)": pct(m.get("roic_median")), "ROE (10y median)": pct(m.get("roe_median")),
            "Gross margin (median)": pct(m.get("gross_margin_median")), "Operating margin (median)": pct(m.get("operating_margin_median")),
            "Revenue CAGR": pct(m.get("revenue_cagr")), "EPS CAGR": pct(m.get("eps_cagr")),
            "Net debt / EBITDA": mult(m.get("net_debt_to_ebitda")), "Interest coverage": mult(m.get("interest_coverage")),
            "Share count change per year": pct(m.get("share_cagr"), signed=True),
            "P/E (live)": mult(m.get("pe")), "P/E 10y median": mult(m.get("pe_hist_median")),
            "P/FCF (live)": mult(m.get("p_fcf")), "EV/EBIT (live)": mult(m.get("ev_ebit")),
            "Owner-earnings yield (live)": pct(m.get("owner_earnings_yield")),
            "Market cap (live)": big(m.get("market_cap")),
        }
        if a.score:
            th = build_thesis(live, self.settings.dcf, n, treasury=live.dcf_inputs.treasury_10y if live.dcf_inputs else None)
            out["thesis"] = {
                "why_it_ranks_here": (a.thesis.headline if a.thesis else th.headline),
                "vs_neighbors": a.thesis.vs_neighbors if a.thesis else [],
                "case_for": th.case_for, "what_price_implies": th.price_implies,
                "what_could_make_this_wrong": th.watch_outs, "bottom_line": th.bottom_line,
            }
        if a.warnings:
            out["data_quality_warnings"] = a.warnings[:5]
        return out

    def get_leaderboard(self, top_n: int = 10, sort_by: str = "score", verdict: str | None = None) -> dict[str, Any]:
        rows = self.ranked()
        if verdict:
            rows = [a for a in rows if verdict.lower() in a.verdict.label.lower()]
        if sort_by == "margin_of_safety":
            rows = sorted(rows, key=lambda a: a.dcf.mos("base") if a.dcf.mos("base") is not None else -9, reverse=True)
        top_n = max(1, min(int(top_n or 10), 30))
        ts = [a.oldest_timestamp() for a in rows if a.oldest_timestamp()]
        return {
            "source": "Warren's ranking of the loaded universe",
            "prices_as_of": f"last data refresh ({_ts(min(ts)) if ts else 'unknown'})",
            "note": "Prices here are from the last refresh; live prices are available per stock.",
            "universe_size": len(self.all_loaded()), "ranked": len(self.ranked()),
            "rows": [{
                "rank": a.rank, "ticker": a.ticker, "company": a.name, "score": f"{a.total_score:.0f}",
                "verdict": a.verdict.label, "price": money(a.price), "base_value": money(a.dcf.iv("base")),
                "margin_of_safety": pct(a.dcf.mos("base"), 0, signed=True),
                "why": a.thesis.one_liner if a.thesis else "",
            } for a in rows[:top_n]],
        }

    def compare_stocks(self, tickers: list[str]) -> dict[str, Any]:
        out = []
        for raw in (tickers or [])[:4]:
            t = self.resolve(raw)
            a = self.analysis(t) if t else None
            if a is None:
                out.append({"ticker": raw, "error": "insufficient data"})
                continue
            live, q = self._live(a)
            m = live.m
            out.append({
                "ticker": t, "company": a.name, "score": f"{a.total_score:.0f}" if a.total_score is not None else "—",
                "verdict": a.verdict.label, "live_price": money(live.price),
                "last_trade_time": (q.get("quote_time_display") or q.get("quote_time")) if q else "cached close",
                "base_value": money(live.dcf.iv("base")), "margin_of_safety_live": pct(live.dcf.mos("base"), 0, signed=True),
                **{c.label: f"{c.score:.0f}" for c in (a.score.components.values() if a.score else [])},
                "ROIC": pct(m.get("roic_median")), "Revenue CAGR": pct(m.get("revenue_cagr")),
                "Operating margin": pct(m.get("operating_margin_median")), "Net debt/EBITDA": mult(m.get("net_debt_to_ebitda")),
                "P/E (live)": mult(m.get("pe")), "Owner-earnings yield (live)": pct(m.get("owner_earnings_yield")),
            })
        return {"source": "Warren analysis + live Yahoo quotes", "note": DELAY_NOTE, "stocks": out}

    def get_financial_history(self, ticker: str) -> dict[str, Any]:
        t = self.resolve(ticker)
        a = self.analysis(t) if t else None
        if a is None or a.metrics.series.empty:
            return {"ticker": ticker, "error": "insufficient data"}
        s = a.metrics.series
        cols = [("revenue", big), ("net_income", big), ("eps", money), ("gross_margin", pct), ("operating_margin", pct),
                ("roic", pct), ("fcf", big), ("owner_earnings", big), ("total_debt", big)]
        rows = {}
        for fy, r in s.iterrows():
            rows[f"FY{fy}"] = {c: f(r[c]) for c, f in cols if c in s}
            if "shares" in s and is_num(r["shares"]):
                rows[f"FY{fy}"]["diluted_shares"] = f"{r['shares'] / 1e6:,.0f}M"
        return {"ticker": t, "source": "SEC EDGAR XBRL (annual 10-K/20-F), split-adjusted", "years": rows}

    def get_news(self, ticker: str) -> dict[str, Any]:
        t = self.resolve(ticker)
        if not t:
            return {"error": f"Unknown ticker or company: {ticker!r}"}
        try:
            items, src = self.engine.hub.news(t)
        except Exception:
            items, src = [], "n/a"
        return {"ticker": t, "source": src, "headlines": [
            {"date": str(n.get("date") or ""), "source": n.get("source"), "headline": n.get("headline")} for n in items[:8]]
            or "insufficient data (no headlines available)"}

    def get_filing_excerpt(self, ticker: str, section: str = "business") -> dict[str, Any]:
        t = self.resolve(ticker)
        if not t:
            return {"error": f"Unknown ticker or company: {ticker!r}"}
        if section not in ("business", "risk_factors", "mdna"):
            section = "business"
        try:
            sec = self.engine.hub.edgar.tenk_sections(t)
        except Exception as exc:
            return {"ticker": t, "error": f"10-K text unavailable ({type(exc).__name__})"}
        if sec.get("error"):
            return {"ticker": t, "error": sec["error"]}
        return {"ticker": t, "source": f"{sec.get('form')} filed {sec.get('filed')}", "url": sec.get("source_url"),
                "section": section, "text": (sec.get(section) or "insufficient data")[:3500]}

    def get_macro(self) -> dict[str, Any]:
        m = self.engine.macro()
        names = {"DGS10": "10-year Treasury yield", "DGS2": "2-year Treasury yield", "FEDFUNDS": "Fed funds rate",
                 "CPI_YOY": "CPI inflation (YoY)", "UNRATE": "Unemployment rate", "BAMLH0A0HYM2": "High-yield credit spread"}
        vals = {label: (f"{(m.get(k) or {}).get('value'):.2f}% (as of {(m.get(k) or {}).get('date')})"
                        if (m.get(k) or {}).get("value") is not None else "unavailable") for k, label in names.items()}
        return {"source": m.get("source", "FRED"), "series": vals,
                "dcf_discount_floor": f"10y Treasury + {pct(self.settings.dcf.treasury_spread_floor)}"}

    def explain_methodology(self, topic: str = "scoring") -> dict[str, Any]:
        s, d = self.settings, self.settings.dcf
        w = s.weights.normalized()
        texts = {
            "scoring": (f"Score 0-100 = Business Quality {w['business_quality']:.0%} + Financial Strength "
                        f"{w['financial_strength']:.0%} + Capital Allocation {w['capital_allocation']:.0%} + Valuation "
                        f"{w['valuation']:.0%}. Each sub-metric earns 0-100 points on a straight line between a 'bad' and a "
                        f"'good' threshold; missing data earns {s.missing_metric_points:.0f}. Rules: "
                        + "; ".join(f"{r.label} ({r.component}): bad {r.bad:g}, good {r.good:g}" for r in RULES)),
            "valuation": (f"Two-stage owner-earnings DCF: {d.base_earnings} owner earnings grow at the scenario rate for "
                          f"{d.high_growth_years} years, fade to terminal growth over {d.fade_years} years, plus a terminal "
                          f"value. Discount rate is never below the 10y Treasury + {pct(d.treasury_spread_floor)}. Scenarios: "
                          + "; ".join(f"{n}: growth = historical x {sc.growth_multiplier} capped at {pct(sc.growth_cap)}, "
                                      f"discount {pct(sc.discount_rate)}, terminal {pct(sc.terminal_growth)}"
                                      for n, sc in d.scenarios.items())),
            "owner_earnings": ("Owner earnings (Buffett, 1986 letter) = net income + depreciation & amortization - "
                               "maintenance capex. Maintenance capex isn't reported, so Warren uses min(capex, D&A)."),
            "margin_of_safety": ("Margin of safety = (base-case intrinsic value - price) / intrinsic value. Positive means the "
                                 "price is below Warren's conservative value estimate."),
            "filters": (f"Excluded (Too Hard Pile): fewer than {s.filters.min_years_of_data} years of data, negative FCF in "
                        f"{s.filters.max_negative_fcf_recent}+ of the last 3 years, net debt/EBITDA above "
                        f"{s.filters.max_net_debt_to_ebitda:g}x, market cap below {big(s.filters.min_market_cap)}, "
                        f"average daily volume below {big(s.filters.min_avg_dollar_volume)}, and banks/insurers."),
            "verdicts": ("Wide Moat: score >= 72 and price below base value. Wonderful, Not Cheap: quality >= 70 but valuation "
                         "< 50. Cigar Butt: valuation >= 65 but quality < 45. Fair Castle: score >= 60. On the Fence: "
                         ">= 45. Otherwise Too Hard Pile."),
            "data_sources": ("SEC EDGAR (10 years of audited annual filings), Yahoo Finance via yfinance (prices, live "
                             "quotes, news), FRED (Treasury yields, inflation). All free. " + DELAY_NOTE),
        }
        return {"topic": topic, "explanation": texts.get(topic, texts["scoring"])}

    # ------------------------------------------------------------ dispatch
    def call(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        fn = getattr(self, name, None) if name in TOOL_NAMES else None
        if fn is None:
            result = {"error": f"unknown tool {name}"}
        else:
            try:
                result = fn(**(args or {}))
            except TypeError as exc:
                result = {"error": f"bad arguments for {name}: {exc}"}
            except Exception as exc:
                log.exception("tool %s failed", name)
                result = {"error": f"{name} failed: {type(exc).__name__}"}
        self.log.append({"tool": name, "args": args or {}, "result": result, "at": datetime.now().strftime("%H:%M:%S")})
        return result


_T = {"type": "string", "description": "Ticker symbol (e.g. ADBE) or company name"}
TOOL_SPECS: list[dict[str, Any]] = [
    {"name": "get_live_quote", "description": "Live price, today's change and range, and last trade time for a stock.",
     "parameters": {"type": "object", "properties": {"ticker": _T}, "required": ["ticker"]}},
    {"name": "get_stock_analysis",
     "description": "Warren's full analysis of one stock: score, rank, verdict, component scores, key metrics, intrinsic "
                    "value and margin of safety re-priced at the live price, the case for owning it, what could go wrong.",
     "parameters": {"type": "object", "properties": {"ticker": _T}, "required": ["ticker"]}},
    {"name": "get_leaderboard", "description": "Warren's current ranking of the loaded universe, with a one-line reason per stock.",
     "parameters": {"type": "object", "properties": {
         "top_n": {"type": "integer", "description": "How many rows (1-30)"},
         "sort_by": {"type": "string", "enum": ["score", "margin_of_safety"]},
         "verdict": {"type": "string", "description": "Optional filter, e.g. 'Wide Moat'"}}}},
    {"name": "compare_stocks", "description": "Side-by-side comparison of 2-4 stocks at live prices.",
     "parameters": {"type": "object", "properties": {"tickers": {"type": "array", "items": _T}}, "required": ["tickers"]}},
    {"name": "get_financial_history", "description": "Up to 10 fiscal years of revenue, earnings, margins, ROIC, FCF, debt, shares from SEC filings.",
     "parameters": {"type": "object", "properties": {"ticker": _T}, "required": ["ticker"]}},
    {"name": "get_news", "description": "Recent news headlines for a stock.",
     "parameters": {"type": "object", "properties": {"ticker": _T}, "required": ["ticker"]}},
    {"name": "get_filing_excerpt", "description": "Excerpt from the latest 10-K: business description, risk factors, or MD&A.",
     "parameters": {"type": "object", "properties": {"ticker": _T, "section": {"type": "string", "enum": ["business", "risk_factors", "mdna"]}},
                    "required": ["ticker", "section"]}},
    {"name": "get_macro", "description": "Current Treasury yields, Fed funds, inflation, unemployment, credit spreads (FRED).",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "explain_methodology", "description": "How Warren scores, values, and filters stocks.",
     "parameters": {"type": "object", "properties": {"topic": {"type": "string", "enum": [
         "scoring", "valuation", "owner_earnings", "margin_of_safety", "filters", "verdicts", "data_sources"]}},
         "required": ["topic"]}},
]
TOOL_NAMES = {t["name"] for t in TOOL_SPECS}
