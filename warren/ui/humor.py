"""Tasteful Omaha-flavored copy for loading states, empty states, and errors."""

from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

LOADING = [
    "Reading 10-Ks so you don't have to...",
    "Checking if the moat has crocodiles...",
    "Ignoring the market's mood swings...",
    "Sipping a Cherry Coke...",
    "Consulting the inverted checklist...",
    "Waiting patiently. It's what we do best...",
    "Asking Mr. Market what he's panicking about today...",
    "Counting owner earnings, not adjusted EBITDA...",
    "Looking for castles with wide moats...",
    "Separating price from value...",
]

EMPTY = {
    "no_data": ("🏜️", "The moat is still being dug", "No data loaded yet. Start a fetch in the Control Room, or wait for the background fetch to finish."),
    "no_matches": ("🔍", "Nothing passes the sniff test", "No companies match these filters. Patience is a position too: try loosening a slider."),
    "no_watchlist": ("📌", "Your watchlist is empty", "Pin a few wonderful businesses from the Deep Dive page and Warren will keep an eye on them."),
    "too_hard": ("📥", "Data too hard: moved to the Too Hard Pile", "Warren couldn't find enough reliable data to analyze this one. No guesses, no made-up numbers."),
}

ERRORS = [
    "Mr. Market slammed the door. We'll try again later; patience is a virtue.",
    "The data source is taking a nap. Warren is using what's in the cache.",
]

TAGLINE = "Be greedy when others are fearful. Be patient always."
TAGLINE_NOTE = "(a paraphrase of well-known Buffett advice)"


def loading() -> str:
    return random.choice(LOADING)


def quotes() -> list[dict]:
    return json.loads((Path(__file__).parent / "quotes.json").read_text(encoding="utf-8"))


def quote_of_the_day(offset: int = 0) -> dict:
    q = quotes()
    return q[(date.today().toordinal() + offset) % len(q)]
