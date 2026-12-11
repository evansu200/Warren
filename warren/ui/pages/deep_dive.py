from __future__ import annotations

import pandas as pd
import streamlit as st

from warren.fmt import big, money, mult, pct
from warren.llm.packet import build_packet
from warren.metrics.calc import is_num
from warren.ui import charts, humor
from warren.ui import components as C
from warren.ui.nav import go
from warren.ui.state import (
    analysis_for,
    current_universe,
    data_timestamp,
    effective_settings,
    get_engine,
    scored_universe,
)
from warren.valuation.dcf import sensitivity_grid

CFG = {"displayModeBar": False}


def _picker() -> str | None:
    analyses, _ = scored_universe()
    options = [a.ticker for a in analyses] or current_universe()
    want = st.session_state.get("deep_ticker")
    if want in options and st.session_state.get("dd_select") != want and not st.session_state.get("dd_other"):
        st.session_state["dd_select"] = want
    c1, c2, c3 = st.columns([2, 2, 1])
    with c1:
        pick = st.selectbox("Ticker from your universe", options, key="dd_select")
    with c2:
        other = st.text_input("…or any US-listed ticker", placeholder="e.g. AAPL", key="dd_other").strip().upper()
    with c3:
        st.write("")
        st.write("")
        fetch = st.button("Fetch / refresh", width="stretch", help="Fetch this ticker now (respects rate limits)")
    ticker = other or pick
    if fetch and ticker:
        with st.spinner(humor.loading()):
            status, detail = get_engine().hub.fetch_ticker(ticker)
        get_engine().cache.queue_set(ticker, status, detail)
        st.session_state.pop("_scored_memo", None)
        (st.success if status == "done" else st.warning)(f"{ticker}: {status}" + ("" if detail == "ok" else f" ({detail[:200]})"))
    st.session_state["deep_ticker"] = ticker
    return ticker


def _hero(a) -> None:
    p = C.P()
    m = a.m
    st.markdown(
        f'<div class="w-card" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:16px">'
        f'<div><div style="font-family:Playfair Display,Georgia,serif;font-size:2.1rem;font-weight:800;line-height:1.1">{C.esc(a.name)}</div>'
        f'<div style="color:var(--w-muted);margin-top:4px">{C.esc(a.ticker)} · {C.esc(a.sector)} · {C.esc(a.industry)}</div>'
        f'<div style="margin-top:10px">{C.badge(a.verdict)} <span class="w-pill">{C.esc(a.verdict.blurb)}</span></div></div>'
        f'<div style="text-align:right"><div style="font-size:.7rem;letter-spacing:.12em;text-transform:uppercase;color:var(--w-muted)">Warren score</div>'
        f'<div style="font-family:Playfair Display,Georgia,serif;font-size:3.2rem;font-weight:800;color:{C.score_color(a.total_score)};line-height:1">'
        f'{a.total_score:.0f}<span style="font-size:1.2rem;color:var(--w-muted)">/100</span></div>'
        f'<div style="color:var(--w-muted);font-size:.85rem">{"Rank #" + str(a.rank) if a.rank else "Not ranked"}</div></div></div>',
        unsafe_allow_html=True,
    )
    C.kpi_row([
        ("Price", money(a.price), f"market cap {big(m.get('market_cap'))}"),
        ("Intrinsic value (base)", money(a.dcf.iv("base")), f"bear {money(a.dcf.iv('bear'))} · bull {money(a.dcf.iv('bull'))}"),
        ("Margin of safety", pct(a.dcf.mos("base"), 0, signed=True), "vs base-case value"),
        ("ROIC (median)", pct(m.get("roic_median")), f"ROE {pct(m.get('roe_median'))}"),
        ("Net debt / EBITDA", mult(m.get("net_debt_to_ebitda")), f"coverage {mult(m.get('interest_coverage'))}"),
        ("History", f"{m.get('years_of_data', 0)} yrs", f"through FY{m.get('latest_fiscal_year', '?')}"),
    ])
    _ = p


def _why(a) -> None:
    p = C.P()
    C.thesis(a)
    st.markdown('<div class="w-section-title">Score breakdown</div>', unsafe_allow_html=True)
    c1, c2 = st.columns([1, 1])
    with c1:
        st.plotly_chart(charts.radar([a], p), width="stretch", config=CFG)
    with c2:
        st.plotly_chart(charts.component_bars(a, p), width="stretch", config=CFG)
        w = a.score.weights_used
        formula = " + ".join(f"{c.score:.0f}×{w.get(k, 0):.0%}" for k, c in a.score.components.items())
        st.markdown(f'<div class="w-card"><h4>How the total is computed</h4><p style="margin:0">Total = {formula} = '
                    f'<b>{a.score.quant_score:.1f}</b>'
                    + (f" {a.score.qual_adjustment:+.1f} (qualitative, bounded ±10)" if a.score.qual_adjustment else "")
                    + "</p><p style='color:var(--w-muted);font-size:.85rem;margin:.4rem 0 0 0'>Each sub-metric earns 0–100 points on a "
                    "linear scale between a 'bad' and a 'good' threshold. Missing data earns "
                    f"{effective_settings().missing_metric_points:.0f} pts; non-applicable metrics are skipped.</p></div>",
                    unsafe_allow_html=True)
    for comp in a.score.components.values():
        with st.expander(f"{comp.label}: {comp.score:.0f}/100 · data coverage {comp.coverage:.0%}", expanded=comp.key == "business_quality"):
            rows = []
            for s in comp.subs:
                status = {"ok": "✅", "missing": "❔ missing", "n/a": "➖ n/a"}[s.status]
                pts = f"{s.points:.0f}" if s.status != "n/a" else "–"
                rows.append([C.esc(s.label), C.esc(s.display), f'<b style="color:{C.score_color(s.points if s.status != "n/a" else None)}">{pts}</b>',
                             f"{s.weight:g}", status, f'<span style="color:var(--w-muted);font-size:.82rem">{C.esc(s.explanation)}</span>'])
            C.html_table(["Metric", "Value", "Points", "Weight", "Status", "Why"], rows, numeric={1, 2, 3}, max_height=520)


def _charts(a) -> None:
    p = C.P()
    s = a.metrics.series
    if s.empty:
        C.empty_state("too_hard")
        return
    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(charts.lines(s, {"roe": "ROE", "roic": "ROIC"}, p, "Return on equity & invested capital", ref=0.15,
                                     ref_label="15% bar"), width="stretch", config=CFG)
        st.plotly_chart(charts.revenue_eps(s, p), width="stretch", config=CFG)
        st.plotly_chart(charts.share_count(s, p), width="stretch", config=CFG)
    with c2:
        st.plotly_chart(charts.lines(s, {"gross_margin": "Gross", "operating_margin": "Operating", "net_margin": "Net"}, p,
                                     "Margins (pricing power)"), width="stretch", config=CFG)
        st.plotly_chart(charts.fcf_vs_ni(s, p), width="stretch", config=CFG)
        st.plotly_chart(charts.debt(s, p), width="stretch", config=CFG)
    if a.m.get("negative_equity"):
        st.caption("ROE is blank where shareholders' equity is negative (common after heavy buybacks); ROIC is the better guide here.")


def _valuation(a) -> None:
    p = C.P()
    if not a.dcf.valid:
        C.empty_state("too_hard", " ".join(a.dcf.notes))
        return
    c1, c2 = st.columns([3, 2])
    with c1:
        st.plotly_chart(charts.dcf_scenarios(a, p), width="stretch", config=CFG)
    with c2:
        st.plotly_chart(charts.mos_gauge(a.dcf.mos("base"), p), width="stretch", config=CFG)
    inp = a.dcf_inputs
    rows = [[n.title(), pct(s.growth), pct(s.discount_rate), pct(s.terminal_growth), money(s.intrinsic_value_per_share),
             pct(s.margin_of_safety, 0, signed=True), pct(s.terminal_share, 0)] for n, s in a.dcf.scenarios.items()]
    C.html_table(["Scenario", "Growth (yrs 1–5)", "Discount rate", "Terminal growth", "Value / share", "MoS", "Terminal share of value"],
                 rows, numeric={1, 2, 3, 4, 5, 6}, max_height=240)
    st.markdown(
        f'<div class="w-card"><h4>Inputs (all computed from filings)</h4>'
        f'<p>Base owner earnings {big(inp.base_owner_earnings)} ({effective_settings().dcf.base_earnings}) · historical growth used '
        f'{pct(inp.historical_growth)} (min of revenue and owner-earnings CAGR) · net debt {big(inp.net_debt)} · '
        f'shares {inp.shares / 1e6:,.0f}M · {effective_settings().dcf.high_growth_years} growth years + '
        f'{effective_settings().dcf.fade_years} fade years. Adjust assumptions live in the Control Room.</p></div>',
        unsafe_allow_html=True)
    if a.dcf.aggressive_flags:
        C.card("⚠️ Depends on aggressive assumptions", C.flag_list(a.dcf.aggressive_flags, "⚠️"))
    for n in a.dcf.notes:
        st.caption(f"ℹ️ {n}")
    base = effective_settings().dcf.scenarios["base"]
    growths = [0.0, 0.03, 0.05, 0.08, 0.10, 0.12]
    discounts = [0.08, 0.09, 0.10, 0.11, 0.12]
    grid = sensitivity_grid(inp, effective_settings().dcf, growths, discounts)
    if grid:
        st.plotly_chart(charts.sensitivity_heatmap(grid, growths, discounts, a.price, p), width="stretch", config=CFG)
        st.caption(f"Terminal growth fixed at the base case ({pct(base.terminal_growth)}).")


def _flags(a) -> None:
    c1, c2 = st.columns(2)
    with c1:
        C.card("🟢 Green flags", C.flag_list(a.green_flags, "✅"))
    with c2:
        C.card("🔴 Red flags", C.flag_list(a.red_flags, "🚩"))
    C.card("🙃 Invert: what could make this analysis wrong", C.flag_list(a.risks, "•"))
    if a.warnings:
        C.card("🧾 Data-quality warnings", C.flag_list(a.warnings, "⚠️"))
    if a.exclusions:
        C.card("📥 Why it's in the Too Hard Pile", C.flag_list(a.exclusions, "⛔"))


def _packet(a) -> None:
    eng = get_engine()
    settings = effective_settings()
    st.markdown('<div class="w-sub">Everything Warren computed, plus 10-K excerpts (business, risk factors, MD&A), recent headlines, '
                'and the qualitative checklist, formatted for you to paste into any chat. All numbers come from code; the '
                'prompt forbids the model from adding any.</div>', unsafe_allow_html=True)
    include = st.toggle("Include 10-K text (one extra SEC request, cached 30 days)", value=True, key="pk_filings")
    key = f"packet:{a.ticker}:{include}"
    if st.button("📄 Build research packet", type="primary") or key in st.session_state:
        if key not in st.session_state:
            with st.spinner("Reading 10-Ks so you don't have to..."):
                st.session_state[key] = build_packet(a, eng.hub, include_filings=include)
        packet = st.session_state[key]
        C.copy_button(packet, key=f"copy_{a.ticker}")
        st.download_button("⬇️ Download packet (.md)", packet, file_name=f"warren-packet-{a.ticker}.md", mime="text/markdown")
        with st.expander("Preview packet", expanded=False):
            st.code(packet, language="markdown")
        if settings.llm_provider != "none":
            _llm(a, packet)
        else:
            st.caption("Qualitative LLM layer is off (llm_provider: none). Set it to 'ollama' or 'gemini' in config.yaml to run "
                       "these questions automatically with a free model.")


def _llm(a, packet: str) -> None:
    from warren.llm.providers import LLMError, assess
    from warren.llm.schema import QUESTIONS

    eng = get_engine()
    st.markdown('<div class="w-section-title">Qualitative assessment</div>', unsafe_allow_html=True)
    cached = eng.cache.get_any("llm_assessment", f"{eng.settings.llm_provider}:{a.ticker}")
    if st.button(f"🤖 Run with {eng.settings.llm_provider}") :
        with st.spinner("Consulting the inverted checklist..."):
            try:
                assess(packet, a.ticker, eng.settings, eng.secrets, eng.cache, force=True)
                st.session_state.pop("_scored_memo", None)
                st.rerun()
            except LLMError as exc:
                st.error(f"{exc}. Warren's score stays purely quantitative.")
    if cached:
        q = cached[0]
        st.caption(f"{q.get('provider')} / {q.get('model')}. Adjustment applied: {q.get('score_adjustment'):+d} (bounded ±"
                   f"{eng.settings.qualitative_max_adjustment:.0f}).")
        for k, title in QUESTIONS.items():
            ans = q.get(k, {})
            C.card(f"{title.split('?')[0]}?", f"<p>{C.esc(ans.get('answer', ''))}</p><span class='w-pill'>confidence: {C.esc(ans.get('confidence'))}</span>")
        C.card("Adjustment rationale", f"<p>{C.esc(q.get('adjustment_rationale', ''))}</p>")
        if q.get("unverified_numbers"):
            st.warning("Numbers in the answer that don't appear in the packet (treat with suspicion): " + ", ".join(q["unverified_numbers"]))


def _data(a) -> None:
    s = a.metrics.series
    if s.empty:
        C.empty_state("too_hard")
        return
    money_cols = ["revenue", "net_income", "operating_cash_flow", "capex", "d_and_a", "fcf", "owner_earnings", "total_debt", "cash",
                  "net_debt", "equity", "ebit", "ebitda", "dividends_paid", "buybacks", "market_cap_hist"]
    pct_cols = ["gross_margin", "operating_margin", "net_margin", "roe", "roic", "fcf_conversion", "payout_ratio_fcf"]
    x_cols = ["debt_to_equity", "net_debt_to_ebitda", "interest_coverage", "pe_hist", "p_fcf_hist", "ev_ebit_hist"]
    show = pd.DataFrame(index=s.index)
    for c in money_cols:
        if c in s:
            show[c] = s[c].map(big)
    for c in pct_cols:
        if c in s:
            show[c] = s[c].map(pct)
    for c in x_cols:
        if c in s:
            show[c] = s[c].map(mult)
    show["eps"] = s["eps"].map(money)
    show["shares"] = s["shares"].map(lambda v: f"{v / 1e6:,.0f}M" if is_num(v) else "—")
    t = show.T
    C.html_table(["Metric"] + [str(c) for c in t.columns], [[k.replace("_", " ")] + list(r) for k, r in t.iterrows()],
                 numeric=set(range(1, len(t.columns) + 1)), max_height=700)
    st.download_button("⬇️ Download annual data (CSV)", s.to_csv().encode(), file_name=f"warren-{a.ticker}-annual.csv", mime="text/csv")
    st.caption("Sources: " + ", ".join(f"{k} fetched {C.fmt_ts(v)}" for k, v in a.timestamps.items())
               + ". '—' means the figure was not reported in a form Warren could read: never filled in or guessed.")


def render() -> None:
    C.page_title("Stock Deep Dive", "One business, examined like a shareholder letter: what it earns, what it's worth, and what could go wrong.")
    ticker = _picker()
    if not ticker:
        C.empty_state("no_data")
        C.footer()
        return
    a = analysis_for(ticker)
    if a is None:
        C.empty_state("too_hard", f"No cached data for {ticker} yet. Click 'Fetch / refresh' above (it may still be in the queue).")
        C.footer()
        return
    _hero(a)
    b1, b2, b4, b3, _ = st.columns([1.4, 1.4, 1.4, 1.2, 0.6])
    eng = get_engine()
    watching = a.ticker in eng.cache.watchlist()
    if b1.button("📌 Unpin" if watching else "📌 Pin to watchlist", width="stretch"):
        (eng.cache.unwatch if watching else eng.cache.watch)(a.ticker)
        st.rerun()
    if b2.button("⚖️ Add to compare", width="stretch"):
        cmp = [t for t in st.session_state.get("compare", []) if t != a.ticker][:3] + [a.ticker]
        go("compare", compare=cmp)
    if b4.button(f"💬 Ask Warren about {a.ticker}", width="stretch"):
        go("ask", ask_prefill=f"Tell me about {a.ticker}. Should I buy it?")
    if a.exclusions:
        b3.markdown(C.badge(a.verdict), unsafe_allow_html=True)
        st.warning("**Too Hard Pile:** " + " ".join(a.exclusions) + " The score below is shown for transparency only; it is not ranked.")
    tabs = st.tabs(["🧠 Why this score", "📈 10-year charts", "💰 Valuation", "🚩 Flags & risks", "📄 Research packet", "🗂️ Data"])
    with tabs[0]:
        _why(a)
    with tabs[1]:
        _charts(a)
    with tabs[2]:
        _valuation(a)
    with tabs[3]:
        _flags(a)
    with tabs[4]:
        _packet(a)
    with tabs[5]:
        _data(a)
    C.footer(data_timestamp([a]))
