"""💬 Brand sentiment, 🧪 Competitor sentiment and 🌍 AI TAM tabs.

Brand sentiment reads prompts that name your brand ("What are the main use cases for Decoding?"). They always
name you, so they say nothing about visibility and are left out of every other tab; here they show how ChatGPT
talks about you when asked directly. AI TAM joins each topic's AI search demand with how you're framed there.
"""
from __future__ import annotations

import datetime as dt

import altair as alt
import pandas as pd

from trydecoding import config, metrics, tam

TIER_LABEL = {"championed": "Championed", "shortlisted": "Shortlisted", "neutral": "Neutral", "mixed": "Mixed",
              "discouraged": "Discouraged", "not_mentioned": "Not mentioned", "unscored": "Not scored yet"}
TIER_COLORS = {"championed": "#1757ac", "shortlisted": "#519ced", "neutral": "#b6d5f8",
               "mixed": "#f18a59", "discouraged": "#dc3c3d", "not_mentioned": "#d9d9d9", "unscored": "#efefef"}
pct = lambda x: "–" if x is None or pd.isna(x) else f"{x:.0%}"  # noqa: E731


# ---------------- 💬 Brand sentiment ----------------
def sentiment(st, con, F: dict) -> None:
    """`con` has apply_views(..., branded=True): `runs` holds only prompts that name your brand."""
    st.caption("Prompts that name your brand, e.g. *\"Is Decoding good for agencies?\"*. They always name "
               "you, so they're left out of visibility everywhere else; here they show **how ChatGPT talks about you "
               "when asked directly**. Tiers come from the judge.")
    rng = con.execute("SELECT min(run_date), max(run_date), count(*) FROM runs").fetchall()[0]
    if not rng[2]:
        st.info("No prompts name your brand. Add some to `config/prompts.csv` (e.g. \"Is Decoding good for "
                "agencies?\") and they'll show here.")
        return
    f = dict(F)
    n_in = con.execute(f"SELECT count(*) FROM runs r WHERE {metrics._filters(f)[0]}", metrics._filters(f)[1]).fetchall()[0][0]
    if not n_in:
        f.update(start=rng[0], end=rng[1])
        st.warning(f"No branded answers in the selected period: these prompts last ran on **{rng[1]}** (Profound). "
                   f"Showing all of their history, {rng[0]} → {rng[1]}. They're on the daily run again from the next run.")
    w, a = metrics._filters(f)
    own = config.load().own_brand
    t = con.execute(f"""
        SELECT r.topic AS theme, r.prompt, r.region, date_trunc('month', r.run_date)::DATE AS month,
               coalesce(j.tier, 'unscored') AS tier, j.quote
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ? WHERE {w}""", [own, *a]).df()
    scored = t[t["tier"] != "unscored"]
    k = st.columns(5)
    k[0].metric("Answers", f"{len(t):,}")
    k[1].metric("Scored by the judge", f"{len(scored):,}")
    k[2].metric("Positive share", pct(scored["tier"].isin(metrics.POSITIVE).mean() if len(scored) else None),
                help="Championed + Shortlisted, of scored answers")
    k[3].metric("Negative share", pct(scored["tier"].isin(metrics.NEGATIVE).mean() if len(scored) else None),
                help="Mixed + Discouraged, of scored answers")
    acc = con.execute(f"""SELECT count(*) FILTER (verdict='correct'),
                                 count(*) FILTER (verdict IN ('correct','incorrect','outdated'))
                          FROM claims cl JOIN runs r USING (run_id) WHERE {w}""", a).fetchall()[0]
    k[4].metric("Accuracy", pct(acc[0] / acc[1]) if acc[1] else "–", help=f"Correct claims, of {acc[1]} checked")
    if len(scored) < len(t):
        st.info(f"**{len(t) - len(scored):,} of {len(t):,} answers aren't scored yet.** To score them "
                "(~$0.0024 each): `uv run trydecoding analyze --branded --judge-since 2025-06-01 --region \"United States\"`")
    if scored.empty:
        st.markdown("**Prompts**")
        st.dataframe(t.groupby(["theme", "prompt"]).size().rename("answers").reset_index(), hide_index=True,
                     use_container_width=True)
        return
    m = scored.groupby(["month", "tier"]).size().rename("n").reset_index()
    m["share"] = m["n"] / m.groupby("month")["n"].transform("sum")
    m["label"] = m["tier"].map(TIER_LABEL)
    order = [TIER_LABEL[x] for x in metrics.TIER_ORDER if x not in ("not_mentioned", "unscored")]
    st.markdown("**How ChatGPT frames you when asked about you**, by month")
    st.altair_chart(alt.Chart(m).mark_bar(stroke="white", strokeWidth=1).encode(
        x=alt.X("month:T", title=None), y=alt.Y("share:Q", stack="normalize", axis=alt.Axis(format="%"), title=None),
        color=alt.Color("label:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=order, range=[TIER_COLORS[x] for x in metrics.TIER_ORDER[:5]])),
        tooltip=["month:T", alt.Tooltip("label:N", title="Tier"), alt.Tooltip("n:Q", title="Answers"),
                 alt.Tooltip("share:Q", format=".0%")]), use_container_width=True)
    sc = scored.assign(pos=scored["tier"].isin(metrics.POSITIVE), neg=scored["tier"].isin(metrics.NEGATIVE))
    th = (sc.groupby("theme").agg(prompts=("prompt", "nunique"), answers=("tier", "size"), positive=("pos", "mean"),
                                  negative=("neg", "mean")).reset_index().sort_values("negative", ascending=False))
    st.markdown("**By theme** · most negative first")
    st.dataframe(th, hide_index=True, use_container_width=True, column_config={
        "theme": "Theme", "prompts": "Prompts", "answers": st.column_config.NumberColumn("Scored answers"),
        "positive": st.column_config.ProgressColumn("Positive", format="percent", min_value=0, max_value=1),
        "negative": st.column_config.ProgressColumn("Negative", format="percent", min_value=0, max_value=1)})
    p = (sc
         .groupby(["theme", "prompt"]).agg(answers=("tier", "size"), positive=("pos", "mean"), negative=("neg", "mean"),
                                tier=("tier", lambda x: TIER_LABEL[x.mode().iloc[0]]),
                                quote=("quote", lambda x: next((q for q in x[::-1] if isinstance(q, str) and q), "")))
         .reset_index().sort_values("negative", ascending=False))
    st.markdown("**By prompt** · most negative first")
    st.dataframe(p, hide_index=True, use_container_width=True, column_config={
        "theme": "Theme", "prompt": st.column_config.TextColumn("Prompt", width="medium"),
        "answers": st.column_config.NumberColumn("Scored answers"),
        "positive": st.column_config.ProgressColumn("Positive", format="percent", min_value=0, max_value=1),
        "negative": st.column_config.ProgressColumn("Negative", format="percent", min_value=0, max_value=1),
        "tier": st.column_config.TextColumn("Usual tier"),
        "quote": st.column_config.TextColumn("Latest quote about you", width="large")})


# ---------------- 🔍 Positioning audit (Brand sentiment tab) ----------------
STATUS = {"aligned": "🟢 Aligned", "partial": "🟡 Partial", "gap": "🟠 Gap", "contradicted": "🔴 Contradicted"}


def positioning_audit(st, con, F: dict) -> None:
    from trydecoding import positioning
    cfg = positioning.load()
    st.caption("Lines up **what you say you are** (your messaging), **how you want to be seen** (pillars, "
               "benchmarks and categories in `config/positioning.yaml`) and **what ChatGPT says about you, who it "
               "benchmarks you against and what it considers you**. The tables below are free: they read only the "
               "sentences of each answer that name you. **Run audit** asks Claude to write the gap analysis.")
    if not cfg:
        st.info("Add `config/positioning.yaml` to use the audit.")
        return
    scope = st.radio("Answers", ["All answers that name you", "Brand prompts only"], horizontal=True,
                     key="audit_scope", help="All answers = buying questions and brand prompts together.")
    sc = "branded" if scope == "Brand prompts only" else "all"

    @st.cache_data(ttl=900, show_spinner="Reading the sentences that name you…")
    def _load(_con, start, end, region, sc, mtime):
        d = positioning.answers(_con, dict(start=start, end=end, region=region), sc)
        return d, positioning.coverage(d, cfg)

    d, cov = _load(con, F["start"], F["end"], tuple(F.get("region") or ()), sc,
                   positioning.FILE.stat().st_mtime)
    if not cov["answers"]:
        st.info("No answers name you in this period and scope.")
        return
    with st.expander("**What you say you are** · from `config/positioning.yaml`", expanded=False):
        st.markdown(cfg.get("says", {}).get("statement", ""))
        st.caption(f"Source: {cfg.get('says', {}).get('source', '')}. Edit the file to change it; it's a draft "
                   "to review with product marketing.")
    k = st.columns(3)
    k[0].metric("Answers that name you", f"{cov['answers']:,}")
    k[1].metric("Scored by the judge", f"{cov['scored']:,}")
    k[2].metric("Positive share (all scored)", pct(cov["positive"]))

    st.markdown("**How you want to be seen vs how often ChatGPT says it** · share of answers whose sentences about "
                "you touch each pillar, and how positive those answers are")
    st.dataframe(cov["pillars"].sort_values(["priority", "share"], ascending=[True, False]), hide_index=True,
                 use_container_width=True, column_config={
        "pillar": st.column_config.TextColumn("Pillar (how you want to be seen)", width="medium"),
        "priority": st.column_config.NumberColumn("Priority", help="1 = most important"),
        "answers": st.column_config.NumberColumn("Answers", format="%d"),
        "share": st.column_config.ProgressColumn("% of answers", format="percent", min_value=0, max_value=1),
        "positive": st.column_config.NumberColumn("Positive", format="percent"),
        "negative": st.column_config.NumberColumn("Negative", format="percent"),
        "example": st.column_config.TextColumn("Example sentence", width="large")})
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Who ChatGPT benchmarks you against** · named in the same sentence as you")
        st.dataframe(cov["benchmarks"].head(20), hide_index=True, use_container_width=True, height=360,
                     column_config={"brand": "Brand", "answers": st.column_config.NumberColumn("Answers", format="%d"),
                                    "share": st.column_config.ProgressColumn("% of answers", format="percent",
                                                                             min_value=0, max_value=1),
                                    "wanted": st.column_config.TextColumn(
                                        "Your intent", help="wanted = benchmark_against; avoid = not_benchmarked_with")})
    with c2:
        st.markdown("**What ChatGPT considers you** · categories in the sentences about you")
        st.dataframe(cov["categories"], hide_index=True, use_container_width=True, height=360, column_config={
            "category": "Category", "kind": st.column_config.TextColumn("Your intent"),
            "answers": st.column_config.NumberColumn("Answers", format="%d"),
            "share": st.column_config.ProgressColumn("% of answers", format="percent", min_value=0, max_value=1)})

    st.divider()
    a = cfg.get("audit", {})
    period = f"{F['start']} → {F['end']}, {', '.join(F.get('region') or ['all markets'])}, {scope.lower()}"
    left, right = st.columns([3, 1])
    left.markdown(f"**Gap analysis by Claude** · one {a.get('model', 'Claude')} call over the numbers above, your "
                  f"positioning and facts, and {a.get('sample_sentences', 90)} sample sentences. Usually well under "
                  "$1; the actual cost is shown after.")
    if right.button("🔍 Run audit", type="primary", use_container_width=True, key="audit_run"):
        with st.spinner("Claude is reading what ChatGPT says about you (1–3 min)…"):
            try:
                st.session_state["audit_last"] = positioning.run_audit(d, cov, period)
            except Exception as e:  # show, don't crash the page
                st.error(f"Audit failed: {str(e)[:400]}")
    past = positioning.saved()
    if not past:
        st.caption("No audit yet.")
        return
    labels = [f"{p['created']} · {p['period']} · ${p['cost_usd']:.2f}" for p in past]
    pick = st.selectbox("Audit", labels, index=0, key="audit_pick")
    rep = past[labels.index(pick)]["report"]
    m = st.columns([1, 3])
    m[0].metric("Alignment", f"{rep['alignment_score']}/100",
                help="How closely what ChatGPT says matches how you want to be seen")
    m[1].markdown(f"**Summary.** {rep['summary']}\n\n**How ChatGPT positions you.** {rep['llm_positioning']}")
    pl = pd.DataFrame(rep["pillars"])
    if not pl.empty:
        pl["status"] = pl["status"].map(STATUS)
        pl["evidence"] = pl["evidence"].map(lambda e: " · ".join(f"“{x}”" for x in e))
        st.dataframe(pl, hide_index=True, use_container_width=True, column_config={
            "pillar": st.column_config.TextColumn("Pillar", width="medium"), "status": "Status",
            "what_we_say": st.column_config.TextColumn("What you say", width="medium"),
            "what_llms_say": st.column_config.TextColumn("What ChatGPT says", width="medium"),
            "evidence": st.column_config.TextColumn("Evidence", width="large"),
            "gap": st.column_config.TextColumn("Gap", width="medium"),
            "fix": st.column_config.TextColumn("Fix", width="medium")})
    b1, b2 = st.columns(2)
    b1.markdown(f"**Benchmarks.** {rep['benchmarks']}")
    b2.markdown(f"**Categories.** {rep['categories']}")
    if rep.get("unexpected"):
        st.markdown("**Unexpected perceptions**\n" + "\n".join(f"- {x}" for x in rep["unexpected"]))
    if rep.get("recommendations"):
        st.markdown("**Recommendations**\n" + "\n".join(
            f"{r['priority']}. **{r['action']}** {r['why']}" for r in sorted(rep["recommendations"],
                                                                             key=lambda r: r["priority"])))


# ---------------- 🧪 Competitor sentiment ----------------
def competitor_sentiment(st, con, F: dict) -> None:
    """`con` has apply_views(..., competitor=True): `runs` holds only competitor-sentiment prompts."""
    st.caption("How ChatGPT talks about each **main competitor when asked about it directly**: the same six "
               "questions for every competitor (*\"Is Profound accurate?\"*, *\"What are the "
               "downsides of Peec AI?\"* …), graded by the judge for that competitor. Five of the questions "
               "are also asked about you, so **You** is shown on the same questions. These prompts are kept out of "
               "visibility.")
    own = config.load().own_brand
    pt = metrics.prompt_topics()
    setup = pt.dropna(subset=["competitor_of"])
    rng = con.execute("SELECT min(run_date), max(run_date), count(*) FROM runs").fetchall()[0]
    if not rng[2]:
        n, k_ = len(setup), setup["competitor_of"].nunique()
        st.info(f"**{n} competitor-sentiment prompts are set up ({k_} competitors × 6 questions) but not switched on "
                f"yet**, so nothing has run or cost anything. Running them daily in the US costs about "
                f"**${n * 0.0012:.2f}/day** (DataForSEO) plus **${n * 0.0024:.2f}/day** for the judge "
                f"(~${n * 0.0036 * 30:.0f}/month). To switch them on:\n\n"
                "`uv run python scripts/add_competitor_sentiment_prompts.py --activate`")
        st.dataframe(setup.groupby("competitor_of").size().rename("prompts").reset_index()
                     .rename(columns={"competitor_of": "Competitor"}), hide_index=True, use_container_width=True)
        return
    f = dict(F, topic=None)  # the Topic filter lists visibility topics; it doesn't apply here
    w, a = metrics._filters(f)
    if not con.execute(f"SELECT count(*) FROM runs r WHERE {w}", a).fetchall()[0][0]:
        f.update(start=rng[0], end=rng[1])
        st.warning(f"No competitor-sentiment answers in the selected period. Showing all of them, {rng[0]} → {rng[1]}.")
        w, a = metrics._filters(f)
    t = con.execute(f"""
        SELECT r.competitor_of AS brand, r.prompt, r.run_date, coalesce(j.tier, 'unscored') AS tier, j.quote
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = r.competitor_of WHERE {w}""", a).df()
    # You, on the same questions (your brand-sentiment prompts with the same wording). The `judgments` view only
    # covers this tab's runs, so read the stored table.
    db_ = con.execute("SELECT current_database()").fetchall()[0][0]
    you = con.execute(f"""
        SELECT r.prompt, r.run_date, coalesce(j.tier, 'unscored') AS tier, j.quote
        FROM runs_all r LEFT JOIN "{db_}".main.judgments j ON j.run_id = r.run_id AND j.brand = ?
        WHERE r.branded AND {w}""", [own, *a]).df()
    you["question"] = you["prompt"].map(lambda p: metrics.comp_question(p)[0])
    you = you[you["question"].notna()].assign(brand=f"{own} (you)")
    t["question"] = t["prompt"].map(lambda p: metrics.comp_question(p)[0])
    allr = pd.concat([t, you], ignore_index=True)
    scored = allr[~allr["tier"].isin(["unscored", "not_mentioned"])]
    k = st.columns(4)
    k[0].metric("Answers", f"{len(t):,}")
    k[1].metric("Scored by the judge", f"{(~t['tier'].isin(['unscored'])).sum():,}")
    k[2].metric("Competitors", f"{t['brand'].nunique()}")
    k[3].metric("Your answers on the same questions", f"{len(you):,}")
    if scored.empty:
        st.info("Nothing scored yet. Score them with `uv run trydecoding analyze --competitor --judge-since <first day>`.")
        return
    sc = scored.assign(pos=scored["tier"].isin(metrics.POSITIVE), neg=scored["tier"].isin(metrics.NEGATIVE))
    by = (sc.groupby("brand").agg(answers=("tier", "size"), positive=("pos", "mean"), negative=("neg", "mean"),
                                  tier=("tier", lambda x: TIER_LABEL[x.mode().iloc[0]]),
                                  quote=("quote", lambda x: next((q for q in x[::-1] if isinstance(q, str) and q), "")))
          .reset_index().sort_values("positive", ascending=False))
    st.markdown("**Who ChatGPT speaks best of** · share of scored answers, most positive first")
    m_ = sc.groupby(["brand", "tier"]).size().rename("n").reset_index()
    m_["share"] = m_["n"] / m_.groupby("brand")["n"].transform("sum")
    m_["label"] = m_["tier"].map(TIER_LABEL)
    order = [TIER_LABEL[x] for x in metrics.TIER_ORDER if x not in ("not_mentioned", "unscored")]
    st.altair_chart(alt.Chart(m_).mark_bar(stroke="white", strokeWidth=1).encode(
        y=alt.Y("brand:N", sort=list(by["brand"]), title=None),
        x=alt.X("share:Q", stack="normalize", axis=alt.Axis(format="%"), title=None),
        color=alt.Color("label:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=order, range=[TIER_COLORS[x] for x in metrics.TIER_ORDER[:5]])),
        order=alt.Order("tier_rank:Q"),
        tooltip=[alt.Tooltip("brand:N", title="Brand"), alt.Tooltip("label:N", title="Tier"),
                 alt.Tooltip("n:Q", title="Answers"), alt.Tooltip("share:Q", format=".0%")])
        .transform_calculate(tier_rank=f"indexof({order!r}, datum.label)"),
        use_container_width=True)
    st.dataframe(by, hide_index=True, use_container_width=True, column_config={
        "brand": "Brand", "answers": st.column_config.NumberColumn("Scored answers"),
        "positive": st.column_config.ProgressColumn("Positive", format="percent", min_value=0, max_value=1),
        "negative": st.column_config.ProgressColumn("Negative", format="percent", min_value=0, max_value=1),
        "tier": "Usual tier", "quote": st.column_config.TextColumn("Latest quote", width="large")})
    st.markdown("**By question** · positive share (negative share in brackets); hover a cell for counts")
    q = (sc.groupby(["question", "brand"]).agg(n=("tier", "size"), positive=("pos", "mean"), negative=("neg", "mean"))
         .reset_index())
    q["question"] = q["question"].str.replace("{x}", "…", regex=False)
    q["text"] = q.apply(lambda r: f"{r.positive:.0%} ({r.negative:.0%})", axis=1)
    base = alt.Chart(q).encode(x=alt.X("brand:N", sort=list(by["brand"]), title=None, axis=alt.Axis(labelAngle=-30)),
                               y=alt.Y("question:N", title=None))
    st.altair_chart((base.mark_rect().encode(
        color=alt.Color("positive:Q", scale=alt.Scale(scheme="blues", domain=[0, 1]), legend=None),
        tooltip=[alt.Tooltip("brand:N", title="Brand"), alt.Tooltip("question:N", title="Question"),
                 alt.Tooltip("n:Q", title="Scored answers"), alt.Tooltip("positive:Q", format=".0%"),
                 alt.Tooltip("negative:Q", format=".0%")])
        + base.mark_text(fontSize=11).encode(text="text:N", color=alt.condition(
            "datum.positive > 0.6", alt.value("white"), alt.value("#222")))), use_container_width=True)


# ---------------- 🌍 AI TAM ----------------
def ai_tam(st, con, F: dict) -> None:
    st.caption("**AI TAM**: the topics where ChatGPT could recommend you, and how much AI demand sits behind each. "
               "Demand = estimated monthly AI searches (DataForSEO AI Keyword Data, US) for each topic's keywords: "
               "hand-picked head terms (`config/tam_keywords.csv`) plus the searches ChatGPT itself ran for the "
               "topic's prompts. Navigational searches are left out. Then, from the answers in the selected period: "
               "**won** = demand × positive share, **at risk** = demand × negative share, **open** = demand × share of "
               "answers that don't name you. Read it as a relative index between topics, not an absolute count.")
    t, kw = tam.table(con, F)
    if t.empty:
        est = tam.cost(len(set(tam.seeds()["keyword"])))
        st.info(f"No demand data yet. Fetching AI search volume and intent for **{est['keywords']:,} keywords** across "
                f"the topics costs about **${est['total_usd']:.2f}**:\n\n"
                "`uv run trydecoding tam --dry-run` to see the keywords and cost, then `uv run trydecoding tam`.")
        return
    tot = t[["demand", "won", "at_risk", "open"]].sum()
    k = st.columns(5)
    k[0].metric("AI demand (monthly)", f"{int(tot['demand']):,}", help="Sum of AI search volume of addressable keywords")
    k[1].metric("Won", f"{int(tot['won']):,}", help="Demand where you're Championed or Shortlisted")
    k[2].metric("At risk", f"{int(tot['at_risk']):,}", help="Demand where you're Mixed or Discouraged")
    k[3].metric("Open", f"{int(tot['open']):,}", help="Demand where ChatGPT doesn't name you")
    k[4].metric("Topics", f"{len(t)}", help=f"{int(t['keywords'].sum()):,} keywords, "
                                             f"{int(t['with_volume'].sum()):,} with measurable volume")
    view = st.segmented_control("Group by", ["Topic", "Category"], default="Topic", key="tam_group")
    g = t if view != "Category" else (t.groupby("category")[["demand", "won", "at_risk", "open", "other", "opportunity",
                                                             "keywords", "answers"]].sum().reset_index()
                                      .rename(columns={"category": "topic"}).sort_values("opportunity", ascending=False))
    label = "topic"
    long = g.melt(id_vars=[label], value_vars=["won", "other", "at_risk", "open"], var_name="part", value_name="v")
    names = {"won": "Won", "other": "Named (neutral / not scored)", "at_risk": "At risk", "open": "Open"}
    long["part"] = long["part"].map(names)
    order = list(names.values())
    st.markdown("**Where the AI demand is, and how much of it you win** · sorted by opportunity (open + at risk)")
    st.altair_chart(alt.Chart(long).mark_bar(stroke="white", strokeWidth=1).encode(
        y=alt.Y(f"{label}:N", sort=g[label].tolist(), title=None, axis=alt.Axis(labelLimit=280)),
        x=alt.X("v:Q", title="Monthly AI searches", stack=True),
        color=alt.Color("part:N", sort=order, title=None, legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=order, range=["#1757ac", "#b6d5f8", "#dc3c3d", "#d9d9d9"])),
        order=alt.Order("rank:Q"),
        tooltip=[alt.Tooltip(f"{label}:N", title=view), alt.Tooltip("part:N", title="Part"),
                 alt.Tooltip("v:Q", title="Monthly AI searches", format=",.0f")]
    ).transform_calculate(rank=f"indexof({order}, datum.part)").properties(height=max(240, 22 * len(g))),
        use_container_width=True)
    show = t[["category", "topic", "demand", "visibility", "positive_share", "negative_share", "won", "at_risk", "open",
              "opportunity", "keywords", "answers"]]
    ev = st.dataframe(show, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row",
                      key="tam_tbl", column_config={
                          "demand": st.column_config.NumberColumn("AI demand", format="%d"),
                          "visibility": st.column_config.ProgressColumn("Visibility", format="%.0f%%", min_value=0, max_value=1),
                          "positive_share": st.column_config.NumberColumn("Positive", format="percent"),
                          "negative_share": st.column_config.NumberColumn("Negative", format="percent"),
                          "won": st.column_config.NumberColumn("Won", format="%d"),
                          "at_risk": st.column_config.NumberColumn("At risk", format="%d"),
                          "open": st.column_config.NumberColumn("Open", format="%d"),
                          "opportunity": st.column_config.NumberColumn("Opportunity", format="%d",
                                                                       help="Open + at risk"),
                          "answers": st.column_config.NumberColumn("Answers in period")})
    rows = ev.selection.rows if ev and ev.selection else []
    pick = t.iloc[rows[0]]["topic"] if rows else t.iloc[0]["topic"]
    st.markdown(f"**Keywords behind “{pick}”** · click a topic above to change")
    d = kw[kw["topic"] == pick].sort_values("ai_volume", ascending=False)
    d["source"] = d["answers"].map(lambda n: "head term" if n == 0 else f"fan-out ({n} answers)")
    st.dataframe(d[["keyword", "ai_volume", "intent", "addressable", "source"]], hide_index=True,
                 use_container_width=True, column_config={
                     "ai_volume": st.column_config.NumberColumn("AI search volume", format="%d"),
                     "addressable": st.column_config.CheckboxColumn("Counted", help="Navigational searches aren't")})
