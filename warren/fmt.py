"""Display formatting shared by CLI, reports, and UI. Missing values render as an em dash."""

from __future__ import annotations

from warren.metrics.calc import is_num

MISSING = "—"


def pct(v: float | None, digits: int = 1, signed: bool = False) -> str:
    if not is_num(v):
        return MISSING
    x = round(v * 100, digits) + 0.0
    return f"{x:+.{digits}f}%" if signed else f"{x:.{digits}f}%"


def mult(v: float | None, digits: int = 1) -> str:
    if not is_num(v):
        return MISSING
    return f"{round(v, digits) + 0.0:.{digits}f}x"  # + 0.0 turns -0.0 into 0.0


def num(v: float | None, digits: int = 2) -> str:
    return f"{v:,.{digits}f}" if is_num(v) else MISSING


def money(v: float | None, digits: int = 2) -> str:
    return f"${v:,.{digits}f}" if is_num(v) else MISSING


def big(v: float | None) -> str:
    if not is_num(v):
        return MISSING
    a = abs(v)
    sign = "-" if v < 0 else ""
    for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"{sign}${a / div:,.1f}{suf}"
    return f"{sign}${a:,.0f}"


def fmt(v: float | None, kind: str) -> str:
    return {"pct": pct, "x": mult, "num": num, "money": money, "big": big}.get(kind, num)(v)
