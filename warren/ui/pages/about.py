from __future__ import annotations

import streamlit as st

from warren import DISCLAIMER
from warren.fmt import fmt
from warren.scoring.score import COMPONENTS, RULES
from warren.scoring.verdicts import ALL as VERDICTS
from warren.ui import components as C
from warren.ui.state import effective_settings


def render() -> None:
    C.page_title("About Warren", "A patient, slightly frugal, Omaha-minded research assistant. Here's exactly how it thinks.")
    st.markdown(f'<div class="w-card" style="border-left:4px solid var(--w-gold)"><h4>Disclaimer</h4><p>{C.esc(DISCLAIMER)}</p>'
                "<p>Nothing here is a recommendation to buy or sell any security. Scores summarize historical financial "
                "characteristics; they do not predict returns. Always read the filings and think for yourself.</p></div>",
                unsafe_allow_html=True)

    s = effective_settings()
    w = s.weights.normalized()
    st.markdown('<div class="w-section-title">How scoring works</div>', unsafe_allow_html=True)
    st.markdown(
        "Every sub-metric is mapped **linearly** from a *bad* value (0 points) to a *good* value (100 points). A component "
        "score is the weighted average of its sub-metrics; the total is the weighted average of components "
        f"({', '.join(f'{COMPONENTS[k]} {v:.0%}' for k, v in w.items())}). Missing data earns "
        f"{s.missing_metric_points:.0f} points (unknown is not a virtue); non-applicable metrics (e.g. dividend metrics for "
        "non-payers, ROE with negative equity) are skipped. If a free LLM is enabled, a qualitative adjustment of at most "
        f"±{s.qualitative_max_adjustment:.0f} points is added."
    )
    rows = [[COMPONENTS[r.component], r.label, fmt(r.bad, r.kind), fmt(r.good, r.kind), f"{r.weight:g}", C.esc(r.why)] for r in RULES]
    C.html_table(["Component", "Metric", "0 pts at", "100 pts at", "Weight", "Why it matters"], rows, numeric={2, 3, 4}, max_height=900)

    st.markdown('<div class="w-section-title">Verdict badges</div>', unsafe_allow_html=True)
    st.markdown(" ".join(C.badge(v) for v in VERDICTS), unsafe_allow_html=True)
    st.markdown("""
- **🏰 Wide Moat**: score ≥ 72 and trading at or below base-case value.
- **👑 Wonderful, Not Cheap**: business quality ≥ 70 but valuation < 50.
- **🚬 Cigar Butt**: valuation ≥ 65 but business quality < 45 (cheap for a reason).
- **🏯 Fair Castle**: score ≥ 60. **🤔 On the Fence**: 45–60. **📥 Too Hard Pile**: below 45, excluded by a hard filter, or missing data.
""")

    st.markdown('<div class="w-section-title">Hard filters</div>', unsafe_allow_html=True)
    f = s.filters
    st.markdown(f"""
Excluded (and logged with the reason): fewer than **{f.min_years_of_data} years** of annual data; negative free cash flow in
**{f.max_negative_fcf_recent}+ of the last 3 years**; net debt/EBITDA above **{f.max_net_debt_to_ebitda}x**, or debt/equity above
**{f.max_debt_to_equity}x** when net debt/EBITDA also exceeds {f.debt_to_equity_needs_nd_ebitda_above}x; average daily dollar
volume below **${f.min_avg_dollar_volume / 1e6:.0f}M**; market cap below **${f.min_market_cap / 1e9:.0f}B**; and banks, insurers,
brokers and REITs (by SEC SIC code), because they need sector-specific metrics Warren doesn't fake.
""")

    st.markdown('<div class="w-section-title">Valuation</div>', unsafe_allow_html=True)
    st.markdown("""
A conservative two-stage DCF on **owner earnings** (net income + D&A − maintenance capex, with maintenance capex approximated
as min(capex, D&A)). Growth is a haircut of the lower of historical revenue and owner-earnings CAGR, capped per scenario,
then fades to terminal growth. The discount rate never goes below the 10-year Treasury plus a spread. Warren flags valuations
that depend on aggressive assumptions (high growth, terminal value dominance, thin discount/terminal spread, short history,
cheap only in the bull case).
""")

    st.markdown('<div class="w-section-title">Data sources (all free)</div>', unsafe_allow_html=True)
    st.markdown("""
- **SEC EDGAR** XBRL companyfacts and submissions: fundamentals and 10-K text (keyless; polite User-Agent; < 10 req/s).
- **yfinance**: prices, monthly price history, splits, and income-statement figures for cross-checking (unofficial; cached and throttled).
- **FRED**: Treasury yields, inflation, unemployment, credit spreads (free key, or keyless CSV fallback).
- Optional, only if keys are present: **Finnhub** (headlines), **Financial Modeling Prep** (gap filling, 250/day budget tracked),
  **Alpha Vantage** (last-resort quotes, 25/day). Optional free LLMs: **Ollama** (local) or **Gemini** (free tier).
""")

    st.markdown('<div class="w-section-title">Known limitations</div>', unsafe_allow_html=True)
    st.markdown("""
- **Survivorship bias:** universes are today's constituents; the backtest especially flatters results.
- **Restated financials:** the latest filed figures are used; Warren flags material restatements.
- **Unofficial data:** yfinance can be delayed, incomplete, or temporarily blocked; Warren falls back to stale cache and says so.
- **Annual data only:** the latest quarters aren't reflected until the next 10-K.
- **XBRL quirks:** companies tag concepts differently; when Warren can't read a figure it shows '—' rather than guessing.
- **Free-tier gaps:** large universes load gradually; rankings cover only what's loaded.
- **Not predictive:** a high score is a description of the past, not a forecast.
""")
    st.markdown('<div class="w-section-title">Wisdom of the Day sources</div>', unsafe_allow_html=True)
    st.caption("Quotes are short, well known, and attributed with their source (shareholder letter year where applicable). The "
               "header tagline is a paraphrase of well-known Buffett advice, not a direct quote.")
    C.footer()
