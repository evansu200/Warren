"""Registry of st.Page objects so pages can link to each other."""

from __future__ import annotations

from typing import Any

import streamlit as st

PAGES: dict[str, Any] = {}


def go(url_path: str, **state: Any) -> None:
    for k, v in state.items():
        st.session_state[k] = v
    st.switch_page(PAGES[url_path])
