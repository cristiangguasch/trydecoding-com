"""AI visibility dashboard (Streamlit). Start with:  uv run trydecoding dashboard

Opens the database read-only for one page draw and always closes it, even when Streamlit stops a draw
halfway (a click or reload), so the daily run and the judge can write while the dashboard is open.
"""
import runpy
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trydecoding import db  # noqa: E402

BRAND = Path(__file__).resolve().parent / "brand"
st.set_page_config(page_title="Decoding", page_icon=str(BRAND / "mark.png"), layout="wide")
st.logo(str(BRAND / "logo.svg"), size="large", icon_image=str(BRAND / "mark.svg"))
try:
    con = db.connect(read_only=True)
except Exception as e:  # noqa: BLE001
    st.error(f"Can't open the database ({e}). A run or the judge is writing to it; reload in a minute.")
    st.stop()
try:
    runpy.run_path(str(Path(__file__).with_name("page.py")), init_globals={"con": con})
finally:
    con.close()
