"""Every color, font, radius, and spacing value for the UI lives here.

"Old-school Omaha shareholder letter meets modern fintech": warm parchment light theme and a deep
charcoal + gold dark theme. Run `python -m warren.ui.theme` to regenerate .streamlit/config.toml so
Streamlit's native widgets match these palettes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from warren.config import PROJECT_ROOT


@dataclass(frozen=True)
class Palette:
    name: str
    bg: str
    surface: str
    surface_alt: str
    text: str
    muted: str
    border: str
    accent: str        # primary brand color (buttons, links, highlights)
    accent_text: str   # text on accent backgrounds
    gold: str
    good: str
    ok: str
    warn: str
    bad: str
    neutral: str
    chart: tuple[str, ...]
    shadow: str
    banner_bg: str


LIGHT = Palette(
    name="light",
    bg="#F5EEDC",
    surface="#FFFBF1",
    surface_alt="#EFE5CE",
    text="#2A2017",
    muted="#65584A",
    border="#DDCDAE",
    accent="#7A1F16",
    accent_text="#FFF8EC",
    gold="#9A6B12",
    good="#2E6B3A",
    ok="#2F5577",
    warn="#8A5A00",
    bad="#A0331F",
    neutral="#5F5A52",
    chart=("#7A1F16", "#9A6B12", "#2F5577", "#2E6B3A", "#6B4E8A", "#A0331F"),
    shadow="0 1px 2px rgba(70,45,20,.06), 0 6px 18px rgba(70,45,20,.08)",
    banner_bg="linear-gradient(135deg, #FFF8E7 0%, #F1E3C2 100%)",
)

DARK = Palette(
    name="dark",
    bg="#151417",
    surface="#1F1D22",
    surface_alt="#29262C",
    text="#EEE6D3",
    muted="#ABA08C",
    border="#38333B",
    accent="#D4AF37",
    accent_text="#1A1712",
    gold="#D4AF37",
    good="#7CC48B",
    ok="#8DB4DA",
    warn="#E5B650",
    bad="#EE8A74",
    neutral="#B5AC9C",
    chart=("#D4AF37", "#8DB4DA", "#EE8A74", "#7CC48B", "#C4A1E0", "#E5B650"),
    shadow="0 1px 2px rgba(0,0,0,.35), 0 8px 24px rgba(0,0,0,.35)",
    banner_bg="linear-gradient(135deg, #24211C 0%, #2E2A20 100%)",
)

HEADING_FONT = "'Playfair Display', 'Merriweather', Georgia, serif"
BODY_FONT = "'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif"
MONO_FONT = "'JetBrains Mono', 'Cascadia Code', Consolas, monospace"
GOOGLE_FONTS = (
    "https://fonts.googleapis.com/css2?family=Playfair+Display:wght@500;600;700;800"
    "&family=Inter:wght@400;500;600;700&display=swap"
)

RADIUS = 14
RADIUS_SM = 8
SPACE = {"xs": 4, "sm": 8, "md": 16, "lg": 24, "xl": 40}


def palette(dark: bool) -> Palette:
    return DARK if dark else LIGHT


def tone_color(tone: str, p: Palette) -> str:
    return {"good": p.good, "ok": p.ok, "warn": p.warn, "bad": p.bad}.get(tone, p.neutral)


def css(p: Palette) -> str:
    s = SPACE
    return f"""
<style>
@import url('{GOOGLE_FONTS}');
:root {{
  --w-bg:{p.bg}; --w-surface:{p.surface}; --w-surface-alt:{p.surface_alt}; --w-text:{p.text}; --w-muted:{p.muted};
  --w-border:{p.border}; --w-accent:{p.accent}; --w-accent-text:{p.accent_text}; --w-gold:{p.gold};
  --w-good:{p.good}; --w-ok:{p.ok}; --w-warn:{p.warn}; --w-bad:{p.bad}; --w-neutral:{p.neutral};
  --w-radius:{RADIUS}px; --w-radius-sm:{RADIUS_SM}px; --w-shadow:{p.shadow};
}}
html, body, .stApp, [data-testid="stAppViewContainer"] {{ background: var(--w-bg) !important; color: var(--w-text); }}
.stApp {{ font-family: {BODY_FONT}; }}
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button {{ font-family: {BODY_FONT}; }}
.stApp p, .stApp li, .stApp label, [data-testid="stMarkdownContainer"], [data-testid="stCaptionContainer"] {{ color: var(--w-text); }}
[data-testid="stCaptionContainer"], .stApp small {{ color: var(--w-muted) !important; }}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {{ font-family: {HEADING_FONT} !important; color: var(--w-text) !important; letter-spacing: .2px; }}
.stApp h1 {{ font-weight: 800; }} .stApp h2, .stApp h3 {{ font-weight: 700; }}
[data-testid="stHeader"] {{ background: transparent !important; }}
.block-container {{ padding-top: {s['lg']}px !important; padding-bottom: {s['xl']}px !important; max-width: 1400px; }}
[data-testid="stSidebar"] {{ background: var(--w-surface-alt) !important; border-right: 1px solid var(--w-border); }}
[data-testid="stSidebar"] * {{ color: var(--w-text); }}
[data-testid="stSidebarNav"] a, [data-testid="stSidebarNavLink"] {{ border-radius: var(--w-radius-sm); }}
[data-testid="stSidebarNavLink"][aria-current="page"], [data-testid="stSidebarNavLink"]:hover {{ background: var(--w-surface) !important; }}
a, a:visited {{ color: var(--w-accent); }}
hr {{ border-color: var(--w-border) !important; }}

/* buttons */
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {{
  border-radius: 999px; border: 1px solid var(--w-border); background: var(--w-surface); color: var(--w-text);
  font-weight: 600; padding: 0.45rem 1.1rem; transition: all .15s ease; box-shadow: none;
}}
.stButton > button:hover, .stDownloadButton > button:hover {{ border-color: var(--w-accent); color: var(--w-accent); }}
.stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {{ background: var(--w-accent); color: var(--w-accent-text); border-color: var(--w-accent); }}
.stButton > button[kind="primary"]:hover {{ filter: brightness(1.08); color: var(--w-accent-text); }}
button[data-testid="stBaseButton-primary"] {{ background: var(--w-accent) !important; border-color: var(--w-accent) !important;
  color: var(--w-accent-text) !important; }}
button[data-testid="stBaseButton-primary"]:hover, button[data-testid="stBaseButton-primary"]:focus,
button[data-testid="stBaseButton-primary"]:focus-visible, button[data-testid="stBaseButton-primary"]:active {{
  background: var(--w-accent) !important; filter: brightness(1.12); color: var(--w-accent-text) !important; }}
button[data-testid="stBaseButton-primary"] p, button[data-testid="stBaseButton-primary"] span {{ color: var(--w-accent-text) !important; }}
.stButton > button p, .stDownloadButton > button p,
.stButton > button [data-testid="stMarkdownContainer"], .stDownloadButton > button [data-testid="stMarkdownContainer"] {{ color: inherit !important; }}

/* inputs */
[data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"], .stTextArea textarea, .stNumberInput input,
[data-baseweb="base-input"] {{
  background: var(--w-surface) !important; border-color: var(--w-border) !important; color: var(--w-text) !important; border-radius: var(--w-radius-sm) !important;
}}
[data-baseweb="input"] input, [data-baseweb="select"] input, [data-baseweb="select"] div {{ color: var(--w-text) !important; }}
[data-baseweb="popover"] ul, [data-baseweb="menu"] {{ background: var(--w-surface) !important; }}
[data-baseweb="popover"] li {{ color: var(--w-text) !important; }}
[data-baseweb="tag"] {{ background: var(--w-surface-alt) !important; border: 1px solid var(--w-border); }}
[data-baseweb="tag"] span {{ color: var(--w-text) !important; }}
[data-testid="stSlider"] [role="slider"] {{ background: var(--w-accent) !important; border-color: var(--w-accent) !important; }}
[data-testid="stSliderThumbValue"], [data-testid="stSliderTickBarMin"], [data-testid="stSliderTickBarMax"] {{ color: var(--w-muted) !important; }}
[data-testid="stFileUploaderDropzone"] {{ background: var(--w-surface) !important; border: 1px dashed var(--w-border); }}

/* tabs, expanders, alerts, metrics */
[data-baseweb="tab-list"] {{ gap: {s['xs']}px; border-bottom: 1px solid var(--w-border); }}
button[data-baseweb="tab"] {{ background: transparent !important; border-radius: var(--w-radius-sm) var(--w-radius-sm) 0 0; }}
button[data-baseweb="tab"] p {{ font-weight: 600; color: var(--w-muted); }}
button[data-baseweb="tab"][aria-selected="true"] p {{ color: var(--w-accent); }}
[data-baseweb="tab-highlight"] {{ background: var(--w-accent) !important; }}
[data-testid="stExpander"] details {{ background: var(--w-surface); border: 1px solid var(--w-border) !important; border-radius: var(--w-radius) !important; }}
[data-testid="stExpander"] summary:hover {{ color: var(--w-accent); }}
[data-testid="stAlert"] {{ border-radius: var(--w-radius); }}
[data-testid="stMetric"] {{ background: var(--w-surface); border: 1px solid var(--w-border); border-radius: var(--w-radius); padding: {s['md']}px; box-shadow: var(--w-shadow); }}
[data-testid="stMetricValue"] {{ font-family: {HEADING_FONT}; color: var(--w-text); }}
[data-testid="stMetricLabel"] p {{ color: var(--w-muted) !important; text-transform: uppercase; font-size: .72rem; letter-spacing: .08em; }}
[data-testid="stProgress"] > div > div > div > div {{ background: var(--w-accent) !important; }}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{ border-radius: var(--w-radius); }}
[data-testid="stCode"] pre, .stCodeBlock pre {{ background: var(--w-surface-alt) !important; border-radius: var(--w-radius-sm); }}
[data-testid="stCode"] code {{ color: var(--w-text) !important; font-family: {MONO_FONT}; }}
[data-testid="stToolbar"] {{ right: {s['md']}px; }}

/* ---------- Warren components ---------- */
.w-wordmark {{ display:flex; align-items:center; gap:{s['md']}px; margin-bottom:{s['xs']}px; }}
.w-wordmark .w-icon {{ width:52px; height:52px; flex:0 0 52px; }}
.w-wordmark h1 {{ font-family:{HEADING_FONT} !important; font-size:3rem !important; line-height:1; margin:0 !important; padding:0 !important; color:var(--w-text) !important; }}
.w-tagline {{ font-family:{HEADING_FONT}; font-style:italic; color:var(--w-muted); font-size:1.05rem; margin:2px 0 {s['md']}px 68px; }}
.w-tagline small {{ font-family:{BODY_FONT}; font-style:normal; font-size:.7rem; opacity:.8; margin-left:6px; }}
.w-card {{ background:var(--w-surface); border:1px solid var(--w-border); border-radius:var(--w-radius); box-shadow:var(--w-shadow); padding:{s['md']}px {s['lg']}px; margin-bottom:{s['md']}px; }}
.w-card h4 {{ margin:0 0 {s['sm']}px 0 !important; font-size:1.1rem; }}
.w-banner {{ background:{p.banner_bg}; border:1px solid var(--w-border); border-left:4px solid var(--w-gold); border-radius:var(--w-radius); padding:{s['md']}px {s['lg']}px; margin:{s['sm']}px 0 {s['lg']}px 0; box-shadow:var(--w-shadow); }}
.w-banner .w-label {{ font-size:.68rem; letter-spacing:.14em; text-transform:uppercase; color:var(--w-gold); font-weight:700; }}
.w-banner blockquote {{ font-family:{HEADING_FONT}; font-size:1.3rem; margin:{s['xs']}px 0; border:none !important; padding:0 !important; color:var(--w-text) !important; opacity:1 !important; }}
[data-testid="stLogo"] {{ height:3.2rem !important; max-width:100%; }}
[data-testid="stSidebarHeader"] {{ padding-bottom:{s['sm']}px; }}
.w-banner .w-attr {{ color:var(--w-muted); font-size:.85rem; }}
.w-badge {{ display:inline-flex; align-items:center; gap:6px; padding:3px 10px; border-radius:999px; font-size:.78rem; font-weight:700; border:1.5px solid currentColor; white-space:nowrap; background:var(--w-surface); }}
.w-pill {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:.72rem; font-weight:600; background:var(--w-surface-alt); color:var(--w-muted); border:1px solid var(--w-border); }}
.w-kpi {{ background:var(--w-surface); border:1px solid var(--w-border); border-radius:var(--w-radius); box-shadow:var(--w-shadow); padding:{s['md']}px; height:100%; }}
.w-kpi .w-k {{ font-size:.7rem; text-transform:uppercase; letter-spacing:.1em; color:var(--w-muted); font-weight:600; }}
.w-kpi .w-v {{ font-family:{HEADING_FONT}; font-size:1.7rem; font-weight:700; color:var(--w-text); line-height:1.2; margin-top:2px; }}
.w-kpi .w-s {{ font-size:.78rem; color:var(--w-muted); }}
.w-table {{ width:100%; border-collapse:separate; border-spacing:0; font-size:.9rem; }}
.w-table th {{ text-align:left; font-size:.68rem; text-transform:uppercase; letter-spacing:.1em; color:var(--w-muted); font-weight:700; padding:{s['sm']}px {s['sm']}px; border-bottom:1px solid var(--w-border); position:sticky; top:0; background:var(--w-surface); z-index:1; }}
.w-table td {{ padding:{s['sm'] + 2}px {s['sm']}px; border-bottom:1px solid var(--w-border); color:var(--w-text); vertical-align:middle; }}
.w-table tr:last-child td {{ border-bottom:none; }}
.w-table tr:hover td {{ background:var(--w-surface-alt); }}
.w-table .num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.w-table .tk {{ font-weight:800; font-family:{HEADING_FONT}; font-size:1rem; }}
.w-table .co {{ color:var(--w-muted); font-size:.8rem; }}
.w-scroll {{ max-height:620px; overflow:auto; border-radius:var(--w-radius); }}
.w-rank {{ font-family:{HEADING_FONT}; font-weight:800; color:var(--w-gold); font-size:1.1rem; }}
.w-score {{ font-family:{HEADING_FONT}; font-weight:800; font-size:1.15rem; }}
.w-bar {{ position:relative; height:10px; background:var(--w-surface-alt); border-radius:999px; min-width:120px; border:1px solid var(--w-border); }}
.w-bar .fill {{ position:absolute; top:0; bottom:0; left:0; border-radius:999px; }}
.w-bar .mark {{ position:absolute; top:-4px; width:2px; height:16px; background:var(--w-text); }}
.w-mos {{ font-size:.92rem; color:var(--w-text); margin-top:5px; white-space:nowrap; }}
.w-mos b {{ font-size:1.05rem; font-weight:700; }}
.w-mos .sep {{ color:var(--w-muted); }}
.w-flag {{ padding:6px 0 6px 0; border-bottom:1px dashed var(--w-border); font-size:.92rem; }}
.w-flag:last-child {{ border-bottom:none; }}
.w-table tr:has(+ tr.w-why-row) td {{ border-bottom:none; padding-bottom:2px; }}
.w-table tr.w-why-row td {{ padding-top:0; font-size:.84rem; color:var(--w-text); font-style:italic; }}
.w-move {{ font-family:{BODY_FONT}; font-size:.68rem; font-weight:700; line-height:1; }}
.w-move.up {{ color:var(--w-good); }} .w-move.down {{ color:var(--w-bad); }}
.w-live {{ display:inline-block; font-size:.8rem; padding:4px 10px; border-radius:999px; border:1px solid var(--w-border); background:var(--w-surface); color:var(--w-text); }}
.w-live .dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:6px; vertical-align:middle; }}
.w-why-label {{ font-style:normal; font-size:.62rem; font-weight:700; letter-spacing:.12em; text-transform:uppercase; color:var(--w-gold); margin-right:6px; }}
.w-thesis {{ border-left:4px solid var(--w-gold); }}
.w-thesis-head {{ font-family:{HEADING_FONT}; font-size:1.2rem; font-weight:700; color:var(--w-text); }}
.w-thesis-vs {{ color:var(--w-muted); font-size:.88rem; margin-top:4px; }}
.w-bottom-line {{ background:var(--w-surface-alt); border-left:4px solid var(--w-accent); }}
.w-footer {{ margin-top:{s['xl']}px; padding-top:{s['md']}px; border-top:1px solid var(--w-border); color:var(--w-muted); font-size:.78rem; display:flex; justify-content:space-between; flex-wrap:wrap; gap:{s['sm']}px; }}
.w-empty {{ text-align:center; padding:{s['xl']}px {s['lg']}px; color:var(--w-muted); }}
.w-empty .big {{ font-size:2.6rem; }}
.w-empty h3 {{ color:var(--w-text) !important; }}
.w-loading {{ font-family:{HEADING_FONT}; font-style:italic; color:var(--w-muted); }}
.w-section-title {{ font-family:{HEADING_FONT}; font-size:1.35rem; font-weight:700; margin:{s['lg']}px 0 {s['sm']}px 0; color:var(--w-text); }}
.w-sub {{ color:var(--w-muted); font-size:.88rem; margin-top:-4px; margin-bottom:{s['md']}px; }}
.w-dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; margin-right:6px; vertical-align:middle; }}
@media (max-width: 1100px) {{
  .w-wordmark h1 {{ font-size:2.3rem !important; }}
  .w-tagline {{ margin-left:0; }}
  .w-table {{ font-size:.82rem; }}
  .w-hide-sm {{ display:none; }}
}}
</style>
"""


def plotly_layout(p: Palette) -> dict:
    return {
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": "Inter, system-ui, sans-serif", "color": p.text, "size": 12},
        "title": {"font": {"family": "Playfair Display, Georgia, serif", "size": 17, "color": p.text}},
        "colorway": list(p.chart),
        "margin": {"l": 10, "r": 10, "t": 46, "b": 40},
        "xaxis": {"gridcolor": p.border, "linecolor": p.border, "zerolinecolor": p.border, "tickfont": {"color": p.muted}},
        "yaxis": {"gridcolor": p.border, "linecolor": p.border, "zerolinecolor": p.border, "tickfont": {"color": p.muted}},
        "legend": {"orientation": "h", "yanchor": "top", "y": -0.12, "xanchor": "left", "x": 0, "font": {"color": p.muted},
                   "bgcolor": "rgba(0,0,0,0)"},
        "hoverlabel": {"bgcolor": p.surface, "bordercolor": p.border, "font": {"color": p.text, "family": "Inter"}},
    }


def streamlit_config_toml() -> str:
    def block(prefix: str, p: Palette) -> str:
        return (
            f"[{prefix}]\n"
            f'primaryColor = "{p.accent}"\nbackgroundColor = "{p.bg}"\nsecondaryBackgroundColor = "{p.surface_alt}"\n'
            f'textColor = "{p.text}"\nborderColor = "{p.border}"\nbaseRadius = "{RADIUS_SM}px"\n'
        )

    return (
        "# Generated by `python -m warren.ui.theme` from warren/ui/theme.py. Edit theme.py, not this file.\n"
        "[server]\nheadless = true\nrunOnSave = false\n\n[browser]\ngatherUsageStats = false\n\n"
        '[theme]\nbase = "light"\n' + block("theme", LIGHT).split("\n", 1)[1] + "\n"
        + block("theme.light", LIGHT) + "\n" + block("theme.dark", DARK)
    )


def palettes_dict() -> dict:
    return {"light": asdict(LIGHT), "dark": asdict(DARK)}


if __name__ == "__main__":
    path = PROJECT_ROOT / ".streamlit" / "config.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(streamlit_config_toml(), encoding="utf-8")
    print(f"Wrote {path}")
