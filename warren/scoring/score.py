"""Transparent 0-100 scoring. Each sub-metric maps linearly between a 'bad' value (0 pts) and a 'good'
value (100 pts). Component score = weighted average of its sub-metrics. Total = weighted average of
components. Every number is kept so the UI and reports can show exactly why a stock scored what it did.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from warren.fmt import fmt
from warren.metrics.calc import is_num

COMPONENTS = {
    "business_quality": "Business Quality",
    "financial_strength": "Financial Strength",
    "capital_allocation": "Capital Allocation",
    "valuation": "Valuation",
}


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    component: str
    bad: float
    good: float
    weight: float
    kind: str  # display format
    why: str


RULES: list[Rule] = [
    # Business quality: returns, pricing power, consistency
    Rule("roe_median", "ROE (median)", "business_quality", 0.08, 0.20, 1.5, "pct", "High, durable returns on equity suggest a moat."),
    Rule("roe_pct_years_above_15", "Years with ROE > 15%", "business_quality", 0.3, 0.9, 1.0, "pct", "Consistency matters more than one good year."),
    Rule("roic_median", "ROIC (median)", "business_quality", 0.06, 0.18, 2.0, "pct", "Returns on all capital, harder to flatter with leverage."),
    Rule("roic_pct_years_above_12", "Years with ROIC > 12%", "business_quality", 0.3, 0.9, 1.0, "pct", "A moat shows up as persistently high ROIC."),
    Rule("gross_margin_median", "Gross margin (median)", "business_quality", 0.20, 0.50, 1.0, "pct", "Pricing power proxy."),
    Rule("operating_margin_median", "Operating margin (median)", "business_quality", 0.05, 0.25, 1.0, "pct", "Profitability of the core business."),
    Rule("operating_margin_std", "Operating margin volatility", "business_quality", 0.08, 0.015, 1.0, "pct", "Stable margins suggest a predictable business."),
    Rule("revenue_cagr", "Revenue CAGR", "business_quality", 0.0, 0.10, 1.0, "pct", "A growing business compounds intrinsic value."),
    Rule("revenue_growth_consistency", "Years of revenue growth", "business_quality", 0.5, 0.9, 1.0, "pct", "Steady growers are easier to value."),
    Rule("eps_cagr", "EPS CAGR", "business_quality", 0.0, 0.12, 1.0, "pct", "Per-share earnings growth is what owners keep."),
    Rule("eps_growth_consistency", "Years of EPS growth", "business_quality", 0.4, 0.85, 0.5, "pct", "Earnings predictability."),
    # Financial strength: survive anything
    Rule("debt_to_equity", "Debt / equity", "financial_strength", 2.0, 0.3, 1.0, "x", "Low leverage means no forced sellers, no bankers in charge."),
    Rule("net_debt_to_ebitda", "Net debt / EBITDA", "financial_strength", 3.5, 0.5, 1.5, "x", "Years of cash earnings to repay net debt."),
    Rule("interest_coverage", "Interest coverage", "financial_strength", 3.0, 15.0, 1.0, "x", "EBIT divided by interest expense."),
    Rule("fcf_positive_years_frac", "Years with positive FCF", "financial_strength", 0.6, 1.0, 1.0, "pct", "Real businesses produce cash."),
    Rule("fcf_conversion_median", "FCF conversion (FCF/NI)", "financial_strength", 0.6, 1.0, 1.0, "pct", "Earnings backed by cash, not accruals."),
    # Capital allocation: what management does with the money
    Rule("share_cagr", "Share count change / yr", "capital_allocation", 0.02, -0.02, 1.5, "pct", "Buybacks shrink the share count; dilution grows it."),
    Rule("retained_earnings_test", "$1 retained -> market value", "capital_allocation", 0.5, 2.0, 1.0, "x", "Buffett's test: each retained dollar should create >= $1 of value."),
    Rule("payout_ratio_fcf", "Dividend / FCF (3y)", "capital_allocation", 1.0, 0.5, 1.0, "pct", "Sustainable dividends are covered by free cash flow."),
    Rule("dividend_cagr", "Dividend per share CAGR", "capital_allocation", 0.0, 0.08, 0.5, "pct", "Growing dividends reflect growing owner earnings."),
    # Valuation: price vs value
    Rule("mos_base", "Margin of safety (base DCF)", "valuation", -0.30, 0.30, 2.0, "pct", "Discount of price to base-case intrinsic value."),
    Rule("mos_bear", "Margin of safety (bear DCF)", "valuation", -0.50, 0.10, 1.0, "pct", "Still OK if things go worse than expected?"),
    Rule("owner_earnings_yield", "Owner earnings yield", "valuation", 0.02, 0.08, 1.0, "pct", "Owner earnings / market cap, like a bond coupon."),
    Rule("pe_vs_history", "P/E vs own 10y median", "valuation", 1.3, 0.75, 1.0, "x", "Cheaper than the company usually trades?"),
    Rule("ev_ebit_vs_sector", "EV/EBIT vs sector median", "valuation", 1.3, 0.75, 0.75, "x", "Cheaper than its peers in this universe?"),
    Rule("ev_ebit", "EV/EBIT", "valuation", 25.0, 10.0, 0.75, "x", "Absolute price of the operating business."),
]


@dataclass
class SubScore:
    key: str
    label: str
    component: str
    value: float | None
    display: str
    points: float
    weight: float
    status: str  # ok | missing | n/a
    explanation: str


@dataclass
class ComponentScore:
    key: str
    label: str
    score: float
    subs: list[SubScore]
    coverage: float  # fraction of weight with real data


@dataclass
class ScoreResult:
    quant_score: float
    components: dict[str, ComponentScore]
    qual_adjustment: float = 0.0
    weights_used: dict[str, float] = field(default_factory=dict)

    @property
    def total(self) -> float:
        return max(0.0, min(100.0, self.quant_score + self.qual_adjustment))

    def component_scores(self) -> dict[str, float]:
        return {k: c.score for k, c in self.components.items()}


def linear_points(value: float, bad: float, good: float) -> float:
    if good == bad:
        return 100.0 if value >= good else 0.0
    frac = (value - bad) / (good - bad)
    return float(max(0.0, min(1.0, frac)) * 100.0)


def not_applicable(key: str, m: dict[str, Any]) -> str | None:
    """Return a reason if a metric doesn't apply to this company (excluded from the average, not penalized)."""
    if key in ("payout_ratio_fcf", "dividend_cagr") and not m.get("pays_dividend"):
        return "No dividend: not applicable (retaining all earnings is fine if reinvested well)."
    if key in ("roe_median", "roe_pct_years_above_15", "debt_to_equity") and m.get("negative_equity"):
        return "Negative equity (often from large buybacks): ROE and D/E are not meaningful; ROIC and net debt/EBITDA used instead."
    return None


def score_metrics(m: dict[str, Any], weights: dict[str, float], missing_points: float = 25.0) -> ScoreResult:
    total_w = sum(weights.values()) or 1.0
    weights = {k: v / total_w for k, v in weights.items()}
    comps: dict[str, ComponentScore] = {}
    for ckey, clabel in COMPONENTS.items():
        subs: list[SubScore] = []
        for r in (r for r in RULES if r.component == ckey):
            v = m.get(r.key)
            na = not_applicable(r.key, m)
            scale = f"scale: {fmt(r.bad, r.kind)} = 0 pts, {fmt(r.good, r.kind)} = 100 pts"
            if na:
                subs.append(SubScore(r.key, r.label, ckey, None, "n/a", 0.0, 0.0, "n/a", na))
            elif not is_num(v):
                subs.append(SubScore(r.key, r.label, ckey, None, "missing", missing_points, r.weight, "missing",
                                     f"Data missing -> {missing_points:.0f} pts (unknown is not a virtue). {r.why}"))
            else:
                pts = linear_points(float(v), r.bad, r.good)
                subs.append(SubScore(r.key, r.label, ckey, float(v), fmt(v, r.kind), pts, r.weight, "ok",
                                     f"{fmt(v, r.kind)} -> {pts:.0f} pts ({scale}). {r.why}"))
        wsum = sum(s.weight for s in subs)
        score = sum(s.points * s.weight for s in subs) / wsum if wsum else missing_points
        have = sum(s.weight for s in subs if s.status == "ok")
        comps[ckey] = ComponentScore(ckey, clabel, score, subs, have / wsum if wsum else 0.0)
    quant = sum(comps[k].score * weights.get(k, 0) for k in comps)
    return ScoreResult(quant, comps, 0.0, weights)
