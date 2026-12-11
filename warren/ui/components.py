"""Reusable, themed UI building blocks. All styling comes from theme.py CSS classes."""

from __future__ import annotations

import html
import json
from datetime import datetime

import streamlit as st
import streamlit.components.v1 as components

from warren import DISCLAIMER
from warren.engine import StockAnalysis
from warren.fmt import money, pct
from warren.metrics.calc import is_num
from warren.scoring.verdicts import Verdict
from warren.ui import humor
from warren.ui.theme import Palette, css, palette, tone_color

# A small castle with a moat: Warren's mark.
CASTLE_SVG = """
<svg class="w-icon" viewBox="0 0 64 64" role="img" aria-label="Castle with a moat">
  <path d="M10 30 V14 h6 v5 h5 v-5 h6 v5 h5 v-5 h6 v5 h5 v-5 h6 v16 z" fill="{gold}" opacity=".95"/>
  <rect x="10" y="29" width="44" height="18" rx="1.5" fill="{accent}"/>
  <path d="M27 47 v-8 a5 5 0 0 1 10 0 v8 z" fill="{bg}"/>
  <rect x="15" y="34" width="4" height="5" rx="1" fill="{bg}" opacity=".85"/>
  <rect x="45" y="34" width="4" height="5" rx="1" fill="{bg}" opacity=".85"/>
  <path d="M4 52 q7 -4 14 0 t14 0 t14 0 t14 0" stroke="{ok}" stroke-width="3" fill="none" stroke-linecap="round"/>
  <path d="M4 58 q7 -4 14 0 t14 0 t14 0 t14 0" stroke="{ok}" stroke-width="3" fill="none" stroke-linecap="round" opacity=".6"/>
</svg>
"""


def P() -> Palette:
    return palette(st.session_state.get("dark", False))


def inject_theme() -> None:
    st.markdown(css(P()), unsafe_allow_html=True)


def esc(x: object) -> str:
    return html.escape(str(x))


def header(subtitle: str | None = None) -> None:
    p = P()
    svg = CASTLE_SVG.format(gold=p.gold, accent=p.accent, bg=p.surface, ok=p.ok)
    st.markdown(
        f'<div class="w-wordmark">{svg}<h1>Warren</h1></div>'
        f'<div class="w-tagline">{esc(humor.TAGLINE)}<small>{esc(humor.TAGLINE_NOTE)}</small></div>',
        unsafe_allow_html=True,
    )
    if subtitle:
        st.markdown(f'<div class="w-section-title" style="margin-top:0">{esc(subtitle)}</div>', unsafe_allow_html=True)


def page_title(title: str, sub: str | None = None) -> None:
    st.markdown(f"<h2 style='margin-bottom:0'>{esc(title)}</h2>", unsafe_allow_html=True)
    if sub:
        st.markdown(f'<div class="w-sub">{esc(sub)}</div>', unsafe_allow_html=True)


def quote_banner() -> None:
    offset = st.session_state.get("quote_offset", 0)
    q = humor.quote_of_the_day(offset)
    c1, c2 = st.columns([12, 1])
    with c1:
        st.markdown(
            f'<div class="w-banner" role="note" aria-label="Wisdom of the day"><div class="w-label">Wisdom of the Day</div>'
            f'<blockquote>&ldquo;{esc(q["text"])}&rdquo;</blockquote>'
            f'<div class="w-attr">&mdash; {esc(q["author"])}, <em>{esc(q["source"])}</em></div></div>',
            unsafe_allow_html=True,
        )
    with c2:
        st.write("")
        st.write("")
        if st.button("↻", key="next_quote", help="Another quote"):
            st.session_state["quote_offset"] = offset + 1
            st.rerun()


def badge(v: Verdict) -> str:
    color = tone_color(v.tone, P())
    return f'<span class="w-badge" style="color:{color}" title="{esc(v.blurb)}">{v.icon} {esc(v.label)}</span>'


def score_color(score: float | None) -> str:
    p = P()
    if score is None:
        return p.neutral
    return p.good if score >= 70 else p.ok if score >= 55 else p.warn if score >= 40 else p.bad


def mos_bar(price: float | None, bear: float | None, base: float | None, bull: float | None) -> str:
    """Mini-bar: shaded bear..bull intrinsic value range, solid base marker, and the current price tick."""
    p = P()
    vals = [v for v in (price, bear, base, bull) if is_num(v) and v > 0]
    if not price or not base or len(vals) < 2:
        return '<span class="w-pill">no valuation</span>'
    hi = max(vals) * 1.08
    def x(v):
        return max(0.0, min(100.0, v / hi * 100))
    lo_v, hi_v = (bear or base), (bull or base)
    cheap = price <= base
    fill_color = p.good if cheap else p.bad
    mos = (base - price) / base
    return (
        f'<div class="w-bar" role="img" aria-label="Price {money(price)} vs intrinsic value {money(lo_v)} to {money(hi_v)}">'
        f'<div class="fill" style="left:{x(lo_v):.1f}%;width:{max(x(hi_v) - x(lo_v), 1.5):.1f}%;background:{fill_color};opacity:.28"></div>'
        f'<div class="fill" style="left:{x(base) - 0.6:.1f}%;width:1.2%;background:{fill_color}"></div>'
        f'<div class="mark" style="left:{x(price):.1f}%" title="price"></div></div>'
        f'<div class="w-mos">{"▲" if cheap else "▼"} price <b>{money(price)}</b> <span class="sep">·</span> value {money(base)} '
        f'<span class="sep">·</span> MoS {pct(mos, 0, signed=True)}</div>'
    )


def kpi(label: str, value: str, sub: str = "") -> str:
    return f'<div class="w-kpi"><div class="w-k">{esc(label)}</div><div class="w-v">{esc(value)}</div><div class="w-s">{esc(sub)}</div></div>'


def kpi_row(items: list[tuple[str, str, str]]) -> None:
    cols = st.columns(len(items))
    for c, (label, value, sub) in zip(cols, items, strict=False):
        c.markdown(kpi(label, value, sub), unsafe_allow_html=True)


def leaderboard(analyses: list[StockAnalysis], show_rank: bool = True, moves: dict[str, int] | None = None) -> None:
    rows = []
    for a in analyses:
        sc = a.total_score
        mv = (moves or {}).get(a.ticker)
        move = (f'<div class="w-move {"up" if mv > 0 else "down"}" title="rank change at live prices">'
                f'{"▲" if mv > 0 else "▼"}{abs(mv)}</div>') if mv else ""
        rows.append(
            "<tr>"
            + (f'<td class="w-rank">{a.rank or "–"}{move}</td>' if show_rank else "")
            + f'<td><div class="tk">{esc(a.ticker)}</div><div class="co">{esc(a.name[:38])}</div></td>'
            + f'<td class="w-hide-sm co">{esc(a.sector)}</td>'
            + f'<td class="num"><span class="w-score" style="color:{score_color(sc)}">{sc:.0f}</span></td>'
            + f"<td>{badge(a.verdict)}</td>"
            + f'<td class="num">{pct(a.dcf.mos("base"), 0, signed=True)}</td>'
            + f'<td>{mos_bar(a.price, a.dcf.iv("bear"), a.dcf.iv("base"), a.dcf.iv("bull"))}</td>'
            + "</tr>"
        )
        if a.thesis:
            span = 7 if show_rank else 6
            rows.append(f'<tr class="w-why-row"><td colspan="{span}"><span class="w-why-label">Why</span> '
                        f"{esc(a.thesis.one_liner)}</td></tr>")
    head = ("<th>#</th>" if show_rank else "") + (
        '<th>Company</th><th class="w-hide-sm">Sector</th><th class="num">Score</th><th>Verdict</th>'
        '<th class="num">MoS</th><th>Price vs intrinsic value (bear–bull)</th>'
    )
    st.markdown(f'<div class="w-card w-scroll"><table class="w-table"><thead><tr>{head}</tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></div>', unsafe_allow_html=True)


def html_table(headers: list[str], rows: list[list[str]], numeric: set[int] | None = None, max_height: int = 620) -> None:
    numeric = numeric or set()
    th = "".join(f'<th class="{"num" if i in numeric else ""}">{esc(h)}</th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td class="{"num" if i in numeric else ""}">{c}</td>' for i, c in enumerate(r)) + "</tr>"
                   for r in rows)
    st.markdown(f'<div class="w-card w-scroll" style="max-height:{max_height}px"><table class="w-table"><thead><tr>{th}</tr></thead>'
                f"<tbody>{body}</tbody></table></div>", unsafe_allow_html=True)


def empty_state(kind: str, extra: str | None = None) -> None:
    icon, title, body = humor.EMPTY[kind]
    st.markdown(f'<div class="w-card w-empty"><div class="big">{icon}</div><h3>{esc(title)}</h3><p>{esc(extra or body)}</p></div>',
                unsafe_allow_html=True)


def card(title: str, body_html: str) -> None:
    st.markdown(f'<div class="w-card"><h4>{esc(title)}</h4>{body_html}</div>', unsafe_allow_html=True)


def flag_list(items: list[str], icon: str, empty: str = "None found.") -> str:
    if not items:
        return f'<div class="w-flag" style="color:var(--w-muted)">{esc(empty)}</div>'
    return "".join(f'<div class="w-flag">{icon} {esc(i)}</div>' for i in items)


def thesis(a: StockAnalysis) -> None:
    """The plain-English case: why it ranks here, the case for owning it, what could go wrong, bottom line."""
    t = a.thesis
    if t is None:
        return
    vs = "".join(f'<div class="w-thesis-vs">{esc(x)}</div>' for x in t.vs_neighbors)
    st.markdown(f'<div class="w-card w-thesis"><div class="w-thesis-head">{esc(t.headline)}</div>{vs}</div>',
                unsafe_allow_html=True)
    c1, c2 = st.columns(2)
    with c1:
        card("The case for owning it", flag_list(t.case_for, "✅"))
    with c2:
        card("What could make this wrong", flag_list(t.watch_outs, "⚠️"))
    if t.price_implies:
        card("What today's price implies", f"<p style='margin:0'>{esc(t.price_implies)}</p>")
    st.markdown(f'<div class="w-card w-bottom-line"><h4>{a.verdict.icon} Bottom line: {esc(a.verdict.label)}</h4>'
                f"<p style='margin:0'>{esc(t.bottom_line)}</p></div>", unsafe_allow_html=True)


def fmt_ts(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%b %d, %Y %H:%M") if ts else "no data yet"


def footer(data_ts: tuple[float | None, float | None] | None = None) -> None:
    if not data_ts or not data_ts[1]:
        from warren.ui.state import get_engine

        latest = get_engine().cache.latest_fetch_time()
        data_ts = (latest, latest)
    if data_ts and data_ts[1]:
        when = f"Data as of {fmt_ts(data_ts[0])}" + (f" – {fmt_ts(data_ts[1])}" if data_ts[0] != data_ts[1] else "")
    else:
        when = "Data: none loaded yet"
    st.markdown(
        f'<div class="w-footer"><span>🕰️ {esc(when)}</span>'
        f'<span>Educational research, not financial advice. Not affiliated with Warren Buffett, Charlie Munger, or Berkshire Hathaway.</span></div>',
        unsafe_allow_html=True,
    )


def copy_button(text: str, label: str = "📋 Copy research packet", key: str = "copy") -> None:
    """Clipboard button rendered in a tiny component iframe (falls back to execCommand)."""
    p = P()
    payload = json.dumps(text)
    components.html(
        f"""
<button id="b" style="font-family:Inter,system-ui,sans-serif;font-weight:600;border-radius:999px;padding:8px 18px;cursor:pointer;
 background:{p.accent};color:{p.accent_text};border:1px solid {p.accent};font-size:14px">{html.escape(label)}</button>
<span id="m" style="font-family:Inter,system-ui,sans-serif;color:{p.muted};margin-left:10px;font-size:13px"></span>
<script>
const t = {payload};
document.getElementById('b').onclick = async () => {{
  const m = document.getElementById('m');
  try {{ await navigator.clipboard.writeText(t); m.textContent = 'Copied. Paste it into any chat.'; }}
  catch (e) {{
    const ta = document.createElement('textarea'); ta.value = t; document.body.appendChild(ta); ta.select();
    try {{ document.execCommand('copy'); m.textContent = 'Copied. Paste it into any chat.'; }}
    catch (e2) {{ m.textContent = 'Copy blocked by the browser: use the copy icon on the packet below.'; }}
    ta.remove();
  }}
}};
</script>""",
        height=46,
    )


def disclaimer_note() -> None:
    st.caption(DISCLAIMER)
