"""Plain-English investment thesis for a ranked stock: why it ranks where it does, the case for owning it,
what the price implies, and what could go wrong. Deterministic: every number comes from computed metrics."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from warren.config import DCFConfig
from warren.fmt import big, money, mult, pct
from warren.metrics.calc import is_num
from warren.valuation.dcf import implied_growth

if TYPE_CHECKING:
    from warren.engine import StockAnalysis


@dataclass
class Point:
    short: str  # a few words, for the leaderboard one-liner
    text: str   # full sentence with why it matters


@dataclass
class Thesis:
    one_liner: str
    headline: str
    vs_neighbors: list[str] = field(default_factory=list)
    case_for: list[str] = field(default_factory=list)
    price_implies: str | None = None
    watch_outs: list[str] = field(default_factory=list)
    bottom_line: str = ""


def _v(m: dict, k: str) -> float | None:
    x = m.get(k)
    return float(x) if is_num(x) else None


def _quality_points(a: StockAnalysis) -> list[Point]:
    m, out = a.m, []
    years = m.get("years_of_data") or 0
    if (roic := _v(m, "roic_median")) is not None and roic >= 0.15:
        roe_yrs = _v(m, "roe_pct_years_above_15")
        tail = f", with ROE above 15% in {pct(roe_yrs, 0)} of years" if roe_yrs is not None and not m.get("negative_equity") else ""
        out.append(Point(f"{pct(roic, 0)} ROIC",
                         f"Earns {pct(roic)} on invested capital (median of {years} years){tail}. Returns this high, held "
                         "this long, are the clearest sign in the numbers of a durable competitive advantage (a moat)."))
    gm, gm_sd = _v(m, "gross_margin_median"), _v(m, "gross_margin_std")
    if gm is not None and gm >= 0.4 and gm_sd is not None and gm_sd < 0.05:
        out.append(Point(f"{pct(gm, 0)} gross margins",
                         f"Gross margin of {pct(gm)} that has barely moved (std {pct(gm_sd)}): customers keep paying up "
                         "year after year, which points to pricing power."))
    rc, ec = _v(m, "revenue_cagr"), _v(m, "eps_cagr")
    if rc is not None and rc >= 0.05:
        cons = _v(m, "revenue_growth_consistency")
        cons_txt = f", rising in {pct(cons, 0)} of years" if cons is not None else ""
        eps_txt = f"; earnings per share grew {pct(ec)}/yr" if ec is not None and ec > 0 else ""
        out.append(Point(f"{pct(rc, 0)}/yr revenue growth",
                         f"Revenue compounded at {pct(rc)}/yr{cons_txt}{eps_txt}. A business that grows while earning high "
                         "returns compounds shareholder value."))
    nd, nde, ic = _v(m, "net_debt_latest"), _v(m, "net_debt_to_ebitda"), _v(m, "interest_coverage")
    if nd is not None and nd < 0:
        out.append(Point("net cash",
                         f"Holds {big(-nd)} more cash than debt. No lender can force its hand in a downturn, and it can "
                         "invest when others are retrenching."))
    elif nde is not None and nde < 1.5:
        cov = f" and interest is covered {mult(ic)}" if ic is not None and ic < 100 else ""
        out.append(Point("modest debt", f"Modest debt: net debt is only {mult(nde)} EBITDA{cov}."))
    fpos, conv = _v(m, "fcf_positive_years_frac"), _v(m, "fcf_conversion_median")
    if fpos == 1.0 and conv is not None and conv >= 0.9:
        out.append(Point("real cash profits",
                         f"Profits show up as cash: free cash flow was positive every year, at about {pct(conv, 0)} of "
                         "net income (median)."))
    sc, ret = _v(m, "share_cagr"), _v(m, "retained_earnings_test")
    if sc is not None and sc <= -0.01:
        out.append(Point("steady buybacks",
                         f"Share count is shrinking {pct(-sc)}/yr, so each remaining share owns a growing slice of the business."))
    if ret is not None and ret >= 1.5:
        out.append(Point(f"${ret:.2f} per retained $1",
                         f"Every dollar of earnings it kept instead of paying out became {money(ret)} of market value "
                         "(Buffett's $1 test): management has reinvested well."))
    return out


def _valuation_points(a: StockAnalysis, treasury: float | None) -> list[Point]:
    m, out = a.m, []
    mos, iv = a.dcf.mos("base"), a.dcf.iv("base")
    if mos is not None and iv and a.price and mos >= 0.1:
        out.append(Point(f"{pct(mos, 0)} below base-case value",
                         f"Trades at {money(a.price)} against a conservative base-case value of {money(iv)}: a "
                         f"{pct(mos, 0)} margin of safety. Even the pessimistic bear case is {money(a.dcf.iv('bear'))}."))
    oey = _v(m, "owner_earnings_yield")
    if oey is not None and treasury and oey > treasury:
        out.append(Point(f"{pct(oey)} owner-earnings yield",
                         f"Owner earnings are {pct(oey)} of the market value, above the {pct(treasury)} 10-year Treasury, "
                         "before counting any growth."))
    pe, peh = _v(m, "pe"), _v(m, "pe_hist_median")
    if pe and peh and pe < peh * 0.8 and not _peak_margins(m):
        out.append(Point(f"P/E {mult(pe)} vs {mult(peh)} history",
                         f"P/E of {mult(pe)} is well below its own 10-year median of {mult(peh)}."))
    return out


def _price_implies(a: StockAnalysis, cfg: DCFConfig) -> str | None:
    base, inp = a.dcf.scenarios.get("base"), a.dcf_inputs
    if not base or not inp or not a.price:
        return None
    g = implied_growth(inp, cfg, base.discount_rate)
    hist = inp.historical_growth
    if g is None:
        return (f"At {money(a.price)}, no growth rate between -10% and 40%/yr makes the base-case DCF match the price, "
                "so the market's view and the owner-earnings record are far apart.")
    s = (f"At {money(a.price)}, the market is pricing in about {pct(g)}/yr owner-earnings growth for "
         f"{cfg.high_growth_years} years (then fading to {pct(base.terminal_growth)}), at a {pct(base.discount_rate)} discount rate.")
    if hist is None:
        return s
    s += f" Its historical growth rate was {pct(hist)}/yr."
    if g <= 0:
        s += " The price assumes the business shrinks: a low bar for a company with this record."
    elif g < hist * 0.5:
        s += " That's a low bar relative to its record, and it is where the margin of safety comes from."
    elif g > hist * 1.1:
        s += " That's faster than it has ever grown: the price assumes the future beats the past."
    elif g < hist * 0.9:
        s += (" That's below its record but still demanding: few companies sustain that pace as they get bigger."
              if g > 0.12 else " That's comfortably below its record.")
    else:
        s += " That's roughly in line with its record, so you're paying a fair price for the past continuing."
    if g > base.growth + 0.01:
        s += f" Warren's base case assumes only {pct(base.growth)}/yr, which is why it values the stock below the price."
    return s


def _peak_margins(m: dict) -> bool:
    lom, mom = _v(m, "operating_margin_latest"), _v(m, "operating_margin_median")
    return lom is not None and bool(mom) and mom > 0 and lom > mom * 1.2


def _watch_outs(a: StockAnalysis) -> list[str]:
    m, out = a.m, []
    pe, peh = _v(m, "pe"), _v(m, "pe_hist_median")
    peak = _peak_margins(m)
    if pe and peh and pe < peh * 0.6 and not peak:
        out.append(f"The market has marked it down hard: P/E {mult(pe)} vs a 10-year median of {mult(peh)}. Great businesses "
                   "rarely get this cheap without a reason (competition, disruption, a slowdown). Find and weigh the bear "
                   "case before calling it a bargain.")
    mos, iv = a.dcf.mos("base"), a.dcf.iv("base")
    if mos is not None and mos < -0.1 and iv:
        out.append(f"At {money(a.price)} the price is {pct(-mos, 0)} above Warren's base-case value of {money(iv)}: you'd be "
                   "paying for growth that hasn't happened yet.")
    bear = a.dcf.scenarios.get("bear")
    if bear and bear.intrinsic_value_per_share is not None and a.price and bear.intrinsic_value_per_share < a.price:
        out.append(f"If growth disappoints (bear case: {pct(bear.growth)}/yr at a {pct(bear.discount_rate)} discount rate), "
                   f"value is {money(bear.intrinsic_value_per_share)}, "
                   f"{pct(1 - bear.intrinsic_value_per_share / a.price, 0)} below today's price.")
    if peak:
        lom, mom = _v(m, "operating_margin_latest"), _v(m, "operating_margin_median")
        out.append(f"Margins are at a peak ({pct(lom)} vs a {pct(mom)} median) and may revert, which would cut earnings"
                   + (f"; the P/E of {mult(pe)} looks low against its {mult(peh)} history partly because earnings are "
                      "at that peak." if pe and peh and pe < peh * 0.8 else "."))
    rg = _v(m, "revenue_growth_std")
    if rg is not None and rg > 0.15:
        out.append("Revenue is lumpy or cyclical; a 10-year average can hide a deep trough.")
    shown = {o.split(":")[0] for o in out}
    for r in a.red_flags:
        if len(out) >= 5:
            break
        if r.split(":")[0] not in shown and not r.startswith("Price "):
            out.append(r + ".")
    weak = [c for c in a.score.components.values() if c.coverage < 0.8] if a.score else []
    if weak:
        out.append("Some data is missing (" + ", ".join(f"{c.label} {c.coverage:.0%} covered" for c in weak)
                   + "); missing metrics are penalized, so treat the score as approximate.")
    if a.warnings:
        out.append(f"{len(a.warnings)} data-quality warning(s); see Flags & risks.")
    out.append("The numbers can't see moat erosion, management changes, regulation, or customer concentration. Read "
               "the 10-K risk factors (they're in the research packet).")
    return out


def _bottom_line(a: StockAnalysis) -> str:
    iv = a.dcf.iv("base")
    weakest = min(a.score.components.values(), key=lambda c: c.score).label if a.score else "the weakest area"
    k = a.verdict.key
    if k == "wide_moat":
        s = ("On the numbers, this is exactly what Warren screens for: a high-quality business at a price below a "
             "conservative estimate of its value. That makes it a strong candidate for your own research, not an "
             "automatic buy. The question only you can answer: will its advantages still be intact in 10 years?")
    elif k == "wonderful_pricey":
        s = (f"A wonderful business, but the price already reflects it. A candidate for the watchlist: it gets more "
             f"interesting closer to the base-case value of {money(iv)}, or if you have good reason to expect faster growth "
             "than its history.")
    elif k == "fair_castle":
        s = (f"A solid business at a fair-ish price: neither an obvious bargain nor an obvious pass. Its weakest area is "
             f"{weakest}, and that's where to focus your homework.")
    elif k == "cigar_butt":
        s = ("Statistically cheap, but business quality is mediocre. Buffett moved away from these because the cheapness "
             "can last forever while the business erodes.")
    else:
        s = f"Mixed: some virtues, some warts. Its weakest area is {weakest}. Needs more homework before it earns a place."
    return s + " Educational research, not a recommendation."


def _neighbor(a: StockAnalysis, other: StockAnalysis, beats: bool) -> str:
    diffs = {k: (c.score - other.score.components[k].score) * a.score.weights_used.get(k, 0)
             for k, c in a.score.components.items() if k in other.score.components}
    key = max(diffs, key=diffs.get) if beats else min(diffs, key=diffs.get)
    mine, theirs = a.score.components[key].score, other.score.components[key].score
    gap = abs(a.score.total - other.score.total)
    if beats:
        return (f"Beats #{other.rank} {other.ticker} by {gap:.1f} points, mainly on {a.score.components[key].label} "
                f"({mine:.0f} vs {theirs:.0f}).")
    return (f"Trails #{other.rank} {other.ticker} by {gap:.1f} points, mainly on {a.score.components[key].label} "
            f"({mine:.0f} vs {theirs:.0f}).")


def build_thesis(a: StockAnalysis, cfg: DCFConfig, n_ranked: int, above: StockAnalysis | None = None,
                 below: StockAnalysis | None = None, treasury: float | None = None) -> Thesis:
    comps = sorted(a.score.components.values(), key=lambda c: c.score, reverse=True)
    strong = [c for c in comps if c.score >= 75]
    weak = [c for c in comps if c.score < 50]
    if len(strong) == len(comps):
        what = "strong on all four counts"
    elif strong:
        what = "strongest in " + " and ".join(f"{c.label} ({c.score:.0f})" for c in strong[:2])
    else:
        what = f"best in {comps[0].label} ({comps[0].score:.0f})"
    if weak:
        what += ", held back by " + " and ".join(f"{c.label} ({c.score:.0f})" for c in weak[:2])
    if n_ranked > 1:
        headline = f"{a.ticker} ranks #{a.rank} of {n_ranked} with {a.total_score:.0f}/100: {what}."
    else:
        headline = f"{a.ticker} scores {a.total_score:.0f}/100 on its own (not ranked against a universe): {what}."

    quality, value = _quality_points(a), _valuation_points(a, treasury)
    shorts = [p.short for p in quality[:3]]
    mos = a.dcf.mos("base")
    if value and mos is not None and mos >= 0.1:
        shorts.append(value[0].short)
    elif mos is not None and mos < -0.1:
        shorts.append(f"but priced {pct(-mos, 0)} above base-case value")
    elif mos is not None:
        shorts.append("priced near base-case value")
    one_liner = (", ".join(shorts[:-1]) + ("; " if len(shorts) > 1 else "") + shorts[-1]) if shorts else a.verdict.blurb
    one_liner = one_liner[0].upper() + one_liner[1:]

    vs = []
    if above is not None:
        vs.append(_neighbor(a, above, beats=False))
    if below is not None:
        vs.append(_neighbor(a, below, beats=True))

    return Thesis(
        one_liner=one_liner,
        headline=headline,
        vs_neighbors=vs,
        case_for=[p.text for p in quality + value] or ["No standout strengths in the numbers."],
        price_implies=_price_implies(a, cfg),
        watch_outs=_watch_outs(a),
        bottom_line=_bottom_line(a),
    )
