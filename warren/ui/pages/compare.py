from __future__ import annotations

import streamlit as st

from warren.fmt import big, money, mult, pct
from warren.ui import charts
from warren.ui import components as C
from warren.ui.state import analysis_for, data_timestamp, scored_universe

ROWS = [
    ("Score", lambda a: f"{a.total_score:.0f}"), ("Verdict", lambda a: C.badge(a.verdict)), ("Rank", lambda a: str(a.rank or "–")),
    ("Business Quality", lambda a: f"{a.score.components['business_quality'].score:.0f}"),
    ("Financial Strength", lambda a: f"{a.score.components['financial_strength'].score:.0f}"),
    ("Capital Allocation", lambda a: f"{a.score.components['capital_allocation'].score:.0f}"),
    ("Valuation", lambda a: f"{a.score.components['valuation'].score:.0f}"),
    ("Price", lambda a: money(a.price)), ("Intrinsic value (base)", lambda a: money(a.dcf.iv("base"))),
    ("Margin of safety", lambda a: pct(a.dcf.mos("base"), 0, signed=True)),
    ("ROE (median)", lambda a: pct(a.m.get("roe_median"))), ("ROIC (median)", lambda a: pct(a.m.get("roic_median"))),
    ("Gross margin", lambda a: pct(a.m.get("gross_margin_median"))), ("Operating margin", lambda a: pct(a.m.get("operating_margin_median"))),
    ("Revenue CAGR", lambda a: pct(a.m.get("revenue_cagr"))), ("EPS CAGR", lambda a: pct(a.m.get("eps_cagr"))),
    ("Net debt / EBITDA", lambda a: mult(a.m.get("net_debt_to_ebitda"))), ("Interest coverage", lambda a: mult(a.m.get("interest_coverage"))),
    ("Share count / yr", lambda a: pct(a.m.get("share_cagr"), signed=True)), ("P/E", lambda a: mult(a.m.get("pe"))),
    ("P/E vs own history", lambda a: mult(a.m.get("pe_vs_history"), 2)), ("EV/EBIT", lambda a: mult(a.m.get("ev_ebit"))),
    ("Owner earnings yield", lambda a: pct(a.m.get("owner_earnings_yield"))), ("Market cap", lambda a: big(a.m.get("market_cap"))),
    ("Years of data", lambda a: str(a.m.get("years_of_data"))), ("Red flags", lambda a: str(len(a.red_flags))),
]


def render() -> None:
    C.page_title("Compare", "Up to four businesses side by side. Same yardstick, no favorites.")
    analyses, _ = scored_universe()
    options = [a.ticker for a in analyses]
    default = [t for t in st.session_state.get("compare", []) if t in options][:4] or options[:3]
    picks = st.multiselect("Tickers (max 4)", options, default=default, max_selections=4)
    st.session_state["compare"] = picks
    chosen = [a for a in (analysis_for(t) for t in picks) if a]
    if not chosen:
        C.empty_state("no_data", "Pick a few tickers to compare.")
        C.footer()
        return
    p = C.P()
    c1, c2 = st.columns([1, 1])
    with c1:
        st.plotly_chart(charts.radar(chosen, p, "Score components"), width="stretch", config={"displayModeBar": False})
    with c2:
        import plotly.graph_objects as go

        fig = charts._fig(p, "Price vs intrinsic value (bear–base–bull)", 360)
        for i, a in enumerate(chosen):
            if a.dcf.valid and a.price:
                fig.add_trace(go.Scatter(x=[a.ticker] * 3, y=[a.dcf.iv("bear"), a.dcf.iv("base"), a.dcf.iv("bull")], mode="lines+markers",
                                         line={"color": p.chart[i % len(p.chart)], "width": 8}, marker={"size": 10},
                                         name=f"{a.ticker} value", hovertemplate="$%{y:,.0f}<extra></extra>"))
                fig.add_trace(go.Scatter(x=[a.ticker], y=[a.price], mode="markers", marker={"symbol": "line-ew-open", "size": 30,
                                         "line": {"width": 3, "color": p.text}}, name=f"{a.ticker} price",
                                         hovertemplate="price $%{y:,.2f}<extra></extra>"))
        fig.update_layout(showlegend=False)
        fig.update_yaxes(tickprefix="$", rangemode="tozero")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.caption("Colored line = bear-to-bull value range; dark tick = current price.")
    rows = [[f"<b>{label}</b>"] + [fn(a) for a in chosen] for label, fn in ROWS]
    C.html_table(["Metric"] + [f"{a.ticker}" for a in chosen], rows, numeric=set(range(1, len(chosen) + 1)), max_height=900)
    C.footer(data_timestamp(chosen))
