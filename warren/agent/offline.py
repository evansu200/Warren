"""Offline 'Ask Warren': no LLM needed. Recognizes the question type and tickers, calls the same tools the
LLM agent uses, and formats the results. Every number comes straight from the tools."""

from __future__ import annotations

import inspect
import re
from typing import Any

from warren.agent.tools import TOOL_NAMES, Toolbox

STOP = {
    "I", "A", "AI", "CEO", "CFO", "US", "USA", "UK", "ETF", "PE", "EPS", "ROE", "ROIC", "FCF", "DCF", "EV", "EBIT",
    "EBITDA", "IV", "MOS", "GDP", "CPI", "SEC", "OK", "IT", "ON", "OR", "AND", "THE", "FOR", "ALL", "ANY", "BUY", "SELL",
    "IS", "AM", "ARE", "BE", "DO", "IF", "SO", "TO", "IN", "OF", "AT", "MY", "ME", "WE", "VS", "FY", "YOY", "IPO", "NOW",
    "TOP", "BEST", "WHY", "HOW", "WHAT", "S&P", "SPX", "API", "LLM", "FAQ", "TTM", "Q1", "Q2", "Q3", "Q4", "HOLD",
}
ALIASES = {"google": "GOOGL", "facebook": "META", "coke": "KO", "coca-cola": "KO", "berkshire": "BRK-B",
           "amazon": "AMZN", "tesla": "TSLA", "netflix": "NFLX", "walmart": "WMT", "costco": "COST", "visa": "V",
           "mastercard": "MA", "disney": "DIS", "nike": "NKE", "starbucks": "SBUX", "pepsi": "PEP", "pepsico": "PEP"}
_NAME_NOISE = {"inc", "inc.", "corporation", "corp", "corp.", "company", "co", "co.", "the", "plc", "holdings", "group"}


def find_tickers(text: str, tools: Toolbox) -> list[str]:
    """Tickers mentioned in the text ($TICKER, TICKER, company name, or nickname), in order of appearance."""
    hits: list[tuple[int, str]] = []
    for m in re.finditer(r"\$([A-Za-z][A-Za-z.\-]{0,6})", text):
        hits.append((m.start(), tools.resolve(m.group(1))))
    for m in re.finditer(r"(?<!\$)\b([A-Z]{1,5}(?:[.\-][A-Z])?)\b", text):
        if m.group(1) not in STOP:
            hits.append((m.start(), tools.resolve(m.group(1))))
    low = text.lower()
    for alias, t in ALIASES.items():
        if m := re.search(rf"\b{re.escape(alias)}\b", low):
            hits.append((m.start(), t))
    for a in tools.all_loaded():
        words = [w for w in re.split(r"[\s,]+", a.name.lower()) if w and w not in _NAME_NOISE]
        if words and len(words[0]) >= 4 and (m := re.search(rf"\b{re.escape(words[0])}\b", low)):
            hits.append((m.start(), a.ticker))
    found: list[str] = []
    for _, t in sorted(hits, key=lambda h: h[0]):
        if t and t not in found:
            found.append(t)
    return found


def _has(low: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", low) for w in words)


def _bullets(items: list[str], n: int = 6) -> str:
    return "\n".join(f"- {i}" for i in items[:n])


def _quote_line(q: dict[str, Any]) -> str:
    if "price" not in q:
        return f"_Live quote: {q.get('live_quote', 'unavailable')}_"
    closed = " (market closed: last trade)" if q.get("status", "").startswith("market closed") else ""
    return (f"**Price {q['price']}** ({q['change_today']} today, range {q['day_range']}) · as of "
            f"{q['last_trade_time']}{closed} · _{q['note']}_")


def _overview(d: dict[str, Any], focus: str, buy_question: bool) -> str:
    if d.get("error"):
        return f"Warren doesn't have data on that: {d['error']}"
    L = []
    if buy_question:
        L.append("Whether to buy is your call: Warren doesn't make buy or sell recommendations. Here's the evidence on both sides.\n")
    sc = d.get("warren_score")
    head = f"### {d['company']} ({d['ticker']})"
    if sc:
        head += f" · {sc['verdict']} · {sc['score']} ({sc['rank']})"
    L += [head, _quote_line(d["live_quote"]), ""]
    if d.get("exclusion_reasons"):
        L += ["**In the Too Hard Pile because:**", _bullets(d["exclusion_reasons"]), ""]
        L.append(f"_Sources: {d['fundamentals_source']}._")
        return "\n".join(L)
    th, val = d.get("thesis") or {}, d.get("valuation_at_live_price")
    if focus in ("overview", "risks"):
        if th:
            L.append(f"**Why it ranks here:** {th['why_it_ranks_here']} " + " ".join(th.get("vs_neighbors", [])))
            L.append("")
    if focus == "overview" and th:
        L += ["**The case for owning it:**", _bullets(th["case_for"], 5), ""]
    if focus in ("overview", "valuation") and isinstance(val, dict):
        ivs, mos = val["intrinsic_value_per_share"], val["margin_of_safety"]
        L.append("**Value vs. today's price:** " + " · ".join(f"{k} {ivs[k]} (MoS {mos[k]})" for k in ivs))
        if th.get("what_price_implies"):
            L.append(f"\n**What today's price implies:** {th['what_price_implies']}")
        if focus == "valuation":
            L += ["", "**Assumptions:**", _bullets([f"{k}: {v}" for k, v in val["assumptions"].items()])]
            if val.get("aggressive_assumption_flags"):
                L += ["", "**Flags:**", _bullets(val["aggressive_assumption_flags"])]
            km = d["key_metrics"]
            L += ["", f"Multiples at the live price: P/E {km['P/E (live)']} (10y median {km['P/E 10y median']}), "
                      f"P/FCF {km['P/FCF (live)']}, EV/EBIT {km['EV/EBIT (live)']}, owner-earnings yield {km['Owner-earnings yield (live)']}."]
        L.append("")
    elif focus in ("overview", "valuation") and isinstance(val, str):
        L += [f"**Valuation:** {val}", ""]
    if focus in ("overview", "risks") and th:
        L += ["**What could make this wrong:**", _bullets(th["what_could_make_this_wrong"], 6), ""]
    if focus == "overview" and th:
        L += [f"**Bottom line:** {th['bottom_line']}", ""]
    if d.get("data_quality_warnings") and focus != "overview":
        L += ["**Data-quality warnings:**", _bullets(d["data_quality_warnings"], 3), ""]
    L.append(f"_Sources: {d['fundamentals_source']}; live quote from Yahoo Finance._")
    return "\n".join(L)


def _leaderboard(d: dict[str, Any], cheap: bool) -> str:
    title = "Trading below Warren's value estimate" if cheap else "Warren's top picks right now"
    rows = d["rows"]
    if cheap:
        rows = [r for r in rows if r["margin_of_safety"].startswith("+") and r["margin_of_safety"] != "+0%"]
        if not rows:
            return "None of the ranked stocks trades below Warren's base-case value right now. Patience is a strategy too."
    L = [f"### {title}", f"_{d['ranked']} ranked stocks; prices as of {d['prices_as_of']}._", ""]
    if cheap:
        L += [f"Only {len(rows)} ranked stock(s) trade below Warren's conservative base-case value right now:", ""]
    for r in rows:
        L.append(f"**#{r['rank']} {r['ticker']}** ({r['company']}) · {r['score']}/100 · {r['verdict']} · price {r['price']} "
                 f"vs base value {r['base_value']} (MoS {r['margin_of_safety']})  \n  _{r['why']}_")
    L += ["", "Ask about any of them by ticker for the full case, risks, and a live price. "
              "Rankings are research starting points, not buy recommendations."]
    return "\n".join(L)


def _compare(d: dict[str, Any]) -> str:
    stocks = [s for s in d["stocks"] if not s.get("error")]
    if len(stocks) < 2:
        return "I need at least two stocks Warren has data on to compare."
    keys = [k for k in stocks[0] if k not in ("ticker", "company")]
    L = ["### " + " vs ".join(s["ticker"] for s in stocks), "",
         "| | " + " | ".join(s["ticker"] for s in stocks) + " |", "|---" * (len(stocks) + 1) + "|"]
    for k in keys:
        L.append(f"| {k.replace('_', ' ')} | " + " | ".join(str(s.get(k, '—')) for s in stocks) + " |")
    best = max(stocks, key=lambda s: float(s["score"]) if s["score"] not in ("—", None) else -1)
    L += ["", f"Highest Warren score: **{best['ticker']}**. Ask about each one for its full case and risks.", "",
          f"_{d['note']}_"]
    return "\n".join(L)


def _history(d: dict[str, Any]) -> str:
    if d.get("error"):
        return f"Warren doesn't have data on that: {d['error']}"
    years = d["years"]
    cols = list(next(iter(years.values())).keys())
    L = [f"### {d['ticker']}: 10-year financial history", f"_{d['source']}_", "",
         "| FY | " + " | ".join(c.replace("_", " ") for c in cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for fy, row in years.items():
        L.append(f"| {fy} | " + " | ".join(row.get(c, "—") for c in cols) + " |")
    return "\n".join(L)


def _news(d: dict[str, Any]) -> str:
    if d.get("error"):
        return d["error"]
    if isinstance(d["headlines"], str):
        return f"No recent headlines for {d['ticker']}: {d['headlines']}"
    L = [f"### Recent headlines: {d['ticker']}", f"_Source: {d['source']}_", ""]
    L += [f"- {h['date'][:10]} · {h['source'] or ''}: {h['headline']}" for h in d["headlines"]]
    L += ["", "Headlines move prices in the short run; Warren's score is based on 10 years of filings, so it won't "
              "react to news until the numbers change."]
    return "\n".join(L)


def _filing(d: dict[str, Any], title: str) -> str:
    if d.get("error"):
        return f"Couldn't read the 10-K: {d['error']}"
    text = d["text"]
    excerpt = text[:1500] + ("…" if len(text) > 1500 else "")
    return f"**From the latest 10-K ({title}, {d['source']}):**\n\n> {excerpt}\n\n[Full filing]({d['url']})"


def _macro(d: dict[str, Any]) -> str:
    L = [f"### The economy, per {d['source']}", ""] + [f"- **{k}:** {v}" for k, v in d["series"].items()]
    L += ["", f"Warren's DCF never discounts below the {d['dcf_discount_floor']}: when Treasuries pay more, future "
              "cash flows are worth less today."]
    return "\n".join(L)


HELP = """I'm **Warren**, and I can answer questions about the stocks I track, using SEC filings and live quotes. Try:

- *"Tell me about ADBE"* or *"Why is Adobe ranked #1?"*
- *"What's Microsoft worth?"* or *"Is NVDA expensive?"*
- *"What could go wrong with Apple?"* · *"Latest news on META"*
- *"Compare MSFT and GOOGL"* · *"What are your top picks?"* · *"What's cheap right now?"*
- *"Show KO's 10-year history"* · *"What does Costco do?"*
- *"What's the 10-year Treasury?"* · *"How do you calculate owner earnings?"*"""

class _Logged:
    """Calls tool methods through Toolbox.call so offline lookups are logged like the LLM's."""

    def __init__(self, tools: Toolbox):
        self._tools = tools

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._tools, name)
        if name not in TOOL_NAMES:
            return attr

        def run(*args: Any, **kwargs: Any) -> dict[str, Any]:
            bound = inspect.signature(attr).bind(*args, **kwargs)
            return self._tools.call(name, dict(bound.arguments))

        return run


def answer(message: str, tools: Toolbox, history: list[dict[str, str]] | None = None) -> str:
    tools = _Logged(tools)  # type: ignore[assignment]
    low = message.lower()
    tickers = find_tickers(message, tools)
    if not tickers and history and _has(low, "it", "its", "they", "them", "their", "this", "that", "the stock", "the company"):
        for m in reversed(history):
            prev = find_tickers(m["content"], tools)
            if prev:
                tickers = prev[:1]
                break
    buy_q = _has(low, "should i buy", "should i sell", "worth buying", "good buy", "buy it", "invest in")

    if len(tickers) >= 2:
        return _compare(tools.compare_stocks(tickers[:4]))
    if not tickers:
        if _has(low, "treasury", "interest rate", "rates", "inflation", "fed\\b", "macro", "economy", "unemployment", "yield"):
            return _macro(tools.get_macro())
        if _has(low, "owner earning"):
            return tools.explain_methodology("owner_earnings")["explanation"]
        if _has(low, "margin of safety"):
            return tools.explain_methodology("margin_of_safety")["explanation"]
        if _has(low, "dcf", "intrinsic", "valu"):
            return tools.explain_methodology("valuation")["explanation"]
        if _has(low, "verdict", "wide moat", "cigar", "fair castle", "on the fence"):
            return tools.explain_methodology("verdicts")["explanation"]
        if _has(low, "filter", "too hard", "exclude", "bank"):
            return tools.explain_methodology("filters")["explanation"]
        if _has(low, "data", "source", "where do", "real-time", "real time", "live", "delay"):
            return tools.explain_methodology("data_sources")["explanation"]
        if _has(low, "score", "rank", "weight", "methodolog", "how do you", "how does"):
            if not _has(low, "top", "best"):
                return tools.explain_methodology("scoring")["explanation"]
        if _has(low, "top", "best", "pick", "leaderboard", "favorite", "recommend", "buy", "cheap", "undervalued",
                "bargain", "margin", "ranking", "wide moat"):
            cheap = _has(low, "cheap", "undervalued", "bargain", "margin")
            verdict = "Wide Moat" if _has(low, "wide moat") else None
            n = next((int(x) for x in re.findall(r"\b(\d{1,2})\b", low) if 1 <= int(x) <= 30), 10)
            return _leaderboard(tools.get_leaderboard(30 if cheap else n, "margin_of_safety" if cheap else "score", verdict), cheap)
        return HELP

    t = tickers[0]
    if _has(low, "news", "headline", "latest on", "what happened"):
        return _news(tools.get_news(t))
    if _has(low, "history", "historical", "10-year", "10 year", "financials", "trend", "over time"):
        return _history(tools.get_financial_history(t))
    if _has(low, "risk", "wrong", "bear", "worr", "downside", "danger", "concern"):
        out = _overview(tools.get_stock_analysis(t), "risks", False)
        rf = tools.get_filing_excerpt(t, "risk_factors")
        if not rf.get("error"):
            out += "\n\n" + _filing({**rf, "text": rf["text"][:900]}, "Item 1A. Risk Factors")
        return out
    if _has(low, "price", "quote", "trading at", "how much is", "stock at") and not _has(low, "worth", "value"):
        q = tools.get_live_quote(t)
        if q.get("error"):
            return q["error"]
        return f"### {q['ticker']}\n{_quote_line(q)}\n\n_Source: {q['source']}, fetched {q['fetched_at']}._"
    if _has(low, "worth", "valu", "intrinsic", "cheap", "expensive", "overvalued", "undervalued", "dcf", "margin of safety", "fair price"):
        return _overview(tools.get_stock_analysis(t), "valuation", buy_q)
    if _has(low, "what does", "do they do", "business model", "describe", "products", "make money"):
        return _filing(tools.get_filing_excerpt(t, "business"), "Item 1. Business")
    return _overview(tools.get_stock_analysis(t), "overview", buy_q)
