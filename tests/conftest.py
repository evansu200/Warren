"""Fixed sample data for tests. No network calls anywhere in the test suite."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from warren.config import Settings


def _d(y: int, m: int, d: int) -> str:
    return date(y, m, d).isoformat()


def make_facts(
    years: range = range(2015, 2025),
    rev0: float = 1_000e6,
    growth: float = 0.08,
    op_margin: float = 0.25,
    shares0: float = 100e6,
    share_change: float = -0.02,
    debt: float = 300e6,
    cash: float = 200e6,
    equity0: float = 800e6,
    capex_pct: float = 0.04,
    da_pct: float = 0.05,
    dividend_payout: float = 0.3,
    interest: float = 15e6,
    fy_end_month: int = 12,
) -> dict:
    """Synthetic trimmed companyfacts for a steady, high-quality compounder."""
    c: dict[str, dict[str, list]] = {}

    def add(concept: str, unit: str, start: str | None, end: str, val: float, filed: str) -> None:
        c.setdefault(concept, {}).setdefault(unit, []).append(
            {"start": start, "end": end, "val": val, "filed": filed, "form": "10-K", "fy": None, "fp": "FY"})

    rev = rev0
    shares = shares0
    equity = equity0
    for y in years:
        end = date(y, fy_end_month, 28 if fy_end_month == 2 else 30 if fy_end_month in (4, 6, 9, 11) else 31)
        start = end - timedelta(days=364)
        filed = (end + timedelta(days=60)).isoformat()
        s, e = start.isoformat(), end.isoformat()
        op = rev * op_margin
        pretax = op - interest
        tax = pretax * 0.21
        ni = pretax - tax
        da = rev * da_pct
        capex = rev * capex_pct
        ocf = ni + da
        add("Revenues", "USD", s, e, rev, filed)
        add("CostOfRevenue", "USD", s, e, rev * 0.45, filed)
        add("OperatingIncomeLoss", "USD", s, e, op, filed)
        add("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "USD", s, e, pretax, filed)
        add("IncomeTaxExpenseBenefit", "USD", s, e, tax, filed)
        add("NetIncomeLoss", "USD", s, e, ni, filed)
        add("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", s, e, shares, filed)
        add("EarningsPerShareDiluted", "USD/shares", s, e, ni / shares, filed)
        add("NetCashProvidedByUsedInOperatingActivities", "USD", s, e, ocf, filed)
        add("PaymentsToAcquirePropertyPlantAndEquipment", "USD", s, e, capex, filed)
        add("DepreciationDepletionAndAmortization", "USD", s, e, da, filed)
        add("InterestExpense", "USD", s, e, interest, filed)
        add("PaymentsOfDividends", "USD", s, e, ni * dividend_payout, filed)
        add("PaymentsForRepurchaseOfCommonStock", "USD", s, e, ni * 0.3, filed)
        add("StockholdersEquity", "USD", None, e, equity, filed)
        add("LongTermDebt", "USD", None, e, debt, filed)
        add("CashAndCashEquivalentsAtCarryingValue", "USD", None, e, cash, filed)
        add("Assets", "USD", None, e, equity + debt + 500e6, filed)
        # a quarterly fact that must be ignored (wrong duration)
        add("Revenues", "USD", (end - timedelta(days=90)).isoformat(), e, rev / 4, filed)
        rev *= 1 + growth
        shares *= 1 + share_change
        equity += ni * (1 - dividend_payout - 0.3)
    return {"entity": "Test Compounder Inc", "cik": 1, "concepts": c}


def make_yahoo(price: float = 100.0, market_cap: float | None = None, years: range = range(2014, 2026), splits=None,
               avg_volume: float = 5e6) -> dict:
    hist = []
    p = price * 0.4
    for y in years:
        for m in range(1, 13):
            hist.append([_d(y, m, 1), round(p, 4), round(p, 4)])
            p *= 1.007
    return {
        "ticker": "TEST",
        "info": {"longName": "Test Compounder Inc", "sector": "Industrials", "industry": "Widgets",
                 "marketCap": market_cap, "averageVolume": avg_volume, "currentPrice": price},
        "history": hist,
        "splits": splits or [],
        "price": price,
        "xcheck": {},
        "errors": [],
    }


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def facts() -> dict:
    return make_facts()
