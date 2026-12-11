"""Plotly figures matching the theme. Pure functions: data in, figure out."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from warren.engine import StockAnalysis
from warren.ui.theme import Palette, plotly_layout


def _fig(p: Palette, title: str, height: int = 320, **kw) -> go.Figure:
    fig = kw.pop("fig", None) or go.Figure()
    layout = plotly_layout(p)
    layout["title"] = {**layout["title"], "text": title, "x": 0.01, "xanchor": "left"}
    fig.update_layout(**layout, height=height, **kw)
    return fig


def _years(s: pd.DataFrame) -> list[str]:
    return [str(y) for y in s.index]


def radar(a_list: list[StockAnalysis], p: Palette, title: str = "Score breakdown") -> go.Figure:
    fig = _fig(p, title, 360)
    for i, a in enumerate(a_list):
        comps = a.score.components
        labels = [c.label for c in comps.values()]
        vals = [round(c.score, 1) for c in comps.values()]
        color = p.chart[i % len(p.chart)]
        fig.add_trace(go.Scatterpolar(r=vals + vals[:1], theta=labels + labels[:1], fill="toself", name=a.ticker,
                                      line={"color": color, "width": 2}, opacity=0.85 if len(a_list) == 1 else 0.6,
                                      hovertemplate="%{theta}: %{r:.0f}/100<extra>" + a.ticker + "</extra>"))
    fig.update_layout(polar={"bgcolor": "rgba(0,0,0,0)",
                             "radialaxis": {"range": [0, 100], "gridcolor": p.border, "tickfont": {"color": p.muted, "size": 10}, "angle": 90},
                             "angularaxis": {"gridcolor": p.border, "tickfont": {"color": p.text, "size": 12}}},
                      showlegend=len(a_list) > 1, margin={"l": 110, "r": 110, "t": 60, "b": 40})
    return fig


def component_bars(a: StockAnalysis, p: Palette) -> go.Figure:
    comps = list(a.score.components.values())
    w = a.score.weights_used
    fig = _fig(p, "Components (bar length = score, label = weight)", 260)
    fig.add_trace(go.Bar(y=[c.label for c in comps], x=[c.score for c in comps], orientation="h",
                         marker_color=[p.chart[i] for i in range(len(comps))],
                         text=[f"{c.score:.0f}  ·  weight {w.get(c.key, 0):.0%}" for c in comps], textposition="auto",
                         hovertemplate="%{y}: %{x:.1f}/100<extra></extra>"))
    fig.update_xaxes(range=[0, 100])
    fig.update_yaxes(autorange="reversed")
    return fig


def lines(s: pd.DataFrame, cols: dict[str, str], p: Palette, title: str, pct_axis: bool = True,
          ref: float | None = None, ref_label: str = "") -> go.Figure:
    fig = _fig(p, title)
    for i, (c, label) in enumerate(cols.items()):
        if c in s and s[c].notna().any():
            fig.add_trace(go.Scatter(x=_years(s), y=s[c], name=label, mode="lines+markers",
                                     line={"width": 2.5, "color": p.chart[i % len(p.chart)]}, connectgaps=False))
    if ref is not None:
        fig.add_hline(y=ref, line_dash="dot", line_color=p.muted, annotation_text=ref_label,
                      annotation_font_color=p.muted)
    if pct_axis:
        fig.update_yaxes(tickformat=".0%")
    return fig


def revenue_eps(s: pd.DataFrame, p: Palette) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig = _fig(p, "Revenue & diluted EPS", fig=fig)
    fig.add_trace(go.Bar(x=_years(s), y=s["revenue"], name="Revenue", marker_color=p.chart[0], opacity=0.85), secondary_y=False)
    fig.add_trace(go.Scatter(x=_years(s), y=s["eps"], name="EPS", mode="lines+markers", line={"color": p.chart[1], "width": 3}),
                  secondary_y=True)
    fig.update_yaxes(tickprefix="$", secondary_y=True, gridcolor="rgba(0,0,0,0)", tickfont={"color": p.muted})
    fig.update_yaxes(tickprefix="$", secondary_y=False)
    return fig


def fcf_vs_ni(s: pd.DataFrame, p: Palette) -> go.Figure:
    fig = _fig(p, "Free cash flow vs net income vs owner earnings")
    fig.add_trace(go.Bar(x=_years(s), y=s["net_income"], name="Net income", marker_color=p.chart[2]))
    fig.add_trace(go.Bar(x=_years(s), y=s["fcf"], name="Free cash flow", marker_color=p.chart[3]))
    fig.add_trace(go.Scatter(x=_years(s), y=s["owner_earnings"], name="Owner earnings", mode="lines+markers",
                             line={"color": p.chart[1], "width": 2.5}))
    fig.update_layout(barmode="group")
    fig.update_yaxes(tickprefix="$")
    return fig


def share_count(s: pd.DataFrame, p: Palette) -> go.Figure:
    fig = _fig(p, "Diluted share count (split-adjusted)")
    fig.add_trace(go.Scatter(x=_years(s), y=s["shares"], mode="lines+markers", name="Shares", fill="tozeroy",
                             line={"color": p.chart[0], "width": 2.5}))
    vals = s["shares"].dropna()
    if len(vals):
        fig.update_yaxes(range=[vals.min() * 0.9, vals.max() * 1.05])
    return fig


def debt(s: pd.DataFrame, p: Palette) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig = _fig(p, "Debt, cash & net debt / EBITDA", fig=fig)
    fig.add_trace(go.Bar(x=_years(s), y=s["total_debt"], name="Total debt", marker_color=p.bad, opacity=0.8), secondary_y=False)
    fig.add_trace(go.Bar(x=_years(s), y=s["cash"], name="Cash & ST investments", marker_color=p.good, opacity=0.8), secondary_y=False)
    fig.add_trace(go.Scatter(x=_years(s), y=s["net_debt_to_ebitda"], name="Net debt/EBITDA", mode="lines+markers",
                             line={"color": p.chart[1], "width": 2.5}), secondary_y=True)
    fig.update_layout(barmode="group")
    fig.update_yaxes(tickprefix="$", secondary_y=False)
    fig.update_yaxes(ticksuffix="x", secondary_y=True, gridcolor="rgba(0,0,0,0)", tickfont={"color": p.muted})
    return fig


def dcf_scenarios(a: StockAnalysis, p: Palette) -> go.Figure:
    fig = _fig(p, "Intrinsic value per share: bear / base / bull", 330)
    sc = a.dcf.scenarios
    names = [n for n in ("bear", "base", "bull") if n in sc]
    colors = {"bear": p.bad, "base": p.ok, "bull": p.good}
    fig.add_trace(go.Bar(
        x=[n.title() for n in names], y=[sc[n].intrinsic_value_per_share for n in names],
        marker_color=[colors[n] for n in names], opacity=0.85,
        text=[f"<b>${sc[n].intrinsic_value_per_share:,.0f}</b><br>g {sc[n].growth:.1%} · r {sc[n].discount_rate:.1%}" for n in names],
        textposition="inside", insidetextanchor="middle", textfont={"color": "#FFFFFF", "size": 13}, name="Intrinsic value",
        hovertemplate="%{x}: $%{y:,.2f}<extra></extra>"))
    if a.price:
        fig.add_hline(y=a.price, line_color=p.text, line_width=2, line_dash="dash",
                      annotation_text=f"<b>Current price ${a.price:,.2f}</b>", annotation_position="top right",
                      annotation_font_color=p.text, annotation_bgcolor=p.surface)
    top = max([sc[n].intrinsic_value_per_share or 0 for n in names] + [a.price or 0])
    fig.update_yaxes(tickprefix="$", range=[0, top * 1.15])
    fig.update_layout(showlegend=False)
    return fig


def mos_gauge(mos: float | None, p: Palette) -> go.Figure:
    v = max(-100, min(100, (mos or 0) * 100))
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=v, number={"suffix": "%", "font": {"family": "Playfair Display", "size": 40, "color": p.text}},
        gauge={"axis": {"range": [-100, 100], "tickcolor": p.muted, "tickfont": {"color": p.muted}},
               "bar": {"color": p.text, "thickness": 0.22},
               "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
               "steps": [{"range": [-100, -25], "color": p.bad}, {"range": [-25, 0], "color": p.warn},
                         {"range": [0, 25], "color": p.ok}, {"range": [25, 100], "color": p.good}],
               "threshold": {"line": {"color": p.gold, "width": 3}, "value": 25}}))
    layout = plotly_layout(p)
    layout["title"] = {**layout["title"], "text": "Margin of safety (base case)", "x": 0.01}
    fig.update_layout(**layout, height=280)
    fig.update_layout(margin={"l": 30, "r": 30, "t": 60, "b": 10})
    return fig


def sensitivity_heatmap(grid: list[list[float | None]], growths: list[float], discounts: list[float], price: float | None,
                        p: Palette) -> go.Figure:
    z = [[(v - price) / v * 100 if v and price else None for v in row] for row in grid]
    text = [[f"${v:,.0f}" if v else "—" for v in row] for row in grid]
    fig = _fig(p, "Base-case value sensitivity (cell = value/share, color = margin of safety)", 330)
    fig.add_trace(go.Heatmap(z=z, x=[f"g {g:.0%}" for g in growths], y=[f"r {r:.0%}" for r in discounts], text=text,
                             texttemplate="%{text}", colorscale=[[0, p.bad], [0.5, p.surface_alt], [1, p.good]], zmid=0,
                             colorbar={"title": "MoS %", "tickfont": {"color": p.muted}}, hovertemplate="%{y}, %{x}: %{text}<extra></extra>"))
    return fig


def macro_spark(history: list, p: Palette, title: str, suffix: str = "%") -> go.Figure:
    fig = _fig(p, title, 170)
    if history:
        fig.add_trace(go.Scatter(x=[h[0] for h in history], y=[h[1] for h in history], mode="lines",
                                 line={"color": p.chart[0], "width": 2}, fill="tozeroy", hovertemplate="%{x}: %{y:.2f}" + suffix + "<extra></extra>"))
    fig.update_layout(showlegend=False, margin={"l": 10, "r": 10, "t": 36, "b": 10})
    fig.update_xaxes(showgrid=False)
    return fig


def backtest_chart(cum: list[tuple], p: Palette) -> go.Figure:
    fig = _fig(p, "Growth of $1: Warren screen vs SPY (total return, yearly rebalance)", 380)
    fig.add_trace(go.Scatter(x=[c[0] for c in cum], y=[c[1] for c in cum], name="Warren top picks", mode="lines+markers",
                             line={"color": p.chart[0], "width": 3}))
    fig.add_trace(go.Scatter(x=[c[0] for c in cum], y=[c[2] for c in cum], name="SPY", mode="lines+markers",
                             line={"color": p.muted, "width": 2, "dash": "dash"}))
    fig.update_yaxes(tickprefix="$")
    return fig


def score_history(hist: list[dict], p: Palette, ticker: str) -> go.Figure:
    fig = _fig(p, f"{ticker}: score history", 220)
    fig.add_trace(go.Scatter(x=[h["ts"] for h in hist], y=[h["score"] for h in hist], mode="lines+markers",
                             line={"color": p.chart[0], "width": 2.5}))
    fig.update_yaxes(range=[0, 100])
    return fig
