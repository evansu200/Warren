"""Generated SVG assets (colors come from theme.py)."""

from __future__ import annotations

from warren.config import PROJECT_ROOT
from warren.ui.theme import Palette

ASSET_DIR = PROJECT_ROOT / "data" / "ui_assets"


def logo_svg(p: Palette, with_text: bool = True) -> str:
    w = 250 if with_text else 64
    text = (f'<text x="72" y="44" font-family="Playfair Display, Georgia, \'Times New Roman\', serif" font-size="38" '
            f'font-weight="800" fill="{p.text}">Warren</text>') if with_text else ""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} 64" width="{w}" height="64">
  <path d="M10 30 V14 h6 v5 h5 v-5 h6 v5 h5 v-5 h6 v5 h5 v-5 h6 v16 z" fill="{p.gold}"/>
  <rect x="10" y="29" width="44" height="18" rx="1.5" fill="{p.accent}"/>
  <path d="M27 47 v-8 a5 5 0 0 1 10 0 v8 z" fill="{p.surface}"/>
  <rect x="15" y="34" width="4" height="5" rx="1" fill="{p.surface}" opacity=".85"/>
  <rect x="45" y="34" width="4" height="5" rx="1" fill="{p.surface}" opacity=".85"/>
  <path d="M4 52 q7 -4 14 0 t14 0 t14 0 t14 0" stroke="{p.ok}" stroke-width="3" fill="none" stroke-linecap="round"/>
  <path d="M4 58 q7 -4 14 0 t14 0 t14 0 t14 0" stroke="{p.ok}" stroke-width="3" fill="none" stroke-linecap="round" opacity=".6"/>
  {text}
</svg>"""


def logo_paths(p: Palette) -> tuple[str, str]:
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    full, icon = ASSET_DIR / f"logo-{p.name}.svg", ASSET_DIR / f"icon-{p.name}.svg"
    for path, svg in ((full, logo_svg(p, True)), (icon, logo_svg(p, False))):
        if not path.exists() or path.read_text(encoding="utf-8") != svg:
            path.write_text(svg, encoding="utf-8")
    return str(full), str(icon)
