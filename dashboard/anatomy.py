"""🔢 Answer breakdown tab: how many brands, domains and pages each AI platform / model puts in an answer.

Every number is given both ways: absolute (counts) and relative (per answer, % of answers, % of citations).
"Platform" is platform · model · data source, so the same ChatGPT seen through Profound and through DataForSEO's
scraper are compared side by side, and any new platform or model shows up on its own.
"""
from __future__ import annotations

import altair as alt
import pandas as pd

from trydecoding import metrics

LABEL = """CASE WHEN r.source = 'profound' THEN r.platform || ' · Profound'
              ELSE r.platform || ' · ' || coalesce(r.model, 'unknown model') || ' (DataForSEO)' END"""
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def _per_answer(con, f) -> pd.DataFrame:
    w, a = metrics._filters(f)
    return con.execute(f"""
        WITH c AS (SELECT run_id, count(*) AS citations, count(DISTINCT domain) AS domains,
                          count(DISTINCT url) AS pages FROM citations GROUP BY run_id)
        SELECT r.run_id, {LABEL} AS platform, len(coalesce(r.mentions, []::VARCHAR[])) AS brands,
               coalesce(c.citations, 0) AS citations, coalesce(c.domains, 0) AS domains, coalesce(c.pages, 0) AS pages
        FROM runs r LEFT JOIN c USING (run_id) WHERE {w}""", a).df()


def _distinct(con, f) -> pd.DataFrame:
    w, a = metrics._filters(f)
    b = con.execute(f"""SELECT {LABEL} AS platform, count(DISTINCT m) AS distinct_brands
                        FROM runs r, unnest(r.mentions) AS t(m) WHERE {w} GROUP BY 1""", a).df()
    c = con.execute(f"""SELECT {LABEL} AS platform, count(DISTINCT c.domain) AS distinct_domains,
                               count(DISTINCT c.url) AS distinct_pages
                        FROM citations c JOIN runs r USING (run_id) WHERE {w} GROUP BY 1""", a).df()
    return b.merge(c, on="platform", how="outer")


def _top(con, f, what: str, platform: str | None, n: int = 25) -> pd.DataFrame:
    w, a = metrics._filters(f)
    if platform:
        w += f" AND {LABEL} = ?"
        a = a + [platform]
    total = con.execute(f"SELECT count(*) FROM runs r WHERE {w}", a).fetchall()[0][0] or 1
    if what == "brands":
        d = con.execute(f"""SELECT m AS brand, count(DISTINCT r.run_id) AS answers
                            FROM runs r, unnest(r.mentions) AS t(m) WHERE {w}
                            GROUP BY 1 ORDER BY 2 DESC LIMIT {n}""", a).df()
        d["pct_answers"] = d["answers"] / total
        return d
    key = "domain" if what == "domains" else "url"
    extra = ", any_value(domain) AS domain, any_value(title) AS title" if what == "pages" else ""
    d = con.execute(f"""
        WITH x AS (SELECT c.domain, c.url, c.title, c.is_own, c.run_id
                   FROM citations c JOIN runs r USING (run_id) WHERE {w})
        SELECT {key}{extra}, bool_or(is_own) AS yours, count(*) AS citations, count(DISTINCT run_id) AS answers,
               count(*)::DOUBLE / (SELECT count(*) FROM x) AS pct_citations
        FROM x GROUP BY {key} ORDER BY citations DESC LIMIT {n}""", a).df()
    d["pct_answers"] = d["answers"] / total
    return d


def render(st, con, F: dict) -> None:
    st.caption("How many **brands**, **domains** and **pages** each platform and model puts in an answer, in the "
               "selected period and filters. Brands = brands named in the answer, as each source reports them "
               "(category labels like \"AI visibility tool\" don't count). Domains = distinct websites cited; "
               "pages = distinct URLs cited.")
    pa = _per_answer(con, F)
    if pa.empty:
        st.info("No answers in this range.")
        return
    g = pa.groupby("platform")
    s = pd.DataFrame({
        "answers": g.size(),
        "brands_named": g["brands"].sum(), "brands_per_answer": g["brands"].mean(),
        "pct_with_brands": g["brands"].apply(lambda x: (x > 0).mean()),
        "citations": g["citations"].sum(), "domains_per_answer": g["domains"].mean(),
        "pages_per_answer": g["pages"].mean(), "pct_with_citations": g["citations"].apply(lambda x: (x > 0).mean()),
    }).reset_index().merge(_distinct(con, F), on="platform", how="left")
    s["pct_of_answers"] = s["answers"] / s["answers"].sum()
    platforms = list(s.sort_values("answers", ascending=False)["platform"])
    colors = alt.Scale(domain=platforms, range=PALETTE[:len(platforms)])

    k = st.columns(4)
    k[0].metric("Answers", f"{len(pa):,}", help=f"{len(platforms)} platform / model combination(s)")
    k[1].metric("Brands per answer", f"{pa['brands'].mean():.1f}", help=f"{pa['brands'].sum():,} brand mentions")
    k[2].metric("Domains per answer", f"{pa['domains'].mean():.1f}", help=f"{pa['citations'].sum():,} citations")
    k[3].metric("Pages per answer", f"{pa['pages'].mean():.1f}")

    st.markdown("**By platform / model**")
    cols = ["platform", "answers", "pct_of_answers", "brands_named", "brands_per_answer", "pct_with_brands",
            "distinct_brands", "citations", "domains_per_answer", "distinct_domains", "pages_per_answer",
            "distinct_pages", "pct_with_citations"]
    num = lambda t, f="%.1f": st.column_config.NumberColumn(t, format=f)  # noqa: E731
    pct = lambda t, h=None: st.column_config.NumberColumn(t, format="percent", help=h)  # noqa: E731
    st.dataframe(s[cols], hide_index=True, use_container_width=True, column_config={
        "platform": "Platform · model", "answers": num("Answers", "%d"), "pct_of_answers": pct("% of answers"),
        "brands_named": num("Brand mentions", "%d"), "brands_per_answer": num("Brands / answer"),
        "pct_with_brands": pct("% naming a brand"), "distinct_brands": num("Distinct brands", "%d"),
        "citations": num("Citations", "%d"), "domains_per_answer": num("Domains / answer"),
        "distinct_domains": num("Distinct domains", "%d"), "pages_per_answer": num("Pages / answer"),
        "distinct_pages": num("Distinct pages", "%d"), "pct_with_citations": pct("% with citations")})

    st.markdown("**How many per answer** · share of each platform's answers (hover for counts)")
    c = st.columns(3)
    for col, (field, title) in zip(c, [("brands", "Brands named"), ("domains", "Domains cited"),
                                       ("pages", "Pages cited")]):
        d = pa.assign(n=pa[field].clip(upper=15)).groupby(["platform", "n"]).size().rename("answers").reset_index()
        d["share"] = d["answers"] / d.groupby("platform")["answers"].transform("sum")
        d["bucket"] = d["n"].map(lambda x: "15+" if x >= 15 else str(int(x)))
        order = [str(i) for i in range(15)] + ["15+"]
        with col:
            st.markdown(f"*{title}*")
            st.altair_chart(alt.Chart(d).mark_bar(cornerRadiusEnd=2).encode(
                x=alt.X("bucket:N", sort=order, title=f"{title.split()[0]} per answer", axis=alt.Axis(labelAngle=0)),
                xOffset=alt.XOffset("platform:N", sort=platforms),
                y=alt.Y("share:Q", axis=alt.Axis(format="%"), title=None),
                color=alt.Color("platform:N", scale=colors, title=None,
                                legend=alt.Legend(orient="top", direction="vertical", labelLimit=300)),
                tooltip=[alt.Tooltip("platform:N", title="Platform"), alt.Tooltip("bucket:N", title=title),
                         alt.Tooltip("answers:Q", title="Answers", format=","),
                         alt.Tooltip("share:Q", title="Share of answers", format=".1%")]),
                use_container_width=True)

    st.markdown("**Top brands, domains and pages**")
    pick = st.selectbox("Platform / model", ["All"] + platforms, key="anatomy_platform")
    p = None if pick == "All" else pick
    t1, t2, t3 = st.tabs(["Brands named", "Domains cited", "Pages cited"])
    pctc = st.column_config.NumberColumn
    with t1:
        st.dataframe(_top(con, F, "brands", p), hide_index=True, use_container_width=True, column_config={
            "brand": "Brand", "answers": pctc("Answers naming it", format="%d"),
            "pct_answers": pctc("% of answers", format="percent")})
    with t2:
        st.dataframe(_top(con, F, "domains", p), hide_index=True, use_container_width=True, column_config={
            "domain": "Domain", "yours": st.column_config.CheckboxColumn("Yours"),
            "citations": pctc("Citations", format="%d"), "answers": pctc("Answers citing it", format="%d"),
            "pct_citations": pctc("% of citations", format="percent"),
            "pct_answers": pctc("% of answers", format="percent")})
    with t3:
        st.dataframe(_top(con, F, "pages", p), hide_index=True, use_container_width=True, column_config={
            "url": st.column_config.LinkColumn("Page"), "domain": "Domain", "title": "Title",
            "yours": st.column_config.CheckboxColumn("Yours"), "citations": pctc("Citations", format="%d"),
            "answers": pctc("Answers citing it", format="%d"),
            "pct_citations": pctc("% of citations", format="percent"),
            "pct_answers": pctc("% of answers", format="percent")})
