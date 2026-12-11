from __future__ import annotations

import streamlit as st

from warren.data.universe import parse_tickers, refresh_sp500
from warren.ui import components as C
from warren.ui import humor
from warren.ui.state import current_universe, get_engine, get_fetcher, reset_assumptions

STATUS_ICON = {"done": "✅ done", "pending": "⏳ pending", "fetching": "🔄 fetching", "partial": "⚠️ partial", "failed": "❌ failed"}
COMP_LABELS = {"business_quality": "Business Quality", "financial_strength": "Financial Strength",
               "capital_allocation": "Capital Allocation", "valuation": "Valuation"}


def _weights() -> None:
    st.markdown('<div class="w-section-title">Score weights</div>', unsafe_allow_html=True)
    st.markdown('<div class="w-sub">Any positive numbers; they are normalized to 100%. Changes apply instantly to every page.</div>',
                unsafe_allow_html=True)
    w = dict(st.session_state["weights"])
    cols = st.columns(4)
    for c, (k, label) in zip(cols, COMP_LABELS.items(), strict=False):
        w[k] = c.slider(label, 0, 100, int(round(w[k])), 5, key=f"w_{k}")
    st.session_state["weights"] = w
    total = sum(w.values()) or 1
    st.caption(" · ".join(f"{COMP_LABELS[k]} {v / total:.0%}" for k, v in w.items()))


def _dcf() -> None:
    st.markdown('<div class="w-section-title">DCF assumptions</div>', unsafe_allow_html=True)
    d = st.session_state["dcf"]
    c1, c2, c3, c4 = st.columns(4)
    d["high_growth_years"] = c1.slider("High-growth years", 1, 10, int(d["high_growth_years"]), key="dcf_hg")
    d["fade_years"] = c2.slider("Fade years", 1, 10, int(d["fade_years"]), key="dcf_fade")
    d["base_earnings"] = c3.selectbox("Base owner earnings", ["avg3", "latest"], index=["avg3", "latest"].index(d["base_earnings"]),
                                      key="dcf_base", help="avg3 = 3-year average (conservative)")
    d["growth_mode"] = c4.selectbox("Growth source", ["historical", "fixed"], index=["historical", "fixed"].index(d["growth_mode"]),
                                    key="dcf_mode", help="historical = haircut of past CAGR; fixed = the fixed growth below")
    d["treasury_spread_floor"] = st.slider("Discount-rate floor: 10y Treasury + spread", 0.0, 8.0,
                                           round(float(d["treasury_spread_floor"]) * 100, 2), 0.25, format="%.2f%%", key="dcf_floor") / 100
    cols = st.columns(3)
    for c, name in zip(cols, ("bear", "base", "bull"), strict=False):
        sc = d["scenarios"][name]
        with c.container(border=True):
            st.markdown(f"**{name.title()} case**")
            sc["discount_rate"] = st.slider("Discount rate", 5.0, 15.0, round(sc["discount_rate"] * 100, 2), 0.25, format="%.2f%%",
                                            key=f"dcf_{name}_r") / 100
            sc["terminal_growth"] = st.slider("Terminal growth", 0.0, 4.0, round(sc["terminal_growth"] * 100, 2), 0.25, format="%.2f%%",
                                              key=f"dcf_{name}_tg") / 100
            sc["growth_multiplier"] = st.slider("× historical growth", 0.0, 1.5, float(sc["growth_multiplier"]), 0.05,
                                                key=f"dcf_{name}_gm")
            sc["growth_cap"] = st.slider("Growth cap", 0.0, 25.0, round(sc["growth_cap"] * 100, 2), 0.5, format="%.1f%%",
                                         key=f"dcf_{name}_cap") / 100
            sc["fixed_growth"] = st.slider("Fixed growth (fixed mode)", 0.0, 20.0, round(sc["fixed_growth"] * 100, 2), 0.5, format="%.1f%%",
                                           key=f"dcf_{name}_fx") / 100
            if sc["discount_rate"] <= sc["terminal_growth"] + 0.01:
                st.error("Discount rate must comfortably exceed terminal growth.")
                sc["discount_rate"] = sc["terminal_growth"] + 0.01
    st.session_state["dcf"] = d


def _universe() -> None:
    st.markdown('<div class="w-section-title">Universe</div>', unsafe_allow_html=True)
    names = {"default50": "Default (~50 large caps)", "sp500": "S&P 500 (bundled snapshot)", "custom": "Custom list / CSV upload"}
    cur = st.session_state.get("universe_name", "default50")
    choice = st.radio("Universe", list(names), format_func=names.get, horizontal=True,
                      index=list(names).index(cur) if cur in names else 0, label_visibility="collapsed")
    if choice == "custom":
        c1, c2 = st.columns(2)
        txt = c1.text_area("Tickers (comma or newline separated)", st.session_state.get("custom_tickers", ""), height=120)
        up = c2.file_uploader("…or upload a CSV with a Symbol/Ticker column", type=["csv", "txt"])
        if up is not None:
            txt = ",".join(parse_tickers(up.getvalue().decode("utf-8", errors="ignore")))
        st.session_state["custom_tickers"] = txt
        st.caption(f"{len(parse_tickers(txt))} tickers parsed.")
    if choice != cur:
        st.session_state["universe_name"] = choice
        st.session_state.pop("_scored_memo", None)
        st.rerun()
    if choice == "sp500":
        if st.button("Refresh S&P 500 list from open dataset"):
            try:
                st.success(f"Refreshed: {refresh_sp500()} tickers.")
            except Exception as exc:
                st.error(f"Couldn't refresh ({exc}). The bundled snapshot still works.")
        st.caption("The full S&P 500 takes a while on free tiers (~4–6 s per ticker for yfinance politeness). Warren fetches in the "
                   "background, resumes across restarts, and ranks whatever is loaded so far.")


@st.fragment(run_every=2)
def _queue() -> None:
    eng = get_engine()
    f = get_fetcher()
    tickers = current_universe()
    status = eng.cache.queue_status(tickers)
    stale = [t for t in tickers if eng.hub.needs_fetch(t)] if not f.running else []
    c1, c2, c3, c4 = st.columns([1, 1, 1, 2])
    if c1.button("▶️ Fetch stale", type="primary", disabled=f.running, width="stretch"):
        f.start(tickers)
        st.rerun(scope="fragment")
    if c2.button("🔁 Force refresh all", disabled=f.running, width="stretch"):
        f.start(tickers, force=True)
        st.rerun(scope="fragment")
    if c3.button("⏸️ Pause", disabled=not f.running, width="stretch"):
        f.stop()
    with c4:
        if f.running:
            st.progress(f.done_count / f.total if f.total else 0.0, text=f"{f.current or '…'} · {f.done_count}/{f.total}")
            st.markdown(f'<div class="w-loading">{humor.loading()}</div>', unsafe_allow_html=True)
        else:
            st.caption(f"Idle. {len(stale)} tickers stale or missing." + (f" Last error: {f.last_error}" if f.last_error else ""))
    counts: dict[str, int] = {}
    for v in status.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    done = counts.get("done", 0) + counts.get("partial", 0)
    st.progress(done / len(tickers) if tickers else 0.0, text=f"Universe loaded: {done}/{len(tickers)} · " +
                " · ".join(f"{STATUS_ICON.get(k, k)} {v}" for k, v in sorted(counts.items())))
    order = {"fetching": 0, "failed": 1, "partial": 2, "pending": 3, "done": 4}
    rows = [[f"<b>{t}</b>", STATUS_ICON.get(v["status"], v["status"]), str(v["attempts"]),
             C.fmt_ts(v["updated_at"]), f'<span style="color:var(--w-muted);font-size:.8rem">{C.esc((v["detail"] or "")[:160])}</span>']
            for t, v in sorted(status.items(), key=lambda kv: (order.get(kv[1]["status"], 9), kv[0]))]
    C.html_table(["Ticker", "Status", "Attempts", "Updated", "Detail"], rows, numeric={2}, max_height=360)


def _budgets() -> None:
    eng = get_engine()
    rl = eng.settings.rate_limits
    st.markdown('<div class="w-section-title">Free-tier budgets & keys</div>', unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        fmp, av = eng.hub.fmp.used_today(), eng.hub.av.used_today()
        st.progress(min(fmp / rl.fmp_daily_budget, 1.0), text=f"Financial Modeling Prep: {fmp}/{rl.fmp_daily_budget} calls today"
                    + ("" if eng.hub.fmp.enabled else " (no key: unused)"))
        st.progress(min(av / rl.alphavantage_daily_budget, 1.0), text=f"Alpha Vantage: {av}/{rl.alphavantage_daily_budget} calls today"
                    + ("" if eng.hub.av.enabled else " (no key: unused)"))
        st.caption(f"SEC EDGAR: ≤ {rl.edgar_requests_per_second:g} req/s (limit 10). yfinance: {rl.yahoo_delay_seconds:g}s between "
                   f"tickers. Finnhub: ≤ {rl.finnhub_per_minute}/min. Budgets reset daily and stop calls before the limit.")
    with c2:
        rows = [[k, "✅ set" if v else "— missing"] for k, v in eng.secrets.status().items()]
        C.html_table(["Key (.env)", "Status"], rows, max_height=300)
        st.caption(f"LLM provider (config.yaml): **{eng.settings.llm_provider}**. Keys are never displayed or logged.")


def render() -> None:
    C.page_title("Control Room", "Turn the dials. Every assumption is explicit, and 'Reset' takes you back to config.yaml.")
    c1, c2 = st.columns([4, 1.3])
    with c2:
        if st.button("↺ Reset to defaults", width="stretch"):
            reset_assumptions()
            st.rerun()
    tabs = st.tabs(["⚖️ Weights & DCF", "🌐 Universe & data queue", "🔑 Budgets & keys"])
    with tabs[0]:
        _weights()
        _dcf()
    with tabs[1]:
        _universe()
        st.markdown('<div class="w-section-title">Fetch queue</div>', unsafe_allow_html=True)
        st.toggle("Auto-fetch stale tickers when the app opens", key="auto_fetch")
        _queue()
    with tabs[2]:
        _budgets()
    C.footer()
