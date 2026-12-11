from __future__ import annotations

from datetime import datetime

import streamlit as st

from warren.data.http import FetchError
from warren.engine import RunResult
from warren.fmt import pct
from warren.reports.markdown import render_report
from warren.ui import charts, humor
from warren.ui import components as C
from warren.ui.nav import go
from warren.ui.state import (
    current_universe,
    data_timestamp,
    effective_settings,
    get_engine,
    live_prices_label,
    macro_snapshot,
    refresh_live_prices,
    scored_universe,
)


def _macro(p) -> None:
    m = macro_snapshot()
    st.markdown('<div class="w-section-title">Market & macro snapshot</div>', unsafe_allow_html=True)
    if not m or all((m.get(k) or {}).get("value") is None for k in ("DGS10", "CPI_YOY")):
        C.card("Macro data unavailable", "<p>FRED didn't answer. Mr. Market will still be there tomorrow.</p>")
        return
    def v(k, suf="%"):
        x = (m.get(k) or {}).get("value")
        return f"{x:.2f}{suf}" if x is not None else "—"
    def d(k):
        return (m.get(k) or {}).get("date") or ""
    C.kpi_row([
        ("10y Treasury", v("DGS10"), f"as of {d('DGS10')}"),
        ("2y Treasury", v("DGS2"), f"as of {d('DGS2')}"),
        ("Fed funds", v("FEDFUNDS"), f"as of {d('FEDFUNDS')}"),
        ("CPI inflation (YoY)", v("CPI_YOY"), f"as of {d('CPI_YOY')}"),
        ("Unemployment", v("UNRATE"), f"as of {d('UNRATE')}"),
        ("High-yield spread", v("BAMLH0A0HYM2"), f"as of {d('BAMLH0A0HYM2')}"),
    ])
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(charts.macro_spark((m.get("DGS10") or {}).get("history", []), p, "10-year Treasury yield"),
                        width="stretch", config={"displayModeBar": False})
    with c2:
        st.plotly_chart(charts.macro_spark((m.get("CPI_YOY") or {}).get("history", []), p, "CPI inflation, year over year"),
                        width="stretch", config={"displayModeBar": False})
    t10 = (m.get("DGS10") or {}).get("value")
    if t10 is not None:
        st.caption(f"Source: {m.get('source', 'FRED')}. With the 10-year Treasury at {t10:.2f}%, Warren's DCF never discounts "
                   f"below {t10 + effective_settings().dcf.treasury_spread_floor * 100:.1f}% (Treasury + spread floor).")


def _price_bar(analyses, ranked, ts) -> None:
    """Refresh-to-live-prices control: one batched quote request, then re-score and re-rank at those prices."""
    label = live_prices_label()
    b1, b2, b3 = st.columns([1.3, 3.2, 1])
    with b1:
        clicked = st.button("🔄 Refresh live prices", type="primary", width="stretch",
                            help="Fetch a live quote for every stock right now, then re-score and re-rank at those prices.")
    with b2:
        if label:
            quotes = st.session_state["live_prices"]["quotes"]
            fetched = datetime.fromtimestamp(st.session_state["live_prices"]["at"]).strftime("%H:%M:%S")
            moves = st.session_state.get("rank_moves") or {}
            top_moves = sorted(moves.items(), key=lambda kv: -abs(kv[1]))[:4]
            mv = (" · rank changes: " + ", ".join(f"{t} {'▲' if d > 0 else '▼'}{abs(d)}" for t, d in top_moves)
                  + (f" +{len(moves) - 4} more" if len(moves) > 4 else "")) if moves else " · no rank changes"
            missing = [a.ticker for a in analyses if a.ticker not in quotes]
            miss = f" · no quote for {', '.join(missing[:5])} (last close used)" if missing else ""
            st.markdown(f'<span class="w-live"><span class="dot" style="background:var(--w-good)"></span>'
                        f"<b>Live prices</b> as of {label} · refreshed at {fetched}{mv}{miss}</span>",
                        unsafe_allow_html=True)
        else:
            st.markdown(f'<span class="w-live"><span class="dot" style="background:var(--w-muted)"></span>'
                        f"Prices from the last data refresh ({C.fmt_ts(ts[1]) if ts[1] else 'unknown'}). "
                        "Refresh for live prices.</span>", unsafe_allow_html=True)
    with b3:
        if label and st.button("Use last close", width="stretch", help="Go back to prices from the last data refresh."):
            st.session_state.pop("live_prices", None)
            st.session_state.pop("rank_moves", None)
            st.rerun()
    st.caption("Live quotes are free Yahoo Finance data and can lag the exchange by up to ~15 minutes. Intrinsic values "
               "come from SEC filings and don't change intraday; margin of safety, valuation scores, and ranks do.")
    if clicked:
        old = {a.ticker: a.rank for a in ranked}
        with st.spinner("Asking Mr. Market for his latest quotes…"):
            try:
                got, asked = refresh_live_prices([a.ticker for a in analyses])
            except FetchError as exc:
                st.error(f"Couldn't get live quotes right now ({exc}). Showing the last prices instead.")
                return
        new, _ = scored_universe(current_universe())
        st.session_state["rank_moves"] = {a.ticker: old[a.ticker] - a.rank for a in new
                                          if a.rank and a.ticker in old and old[a.ticker] and old[a.ticker] != a.rank}
        st.rerun()


def render() -> None:
    p = C.P()
    C.header()
    C.quote_banner()
    universe = current_universe()
    with st.spinner(humor.loading()):
        analyses, not_loaded = scored_universe(universe)
    ranked = [a for a in analyses if not a.excluded]
    excluded = [a for a in analyses if a.excluded]
    ts = data_timestamp(analyses)

    cheap = [a for a in ranked if (a.dcf.mos("base") or -1) > 0]
    C.kpi_row([
        ("Universe", f"{len(universe)}", f"{st.session_state.get('universe_name')}"),
        ("Ranked", f"{len(ranked)}", f"{len(not_loaded)} still loading"),
        ("Too Hard Pile", f"{len(excluded)}", "excluded with reasons"),
        ("Trading below base value", f"{len(cheap)}", "margin of safety > 0"),
        ("Prices", "Live", live_prices_label()) if live_prices_label() else
        ("Data freshness", C.fmt_ts(ts[1]).split(",")[0] if ts[1] else "—",
         f"oldest {C.fmt_ts(ts[0])}" if ts[0] else "no data yet"),
    ])

    st.markdown('<div class="w-section-title">Warren\'s leaderboard</div>', unsafe_allow_html=True)
    if not ranked:
        C.empty_state("no_data")
    else:
        c1, c2 = st.columns([3, 1])
        with c1:
            st.markdown('<div class="w-sub">Ranked by the transparent 0–100 score. The bar shows the bear-to-bull intrinsic value '
                        'range; the thin dark tick is the price. Verdicts use text and icons, not just color.</div>',
                        unsafe_allow_html=True)
        with c2:
            n = st.select_slider("Show top", options=[5, 10, 15, 20, 30, 50], value=min(get_engine().settings.top, 50),
                                 key="dash_top", label_visibility="collapsed")
        _price_bar(analyses, ranked, ts)
        C.leaderboard(ranked[:n], moves=st.session_state.get("rank_moves"))
        cols = st.columns([1, 1, 2])
        with cols[0]:
            pick = st.selectbox("Open in Deep Dive", [a.ticker for a in ranked[:n]], key="dash_pick", label_visibility="collapsed")
        with cols[1]:
            if st.button("🔎 Open in Deep Dive", width="stretch"):
                go("deep-dive", deep_ticker=pick)
        with cols[2]:
            res = RunResult(analyses, universe, None, not_loaded, macro_snapshot(), datetime.now(), effective_settings())
            st.download_button("⬇️ Download report (Markdown)", render_report(res, n, get_engine()),
                               file_name=f"warren-report-{datetime.now():%Y-%m-%d}.md", mime="text/markdown",
                               width="stretch")

        st.markdown('<div class="w-section-title">The case for each pick</div>', unsafe_allow_html=True)
        st.markdown('<div class="w-sub">Why each company ranks where it does, what you\'d be betting on if you owned it, '
                    'and what could make the analysis wrong. Every number comes from filings and market data; this is '
                    'research to start your homework, not advice to buy.</div>', unsafe_allow_html=True)
        for a in ranked[:n]:
            label = f"#{a.rank} {a.ticker} · {a.total_score:.0f}/100 · {a.verdict.icon} {a.verdict.label}"
            with st.expander(label, expanded=a.rank == 1):
                C.thesis(a)
                b1, b2, _ = st.columns([1, 1, 2])
                if b1.button(f"🔎 Full deep dive on {a.ticker}", key=f"why_dd_{a.ticker}", width="stretch"):
                    go("deep-dive", deep_ticker=a.ticker)
                if b2.button(f"💬 Ask Warren about {a.ticker}", key=f"why_ask_{a.ticker}", width="stretch"):
                    go("ask", ask_prefill=f"Tell me about {a.ticker}. Should I buy it?")

    if excluded or not_loaded:
        with st.expander(f"📥 The Too Hard Pile ({len(excluded)} excluded, {len(not_loaded)} not loaded yet)"):
            for a in excluded:
                st.markdown(f"**{a.ticker}**, {a.name}: " + " ".join(a.exclusions))
            if not_loaded:
                st.markdown(f"**Still loading / not fetched:** {', '.join(not_loaded)}")

    _macro(p)
    best = ranked[0] if ranked else None
    if best:
        st.caption(f"Top idea today: {best.ticker} at {best.total_score:.0f}/100 with a base-case margin of safety of "
                   f"{pct(best.dcf.mos('base'), 0, signed=True)}. Do your own homework; Warren only reads the numbers.")
    C.footer(ts)
