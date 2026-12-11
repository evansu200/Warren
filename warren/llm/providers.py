"""Free LLM providers: Ollama (local) or Google Gemini free tier. Output must validate against the schema."""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import ValidationError

from warren.config import Secrets, Settings
from warren.data.cache import Cache
from warren.data.http import FetchError, request
from warren.llm.schema import QUESTIONS, QualitativeAssessment, unverified_numbers

log = logging.getLogger(__name__)

SYSTEM = (
    "You are a skeptical long-term value-investing research assistant. Use ONLY the data in the packet. "
    "Never state numbers that are not in the packet; never use memory or outside knowledge. "
    "If the packet is insufficient, answer 'insufficient data' and set confidence to 'insufficient data'. "
    "Return ONLY JSON matching the schema."
)


def _instructions(max_adj: float) -> str:
    keys = ", ".join(f'"{k}"' for k in QUESTIONS)
    return (
        f"Answer these questions: {json.dumps(QUESTIONS)}\n"
        f"Return a JSON object with keys {keys} (each an object with 'answer' and 'confidence' in "
        "['low','medium','high','insufficient data']), plus 'score_adjustment' (integer between "
        f"-{max_adj:.0f} and {max_adj:.0f}; positive only if qualitative evidence in the packet supports a stronger business "
        "than the numbers alone show, negative for serious qualitative risks), 'adjustment_rationale' (string) and "
        "'insufficient_data' (list of topics the packet could not support)."
    )


class LLMError(RuntimeError):
    pass


def _ollama(prompt: str, settings: Settings, secrets: Secrets) -> str:
    body = {
        "model": settings.ollama_model,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
        "format": QualitativeAssessment.model_json_schema(),
        "stream": False,
        "options": {"temperature": 0},
    }
    resp = request("POST", f"{secrets.ollama_host.rstrip('/')}/api/chat", json_body=body, timeout=600, retries=1,
                   label="Ollama")
    return resp.json()["message"]["content"]


def _gemini(prompt: str, settings: Settings, secrets: Secrets) -> str:
    if not secrets.gemini_key:
        raise LLMError("GEMINI_API_KEY missing in .env")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0},
    }
    import requests  # header auth keeps the key out of URLs/logs

    try:
        r = requests.post(url, json=body, headers={"x-goog-api-key": secrets.gemini_key}, timeout=120)
    except requests.RequestException as exc:
        raise LLMError(f"Gemini request failed: {type(exc).__name__}") from exc
    if r.status_code != 200:
        raise LLMError(f"Gemini HTTP {r.status_code} (free-tier quota or model name?)")
    return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def assess(packet: str, ticker: str, settings: Settings, secrets: Secrets, cache: Cache, force: bool = False) -> dict[str, Any]:
    """Run the qualitative questions. Returns a dict (validated assessment + warnings). Cached 7 days."""
    provider = settings.llm_provider
    if provider == "none":
        raise LLMError("llm_provider is 'none'")
    key = f"{provider}:{ticker}"
    if not force:
        cached = cache.get("llm_assessment", key, 7 * 86400)
        if cached:
            return cached
    call = _ollama if provider == "ollama" else _gemini
    prompt = f"{packet}\n\n{_instructions(settings.qualitative_max_adjustment)}"
    last_err = ""
    for attempt in range(2):
        try:
            raw = call(prompt if not last_err else f"{prompt}\n\nYour previous output was invalid: {last_err}. Return valid JSON only.",
                       settings, secrets)
            parsed = QualitativeAssessment.model_validate_json(raw)
            break
        except (ValidationError, json.JSONDecodeError, KeyError) as exc:
            last_err = str(exc)[:500]
            log.warning("%s: LLM output failed validation (attempt %d)", ticker, attempt + 1)
        except FetchError as exc:
            raise LLMError(f"{provider} unreachable: {exc}") from exc
    else:
        raise LLMError(f"LLM output failed schema validation twice: {last_err[:200]}")

    cap = settings.qualitative_max_adjustment
    adj = max(-cap, min(cap, parsed.score_adjustment))
    out = parsed.model_dump()
    out["score_adjustment"] = adj
    out["provider"] = provider
    out["model"] = settings.ollama_model if provider == "ollama" else settings.gemini_model
    out["unverified_numbers"] = unverified_numbers(parsed, packet)
    cache.put("llm_assessment", key, out)
    return out
