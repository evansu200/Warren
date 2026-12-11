"""Ask Warren agent: tools, live re-pricing, offline answers, and the LLM tool loops (all offline, mocked)."""

from types import SimpleNamespace

import pytest

from tests.test_engine import bundle
from warren.agent import chat as chat_mod
from warren.agent.chat import ChatAgent, unverified_numbers
from warren.agent.offline import answer, find_tickers
from warren.agent.tools import Toolbox, with_live_price
from warren.config import Secrets
from warren.data.yahoo import quotes_from_bars
from warren.engine import analyze_bundle, reprice, score_universe

QUOTE = {"ticker": "GOOD", "price": 50.0, "previous_close": 49.0, "change_pct": 50 / 49 - 1, "day_low": 48.5,
         "day_high": 50.5, "quote_time_display": "Dec 08, 2026 15:59 ET", "quote_ts": 1000.0, "fetched_at": 1030.0}


class FakeHub:
    def __init__(self):
        self.yahoo = SimpleNamespace(live_quote=lambda t, ttl=60: {**QUOTE, "ticker": t})
        self.edgar = SimpleNamespace(ticker_map=lambda: {"GOOD": {"cik": 1, "name": "Good Corp"},
                                                         "WEAK": {"cik": 2, "name": "Weak Inc"}},
                                     tenk_sections=lambda t: {"error": "offline test"})

    def needs_fetch(self, t):
        return False

    def news(self, t):
        return [{"date": "2026-12-08", "source": "Wire", "headline": "Good Corp does a thing"}], "test"


@pytest.fixture
def toolbox(settings):
    good = analyze_bundle(bundle("GOOD"), settings, treasury_10y=0.04)
    from tests.conftest import make_facts

    weak = analyze_bundle(bundle("WEAK", make_facts(growth=-0.03, op_margin=0.06, share_change=0.03)), settings)
    analyses = score_universe([good, weak], settings)
    eng = SimpleNamespace(hub=FakeHub(), settings=settings, treasury=lambda: 0.04,
                          macro=lambda: {"DGS10": {"value": 4.5, "date": "2026-12-07"}, "source": "FRED"})
    return Toolbox(eng, lambda: analyses, settings)


def test_live_price_reprices_margin_of_safety(toolbox):
    a = toolbox.analysis("GOOD")
    live = with_live_price(a, a.price * 2)
    iv = a.dcf.iv("base")
    assert live.dcf.iv("base") == iv  # value comes from filings, unchanged
    assert live.dcf.mos("base") == pytest.approx((iv - a.price * 2) / iv)
    assert live.m["pe"] == pytest.approx(a.m["pe"] * 2)
    assert a.price != live.price  # original untouched


def test_reprice_rescores_and_reranks(settings, toolbox):
    good, weak = toolbox.analysis("GOOD"), toolbox.analysis("WEAK")
    cheap = reprice(good, good.price * 0.5)
    assert cheap.m["mos_base"] == pytest.approx(cheap.dcf.mos("base")) and cheap.m["mos_base"] > good.m["mos_base"]
    rescored = score_universe([cheap, reprice(weak, weak.price)], settings)
    assert rescored[0].score.components["valuation"].score > good.score.components["valuation"].score
    assert rescored[0].thesis and good.price != cheap.price


def test_quotes_from_bars_parses_last_trade_and_prior_close():
    import pandas as pd

    idx = pd.DatetimeIndex(["2026-12-08 15:58", "2026-12-08 15:59", "2026-12-09 09:30", "2026-12-09 12:14"],
                           tz="America/New_York")
    bars = pd.DataFrame({"Close": [99.0, 100.0, 101.0, 95.0], "High": [99, 100, 102, 101], "Low": [98, 99, 100, 94],
                         "Volume": [1, 1, 10, 20]}, index=idx)
    q = quotes_from_bars({"X": bars}, 0.0)["X"]
    assert q["price"] == 95.0 and q["previous_close"] == 100.0 and q["change_pct"] == pytest.approx(-0.05)
    assert q["day_high"] == 102 and q["day_low"] == 94 and q["day_volume"] == 30
    assert q["quote_time_display"] == "Dec 09, 2026 12:14 ET"


def test_stock_analysis_tool_uses_live_quote(toolbox):
    d = toolbox.get_stock_analysis("good corp")
    assert d["ticker"] == "GOOD"
    assert d["live_quote"]["price"] == "$50.00"
    assert d["live_quote"]["last_trade_time"] == "Dec 08, 2026 15:59 ET"
    assert "thesis" in d and d["thesis"]["case_for"]
    assert toolbox.get_stock_analysis("NOPE")["error"]


def test_unverified_numbers_flags_only_unknown_figures():
    sources = ['{"price": "$220.54", "roic": "32.3%", "mcap": "$85.8B"}']
    text = "Adobe trades at $220.54 with 32.3% ROIC and a $86B cap (rounded); worth $400 with 41% ROIC. Over 5 years in 2026."
    assert unverified_numbers(text, sources) == ["$400", "41"]


def test_offline_routes_questions(toolbox):
    assert find_tickers("Tell me about GOOD and $WEAK", toolbox) == ["GOOD", "WEAK"]
    assert "AI" not in find_tickers("Is AI a risk for GOOD?", toolbox)
    overview = answer("Should I buy GOOD?", toolbox)
    assert "your call" in overview and "$50.00" in overview and "Bottom line" in overview
    assert "GOOD vs WEAK" in answer("compare GOOD and WEAK", toolbox)
    assert "Treasury" in answer("what's the 10 year treasury?", toolbox)
    assert "Wire" in answer("latest news on GOOD", toolbox)
    assert "FY" in answer("show GOOD 10-year history", toolbox)
    follow_up = answer("what could go wrong with it?", toolbox, [{"role": "user", "content": "tell me about GOOD"}])
    assert "What could make this wrong" in follow_up
    assert "I'm **Warren**" in answer("hello", toolbox)
    assert {c["tool"] for c in toolbox.log} >= {"get_stock_analysis", "compare_stocks", "get_macro", "get_news"}


def test_live_quotes_do_not_bump_data_versions(tmp_path):
    from warren.data.cache import Cache

    c = Cache(tmp_path / "c.sqlite")
    c.put("yahoo", "GOOD", {"price": 1})
    v = c.versions(["GOOD"])["GOOD"]
    latest = c.latest_fetch_time()
    c.put("yahoo_live", "GOOD", {"price": 2})
    c.put("edgar_10k_text_v3", "GOOD", {"x": 1})
    assert c.versions(["GOOD"])["GOOD"] == v
    assert c.latest_fetch_time() == latest


def _agent(toolbox, settings, provider):
    s = settings.model_copy(update={"chat_provider": provider})
    return ChatAgent(toolbox, s, Secrets(gemini_key="test-key" if provider == "gemini" else None))


def test_gemini_tool_loop(monkeypatch, toolbox, settings):
    responses = [
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {"name": "get_live_quote", "args": {"ticker": "GOOD"}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "GOOD last traded at $50.00; I'd guess $75 fair."}]}}]},
    ]
    sent = []

    def fake_post(url, json, headers, timeout):
        sent.append(json)
        return SimpleNamespace(status_code=200, json=lambda: responses[len(sent) - 1])

    import requests

    monkeypatch.setattr(requests, "post", fake_post)
    r = _agent(toolbox, settings, "gemini").reply([], "price of GOOD?")
    assert r.mode == "gemini" and "$50.00" in r.text
    assert [c["tool"] for c in r.tool_calls] == ["get_live_quote"]
    assert sent[1]["contents"][-1]["parts"][0]["functionResponse"]["name"] == "get_live_quote"
    assert r.unverified == ["$75"]


def test_ollama_tool_loop_and_fallback(monkeypatch, toolbox, settings):
    monkeypatch.setattr(chat_mod, "ollama_available", lambda host: True)
    replies = iter([
        {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "get_leaderboard", "arguments": {"top_n": 2}}}]}},
        {"message": {"role": "assistant", "content": "GOOD ranks first."}},
    ])
    monkeypatch.setattr(chat_mod, "request", lambda *a, **k: SimpleNamespace(json=lambda: next(replies)))
    r = _agent(toolbox, settings, "ollama").reply([], "top picks?")
    assert r.mode == "ollama" and r.text == "GOOD ranks first." and r.tool_calls[0]["tool"] == "get_leaderboard"

    def boom(*a, **k):
        raise chat_mod.FetchError("connection refused")

    monkeypatch.setattr(chat_mod, "request", boom)
    r = _agent(toolbox, settings, "ollama").reply([], "tell me about GOOD")
    assert r.mode == "offline" and r.error and "GOOD" in r.text
