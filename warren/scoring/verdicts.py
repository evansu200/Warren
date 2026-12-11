"""Playful verdict badges. Always text + icon (never color alone)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    key: str
    label: str
    icon: str
    blurb: str
    tone: str  # good | ok | warn | bad | neutral  (theme maps tone -> colors)


WIDE_MOAT = Verdict("wide_moat", "Wide Moat", "🏰", "Wonderful business at a sensible price. Crocodiles included.", "good")
WONDERFUL_PRICEY = Verdict("wonderful_pricey", "Wonderful, Not Cheap", "👑",
                           "Great castle, but the drawbridge toll is steep. Watchlist and wait.", "ok")
FAIR_CASTLE = Verdict("fair_castle", "Fair Castle", "🏯", "Solid walls, a moat worth a look. Not a slam dunk.", "ok")
CIGAR_BUTT = Verdict("cigar_butt", "Cigar Butt", "🚬", "Cheap for a reason: one free puff left, maybe.", "warn")
ON_THE_FENCE = Verdict("fence", "On the Fence", "🤔", "Some virtues, some warts. Needs more homework.", "neutral")
TOO_HARD = Verdict("too_hard", "Too Hard Pile", "📥", "Pass. There are no called strikes in investing.", "bad")
EXCLUDED = Verdict("excluded", "Too Hard Pile", "📥", "Excluded by a hard filter or missing data.", "bad")

ALL = [WIDE_MOAT, WONDERFUL_PRICEY, FAIR_CASTLE, CIGAR_BUTT, ON_THE_FENCE, TOO_HARD]


def verdict_for(score: float, quality: float, valuation: float, mos: float | None, excluded: bool) -> Verdict:
    if excluded:
        return EXCLUDED
    if score >= 72 and (mos or -1) >= 0:
        return WIDE_MOAT
    if quality >= 70 and valuation < 50:
        return WONDERFUL_PRICEY
    if valuation >= 65 and quality < 45:
        return CIGAR_BUTT
    if score >= 60:
        return FAIR_CASTLE
    if score >= 45:
        return ON_THE_FENCE
    return TOO_HARD
