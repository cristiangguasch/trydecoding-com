"""🗣 LLM Mentions and 🔑 AI Keywords tabs (DataForSEO AI Optimization extras).

Both read their own tables (written by `trydecoding mentions` / `trydecoding ai-keywords`), so the period / market / topic
filters don't apply to them.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys

import altair as alt
import pandas as pd

from trydecoding import ai_data, categories, config, extract

BLUE, GREY = "#257de0", "#9c9c9c"


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [table]).fetchone()[0])


def _spawn(st, args: list[str], name: str) -> None:
    logs = config.ROOT / "data" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{name}_{dt.datetime.now():%Y%m%d-%H%M%S}.log"
    with open(log, "w") as f:
        subprocess.Popen([sys.executable, "-m", "trydecoding.cli", *args], cwd=config.ROOT, stdout=f, stderr=subprocess.STDOUT,
                         start_new_session=True)
    st.success(f"Started. Takes up to ~2 minutes; reload the page after that. Log: `{log.relative_to(config.ROOT)}`")


def _own_names() -> set[str]:
    s = config.load()
    own = next(b for b in s.brands if b.own)
    return {a.lower() for a in own.aliases + [own.name]}


# ---------------- 🗣 LLM Mentions ----------------
def mentions(st, con) -> None:
    t1, t2 = st.tabs(["📂 Category terms", "🔍 Searches"])
    with t1:
        category_terms(st, con)
    with t2:
        _searches(st, con)


def category_terms(st, con) -> None:
    d = categories.load()
    st.caption("Who real AI answers name for the **product categories** you want to own (\"AI visibility tool\", "
               "\"GEO tool\" …): one LLM Mentions search per term in `config/category_terms.yaml`, over "
               "DataForSEO's database of ChatGPT answers (US, English; last ~60 days). Only answers whose question or "
               "text use the term itself count. Each run is a dated snapshot: re-run monthly for the trend.")
    est = categories.estimate()
    with st.popover(f"▶ Run all {len(d['terms'])} terms"):
        st.write(f"{len(d['terms'])} searches, up to {d['limit']} answers each (highest AI search volume first).")
        st.caption(f"Cost: up to ${est:.2f} ($0.10 per term + $0.001 per answer). Takes a few minutes.")
        if st.button("Run now", type="primary", key="cat_run"):
            _spawn(st, ["category-mentions"], "category_mentions")
    m = categories.answers(con, d["terms"])
    if m.empty:
        st.info(f"No category searches yet. Click **Run all terms** above (up to ${est:.2f}), or run "
                "`uv run trydecoding category-mentions` (`--dry-run` first to see the cost).")
        st.dataframe(pd.DataFrame(d["terms"]), hide_index=True, use_container_width=True)
        return
    g = categories.brand_shares(m)
    own_name = config.load().own_brand
    comps = set(config.load().competitors)
    snaps = sorted(m["snapshot"].unique())
    pick = st.select_slider("Snapshot", options=snaps, value=snaps[-1], format_func=str) if len(snaps) > 1 else snaps[-1]
    # latest search per term on or before the picked snapshot
    last = m[m["snapshot"] <= pick].groupby("term")["snapshot"].max().rename("use").reset_index()
    cur = g.merge(last, left_on=["term", "snapshot"], right_on=["term", "use"])
    terms = (m.merge(last, left_on=["term", "snapshot"], right_on=["term", "use"])
              .groupby(["term", "category", "want"]).agg(answers=("answer", "size"), volume=("ai_search_volume", "sum"),
                                                         snapshot=("snapshot", "max")).reset_index())
    mine = cur[cur["brand"] == own_name].set_index("term")
    terms["you"] = terms["term"].map(mine["share"]).fillna(0)
    terms["you_volume"] = terms["term"].map(mine["volume_share"]).fillna(0)
    terms["you_rank"] = terms["term"].map(mine["avg_rank"])
    top = cur.sort_values("share", ascending=False).drop_duplicates("term").set_index("term")
    terms["leader"] = terms["term"].map(top["brand"])
    terms["leader_share"] = terms["term"].map(top["share"])
    rank_in = cur.assign(r=cur.groupby("term")["share"].rank(ascending=False, method="min"))
    terms["your_place"] = terms["term"].map(rank_in[rank_in["brand"] == own_name].set_index("term")["r"])
    want = terms[terms["want"]]

    k = st.columns(5)
    k[0].metric("Terms searched", f"{len(terms)}", help="Category terms with at least one search")
    k[1].metric("Answers", f"{int(terms['answers'].sum()):,}", help="Answers that use the term itself")
    k[2].metric("Named you", f"{(want['you'] * want['answers']).sum() / max(want['answers'].sum(), 1):.0%}",
                help="Share of answers for the categories you want (want: true) that name you")
    k[3].metric("You lead", f"{int((want['your_place'] == 1).sum())} of {len(want)}",
                help="Wanted categories where you're the brand named most often")
    k[4].metric("Avg. brand rank", f"#{want['you_rank'].mean():.1f}" if want["you_rank"].notna().any() else "–",
                help="Your average position among the brands named, where named")

    st.markdown("**Share of answers naming each brand** · you, the competitors and the most-named others")
    keep = [own_name] + [b for b in cur.groupby("brand")["named"].sum().sort_values(ascending=False).index
                         if b != own_name][:11]
    h = cur[cur["brand"].isin(keep)].copy()
    h["who"] = h["brand"].map(lambda b: "You" if b == own_name else ("Competitor" if b in comps else "Other"))
    order_t = terms.sort_values(["category", "volume"], ascending=[True, False])["term"].tolist()
    base = alt.Chart(h).encode(
        x=alt.X("brand:N", sort=keep, title=None, axis=alt.Axis(labelAngle=-35, labelOverlap=False, labelLimit=140,
                                                               orient="top")),
        y=alt.Y("term:N", sort=order_t, title=None, axis=alt.Axis(labelOverlap=False, labelLimit=220)))
    st.altair_chart((base.mark_rect(stroke="white", strokeWidth=2).encode(
        color=alt.Color("share:Q", scale=alt.Scale(scheme="blues", domain=[0, 1]), legend=alt.Legend(format="%", title="Share")),
        tooltip=["term", "brand", "who", alt.Tooltip("share:Q", format=".0%"), alt.Tooltip("named:Q", title="answers"),
                 alt.Tooltip("answers:Q", title="of"), alt.Tooltip("volume_share:Q", format=".0%", title="share of volume"),
                 alt.Tooltip("avg_rank:Q", format=".1f")])
        + base.mark_text(fontSize=10).encode(text=alt.Text("share:Q", format=".0%"),
                                              color=alt.condition("datum.share > 0.5", alt.value("white"), alt.value("#333"))))
        .properties(height=max(260, 30 * len(order_t))), use_container_width=True)

    st.markdown("**By term**")
    st.dataframe(terms.sort_values(["category", "volume"], ascending=[True, False]), hide_index=True,
                 use_container_width=True, column_order=["category", "term", "answers", "volume", "you", "you_volume",
                                                         "you_rank", "your_place", "leader", "leader_share", "snapshot"],
                 column_config={
                     "category": "Category", "term": "Term", "answers": "Answers",
                     "volume": st.column_config.NumberColumn("AI search volume", format="%d"),
                     "you": st.column_config.ProgressColumn("Named you", format="percent", min_value=0, max_value=1),
                     "you_volume": st.column_config.NumberColumn("Of volume", format="percent",
                                                                 help="Share of the AI search volume whose answer names you"),
                     "you_rank": st.column_config.NumberColumn("Your rank", format="#%.1f"),
                     "your_place": st.column_config.NumberColumn("Your place", format="%d",
                                                                 help="1 = you're the brand named most often"),
                     "leader": "Named most", "leader_share": st.column_config.NumberColumn("Its share", format="percent"),
                     "snapshot": "Searched"})
    if len(snaps) > 1:
        st.markdown("**Over time** · share of answers naming you, per snapshot")
        tr = g[g["brand"] == own_name]
        st.altair_chart(alt.Chart(tr).mark_line(point=True, strokeWidth=2).encode(
            x=alt.X("snapshot:T", title=None), y=alt.Y("share:Q", axis=alt.Axis(format="%"), title=None),
            color=alt.Color("term:N", title=None), tooltip=["term", "snapshot", alt.Tooltip("share:Q", format=".0%")]
        ).properties(height=260), use_container_width=True)
    term = st.selectbox("Read the answers for a term", order_t, key="cat_term")
    a = m[(m["term"] == term) & (m["snapshot"] == terms.set_index("term").loc[term, "snapshot"])]
    a = a.sort_values("ai_search_volume", ascending=False).assign(
        named_you=lambda x: x["brands"].map(lambda b: own_name in b),
        brands_named=lambda x: x["brands"].map(lambda b: " → ".join(b)))
    st.dataframe(a[["question", "ai_search_volume", "named_you", "brands_named"]], hide_index=True,
                 use_container_width=True, height=320, column_config={
                     "question": st.column_config.TextColumn("Question", width="large"),
                     "ai_search_volume": st.column_config.NumberColumn("AI search volume", format="%d"),
                     "named_you": st.column_config.CheckboxColumn("Names you"), "brands_named": "Brands named"})
    spent = con.execute("SELECT sum(cost) FROM llm_mention_searches WHERE lower(trim(keyword, '\"')) IN (SELECT unnest(?))",
                        [[t["term"].lower() for t in d["terms"]]]).fetchone()[0] or 0
    st.caption(f"Spent on category searches so far: ${spent:.2f}. Edit the terms in `config/category_terms.yaml`.")


def _searches(st, con) -> None:
    st.caption("Where your names come up in **DataForSEO's database of real AI answers** (ChatGPT: US, English; "
               "updated continuously, full refresh every ~60 days). These are not your tracked prompts: use it to find "
               "questions you don't track yet, and who and what gets named next to you. "
               "Price: $0.10 per search + $0.001 per answer returned.")
    with st.popover("🔍 New search"):
        kw = st.text_input("Name or keyword", placeholder="e.g. Decoding")
        c1, c2 = st.columns(2)
        llm = c1.selectbox("Platform", ["chat_gpt", "google"], format_func=lambda x: {
            "chat_gpt": "ChatGPT", "google": "Google AI Overviews"}[x])
        lim = c2.number_input("Answers to keep", 10, 1000, 1000, step=100, help="Highest AI search volume first")
        st.caption(f"Cost: up to ${0.10 + 0.001 * lim:.2f}")
        if st.button("Search", disabled=not kw.strip(), type="primary"):
            _spawn(st, ["mentions", kw.strip(), "--llm", llm, "--limit", str(int(lim))], "mentions")

    if not _has(con, "llm_mention_searches"):
        st.info("No searches yet. Use **New search**, or run `uv run trydecoding mentions \"Decoding\"`.")
        return
    srch = con.execute("""SELECT search_id, keyword, platform, searched_at, total_count, rows, cost
                          FROM llm_mention_searches ORDER BY searched_at DESC""").df()
    if srch.empty:
        st.info("No searches yet.")
        return
    srch["label"] = srch.apply(lambda r: f"{r['keyword']} · {'ChatGPT' if r['platform'] == 'chat_gpt' else 'Google AIO'}"
                                         f" · {r['searched_at']:%Y-%m-%d %H:%M}", axis=1)
    pick = st.multiselect("Searches", srch["label"].tolist(), default=srch.drop_duplicates(["keyword", "platform"])["label"].tolist(),
                          help="Several searches are combined; an answer found by more than one is shown once.")
    sel = srch[srch["label"].isin(pick)]
    if sel.empty:
        st.info("Pick at least one search.")
        return
    ids = sel["search_id"].tolist()
    m = con.execute("""SELECT s.keyword AS search, m.* FROM llm_mentions m JOIN llm_mention_searches s USING (search_id)
                       WHERE m.search_id IN (SELECT unnest(?))""", [ids]).df()
    if m.empty:
        st.info("These searches returned no answers.")
        return
    # one row per distinct answer; remember which searches found it
    found_by = m.groupby(["question", "answer"])["search"].agg(lambda x: ", ".join(sorted(set(x)))).rename("found_by")
    m = m.drop_duplicates(["question", "answer"]).merge(found_by.reset_index(), on=["question", "answer"])
    # DataForSEO's keyword match is loose (a brand that is also a common word returns unrelated answers),
    # so by default keep only answers that use one of your names (the same name matching as everywhere else).
    m["uses_name"] = [bool(extract.own_names(f"{q or ''} {a or ''}")) for q, a in zip(m["question"], m["answer"])]
    off = int((~m["uses_name"]).sum())
    if st.checkbox("Only answers that use one of your names", value=True, key="llm_m_real",
                   help="DataForSEO matches the words loosely: a brand that is also a common word "
                        "returns unrelated answers. This keeps answers whose question or text uses one of your names.") and off:
        m = m[m["uses_name"]]
        st.caption(f"Hiding {off:,} answers that don't use any of your names (unrelated uses of the word).")
    if m.empty:
        st.info("No answers use your names.")
        return
    own = _own_names()

    def own_rank(b):
        return next((i for i, x in enumerate(b, 1) if x.lower() in own), None)

    # DataForSEO brand entities -> brands (category labels such as "AI visibility tool" dropped)
    m["brand_entities"] = m["brand_entities"].map(lambda b: list(dict.fromkeys(
        c for c in (extract.canonical_entity(x) for x in (list(b) if b is not None else [])) if c)))
    m["your_rank"] = m["brand_entities"].map(own_rank)
    m["others"] = m["brand_entities"].map(lambda b: [x for x in (list(b) if b is not None else []) if x.lower() not in own])
    m["ai_search_volume"] = m["ai_search_volume"].fillna(0).astype(int)

    k = st.columns(5)
    k[0].metric("Answers in database", f"{int(sel['total_count'].fillna(0).sum()):,}",
                help="Total answers DataForSEO holds that match the selected searches, before the row limit and "
                     "before removing duplicates and answers that don't use your names")
    k[1].metric("Answers loaded", f"{len(m):,}", help="Highest AI search volume first, duplicates removed")
    k[2].metric("AI search volume", f"{m['ai_search_volume'].sum():,}",
                help="Sum of the monthly AI search volume of the loaded questions")
    named = m["your_rank"].notna()
    k[3].metric("Named as a brand", f"{named.mean():.0%}", help="Loaded answers where ChatGPT lists you as a brand "
                "entity (the rest mention the keyword, e.g. in the question or the text only)")
    k[4].metric("Avg. brand rank", f"#{m.loc[named, 'your_rank'].mean():.1f}" if named.any() else "–",
                help="Your position among the brands ChatGPT names in the answer (1 = first)")

    l, r = st.columns(2)
    with l:
        st.markdown("**Brands named alongside you** · answers that name each brand")
        b = m[["others"]].explode("others").dropna().value_counts().head(15).reset_index()
        b.columns = ["brand", "answers"]
        if not b.empty:
            st.altair_chart(alt.Chart(b).mark_bar(cornerRadiusEnd=4, color=BLUE).encode(
                x=alt.X("answers:Q", title=None), y=alt.Y("brand:N", sort="-x", title=None),
                tooltip=["brand", "answers"]), use_container_width=True)
    with r:
        st.markdown("**Most-cited domains** in these answers")
        d = m[["source_domains"]].explode("source_domains").dropna().value_counts().head(15).reset_index()
        d.columns = ["domain", "answers"]
        if not d.empty:
            st.altair_chart(alt.Chart(d).mark_bar(cornerRadiusEnd=4, color=BLUE).encode(
                x=alt.X("answers:Q", title=None), y=alt.Y("domain:N", sort="-x", title=None),
                tooltip=["domain", "answers"]), use_container_width=True)

    st.markdown("**Questions** · highest AI search volume first. Click a row to read the answer.")
    q = st.text_input("Filter questions", placeholder="e.g. vs, alternative, pricing", label_visibility="collapsed")
    v = m.sort_values("ai_search_volume", ascending=False)
    if q.strip():
        v = v[v["question"].str.contains(q.strip(), case=False, na=False)]
    v = v.reset_index(drop=True)
    v["Rank"] = v["your_rank"].map(lambda x: "" if pd.isna(x) else f"#{int(x)}")
    v["Brands named"] = v["brand_entities"].map(lambda b: " → ".join(list(b) if b is not None else []))
    v["trend"] = v["monthly_searches"].map(lambda s: [x.get("search_volume") or 0 for x in sorted(
        json.loads(s) if isinstance(s, str) else (s or []), key=lambda x: (x.get("year", 0), x.get("month", 0)))])
    v["last_seen"] = v["last_response_at"].str[:10]
    ev = st.dataframe(
        v[["question", "ai_search_volume", "trend", "Rank", "Brands named", "found_by", "last_seen"]],
        hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row", key="llm_m_tbl",
        column_config={
            "question": st.column_config.TextColumn("Question", width="large"),
            "ai_search_volume": st.column_config.NumberColumn("AI search volume", format="%d",
                                                              help="Estimated monthly AI searches for this question"),
            "trend": st.column_config.LineChartColumn("Last 12 months"),
            "Rank": st.column_config.TextColumn("Your rank", help="Your position among the brands named"),
            "found_by": st.column_config.TextColumn("Found by"),
            "last_seen": st.column_config.TextColumn("Last seen")})
    rows = ev.selection.rows if ev and ev.selection else []
    if rows:
        x = v.iloc[rows[0]]
        st.divider()
        st.subheader(x["question"])
        st.caption(f"{x['model_name']} · AI search volume {x['ai_search_volume']:,} · first seen "
                   f"{str(x['first_response_at'])[:10]} · last seen {x['last_seen']}")
        st.markdown(x["answer"] or "")
        srcs = json.loads(x["sources"]) if isinstance(x["sources"], str) else []
        if srcs:
            st.markdown("**Sources:** " + " · ".join(f"[{s.get('domain')}]({s.get('url')})" for s in srcs[:12]))
        if x["fan_out_queries"] is not None and len(x["fan_out_queries"]):
            st.markdown("**Fan-out queries:** " + "; ".join(x["fan_out_queries"]))

    st.caption(f"Spent on these searches: ${sel['cost'].fillna(0).sum():.2f}. "
               "Command line: `uv run trydecoding mentions \"Decoding\" --limit 1000`.")


# ---------------- 🔑 AI Keywords ----------------
def keywords(st, con) -> None:
    st.caption("**AI search volume**: DataForSEO's estimate of how often a keyword is asked to AI assistants each month "
               "(US, English), with the last 12 months. Estimated from Google's \"People also ask\" questions, so short "
               "searches work best. Price: $0.01 per request + $0.0001 per keyword.")
    kws = ai_data.read_keywords()
    est = ai_data.keyword_volume(kws, dry_run=True)
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    c1.markdown(f"Keyword list: `config/ai_keywords.txt` · **{len(kws)} keywords** · "
                f"cost to fetch: **${est['estimated_cost_usd']:.2f}**")
    with c2.popover("▶ Fetch volumes", disabled=not kws, use_container_width=True):
        st.markdown(f"Fetch AI search volume for **{len(kws)} keywords** for about "
                    f"**${est['estimated_cost_usd']:.2f}**?")
        if st.button("Fetch now", type="primary"):
            _spawn(st, ["ai-keywords"], "ai_keywords")

    if not _has(con, "ai_keyword_volume") or not con.execute("SELECT count(*) FROM ai_keyword_volume").fetchone()[0]:
        st.info("No keyword data yet. To start:\n"
                "1. Add keywords to `config/ai_keywords.txt`, one per line (e.g. *ai visibility tool*).\n"
                "2. Check the cost: `uv run trydecoding ai-keywords --dry-run`\n"
                "3. Fetch: **▶ Fetch volumes** above, or `uv run trydecoding ai-keywords`")
        return
    v = con.execute("""SELECT keyword, ai_search_volume, monthly, fetched_at FROM ai_keyword_volume
                       QUALIFY row_number() OVER (PARTITION BY keyword ORDER BY fetched_at DESC) = 1
                       ORDER BY ai_search_volume DESC NULLS LAST""").df()
    v["trend"] = v["monthly"].map(lambda s: [x.get("ai_search_volume") or 0 for x in sorted(
        json.loads(s) if isinstance(s, str) else (s or []), key=lambda x: (x.get("year", 0), x.get("month", 0)))])
    k = st.columns(3)
    k[0].metric("Keywords", f"{len(v):,}")
    k[1].metric("Total AI search volume", f"{int(v['ai_search_volume'].fillna(0).sum()):,}")
    k[2].metric("With no volume", f"{int((v['ai_search_volume'].fillna(0) == 0).sum()):,}")
    st.dataframe(v[["keyword", "ai_search_volume", "trend", "fetched_at"]], hide_index=True, use_container_width=True,
                 column_config={"ai_search_volume": st.column_config.NumberColumn("AI search volume", format="%d"),
                                "trend": st.column_config.LineChartColumn("Last 12 months"),
                                "fetched_at": st.column_config.DatetimeColumn("Fetched", format="YYYY-MM-DD")})


# ---------------- 🔍 Search Trends ----------------
_PALETTE = ["#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2", "#008a17", "#ec4647", "#9c9c9c"]


def _frames(d: pd.DataFrame, order: list[str]) -> dict[str, pd.DataFrame]:
    """One weekly table per group (rows = weeks, columns = keywords). Weeks Google leaves out count as 0."""
    out = {}
    for g in order:
        x = d[d["grp"] == g]
        if x.empty:
            continue
        w = x.pivot_table(index="date", columns="keyword", values="value", aggfunc="max").sort_index().fillna(0)
        out[g] = w
    return out


def link_scales(frames: dict[str, pd.DataFrame], weeks: int = 104) -> tuple[dict, dict]:
    """Factor per group that puts every group on the first group's scale, found through shared keywords.

    Google scales each request on its own, so a term that sits in two groups (the anchor, or a bridge term)
    gives the ratio between them: factor_B = factor_A * mean_A(term) / mean_B(term). The shared term with the
    largest smaller mean is used, since small integers are the coarsest. Returns (factors, info): info[group] is
    (linked through, its mean in the weaker group); groups that share nothing are left out of factors.
    """
    names = list(frames)
    if not names:
        return {}, {}
    means = {g: f.tail(weeks).mean() for g, f in frames.items()}
    factors, info = {names[0]: 1.0}, {names[0]: (None, None)}
    while True:
        best = None
        for a in list(factors):
            for b in names:
                if b in factors:
                    continue
                for k in set(means[a].index) & set(means[b].index):
                    lo = min(means[a][k], means[b][k])
                    if lo > 0 and (best is None or lo > best[0]):
                        best = (lo, a, b, k)
        if not best:
            break
        lo, a, b, k = best
        factors[b] = factors[a] * means[a][k] / means[b][k]
        info[b] = (k, round(lo, 1))
    return factors, info


def search_trends(st, con) -> None:
    """Google Trends (via DataForSEO) for the groups in config/search_trends.yaml. Reads its own tables."""
    from trydecoding import search_trends as stx
    cfg = stx.load_config()
    est = stx.run(dry_run=True)
    st.caption("**Google search interest over time** for the keyword groups in `config/search_trends.yaml`, from Google "
               "Trends through DataForSEO. Google scales each group of up to 5 terms on its own (0 to 100, 100 = the "
               "most searched term in the group at its peak). **One scale** links the groups through terms they share "
               f"(the anchor, {cfg['anchor'] or 'the first term'}, and bridge terms) so every brand and category sits on one chart. It is "
               "Google search, not ChatGPT: see AI Keywords for AI demand.")
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    c1.markdown(f"Groups: `config/search_trends.yaml` · **{est['groups']} groups, {est['keywords']} keywords, {est['requests']} requests** · "
                f"cost to refresh: **about ${est['estimated_cost_usd']:.2f}**")
    with c2.popover("▶ Refresh data", disabled=not cfg["groups"], use_container_width=True):
        st.markdown(f"Fetch **{est['groups']} groups** in {est['requests']} requests ({cfg['years']} years, US) for about "
                    f"**${est['estimated_cost_usd']:.2f}**?")
        if st.button("Fetch now", type="primary", key="trends_fetch"):
            _spawn(st, ["search-trends"], "search_trends")

    if not _has(con, "search_trends") or not con.execute("SELECT count(*) FROM search_trends").fetchone()[0]:
        st.info("No trend data yet. Check `config/search_trends.yaml`, then run `uv run trydecoding search-trends --dry-run` "
                "for the cost and `uv run trydecoding search-trends` to fetch (or **▶ Refresh data** above).")
        return
    d = con.execute("SELECT grp, keyword, date, value, fetched_at FROM search_trends").df()
    d["date"] = pd.to_datetime(d["date"])
    order = [g for g in cfg["groups"] if g in set(d["grp"])]
    frames = _frames(d, order)
    last = max(f.index.max() for f in frames.values())
    names = _own_names()
    own = {n for n in names if len(n) > 4}
    is_own = lambda k: k in names or any(o in k for o in own)  # noqa: E731
    anchor = cfg["anchor"]

    top = st.columns([2, 2, 2, 2, 2], vertical_alignment="bottom")
    mode = top[0].radio("View", ["One scale", "Within a group"], horizontal=True, key="trends_mode")
    sections = {k: [g for g in v if g in frames] for k, v in cfg["sections"].items()}
    sections = {k: v for k, v in sections.items() if v}
    section = top[1].selectbox("Show", ["All"] + list(sections), key="trends_section",
                               help="Your brand: every name and product name of yours. Competitors, Categories.")
    in_section = [g for g in order if section == "All" or g in sections.get(section, [])]
    span = top[2].selectbox("Range", ["Last 12 months", "Last 3 years", "Last 5 years"], key="trends_range")
    smooth = top[3].selectbox("Smoothing", ["None", "4-week average", "12-week average"], index=1, key="trends_smooth")
    n = {"4-week average": 4, "12-week average": 12}.get(smooth, 1)
    years = {"Last 12 months": 1, "Last 3 years": 3, "Last 5 years": 5}[span]

    if mode == "Within a group":
        grp = top[4].selectbox("Group", in_section, key="trends_group")
        w = frames[grp]
        kws = [k for k in cfg["groups"].get(grp, []) if k in w.columns]
        scaled = w[kws]
        axis = "Interest (0–100, within this group)"
        approx = {}
    else:
        factors, info = link_scales(frames)
        best = {}  # keyword -> (mean, group): read each term from the group where it is biggest (finest integers)
        for g, f in frames.items():
            if g not in factors:
                continue
            for k, m in f.tail(104).mean().items():
                if k not in best or m > best[k][0]:
                    best[k] = (m, g)
        scaled = pd.DataFrame({k: frames[g][k] * factors[g] for k, (m, g) in best.items()}).sort_index().fillna(0)
        # The anchor's own peak is 100 on this scale (it sits in most groups)
        ref = scaled[anchor].max() if anchor in scaled and scaled[anchor].max() > 0 else 100
        scaled = scaled * (100 / ref)
        shown_kws = {k for g in in_section for k in frames[g].columns}
        kws = [k for k in scaled.columns if k in shown_kws]
        axis = f"Index ({anchor}'s 5-year peak = 100)" if anchor in scaled else "Index (peak = 100)"
        approx = {k: info[g][1] for k, (m, g) in best.items() if g in info and info[g][1] is not None and info[g][1] < 5}
        unlinked = [g for g in in_section if g not in factors]
        if unlinked:
            st.caption("Not on the shared scale (no term in common with the other groups): " + ", ".join(unlinked)
                       + ". View them with **Within a group**.")

    rows = []
    for k in kws:
        s_ = scaled[k]
        now = s_[s_.index > last - pd.Timedelta(weeks=4)].mean()
        ago = s_[(s_.index > last - pd.Timedelta(weeks=56)) & (s_.index <= last - pd.Timedelta(weeks=52))].mean()
        sm = s_.rolling(n, min_periods=1).mean() if n > 1 else s_
        sm = sm[sm.index >= last - pd.DateOffset(years=years)]
        rows.append(dict(keyword=k, mine="yours" if is_own(k) else "", now=now, year_ago=ago,
                         change=(now / ago - 1) if ago and ago > 0 else None, peak=s_.max(),
                         low_precision="~" if k in approx else "", trend=list(sm.round(1))))
    t = pd.DataFrame(rows).sort_values("now", ascending=False).reset_index(drop=True)
    fmt = "%.0f" if mode == "Within a group" else "%.1f"
    st.dataframe(t, hide_index=True, use_container_width=True, height=min(520, 40 + 35 * len(t)), column_config={
        "keyword": "Keyword", "mine": "",
        "now": st.column_config.NumberColumn("Now (last 4 wks)", format=fmt),
        "year_ago": st.column_config.NumberColumn("Year ago", format=fmt),
        "change": st.column_config.NumberColumn("Change", format="percent", help="Now against the same weeks a year ago."),
        "peak": st.column_config.NumberColumn("Peak (5 yrs)", format=fmt),
        "low_precision": st.column_config.TextColumn("±", help="~ = linked to the scale through a tiny number (under 5 "
                                                     "of 100) in Google's data, so treat the level as approximate."),
        "trend": st.column_config.LineChartColumn("Trend (range)")})

    pick_default = ([anchor] if anchor in kws else []) + [
        k for k in t["keyword"] if k != anchor][:7 if section == "Your brand" else 5]
    picked = st.multiselect("Lines on the chart", kws, default=pick_default if mode == "One scale" else kws,
                            key=f"trends_pick_{mode}_{section}_{grp if mode == 'Within a group' else ''}")
    logscale = st.checkbox("Log scale", value=True, key="trends_log",
                           help="Makes small terms readable next to big ones.") if mode == "One scale" else False
    if picked:
        sm = scaled[picked].rolling(n, min_periods=1).mean() if n > 1 else scaled[picked]
        sm = sm[sm.index >= last - pd.DateOffset(years=years)]
        if logscale:
            sm = sm.clip(lower=0.1)
        long = sm.reset_index().melt("date", var_name="keyword", value_name="interest")
        others = iter(_PALETTE)
        colors = ["#257de0" if is_own(k) else next(others, "#9c9c9c") for k in picked]
        sel = alt.selection_point(fields=["keyword"], bind="legend")
        ch = alt.Chart(long).mark_line(strokeWidth=2).encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("interest:Q", title=axis, scale=alt.Scale(type="log" if logscale else "linear", zero=not logscale)),
            color=alt.Color("keyword:N", scale=alt.Scale(domain=picked, range=colors),
                            legend=alt.Legend(orient="bottom", title=None, columns=4)),
            opacity=alt.condition(sel, alt.value(1), alt.value(0.15)),
            tooltip=[alt.Tooltip("date:T", title="Week of"), "keyword:N", alt.Tooltip("interest:Q", format=".1f")]
        ).add_params(sel).properties(height=360)
        st.altair_chart(ch, use_container_width=True)
    runs = con.execute("SELECT sum(cost) FROM search_trend_runs").fetchone() if _has(con, "search_trend_runs") else (None,)
    st.caption(f"Weekly data to {last:%Y-%m-%d} · fetched {d['fetched_at'].max():%Y-%m-%d} · spent on trends so far: "
               f"${(runs[0] or 0):.2f}. Weeks too small for Google to report count as 0. Click a name in the legend "
               "to isolate a line. Command line: `uv run trydecoding search-trends`.")
