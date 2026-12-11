"""Command-line interface (for automation). The Streamlit UI is the main experience.

  python -m warren run --universe sp500 --top 10
  python -m warren analyze AAPL
  python -m warren fetch --universe default50 --max-fetch 20
  python -m warren packet AAPL
  python -m warren status
  python -m warren backtest --top 10
  python -m warren refresh-sp500
"""

from __future__ import annotations

import argparse
import logging
import sys
import textwrap

from warren import DISCLAIMER
from warren.fmt import big, money, pct

log = logging.getLogger("warren")


def _engine(args):
    from warren.config import load_settings
    from warren.engine import Engine

    settings = load_settings(args.config)
    return Engine(settings)


def _print_table(rows: list[list[str]], headers: list[str], notes: list[str | None] | None = None) -> None:
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows, strict=False)]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=False))
    print(line)
    print("-" * len(line))
    for i, r in enumerate(rows):
        print("  ".join(str(c).ljust(w) for c, w in zip(r, widths, strict=False)))
        if notes and notes[i]:
            print(textwrap.fill(notes[i], width=max(len(line), 80), initial_indent="    why: ", subsequent_indent="         "))


def cmd_run(args) -> int:
    eng = _engine(args)
    max_fetch = 0 if args.no_fetch else args.max_fetch
    print("Reading 10-Ks so you don't have to...")
    res = eng.run(args.universe, fetch=not args.no_fetch, max_fetch=max_fetch)
    top = res.ranked[: args.top]
    print(f"\nWarren's ranking ({len(res.ranked)} ranked, {len(res.excluded)} in the Too Hard Pile, "
          f"{len(res.not_loaded)} not loaded yet)\n")
    rows = [[a.rank, a.ticker, a.name[:28], f"{a.total_score:.1f}", f"{a.verdict.icon} {a.verdict.label}",
             money(a.price), money(a.dcf.iv('base')), pct(a.dcf.mos('base'), 0, signed=True)] for a in top]
    if rows:
        _print_table(rows, ["#", "Ticker", "Company", "Score", "Verdict", "Price", "IV (base)", "MoS"],
                     notes=[a.thesis.one_liner if a.thesis else None for a in top])
        if top and top[0].thesis:
            t = top[0].thesis
            print(f"\nWhy #1? {t.headline} " + " ".join(t.vs_neighbors))
            if t.price_implies:
                print(textwrap.fill(t.price_implies, 100))
            print(f"Full reasoning for every pick: the report below, or `python -m warren analyze {top[0].ticker}`.")
    else:
        print("Nothing ranked yet. The moat is still being dug: run again to fetch more data.")
    if res.queue and res.queue.deferred:
        print(f"\n{len(res.queue.deferred)} tickers deferred to the next run (free-tier pacing). Run again to continue.")
    if res.queue and res.queue.failed:
        print(f"{len(res.queue.failed)} tickers failed to fetch (see logs/warren.log): {', '.join(list(res.queue.failed)[:10])}")
    if args.show_excluded and res.excluded:
        print("\nToo Hard Pile:")
        for a in res.excluded:
            print(f"  {a.ticker}: {a.exclusions[0]}")
    if not args.no_report:
        from warren.reports.markdown import write_report

        path = write_report(res, top_n=args.top, engine=eng)
        print(f"\nReport saved to {path}")
    print(f"\n{DISCLAIMER}")
    return 0


def cmd_analyze(args) -> int:
    eng = _engine(args)
    t = args.ticker.upper()
    if not args.no_fetch:
        status, detail = eng.hub.fetch_ticker(t, force=args.force)
        print(f"Fetch {t}: {status} ({detail})")
    treasury = eng.treasury()
    from warren.engine import score_universe

    a = eng.analyze(t, treasury)
    score_universe([a], eng.settings)
    m = a.m
    print(f"\n{a.name} ({a.ticker}) | {a.sector} | price {money(a.price)} | market cap {big(m.get('market_cap'))}")
    print(f"Verdict: {a.verdict.icon} {a.verdict.label}  |  Score {a.total_score:.1f}/100  |  {m.get('years_of_data')} years of data")
    if a.exclusions:
        print("\nEXCLUDED (Too Hard Pile):")
        for e in a.exclusions:
            print(f"  - {e}")
    print("\nScore breakdown:")
    for c in a.score.components.values():
        print(f"  {c.label:<20} {c.score:5.1f}  (data coverage {c.coverage:.0%})")
        for s in c.subs:
            print(f"      {s.label:<32} {s.display:>10}  {s.points:5.0f} pts  [{s.status}]")
    print("\nDCF (owner earnings):")
    if a.dcf.valid:
        for sc in a.dcf.scenarios.values():
            print(f"  {sc.name:<5} growth {pct(sc.growth)}  discount {pct(sc.discount_rate)}  terminal {pct(sc.terminal_growth)}"
                  f"  -> IV {money(sc.intrinsic_value_per_share)}  MoS {pct(sc.margin_of_safety, 0, signed=True)}")
    for n in a.dcf.notes:
        print(f"  note: {n}")
    t = a.thesis
    if t:
        print(f"\n{t.headline}")
        sections = (("The case for owning it", t.case_for), ("What today's price implies", [t.price_implies] if t.price_implies else []),
                    ("What could make this wrong", t.watch_outs), ("Data-quality warnings", a.warnings),
                    ("Bottom line", [t.bottom_line]))
    else:
        sections = (("Green flags", a.green_flags), ("Red flags", a.red_flags), ("What could make this wrong", a.risks),
                    ("Data-quality warnings", a.warnings))
    for title, items in sections:
        if items:
            print(f"\n{title}:")
            for i in items:
                print(textwrap.fill(i, 100, initial_indent="  - ", subsequent_indent="    "))
    print(f"\n{DISCLAIMER}")
    return 0


def cmd_fetch(args) -> int:
    eng = _engine(args)
    tickers = eng.universe(args.universe)
    res = eng.fetch(tickers, max_fetch=args.max_fetch, force=args.force)
    print(f"Fetched {len(res.fetched)}, fresh {len(res.skipped_fresh)}, failed {len(res.failed)}, deferred {len(res.deferred)}")
    return 0


def cmd_status(args) -> int:
    eng = _engine(args)
    tickers = eng.universe(args.universe)
    st = eng.cache.queue_status(tickers)
    counts: dict[str, int] = {}
    for v in st.values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    print(f"Universe '{args.universe or eng.settings.universe}': {len(tickers)} tickers -> {counts}")
    print(f"FMP calls today: {eng.hub.fmp.used_today()}/{eng.settings.rate_limits.fmp_daily_budget}; "
          f"Alpha Vantage: {eng.hub.av.used_today()}/{eng.settings.rate_limits.alphavantage_daily_budget}")
    print("API keys:", ", ".join(f"{k}={'set' if v else 'missing'}" for k, v in eng.secrets.status().items()))
    for t, v in st.items():
        if v["status"] in ("failed", "partial"):
            print(f"  {t}: {v['status']} - {(v['detail'] or '')[:150]}")
    return 0


def cmd_packet(args) -> int:
    eng = _engine(args)
    from warren.llm.packet import build_packet

    t = args.ticker.upper()
    eng.hub.fetch_ticker(t)
    from warren.engine import score_universe

    a = eng.analyze(t, eng.treasury())
    score_universe([a], eng.settings)
    print(build_packet(a, eng.hub, include_filings=not args.no_filings))
    return 0


def cmd_backtest(args) -> int:
    eng = _engine(args)
    from warren.backtest.simple import run_backtest

    tickers = eng.universe(args.universe)
    res = run_backtest(eng, tickers, top_n=args.top, start_year=args.start_year)
    print(res.summary_text())
    return 0


def cmd_chat(args) -> int:
    from warren.agent.chat import ChatAgent, resolve_mode
    from warren.agent.tools import Toolbox

    eng = _engine(args)
    res = eng.run(args.universe, fetch=False)
    agent = ChatAgent(Toolbox(eng, lambda: res.analyses), eng.settings, eng.secrets)
    mode, model = resolve_mode(eng.settings, eng.secrets)
    history: list[dict[str, str]] = []

    def ask(q: str) -> None:
        r = agent.reply(history, q)
        print(f"\n{r.text}\n")
        if r.error:
            print(f"[{r.error}]")
        if r.unverified:
            print(f"[check these numbers, not found in Warren's data: {', '.join(r.unverified[:8])}]")
        if r.tool_calls:
            print("[data looked up: " + ", ".join(f"{c['tool']}({', '.join(map(str, c['args'].values()))})" for c in r.tool_calls) + "]\n")
        history.extend([{"role": "user", "content": q}, {"role": "assistant", "content": r.text}])

    if args.question:
        ask(" ".join(args.question))
        return 0
    print(f"Ask Warren ({mode}{': ' + model if model else ''}). {len(res.ranked)} stocks ranked. Type 'quit' to exit.")
    print("Educational research, not financial advice.")
    while True:
        try:
            q = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if q.lower() in {"quit", "exit", "q"}:
            return 0
        if q:
            ask(q)


def cmd_refresh_sp500(args) -> int:
    from warren.data.universe import refresh_sp500

    print(f"S&P 500 snapshot refreshed: {refresh_sp500()} tickers")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="warren", description="Warren: patient value-investing research (not advice).")
    p.add_argument("--config", default=None, help="path to config.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="fetch (incrementally), score, rank, and write a report")
    r.add_argument("--universe", default=None, help="default50 | sp500 | path to txt/csv | 'AAPL,KO,...'")
    r.add_argument("--top", type=int, default=10)
    r.add_argument("--max-fetch", type=int, default=None, help="max tickers to fetch this run (default from config)")
    r.add_argument("--no-fetch", action="store_true", help="rank only what's already cached")
    r.add_argument("--no-report", action="store_true")
    r.add_argument("--show-excluded", action="store_true")
    r.set_defaults(func=cmd_run)

    a = sub.add_parser("analyze", help="detailed analysis of one ticker")
    a.add_argument("ticker")
    a.add_argument("--no-fetch", action="store_true")
    a.add_argument("--force", action="store_true", help="ignore cache TTL")
    a.set_defaults(func=cmd_analyze)

    f = sub.add_parser("fetch", help="fetch/refresh data only")
    f.add_argument("--universe", default=None)
    f.add_argument("--max-fetch", type=int, default=None)
    f.add_argument("--force", action="store_true")
    f.set_defaults(func=cmd_fetch)

    s = sub.add_parser("status", help="fetch queue, budgets, and key status")
    s.add_argument("--universe", default=None)
    s.set_defaults(func=cmd_status)

    k = sub.add_parser("packet", help="print a research packet to paste into an LLM chat")
    k.add_argument("ticker")
    k.add_argument("--no-filings", action="store_true", help="skip 10-K text extraction")
    k.set_defaults(func=cmd_packet)

    b = sub.add_parser("backtest", help="point-in-time backtest of the screen vs SPY (cached data only)")
    b.add_argument("--universe", default=None)
    b.add_argument("--top", type=int, default=10)
    b.add_argument("--start-year", type=int, default=2016)
    b.set_defaults(func=cmd_backtest)

    rs = sub.add_parser("refresh-sp500", help="refresh bundled S&P 500 constituents list")
    rs.set_defaults(func=cmd_refresh_sp500)

    c = sub.add_parser("chat", help="ask Warren questions about stocks (live quotes + Warren's analysis)")
    c.add_argument("--universe", default=None)
    c.add_argument("question", nargs="*", help="ask one question and exit (omit for an interactive session)")
    c.set_defaults(func=cmd_chat)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    from warren.logging_setup import setup_logging

    setup_logging(args.verbose)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nInterrupted. Progress is saved; run again to resume.")
        return 130
