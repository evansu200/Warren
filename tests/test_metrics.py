import math

import numpy as np
import pandas as pd
import pytest

from tests.conftest import make_facts
from warren.data.fundamentals import build_annual
from warren.metrics import calc
from warren.metrics.build import MarketData, compute_metrics


def s(vals, start=2015):
    return pd.Series(vals, index=range(start, start + len(vals)), dtype="float64")


def test_cagr_basic_and_undefined_cases():
    assert calc.cagr(s([100, 110, 121])) == pytest.approx(0.10)
    assert calc.cagr(s([-5, 10, 20])) is None  # sign change -> undefined, not guessed
    assert calc.cagr(s([100])) is None
    assert calc.cagr(s([100, np.nan, 121])) == pytest.approx(0.10)


def test_growth_consistency_and_yoy():
    assert calc.growth_consistency(s([1, 2, 3, 2, 4])) == pytest.approx(0.75)
    assert calc.growth_consistency(s([1, 2])) is None


def test_roe_uses_average_equity():
    ni, eq = s([10, 12]), s([100, 140])
    r = calc.roe(ni, eq)
    assert r.iloc[0] == pytest.approx(0.10)  # first year falls back to ending equity
    assert r.iloc[1] == pytest.approx(12 / 120)


def test_roe_is_nan_for_negative_equity():
    r = calc.roe(s([10, 10]), s([-50, -60]))
    assert r.isna().all()


def test_roic_nopat_over_invested_capital():
    r = calc.roic(s([100]), s([0.2]), s([200]), s([500]), s([100]))
    assert r.iloc[0] == pytest.approx(80 / 600)


def test_owner_earnings_uses_min_of_capex_and_da():
    oe = calc.owner_earnings(s([100, 100]), s([20, 20]), s([30, 10]))
    assert list(oe) == [100.0, 110.0]  # maint capex = min(capex, D&A)
    fallback = calc.owner_earnings(s([100]), s([np.nan]), s([30]))
    assert fallback.iloc[0] == 70  # no D&A -> NI - capex (conservative)


def test_fcf_and_interest_coverage():
    assert calc.free_cash_flow(s([100]), s([30])).iloc[0] == 70
    assert calc.interest_coverage(s([100]), s([0])).isna().all()
    assert calc.interest_coverage(s([100]), s([10])).iloc[0] == 10


def test_safe_div_and_is_num():
    assert calc.safe_div(1, 0) is None
    assert calc.safe_div(None, 2) is None
    assert calc.safe_div(1, 4) == 0.25
    assert not calc.is_num(float("nan"))
    assert calc.is_num(np.float64(1.0))


def test_price_at_picks_last_bar_on_or_before():
    h = [["2020-01-01", 10, 9], ["2020-02-01", 11, 10], ["2020-03-01", 12, 11]]
    assert calc.price_at(h, "2020-02-15") == 11
    assert calc.adj_price_at(h, "2020-03-31") == 11
    assert calc.price_at(h, "2019-12-31") is None


def test_compute_metrics_on_sample_company():
    annual = build_annual(make_facts()).table
    m = compute_metrics(annual, MarketData(price=100.0, market_cap=10e9, avg_volume=1e6)).summary
    assert m["years_of_data"] == 10
    assert m["revenue_cagr"] == pytest.approx(0.08, abs=1e-9)
    assert m["operating_margin_median"] == pytest.approx(0.25)
    assert m["gross_margin_median"] == pytest.approx(0.55)
    assert m["share_cagr"] == pytest.approx(-0.02, abs=1e-9)
    assert m["fcf_positive_years_frac"] == 1.0
    assert m["revenue_growth_consistency"] == 1.0
    assert m["pays_dividend"] is True
    assert m["pe"] == pytest.approx(10e9 / m["net_income_latest"])
    assert m["avg_dollar_volume"] == pytest.approx(100e6)
    assert m["net_debt_latest"] == pytest.approx(100e6)
    assert not math.isnan(m["roic_median"])
