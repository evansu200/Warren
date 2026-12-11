"""Build the full metric bundle for one company from its annual table + market data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from warren.metrics import calc


@dataclass
class MarketData:
    price: float | None
    market_cap: float | None = None
    avg_volume: float | None = None
    history: list[list] = field(default_factory=list)  # [date, close, adj_close] monthly


@dataclass
class Metrics:
    series: pd.DataFrame
    summary: dict[str, Any]
    notes: list[str] = field(default_factory=list)


def compute_metrics(annual: pd.DataFrame, market: MarketData, max_years: int = 10) -> Metrics:
    notes: list[str] = []
    if annual is None or annual.empty:
        return Metrics(pd.DataFrame(), {"years_of_data": 0}, ["No annual data"])
    df = annual.copy()
    s = pd.DataFrame(index=df.index)

    tax_rate = calc.effective_tax_rate(df["income_tax"], df["pretax_income"])
    ebit = df["operating_income"]
    # if D&A is missing, EBITDA falls back to EBIT (understates EBITDA -> conservative leverage ratios)
    ebitda = ebit + df["d_and_a"].fillna(0)
    if df["d_and_a"].isna().all():
        notes.append("D&A not reported: EBITDA approximated by EBIT and owner earnings by NI - capex.")

    s["revenue"] = df["revenue"]
    s["net_income"] = df["net_income"]
    s["eps"] = df["eps_diluted"]
    s["gross_margin"] = calc.sdiv(df["gross_profit"], df["revenue"])
    s["operating_margin"] = calc.sdiv(ebit, df["revenue"])
    s["net_margin"] = calc.sdiv(df["net_income"], df["revenue"])
    s["roe"] = calc.roe(df["net_income"], df["total_equity"])
    s["roic"] = calc.roic(ebit, tax_rate, df["total_debt"], df["total_equity"], df["cash"])
    s["operating_cash_flow"] = df["operating_cash_flow"]
    s["capex"] = df["capex"]
    s["d_and_a"] = df["d_and_a"]
    s["fcf"] = calc.free_cash_flow(df["operating_cash_flow"], df["capex"])
    s["owner_earnings"] = calc.owner_earnings(df["net_income"], df["d_and_a"], df["capex"])
    s["fcf_conversion"] = calc.sdiv(s["fcf"], df["net_income"].where(df["net_income"] > 0))
    s["shares"] = df["shares_diluted"]
    s["total_debt"] = df["total_debt"]
    s["cash"] = df["cash"].fillna(0) + df["short_term_investments"].fillna(0)
    s.loc[df["cash"].isna(), "cash"] = np.nan
    s["net_debt"] = df["total_debt"] - s["cash"]
    s["equity"] = df["total_equity"]
    s["debt_to_equity"] = calc.sdiv(df["total_debt"], df["total_equity"].where(df["total_equity"] > 0))
    s["ebit"] = ebit
    s["ebitda"] = ebitda
    s["net_debt_to_ebitda"] = calc.sdiv(s["net_debt"], ebitda.where(ebitda > 0))
    s["interest_coverage"] = calc.interest_coverage(ebit, df["interest_expense"])
    s["dividends_paid"] = df["dividends_paid"]
    s["dividends_per_share"] = df["dividends_per_share"]
    s["buybacks"] = df["buybacks"]
    s["payout_ratio_fcf"] = calc.sdiv(df["dividends_paid"], s["fcf"].where(s["fcf"] > 0))
    s["payout_ratio_ni"] = calc.sdiv(df["dividends_paid"], df["net_income"].where(df["net_income"] > 0))

    # historical valuation at each fiscal year end (split-adjusted close x split-adjusted shares)
    if market.history and "period_end" in df:
        px = [calc.price_at(market.history, pe) for pe in df["period_end"]]
        s["price_at_fy_end"] = pd.Series(px, index=df.index, dtype="float64")
        mcap_hist = s["price_at_fy_end"] * df["shares_diluted"]
        s["market_cap_hist"] = mcap_hist
        s["pe_hist"] = calc.sdiv(mcap_hist, df["net_income"].where(df["net_income"] > 0))
        s["p_fcf_hist"] = calc.sdiv(mcap_hist, s["fcf"].where(s["fcf"] > 0))
        ev_hist = mcap_hist + df["total_debt"].fillna(0) - s["cash"].fillna(0)
        s["ev_ebit_hist"] = calc.sdiv(ev_hist, ebit.where(ebit > 0))
    else:
        for c in ("price_at_fy_end", "market_cap_hist", "pe_hist", "p_fcf_hist", "ev_ebit_hist"):
            s[c] = np.nan

    s = s.tail(max_years)
    years = int(s["revenue"].notna().sum() or s["net_income"].notna().sum())

    # ---------- summary ----------
    m: dict[str, Any] = {"years_of_data": years, "latest_fiscal_year": int(s.index[-1])}
    m["revenue_latest"] = calc.latest(s["revenue"])
    m["net_income_latest"] = calc.latest(s["net_income"])
    m["roe_median"] = calc.median(s["roe"])
    m["roe_latest"] = calc.latest(s["roe"])
    m["roe_pct_years_above_15"] = calc.frac_above(s["roe"], 0.15)
    m["roic_median"] = calc.median(s["roic"])
    m["roic_latest"] = calc.latest(s["roic"])
    m["roic_pct_years_above_12"] = calc.frac_above(s["roic"], 0.12)
    for c in ("gross_margin", "operating_margin", "net_margin"):
        m[f"{c}_median"] = calc.median(s[c])
        m[f"{c}_latest"] = calc.latest(s[c])
        m[f"{c}_std"] = calc.std(s[c])
    m["revenue_cagr"] = calc.cagr(s["revenue"])
    m["eps_cagr"] = calc.cagr(s["eps"])
    m["owner_earnings_cagr"] = calc.cagr(s["owner_earnings"])
    m["revenue_growth_consistency"] = calc.growth_consistency(s["revenue"])
    m["eps_growth_consistency"] = calc.growth_consistency(s["eps"])
    rg = calc.yoy(s["revenue"])
    m["revenue_growth_std"] = float(rg.std()) if len(rg) >= 3 else None

    fcf = s["fcf"].dropna()
    m["fcf_latest"] = calc.latest(fcf)
    m["fcf_positive_years_frac"] = float((fcf > 0).mean()) if len(fcf) else None
    m["fcf_negative_recent3"] = int((fcf.tail(3) < 0).sum()) if len(fcf) else None
    oe = s["owner_earnings"].dropna()
    m["owner_earnings_latest"] = calc.latest(oe)
    m["owner_earnings_avg3"] = float(oe.tail(3).mean()) if len(oe) >= 3 else (float(oe.mean()) if len(oe) else None)
    m["fcf_conversion_median"] = calc.median(s["fcf_conversion"])

    eq_latest = calc.latest(s["equity"])
    m["negative_equity"] = eq_latest is not None and eq_latest <= 0
    m["debt_to_equity"] = calc.latest(s["debt_to_equity"])
    m["net_debt_latest"] = calc.latest(s["net_debt"])
    m["net_debt_to_ebitda"] = calc.latest(s["net_debt_to_ebitda"])
    ic = calc.latest(s["interest_coverage"])
    if ic is None and calc.latest(df["interest_expense"]) in (None, 0) and (calc.latest(ebit) or 0) > 0:
        notes.append("No interest expense reported: interest coverage treated as very high (little or no debt).")
        ic = 100.0
    m["interest_coverage"] = ic
    m["share_cagr"] = _share_cagr(s["shares"])
    dps = s["dividends_paid"].dropna()
    m["dividend_years"] = int((dps > 0).sum())
    m["pays_dividend"] = bool(len(dps) and dps.iloc[-1] > 0)
    # 3-year sums smooth one-off cash flow swings
    last3 = s.tail(3)
    div3 = last3["dividends_paid"].sum(min_count=1)
    fcf3 = last3["fcf"].sum(min_count=1)
    ni3 = last3["net_income"].sum(min_count=1)
    m["payout_ratio_fcf"] = calc.safe_div(div3, fcf3) if m["pays_dividend"] and (fcf3 or 0) > 0 else None
    if m["pays_dividend"] and calc.is_num(fcf3) and fcf3 <= 0:
        m["payout_ratio_fcf"] = 9.99  # paying dividends with no free cash flow: maximally unsustainable
    m["payout_ratio_ni"] = calc.safe_div(div3, ni3) if m["pays_dividend"] and (ni3 or 0) > 0 else None
    m["dividend_cagr"] = calc.cagr(s["dividends_per_share"])
    m["buybacks_total"] = float(s["buybacks"].dropna().sum()) if s["buybacks"].notna().any() else None

    # ---------- market / valuation ----------
    price = market.price
    shares_latest = calc.latest(s["shares"])
    mcap = market.market_cap or (price * shares_latest if price and shares_latest else None)
    if not market.market_cap and mcap:
        notes.append("Market cap estimated as price x latest diluted share count (live market cap unavailable).")
    m["price"] = price
    m["market_cap"] = mcap
    m["shares_current"] = (mcap / price) if mcap and price else shares_latest
    debt = calc.latest(s["total_debt"]) or 0.0
    cash = calc.latest(s["cash"]) or 0.0
    ev = mcap + debt - cash if mcap else None
    m["enterprise_value"] = ev
    m["pe"] = calc.safe_div(mcap, m["net_income_latest"]) if (m["net_income_latest"] or 0) > 0 else None
    m["p_fcf"] = calc.safe_div(mcap, m["fcf_latest"]) if (m["fcf_latest"] or 0) > 0 else None
    ebit_latest = calc.latest(s["ebit"])
    m["ev_ebit"] = calc.safe_div(ev, ebit_latest) if (ebit_latest or 0) > 0 else None
    m["owner_earnings_yield"] = calc.safe_div(m["owner_earnings_avg3"], mcap)
    m["fcf_yield"] = calc.safe_div(m["fcf_latest"], mcap)
    m["pe_hist_median"] = calc.median(s["pe_hist"])
    m["p_fcf_hist_median"] = calc.median(s["p_fcf_hist"])
    m["ev_ebit_hist_median"] = calc.median(s["ev_ebit_hist"])
    m["pe_vs_history"] = calc.safe_div(m["pe"], m["pe_hist_median"])
    m["p_fcf_vs_history"] = calc.safe_div(m["p_fcf"], m["p_fcf_hist_median"])
    m["ev_ebit_vs_history"] = calc.safe_div(m["ev_ebit"], m["ev_ebit_hist_median"])
    m["avg_dollar_volume"] = market.avg_volume * price if market.avg_volume and price else None

    # Buffett's "$1 test": market value created per $1 of retained earnings
    m["retained_earnings_test"] = _retained_test(s)
    return Metrics(s, m, notes)


def _share_cagr(shares: pd.Series) -> float | None:
    sh = shares.dropna()
    if len(sh) < 3:
        return None
    years = int(sh.index[-1]) - int(sh.index[0])
    if years <= 0 or sh.iloc[0] <= 0:
        return None
    return float((sh.iloc[-1] / sh.iloc[0]) ** (1 / years) - 1)


def _retained_test(s: pd.DataFrame) -> float | None:
    mc = s["market_cap_hist"].dropna()
    if len(mc) < 5:
        return None
    first, last = mc.index[0], mc.index[-1]
    window = s.loc[(s.index > first) & (s.index <= last)]
    retained = (window["net_income"] - window["dividends_paid"].fillna(0)).sum()
    if not np.isfinite(retained) or retained <= 0:
        return None
    return float((mc.iloc[-1] - mc.iloc[0]) / retained)
