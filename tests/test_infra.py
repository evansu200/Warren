"""Cache TTL, free-tier budgets, universes, LLM schema, and packets (all offline)."""

import time

import pytest
from pydantic import ValidationError

from tests.test_engine import bundle
from warren.config import Secrets
from warren.data.cache import Cache
from warren.data.edgar import extract_10k_sections, html_to_text
from warren.data.universe import parse_tickers
from warren.engine import analyze_bundle, score_universe
from warren.llm.packet import RULES, build_packet
from warren.llm.schema import QualitativeAssessment, unverified_numbers


@pytest.fixture
def cache(tmp_path):
    return Cache(tmp_path / "c.sqlite")


def test_10k_section_extraction_skips_toc_and_cross_references():
    body = "Real business description. " * 30
    risks = "Real risk discussion. " * 30
    doc = (
        "<div>Item 1. Business</div><div>3</div><div>Item 1A. Risk Factors</div><div>14</div>"
        '<p>Forward-looking text; see "Item 1A. Risk Factors" of this report for more.</p>'
        f"<div>ITEM 1. B<span>USINESS</span></div><p>{body}</p>"
        f"<div>ITEM 1A. RIS<span>K FACTORS</span></div><p>{risks}</p>"
        "<div>Item 1B. Unresolved Staff Comments</div><p>None.</p>"
    )
    s = extract_10k_sections(html_to_text(doc), max_chars=5000)
    assert s["business"].startswith("ITEM 1. BUSINESS") and "Real business" in s["business"]
    assert s["risk_factors"].startswith("ITEM 1A. RISK FACTORS") and "Real risk" in s["risk_factors"]
    assert "Unresolved" not in s["risk_factors"]
    assert s["mdna"].lower().startswith("insufficient data")


def test_cache_ttl(cache):
    cache.put("src", "K", {"a": 1})
    assert cache.get("src", "K", ttl_seconds=60) == {"a": 1}
    assert cache.get("src", "K", ttl_seconds=-1) is None  # stale
    assert cache.get_any("src", "K")[0] == {"a": 1}  # stale fallback still available
    assert cache.is_fresh("src", "K", 60)


def test_budget_stops_at_limit(cache):
    assert all(cache.try_spend("fmp", 3) for _ in range(3))
    assert cache.try_spend("fmp", 3) is False
    assert cache.budget_used("fmp") == 3


def test_queue_and_watchlist(cache):
    cache.queue_set("AAA", "failed", "boom", bump_attempt=True)
    st = cache.queue_status(["AAA", "BBB"])
    assert st["AAA"]["status"] == "failed" and st["AAA"]["attempts"] == 1
    assert st["BBB"]["status"] == "pending"
    cache.watch("ko")
    assert cache.watchlist() == ["KO"]
    cache.record_scores([{"ticker": "KO", "score": 50.0}])
    time.sleep(0.01)
    assert cache.score_history("KO")[0]["score"] == 50.0


def test_parse_tickers_formats():
    assert parse_tickers("aapl, msft\nbrk.b") == ["AAPL", "MSFT", "BRK-B"]
    assert parse_tickers("Symbol,Name\nKO,Coca-Cola\nPEP,Pepsi") == ["KO", "PEP"]
    assert parse_tickers("# comment\nKO\nKO") == ["KO"]


def test_secrets_never_leak_in_repr():
    s = Secrets(fmp_key="SUPERSECRET", gemini_key="ALSOSECRET")
    assert "SUPERSECRET" not in repr(s) and "ALSOSECRET" not in str(s)
    assert s.status()["FMP_API_KEY"] is True


def _qa(text="Simple.", conf="high"):
    return {"answer": text, "confidence": conf}


def test_llm_schema_clamps_adjustment_and_validates():
    raw = {k: _qa() for k in ("business_simplicity", "moat_durability", "management_quality", "biggest_threats", "bear_case")}
    q = QualitativeAssessment.model_validate({**raw, "score_adjustment": 37, "adjustment_rationale": "x"})
    assert q.score_adjustment == 10
    with pytest.raises(ValidationError):
        QualitativeAssessment.model_validate({**raw, "adjustment_rationale": "x", "score_adjustment": 0,
                                              "bear_case": {"answer": "x", "confidence": "certain"}})


def test_unverified_numbers_detects_numbers_not_in_packet():
    raw = {k: _qa() for k in ("business_simplicity", "moat_durability", "management_quality", "biggest_threats")}
    q = QualitativeAssessment.model_validate({**raw, "bear_case": _qa("Margins could fall to 12% and sales 4,500"),
                                              "score_adjustment": 0, "adjustment_rationale": "x"})
    assert unverified_numbers(q, "Operating margin 25.0%") == ["12%", "4,500"]


def test_packet_contains_rules_metrics_and_questions(settings):
    a = analyze_bundle(bundle("GOOD"), settings)
    score_universe([a], settings)
    pk = build_packet(a, hub=None)
    assert RULES in pk
    assert "insufficient data" in pk
    assert "durable competitive advantage" in pk
    assert "| FY |" in pk
