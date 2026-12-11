from __future__ import annotations

import streamlit as st

from warren.fmt import money, pct
from warren.metrics.calc import is_num
from warren.ui import charts
from warren.ui import components as C
from warren.ui.nav import go
from warren.ui.state import analysis_for, data_timestamp, get_engine

NEWLY_CHEAP_MOS = 0.20


def render() -> None:
    C.page_title("Watchlist", "Pin wonderful businesses, then wait for a fat pitch. Changes are measured against the previous recorded run.")
    eng = get_engine()
    c1, c2, _ = st.columns([2, 1, 3])
    new = c1.text_input("Add ticker", placeholder="e.g. KO", label_visibility="collapsed").strip().upper()
    if c2.button("📌 Pin", width="stretch") and new:
        eng.cache.watch(new)
        st.rerun()
    tickers = eng.cache.watchlist()
    if not tickers:
        C.empty_state("no_watchlist")
        C.footer()
        return
    if st.button("📸 Record snapshot now", help="Saves today's scores so future changes can be measured"):
        eng.record([a for a in (analysis_for(t) for t in tickers) if a])
        st.success("Snapshot recorded.")

    alerts, rows, loaded = [], [], []
    for t in tickers:
        a = analysis_for(t)
        hist = eng.cache.score_history(t)
        prev = hist[-2] if len(hist) >= 2 else None
        if a is None:
            rows.append([f'<div class="tk">{t}</div>', "not loaded", "", "", "", "", ""])
            continue
        loaded.append(a)
        mos = a.dcf.mos("base")
        d_score = a.total_score - prev["score"] if prev and is_num(prev.get("score")) else None
        prev_mos = prev.get("margin_of_safety") if prev else None
        if is_num(mos) and mos >= NEWLY_CHEAP_MOS and (not is_num(prev_mos) or prev_mos < NEWLY_CHEAP_MOS):
            alerts.append(f"🔔 **{t}** is newly cheap: margin of safety {pct(mos, 0)} (was {pct(prev_mos, 0)}).")
        elif is_num(mos) and is_num(prev_mos) and mos - prev_mos >= 0.10:
            alerts.append(f"📉 **{t}** got cheaper: margin of safety {pct(prev_mos, 0)} → {pct(mos, 0)}.")
        arrow = "" if d_score is None else (f"▲ {d_score:+.1f}" if d_score > 0 else f"▼ {d_score:+.1f}" if d_score < 0 else "= 0.0")
        rows.append([f'<div class="tk">{C.esc(t)}</div><div class="co">{C.esc(a.name[:30])}</div>',
                     f'<span class="w-score" style="color:{C.score_color(a.total_score)}">{a.total_score:.0f}</span>',
                     arrow or '<span class="w-pill">first run</span>', C.badge(a.verdict), money(a.price),
                     pct(mos, 0, signed=True), C.fmt_ts(hist[-1]["ts"].timestamp()) if hist else "never"])
    for al in alerts:
        st.info(al)
    C.html_table(["Company", "Score", "Change since last run", "Verdict", "Price", "MoS", "Last snapshot"], rows,
                 numeric={1, 4, 5})
    c1, c2, c3 = st.columns([2, 1, 1])
    pick = c1.selectbox("Ticker", tickers, label_visibility="collapsed")
    if c2.button("🔎 Deep Dive", width="stretch"):
        go("deep-dive", deep_ticker=pick)
    if c3.button("🗑️ Unpin", width="stretch"):
        eng.cache.unwatch(pick)
        st.rerun()
    hist = eng.cache.score_history(pick)
    if len(hist) >= 2:
        st.plotly_chart(charts.score_history(hist, C.P(), pick), width="stretch", config={"displayModeBar": False})
    else:
        st.caption("Score history appears after two or more recorded runs (CLI `run`, the snapshot button, or automatically twice a day).")
    C.footer(data_timestamp(loaded))
