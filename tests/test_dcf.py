import pytest

from warren.config import DCFConfig, Scenario
from warren.valuation.dcf import (
    DCFInputs,
    implied_growth,
    run_dcf,
    scenario_growth,
    sensitivity_grid,
    two_stage_value,
)


def test_two_stage_matches_hand_calculation():
    pv, pv_tv, flows = two_stage_value(100.0, 0.10, 0.10, 0.02, high_years=2, fade_years=2)
    # year growth: 10%, 10%, then fade 6%, 2%
    expected = [110.0, 121.0, 121.0 * 1.06, 121.0 * 1.06 * 1.02]
    assert flows == pytest.approx(expected)
    exp_pv = sum(f / 1.1 ** (i + 1) for i, f in enumerate(expected))
    exp_tv = expected[-1] * 1.02 / (0.10 - 0.02) / 1.1**4
    assert pv == pytest.approx(exp_pv)
    assert pv_tv == pytest.approx(exp_tv)


def test_zero_growth_perpetuity_sanity():
    # zero growth everywhere -> value equals a perpetuity of base/r
    pv, tv, _ = two_stage_value(100.0, 0.0, 0.10, 0.0, 5, 5)
    assert pv + tv == pytest.approx(1000.0)


def test_discount_must_exceed_terminal():
    with pytest.raises(ValueError):
        two_stage_value(100, 0.05, 0.03, 0.03, 5, 5)


def test_scenario_growth_haircut_and_caps():
    cfg = DCFConfig()
    sc = Scenario(growth_multiplier=0.5, growth_cap=0.06, growth_floor=0.0)
    assert scenario_growth(sc, cfg, 0.20) == 0.06
    assert scenario_growth(sc, cfg, 0.08) == pytest.approx(0.04)
    assert scenario_growth(sc, cfg, -0.10) == 0.0
    assert scenario_growth(sc, cfg, None) == sc.fixed_growth


def _inputs(**kw):
    base = dict(base_owner_earnings=1_000.0, shares=100.0, net_debt=0.0, historical_growth=0.08, history_years=10,
                price=100.0, treasury_10y=None)
    base.update(kw)
    return DCFInputs(**base)


def test_run_dcf_orders_scenarios_and_computes_mos():
    res = run_dcf(_inputs(), DCFConfig())
    assert res.valid
    bear, base, bull = (res.scenarios[n].intrinsic_value_per_share for n in ("bear", "base", "bull"))
    assert bear < base < bull
    assert res.mos("base") == pytest.approx((base - 100.0) / base)


def test_negative_owner_earnings_is_too_hard():
    res = run_dcf(_inputs(base_owner_earnings=-5.0), DCFConfig())
    assert not res.valid and "fiction" in res.notes[0]


def test_net_debt_reduces_value():
    a = run_dcf(_inputs(), DCFConfig()).iv("base")
    b = run_dcf(_inputs(net_debt=5_000.0), DCFConfig()).iv("base")
    assert b == pytest.approx(a - 50.0)


def test_treasury_floor_raises_discount_rate():
    res = run_dcf(_inputs(treasury_10y=0.08), DCFConfig())
    assert res.scenarios["bull"].discount_rate == pytest.approx(0.12)
    assert any("raised" in n for n in res.notes)


def test_aggressive_flags():
    cfg = DCFConfig()
    res = run_dcf(_inputs(historical_growth=0.30, history_years=4), cfg)
    flags = " ".join(res.aggressive_flags)
    assert "bull: assumes 15.0%" in flags
    assert "only 4 years" in flags


def test_cheap_only_in_base_case_flag():
    # price between bear and base value
    res = run_dcf(_inputs(), DCFConfig())
    mid = (res.iv("bear") + res.iv("base")) / 2
    res2 = run_dcf(_inputs(price=mid), DCFConfig())
    assert any("bear case shows no margin" in f for f in res2.aggressive_flags)


def test_sensitivity_grid_monotonic():
    grid = sensitivity_grid(_inputs(), DCFConfig(), [0.0, 0.05, 0.10], [0.08, 0.10, 0.12])
    assert grid[0][0] < grid[0][2]  # more growth -> more value
    assert grid[0][1] > grid[2][1]  # higher discount -> less value


def test_implied_growth_round_trips_base_value():
    cfg = DCFConfig()
    inp = _inputs()
    res = run_dcf(inp, cfg)
    base = res.scenarios["base"]
    at_value = _inputs(price=base.intrinsic_value_per_share)
    assert implied_growth(at_value, cfg, base.discount_rate) == pytest.approx(base.growth, abs=1e-6)
    assert implied_growth(_inputs(price=1e9), cfg, base.discount_rate) is None  # no plausible growth justifies it
