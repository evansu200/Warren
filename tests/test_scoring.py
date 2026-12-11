import pytest

from warren.config import Filters
from warren.scoring.filters import hard_filters, is_financial
from warren.scoring.score import RULES, linear_points, score_metrics
from warren.scoring.verdicts import CIGAR_BUTT, EXCLUDED, WIDE_MOAT, WONDERFUL_PRICEY, verdict_for

W = {"business_quality": 35, "financial_strength": 25, "capital_allocation": 15, "valuation": 25}


def perfect_metrics() -> dict:
    """Every rule at its 'good' threshold."""
    m = {r.key: r.good for r in RULES}
    m["pays_dividend"] = True
    m["negative_equity"] = False
    return m


def test_linear_points_both_directions():
    assert linear_points(0.20, 0.08, 0.20) == 100
    assert linear_points(0.14, 0.08, 0.20) == pytest.approx(50)
    assert linear_points(0.0, 0.08, 0.20) == 0
    # lower-is-better metric (debt/equity: bad 2.0, good 0.3)
    assert linear_points(0.3, 2.0, 0.3) == 100
    assert linear_points(1.15, 2.0, 0.3) == pytest.approx(50)
    assert linear_points(5.0, 2.0, 0.3) == 0


def test_perfect_company_scores_100():
    res = score_metrics(perfect_metrics(), W)
    assert res.quant_score == pytest.approx(100)
    assert all(c.coverage == 1.0 for c in res.components.values())


def test_missing_metrics_score_missing_points_not_zero_or_good():
    res = score_metrics({"pays_dividend": True}, W, missing_points=25)
    assert res.quant_score == pytest.approx(25)
    sub = res.components["business_quality"].subs[0]
    assert sub.status == "missing" and "missing" in sub.explanation.lower()


def test_dividend_metrics_not_applicable_for_non_payers():
    m = perfect_metrics()
    m["pays_dividend"] = False
    res = score_metrics(m, W)
    na = [s for s in res.components["capital_allocation"].subs if s.status == "n/a"]
    assert {s.key for s in na} == {"payout_ratio_fcf", "dividend_cagr"}
    assert res.components["capital_allocation"].score == pytest.approx(100)


def test_negative_equity_skips_roe_and_de():
    m = perfect_metrics()
    m["negative_equity"] = True
    res = score_metrics(m, W)
    na = {s.key for c in res.components.values() for s in c.subs if s.status == "n/a"}
    assert {"roe_median", "roe_pct_years_above_15", "debt_to_equity"} <= na


def test_weights_are_normalized_and_respected():
    m = perfect_metrics()
    m["mos_base"], m["mos_bear"], m["owner_earnings_yield"] = -1.0, -1.0, 0.0
    m["pe_vs_history"], m["ev_ebit_vs_sector"], m["ev_ebit"] = 5.0, 5.0, 100.0
    only_val = score_metrics(m, {"business_quality": 0, "financial_strength": 0, "capital_allocation": 0, "valuation": 1})
    assert only_val.quant_score == pytest.approx(0)
    no_val = score_metrics(m, {"business_quality": 2, "financial_strength": 2, "capital_allocation": 2, "valuation": 0})
    assert no_val.quant_score == pytest.approx(100)


def test_qualitative_adjustment_bounded_in_total():
    res = score_metrics(perfect_metrics(), W)
    res.qual_adjustment = 10
    assert res.total == 100  # clipped to 0..100


def test_verdicts():
    assert verdict_for(80, 80, 80, 0.2, excluded=False) is WIDE_MOAT
    assert verdict_for(60, 80, 20, -0.5, excluded=False) is WONDERFUL_PRICEY
    assert verdict_for(50, 30, 80, 0.4, excluded=False) is CIGAR_BUTT
    assert verdict_for(95, 95, 95, 0.5, excluded=True) is EXCLUDED


def _good_m(**kw):
    m = {"years_of_data": 10, "fcf_negative_recent3": 0, "debt_to_equity": 0.5, "net_debt_to_ebitda": 1.0,
         "negative_equity": False, "avg_dollar_volume": 50e6, "market_cap": 50e9}
    m.update(kw)
    return m


def test_hard_filters():
    f = Filters()
    assert hard_filters(_good_m(), 2000, "x", f, True) == []
    assert any("Financial" in r for r in hard_filters(_good_m(), 6022, "State commercial banks", f, True))
    assert any("Negative free cash flow" in r for r in hard_filters(_good_m(fcf_negative_recent3=2), 2000, "", f, True))
    assert any("years" in r for r in hard_filters(_good_m(years_of_data=3), 2000, "", f, True))
    assert any("liquidity" in r for r in hard_filters(_good_m(avg_dollar_volume=1e5), 2000, "", f, True))
    assert any("No current price" in r for r in hard_filters(_good_m(), 2000, "", f, False))
    assert any("net debt/EBITDA" in r for r in hard_filters(_good_m(net_debt_to_ebitda=5), 2000, "", f, True))


def test_debt_to_equity_filter_needs_real_leverage():
    f = Filters()
    # high D/E from buybacks but modest cash-flow leverage -> allowed
    assert hard_filters(_good_m(debt_to_equity=4.0, net_debt_to_ebitda=1.5), 5200, "", f, True) == []
    # high D/E and meaningful leverage -> excluded
    assert any("debt/equity" in r for r in hard_filters(_good_m(debt_to_equity=4.0, net_debt_to_ebitda=3.0), 5200, "", f, True))


def test_is_financial_ranges():
    f = Filters()
    assert is_financial(6331, f)  # insurance
    assert is_financial(6798, f)  # REIT
    assert not is_financial(7372, f)
    assert not is_financial(None, f)
