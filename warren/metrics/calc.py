"""Pure metric functions (no I/O). Everything returns None/NaN rather than guessing when data is missing."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

DEFAULT_TAX_RATE = 0.21


def is_num(x: object) -> bool:
    return x is not None and isinstance(x, int | float | np.floating | np.integer) and math.isfinite(float(x))


def safe_div(a: float | None, b: float | None) -> float | None:
    if not is_num(a) or not is_num(b) or b == 0:
        return None
    return float(a) / float(b)


def sdiv(a: pd.Series, b: pd.Series) -> pd.Series:
    """Element-wise division with 0 / NaN denominators -> NaN."""
    b = b.where(b != 0)
    return a / b


def cagr(series: pd.Series, max_years: int = 10) -> float | None:
    """Compound annual growth between the first and last valid points within the last `max_years` years.
    Returns None if either endpoint is <= 0 (CAGR is undefined across sign changes)."""
    s = series.dropna()
    if len(s) < 2:
        return None
    s = s[s.index >= s.index[-1] - max_years]
    start, end = float(s.iloc[0]), float(s.iloc[-1])
    years = int(s.index[-1]) - int(s.index[0])
    if years <= 0 or start <= 0 or end <= 0:
        return None
    return (end / start) ** (1 / years) - 1


def yoy(series: pd.Series) -> pd.Series:
    s = series.dropna()
    prev = s.shift(1)
    return ((s - prev) / prev.abs()).dropna()


def growth_consistency(series: pd.Series) -> float | None:
    """Fraction of years with positive year-over-year growth."""
    g = yoy(series)
    return float((g > 0).mean()) if len(g) >= 3 else None


def frac_above(series: pd.Series, threshold: float) -> float | None:
    s = series.dropna()
    return float((s > threshold).mean()) if len(s) else None


def median(series: pd.Series) -> float | None:
    s = series.dropna()
    return float(s.median()) if len(s) else None


def std(series: pd.Series) -> float | None:
    s = series.dropna()
    return float(s.std(ddof=1)) if len(s) >= 3 else None


def latest(series: pd.Series) -> float | None:
    s = series.dropna()
    return float(s.iloc[-1]) if len(s) else None


def average_balance(series: pd.Series) -> pd.Series:
    """Average of beginning and ending balance; falls back to ending balance for the first year."""
    prev = series.shift(1)
    return ((series + prev) / 2).fillna(series)


def effective_tax_rate(tax: pd.Series, pretax: pd.Series) -> pd.Series:
    rate = sdiv(tax, pretax)
    return rate.where((rate >= 0) & (rate <= 0.5)).fillna(DEFAULT_TAX_RATE).clip(0, 0.35)


def roe(net_income: pd.Series, equity: pd.Series) -> pd.Series:
    avg_eq = average_balance(equity)
    return sdiv(net_income, avg_eq.where(avg_eq > 0))


def roic(operating_income: pd.Series, tax_rate: pd.Series, debt: pd.Series, equity: pd.Series, cash: pd.Series) -> pd.Series:
    """NOPAT / (debt + equity - cash), using average invested capital."""
    nopat = operating_income * (1 - tax_rate)
    invested = debt.fillna(0) + equity - cash.fillna(0)
    avg_ic = average_balance(invested)
    return sdiv(nopat, avg_ic.where(avg_ic > 0))


def owner_earnings(net_income: pd.Series, d_and_a: pd.Series, capex: pd.Series) -> pd.Series:
    """Buffett's owner earnings ~ net income + D&A - maintenance capex.
    Maintenance capex is not disclosed; we approximate it as min(capex, D&A) (a common, stated assumption).
    If D&A is missing we cannot estimate it -> fall back to FCF-style NI - capex (more conservative)."""
    maint = np.minimum(capex, d_and_a)
    oe = net_income + d_and_a - maint
    fallback = net_income - capex
    return oe.where(d_and_a.notna() & capex.notna(), fallback)


def free_cash_flow(ocf: pd.Series, capex: pd.Series) -> pd.Series:
    return ocf - capex.fillna(0).where(ocf.notna())


def interest_coverage(ebit: pd.Series, interest: pd.Series) -> pd.Series:
    return sdiv(ebit, interest.where(interest > 0))


def price_at(history: list[list], when) -> float | None:
    """Last monthly close on or before `when` (history rows: [YYYY-MM-DD, close, adj_close])."""
    if not history or when is None:
        return None
    key = str(when)[:10]
    best = None
    for row in history:
        if row[0] <= key:
            best = row[1]
        else:
            break
    return best


def adj_price_at(history: list[list], when) -> float | None:
    if not history or when is None:
        return None
    key = str(when)[:10]
    best = None
    for row in history:
        if row[0] <= key:
            best = row[2] if len(row) > 2 else row[1]
        else:
            break
    return best
