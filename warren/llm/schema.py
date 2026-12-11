"""Structured output the LLM must return. Validated with Pydantic; anything else is rejected."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

QUESTIONS: dict[str, str] = {
    "business_simplicity": "Is the business simple and understandable? What exactly does it sell, to whom, and why do they pay?",
    "moat_durability": "Does it have a durable competitive advantage (moat)? What kind (brand, switching costs, network effects, cost, scale, regulation) and what evidence in the provided data supports it?",
    "management_quality": "What does the provided data suggest about management quality and capital allocation (buybacks, dividends, acquisitions, candor in the filing)?",
    "biggest_threats": "What are the biggest threats to the business over the next 10 years, based on the risk factors and MD&A provided?",
    "bear_case": "Invert: what is the strongest bear case? How could an owner lose money over 10 years?",
}

Confidence = Literal["low", "medium", "high", "insufficient data"]


class Answer(BaseModel):
    answer: str = Field(min_length=1, max_length=2500)
    confidence: Confidence


class QualitativeAssessment(BaseModel):
    business_simplicity: Answer
    moat_durability: Answer
    management_quality: Answer
    biggest_threats: Answer
    bear_case: Answer
    score_adjustment: int = Field(ge=-10, le=10, description="Bounded qualitative adjustment to the 0-100 score")
    adjustment_rationale: str = Field(max_length=1500)
    insufficient_data: list[str] = Field(default_factory=list)

    @field_validator("score_adjustment", mode="before")
    @classmethod
    def _clamp(cls, v):
        try:
            return max(-10, min(10, int(round(float(v)))))
        except (TypeError, ValueError):
            return 0


_NUM = re.compile(r"(?<![\w.])\d[\d,]*\.?\d*%?")


def unverified_numbers(assessment: QualitativeAssessment, packet: str) -> list[str]:
    """Numbers in the LLM's answers that don't appear in the packet (possible recall from memory)."""
    text = " ".join(getattr(assessment, k).answer for k in QUESTIONS) + " " + assessment.adjustment_rationale
    found = {n.rstrip(".,") for n in _NUM.findall(text)}
    packet_nums = {n.rstrip(".,") for n in _NUM.findall(packet)}
    return sorted(n for n in found if n not in packet_nums and len(n.strip("%")) > 1)
