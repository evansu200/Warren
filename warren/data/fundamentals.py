"""Turn trimmed EDGAR companyfacts into a clean annual table (one row per fiscal year).

Key details handled here:
* Companies switch XBRL concepts over time (e.g. SalesRevenueNet -> RevenueFromContract...). We merge
  candidates per year in priority order (revenue uses the max across candidates).
* The latest *filed* value wins (captures restatements); material restatements become warnings.
* `as_of` keeps only facts filed on/before that date -> no look-ahead bias in backtests.
* Share counts / per-share values are split-adjusted using split dates vs. each fact's filing date.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from warren.data.edgar import CONCEPTS, INSTANT_FIELDS, PER_SHARE_FIELDS

SHARE_FIELDS = {"shares_diluted"}


@dataclass
class AnnualData:
    table: pd.DataFrame  # index: fiscal_year (int); columns: fields + period_end
    warnings: list[str] = field(default_factory=list)
    sources: dict[str, dict[int, str]] = field(default_factory=dict)  # field -> {year: concept}


def fiscal_year_label(end: date) -> int:
    # 52/53-week years ending in early January (and Jan year-ends like retailers) belong to the prior year.
    return end.year - 1 if end.month == 1 else end.year


def _parse(d: str | None) -> date | None:
    if not d:
        return None
    try:
        return date.fromisoformat(d[:10])
    except ValueError:
        return None


def _split_factor(filed: date | None, splits: list[tuple[date, float]]) -> float:
    """Multiply share counts by this to express them on today's share basis."""
    if filed is None:
        return 1.0
    f = 1.0
    for d, ratio in splits:
        if d > filed and ratio > 0:
            f *= ratio
    return f


def _pick_unit(units: dict[str, list[dict[str, Any]]], fieldname: str) -> list[dict[str, Any]]:
    if fieldname in PER_SHARE_FIELDS:
        prefs = ["USD/shares", "USD/share"]
    elif fieldname in SHARE_FIELDS:
        prefs = ["shares"]
    else:
        prefs = ["USD"]
    for p in prefs:
        if p in units:
            return units[p]
    return []


def _concept_series(
    facts: list[dict[str, Any]],
    instant: bool,
    as_of: date | None,
    splits: list[tuple[date, float]],
    kind: str,
    restated: list[int],
) -> dict[int, tuple[float, date]]:
    """Return {fiscal_year: (value, period_end)} using the latest-filed fact per period."""
    by_end: dict[date, list[tuple[date, float]]] = {}
    for f in facts:
        end = _parse(f.get("end"))
        filed = _parse(f.get("filed"))
        if end is None or f.get("val") is None:
            continue
        if as_of and filed and filed > as_of:
            continue
        if instant:
            if f.get("start"):
                continue
        else:
            start = _parse(f.get("start"))
            if start is None:
                continue
            days = (end - start).days
            if not 340 <= days <= 380:
                continue
        val = float(f["val"])
        if kind == "shares":
            val *= _split_factor(filed, splits)
        elif kind == "per_share":
            val /= _split_factor(filed, splits)
        by_end.setdefault(end, []).append((filed or date.min, val))

    out: dict[int, tuple[float, date]] = {}
    for end, vals in sorted(by_end.items()):
        vals.sort(key=lambda x: x[0])
        latest = vals[-1][1]
        first = vals[0][1]
        fy = fiscal_year_label(end)
        if first and abs(latest - first) / max(abs(first), 1e-9) > 0.05 and kind == "flow":
            restated.append(fy)
        # if two period-ends map to the same label (fiscal-year change), keep the later end
        if fy not in out or end > out[fy][1]:
            out[fy] = (latest, end)
    return out


RESTATEMENT_FIELDS = ("revenue", "net_income", "operating_income", "operating_cash_flow", "capex")


def build_annual(
    trimmed_facts: dict[str, Any],
    splits: list[tuple[str, float]] | None = None,
    as_of: date | None = None,
    max_years: int = 11,
) -> AnnualData:
    concepts = trimmed_facts.get("concepts", {}) if trimmed_facts else {}
    split_list = sorted((d, r) for d, r in ((_parse(s[0]), float(s[1])) for s in (splits or [])) if d)
    warnings: list[str] = []
    data: dict[str, dict[int, float]] = {}
    ends: dict[int, date] = {}
    sources: dict[str, dict[int, str]] = {}
    restatements: dict[str, list[int]] = {}

    for fieldname, candidates in CONCEPTS.items():
        instant = fieldname in INSTANT_FIELDS
        kind = "shares" if fieldname in SHARE_FIELDS else "per_share" if fieldname in PER_SHARE_FIELDS else (
            "instant" if instant else "flow")
        merged: dict[int, float] = {}
        src: dict[int, str] = {}
        restated_by_concept: dict[str, list[int]] = {}
        for concept in candidates:
            units = concepts.get(concept)
            if not units:
                continue
            restated_by_concept[concept] = []
            series = _concept_series(_pick_unit(units, fieldname), instant, as_of, split_list, kind,
                                     restated_by_concept[concept])
            for fy, (val, end) in series.items():
                if fieldname == "revenue":
                    if fy not in merged or val > merged[fy]:
                        merged[fy], src[fy] = val, concept
                elif fy not in merged:
                    merged[fy], src[fy] = val, concept
                if not instant and fieldname in ("revenue", "net_income", "operating_income"):
                    ends.setdefault(fy, end)
        data[fieldname] = merged
        sources[fieldname] = src
        if fieldname in RESTATEMENT_FIELDS:
            yrs = sorted({fy for c, ys in restated_by_concept.items() for fy in ys if src.get(fy) == c})
            if yrs:
                restatements[fieldname] = yrs
    years = sorted(set(data.get("revenue", {})) | set(data.get("net_income", {})))
    if not years:
        return AnnualData(pd.DataFrame(), ["No annual revenue or net income facts found in EDGAR."], sources)
    # keep a contiguous recent window
    years = [y for y in years if y >= years[-1] - (max_years - 1)]
    restatements = {k: [y for y in v if y in years] for k, v in restatements.items()}
    restatements = {k: v for k, v in restatements.items() if v}
    if restatements:
        warnings.append("Restated >5% in later filings (latest figures used): " + "; ".join(
            f"{k} FY{', FY'.join(map(str, v[-3:]))}" for k, v in restatements.items()) + ".")
    df = pd.DataFrame({f: [data[f].get(y, np.nan) for y in years] for f in CONCEPTS}, index=pd.Index(years, name="fiscal_year"))
    df["period_end"] = [ends.get(y) for y in years]

    # ----- derived, clearly-labelled combinations -----
    debt = df["debt_total_lt"].copy()
    alt = df["debt_noncurrent"].fillna(0) + df["debt_current"].fillna(0)
    alt[df["debt_noncurrent"].isna() & df["debt_current"].isna()] = np.nan
    debt = debt.fillna(alt)
    df["total_debt"] = debt.fillna(0) + df["short_term_borrowings"].fillna(0)
    df.loc[debt.isna() & df["short_term_borrowings"].isna(), "total_debt"] = np.nan
    if df["total_debt"].isna().all() and df["total_assets"].notna().any():
        warnings.append("No debt concepts reported; debt treated as missing (not zero).")

    gp_missing = df["gross_profit"].isna()
    df.loc[gp_missing, "gross_profit"] = df["revenue"] - df["cost_of_revenue"]
    # capitalized software is real reinvestment: count it as capex (conservative)
    df["capex"] = df["capex"].abs().add(df["capex_software"].abs(), fill_value=0)
    df["dividends_paid"] = df["dividends_paid"].abs()
    df["buybacks"] = df["buybacks"].abs()
    df["interest_expense"] = df["interest_expense"].abs()

    eps_calc = df["net_income"] / df["shares_diluted"]
    df["eps_diluted"] = df["eps_diluted"].fillna(eps_calc)

    # Heuristic split check when no split data reconciles the jump
    sh = df["shares_diluted"].dropna()
    if len(sh) > 1:
        ratios = (sh / sh.shift(1)).dropna()
        jumps = ratios[(ratios > 1.8) | (ratios < 0.55)]
        if not jumps.empty:
            warnings.append(
                f"Share count jumps >1.8x around FY {', '.join(map(str, jumps.index))}: possible unadjusted split or "
                "major acquisition; per-share trends may be distorted."
            )
    return AnnualData(df, warnings, sources)
