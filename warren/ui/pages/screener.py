from __future__ import annotations

import pandas as pd
import streamlit as st

from warren.fmt import big, mult, pct
from warren.metrics.calc import is_num
from warren.scoring.verdicts import ALL as VERDICTS
from warren.ui import components as C
from warren.ui.nav import go
from warren.ui.state import data_timestamp, scored_universe

SORTS = {
    "Score": ("score", True), "Margin of safety": ("margin_of_safety", True), "ROIC": ("roic_median", True),
    "ROE": ("roe_median", True), "Revenue CAGR": ("revenue_cagr", True), "Owner earnings yield": ("owner_earnings_yield", True),
    "Net debt / EBITDA": ("net_debt_to_ebitda", False), "EV/EBIT": ("ev_ebit", False), "Market cap": ("market_cap", True),
}


def _ok(v, lo=None, hi=None) -> bool:
    if not is_num(v):
        return lo is None and hi is None
    return (lo is None or v >= lo) and (hi is None or v <= hi)


def render() -> None:
    C.page_title("Screener", "Filter the whole loaded universe. Unknown values fail a filter rather than sneaking through.")
    analyses, not_loaded = scored_universe()
    if not analyses:
        C.empty_state("no_data")
        C.footer()
        return
    sectors = sorted({a.sector for a in analyses})
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns(4)
        min_score = c1.slider("Min score", 0, 100, 0, 5)
        min_roe = c2.slider("Min ROE (median)", -20, 60, 0, 1, format="%d%%")
        min_roic = c3.slider("Min ROIC (median)", -20, 60, 0, 1, format="%d%%")
        max_nde = c4.slider("Max net debt / EBITDA", -2.0, 6.0, 6.0, 0.25, format="%.2fx")
        c5, c6, c7, c8 = st.columns(4)
        min_mos = c5.slider("Min margin of safety", -300, 80, -300, 5, format="%d%%")
        min_growth = c6.slider("Min revenue CAGR", -10, 30, -10, 1, format="%d%%")
        sel_sectors = c7.multiselect("Sector", sectors, placeholder="All sectors")
        sel_verdicts = c8.multiselect("Verdict", [f"{v.icon} {v.label}" for v in VERDICTS], placeholder="All verdicts")
        c9, c10, c11 = st.columns([1, 1, 2])
        include_excluded = c9.toggle("Include Too Hard Pile", value=False)
        sort_by = c10.selectbox("Sort by", list(SORTS))

    rows = []
    for a in analyses:
        r = a.row()
        if a.excluded and not include_excluded:
            continue
        if r["score"] is None or r["score"] < min_score:
            continue
        if min_roe > -20 and not _ok(r["roe_median"], min_roe / 100):
            continue
        if min_roic > -20 and not _ok(r["roic_median"], min_roic / 100):
            continue
        if max_nde < 6.0 and not _ok(r["net_debt_to_ebitda"], hi=max_nde):
            continue
        if min_mos > -300 and not _ok(r["margin_of_safety"], min_mos / 100):
            continue
        if min_growth > -10 and not _ok(r["revenue_cagr"], min_growth / 100):
            continue
        if sel_sectors and a.sector not in sel_sectors:
            continue
        if sel_verdicts and r["verdict"] not in sel_verdicts:
            continue
        rows.append((a, r))
    key, desc = SORTS[sort_by]
    present = sorted((x for x in rows if is_num(x[1][key])), key=lambda x: x[1][key], reverse=desc)
    rows = present + [x for x in rows if not is_num(x[1][key])]

    c11.markdown(f'<div style="padding-top:30px;color:var(--w-muted)">{len(rows)} of {len(analyses)} loaded companies match'
                 + (f" · {len(not_loaded)} not loaded yet" if not_loaded else "") + "</div>", unsafe_allow_html=True)
    if not rows:
        C.empty_state("no_matches")
    else:
        table = [[
            f'<span class="w-rank">{a.rank or "–"}</span>',
            f'<div class="tk">{C.esc(a.ticker)}</div><div class="co">{C.esc(a.name[:30])}</div>',
            f'<span class="w-score" style="color:{C.score_color(r["score"])}">{r["score"]:.0f}</span>',
            C.badge(a.verdict), pct(r["margin_of_safety"], 0, signed=True), pct(r["roe_median"]), pct(r["roic_median"]),
            pct(r["operating_margin_median"]), pct(r["revenue_cagr"]), mult(r["net_debt_to_ebitda"]), mult(r["pe"]),
            mult(r["ev_ebit"]), pct(r["owner_earnings_yield"]), big(r["market_cap"]),
        ] for a, r in rows]
        C.html_table(["#", "Company", "Score", "Verdict", "MoS", "ROE", "ROIC", "Op margin", "Rev CAGR", "ND/EBITDA", "P/E",
                      "EV/EBIT", "OE yield", "Mkt cap"], table, numeric=set(range(4, 14)), max_height=680)
        d1, d2, _ = st.columns([1, 1, 2])
        df = pd.DataFrame([r for _, r in rows])
        d1.download_button("⬇️ Download CSV", df.to_csv(index=False).encode(), file_name="warren-screener.csv", mime="text/csv",
                           width="stretch")
        pick = d2.selectbox("Open", [a.ticker for a, _ in rows], label_visibility="collapsed")
        if d2.button("🔎 Open in Deep Dive", width="stretch"):
            go("deep-dive", deep_ticker=pick)
        st.caption("Figures in USD. Missing values (—) always sort last.")
    C.footer(data_timestamp(analyses))
