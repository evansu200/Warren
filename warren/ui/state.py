"""Glue between Streamlit and the engine. No business logic lives here: only caching and session state."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

import streamlit as st

from warren.config import DCFConfig, Settings, Weights, load_settings
from warren.data.queue import BackgroundFetcher
from warren.data.universe import load_universe, parse_tickers
from warren.engine import Engine, StockAnalysis, analyze_bundle, reprice, score_universe


# ---------------------------------------------------------------------------
# process-wide singletons
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_engine() -> Engine:
    from warren.logging_setup import setup_logging

    setup_logging(console=False)
    return Engine()


@st.cache_resource(show_spinner=False)
def get_fetcher() -> BackgroundFetcher:
    return BackgroundFetcher(get_engine().hub)


def base_settings() -> Settings:
    return load_settings()


# ---------------------------------------------------------------------------
# session defaults & overrides (live sliders)
# ---------------------------------------------------------------------------
def init_session() -> None:
    s = get_engine().settings
    ss = st.session_state
    ss.setdefault("weights", s.weights.model_dump())
    ss.setdefault("dcf", s.dcf.model_dump())
    ss.setdefault("universe_name", s.universe)
    ss.setdefault("custom_tickers", "")
    ss.setdefault("auto_fetch", True)
    ss.setdefault("auto_fetch_started", False)
    ss.setdefault("compare", [])
    ss.setdefault("deep_ticker", None)
    if "dark" not in ss:
        try:
            ss["dark"] = st.context.theme.type == "dark"
        except Exception:
            ss["dark"] = False


def reset_assumptions() -> None:
    s = load_settings()
    st.session_state["weights"] = s.weights.model_dump()
    st.session_state["dcf"] = s.dcf.model_dump()
    for k in list(st.session_state):
        if k.startswith(("w_", "dcf_")):
            del st.session_state[k]


def effective_settings() -> Settings:
    eng = get_engine()
    return eng.settings.model_copy(update={
        "weights": Weights(**st.session_state["weights"]),
        "dcf": DCFConfig.model_validate(st.session_state["dcf"]),
    })


def current_universe() -> list[str]:
    name = st.session_state.get("universe_name", "default50")
    if name == "custom":
        return parse_tickers(st.session_state.get("custom_tickers", ""))
    return load_universe(name)


# ---------------------------------------------------------------------------
# macro (cached 1h in the UI; the engine cache holds it for a day)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def macro_snapshot() -> dict[str, Any]:
    return get_engine().macro()


def treasury() -> float | None:
    v = (macro_snapshot().get("DGS10") or {}).get("value")
    return v / 100 if v is not None else None


# ---------------------------------------------------------------------------
# analyses: per-ticker cache keyed by that ticker's data version + DCF assumptions
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False, max_entries=5000)
def _analysis(ticker: str, version: float, dcf_json: str, treasury_10y: float | None) -> StockAnalysis | None:
    eng = get_engine()
    raw = eng.hub.load(ticker)
    if not raw.facts and not raw.yahoo:
        return None
    settings = eng.settings.model_copy(update={"dcf": DCFConfig.model_validate_json(dcf_json)})
    try:
        return analyze_bundle(raw, settings, treasury_10y, sector_fallback=eng._sectors)
    except Exception as exc:  # one bad ticker never breaks the page
        eng.cache.queue_set(ticker, "failed", f"analysis error: {type(exc).__name__}: {exc}")
        return None


def scored_universe(tickers: list[str] | None = None) -> tuple[list[StockAnalysis], list[str]]:
    """Analyses for the universe, scored with the session's live weights. Memoized in session_state."""
    eng = get_engine()
    tickers = tickers if tickers is not None else current_universe()
    versions = eng.cache.versions(tickers)
    settings = effective_settings()
    dcf_json = settings.dcf.model_dump_json()
    t10 = treasury()
    live = st.session_state.get("live_prices")
    key = hashlib.sha1(json.dumps([sorted(versions.items()), st.session_state["weights"], dcf_json, t10, tickers,
                                   live["at"] if live else None], default=str).encode()).hexdigest()
    memo = st.session_state.get("_scored_memo")
    if memo and memo[0] == key:
        return memo[1], memo[2]
    analyses, not_loaded = [], []
    for t in tickers:
        a = _analysis(t, versions.get(t, 0.0), dcf_json, t10) if t in versions else None
        if a and live and (q := live["quotes"].get(t)) and q.get("price"):
            a = reprice(a, q["price"])
        (analyses.append(a) if a else not_loaded.append(t))
    quals = eng.load_qualitative([a.ticker for a in analyses]) if settings.llm_provider != "none" else None
    scored = score_universe(analyses, settings, st.session_state["weights"], quals)
    st.session_state["_scored_memo"] = (key, scored, not_loaded)
    maybe_record_snapshot(scored)
    return scored, not_loaded


def refresh_live_prices(tickers: list[str]) -> tuple[int, int]:
    """Fetch live quotes for the universe in one batch and re-score at those prices. Returns (got, asked)."""
    quotes = get_engine().hub.yahoo.live_quotes(tickers)
    st.session_state["live_prices"] = {"at": time.time(), "quotes": quotes}
    return len(quotes), len(tickers)


def live_prices_label() -> str | None:
    """'Dec 09, 2026 12:14 ET' for the latest trade in the live snapshot, or None if using cached closes."""
    live = st.session_state.get("live_prices")
    if not live or not live["quotes"]:
        return None
    latest = max(live["quotes"].values(), key=lambda q: q.get("quote_ts", 0))
    return latest.get("quote_time_display")


def maybe_record_snapshot(analyses: list[StockAnalysis]) -> None:
    """Record score history (default weights only) at most every 12h so the watchlist can show changes."""
    eng = get_engine()
    if st.session_state.get("live_prices"):
        return
    if st.session_state["weights"] != eng.settings.weights.model_dump():
        return
    if st.session_state["dcf"] != eng.settings.dcf.model_dump():
        return
    last = eng.cache.last_snapshot_time()
    if last and time.time() - last < 12 * 3600:
        return
    if analyses:
        eng.record(analyses)


def analysis_for(ticker: str) -> StockAnalysis | None:
    """Analysis for one ticker in the context of the current universe (sector medians), or standalone."""
    scored, _ = scored_universe()
    for a in scored:
        if a.ticker == ticker:
            return a
    eng = get_engine()
    v = eng.cache.versions([ticker]).get(ticker)
    if v is None:
        return None
    settings = effective_settings()
    a = _analysis(ticker, v, settings.dcf.model_dump_json(), treasury())
    if a:
        score_universe([a], settings, st.session_state["weights"])
    return a


def data_timestamp(analyses: list[StockAnalysis]) -> tuple[float | None, float | None]:
    ts = [t for a in analyses for t in a.timestamps.values()]
    return (min(ts), max(ts)) if ts else (None, None)


def maybe_autostart_fetch() -> None:
    ss = st.session_state
    if not ss.get("auto_fetch") or ss.get("auto_fetch_started"):
        return
    ss["auto_fetch_started"] = True
    eng = get_engine()
    tickers = current_universe()
    if any(eng.hub.needs_fetch(t) for t in tickers):
        get_fetcher().start(tickers, max_fetch=None)
