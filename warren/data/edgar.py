"""SEC EDGAR client (free, keyless). Sends a User-Agent with the user's email and stays < 10 req/s.

We cache a *trimmed* copy of companyfacts (annual 10-K facts for the concepts we use) because
the raw file can be several MB per company.
"""

from __future__ import annotations

import html
import logging
import re
from typing import Any

from warren.data.cache import Cache
from warren.data.http import FetchError, RateLimiter, get_json, get_text

log = logging.getLogger(__name__)

DAY = 86400.0
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"

# Bump when CONCEPTS changes so previously trimmed caches are re-fetched.
TRIM_VERSION = 2
FACTS_SOURCE = f"edgar_facts_v{TRIM_VERSION}"
TENK_SOURCE = "edgar_10k_text_v3"

ANNUAL_FORMS = {"10-K", "10-K/A", "10-KT", "10-K405", "20-F", "20-F/A", "40-F"}

# Output field -> candidate XBRL concepts (us-gaap unless prefixed). Order = priority.
CONCEPTS: dict[str, list[str]] = {
    "revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
    ],
    "cost_of_revenue": [
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        "CostOfServices",
    ],
    "gross_profit": ["GrossProfit"],
    "operating_income": ["OperatingIncomeLoss"],
    "pretax_income": [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic",
    ],
    "income_tax": ["IncomeTaxExpenseBenefit"],
    "net_income": ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    "eps_diluted": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    "shares_diluted": [
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ],
    "operating_cash_flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ],
    "capex": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PaymentsToAcquireOtherPropertyPlantAndEquipment",
        "PaymentsForCapitalImprovements",
    ],
    "capex_software": ["PaymentsToDevelopSoftware", "PaymentsForSoftware"],
    "d_and_a": [
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
        "Depreciation",
    ],
    "interest_expense": [
        "InterestExpense",
        "InterestExpenseNonoperating",
        "InterestExpenseDebt",
        "InterestAndDebtExpense",
        "InterestPaidNet",
    ],
    "dividends_paid": [
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
        "DividendsCommonStockCash",
        "DividendsCommonStock",
    ],
    "dividends_per_share": ["CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid"],
    "buybacks": ["PaymentsForRepurchaseOfCommonStock"],
    # balance sheet (instant)
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "Cash",
    ],
    "short_term_investments": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
    "total_equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "total_assets": ["Assets"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "debt_total_lt": ["LongTermDebt", "LongTermDebtAndCapitalLeaseObligations"],
    "debt_noncurrent": ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligationsNoncurrent"],
    "debt_current": ["LongTermDebtCurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligationsCurrent"],
    "short_term_borrowings": ["ShortTermBorrowings", "CommercialPaper"],
}

INSTANT_FIELDS = {
    "cash",
    "short_term_investments",
    "total_equity",
    "total_assets",
    "current_assets",
    "current_liabilities",
    "debt_total_lt",
    "debt_noncurrent",
    "debt_current",
    "short_term_borrowings",
}

PER_SHARE_FIELDS = {"eps_diluted", "dividends_per_share"}


class EdgarClient:
    def __init__(self, cache: Cache, email: str | None, requests_per_second: float = 8, fundamentals_ttl_days: float = 7,
                 filings_ttl_days: float = 30):
        if not email:
            log.warning("SEC_USER_AGENT_EMAIL is not set in .env; SEC asks for a contact email. Using a placeholder.")
        self.cache = cache
        self.headers = {
            "User-Agent": f"Warren value-research tool ({email or 'not-configured@example.com'})",
            "Accept-Encoding": "gzip, deflate",
        }
        self.limiter = RateLimiter(per_second=min(requests_per_second, 9.5))
        self.ttl = fundamentals_ttl_days * DAY
        self.filings_ttl = filings_ttl_days * DAY

    # ---------- ticker -> CIK ----------
    def ticker_map(self) -> dict[str, dict[str, Any]]:
        cached = self.cache.get("edgar_tickers", "all", self.ttl)
        if cached is None:
            try:
                raw = get_json(TICKERS_URL, headers=self.headers, limiter=self.limiter, label="EDGAR tickers")
                cached = {v["ticker"].upper(): {"cik": int(v["cik_str"]), "name": v["title"]} for v in raw.values()}
                self.cache.put("edgar_tickers", "all", cached)
            except FetchError:
                stale = self.cache.get_any("edgar_tickers", "all")
                if stale is None:
                    raise
                log.warning("Using stale EDGAR ticker map")
                cached = stale[0]
        return cached

    def cik_for(self, ticker: str) -> int | None:
        m = self.ticker_map()
        t = ticker.upper()
        hit = m.get(t) or m.get(t.replace(".", "-")) or m.get(t.replace("-", "."))
        return hit["cik"] if hit else None

    # ---------- companyfacts (trimmed) ----------
    def facts(self, ticker: str, force: bool = False) -> dict[str, Any] | None:
        key = ticker.upper()
        if not force:
            cached = self.cache.get(FACTS_SOURCE, key, self.ttl)
            if cached is not None:
                return cached
        cik = self.cik_for(ticker)
        if cik is None:
            raise FetchError(f"{ticker}: not found in SEC ticker list (foreign/OTC/renamed?)")
        raw = get_json(FACTS_URL.format(cik=cik), headers=self.headers, limiter=self.limiter, label=f"EDGAR facts {ticker}")
        trimmed = trim_companyfacts(raw)
        trimmed["cik"] = cik
        self.cache.put(FACTS_SOURCE, key, trimmed)
        return trimmed

    # ---------- submissions ----------
    def submissions(self, ticker: str, force: bool = False) -> dict[str, Any] | None:
        key = ticker.upper()
        if not force:
            cached = self.cache.get("edgar_submissions", key, self.ttl)
            if cached is not None:
                return cached
        cik = self.cik_for(ticker)
        if cik is None:
            raise FetchError(f"{ticker}: not found in SEC ticker list")
        raw = get_json(SUBMISSIONS_URL.format(cik=cik), headers=self.headers, limiter=self.limiter,
                       label=f"EDGAR submissions {ticker}")
        recent = raw.get("filings", {}).get("recent", {})
        tenks = []
        for i, form in enumerate(recent.get("form", [])):
            if form in ("10-K", "10-K405", "20-F", "40-F"):
                tenks.append({
                    "form": form,
                    "accession": recent["accessionNumber"][i],
                    "filed": recent["filingDate"][i],
                    "report_date": recent.get("reportDate", [""] * (i + 1))[i],
                    "primary_doc": recent["primaryDocument"][i],
                })
        trimmed = {
            "cik": cik,
            "name": raw.get("name"),
            "sic": int(raw["sic"]) if str(raw.get("sic", "")).isdigit() else None,
            "sic_description": raw.get("sicDescription"),
            "fiscal_year_end": raw.get("fiscalYearEnd"),
            "exchanges": raw.get("exchanges"),
            "ten_ks": tenks[:5],
        }
        self.cache.put("edgar_submissions", key, trimmed)
        return trimmed

    # ---------- 10-K text sections (on demand only) ----------
    def tenk_sections(self, ticker: str, max_chars: int = 6000) -> dict[str, Any]:
        key = ticker.upper()
        cached = self.cache.get(TENK_SOURCE, key, self.filings_ttl)
        if cached is not None:
            return cached
        sub = self.submissions(ticker)
        if not sub or not sub.get("ten_ks"):
            return {"error": "No 10-K found in recent filings."}
        f = sub["ten_ks"][0]
        url = ARCHIVE_URL.format(cik=sub["cik"], acc=f["accession"].replace("-", ""), doc=f["primary_doc"])
        text = html_to_text(get_text(url, headers=self.headers, limiter=self.limiter, timeout=60, label=f"10-K {ticker}"))
        sections = extract_10k_sections(text, max_chars=max_chars)
        out = {"source_url": url, "filed": f["filed"], "form": f["form"], **sections}
        self.cache.put(TENK_SOURCE, key, out)
        return out


def trim_companyfacts(raw: dict[str, Any]) -> dict[str, Any]:
    """Keep only annual-report facts for the concepts we use: {concept: {unit: [fact...]}}."""
    wanted = {c for cands in CONCEPTS.values() for c in cands}
    out: dict[str, Any] = {"entity": raw.get("entityName"), "concepts": {}}
    usgaap = raw.get("facts", {}).get("us-gaap", {})
    ifrs = raw.get("facts", {}).get("ifrs-full", {})
    for concept, body in list(usgaap.items()) + list(ifrs.items()):
        if concept not in wanted:
            continue
        units = {}
        for unit, facts in body.get("units", {}).items():
            keep = [
                {k: f.get(k) for k in ("start", "end", "val", "filed", "form", "fy", "fp")}
                for f in facts
                if f.get("form") in ANNUAL_FORMS
            ]
            if keep:
                units[unit] = keep
        if units:
            out["concepts"][concept] = units
    return out


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")


def html_to_text(doc: str) -> str:
    doc = re.sub(r"(?is)<(script|style|ix:header).*?</\1>", " ", doc)
    doc = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>", "\n", doc)
    # inline tags join without a space: small-caps headings are often split across spans ("B<span>USINESS</span>")
    doc = re.sub(r"(?i)</?(span|font|a|b|i|u|em|strong|sup|sub|ix:[\w]+)\b[^>]*>", "", doc)
    doc = _TAG_RE.sub(" ", doc)
    doc = html.unescape(doc).replace("\xa0", " ")
    doc = _WS_RE.sub(" ", doc)
    doc = re.sub(r"\n\s*\n+", "\n\n", doc)
    return doc


# Headings must start a line: mid-sentence cross-references ("see Item 1A. Risk Factors") are skipped.
_SEP = r"[\s.:\-\u2013\u2014]*"
_SECTIONS = {
    "business": rf"^[ \t]*item\s*1{_SEP}business\b",
    "risk_factors": rf"^[ \t]*item\s*1a{_SEP}risk\s+factors",
    "mdna": rf"^[ \t]*item\s*7{_SEP}management",
}
# Any next item heading ends a section; running page headers ("Item 1A" with no punctuation) do not.
_NEXT_ITEM = r"^[ \t]*item\s*\d{1,2}[a-c]?\s*[.:\-\u2013\u2014]"


def extract_10k_sections(text: str, max_chars: int = 6000) -> dict[str, str]:
    """Best-effort section extraction. Picks the *longest* span to skip the table of contents."""
    out: dict[str, str] = {}
    lower = text.lower()
    for name, start_pat in _SECTIONS.items():
        best = ""
        for m in re.finditer(start_pat, lower, flags=re.MULTILINE):
            end = re.search(_NEXT_ITEM, lower[m.end():], flags=re.MULTILINE)
            stop = m.end() + end.start() if end else min(len(text), m.end() + max_chars * 3)
            chunk = text[m.start():stop].strip()
            if len(chunk) > len(best):
                best = chunk
        if len(best) < 400:
            out[name] = "Insufficient data: section could not be extracted automatically."
        else:
            out[name] = best[:max_chars] + (" [...truncated]" if len(best) > max_chars else "")
    return out
