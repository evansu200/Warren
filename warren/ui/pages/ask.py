"""Ask Warren: chat with an agent that looks up Warren's analysis, live quotes, filings, and news."""

from __future__ import annotations

import streamlit as st

from warren.agent.chat import ChatAgent, resolve_mode
from warren.agent.tools import Toolbox
from warren.ui import components as C
from warren.ui import humor
from warren.ui.state import current_universe, data_timestamp, effective_settings, get_engine, scored_universe

SUGGESTIONS = [
    "Why is the #1 stock ranked first?",
    "What's cheap right now?",
    "What could go wrong with NVDA?",
    "Compare MSFT and GOOGL",
    "What's the 10-year Treasury?",
    "How do you calculate owner earnings?",
]


def _agent() -> ChatAgent:
    eng = get_engine()
    settings = effective_settings()
    tools = Toolbox(eng, lambda: scored_universe(current_universe())[0], settings)
    return ChatAgent(tools, settings, eng.secrets)


def _mode_banner() -> None:
    eng = get_engine()
    mode, model = resolve_mode(effective_settings(), eng.secrets)
    if mode == "gemini":
        txt = f"🟢 Connected to Google Gemini (<b>{model}</b>, free tier). Answers use only data Warren looks up."
    elif mode == "ollama":
        txt = f"🟢 Connected to Ollama (<b>{model}</b>, running locally). Answers use only data Warren looks up."
    else:
        txt = ("⚪ <b>Offline mode</b>: no AI model connected, so I answer common questions straight from Warren's data. "
               "For open-ended conversation, add a free <code>GEMINI_API_KEY</code> to <code>.env</code> "
               "(<a href='https://aistudio.google.com/app/apikey' target='_blank'>get one</a>) or install "
               "<a href='https://ollama.com' target='_blank'>Ollama</a> and run <code>ollama pull llama3.1:8b</code>.")
    st.markdown(f'<div class="w-card" style="padding:.7rem 1rem;font-size:.9rem">{txt} Prices are live quotes fetched '
                "when you ask (free data, may lag up to ~15 min).</div>", unsafe_allow_html=True)


def _lookups(meta: dict) -> None:
    calls = meta.get("tool_calls") or []
    if meta.get("error"):
        st.caption(f"⚠️ {meta['error']}")
    if meta.get("unverified"):
        st.warning("These numbers couldn't be matched to the data Warren looked up, so double-check them: "
                   + ", ".join(meta["unverified"][:8]), icon="⚠️")
    if calls:
        with st.expander(f"🔎 Data Warren looked up ({len(calls)})"):
            for c in calls:
                args = ", ".join(f"{k}={v}" for k, v in c["args"].items())
                st.markdown(f"**{c['at']}** · `{c['tool']}({args})`")
                st.json(c["result"], expanded=False)


def _ask(question: str) -> None:
    hist = [{"role": m["role"], "content": m["content"]} for m in st.session_state["chat"]]
    st.session_state["chat"].append({"role": "user", "content": question})
    with st.chat_message("user", avatar="🧑"):
        st.markdown(question)
    with st.chat_message("assistant", avatar="🏰"):
        with st.spinner(humor.loading()):
            r = _agent().reply(hist, question)
        st.markdown(r.text)
        meta = {"tool_calls": r.tool_calls, "unverified": r.unverified, "error": r.error, "mode": r.mode}
        _lookups(meta)
    st.session_state["chat"].append({"role": "assistant", "content": r.text, "meta": meta})


def render() -> None:
    C.page_title("Ask Warren", "Ask about any stock Warren tracks: why it ranks where it does, what it's worth at "
                               "today's price, what could go wrong, its history, news, or the economy.")
    st.session_state.setdefault("chat", [])
    _mode_banner()

    for m in st.session_state["chat"]:
        with st.chat_message(m["role"], avatar="🧑" if m["role"] == "user" else "🏰"):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                _lookups(m.get("meta") or {})

    typed = st.chat_input("Ask Warren about a stock, a valuation, or the market…")
    pending = st.session_state.pop("ask_prefill", None)
    if not st.session_state["chat"] and not pending and not typed:
        st.markdown('<div class="w-sub" style="margin-top:.5rem">Try one of these:</div>', unsafe_allow_html=True)
        ranked = [a for a in scored_universe(current_universe())[0] if not a.excluded]
        suggestions = list(SUGGESTIONS)
        if ranked:
            suggestions[0] = f"Why is {ranked[0].ticker} ranked #1? Should I buy it?"
        cols = st.columns(3)
        for i, s in enumerate(suggestions):
            if cols[i % 3].button(s, key=f"sugg_{i}", width="stretch"):
                pending = s

    question = typed or pending
    if question:
        _ask(question)

    if st.session_state["chat"]:
        if st.button("🧹 Clear conversation"):
            st.session_state["chat"] = []
            st.rerun()
    st.caption("Educational research, not financial advice. Warren never tells you to buy or sell; it shows the evidence.")
    C.footer(data_timestamp(scored_universe(current_universe())[0]))
