"""Streamlit entry point (called from top-level app.py)."""

from __future__ import annotations

import streamlit as st

from warren.ui import components as C
from warren.ui import humor
from warren.ui.assets import logo_paths
from warren.ui.nav import PAGES
from warren.ui.state import current_universe, get_engine, get_fetcher, init_session, maybe_autostart_fetch


@st.fragment(run_every=3)
def fetch_status() -> None:
    f = get_fetcher()
    eng = get_engine()
    tickers = current_universe()
    st_map = eng.cache.queue_status(tickers)
    loaded = len(eng.cache.versions(tickers))
    failed = sum(1 for v in st_map.values() if v["status"] == "failed")
    if f.running:
        frac = f.done_count / f.total if f.total else 0.0
        st.progress(frac, text=f"Fetching {f.current or '…'} ({f.done_count}/{f.total})")
        st.markdown(f'<div class="w-loading">{humor.LOADING[int(f.done_count) % len(humor.LOADING)]}</div>', unsafe_allow_html=True)
    st.caption(f"📦 {loaded}/{len(tickers)} tickers cached" + (f" · ⚠️ {failed} failed" if failed else ""))
    latest = eng.cache.latest_fetch_time()
    seen = st.session_state.get("_seen_fetch_ts")
    if seen is None:
        st.session_state["_seen_fetch_ts"] = latest
    elif latest and latest > seen:
        if st.button("🔄 New data loaded: refresh rankings", width="stretch", type="primary"):
            st.session_state["_seen_fetch_ts"] = latest
            st.rerun(scope="app")


def sidebar() -> None:
    full, icon = logo_paths(C.P())
    st.logo(full, size="large", icon_image=icon)
    with st.sidebar:
        st.toggle("🌙 Dark mode", key="dark")
        fetch_status()


def main() -> None:
    st.set_page_config(page_title="Warren: patient value research", page_icon="🏰", layout="wide",
                       initial_sidebar_state="expanded")
    init_session()
    C.inject_theme()
    maybe_autostart_fetch()

    from warren.ui.pages import (
        about,
        ask,
        backtest,
        compare,
        control_room,
        dashboard,
        deep_dive,
        screener,
        watchlist,
    )

    pages = [
        st.Page(dashboard.render, title="Dashboard", icon="🏰", url_path="dashboard", default=True),
        st.Page(deep_dive.render, title="Stock Deep Dive", icon="🔎", url_path="deep-dive"),
        st.Page(ask.render, title="Ask Warren", icon="💬", url_path="ask"),
        st.Page(screener.render, title="Screener", icon="🧮", url_path="screener"),
        st.Page(compare.render, title="Compare", icon="⚖️", url_path="compare"),
        st.Page(watchlist.render, title="Watchlist", icon="📌", url_path="watchlist"),
        st.Page(backtest.render, title="Time Machine", icon="⏳", url_path="backtest"),
        st.Page(control_room.render, title="Control Room", icon="🎛️", url_path="control-room"),
        st.Page(about.render, title="About & Disclaimer", icon="📜", url_path="about"),
    ]
    PAGES.update({pg.url_path: pg for pg in pages})
    nav = st.navigation(pages)
    sidebar()
    nav.run()
