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
