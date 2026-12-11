"""Per-stock research packet: everything computed by code + extracted filing text + headlines + questions.
With llm_provider = none, the user pastes this into a chat of their choice."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from warren import DISCLAIMER
from warren.fmt import big, money, mult, pct
from warren.llm.schema import QUESTIONS

if TYPE_CHECKING:
    from warren.data.hub import DataHub
    from warren.engine import StockAnalysis

log = logging.getLogger(__name__)

RULES = """RULES (follow strictly):
1. Use ONLY the data in this packet. Do not use outside knowledge, memory, or assumptions about this company.
2. Never state a number that is not in this packet. All numbers come from code, not from you.
3. If the packet does not contain enough information to answer, say "insufficient data" instead of guessing.
4. Be concise, skeptical, and think like a long-term business owner (5-10+ years). Invert: look for how this could go wrong.
5. This is educational research, not financial advice."""


def _series_table(a: StockAnalysis) -> str:
    s = a.metrics.series
    if s.empty:
        return "insufficient data"
    cols = [("revenue", "Revenue", big), ("net_income", "Net income", big), ("eps", "EPS", money),
            ("gross_margin", "Gross margin", pct), ("operating_margin", "Op margin", pct), ("roe", "ROE", pct),
            ("roic", "ROIC", pct), ("fcf", "FCF", big), ("owner_earnings", "Owner earnings", big),
            ("shares", "Diluted shares", lambda v: f"{v / 1e6:,.0f}M" if v == v and v is not None else "—"),
            ("total_debt", "Total debt", big), ("dividends_paid", "Dividends", big)]
    header = "| FY | " + " | ".join(c[1] for c in cols) + " |"
    sep = "|---" * (len(cols) + 1) + "|"
    rows = [f"| {fy} | " + " | ".join(f(r[c]) if c in s else "—" for c, _, f in cols) + " |" for fy, r in s.iterrows()]
    return "\n".join([header, sep, *rows])


def build_packet(a: StockAnalysis, hub: DataHub | None = None, include_filings: bool = True) -> str:
    m = a.m
    L = [f"# Research packet: {a.name} ({a.ticker})", "", RULES, ""]
    L.append("## Company")
    L.append(f"- Sector: {a.sector}; industry: {a.industry or 'n/a'}; SEC SIC: {a.sic} {a.sic_description or ''}")
    L.append(f"- Price: {money(a.price)}; market cap: {big(m.get('market_cap'))}; enterprise value: {big(m.get('enterprise_value'))}")
    L.append("")
    L.append("## Warren's computed metrics (from SEC filings + market data)")
    L.append(_series_table(a))
    L.append("")
    L.append(f"- ROE median {pct(m.get('roe_median'))}; ROIC median {pct(m.get('roic_median'))}; revenue CAGR {pct(m.get('revenue_cagr'))}; "
             f"EPS CAGR {pct(m.get('eps_cagr'))}; share count change {pct(m.get('share_cagr'), signed=True)}/yr")
    L.append(f"- Net debt/EBITDA {mult(m.get('net_debt_to_ebitda'))}; interest coverage {mult(m.get('interest_coverage'))}; "
             f"FCF conversion {pct(m.get('fcf_conversion_median'))}; dividend/FCF (3y) {pct(m.get('payout_ratio_fcf'))}")
    L.append(f"- P/E {mult(m.get('pe'))} (own 10y median {mult(m.get('pe_hist_median'))}); P/FCF {mult(m.get('p_fcf'))}; "
             f"EV/EBIT {mult(m.get('ev_ebit'))}; owner earnings yield {pct(m.get('owner_earnings_yield'))}")
    if a.score:
        L.append(f"- Quantitative score {a.score.quant_score:.1f}/100: " + ", ".join(
            f"{c.label} {c.score:.0f}" for c in a.score.components.values()))
    if a.dcf.valid:
        L.append("- Owner-earnings DCF: " + "; ".join(
            f"{s.name} {money(s.intrinsic_value_per_share)} (growth {pct(s.growth)}, discount {pct(s.discount_rate)})"
            for s in a.dcf.scenarios.values()))
    L.append("- Green flags: " + ("; ".join(a.green_flags) or "none"))
    L.append("- Red flags: " + ("; ".join(a.red_flags) or "none"))
    if a.warnings:
        L.append("- Data-quality warnings: " + "; ".join(a.warnings))
    L.append("")

    if include_filings and hub is not None:
        try:
            sec = hub.edgar.tenk_sections(a.ticker)
        except Exception as exc:
            log.warning("10-K extraction failed for %s: %s", a.ticker, exc)
            sec = {"error": f"10-K text unavailable ({exc})"}
        L.append("## Latest annual report excerpts (SEC EDGAR)")
        if sec.get("error"):
            L.append(f"insufficient data: {sec['error']}")
        else:
            L.append(f"Source: {sec.get('form')} filed {sec.get('filed')}: {sec.get('source_url')}")
            for key, title in (("business", "Item 1. Business"), ("risk_factors", "Item 1A. Risk Factors"),
                               ("mdna", "Item 7. Management's Discussion & Analysis")):
                L.append(f"\n### {title}\n{sec.get(key, 'insufficient data')}")
        L.append("")
    elif a.business_summary:
        L.append("## Business summary (Yahoo Finance profile)")
        L.append(a.business_summary)
        L.append("")

    if hub is not None:
        try:
            news, src = hub.news(a.ticker)
        except Exception:
            news, src = [], "n/a"
        L.append(f"## Recent headlines ({src})")
        L += [f"- {n.get('date') or ''} {n.get('source') or ''}: {n['headline']}" for n in news[:10]] or ["- insufficient data (no headlines available)"]
        L.append("")

    L.append("## Questions (answer each; say 'insufficient data' where the packet doesn't support an answer)")
    for i, q in enumerate(QUESTIONS.values(), 1):
        L.append(f"{i}. {q}")
    L.append("")
    L.append(f"_{DISCLAIMER}_")
    return "\n".join(L)
