"""Stock universes: bundled default list, bundled S&P 500 snapshot, or a custom file."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from warren.config import PROJECT_ROOT
from warren.data.http import get_text

UNIVERSE_DIR = PROJECT_ROOT / "universes"
SP500_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def _norm(t: str) -> str:
    return t.strip().upper().replace(".", "-")


def parse_tickers(text: str) -> list[str]:
    """Accept newline/comma separated tickers, or a CSV with a Symbol/Ticker column."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    if not lines:
        return []
    header = [h.strip().lower() for h in lines[0].split(",")]
    for col in ("symbol", "ticker"):
        if col in header:
            reader = csv.DictReader(io.StringIO("\n".join(lines)))
            name = next(h for h in reader.fieldnames or [] if h.strip().lower() == col)
            return _dedupe(_norm(r[name]) for r in reader if r.get(name))
    out = []
    for ln in lines:
        out.extend(p for p in ln.replace(";", ",").split(",") if p.strip())
    return _dedupe(_norm(t) for t in out)


def _dedupe(items) -> list[str]:
    seen: dict[str, None] = {}
    for i in items:
        if i and i not in seen:
            seen[i] = None
    return list(seen)


def load_universe(name: str) -> list[str]:
    if name == "default50":
        return parse_tickers((UNIVERSE_DIR / "default50.txt").read_text(encoding="utf-8"))
    if name == "sp500":
        return parse_tickers((UNIVERSE_DIR / "sp500.csv").read_text(encoding="utf-8"))
    p = Path(name)
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    if p.exists():
        return parse_tickers(p.read_text(encoding="utf-8"))
    # treat as an inline comma-separated list
    return parse_tickers(name)


def sp500_sectors() -> dict[str, str]:
    path = UNIVERSE_DIR / "sp500.csv"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return {_norm(r["Symbol"]): r.get("GICS Sector", "") for r in csv.DictReader(fh)}


def refresh_sp500() -> int:
    """Refresh the bundled S&P 500 snapshot from an open dataset (free, no key)."""
    txt = get_text(SP500_URL, label="S&P 500 list")
    tickers = parse_tickers(txt)
    if len(tickers) < 400:
        raise ValueError(f"Unexpected S&P 500 list size: {len(tickers)}")
    (UNIVERSE_DIR / "sp500.csv").write_text(txt, encoding="utf-8")
    return len(tickers)
