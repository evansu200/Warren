"""Conservative two-stage owner-earnings DCF with bear/base/bull scenarios.

Stage 1: grow owner earnings at g for `high_growth_years`.
Stage 2: fade linearly from g to terminal growth over `fade_years`.
Terminal value: Gordon growth on the final year's earnings. Everything discounted at r.
Equity value = PV - net debt. Per share = equity value / current shares.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from warren.config import DCFConfig, Scenario


@dataclass
class DCFInputs:
    base_owner_earnings: float | None
    shares: float | None
    net_debt: float
    historical_growth: float | None  # e.g. min(revenue CAGR, owner earnings CAGR)
    history_years: int
    price: float | None
    treasury_10y: float | None = None


@dataclass
class ScenarioResult:
    name: str
    growth: float
    discount_rate: float
    terminal_growth: float
    intrinsic_value_per_share: float | None
    pv_stage: float
    pv_terminal: float
    terminal_share: float | None
    margin_of_safety: float | None
    cash_flows: list[float] = field(default_factory=list)


@dataclass
class DCFResult:
    scenarios: dict[str, ScenarioResult]
    aggressive_flags: list[str]
    notes: list[str]
    valid: bool
    base_owner_earnings: float | None = None

    def iv(self, name: str = "base") -> float | None:
        s = self.scenarios.get(name)
        return s.intrinsic_value_per_share if s else None

    def mos(self, name: str = "base") -> float | None:
        s = self.scenarios.get(name)
        return s.margin_of_safety if s else None


def two_stage_value(
    base: float, growth: float, discount_rate: float, terminal_growth: float, high_years: int, fade_years: int
) -> tuple[float, float, list[float]]:
    """Return (pv_of_explicit_flows, pv_of_terminal_value, cash_flows). Pure function, unit-tested."""
    if discount_rate <= terminal_growth:
        raise ValueError("discount rate must exceed terminal growth")
    flows: list[float] = []
    cf = base
    total_years = high_years + fade_years
    for year in range(1, total_years + 1):
        if year <= high_years:
            g = growth
        else:
            step = year - high_years
            g = growth + (terminal_growth - growth) * step / fade_years
        cf *= 1 + g
        flows.append(cf)
    pv = sum(f / (1 + discount_rate) ** (i + 1) for i, f in enumerate(flows))
    tv = flows[-1] * (1 + terminal_growth) / (discount_rate - terminal_growth)
    pv_tv = tv / (1 + discount_rate) ** total_years
    return pv, pv_tv, flows


def scenario_growth(sc: Scenario, cfg: DCFConfig, hist_growth: float | None) -> float:
    if cfg.growth_mode == "fixed" or hist_growth is None:
        g = sc.fixed_growth
    else:
        g = hist_growth * sc.growth_multiplier
    return max(sc.growth_floor, min(sc.growth_cap, g))


def run_dcf(inp: DCFInputs, cfg: DCFConfig) -> DCFResult:
    notes: list[str] = []
    flags: list[str] = []
    if inp.base_owner_earnings is None or inp.shares in (None, 0):
        return DCFResult({}, [], ["Insufficient data for a DCF (owner earnings or share count missing)."], False)
    if inp.base_owner_earnings <= 0:
        return DCFResult({}, [], ["Owner earnings are negative or zero: a DCF would be fiction. Too Hard Pile."], False,
                         inp.base_owner_earnings)
    if inp.historical_growth is None and cfg.growth_mode == "historical":
        notes.append("No reliable historical growth rate; scenarios use the fixed growth assumptions.")

    results: dict[str, ScenarioResult] = {}
    for name, sc in cfg.scenarios.items():
        g = scenario_growth(sc, cfg, inp.historical_growth)
        r = sc.discount_rate
        if inp.treasury_10y is not None and cfg.treasury_spread_floor:
            floor = inp.treasury_10y + cfg.treasury_spread_floor
            if floor > r + 1e-4:
                notes.append(f"{name}: discount rate raised from {r:.1%} to {floor:.1%} (10y Treasury + spread floor).")
                r = floor
        pv, pv_tv, flows = two_stage_value(inp.base_owner_earnings, g, r, sc.terminal_growth, cfg.high_growth_years,
                                           cfg.fade_years)
        equity = pv + pv_tv - inp.net_debt
        iv = equity / inp.shares if equity > 0 else 0.0
        mos = (iv - inp.price) / iv if inp.price and iv > 0 else (-1.0 if inp.price else None)
        tshare = pv_tv / (pv + pv_tv) if (pv + pv_tv) > 0 else None
        results[name] = ScenarioResult(name, g, r, sc.terminal_growth, iv, pv, pv_tv, tshare, mos, flows)

        a = cfg.aggressive
        if g > a.growth_above:
            flags.append(f"{name}: assumes {g:.1%}/yr growth for {cfg.high_growth_years} years (above {a.growth_above:.0%}).")
        if tshare is not None and tshare > a.terminal_value_share_above and name == "base":
            flags.append(f"Base case: {tshare:.0%} of value comes from the terminal value (far-future dependence).")
        if r - sc.terminal_growth < a.min_discount_terminal_spread:
            flags.append(f"{name}: discount rate minus terminal growth is only {r - sc.terminal_growth:.1%} (sensitive).")

    if inp.history_years < cfg.aggressive.min_history_years:
        flags.append(f"Growth estimated from only {inp.history_years} years of history.")
    base, bear = results.get("base"), results.get("bear")
    if base and bear and base.margin_of_safety is not None and bear.margin_of_safety is not None:
        if base.margin_of_safety > 0 > bear.margin_of_safety:
            flags.append("Cheap only in the base/bull case: the bear case shows no margin of safety.")
    if inp.net_debt > 0 and base and base.pv_stage + base.pv_terminal > 0:
        lev = inp.net_debt / (base.pv_stage + base.pv_terminal)
        if lev > 0.4:
            flags.append(f"Net debt is {lev:.0%} of enterprise value: equity value is highly sensitive to assumptions.")
    return DCFResult(results, flags, notes, True, inp.base_owner_earnings)


def implied_growth(inp: DCFInputs, cfg: DCFConfig, discount_rate: float, lo: float = -0.10, hi: float = 0.40) -> float | None:
    """Reverse DCF: the stage-one growth rate at which base-case value equals today's price (None if outside [lo, hi])."""
    if not inp.price or not inp.shares or not inp.base_owner_earnings or inp.base_owner_earnings <= 0:
        return None
    terminal = cfg.scenarios["base"].terminal_growth
    if discount_rate <= terminal:
        return None

    def value(g: float) -> float:
        pv, tv, _ = two_stage_value(inp.base_owner_earnings, g, discount_rate, terminal, cfg.high_growth_years, cfg.fade_years)
        return (pv + tv - inp.net_debt) / inp.shares

    if not value(lo) <= inp.price <= value(hi):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if value(mid) < inp.price else (lo, mid)
    return (lo + hi) / 2


def sensitivity_grid(inp: DCFInputs, cfg: DCFConfig, growths: list[float], discounts: list[float]) -> list[list[float | None]]:
    """Base-case intrinsic value per share for a grid of (growth, discount)."""
    if not inp.base_owner_earnings or inp.base_owner_earnings <= 0 or not inp.shares:
        return []
    base = cfg.scenarios["base"]
    grid = []
    for r in discounts:
        row = []
        for g in growths:
            if r <= base.terminal_growth:
                row.append(None)
                continue
            pv, tv, _ = two_stage_value(inp.base_owner_earnings, g, r, base.terminal_growth, cfg.high_growth_years, cfg.fade_years)
            row.append(max((pv + tv - inp.net_debt) / inp.shares, 0.0))
        grid.append(row)
    return grid
