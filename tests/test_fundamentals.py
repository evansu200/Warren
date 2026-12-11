from datetime import date

import pytest

from tests.conftest import make_facts
from warren.data.fundamentals import build_annual, fiscal_year_label


def _flow(concept, unit, start, end, val, filed):
    return {concept: {unit: [{"start": start, "end": end, "val": val, "filed": filed, "form": "10-K"}]}}


def test_quarterly_facts_ignored_and_latest_filed_wins():
    facts = make_facts(years=range(2020, 2023))
    # restate FY2021 revenue in a later filing (+10%)
    rev = facts["concepts"]["Revenues"]["USD"]
    orig = next(f for f in rev if f["end"] == "2021-12-31" and f["start"] == "2021-01-01")
    rev.append({**orig, "val": orig["val"] * 1.10, "filed": "2023-02-28"})
    ad = build_annual(facts)
    assert ad.table.loc[2021, "revenue"] == pytest.approx(orig["val"] * 1.10)
    assert any("Restated" in w and "revenue" in w for w in ad.warnings)
    # quarterly revenue (90-day duration) must not leak in
    assert ad.table.loc[2020, "revenue"] == pytest.approx(1_000e6)


def test_concept_switch_is_merged():
    facts = make_facts(years=range(2016, 2020))
    rev = facts["concepts"].pop("Revenues")["USD"]
    old = [f for f in rev if f["end"] < "2018-01-01"]
    new = [f for f in rev if f["end"] >= "2018-01-01"]
    facts["concepts"]["SalesRevenueNet"] = {"USD": old}
    facts["concepts"]["RevenueFromContractWithCustomerExcludingAssessedTax"] = {"USD": new}
    t = build_annual(facts).table
    assert t["revenue"].notna().all()
    assert list(t.index) == [2016, 2017, 2018, 2019]


def test_as_of_excludes_facts_filed_later():
    facts = make_facts(years=range(2015, 2025))
    t = build_annual(facts, as_of=date(2020, 1, 15)).table
    assert t.index.max() == 2018  # FY2019 10-K was filed ~Feb 2020


def test_split_adjustment_uses_filing_date():
    facts = make_facts(years=range(2018, 2022), shares0=100e6, share_change=0.0)
    # a 4:1 split in mid-2020: facts filed before it are on the old basis
    t = build_annual(facts, splits=[("2020-08-31", 4.0)]).table
    assert t.loc[2018, "shares_diluted"] == pytest.approx(400e6)  # filed 2019 -> adjusted x4
    assert t.loc[2021, "shares_diluted"] == pytest.approx(100e6)  # filed 2022 -> already post-split
    eps_2018_raw = facts["concepts"]["EarningsPerShareDiluted"]["USD/shares"][0]["val"]
    assert t.loc[2018, "eps_diluted"] == pytest.approx(eps_2018_raw / 4)


def test_fiscal_year_label_for_january_year_ends():
    assert fiscal_year_label(date(2024, 1, 28)) == 2023
    assert fiscal_year_label(date(2023, 9, 30)) == 2023
    assert fiscal_year_label(date(2022, 1, 1)) == 2021


def test_missing_debt_is_nan_not_zero():
    facts = make_facts(years=range(2018, 2022))
    facts["concepts"].pop("LongTermDebt")
    t = build_annual(facts).table
    assert t["total_debt"].isna().all()


def test_empty_facts():
    ad = build_annual({"concepts": {}})
    assert ad.table.empty and ad.warnings
