"""The 'Ask Warren' chat loop: a free LLM (Gemini free tier or local Ollama) that must fetch every number
through Warren's tools, with an offline fallback that answers straight from the data."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from warren.agent.tools import TOOL_SPECS, Toolbox
from warren.config import Secrets, Settings
from warren.data.http import FetchError, request

log = logging.getLogger(__name__)

SYSTEM = """You are Warren, a patient, plain-spoken research assistant for long-term investors. You are inspired by \
Warren Buffett's and Charlie Munger's published principles but are not affiliated with them. Today is {today}.

Rules:
1. Every number about a company, price, or the economy must come from a tool result in this conversation. Call tools \
before answering. Never use figures from memory: your training data is out of date and the user wants current facts.
2. When you state a price, give its last trade time from the tool. Free quotes can lag by up to ~15 minutes.
3. If the tools don't have something, say Warren doesn't have data on it. Never guess or estimate.
4. You may explain general investing ideas (moats, owner earnings, margin of safety) in your own words.
5. Never tell the user to buy or sell. Explain the case for and against, what the price implies, and what to research \
next. If asked "should I buy", say it's their decision, then give the evidence on both sides.
6. Lead with the answer. Be concise: short paragraphs or bullets, plain English, define jargon briefly.
7. Mention which data you used (e.g. "SEC filings through FY2025, live quote as of 15:59")."""

_NUM = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?")


@dataclass
class AgentReply:
    text: str
    mode: str  # gemini | ollama | offline
    model: str | None = None
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    error: str | None = None


def _nums(text: str) -> list[float]:
    out = []
    for raw in _NUM.findall(text):
        try:
            out.append(float(raw.replace("$", "").replace(",", "")))
        except ValueError:
            pass
    return out


def unverified_numbers(answer: str, sources: list[str]) -> list[str]:
    """Numbers in the answer that don't match (within rounding) any number in the tool results."""
    known = _nums(" ".join(sources))
    flagged = []
    for raw in dict.fromkeys(_NUM.findall(answer)):
        try:
            x = float(raw.replace("$", "").replace(",", ""))
        except ValueError:
            continue
        if abs(x) <= 12 and x == int(x) or 1990 <= x <= 2100:
            continue  # small counts ("5 years", "top 10") and years
        if not any(abs(x - k) <= max(0.051, abs(k) * 0.006) for k in known):
            flagged.append(raw)
    return flagged


_ollama_seen: dict[str, tuple[float, bool]] = {}


def ollama_available(host: str) -> bool:
    hit = _ollama_seen.get(host)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        import requests

        ok = requests.get(f"{host.rstrip('/')}/api/tags", timeout=1.5).status_code == 200
    except Exception:
        ok = False
    _ollama_seen[host] = (time.time(), ok)
    return ok


def resolve_mode(settings: Settings, secrets: Secrets) -> tuple[str, str | None]:
    """(mode, model). auto: Gemini if a key is set, else Ollama if running, else offline."""
    p = settings.chat_provider
    if p == "gemini" or (p == "auto" and secrets.gemini_key):
        return ("gemini", settings.gemini_model) if secrets.gemini_key else ("offline", None)
    if p == "ollama" or p == "auto":
        if ollama_available(secrets.ollama_host):
            return "ollama", settings.ollama_model
    return "offline", None


class ChatAgent:
    def __init__(self, toolbox: Toolbox, settings: Settings, secrets: Secrets):
        self.tools = toolbox
        self.settings = settings
        self.secrets = secrets

    def reply(self, history: list[dict[str, str]], message: str) -> AgentReply:
        mode, model = resolve_mode(self.settings, self.secrets)
        start = len(self.tools.log)
        if mode == "offline":
            from warren.agent.offline import answer

            text = answer(message, self.tools, history)
            return AgentReply(text, "offline", None, self.tools.log[start:])
        try:
            loop = self._gemini if mode == "gemini" else self._ollama
            text = loop(history[-12:], message, model)
        except Exception as exc:
            log.warning("chat via %s failed: %s", mode, exc)
            from warren.agent.offline import answer

            text = answer(message, self.tools, history)
            return AgentReply(text, "offline", None, self.tools.log[start:],
                              error=f"{mode} unavailable ({exc}); answered from Warren's data instead.")
        calls = self.tools.log[start:]
        sources = [json.dumps(c["result"], default=str) for c in calls] + [m["content"] for m in history if m["role"] == "user"] + [message]
        return AgentReply(text, mode, model, calls, unverified_numbers(text, sources))

    # ------------------------------------------------------------- Gemini
    def _gemini(self, history: list[dict[str, str]], message: str, model: str) -> str:
        import requests

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in history]
        contents.append({"role": "user", "parts": [{"text": message}]})
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM.format(today=date.today().isoformat())}]},
            "tools": [{"functionDeclarations": TOOL_SPECS}],
            "generationConfig": {"temperature": 0.2},
        }
        for _ in range(self.settings.chat_max_tool_steps + 1):
            try:
                r = requests.post(url, json={**body, "contents": contents},
                                  headers={"x-goog-api-key": self.secrets.gemini_key}, timeout=120)
            except requests.RequestException as exc:
                raise RuntimeError(f"request failed: {type(exc).__name__}") from exc
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code} (free-tier quota or model name?)")
            cand = (r.json().get("candidates") or [{}])[0]
            content = cand.get("content") or {}
            parts = content.get("parts") or []
            calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not calls:
                text = "".join(p.get("text", "") for p in parts).strip()
                return text or "I couldn't produce an answer (the model returned nothing). Try rephrasing."
            contents.append(content)
            contents.append({"role": "user", "parts": [
                {"functionResponse": {"name": c["name"], "response": {"result": self.tools.call(c["name"], c.get("args"))}}}
                for c in calls]})
        return "I looked up a lot of data but ran out of steps. Try a narrower question."

    # ------------------------------------------------------------- Ollama
    def _ollama(self, history: list[dict[str, str]], message: str, model: str) -> str:
        messages = [{"role": "system", "content": SYSTEM.format(today=date.today().isoformat())}, *history,
                    {"role": "user", "content": message}]
        tools = [{"type": "function", "function": t} for t in TOOL_SPECS]
        for _ in range(self.settings.chat_max_tool_steps + 1):
            try:
                resp = request("POST", f"{self.secrets.ollama_host.rstrip('/')}/api/chat", timeout=600, retries=1, label="Ollama",
                               json_body={"model": model, "messages": messages, "tools": tools, "stream": False,
                                          "options": {"temperature": 0.2}})
            except FetchError as exc:
                raise RuntimeError(str(exc)) from exc
            msg = resp.json().get("message") or {}
            calls = msg.get("tool_calls") or []
            if not calls:
                return (msg.get("content") or "").strip() or "I couldn't produce an answer. Try rephrasing."
            messages.append(msg)
            for c in calls:
                fn = c.get("function") or {}
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                result = self.tools.call(fn.get("name", ""), args)
                messages.append({"role": "tool", "content": json.dumps(result, default=str)[:12000], "tool_name": fn.get("name", "")})
        return "I looked up a lot of data but ran out of steps. Try a narrower question."
