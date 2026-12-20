"""Dashboard page body, run by dashboard/app.py with a read-only `con`."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trydecoding import annotations, collector, config, db, metrics, report, segments  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ai_tabs  # noqa: E402
import insights  # noqa: E402
import docs  # noqa: E402
import anatomy  # noqa: E402
import impact  # noqa: E402
import theme  # noqa: E402


S = config.load()
OWN = S.own_brand
TIER_COLORS = theme.TIER_COLORS
OWN_COLOR, ORANGE, VIOLET = theme.OWN, theme.ORANGE, theme.VIOLET
GREY = theme.GREY
TIER_LABEL = {"championed": "Championed", "shortlisted": "Shortlisted", "neutral": "Neutral", "mixed": "Mixed",
              "discouraged": "Discouraged", "not_mentioned": "Not mentioned", "unscored": "Not scored yet"}

st.markdown("""<style>
[data-testid="stMetricValue"] {font-size: 1.35rem;}
[data-testid="stMetricLabel"] p {font-size: 0.8rem;}
/* Streamlit's top bar is empty here (toolbarMode = "minimal"), so collapse it: zero height and transparent, with
   overflow visible so the "open sidebar" button still shows when the sidebar is collapsed */
[data-testid="stHeader"] {background: transparent; height: 0; min-height: 0; overflow: visible;}
[data-testid="stExpandSidebarButton"] {position: fixed; top: 0.6rem; left: 0.6rem; z-index: 100001;}
.block-container {padding-top: 0.9rem; padding-left: clamp(1rem, 3vw, 2.5rem); padding-right: clamp(1rem, 3vw, 2.5rem);}
/* sidebar: logo, then navigation. The radios are drawn as a menu: no circles, the open page is filled in */
[data-testid="stSidebarHeader"] {height: auto; min-height: 0; padding-top: 1.1rem; padding-bottom: 0.6rem; margin-bottom: 0;}
[data-testid="stSidebarLogo"] {height: 2rem;}
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] {gap: 0.15rem;}
[data-testid="stSidebarUserContent"] [data-testid="stCaptionContainer"] {padding: 0.65rem 0.6rem 0; margin-bottom: 0;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] {gap: 1px; width: 100%;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] > div {width: 100%;}
[data-testid="stSidebarUserContent"] [data-testid="stRadio"], [data-testid="stSidebarUserContent"] [data-testid="stElementContainer"] {width: 100% !important;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label {width: 100%; margin: 0; padding: 0.28rem 0.6rem; border-radius: 0; cursor: pointer;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label > div > div:not([data-testid="stMarkdownContainer"]) {display: none;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label:hover {background: #dfe8dc;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label:has(input:checked) {background: #000;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label:has(input:checked) p {color: #fff; font-weight: 600;}
[data-testid="stSidebarUserContent"] [role="radiogroup"] label:has(input:focus-visible) {outline: 3px solid #19e76e; outline-offset: -3px;}
.small {color:#575d56; font-size:0.85rem}
/* sticky filter bar: Streamlit wraps the container in a same-height layout wrapper, so stick the wrapper */
[data-testid="stLayoutWrapper"]:has(> .st-key-hdr) {position: sticky; top: 0; z-index: 100000; isolation: isolate;
             background: #fff; padding: 0.15rem 0 0.3rem; border-bottom: 1px solid rgba(0, 0, 0, 0.12);}
.st-key-hdr {gap: 0.3rem;}
.st-key-hdr [data-testid="stHorizontalBlock"] {gap: 0.6rem;}
/* one-line labels: a wrapped "Group by" made the whole bar taller */
.st-key-hdr label p {font-size: 0.78rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.st-key-hdr [data-testid="stWidgetLabel"] {min-height: 1.1rem; margin-bottom: 0.1rem;}
.hdrline {color: #575d56; font-size: 0.8rem; line-height: 1.25rem; min-height: 1.25rem;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.st-key-hdr [data-testid="stMarkdownContainer"] p {margin-bottom: 0;}
/* Streamlit pulls markdown up by -1rem, which let the summary line hang over the bar's bottom border */
.st-key-hdr [data-testid="stMarkdownContainer"] {margin-bottom: 0 !important;}
/* filter dropdowns: the option list was only as wide as its narrow field, so topic names were cut off; let it grow
   to fit the longest option (up to the window) and wrap anything longer */
[data-testid="stMultiSelectDropdown"], [data-testid="stSelectboxDropdown"] {
    width: max-content !important; min-width: min(34rem, 95vw) !important; max-width: 95vw !important;}
[data-testid="stMultiSelectDropdown"] [role="option"], [data-testid="stSelectboxDropdown"] [role="option"] {
    white-space: normal !important; overflow: visible !important; text-overflow: clip !important; height: auto !important;}
[data-testid="stMultiSelectDropdown"] [role="option"] *, [data-testid="stSelectboxDropdown"] [role="option"] * {
    white-space: normal !important; overflow: visible !important; text-overflow: clip !important;}
/* selected topic tags show their whole name too */
.st-key-hdr [data-baseweb="tag"] {max-width: 100% !important;}
.st-key-hdr [data-baseweb="tag"] span {max-width: none !important;}
/* compact KPI cards */
.kpis {display: flex; gap: 0.5rem; flex-wrap: wrap; margin: 0.25rem 0 0.75rem; position: relative;}
.kpi {flex: 1 1 0; min-width: 118px; border: 1px solid rgba(0, 0, 0, 0.12); border-radius: 0;
      padding: 0.3rem 0.6rem 0.25rem;}
.kpi .l {font-size: 0.75rem; color: #575d56; white-space: nowrap;}
/* the tooltip hangs under the row, from the row's left or right edge, so it can never leave the page */
.kpi.has-tip {cursor: help;}
.kpi .tip {display: none; position: absolute; z-index: 1000; top: calc(100% - 2px); left: 0; width: max-content;
           max-width: min(360px, 100%); padding: 0.5rem 0.65rem; border-radius: 0; background: #000;
           color: #fff; font-size: 0.75rem; font-weight: 400; line-height: 1.4; white-space: normal;
           box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);}
.kpi:nth-last-child(-n+3):not(:nth-child(-n+2)) .tip {left: auto; right: 0;}
.kpi:hover .tip, .kpi:focus .tip, .kpi:focus-within .tip {display: block;}
/* Recommendation share card (Overview ①) */
.rcard {border: 1px solid rgba(0, 0, 0, 0.12); border-radius: 0; padding: 0.9rem 1.1rem; margin: 0.25rem 0 0.75rem;
        background: #fff;}
.rhead {display: flex; align-items: center; gap: 0.4rem; font-size: 1.02rem;}
.rq {position: relative; display: inline-flex; align-items: center; justify-content: center; width: 1rem; height: 1rem;
     border-radius: 50%; background: #a2ae9d; color: #fff; font-size: 0.68rem; font-weight: 700; cursor: help;}
.rq .tip {display: none; position: absolute; z-index: 1000; top: calc(100% + 6px); left: -0.5rem; width: 300px;
          padding: 0.5rem 0.65rem; border-radius: 0; background: #000; color: #fff; font-size: 0.75rem;
          font-weight: 400; line-height: 1.4; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);}
.rq:hover .tip, .rq:focus .tip {display: block;}
.rsub {font-size: 0.8rem; color: #575d56; margin: 0.15rem 0 0.8rem;}
/* the brand table's description folds behind a + button (native <details>, no script) */
.rmore {margin-bottom: 0.6rem;} .rmore summary {list-style: none; cursor: pointer; user-select: none;}
.rmore summary::-webkit-details-marker {display: none;} .rmore .rsub {margin-bottom: 0.2rem;}
.rplus {display: inline-flex; align-items: center; justify-content: center; width: 1.1rem; height: 1.1rem; border-radius: 50%;
        border: 1px solid #a2ae9d; color: #575d56; font-size: 0.8rem; line-height: 1;}
.rplus::after {content: "+";} .rmore[open] .rplus::after {content: "−";}
.rmore summary:hover .rplus {border-color: #575d56; color: #000;}
/* two columns: the summary card on the left, the brand table on the right */
.rwrap {display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr); gap: 0.75rem; margin: 0.25rem 0 0.75rem;}
.rwrap .rcard {margin: 0; display: flex; flex-direction: column;}
.rgrid {display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: 1fr auto; flex: 1;}
/* the brand list takes the summary card's height (height 0, stretched by the grid row) and scrolls inside it */
.rwrap .rcard.rlist {height: 0; min-height: 100%;}
.rscroll {position: relative; flex: 1; min-height: 0; overflow-y: auto; margin: 0 -0.4rem; padding: 0 0.4rem;}
.rscroll .rtable th {position: sticky; top: 0; z-index: 1; background: #fff;}
.rgrid > .rbig, .rgrid > .rright {align-self: center;}
.rgrid > .rright {padding-left: 1.1rem; border-left: 1px solid rgba(0, 0, 0, 0.1);}
.rgrid > .rmid {grid-column: 1 / -1; margin-top: 1.1rem; padding-top: 1rem; border-top: 1px solid rgba(0, 0, 0, 0.1);}
.rnum {font-size: 3.4rem; font-weight: 400; line-height: 1; letter-spacing: -0.02em;}
.rpct {font-size: 1.3rem; color: #575d56; margin-left: 0.2rem;}
.rchips {display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.6rem;}
.rchip {font-size: 0.72rem; color: #000; background: #d7face; padding: 0.1rem 0.55rem;}
.rdelta {font-size: 0.72rem; border-radius: 0; padding: 0.1rem 0.55rem; white-space: nowrap;}
.rdelta.up {color: #007a2b; background: #d7face;} .rdelta.down {color: #ac0eb2; background: #f4e7f2;}
.rdelta.flat {color: #575d56; background: #f1f5f0;}
.rrank .rdelta {font-size: 0.7rem; font-weight: 400; vertical-align: middle;}
.rlab {font-size: 0.82rem; font-weight: 600; margin-bottom: 0.55rem;}
.rbar {display: flex; height: 10px; border-radius: 0; overflow: hidden; background: #e3eae1;}
.rbar.sm {height: 7px;}
.rbar span {display: block; height: 100%;} .rbar span + span {margin-left: 1px;}
/* tier bar tooltip: every tier's share. Under the bar on the card; over the row in the scrolling table, so the
   scroll box can't cut it off */
.rbw {position: relative; padding: 0.3rem 0; margin: -0.3rem 0; cursor: default; outline: none;}
.rtip {display: none; position: absolute; z-index: 1000; top: calc(100% + 4px); left: 0; grid-template-columns: auto auto;
       gap: 0.2rem 1rem; padding: 0.45rem 0.65rem; border-radius: 0; background: #000; color: #fff;
       font-size: 0.72rem; line-height: 1.35; white-space: nowrap; box-shadow: 0 4px 14px rgba(0, 0, 0, 0.25);}
.rbw:hover .rtip, .rbw:focus .rtip {display: grid;}
.rtip span {display: flex; align-items: center;} .rtip b {font-weight: 600; margin-left: auto; padding-left: 0.5rem;}
.rtip i {display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 0.35rem; flex: none;}
.rtable .rtip {top: 50%; bottom: auto; left: auto; right: 0; transform: translateY(-50%); grid-template-columns: repeat(3, auto);
               gap: 0.05rem 0.9rem; padding: 0.3rem 0.6rem; font-size: 0.68rem;}
.rleg {display: flex; flex-wrap: wrap; gap: 0.25rem 0.8rem; margin-top: 0.6rem; font-size: 0.74rem; color: #575d56;}
.rleg i {display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 0.3rem;}
.rlink {display: inline-block; font-size: 0.76rem; color: #007a2b !important; margin-top: 0.75rem;
        text-decoration: none !important;} .rlink:hover {text-decoration: underline !important;}
.rrank {font-size: 1.7rem; font-weight: 450; line-height: 1.1;}
.rrank2 {font-size: 1.2rem; font-weight: 450; line-height: 1.1; margin-top: 0.55rem;}
.rwscore {margin-top: 0.9rem;} .rwscore .rlab {display: inline; margin-right: 0.35rem;}
.rwscore b {font-size: 1.4rem; font-weight: 450; margin-right: 0.35rem;}
.rtable td.rw {text-align: right; color: #000; white-space: nowrap;} .rtable th:nth-child(4) {text-align: right;}
.rsmall {font-size: 0.8rem; color: #575d56;}
.rtable {width: 100%; border-collapse: collapse; font-size: 0.82rem; border: 0 !important;}
.rtable th, .rtable td {border-left: 0 !important; border-right: 0 !important; border-top: 0 !important;}
.rtable th {text-align: left; font-weight: 600; font-size: 0.76rem; color: #000; padding: 0.35rem 0.4rem;
            border-bottom: 1px solid rgba(0, 0, 0, 0.12);}
.rtable th:last-child, .rtable td.rv {text-align: right;}
.rtable td {padding: 0.4rem; border-bottom: 1px solid rgba(0, 0, 0, 0.06); vertical-align: middle;}
.rtable tr.me td {background: #ecf6ea;}
.rtable td.rk {color: #6b7269; width: 1.6rem;} .rtable td.rb {width: 38%;}
.rtable td.rv {font-weight: 600; white-space: nowrap;} .rtable td.rv sup {font-weight: 400; color: #6b7269; margin-left: 0.15rem;}
.rbrand {display: flex; align-items: center; gap: 0.55rem;} .rbrand > div {min-width: 0;}
.rbrand small {display: flex; align-items: center; color: #6b7269; font-size: 0.72rem; white-space: nowrap; max-width: 15rem;}
.rbrand small .rpage {overflow: hidden; text-overflow: ellipsis; min-width: 0;}
.rav {display: inline-flex; align-items: center; justify-content: center; width: 1.7rem; height: 1.7rem; border-radius: 0;
      color: #fff; font-size: 0.66rem; font-weight: 700; flex: none;}
.rfav {width: 1.7rem; height: 1.7rem; border-radius: 0; object-fit: contain; flex: none;
        background: #fff; border: 1px solid rgba(0, 0, 0, 0.1); padding: 0.15rem; box-sizing: border-box;}
.rdocs {font-size: 0.62rem; color: #575d56; background: #e3eae1; border-radius: 0; padding: 0 0.3rem;
         margin-left: 0.25rem; text-transform: uppercase; flex: none; cursor: help; letter-spacing: 0.03em;}
.rdd {display: inline; flex: none;} .rdd summary {list-style: none; cursor: pointer; user-select: none;}
.rdd summary::-webkit-details-marker {display: none;} .rdd summary:hover, .rdd[open] summary {background: #e3eae1; color: #000;}
.rdpanel {position: absolute; left: 0.4rem; right: 0.4rem; z-index: 20; margin-top: 0.35rem; padding: 0.6rem 0.75rem;
          background: #fff; border: 1px solid rgba(0, 0, 0, 0.15); border-radius: 0;
          box-shadow: 0 6px 18px rgba(0, 0, 0, 0.12); white-space: normal; color: #000; font-size: 0.78rem;}
.rdhead {margin-bottom: 0.4rem;}
.rdrow {display: grid; grid-template-columns: 9.5rem 6.5rem 1fr 2.6rem; align-items: center; gap: 0.5rem; padding: 0.15rem 0;}
.rdrow b {text-align: right;} .rdrow b.rdfew {color: #6b7269; font-weight: 400; cursor: help;} .rdn {color: #6b7269;}
.rdpanel p {margin: 0.45rem 0 0; color: #575d56;} .rdpanel p.rdnote {font-size: 0.7rem; color: #6b7269;}
.rdpanel ul {margin: 0.35rem 0 0; padding-left: 1rem; color: #575d56; font-size: 0.72rem;} .rdpanel li {margin: 0;}
.ryou {font-size: 0.66rem; color: #000; background: #19e76e; border-radius: 0; padding: 0.05rem 0.4rem; margin-left: 0.3rem;}
@media (max-width: 1100px) {.rwrap {grid-template-columns: 1fr;} .rwrap .rcard.rlist {height: auto;}
                            .rscroll {max-height: 360px;}}
.kpi .v {font-size: 1.45rem; font-weight: 450; line-height: 1.35;}
.kpi .v small {font-size: 0.78rem; color: #6b7269; font-weight: 400;}
.kpi .d {font-size: 0.72rem;} .kpi .up {color: #007a2b;} .kpi .down {color: #ac0eb2;} .kpi .flat {color: #6b7269;}
/* charts, tables and form fields: square, like the rest */
.rhead b, .rlab {font-weight: 500;}
</style>""", unsafe_allow_html=True)


# `con` (read-only) is opened and always closed by dashboard/app.py, so writers are never locked out.
con = globals()["con"]

bounds = con.execute("SELECT min(run_date), max(run_date) FROM runs").fetchone()
if not bounds[0]:
    st.info("No data yet. Run `uv run trydecoding import-profound <file>` or `uv run trydecoding daily`.")
    st.stop()
change = db.get_meta(con, "tracking_change_date") if con.execute(
    "SELECT count(*) FROM information_schema.tables WHERE table_name='meta'").fetchone()[0] else None
if not change:
    change = S["tracking_change_date"] or None
first_dfs = con.execute("SELECT min(run_date) FROM runs WHERE source='dataforseo'").fetchone()[0]
change_date = pd.to_datetime(change or first_dfs) if (change or first_dfs) else None

# ---------------- navigation (sidebar) ----------------
# Sidebar sections: related tabs together (e.g. Competitors next to Competitor sentiment).
SECTIONS = {
    "Overview": ["Overview"],
    "Visibility": ["Trends", "Prompts & actions", "Tier ladder"],
    "Competition": ["Competitors", "Competitor sentiment"],
    "Your brand": ["Brand sentiment", "Positioning", "Accuracy"],
    "Sources": ["Citations", "Answer breakdown", "Fan-out queries"],
    "Demand & market": ["AI TAM", "AI Keywords", "Search Trends", "LLM Mentions"],
    "Impact": ["AI referrals (GA4)", "Agent readiness"],
    "Report": ["Report"],
    "Help": ["Documentation"],
}
PAGES = [x for v in SECTIONS.values() for x in v]
PAGE_ICON = {"Overview": "home", "Trends": "show_chart", "Prompts & actions": "checklist", "Tier ladder": "stairs",
             "Competitors": "groups", "Competitor sentiment": "compare_arrows", "Brand sentiment": "forum",
             "Positioning": "target", "Accuracy": "fact_check", "Citations": "link", "Answer breakdown": "donut_small",
             "Fan-out queries": "manage_search", "AI TAM": "public", "AI Keywords": "key", "Search Trends": "trending_up",
             "LLM Mentions": "record_voice_over", "AI referrals (GA4)": "conversion_path", "Agent readiness": "smart_toy",
             "Report": "description", "Documentation": "menu_book"}  # Material Symbols


def page_slug(page: str) -> str:
    """'Tier ladder' -> 'tier-ladder': the value of a ?page= link to that page."""
    return "-".join(re.findall(r"[a-z0-9]+", page.lower()))


# A link such as <a href="?page=tier-ladder" target="_self"> opens that page once; the parameter is then dropped so
# the sidebar keeps working. It reloads the app, so the header filters go back to their defaults.
_want = {page_slug(p): p for p in PAGES}.get(st.query_params.get("page", ""))
if _want:
    st.session_state["page"] = _want
if "page" in st.query_params:
    del st.query_params["page"]
if st.session_state.get("page") not in PAGES:
    st.session_state["page"] = PAGES[0]


def _go(sec: str) -> None:
    st.session_state["page"] = st.session_state[f"nav_{sec}"]


with st.sidebar:
    for sec, pages in SECTIONS.items():
        if pages != [sec]:  # a section that only holds its own page needs no heading
            st.caption(f"**{sec}**")
        cur = st.session_state["page"]
        st.session_state[f"nav_{sec}"] = cur if cur in pages else None  # one selection across all sections
        st.radio(sec, pages, key=f"nav_{sec}", label_visibility="collapsed", on_change=_go, args=(sec,),
                 format_func=lambda p: f":material/{PAGE_ICON[p]}: {p}")
    PAGE = st.session_state["page"]
    st.divider()
    src = con.execute("""SELECT source, min(run_date), max(run_date), count(*) FROM runs GROUP BY 1 ORDER BY 2""").fetchall()
    st.caption("**Data sources**")
    for s_, a_, b_, n_ in src:
        st.caption(f"{'Profound' if s_ == 'profound' else 'DataForSEO'}: {a_} → {b_} · {n_:,} answers")
    if change_date is not None:
        st.caption(f"Tracking changed on **{change_date.date()}**. Marked on every chart.")

if PAGE in ("Documentation", "LLM Mentions", "AI Keywords", "Search Trends", "Agent readiness"):  # own data: no filters
    st.subheader(PAGE)
    {"Documentation": lambda: docs.render(st, S, con), "LLM Mentions": lambda: ai_tabs.mentions(st, con),
     "AI Keywords": lambda: ai_tabs.keywords(st, con),
     "Search Trends": lambda: ai_tabs.search_trends(st, con), "Agent readiness": lambda: impact.agent_tab(st)}[PAGE]()
    st.stop()

# ---------------- filters (top row) ----------------
min_d, max_d = bounds
default_start = max(min_d, max_d - dt.timedelta(days=29))
metrics.apply_views(con)  # clean topics (config/topics.csv); branded prompts kept apart
regions = [r[0] for r in con.execute("SELECT DISTINCT region FROM runs ORDER BY 1").fetchall()]
_tc = con.execute("""SELECT DISTINCT category, topic FROM runs WHERE topic IS NOT NULL ORDER BY 1, 2""").fetchall()
topics = [t for _, t in _tc]
TOPIC_CAT = {t: c for c, t in _tc}

def preset_range(name: str, today: dt.date) -> tuple[dt.date, dt.date]:
    """Calendar presets, anchored on the latest day with data (today's run may not be collected yet)."""
    q0 = dt.date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    if name == "Last 7 days":
        return today - dt.timedelta(days=6), today
    if name == "Last 30 days":
        return today - dt.timedelta(days=29), today
    if name == "Last 90 days":
        return today - dt.timedelta(days=89), today
    if name == "This week":
        return today - dt.timedelta(days=today.weekday()), today
    if name == "This month":
        return today.replace(day=1), today
    if name == "Last month":
        e = today.replace(day=1) - dt.timedelta(days=1)
        return e.replace(day=1), e
    if name == "This quarter":
        return q0, today
    if name == "Last quarter":
        e = q0 - dt.timedelta(days=1)
        return dt.date(e.year, e.month - 2, 1), e
    if name == "This year":
        return dt.date(today.year, 1, 1), today
    if name == "Last year":
        return dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31)
    return default_start, today


def shift_year(d: dt.date, years: int = -1) -> dt.date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def pick_range(col, label, value, key, disabled=False):
    v = col.date_input(label, value, min_value=min(min_d, value[0]), max_value=max(max_d, value[1]),
                       key=key, disabled=disabled)
    return v if isinstance(v, tuple) and len(v) == 2 else value


PRESETS = ["Last 7 days", "Last 30 days", "Last 90 days", "This week", "This month", "Last month",
           "This quarter", "Last quarter", "This year", "Last year", "Custom"]
COMPARE = ["Previous period", "Same period last year", "Custom", "No comparison"]

# One sticky filter row: period, comparison, market, topic, names, grouping, run.
HDR = st.container(key="hdr")
with HDR:
    r = st.columns([1.45, 1.65, 1.3, 1.2, 1.7, 1.25, 0.85, 1.15], vertical_alignment="bottom")
    EXTRA = st.container()  # custom date pickers, only when a "Custom" period or comparison is chosen
    HDR_LINE = st.empty()   # the "period · market · topics …" summary line, filled in below
preset = r[0].selectbox("Period", PRESETS, index=1, key="preset")
cmp_mode = r[1].selectbox("Compare to", COMPARE, key="compare")
_custom = [x for x in (preset == "Custom" and "range", cmp_mode == "Custom" and "cmp") if x]
_ex = EXTRA.columns([1.6, 1.6, 4.0]) if _custom else None
if preset == "Custom":
    start, end = pick_range(_ex[0], "Dates", (default_start, max_d), key="range_custom")
else:
    start, end = preset_range(preset, max_d)
span = (end - start).days + 1
if cmp_mode == "Same period last year":
    c0, c1 = shift_year(start), shift_year(end)
else:
    c0, c1 = start - dt.timedelta(days=span), start - dt.timedelta(days=1)
if cmp_mode == "Custom":
    c0, c1 = pick_range(_ex[1 if preset == "Custom" else 0], "Compare dates", (c0, c1), key="cmp_custom")

TRACKED = [m["region"] for m in S["markets"] if m["region"] in regions]
region = r[2].multiselect("Market", regions, default=TRACKED if len(TRACKED) < len(regions) else [],
                           placeholder="All markets", key="region",
                           help="Defaults to the markets tracked now (config/settings.yaml). Clear it to include "
                                "history from markets you no longer track.")
topic = r[3].multiselect("Topic", topics, placeholder="All topics", key="topic",
                          format_func=lambda t: f"{TOPIC_CAT.get(t, '')} › {t}",
                          help="Clean topics from config/topics.csv, grouped by category. Prompts that name your "
                               "brand are not here: they're on the Brand sentiment tab.")
GOALS, PERSONAS = segments.goal_labels(), segments.persona_labels()
_g, _p = st.session_state.get("goal", []), st.session_state.get("persona", [])
with r[4].popover("Goal · persona: " + (("all" if not (_g or _p) else
                  ", ".join([GOALS.get(x, x).split(" (")[0] for x in _g] + [PERSONAS.get(x, x).split(" (")[0] for x in _p]))),
                  use_container_width=True):
    st.caption("Business goal and buyer persona of each prompt, from `config/goals.yaml`.")
    goal = st.multiselect("Business goal", list(GOALS), format_func=GOALS.get, placeholder="All goals", key="goal")
    persona = st.multiselect("Persona", list(PERSONAS), format_func=PERSONAS.get, placeholder="All personas",
                             key="persona")
GROUPS = metrics.name_groups()
_own = next((b for b in S.brands if b.own), None)
_checked = [g for g in GROUPS if st.session_state.get(f"name_{g}", True)]
with r[5].popover("Names: " + ("all" if len(_checked) == len(GROUPS) else
                                     (", ".join(_checked) if _checked else "none")), use_container_width=True):
    st.caption("An answer counts as naming you if it uses any checked name.")
    for g in GROUPS:
        st.checkbox(g, value=True, key=f"name_{g}", help=", ".join(_own.groups[g]))
    st.caption("Edit the names in config/brands.yaml, then run `uv run trydecoding tag-names`.")
names = [g for g in GROUPS if st.session_state.get(f"name_{g}", True)]
grain = r[6].selectbox("Group by", ["day", "week", "month"], index=0, key="grain")
metrics.apply_views(con, names, branded=PAGE == "Brand sentiment", competitor=PAGE == "Competitor sentiment")

F = dict(start=start, end=end, region=region, topic=topic, goal=goal, persona=persona)
PREV = None if cmp_mode == "No comparison" else dict(F, start=c0, end=c1)


# ---------------- run button (top right) ----------------
RUN_STATE = config.ROOT / "data" / "dashboard_run.json"
TRYDECODING_BIN = Path(sys.executable).parent / "trydecoding"


def run_status() -> dict | None:
    if not RUN_STATE.exists():
        return None
    st_ = json.loads(RUN_STATE.read_text())
    try:
        os.kill(st_["pid"], 0)
        # a finished child stays a zombie until reaped; reap it if it is ours
        if os.waitpid(st_["pid"], os.WNOHANG)[0] == st_["pid"]:
            raise ProcessLookupError
        st_["running"] = True
    except ChildProcessError:  # not our child (dashboard restarted): kill(0) said it is alive
        st_["running"] = True
    except (ProcessLookupError, PermissionError):
        st_["running"] = False
    return st_


def start_run(n_prompts: int | None, live: bool) -> None:
    log = config.ROOT / "data" / "logs" / f"run_{dt.datetime.now():%Y%m%d_%H%M%S}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    args = [str(TRYDECODING_BIN), "daily"] + (["--prompts", str(n_prompts)] if n_prompts else []) + (["--live"] if live else [])
    with open(log, "w") as fh:
        p = subprocess.Popen(args, cwd=config.ROOT, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
    what = "Test (10 prompts)" if n_prompts else "All prompts"
    RUN_STATE.write_text(json.dumps(dict(pid=p.pid, log=str(log), started=f"{dt.datetime.now():%Y-%m-%d %H:%M}",
                                         mode=f"{what} · {'live' if live else 'standard queue'}")))


with r[7].popover("Run", icon=":material/play_arrow:", use_container_width=True):
    rs = run_status()
    n_all = len(collector.planned_tasks(dt.date.today()))
    n_test = len(collector.planned_tasks(dt.date.today(), prompts=10))
    if rs and rs["running"]:
        st.markdown(f"**Running:** {rs['mode']} · started {rs['started']}")
    else:
        mode = st.radio("Mode", ["standard", "live"], key="run_mode", horizontal=True, format_func=lambda m: (
            "Standard queue" if m == "standard" else "Live"))
        live = mode == "live"
        price = collector.price_per_task(live=live)
        choice = st.radio("What to run", ["test", "all"], index=0, key="run_choice", format_func=lambda c: (
            f"Test: 10 prompts ({n_test} answers, ~${n_test * price:.2f})" if c == "test"
            else f"All {len(config.load_prompts())} prompts ({n_all:,} answers, ~${n_all * price:.2f})"))
        if live:
            st.caption(f"Live: each answer comes back in up to ~2 min, {S['dataforseo'].get('live_concurrency', 10)} "
                       f"at a time, then they're scored. ${price:.4f} per answer, about 3× the standard queue.")
        else:
            st.caption(f"Standard queue: posts today's tasks, waits for answers (up to ~45 min), then scores them. "
                       f"${price:.4f} per answer.")
        st.caption("Prompts already run today are skipped.")
        if st.button("Start run", type="primary", use_container_width=True):
            start_run(None if choice == "all" else 10, live)  # anything unclear runs the small test
            st.rerun()
    if rs:
        if not rs["running"]:
            st.markdown(f"**Last run:** {rs['mode']} · started {rs['started']} · finished")
        tail = Path(rs["log"]).read_text()[-1500:] if Path(rs["log"]).exists() else ""
        st.code(tail or "(no output yet)", language=None)
        st.button("Refresh", key="run_refresh")


def change_rule(y_title: str | None = None):
    if change_date is None or not (pd.Timestamp(start) <= change_date <= pd.Timestamp(end)):
        return None
    late = (change_date - pd.Timestamp(start)) > 0.6 * (pd.Timestamp(end) - pd.Timestamp(start))
    d = pd.DataFrame({"date": [change_date], "label": ["Switched to DataForSEO →" if not late else "Switched to DataForSEO ⇢"]})
    rule = alt.Chart(d).mark_rule(strokeDash=[4, 4], color=theme.SOFT, strokeWidth=1.5).encode(x="date:T")
    text = alt.Chart(d).mark_text(align="right" if late else "left", dx=-5 if late else 5, dy=-6, color=theme.SOFT,
                                  fontSize=11).encode(
        x="date:T", y=alt.value(8), text="label")
    return rule + text


def annot_rule():
    """Manual annotations (config/annotations.csv) inside the selected period: violet dotted rules with a hover."""
    a = annotations.load()
    if a.empty:
        return None
    a = a[(a["date"] >= pd.Timestamp(start)) & (a["date"] <= pd.Timestamp(end))]
    if a.empty:
        return None
    a = a.fillna("")
    base = alt.Chart(a).encode(x="date:T", tooltip=[alt.Tooltip("date:T", title="Date"), alt.Tooltip("label:N", title="Annotation"),
                                                    alt.Tooltip("kind:N", title="Kind"), alt.Tooltip("note:N", title="Note"),
                                                    alt.Tooltip("url:N", title="URL")])
    return (base.mark_rule(color=VIOLET, strokeDash=[2, 3], strokeWidth=2)
            + base.mark_point(shape="triangle-down", filled=True, size=90, color=VIOLET).encode(y=alt.value(4)))


def layered(ch):
    """A chart with the tracking-change rule and the manual annotations on top."""
    for extra in (change_rule(), annot_rule()):
        if extra is not None:
            ch = ch + extra
    return ch


def annotations_editor(key: str = "annot") -> None:
    with st.expander(f"Annotations ({len(annotations.load())}) · mark page launches, refreshes and campaigns on the charts"):
        st.caption("Add a row per change: date, a short label, the kind and the URL. They show as violet dotted lines "
                   "on the trend charts (hover for the note). Saved to `config/annotations.csv`.")
        ed = st.data_editor(annotations.load(), num_rows="dynamic", hide_index=True, use_container_width=True,
                            key=f"{key}_editor", column_config={
                                "date": st.column_config.DateColumn("Date", required=True),
                                "label": st.column_config.TextColumn("Label", required=True, width="medium"),
                                "kind": st.column_config.SelectboxColumn("Kind", options=annotations.KINDS),
                                "note": st.column_config.TextColumn("Note", width="large"),
                                "url": st.column_config.LinkColumn("URL", width="medium")})
        if st.button("Save annotations", key=f"{key}_save", type="primary"):
            n = annotations.save(ed)
            st.success(f"Saved {n} annotations.")
            st.rerun()


def pct(v):
    return "–" if v is None or pd.isna(v) else f"{v * 100:.1f}%"


def delta(cur, prev, points=True, invert=False):
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev):
        return None
    d = (cur - prev) * (100 if points else 1)
    return f"{d:+.1f}{' pts' if points else ''}"


def kpi_row(items: list[dict]) -> None:
    """Compact KPI cards: label, value, an optional grey bracketed value, the change vs the comparison period."""
    from html import escape
    cells = []
    for it in items:
        d, cls = it.get("delta"), "flat"
        if d:
            up = not d.startswith("-") and d.lstrip("+").strip("0. pts") != ""
            down = d.startswith("-")
            good = (up and not it.get("inverse")) or (down and it.get("inverse"))
            cls = "flat" if not (up or down) else ("up" if good else "down")
            d = ("▲ " if up else "▼ " if down else "") + d.lstrip("+-")
        sub = f" <small>({escape(str(it['sub']))})</small>" if it.get("sub") else ""
        tip = f"<div class='tip' role='tooltip'>{escape(it['help'])}</div>" if it.get("help") else ""
        cells.append(f"<div class='kpi{' has-tip' if tip else ''}'{' tabindex=\"0\"' if tip else ''}>"
                     f"<div class='l'>{escape(it['label'])}{' ⓘ' if tip else ''}</div>"
                     f"<div class='v'>{escape(str(it['value']))}{sub}</div>"
                     f"<div class='d {cls}'>{escape(d) if d else '&nbsp;'}</div>{tip}</div>")
    st.markdown(f"<div class='kpis'>{''.join(cells)}</div>", unsafe_allow_html=True)


# ---------------- header & KPIs ----------------
HDR_LINE.markdown(f"<div class='hdrline'>{start} → {end} · {', '.join(region) or 'all markets'} · "
            f"{len(topic) or 'all'} topics · "
            f"{'' if not (goal or persona) else ', '.join([GOALS[x] for x in goal] + [PERSONAS[x] for x in persona]) + ' · '}"
            f"{'all your names' if set(names) >= set(GROUPS) else ('names: ' + ', '.join(names) if names else 'no names')} · "
            f"{'no comparison' if PREV is None else f'compared with {c0} → {c1}'}</div>", unsafe_allow_html=True)

if PAGE in ("Brand sentiment", "Competitor sentiment", "AI TAM", "Overview", "Positioning",
            "AI referrals (GA4)", "Report"):  # own KPIs; the visibility KPI row doesn't apply
    st.subheader(PAGE)
    if PAGE == "Brand sentiment":
        insights.sentiment(st, con, F)
        st.caption("The positioning audit moved to **Positioning**.")
    elif PAGE == "Positioning":
        t_time, t_audit = st.tabs(["Over time", "Positioning audit"])
        with t_time:
            impact.positioning_trend(st, con, F)
        with t_audit:
            insights.positioning_audit(st, con, F)
    elif PAGE == "Overview":
        impact.overview(st, con, F, PREV, grain, kpi_row, layered)
        annotations_editor("overview")
    elif PAGE == "AI referrals (GA4)":
        impact.ga4_tab(st, con, F, kpi_row)
    elif PAGE == "Report":
        st.caption("A markdown report of insights, data and recommendations for the period, comparison, markets, "
                   "topics and goals chosen in the bar above. Pick **Custom** under Period for any date range.")
        sig = (str(F["start"]), str(F["end"]), tuple(region), tuple(topic), tuple(goal), tuple(persona), tuple(names),
               None if PREV is None else (str(c0), str(c1)))
        clicked = st.button("Generate report", type="primary")
        if clicked or st.session_state.get("report_sig") == sig:
            if clicked or st.session_state.get("report_sig") != sig:  # a click always rebuilds
                with st.spinner("Building report…"):
                    st.session_state["report_md"] = report.build(con, F, PREV)
                st.session_state["report_sig"] = sig
            md = st.session_state["report_md"]
            st.download_button("⬇ Download .md", md, file_name=f"ai-visibility-report_{start}_{end}.md",
                               mime="text/markdown")
            st.divider()
            st.markdown(md)
        else:
            st.info("Choose the period above, then click **Generate report**.")
    else:
        {"Competitor sentiment": insights.competitor_sentiment, "AI TAM": insights.ai_tam}[PAGE](st, con, F)
    st.stop()

k = metrics.kpis(con, F)
kp = metrics.kpis(con, PREV) if PREV else {key: None for key in k}
kpi_row([
    dict(label="Visibility", value=pct(k["visibility"]), delta=delta(k["visibility"], kp["visibility"]),
         help="Share of answers that name you (Profound's Visibility Score)"),
    dict(label="Share of voice", value=pct(k["share_of_voice"]), sub=pct(k["share_of_voice_same"]),
         delta=delta(k["share_of_voice"], kp["share_of_voice"]),
         help="Your mentions / all brand mentions, using each source's own brand list (Profound's tracked brands; "
              "DataForSEO's brand entities). In brackets: the same, counting only brands.yaml brands found in the "
              "answer text the same way for both sources, so Profound and DataForSEO compare fairly. The change is "
              "for the first number."),
    dict(label="Avg. position", value="–" if not k["avg_position"] else f"#{k['avg_position']:.1f}",
         sub=f"#{k['avg_position_same']:.1f}" if k.get("avg_position_same") else None,
         delta=delta(k["avg_position"], kp["avg_position"], points=False), inverse=True,
         help="Where you're named among brands (1 = first), using each source's own brand list. Lower is better. "
              "In brackets: the same, counting only brands.yaml brands found in the answer text the same way for "
              "both sources. The change is for the first number."),
    dict(label="Citation share", value=pct(k["citation_share"]), delta=delta(k["citation_share"], kp["citation_share"]),
         help="Citations pointing to your domains / all citations"),
    dict(label="Positive share", value=pct(k["positive_share"]), delta=delta(k["positive_share"], kp["positive_share"]),
         help="Championed + Shortlisted, of scored answers"),
    dict(label="Negative share", value=pct(k["negative_share"]), delta=delta(k["negative_share"], kp["negative_share"]),
         inverse=True, help="Mixed + Discouraged, of scored answers"),
    dict(label="Accuracy", value=pct(k["accuracy"]),
         help=f"Correct claims about you, of {k['claims_checked'] or 0} checked"),
])

st.subheader(PAGE)

def show_answer(r):
    """Answer detail for one prompts_table row."""
    pos = "" if pd.isna(r["position"]) else f"#{int(r['position'])}"
    txt = lambda k: r[k] if isinstance(r[k], str) else ""  # noqa: E731 - NaN/None -> ""
    act = r['action'] if txt("action") else "Not analysed yet"
    st.divider()
    st.subheader(r["prompt"])
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Tier", TIER_LABEL.get(r["tier"], r["tier"]))
    m2.metric("Position", pos or "Not named")
    m3.metric("Market", r["region"])
    m4.metric("Source", "DataForSEO" if r["source"] == "dataforseo" else "Profound")
    if txt("said"):
        st.markdown(f"> “{r['said']}”" + ("" if txt("quote") else "  \n<span class='small'>What ChatGPT said about its "
                                         "top pick (you're not named or not scored yet)</span>"), unsafe_allow_html=True)
    st.markdown(f"**Action:** {act}" + (f": {r['detail']}" if txt("detail") else ""))
    if "target_url" in r and isinstance(r["target_url"], str):
        st.markdown(f"**Where:** {r['target_how']} → [{r['target_url']}]({r['target_url']})")
    ment = list(r["mentions"]) if r["mentions"] is not None else []
    st.markdown("**Brands named, in order:** " + (" → ".join(
        f"**{x}**" if x == OWN else x for x in ment) or "none"))
    unt = list(r["untracked"]) if "untracked" in r and r["untracked"] is not None else []
    if unt:
        st.markdown("**Other brands named (not tracked in brands.yaml):** " + ", ".join(unt))
    fo = list(r["fanout"]) if r["fanout"] is not None else []
    if fo:
        st.markdown("**Fan-out queries:** " + " · ".join(f"`{x}`" for x in fo))
    cc1, cc2 = st.columns([3, 2])
    with cc1:
        st.markdown("**Answer**")
        st.container(height=420).markdown(r["response"] or "_(empty)_")
    with cc2:
        st.markdown("**Citations**")
        st.dataframe(metrics.run_citations(con, r["run_id"]), hide_index=True, use_container_width=True,
                     column_config={"yours": st.column_config.CheckboxColumn("Yours"),
                                    "url": st.column_config.LinkColumn("URL")}, height=420)


# ---------------- Trends ----------------
if PAGE == "Trends":
    d = metrics.daily(con, F, grain)
    if d.empty:
        st.info("No answers in this range.")
    else:
        d["date"] = pd.to_datetime(d["date"])
        d["period"] = "Selected"
        if PREV is not None:
            dp = metrics.daily(con, PREV, grain)
            if not dp.empty:
                # Shift the comparison onto the selected dates so the two lines sit on top of each other.
                dp["date"] = pd.to_datetime(dp["date"]) + (pd.Timestamp(start) - pd.Timestamp(c0))
                dp["period"] = "Comparison"
                d = pd.concat([d, dp], ignore_index=True)
        periods = list(dict.fromkeys(d["period"]))
        st.caption(f"Solid green = selected period. Grey dashed = comparison period ({c0} → {c1}), shifted onto the same dates."
                   if len(periods) > 1 else "")
        left, right = st.columns(2)
        for col, (field, title) in zip([left, right, left, right], [
                ("visibility", "Visibility"), ("share_of_voice", "Share of voice"),
                ("citation_share", "Citation share"), ("avg_position", "Average position (lower is better)")]):
            is_pos = field == "avg_position"
            base = alt.Chart(d).encode(
                x=alt.X("date:T", title=None),
                y=alt.Y(f"{field}:Q", title=None, axis=alt.Axis(format="" if is_pos else "%", grid=True),
                        scale=alt.Scale(reverse=True, zero=False) if is_pos else alt.Scale(zero=True)),
                tooltip=[alt.Tooltip("date:T", title=grain.capitalize()),
                         alt.Tooltip(f"{field}:Q", title=title, format=".2f" if is_pos else ".1%"),
                         alt.Tooltip("answers:Q", title="Answers"), alt.Tooltip("source:N", title="Source"),
                         alt.Tooltip("period:N", title="Period")])
            pscale = alt.Scale(domain=periods, range=[OWN_COLOR, GREY][:len(periods)])
            ch = base.mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=40)).encode(
                color=alt.Color("period:N", scale=pscale, legend=alt.Legend(orient="top", title=None)
                                if len(periods) > 1 else None),
                strokeDash=alt.StrokeDash("period:N", scale=alt.Scale(domain=periods, range=[[1, 0], [5, 4]][:len(periods)]),
                                          legend=None))
            # The second, same-list measure is drawn only when it differs: with one source the two are identical.
            two = (field in ("share_of_voice", "avg_position")
                   and (d[field] - d[f"{field}_same"]).abs().max() > 1e-6)
            if two:
                # Two measures (colour) x selected/comparison period (dash).
                SOV_AS, SOV_SAME = "As shown (each source's brand list)", "Same brand list for both"
                ld = d.melt(id_vars=["date", "period", "answers", "source"],
                            value_vars=[field, f"{field}_same"], var_name="m", value_name="v")
                ld["measure"] = ld["m"].map({field: SOV_AS, f"{field}_same": SOV_SAME})
                ld["series"] = ld["measure"] + ld["period"].map(lambda x: "" if x == "Selected" else " · comparison")
                ch = alt.Chart(ld).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=40)).encode(
                    x=alt.X("date:T", title=None),
                    y=alt.Y("v:Q", title=None, axis=alt.Axis(format="" if is_pos else "%", grid=True),
                            scale=alt.Scale(reverse=True, zero=False) if is_pos else alt.Scale(zero=True)),
                    color=alt.Color("measure:N", scale=alt.Scale(domain=[SOV_AS, SOV_SAME], range=[OWN_COLOR, ORANGE]),
                                    legend=alt.Legend(orient="top", title=None, labelLimit=260)),
                    strokeDash=alt.StrokeDash("period:N", scale=alt.Scale(
                        domain=periods, range=[[1, 0], [5, 4]][:len(periods)]), legend=None),
                    opacity=alt.condition(alt.datum.period == "Selected", alt.value(1), alt.value(0.45)),
                    detail="series:N",
                    tooltip=[alt.Tooltip("date:T", title=grain.capitalize()), alt.Tooltip("measure:N", title="Measure"),
                             alt.Tooltip("v:Q", title="Position" if is_pos else "Share of voice",
                                         format=".2f" if is_pos else ".1%"),
                             alt.Tooltip("answers:Q", title="Answers"), alt.Tooltip("source:N", title="Source"),
                             alt.Tooltip("period:N", title="Period")])
            col.markdown(f"**{title}**")
            col.altair_chart(layered(ch), use_container_width=True)
            if two and len(periods) > 1:
                col.caption("Dashed, faded = comparison period.")

        st.markdown("**Recommendation tier over time** · how ChatGPT frames you, from Championed to Not mentioned")
        t = metrics.tiers(con, F, by_date=True)
        if not t.empty:
            t["date"] = pd.to_datetime(t["date"])
            if grain != "day":
                t["date"] = t["date"].dt.to_period("W" if grain == "week" else "M").dt.start_time
                t = t.groupby(["date", "tier"], as_index=False)["n"].sum()
            t["share"] = t["n"] / t.groupby("date")["n"].transform("sum")
            t["label"] = t["tier"].map(TIER_LABEL)
            order = [TIER_LABEL[x] for x in metrics.TIER_ORDER]
            bars = alt.Chart(t).mark_bar(stroke="white", strokeWidth=1).encode(
                x=alt.X("date:T", title=None),
                y=alt.Y("share:Q", stack="normalize", axis=alt.Axis(format="%"), title=None),
                color=alt.Color("label:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                                scale=alt.Scale(domain=order, range=[TIER_COLORS[x] for x in metrics.TIER_ORDER])),
                order=alt.Order("tier_rank:Q"),
                tooltip=[alt.Tooltip("date:T"), alt.Tooltip("label:N", title="Tier"),
                         alt.Tooltip("n:Q", title="Answers"), alt.Tooltip("share:Q", format=".1%")],
            ).transform_calculate(tier_rank=f"indexof({order}, datum.label)")
            st.altair_chart(layered(bars), use_container_width=True)
            st.caption("'Not scored yet' = you're named but the local judge hasn't graded the answer "
                       "(Profound history before the last 7 days, over the judge budget, or the judge not set up).")
        with st.expander("Table view"):
            st.dataframe(d, hide_index=True, use_container_width=True)
    annotations_editor("trends")

# ---------------- Prompts & actions ----------------
if PAGE == "Prompts & actions":
    p = metrics.prompts_table(con, F)
    if p.empty:
        st.info("No prompts in this range.")
    else:
        from trydecoding import site as _site
        p = _site.targets(con, p)
        from trydecoding import reasons as _reasons, why_label as _why
        p = _reasons.add(p, _why.latest(con))
        a1, a2 = st.columns([2, 3])
        with a1:
            st.markdown("**What to do next** · latest answer per prompt and market")
            ac = p.groupby("action", dropna=False).size().reset_index(name="prompts").sort_values("prompts", ascending=False)
            ac["action"] = ac["action"].fillna("Not analysed")
            st.altair_chart(alt.Chart(ac).mark_bar(color=OWN_COLOR, cornerRadiusEnd=0).encode(
                x=alt.X("prompts:Q", title=None), y=alt.Y("action:N", sort="-x", title=None),
                tooltip=["action", "prompts"]), use_container_width=True)
        with a2:
            st.markdown("**Tier ladder** · latest answer per prompt and market")
            tl = p.groupby("tier").size().reindex(metrics.TIER_ORDER).dropna().reset_index(name="prompts")
            tl["label"] = tl["tier"].map(TIER_LABEL)
            st.altair_chart(alt.Chart(tl).mark_bar(cornerRadiusEnd=0).encode(
                x=alt.X("prompts:Q", title=None),
                y=alt.Y("label:N", sort=[TIER_LABEL[x] for x in metrics.TIER_ORDER], title=None),
                color=alt.Color("tier:N", legend=None, scale=alt.Scale(
                    domain=list(TIER_COLORS), range=list(TIER_COLORS.values()))),
                tooltip=["label", "prompts"]), use_container_width=True)

        f1, f2, f3 = st.columns(3)
        show_tier = f1.multiselect("Tier", [TIER_LABEL[x] for x in metrics.TIER_ORDER], placeholder="All tiers")
        show_action = f2.multiselect("Action", sorted(p["action"].dropna().unique()), placeholder="All actions")
        q = f3.text_input("Search prompts", placeholder="e.g. alternatives")
        v = p.copy()
        v["Tier"] = v["tier"].map(TIER_LABEL)
        if show_tier:
            v = v[v["Tier"].isin(show_tier)]
        if show_action:
            v = v[v["action"].isin(show_action)]
        if q:
            v = v[v["prompt"].str.contains(q, case=False, na=False)]
        v = v.sort_values(["priority", "visibility_period"], ascending=[True, True])
        v["Action"] = v["action"].map(lambda x: x or "")
        v["Position"] = v["position"].map(lambda x: "" if pd.isna(x) else f"#{int(x)}")
        table = v[["Action", "Tier", "why_label", "Position", "visibility_period", "prompt", "target_how", "target_url",
                   "outreach",
                   "said", "brands", "topic", "region", "run_date", "detail"]]
        st.caption(f"{len(v):,} prompt × market rows · sorted by priority · click a row to see the answer")
        sel = st.dataframe(
            table, hide_index=True, use_container_width=True, height=420, on_select="rerun", selection_mode="single-row",
            column_config={
                "visibility_period": st.column_config.ProgressColumn("Visibility (period)", format="percent",
                                                                     min_value=0, max_value=1),
                "prompt": st.column_config.TextColumn("Prompt", width="large"),
                "detail": st.column_config.TextColumn("Why / what", width="large"),
                "said": st.column_config.TextColumn("What ChatGPT said", width="large",
                                                    help="The judge's quote about you; if you're not named, what "
                                                         "ChatGPT said about its top pick"),
                "brands": st.column_config.TextColumn("Brands named", width="medium",
                                                      help="Competitors and other brands, in order"),
                "target_how": st.column_config.TextColumn("Target", width="small",
                                                          help="Your page ChatGPT cited in this answer, else your "
                                                               "closest page, else a suggested new URL"),
                "target_url": st.column_config.LinkColumn("URL to work on", width="medium"),
                "outreach": st.column_config.ListColumn("Third-party pages it leaned on", width="medium"),
                "run_date": st.column_config.DateColumn("Last run"), "topic": "Topic", "region": "Market",
                "why_label": st.column_config.TextColumn("Why not named", width="small",
                                                         help="What the answer names instead (Tier ladder › Why not "
                                                              "mentioned)")})
        rows = sel.selection.rows if sel and sel.selection else []
        if rows:
            show_answer(v.iloc[rows[0]])

# ---------------- Tier ladder ----------------
TIER_MEANING = {
    "championed": ("Named as the top pick or the best fit", "Protect: keep the cited pages fresh"),
    "shortlisted": ("In the list of good options, not the top pick", "Compete: give a reason to pick you first"),
    "neutral": ("Mentioned, with no recommendation", "Give a reason: clear use cases and proof"),
    "mixed": ("Recommended with caveats or concerns", "Refresh: fix the pages behind the caveats"),
    "discouraged": ("Advised against, or framed negatively", "Fix framing: correct the sources"),
    "not_mentioned": ("Not in the answer at all", "Create or Outreach: get into the cited sources"),
    "unscored": ("Named, but the judge hasn't graded it yet", "Run the judge: uv run trydecoding analyze"),
}
REASON_COLORS = {"direct_rival": "#d64545", "default_choice": "#e8a33d", "other_category": "#8e6bd8",
                 "tools_only": "#9c9c9c", "no_brand": "#cfcfcf"}


def why_not_mentioned(p: pd.DataFrame) -> None:
    """Not-mentioned answers by reason (config/not_mentioned.yaml): who is named instead, and the prompt's intent."""
    from trydecoding import judge, reasons, why_label
    nm = reasons.add(p[p["tier"] == "not_mentioned"], why_label.latest(con))
    st.markdown("#### Why not mentioned")
    if nm.empty:
        st.caption("Every latest answer names you.")
        return
    nj = int((nm["why_source"] == "judge").sum())
    j1, j2 = st.columns([4, 1.3])
    j1.caption(f"**{nj:,} of {len(nm):,}** answers labelled by the judge (it reads what each answer recommends); "
               f"the rest by the free rules." if nj else
               "Labelled by the free rules. Run the judge to label what each answer actually recommends.")
    todo = len(nm) - nj
    with j2.popover("Label with judge", disabled=todo == 0):
        st.write(f"{todo:,} not-mentioned answers without a judge label.")
        st.caption(f"About ${todo * why_label.COST_PER_ANSWER:.2f} with {judge.model_name()} (Claude Code), a few "
                   "minutes. Each answer is labelled once.")
        if st.button("Run judge labelling", type="primary", key="why_run"):
            log = config.ROOT / "data" / "logs" / f"why_label_{dt.datetime.now():%Y%m%d-%H%M%S}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "w") as fh:
                subprocess.Popen([sys.executable, "-m", "trydecoding.cli", "why-label"], cwd=config.ROOT, stdout=fh,
                                 stderr=subprocess.STDOUT, start_new_session=True)
            st.success(f"Started. Reload in a few minutes. Log: `{log.relative_to(config.ROOT)}`")
    st.caption("The latest not-mentioned answer per prompt × market, sorted by what it names instead (free rules in "
               "`config/not_mentioned.yaml`). *Commercial* = the prompt asks for options, a comparison or a "
               "recommendation; the rest is *informational*. A cloud provider named only as a place to deploy still "
               "counts as a default choice.")
    ri = reasons.info()
    lab = dict(zip(ri["id"], ri["label"]))
    n = len(nm)
    share = nm["why"].value_counts() / n
    kpi_row([dict(label="Not mentioned", value=f"{n:,}", sub=f"of {len(p):,}"),
             dict(label="Direct rival named", value=f"{share.get('direct_rival', 0):.0%}",
                  help="A competitor of your kind is recommended instead (not_mentioned.yaml)"),
             dict(label="Default choice named", value=f"{share.get('default_choice', 0):.0%}",
                  help="The usual incumbent pick (not_mentioned.yaml)"),
             dict(label="Off-category", value=f"{share.reindex(['other_category', 'tools_only', 'no_brand']).fillna(0).sum():.0%}",
                  help="Another kind of product, only unrelated tools, or no brand at all: the prompt may be "
                       "off-category or too generic"),
             dict(label="Commercial prompts", value=f"{(nm['intent'] == 'commercial').mean():.0%}",
                  help="Share of the not-mentioned prompts that ask for options or a recommendation")]
            + ([dict(label="You'd fit", value=f"{nm.loc[nm['why_source'] == 'judge', 'fits_you'].astype(bool).mean():.0%}",
                     sub=f"of {nj:,} judged", help="Judge: your product would be a reasonable answer to the prompt. "
                     "The rest are off-category or too generic for any vendor in your category")] if nj else []))
    g = nm.groupby(["why", "intent"]).size().reset_index(name="answers")
    g["Reason"] = g["why"].map(lab)
    order = [lab[i] for i in ri["id"]]
    c1, c2 = st.columns([2, 3])
    with c1:
        st.altair_chart(alt.Chart(g).mark_bar(cornerRadiusEnd=3, stroke="white", strokeWidth=1).encode(
            y=alt.Y("Reason:N", sort=order, title=None, axis=alt.Axis(labelOverlap=False, labelLimit=170)),
            x=alt.X("answers:Q", title=None),
            color=alt.Color("intent:N", title=None, legend=alt.Legend(orient="top"),
                            scale=alt.Scale(domain=["commercial", "informational"], range=[OWN_COLOR, theme.GREY_LIGHT])),
            tooltip=["Reason", "intent", "answers"]).properties(height=200), use_container_width=True)
    with c2:
        tb = nm.groupby("why").agg(answers=("prompt", "size"),
                                   commercial=("intent", lambda s: int((s == "commercial").sum()))).reset_index()
        top = nm.explode("why_brands").dropna(subset=["why_brands"]).groupby("why")["why_brands"].agg(
            lambda s: ", ".join(f"{b} {c}" for b, c in s.value_counts().head(4).items()))
        tb["named"] = tb["why"].map(top).fillna("")
        tb = tb.merge(ri, left_on="why", right_on="id").set_index("why").reindex(ri["id"]).dropna(subset=["label"])
        tb["share"] = tb["answers"] / n
        st.dataframe(tb[["label", "answers", "share", "commercial", "named", "todo"]], hide_index=True,
                     use_container_width=True, column_config={
                         "label": "Reason", "answers": "Answers", "share": st.column_config.NumberColumn("Share", format="percent"),
                         "commercial": st.column_config.NumberColumn("Commercial", help="Of these, prompts with commercial intent"),
                         "named": st.column_config.TextColumn("Named instead", width="medium"),
                         "todo": st.column_config.TextColumn("What to do", width="large")})
    st.markdown("**By topic** · the reason mix of each topic's not-mentioned answers")
    bt = nm.groupby(["topic", "why"]).size().reset_index(name="answers")
    bt["Reason"] = bt["why"].map(lab)
    st.altair_chart(alt.Chart(bt).mark_bar(stroke="white", strokeWidth=1).encode(
        y=alt.Y("topic:N", title=None, sort=alt.EncodingSortField("answers", op="sum", order="descending"),
                axis=alt.Axis(labelOverlap=False, labelLimit=220)),
        x=alt.X("answers:Q", title=None),
        color=alt.Color("Reason:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=order, range=[REASON_COLORS[i] for i in ri["id"]])),
        order=alt.Order("rank:Q"), tooltip=["topic", "Reason", "answers"]
    ).transform_calculate(rank=f"indexof({order}, datum.Reason)").properties(
        height=100 + 26 * bt["topic"].nunique()), use_container_width=True)
    never = nm[nm["visibility_period"] == 0]
    st.markdown(f"**Never named in the period** · {never['prompt'].nunique():,} prompts, with the reason in their "
                "latest answer")
    nv = never.assign(Reason=never["why_label"], named=never["why_brands"].map(lambda b: ", ".join(list(b)[:5])))
    cols = ["prompt", "Reason", "intent", "named"] + (["fits_you", "note", "evidence"] if nj else []) + ["topic", "region"]
    st.dataframe(nv.sort_values(["why", "topic"])[cols],
                 hide_index=True, use_container_width=True, height=320, column_config={
                     "prompt": st.column_config.TextColumn("Prompt", width="large"), "intent": "Intent",
                     "named": st.column_config.TextColumn("Named instead", width="medium"), "topic": "Topic",
                     "region": "Market", "fits_you": st.column_config.CheckboxColumn("You'd fit"),
                     "note": st.column_config.TextColumn("Why (judge)", width="medium"),
                     "evidence": st.column_config.TextColumn("Evidence", width="large")})


if PAGE == "Tier ladder":
    p = metrics.prompts_table(con, F)
    if p.empty:
        st.info("No prompts in this range.")
    else:
        pp = metrics.prompts_table(con, PREV) if PREV else pd.DataFrame(columns=["prompt", "region", "tier"])
        prev_tier = {(a, b): t for a, b, t in pp[["prompt", "region", "tier"]].itertuples(index=False)}
        rank = {t: i for i, t in enumerate(metrics.TIER_ORDER[:-1])}  # unscored has no rank

        def move(row):
            before = prev_tier.get((row["prompt"], row["region"]))
            if before is None or before not in rank or row["tier"] not in rank:
                return ""
            d = rank[before] - rank[row["tier"]]
            return "" if d == 0 else (f"▲ from {TIER_LABEL[before]}" if d > 0 else f"▼ from {TIER_LABEL[before]}")

        p["Change"] = p.apply(move, axis=1)
        counts = p.groupby("tier").size()
        total = len(p)
        st.caption(f"Latest answer per prompt × market ({total:,}) · {start} → {end}"
                   + ("" if PREV is None else f" · ▲/▼ = tier change vs {c0} → {c1}"))

        lad = pd.DataFrame([dict(tier=t, Tier=TIER_LABEL[t], answers=int(counts.get(t, 0)),
                                 share=counts.get(t, 0) / total,
                                 up=int((p.loc[p.tier == t, "Change"].str.startswith("▲")).sum()),
                                 down=int((p.loc[p.tier == t, "Change"].str.startswith("▼")).sum()),
                                 meaning=TIER_MEANING[t][0], action=TIER_MEANING[t][1])
                            for t in metrics.TIER_ORDER])
        l1, l2 = st.columns([1.3, 3])
        with l1:
            order = [TIER_LABEL[t] for t in metrics.TIER_ORDER]
            st.altair_chart(alt.Chart(lad).mark_bar(cornerRadiusEnd=0).encode(
                x=alt.X("answers:Q", title=None), y=alt.Y("Tier:N", sort=order, title=None),
                color=alt.Color("tier:N", legend=None, scale=alt.Scale(domain=list(TIER_COLORS),
                                                                       range=list(TIER_COLORS.values()))),
                tooltip=["Tier", "answers", alt.Tooltip("share:Q", format=".1%"), "meaning"]
            ).properties(height=260), use_container_width=True)
        with l2:
            st.dataframe(lad[["Tier", "answers", "share"] + (["up", "down"] if PREV else []) + ["meaning", "action"]],
                         hide_index=True, use_container_width=True, height=290, column_config={
                             "answers": "Answers", "share": st.column_config.NumberColumn("Share", format="percent"),
                             "up": st.column_config.NumberColumn("▲ Up", help="Moved up into this tier"),
                             "down": st.column_config.NumberColumn("▼ Down", help="Fell into this tier"),
                             "meaning": st.column_config.TextColumn("What it means", width="medium"),
                             "action": st.column_config.TextColumn("What to do", width="medium")})

        st.markdown("**Tier mix by topic**")
        bt = p.groupby(["topic", "tier"]).size().reset_index(name="n")
        bt["Tier"] = bt["tier"].map(TIER_LABEL)
        st.altair_chart(alt.Chart(bt).mark_bar(stroke="white", strokeWidth=1).encode(
            y=alt.Y("topic:N", title=None, sort=alt.EncodingSortField("n", op="sum", order="descending")),
            x=alt.X("n:Q", stack="normalize", axis=alt.Axis(format="%"), title=None),
            color=alt.Color("Tier:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                            scale=alt.Scale(domain=order, range=[TIER_COLORS[t] for t in metrics.TIER_ORDER])),
            order=alt.Order("rank:Q"), tooltip=["topic", "Tier", "n"],
        ).transform_calculate(rank=f"indexof({order}, datum.Tier)").properties(
            height=100 + 26 * bt["topic"].nunique()), use_container_width=True)

        why_not_mentioned(p)

        st.markdown("**Prompts by tier** · click a row to see the answer")
        labels = [f"{TIER_LABEL[t]} ({int(counts.get(t, 0)):,})" for t in metrics.TIER_ORDER]
        pick = st.segmented_control("Tier", labels, default=labels[0], key="ladder_tier",
                                    label_visibility="collapsed") or labels[0]
        t = metrics.TIER_ORDER[labels.index(pick)]
        st.caption(f"**{TIER_LABEL[t]}**: {TIER_MEANING[t][0]}. → {TIER_MEANING[t][1]}")
        v = p[p.tier == t].sort_values(["topic", "prompt", "region"])
        v["Position"] = v["position"].map(lambda x: "" if pd.isna(x) else f"#{int(x)}")
        v["Action"] = v["action"].map(lambda x: x or "")
        cols = ["prompt", "said", "brands", "Position", "Action", "region", "topic"] + (["Change"] if PREV else [])
        sel = st.dataframe(v[cols], hide_index=True, use_container_width=True, height=420, on_select="rerun",
                           selection_mode="single-row", key=f"ladder_table_{t}", column_config={
                               "prompt": st.column_config.TextColumn("Prompt", width="large"),
                               "region": "Market", "topic": "Topic",
                               "said": st.column_config.TextColumn(
                                   "What ChatGPT said", width="large",
                                   help="The judge's quote about you; if you're not named, what ChatGPT said about "
                                        "its top pick"),
                               "brands": st.column_config.TextColumn("Brands named", width="medium",
                                                                     help="Competitors and other brands, in order")})
        rows = sel.selection.rows if sel and sel.selection else []
        if rows:
            show_answer(v.iloc[rows[0]])

# ---------------- Competitors ----------------
if PAGE == "Competitors":
    comp = metrics.competitors(con, F, top=15)
    if comp.empty:
        st.info("No brand mentions in this range.")
    else:
        comp["who"] = comp["brand"].map(lambda b: "You" if b == OWN else "Other")
        st.markdown("**Visibility by brand** · share of answers that name each brand")
        st.altair_chart(alt.Chart(comp).mark_bar(cornerRadiusEnd=0).encode(
            x=alt.X("visibility:Q", axis=alt.Axis(format="%"), title=None),
            y=alt.Y("brand:N", sort="-x", title=None),
            color=alt.Color("who:N", legend=None, scale=alt.Scale(domain=["You", "Other"], range=[OWN_COLOR, theme.GREY_LIGHT])),
            tooltip=["brand", alt.Tooltip("visibility:Q", format=".1%"), alt.Tooltip("share_of_voice:Q", format=".1%"),
                     alt.Tooltip("avg_position:Q", format=".1f"), "answers_named"]), use_container_width=True)
        st.dataframe(comp.drop(columns="who"), hide_index=True, use_container_width=True, column_config={
            "brand": "Brand", "answers_named": "Answers naming it",
            "visibility": st.column_config.NumberColumn("Visibility", format="percent"),
            "share_of_voice": st.column_config.NumberColumn("Share of voice", format="percent"),
            "avg_position": st.column_config.NumberColumn("Avg. position", format="%.1f")})
        ct = metrics.competitor_tiers(con, F)
        if not ct.empty:
            st.markdown("**How ChatGPT frames each brand** (scored answers)")
            ct["label"] = ct["tier"].map(TIER_LABEL)
            order = [TIER_LABEL[x] for x in metrics.TIER_ORDER]
            st.altair_chart(alt.Chart(ct).mark_bar(stroke="white", strokeWidth=1).encode(
                y=alt.Y("brand:N", title=None, sort="-x"),
                x=alt.X("n:Q", stack="normalize", axis=alt.Axis(format="%"), title=None),
                color=alt.Color("label:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                                scale=alt.Scale(domain=order, range=[TIER_COLORS[x] for x in metrics.TIER_ORDER])),
                tooltip=["brand", "label", "n"]), use_container_width=True)

# ---------------- Citations ----------------
if PAGE == "Citations":
    kinds = metrics.citation_kinds(con, F)
    doms = metrics.citation_domains(con, F)
    if doms.empty:
        st.info("No citations in this range.")
    else:
        l, r_ = st.columns([2, 3])
        with l:
            st.markdown("**What kind of pages ChatGPT cites**")
            kinds["who"] = kinds["kind"].map(lambda x: "You" if x.startswith("own") else "Other")
            st.altair_chart(alt.Chart(kinds).mark_bar(cornerRadiusEnd=0).encode(
                x=alt.X("n:Q", title=None), y=alt.Y("kind:N", sort="-x", title=None),
                color=alt.Color("who:N", legend=None, scale=alt.Scale(domain=["You", "Other"], range=[OWN_COLOR, theme.GREY_LIGHT])),
                tooltip=["kind", "n"]), use_container_width=True)
        with r_:
            st.markdown("**Most-cited domains**")
            st.dataframe(doms, hide_index=True, use_container_width=True, height=380, column_config={
                "domain": "Domain", "kind": "Kind", "own": "Yours", "citations": "Citations", "brand": "Brand",
                "prompts": "Prompts", "avg_rank": st.column_config.NumberColumn("Avg. rank", format="%.1f")})
        cb = metrics.citation_brands(con, F)
        if not cb.empty:
            st.markdown("**Whose pages get cited** · citations to each brand's own domains (yours vs competitors')")
            cb["who"] = cb["own"].map(lambda o: "You" if o else "Other")
            st.altair_chart(alt.Chart(cb).mark_bar(cornerRadiusEnd=0).encode(
                x=alt.X("share_of_citations:Q", axis=alt.Axis(format="%"), title=None),
                y=alt.Y("brand:N", sort="-x", title=None),
                color=alt.Color("who:N", legend=None, scale=alt.Scale(domain=["You", "Other"], range=[OWN_COLOR, theme.GREY_LIGHT])),
                tooltip=["brand", "citations", "prompts",
                         alt.Tooltip("share_of_citations:Q", title="Share of all citations", format=".1%")]),
                use_container_width=True)
        st.markdown("**Most-cited pages**")
        st.dataframe(metrics.top_urls(con, F), hide_index=True, use_container_width=True,
                     column_config={"url": st.column_config.LinkColumn("URL")})

# ---------------- Answer breakdown ----------------
if PAGE == "Answer breakdown":
    anatomy.render(st, con, F)

# ---------------- Fan-out ----------------
if PAGE == "Fan-out queries":
    fo = metrics.fanout(con, F)
    st.markdown("**Searches ChatGPT ran behind the scenes** to build its answers. Pages that rank for these get cited.")
    if fo.empty:
        st.info("Fan-out queries come from DataForSEO runs (Profound exported them as one joined string). "
                "They appear after the first daily run.")
    else:
        st.dataframe(fo, hide_index=True, use_container_width=True, height=600, column_config={
            "query": st.column_config.TextColumn("Fan-out query", width="large"), "times": "Times run",
            "prompts": "Prompts", "visibility_when_run": st.column_config.ProgressColumn(
                "You named when it ran", format="percent", min_value=0, max_value=1)})

# ---------------- Accuracy ----------------
if PAGE == "Accuracy":
    acc = metrics.accuracy_issues(con, F)
    st.markdown("**What ChatGPT says about you, checked against `config/facts.yaml`**")
    if acc.empty:
        st.info("No claims checked yet. The Claude judge checks answers that name you: run `uv run trydecoding analyze`.")
    else:
        sums = acc.groupby("verdict")["times"].sum()
        a = st.columns(4)
        for i, vname in enumerate(["incorrect", "outdated", "correct", "unverifiable"]):
            a[i].metric(vname.capitalize(), int(sums.get(vname, 0)))
        wrong = acc[acc["verdict"].isin(["incorrect", "outdated"])]
        if not wrong.empty:
            share = (wrong["own_cited_share"] * wrong["times"]).sum() / wrong["times"].sum()
            st.caption(f"**{share * 100:.0f}%** of the answers with a wrong or outdated claim cited at least one of "
                       "your pages. If your page was cited, check it first; if not, the claim came from other sources.")
        VERDICTS = ["incorrect", "outdated", "unverifiable", "correct"]
        _pick = st.pills if hasattr(st, "pills") else None
        if _pick:
            shown = _pick("Show", VERDICTS, selection_mode="multi", default=VERDICTS, key="acc_verdicts",
                          format_func=str.capitalize)
        else:
            shown = st.multiselect("Show", VERDICTS, default=VERDICTS, key="acc_verdicts", format_func=str.capitalize)
        acc = acc[acc["verdict"].isin(shown or VERDICTS)].reset_index(drop=True)
        sel = st.dataframe(acc, hide_index=True, use_container_width=True, height=460, on_select="rerun",
                           selection_mode="single-row", key="acc_table", column_config={
            "verdict": "Verdict", "claim": st.column_config.TextColumn("Claim", width="large"),
            "fact_id": "Fact", "note": "Note", "times": "Times",
            "own_cited_share": st.column_config.ProgressColumn(
                "Your pages cited", format="percent", min_value=0, max_value=1,
                help="Share of the answers making this claim that cited at least one of your own pages"),
            "own_pages": st.column_config.ListColumn("Your pages cited (up to 3)", width="medium"),
            "last_seen": "Last seen",
            "example_prompt": st.column_config.TextColumn("Example prompt", width="medium")})
        rows = sel.selection.rows if sel and sel.selection else []
        if not rows:
            st.caption("Select a claim to see the answers that made it and the links they cited.")
        else:
            c_ = acc.iloc[rows[0]]
            ans = metrics.claim_answers(con, F, c_["verdict"], c_["claim"])
            st.markdown(f"**{len(ans):,} answers** made this claim ({c_['verdict']}): *{c_['claim']}*")
            asel = st.dataframe(ans.drop(columns=["run_id", "response"]), hide_index=True, use_container_width=True,
                                height=240, on_select="rerun", selection_mode="single-row", key="acc_answers",
                                column_config={"run_date": "Date", "region": "Market",
                                               "prompt": st.column_config.TextColumn("Prompt", width="large"),
                                               "own_cited": st.column_config.CheckboxColumn("Your page cited"),
                                               "own_citations": "Your citations", "citations": "All citations"})
            arows = asel.selection.rows if asel and asel.selection else []
            a_ = ans.iloc[arows[0] if arows else 0]
            ca, cb = st.columns([3, 2])
            with ca:
                st.markdown(f"**Answer** · {a_['run_date']} · {a_['prompt']}")
                st.container(height=420).markdown(a_["response"] or "_(empty)_")
            with cb:
                st.markdown("**Cited links** (✓ = your own domain)")
                st.dataframe(metrics.run_citations(con, a_["run_id"]), hide_index=True, use_container_width=True,
                             height=420, column_config={"yours": st.column_config.CheckboxColumn("Yours"),
                                                        "url": st.column_config.LinkColumn("URL")})

