"""Hard filters. A failing stock is excluded from the ranking and the reason is logged and shown."""

from __future__ import annotations

from typing import Any

from warren.config import Filters
from warren.fmt import big, mult


def is_financial(sic: int | None, cfg: Filters) -> bool:
    return sic is not None and any(lo <= sic <= hi for lo, hi in cfg.financial_sic_ranges)


def hard_filters(m: dict[str, Any], sic: int | None, sic_desc: str | None, cfg: Filters, has_price: bool) -> list[str]:
    reasons: list[str] = []
    if cfg.exclude_financials and is_financial(sic, cfg):
        reasons.append(
            f"Financial company (SIC {sic}: {sic_desc or 'n/a'}). Banks/insurers need sector-specific metrics "
            "(book value, combined ratio, loan losses). Warren doesn't fake it: Too Hard Pile."
        )
    if not has_price:
        reasons.append("No current price available from any free source.")
    years = m.get("years_of_data") or 0
    if years < cfg.min_years_of_data:
        reasons.append(f"Only {years} years of annual data (< {cfg.min_years_of_data} required).")
    neg = m.get("fcf_negative_recent3")
    if neg is not None and neg >= cfg.max_negative_fcf_recent:
        reasons.append(f"Negative free cash flow in {neg} of the last 3 years.")
    de = m.get("debt_to_equity")
    nde = m.get("net_debt_to_ebitda")
    # Buybacks can shrink book equity and inflate D/E without real leverage, so D/E only excludes when
    # cash-flow leverage is also meaningful (or unknown).
    if (de is not None and not m.get("negative_equity") and de > cfg.max_debt_to_equity
            and (nde is None or nde > cfg.debt_to_equity_needs_nd_ebitda_above)):
        reasons.append(f"Excessive leverage: debt/equity {mult(de)} > {mult(cfg.max_debt_to_equity)}"
                       + (f" with net debt/EBITDA {mult(nde)}." if nde is not None else "."))
    if nde is not None and nde > cfg.max_net_debt_to_ebitda:
        reasons.append(f"Excessive leverage: net debt/EBITDA {mult(nde)} > {mult(cfg.max_net_debt_to_ebitda)}.")
    if m.get("negative_equity") and nde is None:
        reasons.append("Negative equity and leverage can't be measured (EBITDA missing or negative).")
    adv = m.get("avg_dollar_volume")
    if adv is not None and adv < cfg.min_avg_dollar_volume:
        reasons.append(f"Insufficient liquidity: average daily dollar volume {big(adv)} < {big(cfg.min_avg_dollar_volume)}.")
    mc = m.get("market_cap")
    if mc is not None and mc < cfg.min_market_cap:
        reasons.append(f"Market cap {big(mc)} below minimum {big(cfg.min_market_cap)}.")
    return reasons
