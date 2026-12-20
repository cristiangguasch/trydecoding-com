"""Overview, AI referrals (GA4), Agent readiness and Positioning over time.

All free: SQL on the local database, the GA4 export in data/ga4/, the agent checks in data/agent_readiness/ and
the saved positioning audits in data/audits/.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import altair as alt
import pandas as pd

from trydecoding import agentready, config, metrics, positioning, segments, site, tam
import theme  # noqa: E402

OWN_COLOR, GOOD, WARN, BAD, ORANGE, VIOLET = theme.OWN, theme.GOOD, theme.WARN, theme.BAD, theme.ORANGE, theme.VIOLET
GREY = theme.GREY_LIGHT
GA4_DIR = config.ROOT / "data" / "ga4"
STATUS_ICON = {"pass": "✓ Pass", "partial": "~ Partial", "fail": "✕ Fail",
               "aligned": "✓ Aligned", "gap": "✕ Gap", "unwanted": "! Unwanted"}


def _pct(v):
    return "–" if v is None or pd.isna(v) else f"{v * 100:.1f}%"


def _d(cur, prev, points=True):
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev):
        return None
    return f"{(cur - prev) * (100 if points else 1):+.1f}{' pts' if points else ''}"


# ---------------------------------------------------------------- shared queries

def pillar_series(con, f: dict, grain: str) -> pd.DataFrame:
    """Per day/week/month: Mentioned (positive and negative share of scored answers), Accurate (share of claims
    by verdict), Visible (visibility and average position)."""
    w, a = metrics._filters(f)
    own = config.load().own_brand
    b = "r.run_date" if grain == "day" else f"date_trunc('{grain}', r.run_date)::DATE"
    return con.execute(f"""
        WITH t AS (SELECT r.run_id, {b} AS date, r.mentioned, r.position, j.tier FROM runs r
                   LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ? WHERE {w}),
             c AS (SELECT {b} AS date, count(*) AS claims,
                          count(*) FILTER (verdict = 'correct') AS correct,
                          count(*) FILTER (verdict = 'incorrect') AS incorrect,
                          count(*) FILTER (verdict = 'outdated') AS outdated,
                          count(*) FILTER (verdict = 'unverifiable') AS unverifiable
                   FROM claims cl JOIN runs r USING (run_id) WHERE {w} GROUP BY 1)
        SELECT t.date, count(*) AS answers, avg(t.mentioned::INT) AS visible, avg(t.position) AS avg_position,
               count(*) FILTER (t.tier IN ('championed', 'shortlisted'))::DOUBLE
                 / nullif(count(*) FILTER (t.tier IS NOT NULL AND t.tier <> 'unscored'), 0) AS positive,
               count(*) FILTER (t.tier IN ('mixed', 'discouraged'))::DOUBLE
                 / nullif(count(*) FILTER (t.tier IS NOT NULL AND t.tier <> 'unscored'), 0) AS negative,
               any_value(c.claims) AS claims, any_value(c.correct) AS correct, any_value(c.incorrect) AS incorrect,
               any_value(c.outdated) AS outdated, any_value(c.unverifiable) AS unverifiable
        FROM t LEFT JOIN c USING (date) GROUP BY 1 ORDER BY 1""", [own, *a, *a]).fetchdf()


def goals_table(con, f: dict) -> pd.DataFrame:
    """Per business goal: prompts, answers, visibility, positive share and how often an answer naming you gives
    the buyer the goal's next step (a sign-up link, contact/demo, MCP setup)."""
    w, a = metrics._filters(dict(f, goal=None))
    own = config.load().own_brand
    paths = segments.path_patterns()
    case = " ".join(f"WHEN r.goal = '{g}' THEN regexp_matches(r.response, '{rx.replace(chr(39), chr(39) * 2)}')"
                    for g, rx in paths.items()) or "WHEN false THEN false"
    d = con.execute(f"""
        SELECT r.goal, count(DISTINCT r.prompt_id) AS prompts, count(*) AS answers,
               avg(r.mentioned::INT) AS visibility,
               count(*) FILTER (j.tier IN ('championed', 'shortlisted'))::DOUBLE
                 / nullif(count(*) FILTER (j.tier IS NOT NULL AND j.tier <> 'unscored'), 0) AS positive_share,
               avg(CASE WHEN r.mentioned THEN (CASE {case} ELSE false END)::INT END) AS path_given
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ?
        WHERE {w} GROUP BY 1""", [own, *a]).fetchdf()
    labels = segments.goal_labels()
    order = list(labels)
    d["Goal"] = d["goal"].map(labels)
    return d.assign(o=d["goal"].map(order.index)).sort_values("o").drop(columns="o")


def persona_table(con, f: dict) -> pd.DataFrame:
    w, a = metrics._filters(dict(f, persona=None))
    own = config.load().own_brand
    d = con.execute(f"""
        SELECT r.persona, count(DISTINCT r.prompt_id) AS prompts, avg(r.mentioned::INT) AS visibility,
               count(*) FILTER (j.tier IN ('championed', 'shortlisted'))::DOUBLE
                 / nullif(count(*) FILTER (j.tier IS NOT NULL AND j.tier <> 'unscored'), 0) AS positive_share
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ? WHERE {w} GROUP BY 1""",
                    [own, *a]).fetchdf()
    d["Persona"] = d["persona"].map(segments.persona_labels())
    return d.sort_values("prompts", ascending=False)


def ga4_latest() -> dict | None:
    files = sorted(GA4_DIR.glob("ga4_ai_*.json")) if GA4_DIR.exists() else []
    return json.loads(files[-1].read_text()) if files else None


def ga4_monthly(g: dict) -> pd.DataFrame:
    rows = []
    for m, chans in g["months"].items():
        tot = sum(c["sessions"] for c in chans)
        ke = sum(c["key_events"] for c in chans)
        ai = next((c for c in chans if c["channel"] == "AI Assistant"), None)
        org = next((c for c in chans if c["channel"] == "Organic Search"), None)
        rows.append(dict(month=m, partial="(" in m, ai_sessions=ai["sessions"] if ai else 0,
                         ai_engaged=ai["engaged_sessions"] if ai else 0, ai_key_events=ai["key_events"] if ai else 0,
                         organic_sessions=org["sessions"] if org else 0, organic_key_events=org["key_events"] if org else 0,
                         all_sessions=tot, all_key_events=ke))
    d = pd.DataFrame(rows)
    d["ai_share"] = d["ai_sessions"] / d["all_sessions"]
    d["ai_ke_rate"] = d["ai_key_events"] / d["ai_sessions"].where(d["ai_sessions"] > 0)
    d["org_ke_rate"] = d["organic_key_events"] / d["organic_sessions"]
    d["date"] = pd.to_datetime(d["month"].str[:7] + "-01")
    return d


def goal_of_path(path: str) -> str | None:
    for g in segments.load().get("goals", []):
        if g.get("landing") and re.search(g["landing"], path or "", re.I):
            return g["id"]
    return None


# ---------------------------------------------------------------- Recommendation share card

REC_COLORS = theme.TIER_COLORS
REC_LABEL = {"championed": "Championed", "shortlisted": "Shortlisted", "neutral": "Neutral", "mixed": "Mixed",
             "discouraged": "Discouraged", "not_mentioned": "No mention"}
EST_COVERAGE = metrics.EST_COVERAGE
AVATAR = theme.AVATAR


FAVICONS = Path(__file__).resolve().parent / "favicons"  # from scripts/fetch_favicons.py
FAV_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "ico": "image/x-icon", "webp": "image/webp"}


def _favicons(mtime: float) -> dict:
    """domain -> data: URI of its saved favicon, inlined so the page loads no image from anywhere else."""
    import base64
    out = {}
    for f in sorted(FAVICONS.glob("*.*")):
        ext = f.suffix.lstrip(".").lower()
        if ext in FAV_MIME:
            out[f.stem.lower()] = f"data:{FAV_MIME[ext]};base64,{base64.b64encode(f.read_bytes()).decode()}"
    return out


_fav_cache: dict = {}


def favicon_uri(domain: str) -> str | None:
    mtime = FAVICONS.stat().st_mtime if FAVICONS.exists() else 0.0
    if _fav_cache.get("mtime") != mtime:
        _fav_cache.update(mtime=mtime, icons=_favicons(mtime) if mtime else {})
    return _fav_cache["icons"].get((domain or "").lower())


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _tier_bar(row, cls: str = "rbar") -> str:
    """A stacked tier bar; hovering it (or focusing it) shows every tier's share, zeros included."""
    from html import escape
    segs = "".join(f"<span style='width:{row[x] * 100:.2f}%;background:{REC_COLORS[x]}'></span>"
                   for x in metrics.REC_TIERS if row[x] > 0)
    items = "".join(f"<span><i style='background:{REC_COLORS[x]}'></i>{escape(REC_LABEL[x])}"
                    f"<b>{row[x] * 100:.1f}%</b></span>" for x in metrics.REC_TIERS)
    return (f"<div class='rbw' tabindex='0'><div class='{cls}'>{segs}</div>"
            f"<div class='rtip' role='tooltip'>{items}</div></div>")


def _docs_list(b, cited: pd.DataFrame) -> list[str]:
    """A brand's docs sites for its "+ docs" tag, most cited first: from the period's citations (metrics.docs_sites),
    else its docs entries in brands.yaml. A docs host shared by several products shows the brand's own
    brands.yaml paths on it instead, since only those pages are credited to it."""
    out = []
    for r in cited.itertuples():
        mine = [d for d in b.docs if d.lower().startswith(r.site)]
        label = ", ".join(mine) if mine else r.site
        out.append(f"{label} ({r.share * 100:.0f}% of its citations)")
    return out or list(b.docs)


def _docs_panel(brand: str, label: str, sites: list[str], split, docs_only: bool = False) -> str:
    """The "+ docs" tag: a click opens how the brand is graded in answers that cite its docs vs answers that don't,
    and how many of its citations are docs pages (metrics.docs_split)."""
    from html import escape
    tiers, cites = split if split is not None else (pd.DataFrame(columns=["brand", "docs", "tier", "n"]),
                                                    pd.DataFrame(columns=["brand", "docs", "other"]))
    t = tiers[tiers["brand"] == brand]
    lines = []
    for flag, name in ((True, "Cites its docs"), (False, "Doesn't cite its docs")):
        g = t[t["docs"] == flag]
        n = int(g["n"].sum())
        if not n:
            lines.append(f"<div class='rdrow'><span>{name}</span><span class='rdn'>no graded answers</span></div>")
            continue
        sh = {x: float(g.loc[g.tier == x, "n"].sum()) / n for x in metrics.REC_TIERS}
        pos = sum(sh[x] for x in metrics.POSITIVE)
        segs = "".join(f"<span style='width:{sh[x] * 100:.2f}%;background:{REC_COLORS[x]}' "
                       f"title='{escape(REC_LABEL[x])} {sh[x] * 100:.1f}%'></span>" for x in metrics.REC_TIERS if sh[x])
        lines.append(f"<div class='rdrow'><span>{name}</span><span class='rdn'>{n:,} answers</span>"
                     f"<div class='rbar sm'>{segs}</div>"
                     + (f"<b class='rdfew' title='Under 30 answers: too few to read much into'>{pos * 100:.0f}%</b></div>"
                        if n < 30 else f"<b>{pos * 100:.0f}%</b></div>"))
    c = cites[cites["brand"] == brand]
    cl = ""
    if not c.empty:
        d, o = int(c["docs"].iloc[0]), int(c["other"].iloc[0])
        cl = f"<p>Citations: <b>{d:,}</b> docs pages · <b>{o:,}</b> other pages ({d / max(d + o, 1) * 100:.0f}% docs)</p>"
    site_list = "".join(f"<li>{escape(x)}</li>" for x in sites)
    if site_list:
        site_list = f"<p>Its docs, cited in this period:</p><ul>{site_list}</ul>"
    if docs_only:
        site_list = "<p>Its address above is a docs site: config/brands.yaml has no product page for it.</p>" + site_list
    return (f"<details class='rdd'><summary class='rdocs'>{escape(label)}</summary><div class='rdpanel'>"
            f"<div class='rdhead'><b>{escape(brand)}</b>: champion or shortlist rate when it's mentioned</div>"
            f"{''.join(lines)}{cl}"
            f"{site_list}"
            f"<p class='rdnote'>Out of the answers that mention it and were graded. Citing its docs goes with being "
            f"recommended; it doesn't show which causes which.</p></div></details>")


def recommendation_card(st, rs: pd.DataFrame, prev: pd.DataFrame | None, cited_docs: pd.DataFrame | None = None,
                        docs_split=None) -> None:
    """The Recommendation share card: your share, weighted score, tier breakdown, ranks, and the tracked brands."""
    from html import escape
    if rs.empty:
        st.info("No judged answers in this range yet: recommendation share needs `uv run trydecoding analyze`.")
        return
    me = rs[rs["own"]].iloc[0]
    rank = int(rs.index[rs["own"]][0]) + 1
    has_w = rs["weighted"].notna().any()
    wrank = int(rs["weighted"].rank(ascending=False, method="min")[rs["own"]].iloc[0]) if has_w else None
    d_html, r_html, wd_html = "", "", ""
    if prev is not None and not prev.empty and prev["own"].any():
        pm = prev[prev["own"]].iloc[0]
        d = (me["rec_share"] - pm["rec_share"]) * 100
        cls = "up" if d > 0.05 else "down" if d < -0.05 else "flat"
        d_html = f"<span class='rdelta {cls}'>{'▲' if d > 0.05 else '▼' if d < -0.05 else ''} {abs(d):.1f} pts</span>"
        if has_w and pd.notna(me["weighted"]) and pd.notna(pm.get("weighted")):
            wd = (me["weighted"] - pm["weighted"]) * 100
            wcls = "up" if wd > 0.05 else "down" if wd < -0.05 else "flat"
            wd_html = (f" <span class='rdelta {wcls}'>{'▲' if wd > 0.05 else '▼' if wd < -0.05 else ''} "
                       f"{abs(wd):.1f} pts</span>")
        pr = int(prev.index[prev["own"]][0]) + 1
        if pr != rank:
            r_html = (f" <span class='rdelta {'up' if rank < pr else 'down'}'>"
                      f"{'▲' if rank < pr else '▼'} from {_ordinal(pr)}</span>")
    legend = "".join(f"<span><i style='background:{REC_COLORS[x]}'></i>{REC_LABEL[x]}</span>" for x in metrics.REC_TIERS)
    brands = {b.name: b for b in config.load().brands}
    rows = []
    for i, r in rs.iterrows():
        ini = "".join(w[0] for w in re.findall(r"[A-Za-z0-9]+", r["brand"])[:2]).upper()
        b = brands.get(r["brand"])
        page, docs = b.page if b and b.page else ("", False)
        fav = favicon_uri(b.page_host if b else "")
        cited = (cited_docs[cited_docs["brand"] == r["brand"]] if cited_docs is not None
                 else pd.DataFrame(columns=["site", "share"]))
        extra = [d for d in (_docs_list(b, cited) if b else []) if d != page]
        tag = _docs_panel(r["brand"], "docs" if docs else "+ docs", extra, docs_split, docs) if docs or extra else ""
        where = f"<span class='rpage' title='{escape(page)}'>{escape(page)}</span>{tag}"
        logo = (f"<img class='rfav' src='{fav}' alt=''>" if fav else
                f"<span class='rav' style='background:{AVATAR[i % len(AVATAR)]}'>{escape(ini)}</span>")
        you = " <span class='ryou'>You</span>" if r["own"] else ""
        is_est = not r["own"] and r["coverage"] < EST_COVERAGE
        est = (f" title='Estimated: graded in {r.coverage * 100:.0f}% of the answers that name it, so its tier mix "
               f"comes from those'" if is_est else
               "" if r["own"] else f" title='Graded in {r.coverage * 100:.0f}% of the answers that name it'")
        rows.append(f"<tr class='{'me' if r['own'] else ''}'><td class='rk'>{i + 1}</td>"
                    f"<td><div class='rbrand'>{logo}"
                    f"<div><b>{escape(r['brand'])}</b>{you}<small>{where}</small></div></div></td>"
                    f"<td class='rb'>{_tier_bar(r, 'rbar sm')}</td>"
                    f"<td class='rw'>{'–' if pd.isna(r['weighted']) else f'{r.weighted * 100:.1f}'}</td>"
                    f"<td class='rv'{est}>{r['rec_share'] * 100:.1f}%{'<sup>est.</sup>' if is_est else ''}</td></tr>")
    tip = ("Recommendation share: the share of answers where ChatGPT recommends you, as the pick (championed) or one "
           "of a few options (shortlisted). Answers that don't name you count against it. It's a rate per brand, so "
           "the brands don't add up to 100%. Only days the judge has scored are counted.")
    wtip = ("Weighted score, 0 to 100: championed counts 1, shortlisted 0.5, everything else 0, so being the pick counts "
            "double being one of a few options. Averaged per topic, then over topics weighted by their monthly AI "
            "searches (AI TAM); topics without demand are left out. 100 = championed in every answer.")
    graded = ("The judge grades competitors in every answer that names one." if
              config.load()["judge"].get("competitors_everywhere", False) else
              "The judge grades competitors only in answers that name you (judge.competitors_everywhere is off).")
    st.markdown(f"""<div class='rwrap'><div class='rcard'>
<div class='rhead'><b>Recommendation share</b><span class='rq' tabindex='0'>?<span class='tip'>{escape(tip)}</span></span></div>
<div class='rsub'>Share of ChatGPT's answers that recommend you (championed or shortlisted), across the tracked prompts</div>
<div class='rgrid'>
  <div class='rbig'><div><span class='rnum'>{me['rec_share'] * 100:.1f}</span><span class='rpct'>%</span></div>
    <div class='rchips'>{d_html}<span class='rchip'>{me['championed'] * 100:.1f}% championed</span></div>
    {f"<div class='rwscore'><span class='rlab'>Weighted score</span><span class='rq' tabindex='0'>?<span class='tip'>{escape(wtip)}</span></span>"
     f"<div><b>{me['weighted'] * 100:.1f}</b>{wd_html}</div></div>" if has_w and pd.notna(me['weighted']) else ""}</div>
  <div class='rright'><div class='rlab'>Competitor ranking</div>
    <div class='rrank'>{_ordinal(rank)}{r_html}</div><div class='rsmall'>by recommendation share, of {len(rs)} tracked brands</div>
    {f"<div class='rrank2'>{_ordinal(wrank)}</div><div class='rsmall'>by weighted score</div>" if wrank else ""}
    <a class='rlink' href='?page=competitors' target='_self'>More on the Competitors page →</a></div>
  <div class='rmid'><div class='rlab'>Mention tier breakdown</div>{_tier_bar(me)}<div class='rleg'>{legend}</div>
    <a class='rlink' href='?page=tier-ladder' target='_self'>More on the Tier ladder page →</a></div>
</div></div>
<div class='rcard rlist'>
<details class='rmore'><summary class='rhead'><b>Tracked brands by recommendation share</b><span class='rplus' title='How these numbers are made'></span></summary>
<div class='rsub'>All {len(rs)} brands, best first; scroll for more. A brand's numbers are how often it is named × its tier
mix in the answers the judge graded. {graded} Where it graded a brand in fewer than
{EST_COVERAGE * 100:.0f}% of the answers naming it (it grades at most {config.load()['judge']['max_competitors']} competitors per answer), its numbers are marked est. Brands graded fewer than 30 times are left out. Weighted = the weighted score, 0 to 100.</div></details>
<div class='rscroll'><table class='rtable'><thead><tr><th></th><th>Brand</th><th>Mention tier breakdown</th><th>Weighted</th><th>Rec. share</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></div></div></div>""", unsafe_allow_html=True)


# ---------------------------------------------------------------- Overview

def overview(st, con, F: dict, PREV: dict | None, grain: str, kpi_row, layered) -> None:
    labels = segments.goal_labels()
    st.caption("The sequence from *Stop Tracking AI Visibility. Start Tracking What AI Says About You.*: "
               "**three pillars → business goals → AI TAM → prompt index → actions**. Every number here is free: "
               "it comes from the answers already collected and judged.")

    # 1. Three pillars
    st.markdown("#### 1 · The three pillars of AI visibility")
    k = metrics.kpis(con, F)
    kp = metrics.kpis(con, PREV) if PREV else {x: None for x in k}
    st.markdown("**① Mentioned · are you recommended?**")
    tt, _ = tam.table(con, F)
    demand = dict(zip(tt["topic"], tt["demand"])) if not tt.empty else None
    recommendation_card(st, metrics.recommendation_share(con, F, demand),
                        metrics.recommendation_share(con, PREV, demand) if PREV else None, metrics.docs_sites(con, F),
                        metrics.docs_split(con, F))
    kpi_row([
        dict(label="Negative share", value=_pct(k["negative_share"]), delta=_d(k["negative_share"], kp["negative_share"]),
             inverse=True,
             help="The share of judged answers that name you with pros and cons in the same breath (mixed) or steer "
                  "the buyer away from you (discouraged). Lower is better, so a drop shows in green."),
        dict(label="② Accurate", value=_pct(k["accuracy"]), sub=f"{k['claims_checked'] or 0:,} checked",
             delta=_d(k["accuracy"], kp["accuracy"]),
             help="Correct claims: when ChatGPT talks about you, is it right? Each factual claim about you is checked "
                  "against config/facts.yaml and marked correct, incorrect or outdated. This is correct ÷ those "
                  "three; claims the facts file can't settle (unverifiable) are left out. In brackets: claims checked."),
        dict(label="③ Visible", value=_pct(k["visibility"]), sub=f"SoV {_pct(k['share_of_voice'])}",
             delta=_d(k["visibility"], kp["visibility"]),
             help="Visibility: how often you appear. The share of all collected answers that name you at least once, "
                  "whatever they say about you. In brackets: share of voice, your mentions ÷ all brand mentions in "
                  "those answers."),
        dict(label="Avg. position", value="–" if not k["avg_position"] else f"#{k['avg_position']:.1f}",
             delta=_d(k["avg_position"], kp["avg_position"], points=False), inverse=True,
             help="Where you come in the order brands are named, averaged over the answers that name you (1 = named "
                  "first). Being first is not the same as being fifth. Lower is better, so a drop shows in green."),
    ])
    ps = pillar_series(con, F, grain)
    if not ps.empty:
        thin = ps["answers"] < 0.2 * ps["answers"].median()  # e.g. a 10-answer test day
        ps = ps[~thin]
        ps["date"] = pd.to_datetime(ps["date"])
        tip_d = alt.Tooltip("date:T", title=grain.capitalize())
        x = alt.X("date:T", title=None)
        cols = st.columns(3)
        # ① Mentioned: positive and negative share, two lines
        m = ps.melt(id_vars=["date", "answers"], value_vars=["positive", "negative"], var_name="k", value_name="v").dropna()
        m["Share"] = m["k"].map({"positive": "Positive", "negative": "Negative"})
        dom = ["Positive", "Negative"]
        cols[0].markdown("**① Mentioned: positive vs negative share**")
        cols[0].altair_chart(layered(alt.Chart(m).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=30)).encode(
            x=x, y=alt.Y("v:Q", title=None, axis=alt.Axis(format="%"), scale=alt.Scale(zero=True)),
            color=alt.Color("Share:N", scale=alt.Scale(domain=dom, range=[OWN_COLOR, BAD]),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=[tip_d, "Share:N", alt.Tooltip("v:Q", title="Share", format=".1%"), alt.Tooltip("answers:Q", title="Answers")]
        ).properties(height=210)), use_container_width=True)
        cols[0].caption("Positive = championed + shortlisted · negative = mixed + discouraged, of scored answers")
        # ② Accurate: every verdict, stacked to 100%
        vd = ["correct", "unverifiable", "outdated", "incorrect"]
        acc = ps.melt(id_vars=["date", "claims"], value_vars=vd, var_name="Verdict", value_name="n").dropna()
        acc = acc[acc["claims"] > 0]
        acc["share"] = acc["n"] / acc["claims"]
        acc["Verdict"] = acc["Verdict"].str.capitalize()
        cols[1].markdown("**② Accurate: correct vs other claims**")
        cols[1].altair_chart(layered(alt.Chart(acc).mark_bar(stroke="white", strokeWidth=0.5).encode(
            x=x, y=alt.Y("n:Q", stack="normalize", title=None, axis=alt.Axis(format="%")),
            color=alt.Color("Verdict:N", sort=[v.capitalize() for v in vd],
                            scale=alt.Scale(domain=[v.capitalize() for v in vd], range=[GOOD, REC_COLORS["not_mentioned"], WARN, BAD]),
                            legend=alt.Legend(orient="top", title=None, columns=2, symbolSize=60)),
            order=alt.Order("o:Q"),
            tooltip=[tip_d, "Verdict:N", alt.Tooltip("n:Q", title="Claims"), alt.Tooltip("share:Q", title="Share", format=".1%")]
        ).transform_calculate(o=f"indexof({[v.capitalize() for v in vd]}, datum.Verdict)").properties(height=190)),
            use_container_width=True)
        cols[1].caption("Share of claims about you by verdict, against config/facts.yaml. The KPI's accuracy leaves "
                        "unverifiable claims out.")
        # ③ Visible: visibility line, average position as bars below (own axis: one scale per chart)
        cols[2].markdown("**③ Visible: visibility and average position**")
        vis = alt.Chart(ps).mark_line(strokeWidth=2, color=VIOLET, point=alt.OverlayMarkDef(size=30, color=VIOLET)).encode(
            x=alt.X("date:T", title=None, axis=alt.Axis(labels=False, ticks=False)),
            y=alt.Y("visible:Q", title="Visibility", axis=alt.Axis(format="%"), scale=alt.Scale(zero=False)),
            tooltip=[tip_d, alt.Tooltip("visible:Q", title="Visibility", format=".1%"), alt.Tooltip("answers:Q", title="Answers")]
        ).properties(height=150)
        pos = alt.Chart(ps.dropna(subset=["avg_position"])).mark_bar(color="#d6b7f5", cornerRadiusEnd=0).encode(
            x=x, y=alt.Y("avg_position:Q", title="Avg. position", scale=alt.Scale(zero=True)),
            tooltip=[tip_d, alt.Tooltip("avg_position:Q", title="Avg. position (1 = first)", format=".2f")]
        ).properties(height=110)
        cols[2].altair_chart(layered(vis), use_container_width=True)
        cols[2].altair_chart(layered(pos), use_container_width=True)
        st.caption("Read them in this order: being recommended and being right matter more than being named. "
                   "Violet dotted lines = your annotations. Average position is drawn as bars under visibility, on "
                   "its own axis (lower = named earlier), rather than a second scale on the same chart."
                   + (f" {int(thin.sum())} {grain}(s) with very few answers (test runs) are left out of the lines."
                      if thin.any() else ""))

    # 2. Business goals
    st.markdown("#### 2 · Business goals · what an AI answer should lead the buyer to do")
    g = goals_table(con, F)
    ga = ga4_latest()
    pages = pd.DataFrame(ga["pages"]["rows"]) if ga else pd.DataFrame(columns=["page", "sessions", "key_events"])
    if not pages.empty:
        pages["goal"] = pages["page"].map(goal_of_path)
        gk = pages.groupby("goal")[["sessions", "key_events"]].sum()
        g["ai_sessions"] = g["goal"].map(gk["sessions"]).fillna(0).astype(int)
        g["ai_key_events"] = g["goal"].map(gk["key_events"]).fillna(0).astype(int)
    desc = {x["id"]: x.get("description", "") for x in segments.load().get("goals", [])}
    g["What it means"] = g["goal"].map(desc)
    st.dataframe(g.drop(columns=["goal"]), hide_index=True, use_container_width=True, column_order=[
        "Goal", "What it means", "prompts", "visibility", "positive_share", "path_given", "ai_sessions", "ai_key_events"],
        column_config={
            "Goal": st.column_config.TextColumn("Goal", width="medium"),
            "What it means": st.column_config.TextColumn("What it means", width="medium"),
            "prompts": st.column_config.NumberColumn("Prompts", format="%d", help="Prompts mapped to this goal"),
            "visibility": st.column_config.ProgressColumn("Visibility", format="percent", min_value=0, max_value=1,
                                                          help="Share of this goal's answers that name you"),
            "positive_share": st.column_config.NumberColumn(
                "Positive share", format="percent",
                help="Share of this goal's judged answers that champion or shortlist you"),
            "path_given": st.column_config.ProgressColumn(
                "Next step given", format="percent", min_value=0, max_value=1,
                help="Of answers that name you, how many give the buyer this goal's next step (a sign-up link, "
                     "'contact sales' or a demo, MCP / Claude Code setup). Words in config/goals.yaml → path."),
            "ai_sessions": st.column_config.NumberColumn("AI sessions (GA4, 30 d)", format="%d",
                                                         help="AI Assistant sessions landing on this goal's pages"),
            "ai_key_events": st.column_config.NumberColumn("AI key events (GA4, 30 d)", format="%d",
                                                           help="GA4 key events from those sessions")})
    st.caption(f"Goals and personas are set per prompt by the rules in `config/goals.yaml`; filter any tab by them "
               f"with **Goal · persona** in the header. GA4 columns come from the AI referrals tab"
               f"{' (' + ga['pages']['period'] + ')' if ga else ' (no GA4 export yet)'}.")
    st.markdown("**By persona** · the roles in the buying decision, from `config/goals.yaml`")
    pt = persona_table(con, F)
    roles = {p["id"]: p.get("role", "") for p in segments.load().get("personas", [])}
    pt["Who"] = pt["persona"].map(roles)
    st.dataframe(pt.drop(columns="persona"), hide_index=True, use_container_width=True,
                 column_order=["Persona", "Who", "prompts", "visibility", "positive_share"], column_config={
                     "Who": st.column_config.TextColumn("Who", width="large"),
                     "prompts": st.column_config.NumberColumn("Prompts", format="%d",
                                                              help="Prompts mapped to this persona"),
                     "visibility": st.column_config.ProgressColumn("Visibility", format="percent", min_value=0,
                                                                   max_value=1,
                                                                   help="Share of this persona's answers that name you"),
                     "positive_share": st.column_config.NumberColumn(
                         "Positive share", format="percent",
                         help="Share of this persona's judged answers that champion or shortlist you")})

    # 3. AI TAM
    st.markdown("#### 3 · AI TAM · where the demand is and how much of it you win")
    if tt.empty:
        st.info("No AI TAM yet: `uv run trydecoding tam`.")
    else:
        tot = tt[["demand", "won", "at_risk", "open"]].sum()
        kpi_row([dict(label="AI demand / month", value=f"{int(tot['demand']):,}",
                      help="Estimated monthly AI searches behind your topics: DataForSEO's AI search volume (US, "
                           "English) for each topic's head terms and the searches ChatGPT ran for its prompts. "
                           "Branded and navigational searches are left out. An estimate, not a count."),
                 dict(label="Won", value=f"{tot['won'] / tot['demand'] * 100:.0f}%", sub=f"{int(tot['won']):,}",
                      help="Demand you already win: each topic's demand × its positive share (answers that champion or "
                           "shortlist you). In brackets: monthly searches."),
                 dict(label="At risk", value=f"{tot['at_risk'] / tot['demand'] * 100:.0f}%", sub=f"{int(tot['at_risk']):,}",
                      help="Demand where you're named but with a mixed or discouraging verdict: each topic's demand × its "
                           "negative share. Fix what the answers say. In brackets: monthly searches."),
                 dict(label="Open", value=f"{tot['open'] / tot['demand'] * 100:.0f}%", sub=f"{int(tot['open']):,}",
                      help="Demand where you're absent: each topic's demand × the share of its answers that don't name "
                           "you. Won, at risk and open don't add up to 100%: the rest is demand where you're named "
                           "neutrally or not yet judged. In brackets: monthly searches."),
                 dict(label="Topics", value=f"{len(tt)}",
                      help="Topics from config/topics.csv with a demand estimate. Per-topic detail is on the AI TAM tab.")])
        top = tt.sort_values("opportunity", ascending=False).head(10)
        long = top.melt(id_vars=["topic"], value_vars=["won", "other", "at_risk", "open"], var_name="part", value_name="v")
        names = {"won": "Won", "other": "Named (neutral / not scored)", "at_risk": "At risk", "open": "Open"}
        long["part"] = long["part"].map(names)
        order = list(names.values())
        st.markdown("**Top 10 topics by opportunity** (open + at risk) · full detail on the AI TAM tab")
        st.altair_chart(alt.Chart(long).mark_bar(stroke="white", strokeWidth=1).encode(
            y=alt.Y("topic:N", sort=top["topic"].tolist(), title=None, axis=alt.Axis(labelLimit=280)),
            x=alt.X("v:Q", title="Monthly AI searches", stack=True),
            color=alt.Color("part:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                            scale=alt.Scale(domain=order, range=[REC_COLORS[x] for x in ("championed", "neutral", "discouraged", "not_mentioned")])),
            order=alt.Order("rank:Q"),
            tooltip=["topic", "part", alt.Tooltip("v:Q", format=",.0f", title="Monthly AI searches")]
        ).transform_calculate(rank=f"indexof({order}, datum.part)").properties(height=260), use_container_width=True)

    # 4. Prompt index
    st.markdown("#### 4 · Prompt index · what's tracked, and whether it follows the demand")
    pt_ = metrics.prompt_topics()
    active = {p.prompt_id for p in config.load_prompts()}
    pt_ = pt_[pt_["prompt_id"].isin(active)]
    vis = pt_[~pt_["branded"] & pt_["competitor_of"].isna()]
    kpi_row([dict(label="Active prompts", value=f"{len(pt_):,}",
                  help="Prompts in config/prompts.csv that are sent to ChatGPT on every run: visibility + brand "
                       "sentiment + competitor sentiment."),
             dict(label="Visibility prompts", value=f"{len(vis):,}",
                  help="Prompts that name no brand, such as a buyer asking for options. Only these count towards "
                       "visibility, share of voice and the AI TAM."),
             dict(label="Brand sentiment", value=f"{int(pt_['branded'].sum()):,}",
                  help="Prompts that name you. You're always in the answer, so they measure what ChatGPT says "
                       "about you, not whether you appear."),
             dict(label="Competitor sentiment", value=f"{int(pt_['competitor_of'].notna().sum()):,}",
                  help="Prompts that name a competitor, to compare what ChatGPT says about them with what it says "
                       "about you."),
             dict(label="Topics", value=f"{vis['topic'].nunique()}",
                  help="Distinct topics (config/topics.csv) covered by the visibility prompts."),
             dict(label="Goals · personas", value=f"{pt_['goal'].nunique()} · {pt_['persona'].nunique()}",
                  help="Business goals and buyer personas the active prompts map to, set per prompt by the rules "
                       "in config/goals.yaml.")])
    c1, c2 = st.columns(2)
    gp = vis.groupby(["goal", "persona"]).size().reset_index(name="prompts")
    gp["Goal"] = gp["goal"].map(labels)
    gp["Persona"] = gp["persona"].map(segments.persona_labels())
    with c1:
        st.markdown("**Prompts by goal × persona** (visibility prompts)")
        st.altair_chart(alt.Chart(gp).mark_rect(stroke="white", strokeWidth=2).encode(
            x=alt.X("Goal:N", title=None, axis=alt.Axis(labelAngle=0, labelLimit=140)),
            y=alt.Y("Persona:N", title=None, axis=alt.Axis(labelLimit=220)),
            color=alt.Color("prompts:Q", scale=alt.Scale(range=theme.SEQUENTIAL), legend=None),
            tooltip=["Goal", "Persona", "prompts"]).properties(height=230)
            + alt.Chart(gp).mark_text(fontSize=12).encode(x="Goal:N", y="Persona:N", text="prompts:Q",
                                                          color=alt.condition(alt.datum.prompts > 60, alt.value("white"),
                                                                              alt.value("#333"))),
            use_container_width=True)
    with c2:
        if not tt.empty:
            cov = tt[["topic", "demand"]].merge(vis.groupby("topic").size().rename("prompts").reset_index(),
                                                on="topic", how="left").fillna({"prompts": 0})
            cov["demand_share"] = cov["demand"] / cov["demand"].sum()
            cov["prompt_share"] = cov["prompts"] / cov["prompts"].sum()
            cov["gap"] = cov["demand_share"] - cov["prompt_share"]
            st.markdown("**Demand vs prompts per topic** · above the line = under-tracked for its demand")
            mx = max(cov["demand_share"].max(), cov["prompt_share"].max())
            line = alt.Chart(pd.DataFrame({"x": [0, mx], "y": [0, mx]})).mark_line(color=GREY, strokeDash=[4, 4]).encode(
                x="x:Q", y="y:Q")
            pts = alt.Chart(cov).mark_circle(size=80, color=OWN_COLOR, opacity=0.8, stroke="white", strokeWidth=2).encode(
                x=alt.X("prompt_share:Q", title="Share of prompts", axis=alt.Axis(format="%")),
                y=alt.Y("demand_share:Q", title="Share of AI demand", axis=alt.Axis(format="%")),
                tooltip=["topic", alt.Tooltip("prompts:Q", format=".0f"), alt.Tooltip("demand:Q", format=",.0f"),
                         alt.Tooltip("demand_share:Q", format=".1%"), alt.Tooltip("prompt_share:Q", format=".1%")])
            st.altair_chart((line + pts).properties(height=230), use_container_width=True)
            under = cov.sort_values("gap", ascending=False).head(3)
            st.caption("Most under-tracked: " + "; ".join(
                f"**{r.topic}** ({r.demand_share * 100:.0f}% of demand, {int(r.prompts)} prompts)"
                for r in under.itertuples()))

    # 5. Actions
    st.markdown("#### 5 · Actions · prioritized, grounded in the answers, mapped to real URLs")
    p = metrics.prompts_table(con, F)
    if p.empty:
        st.info("No prompts in this range.")
        return
    p = site.targets(con, p)
    ac =p.groupby("action", dropna=False).agg(prompts=("prompt", "size"), priority=("priority", "min")).reset_index()
    ac["action"] = ac["action"].fillna("Not analysed")
    a1, a2 = st.columns([2, 3])
    with a1:
        st.markdown("**Actions by type** (latest answer per prompt and market)")
        st.altair_chart(alt.Chart(ac).mark_bar(color=OWN_COLOR, cornerRadiusEnd=0).encode(
            x=alt.X("prompts:Q", title=None), y=alt.Y("action:N", sort="-x", title=None),
            tooltip=["action", "prompts", "priority"]).properties(height=260), use_container_width=True)
    with a2:
        st.markdown("**Top 10 to do now** · highest priority first")
        top = p.sort_values(["priority", "visibility_period"]).head(10)
        st.dataframe(top[["action", "prompt", "target_how", "target_url", "detail"]], hide_index=True,
                     use_container_width=True, height=280, column_config={
                         "action": "Action", "prompt": st.column_config.TextColumn("Prompt", width="medium"),
                         "target_how": st.column_config.TextColumn("Target", width="small"),
                         "target_url": st.column_config.LinkColumn("URL", width="medium"),
                         "detail": st.column_config.TextColumn("Why / what", width="large")})
    st.caption("Every action and its URL is on **Prompts & actions**. The URL is the page of yours ChatGPT cited in "
               "that answer, else your closest page (sitemaps, llms.txt, cited pages: `uv run trydecoding site-index`), "
               "else a suggested new URL; Outreach points at the third-party page the answer leaned on.")


# ---------------------------------------------------------------- AI referrals (GA4)

def ga4_tab(st, con, F: dict, kpi_row) -> None:
    g = ga4_latest()
    if not g:
        st.info("No GA4 export yet. Ask Claude to refresh the AI referrals from GA4 (the SEO connector), which saves "
                "`data/ga4/ga4_ai_<date>.json`.")
        return
    m = ga4_monthly(g)
    full = m[~m["partial"]]
    last, prev = full.iloc[-1], full.iloc[-2] if len(full) > 1 else None
    st.caption(f"GA4 property **{g['property_name']}** ({g['property']}) · pulled {g['pulled']}. "
               f"{g['note']} Refresh: ask Claude to pull GA4 again (it reads GA4 through the SEO connector).")
    kpi_row([
        dict(label=f"AI sessions · {last['month']}", value=f"{int(last['ai_sessions']):,}",
             delta=None if prev is None else f"{(last['ai_sessions'] / prev['ai_sessions'] - 1) * 100:+.0f}%"
             if prev['ai_sessions'] else None, help="GA4 'AI Assistant' channel sessions"),
        dict(label="AI key events", value=f"{int(last['ai_key_events']):,}",
             delta=None if prev is None or not prev['ai_key_events'] else
             f"{(last['ai_key_events'] / prev['ai_key_events'] - 1) * 100:+.0f}%",
             help="GA4 key events (conversions) in AI Assistant sessions"),
        dict(label="Key events per AI session", value=f"{last['ai_ke_rate']:.2f}", sub=f"organic {last['org_ke_rate']:.2f}",
             help="Conversion intensity of AI visitors vs Organic Search visitors"),
        dict(label="AI share of all sessions", value=_pct(last["ai_share"])),
        dict(label="Engaged AI sessions", value=_pct(last["ai_engaged"] / last["ai_sessions"] if last["ai_sessions"] else None)),
    ])
    c1, c2 = st.columns(2)
    mm = m[m["ai_sessions"] > 0]
    for col, field, title, color in [(c1, "ai_sessions", "AI Assistant sessions per month", OWN_COLOR),
                                     (c2, "ai_key_events", "AI key events per month", GOOD)]:
        col.markdown(f"**{title}**")
        col.altair_chart(alt.Chart(mm).mark_bar(color=color, cornerRadiusEnd=0).encode(
            x=alt.X("month:N", title=None, sort=mm["month"].tolist(), axis=alt.Axis(labelAngle=0)),
            y=alt.Y(f"{field}:Q", title=None),
            opacity=alt.condition(alt.datum.partial, alt.value(0.45), alt.value(1)),
            tooltip=["month", alt.Tooltip(f"{field}:Q", format=",")]).properties(height=220), use_container_width=True)
    st.caption("GA4 added the AI Assistant channel in June 2026; earlier AI visits sit in Referral. Faded = month "
               "not finished.")
    c3, c4 = st.columns([2, 3])
    src = pd.DataFrame(g["sources"]["rows"])
    src = src[src["sessions"] > 0]
    with c3:
        st.markdown(f"**By AI assistant** · {g['sources']['period']}")
        st.altair_chart(alt.Chart(src).mark_bar(color=OWN_COLOR, cornerRadiusEnd=0).encode(
            x=alt.X("sessions:Q", title="Sessions"), y=alt.Y("source:N", sort="-x", title=None),
            tooltip=["source", "sessions", "engaged_sessions", "key_events"]).properties(height=180),
            use_container_width=True)
        src = src.assign(ke_rate=src["key_events"] / src["sessions"])
        utm = g.get("utm")
        cfg = {"source": "Source", "sessions": "Sessions", "engaged_sessions": "Engaged", "key_events": "Key events",
               "ke_rate": st.column_config.NumberColumn("Key events / session", format="%.2f")}
        if utm:
            u = pd.DataFrame(utm["rows"])[["source", "utm_sessions", "utm_source"]]
            src = src.merge(u, on="source", how="left")
            src["utm_share"] = src["utm_sessions"] / src["sessions"]
            src["utm_source"] = src["utm_source"].fillna("none (referrer only)")
            cfg |= {"utm_sessions": st.column_config.NumberColumn("With UTM tag", format="%d",
                                                                  help="Sessions whose link carried a utm_source tag"),
                    "utm_share": st.column_config.ProgressColumn("UTM-tagged", format="percent", min_value=0,
                                                                 max_value=1),
                    "utm_source": "utm_source value"}
        st.dataframe(src, hide_index=True, use_container_width=True, column_config=cfg)
        if utm:
            st.caption(f"UTM tags ({utm['period']}): {utm['note']}")
    pages = pd.DataFrame(g["pages"]["rows"])
    labels = segments.goal_labels()
    pages["Goal"] = pages["page"].map(goal_of_path).map(labels).fillna("–")
    cited = _own_cites_by_path(con, F)
    pages["cited"] = pages["page"].map(lambda p: int(cited.get(p.rstrip("/") or "/", 0)))
    with c4:
        st.markdown(f"**Landing pages from AI assistants** · {g['pages']['period']}")
        st.dataframe(pages, hide_index=True, use_container_width=True, height=380, column_order=[
            "page", "Goal", "sessions", "key_events", "engaged_sessions", "cited"], column_config={
            "page": st.column_config.TextColumn("Landing page", width="large"), "sessions": "Sessions",
            "key_events": "Key events", "engaged_sessions": "Engaged",
            "cited": st.column_config.NumberColumn("Cited by ChatGPT", help="Times ChatGPT cited this page in the "
                                                   "answers of the selected period (your own citations)")})
    st.caption("Goal per landing page from `landing` in config/goals.yaml. Key events are every GA4 key event "
               "(sign-ups, contact forms, downloads…): GA4 doesn't split them by type here.")


def _own_cites_by_path(con, F: dict) -> dict:
    w, a = metrics._filters(F)
    d = con.execute(f"""SELECT regexp_replace(regexp_extract(c.url, '^https?://[^/]+(/[^?#]*)', 1), '(\\.html|/)$', '')
                               AS path, count(*) n
                        FROM citations c JOIN runs r USING (run_id) WHERE {w} AND c.is_own GROUP BY 1""", a).fetchdf()
    d["path"] = d["path"].replace("", "/")
    return dict(zip(d["path"], d["n"]))


# ---------------------------------------------------------------- Agent readiness

def agent_tab(st) -> None:
    runs = agentready.saved()
    top = st.columns([4, 1])
    top[0].caption("Can an AI agent read your site, trust it and act on it? Plain HTTP checks of the key pages, "
                   "robots.txt, llms.txt, schema, Markdown versions, the MCP server and the API "
                   "(`config/agent_readiness.yaml`). Free.")
    if top[1].button("Run check now", type="primary", use_container_width=True, key="agent_run"):
        with st.spinner("Checking pages, bots and endpoints (about a minute)…"):
            agentready.run()
        st.rerun()
    if not runs:
        st.info("No check yet: press **Run check now** or `uv run trydecoding agent-check`.")
        return
    r = runs[-1]
    st.markdown(f"**Last check:** {r['checked'].replace('T', ' ')}" + (f" · {len(runs)} checks saved" if len(runs) > 1 else ""))
    lay = pd.DataFrame(r["layers"])
    lay["Status"] = lay["status"].map(STATUS_ICON)
    st.dataframe(lay[["layer", "Status", "why", "detail"]], hide_index=True, use_container_width=True, column_config={
        "layer": "Layer", "why": st.column_config.TextColumn("Why it matters", width="medium"),
        "detail": st.column_config.TextColumn("What we found", width="large")})
    if len(runs) > 1:
        h = pd.DataFrame([dict(checked=x["checked"][:10], layer=l["layer"], status=l["status"]) for x in runs
                          for l in x["layers"]])
        st.markdown("**Over time**")
        st.altair_chart(alt.Chart(h).mark_rect(stroke="white", strokeWidth=2).encode(
            x=alt.X("checked:N", title=None), y=alt.Y("layer:N", title=None),
            color=alt.Color("status:N", scale=alt.Scale(domain=["pass", "partial", "fail"],
                                                        range=[GOOD, WARN, BAD]), legend=alt.Legend(orient="top")),
            tooltip=["checked", "layer", "status"]).properties(height=220), use_container_width=True)
    pages = pd.DataFrame(r["pages"])
    pages["schema"] = pages["schema"].map(lambda x: ", ".join(t for t in x if t not in ("ListItem",)))
    st.markdown("**Key pages** · what a crawler gets without running JavaScript")
    st.dataframe(pages[["page", "status", "rendered", "text_chars", "h1", "meta_description", "schema", "markdown_url",
                        "markdown_negotiation", "url"]], hide_index=True, use_container_width=True, column_config={
        "page": "Page", "status": "HTTP", "rendered": st.column_config.CheckboxColumn("Readable w/o JS"),
        "text_chars": st.column_config.NumberColumn("Text (chars)", format="%d"), "h1": "H1",
        "meta_description": st.column_config.CheckboxColumn("Meta description"),
        "schema": st.column_config.TextColumn("Schema (JSON-LD)", width="medium"),
        "markdown_url": st.column_config.LinkColumn("Markdown version"),
        "markdown_negotiation": st.column_config.CheckboxColumn("Serves Markdown on request",
                                                                help="Accept: text/markdown returns Markdown"),
        "url": st.column_config.LinkColumn("URL")})
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**AI crawlers and agents** · robots.txt and what each user-agent gets on the home page")
        rb = pd.DataFrame(r["robots"])
        allow = rb.groupby(["bot", "owner", "role"])["allowed"].agg(lambda x: f"{int(x.sum())}/{len(x)}").reset_index()
        bs = pd.DataFrame(r["bot_status"])[["bot", "status"]] if r["bot_status"] else pd.DataFrame(columns=["bot", "status"])
        allow = allow.merge(bs, on="bot", how="left")
        named = sorted({u for v in r["robots_named"].values() for u in v})
        allow["named in robots.txt"] = allow["bot"].isin(named)
        st.dataframe(allow, hide_index=True, use_container_width=True, column_config={
            "bot": "Bot", "owner": "Owner", "role": "Role", "allowed": "Key pages allowed",
            "status": st.column_config.NumberColumn("HTTP (home)", format="%d"),
            "named in robots.txt": st.column_config.CheckboxColumn("Own rule")})
        sm = pd.DataFrame(r["sitemaps"])
        if not sm.empty:
            st.markdown("**Sitemaps listed in robots.txt**")
            st.dataframe(sm, hide_index=True, use_container_width=True,
                         column_config={"sitemap": st.column_config.LinkColumn("Sitemap"), "status": "HTTP"})
    with c2:
        st.markdown("**Machine-readable files**")
        st.dataframe(pd.DataFrame(r["files"])[["name", "status", "type", "url"]], hide_index=True,
                     use_container_width=True, column_config={"url": st.column_config.LinkColumn("URL"),
                                                              "name": "File", "status": "HTTP", "type": "Type"})
        st.markdown("**Ways an agent can act** · 401 = exists, needs sign-in")
        st.dataframe(pd.DataFrame(r["actions"])[["name", "status", "exists", "url"]], hide_index=True,
                     use_container_width=True, column_config={"url": st.column_config.LinkColumn("URL"),
                                                              "name": "Endpoint", "status": "HTTP",
                                                              "exists": st.column_config.CheckboxColumn("Exists")})


# ---------------------------------------------------------------- Positioning over time

def positioning_trend(st, con, F: dict) -> None:
    st.caption("How what ChatGPT says about you moves against `config/positioning.yaml`. **Monthly coverage** is free "
               "and recomputed from the answers; **audits** are the saved Claude audits (Positioning audit tab), "
               "compared side by side.")
    region = tuple(F.get("region") or ())
    cfg = positioning.load()
    if not cfg:
        st.info("Add `config/positioning.yaml` to use positioning.")
        return

    @st.cache_data(show_spinner="Measuring pillar coverage per month…", ttl=3600)
    def _monthly(_con, months: int, region: tuple, mtime: float, last: str):
        rows = []
        end = pd.Timestamp(last)
        for i in range(months - 1, -1, -1):
            m0 = (end - pd.DateOffset(months=i)).replace(day=1)
            m1 = min(m0 + pd.offsets.MonthEnd(0), end)
            d = positioning.answers(_con, dict(start=m0.date(), end=m1.date(), region=list(region)), "all")
            if d.empty:
                continue
            cov = positioning.coverage(d, cfg)
            for p in cov["pillars"].itertuples():
                rows.append(dict(month=m0.strftime("%Y-%m"), pillar=p.pillar, priority=p.priority, share=p.share,
                                 positive=p.positive, negative=p.negative, answers=len(d)))
            for b in cov["benchmarks"].head(8).itertuples():
                rows.append(dict(month=m0.strftime("%Y-%m"), pillar=f"vs {b.brand}", priority=9, share=b.share,
                                 positive=None, negative=None, answers=len(d)))
        return pd.DataFrame(rows)

    n = st.segmented_control("Months", [3, 6, 12], default=6, key="pos_months") or 6
    last = con.execute("SELECT max(run_date) FROM runs_all").fetchone()[0]
    mt = positioning.answers.__code__.co_firstlineno + (positioning.FILE.stat().st_mtime if positioning.FILE.exists() else 0)
    mo = _monthly(con, int(n), region, mt, str(last))
    if mo.empty:
        st.info("No answers that name you in these months.")
    else:
        pil = mo[mo["priority"] < 9]
        st.markdown("**Pillar coverage per month** · share of answers that name you and talk about each pillar")
        st.altair_chart(alt.Chart(pil).mark_line(point=True, strokeWidth=2).encode(
            x=alt.X("month:N", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("share:Q", title=None, axis=alt.Axis(format="%")),
            color=alt.Color("pillar:N", title=None, legend=alt.Legend(orient="right", labelLimit=260)),
            tooltip=["month", "pillar", alt.Tooltip("share:Q", format=".1%"), alt.Tooltip("positive:Q", format=".0%"),
                     alt.Tooltip("negative:Q", format=".0%"), "answers"]).properties(height=300),
            use_container_width=True)
        wide = pil.pivot_table(index=["pillar", "priority"], columns="month", values="share").reset_index()
        months = [c for c in wide.columns if c not in ("pillar", "priority")]
        if len(months) > 1:
            wide["change"] = wide[months[-1]] - wide[months[0]]
        st.dataframe(wide.sort_values("priority"), hide_index=True, use_container_width=True, column_config={
            "pillar": st.column_config.TextColumn("Pillar", width="large"), "priority": "Priority",
            **{m_: st.column_config.NumberColumn(m_, format="percent") for m_ in months},
            "change": st.column_config.NumberColumn(f"Change {months[0]} → {months[-1]}" if len(months) > 1 else "",
                                                    format="percent")})
        bm = mo[mo["priority"] == 9]
        if not bm.empty:
            st.markdown("**Who you're compared with, per month** · share of your answers naming each competitor "
                        "in the same sentence")
            st.altair_chart(alt.Chart(bm).mark_line(point=True, strokeWidth=2).encode(
                x=alt.X("month:N", title=None, axis=alt.Axis(labelAngle=0)),
                y=alt.Y("share:Q", title=None, axis=alt.Axis(format="%")),
                color=alt.Color("pillar:N", title=None, legend=alt.Legend(orient="right")),
                tooltip=["month", "pillar", alt.Tooltip("share:Q", format=".1%")]).properties(height=240),
                use_container_width=True)

    st.markdown("---")
    audits = positioning.saved()
    st.markdown(f"**Saved audits** ({len(audits)})")
    if not audits:
        st.info("No audit yet: run one from **Positioning audit**.")
        return
    a = pd.DataFrame([dict(created=x["created"], period=x["period"], model=x.get("model", ""),
                           cost=x.get("cost_usd", 0), score=x["report"].get("alignment_score")) for x in audits])
    a["when"] = pd.to_datetime(a["created"])
    if len(a) > 1:
        st.altair_chart(alt.Chart(a).mark_line(point=alt.OverlayMarkDef(size=60), color=OWN_COLOR, strokeWidth=2).encode(
            x=alt.X("when:T", title=None), y=alt.Y("score:Q", title="Alignment score", scale=alt.Scale(domain=[0, 100])),
            tooltip=["created", "period", "score"]).properties(height=200), use_container_width=True)
    st.dataframe(a.drop(columns="when"), hide_index=True, use_container_width=True, column_config={
        "created": "Run", "period": st.column_config.TextColumn("Period", width="large"), "model": "Model",
        "cost": st.column_config.NumberColumn("Cost", format="$%.2f"),
        "score": st.column_config.ProgressColumn("Alignment", min_value=0, max_value=100, format="%d")})
    st.markdown("**Pillar status across audits**")
    ps = pd.DataFrame([dict(created=x["created"][:16].replace("T", " "), pillar=p["pillar"], status=p["status"])
                       for x in audits for p in x["report"].get("pillars", [])])
    if not ps.empty:
        st.altair_chart(alt.Chart(ps).mark_rect(stroke="white", strokeWidth=2).encode(
            x=alt.X("created:N", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("pillar:N", title=None, axis=alt.Axis(labelLimit=300)),
            color=alt.Color("status:N", scale=alt.Scale(domain=["aligned", "partial", "gap", "unwanted"],
                                                        range=[GOOD, WARN, BAD, ORANGE]),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=["created", "pillar", "status"]).properties(height=max(160, 28 * ps["pillar"].nunique())),
            use_container_width=True)
    if len(audits) > 1:
        labels = [f"{x['created'][:16].replace('T', ' ')} · {x['report'].get('alignment_score')}" for x in audits]
        c1, c2 = st.columns(2)
        ia = c1.selectbox("Compare", range(len(audits)), index=len(audits) - 2, format_func=lambda i: labels[i], key="pa")
        ib = c2.selectbox("with", range(len(audits)), index=len(audits) - 1, format_func=lambda i: labels[i], key="pb")
        A, B = audits[ia]["report"], audits[ib]["report"]
        pa = {p["pillar"]: p for p in A.get("pillars", [])}
        rows = [dict(pillar=p["pillar"], before=pa.get(p["pillar"], {}).get("status", "–"), after=p["status"],
                     now=p.get("what_llms_say", "")) for p in B.get("pillars", [])]
        st.metric("Alignment score", B.get("alignment_score"),
                  delta=(B.get("alignment_score") or 0) - (A.get("alignment_score") or 0))
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True, column_config={
            "pillar": "Pillar", "before": "Before", "after": "After",
            "now": st.column_config.TextColumn("What ChatGPT says now", width="large")})
    else:
        st.caption("Run the audit again (same settings, e.g. monthly) to compare two audits side by side.")
