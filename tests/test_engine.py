"""End-to-end engine tests on fixed sample data (no network)."""

from datetime import date, datetime

from tests.conftest import make_facts, make_yahoo
from warren.data.hub import RawBundle
from warren.engine import RunResult, analyze_bundle, crosscheck, score_universe
from warren.reports.markdown import render_report

SUB_OK = {"cik": 1, "name": "Test", "sic": 3570, "sic_description": "Computer equipment", "ten_ks": []}
SUB_BANK = {"cik": 2, "name": "Bank", "sic": 6022, "sic_description": "State commercial banks", "ten_ks": []}


def bundle(ticker, facts=None, yahoo=None, sub=None):
    return RawBundle(ticker=ticker, facts=facts if facts is not None else make_facts(), submissions=sub or SUB_OK,
                     yahoo=yahoo or make_yahoo(), fetched_at={"edgar": 1.0})


def test_analyze_bundle_end_to_end(settings):
    a = analyze_bundle(bundle("GOOD"), settings, treasury_10y=0.04)
    assert not a.excluded
    assert a.dcf.valid and a.dcf.iv("base") > 0
    assert a.m["years_of_data"] == 10
    assert a.green_flags, "a steady compounder should have green flags"
    assert any("Owner earnings assume" in r for r in a.risks)


def test_score_universe_ranks_and_excludes(settings):
    good = analyze_bundle(bundle("GOOD"), settings)
    weak = analyze_bundle(bundle("WEAK", make_facts(growth=-0.03, op_margin=0.06, share_change=0.03)), settings)
    bank = analyze_bundle(bundle("BANK", sub=SUB_BANK), settings)
    out = score_universe([weak, bank, good], settings)
    assert [a.ticker for a in out][:2] == ["GOOD", "WEAK"]
    assert good.rank == 1 and weak.rank == 2 and bank.rank is None
    assert bank.excluded and "Financial company" in bank.exclusions[0]
    assert good.total_score > weak.total_score


def test_missing_fundamentals_goes_to_too_hard_pile(settings):
    a = analyze_bundle(RawBundle(ticker="NADA", yahoo=make_yahoo()), settings)
    score_universe([a], settings)
    assert a.excluded and a.verdict.label == "Too Hard Pile"
    assert any("No SEC EDGAR fundamentals" in e for e in a.exclusions)


def test_point_in_time_analysis_uses_past_price(settings):
    a = analyze_bundle(bundle("GOOD"), settings, as_of=date(2020, 3, 31))
    assert a.m["latest_fiscal_year"] == 2019
    assert a.price < make_yahoo()["price"]


def test_crosscheck_flags_large_discrepancy(settings):
    t = analyze_bundle(bundle("GOOD"), settings).annual
    fy = int(t.index[-1])
    rev = float(t.loc[fy, "revenue"])
    warn = crosscheck(t, {str(fy): {"revenue": rev * 1.5, "net_income": None}}, 0.10)
    assert warn and "Cross-check" in warn[0]
    assert crosscheck(t, {str(fy): {"revenue": rev * 1.02}}, 0.10) == []


def test_report_contains_required_sections(settings):
    analyses = score_universe([analyze_bundle(bundle("GOOD"), settings)], settings)
    res = RunResult(analyses, ["GOOD"], None, [], {}, datetime(2026, 1, 2), settings)
    md = render_report(res, top_n=5)
    for needle in ("Data timestamps", "Data sources", "Assumptions used", "Data-quality warnings" if analyses[0].warnings else "",
                   "What could make this analysis wrong", "not financial advice", "not affiliated"):
        assert needle in md


def test_thesis_explains_rank_and_stays_honest(settings):
    good = analyze_bundle(bundle("GOOD"), settings, treasury_10y=0.04)
    weak = analyze_bundle(bundle("WEAK", make_facts(growth=-0.03, op_margin=0.06, share_change=0.03)), settings)
    ranked = [a for a in score_universe([good, weak], settings) if not a.excluded]
    top, second = ranked[0], ranked[1]
    t = top.thesis
    assert t.headline.startswith(f"{top.ticker} ranks #1 of 2")
    assert t.vs_neighbors and t.vs_neighbors[0].startswith(f"Beats #2 {second.ticker}")
    assert second.thesis.vs_neighbors[0].startswith(f"Trails #1 {top.ticker}")
    assert t.case_for and t.one_liner
    assert "not a recommendation" in t.bottom_line
    assert any("10-K risk factors" in w for w in t.watch_outs)
