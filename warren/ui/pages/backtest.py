from __future__ import annotations

from datetime import date

import streamlit as st

from warren.backtest.simple import CAVEATS, run_backtest
from warren.fmt import pct
from warren.ui import charts
from warren.ui import components as C
from warren.ui.state import current_universe, get_engine


@st.cache_data(show_spinner=False, ttl=6 * 3600)
def _run(tickers: tuple[str, ...], top_n: int, start_year: int, version: float):
    return run_backtest(get_engine(), list(tickers), top_n=top_n, start_year=start_year)


def render() -> None:
    C.page_title("Time Machine", "A simple point-in-time backtest: each March 31, rank using only filings and prices available "
                 "that day; hold the top picks for a year (total return); compare with SPY.")
    st.warning("**Read before trusting:** " + " ".join(CAVEATS))
    c1, c2, c3 = st.columns([1, 1, 2])
    top_n = c1.slider("Top N picks", 3, 20, 10)
    start = c2.slider("First rebalance year", 2012, date.today().year - 2, 2016)
    eng = get_engine()
    if c3.button("⏳ Run backtest (cached data only, plus SPY)", type="primary") or st.session_state.get("_bt_ran"):
        st.session_state["_bt_ran"] = True
        with st.spinner("Ignoring the market's mood swings, one year at a time..."):
            res = _run(tuple(current_universe()), top_n, start, eng.cache.latest_fetch_time() or 0)
        cum = res.cumulative()
        if len(cum) < 2:
            C.empty_state("no_data", "Not enough cached history yet. Load more tickers first.")
        else:
            st.plotly_chart(charts.backtest_chart(cum, C.P()), width="stretch", config={"displayModeBar": False})
            yrs = len(cum) - 1
            cagr_w = cum[-1][1] ** (1 / yrs) - 1
            cagr_s = cum[-1][2] ** (1 / yrs) - 1
            wins = sum(1 for y in res.years if y.portfolio_return is not None and y.spy_return is not None and y.portfolio_return > y.spy_return)
            C.kpi_row([("Warren screen CAGR", pct(cagr_w), f"$1 → ${cum[-1][1]:.2f}"), ("SPY CAGR", pct(cagr_s), f"$1 → ${cum[-1][2]:.2f}"),
                       ("Years beating SPY", f"{wins}/{yrs}", "small sample: luck is likely"),
                       ("Universe", str(res.universe_size), "tickers with cached history")])
            rows = [[str(y.as_of), pct(y.portfolio_return, 1, signed=True), pct(y.spy_return, 1, signed=True), ", ".join(y.picks)]
                    for y in res.years]
            C.html_table(["Rebalance date", "Warren picks", "SPY", "Holdings"], rows, numeric={1, 2})
    C.footer()
