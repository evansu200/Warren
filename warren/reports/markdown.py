"""Markdown reports -> reports/YYYY-MM-DD.md (also offered as a download in the UI)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from warren import DISCLAIMER
from warren.fmt import big, money, mult, pct

if TYPE_CHECKING:
    from warren.engine import Engine, RunResult, StockAnalysis

SOURCES = [
    "SEC EDGAR XBRL companyfacts & submissions (fundamentals, filings)",
    "yfinance (unofficial Yahoo Finance wrapper: prices, price history, splits, cross-check figures)",
    "FRED (10y Treasury, inflation and other macro context)",
]


def _ts(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "unknown"


def stock_section(a: StockAnalysis) -> list[str]:
    m = a.m
    L = [f"### {a.rank or '-'}. {a.name} ({a.ticker}): {a.total_score:.1f}/100, {a.verdict.icon} {a.verdict.label}", ""]
    L.append(f"*{a.sector}* | price {money(a.price)} | market cap {big(m.get('market_cap'))} | "
             f"{m.get('years_of_data')} years of data (through FY{m.get('latest_fiscal_year')})")
    L.append("")
    t = a.thesis
    if t:
        L.append(f"**Why it ranks here:** {t.headline} " + " ".join(t.vs_neighbors))
        L.append("")
        L.append("**The case for owning it:**")
        L += [f"- {x}" for x in t.case_for]
        L.append("")
        if t.price_implies:
            L += [f"**What today's price implies:** {t.price_implies}", ""]
        L += [f"**Bottom line:** {t.bottom_line}", ""]
    comps = a.score.components
    L.append("| Component | Score | Data coverage |")
    L.append("|---|---:|---:|")
    for c in comps.values():
        L.append(f"| {c.label} | {c.score:.1f} | {c.coverage:.0%} |")
    if a.score.qual_adjustment:
        L.append(f"| Qualitative adjustment (LLM) | {a.score.qual_adjustment:+.1f} | |")
    L.append("")
    L.append(f"**Key metrics:** ROE median {pct(m.get('roe_median'))}, ROIC median {pct(m.get('roic_median'))}, "
             f"operating margin median {pct(m.get('operating_margin_median'))}, revenue CAGR {pct(m.get('revenue_cagr'))}, "
             f"EPS CAGR {pct(m.get('eps_cagr'))}, net debt/EBITDA {mult(m.get('net_debt_to_ebitda'))}, "
             f"share count {pct(m.get('share_cagr'), signed=True)}/yr, P/E {mult(m.get('pe'))}, EV/EBIT {mult(m.get('ev_ebit'))}.")
    L.append("")
    if a.dcf.valid:
        L.append("**Owner-earnings DCF:** " + " | ".join(
            f"{s.name}: {money(s.intrinsic_value_per_share)} (g {pct(s.growth)}, r {pct(s.discount_rate)}, MoS {pct(s.margin_of_safety, 0, signed=True)})"
            for s in a.dcf.scenarios.values()))
    else:
        L.append("**DCF:** " + "; ".join(a.dcf.notes))
    L.append("")
    risks = a.risks
    if t:
        covered = ("Moat erosion", "Growth disappoints", "Margins may mean-revert", "Revenue is cyclical")
        risks = t.watch_outs + [r for r in a.risks if not r.startswith(covered) and "data-quality warning" not in r]
    sections = (("Red flags", a.red_flags), ("What could make this analysis wrong", risks), ("Data-quality warnings", a.warnings))
    if not t:
        sections = (("Green flags", a.green_flags), *sections)
    for title, items in sections:
        if items:
            L.append(f"**{title}:**")
            L += [f"- {i}" for i in items]
            L.append("")
    return L


def render_report(res: RunResult, top_n: int = 10, engine: Engine | None = None) -> str:
    s = res.settings
    top = res.ranked[:top_n]
    times = [t for a in res.analyses for t in a.timestamps.values()]
    L = [f"# Warren report: {res.generated_at:%Y-%m-%d}", ""]
    L.append(f"> {DISCLAIMER}")
    L.append("")
    L.append(f"- **Generated:** {res.generated_at:%Y-%m-%d %H:%M}")
    L.append(f"- **Data timestamps:** oldest {_ts(min(times) if times else None)}, newest {_ts(max(times) if times else None)}")
    L.append(f"- **Universe:** {len(res.universe)} tickers; {len(res.ranked)} ranked, {len(res.excluded)} excluded, "
             f"{len(res.not_loaded)} not loaded yet")
    if res.macro.get("DGS10", {}).get("value") is not None:
        L.append(f"- **Macro:** 10y Treasury {res.macro['DGS10']['value']:.2f}%"
                 + (f", CPI YoY {res.macro['CPI_YOY']['value']:.1f}%" if res.macro.get("CPI_YOY", {}).get("value") is not None else ""))
    L.append("")
    L.append("## Data sources")
    L += [f"- {x}" for x in SOURCES]
    if engine:
        st = engine.secrets.status()
        if st["FINNHUB_API_KEY"]:
            L.append("- Finnhub (news headlines)")
        if st["FMP_API_KEY"]:
            L.append("- Financial Modeling Prep (gap filling)")
        if st["ALPHAVANTAGE_API_KEY"]:
            L.append("- Alpha Vantage (last-resort quotes)")
    L.append("")
    L.append("## Assumptions used")
    w = s.weights.normalized()
    L.append("- **Score weights:** " + ", ".join(f"{k.replace('_', ' ')} {v:.0%}" for k, v in w.items()))
    d = s.dcf
    L.append(f"- **DCF:** {d.base_earnings} owner earnings, growth mode `{d.growth_mode}`, {d.high_growth_years} high-growth years "
             f"+ {d.fade_years} fade years, discount floor = 10y Treasury + {pct(d.treasury_spread_floor)}")
    for name, sc in d.scenarios.items():
        L.append(f"  - {name}: growth = clip(hist x {sc.growth_multiplier}, {pct(sc.growth_floor)}, {pct(sc.growth_cap)}), "
                 f"discount {pct(sc.discount_rate)}, terminal {pct(sc.terminal_growth)}")
    f = s.filters
    L.append(f"- **Hard filters:** >= {f.min_years_of_data} years of data; FCF negative in < {f.max_negative_fcf_recent} of last 3 years; "
             f"D/E <= {f.max_debt_to_equity}; net debt/EBITDA <= {f.max_net_debt_to_ebitda}; avg $ volume >= {big(f.min_avg_dollar_volume)}; "
             f"market cap >= {big(f.min_market_cap)}; financials excluded: {f.exclude_financials}")
    L.append("- **Owner earnings** = net income + D&A - maintenance capex, with maintenance capex approximated as min(capex, D&A).")
    L.append(f"- **Missing data** scores {s.missing_metric_points:.0f}/100 per sub-metric (never treated as good).")
    L.append("")
    L.append(f"## Top {len(top)}")
    L.append("")
    L.append("| # | Ticker | Company | Score | Verdict | Price | IV (bear / base / bull) | MoS (base) |")
    L.append("|---:|---|---|---:|---|---:|---|---:|")
    for a in top:
        L.append(f"| {a.rank} | {a.ticker} | {a.name} | {a.total_score:.1f} | {a.verdict.icon} {a.verdict.label} | {money(a.price)} | "
                 f"{money(a.dcf.iv('bear'))} / {money(a.dcf.iv('base'))} / {money(a.dcf.iv('bull'))} | "
                 f"{pct(a.dcf.mos('base'), 0, signed=True)} |")
    L.append("")
    for a in top:
        L += stock_section(a)
    L.append("## Too Hard Pile (excluded)")
    L.append("")
    if res.excluded:
        for a in res.excluded:
            L.append(f"- **{a.ticker}**: " + " ".join(a.exclusions))
    else:
        L.append("- Nothing excluded.")
    if res.not_loaded:
        L.append("")
        L.append(f"**Not loaded yet ({len(res.not_loaded)}):** {', '.join(res.not_loaded)}")
    L.append("")
    L.append("## Known limitations")
    L += [
        "- Survivorship bias: universes are *current* constituents.",
        "- Restated financials: the latest filed figures are used; originally reported numbers may differ.",
        "- yfinance is unofficial and may be incomplete, delayed, or temporarily blocked.",
        "- Free tiers cap how much data can be fetched per day; some tickers may be missing or stale.",
        "- Annual (10-K) data only: the most recent quarters are not reflected.",
        "- Scores describe historical financial characteristics; they do not predict returns.",
    ]
    L.append("")
    L.append(f"*{DISCLAIMER}*")
    return "\n".join(L)


def write_report(res: RunResult, top_n: int = 10, engine: Engine | None = None, directory: Path | None = None) -> Path:
    directory = directory or res.settings.reports_path
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{res.generated_at:%Y-%m-%d}.md"
    path.write_text(render_report(res, top_n, engine), encoding="utf-8")
    return path
