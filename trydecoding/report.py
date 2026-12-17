"""Markdown report for a date range: insights, data and recommendations.

`build(con, F, PREV)` takes the same filter dict the dashboard uses (start, end, region, topic, goal, persona) and an
optional comparison filter, and returns one markdown string. Everything is computed from `metrics`, so the numbers
match the dashboard. The recommendations are rules over those numbers (and the per-prompt actions from
`trydecoding/actions.py`), not model output.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from . import annotations, config, metrics

TIER_LABEL = {"championed": "Championed", "shortlisted": "Shortlisted", "neutral": "Neutral", "mixed": "Mixed",
              "discouraged": "Discouraged", "not_mentioned": "Not mentioned", "unscored": "Not scored yet"}


def _pct(x, d: int = 1) -> str:
    return "–" if x is None or pd.isna(x) else f"{x * 100:.{d}f}%"


def _pp(cur, prev) -> str:
    """Change in percentage points, signed."""
    if cur is None or prev is None or pd.isna(cur) or pd.isna(prev):
        return "–"
    d = (cur - prev) * 100
    return f"{d:+.1f} pp"


def _num(x, d: int = 1) -> str:
    return "–" if x is None or pd.isna(x) else f"{x:.{d}f}"


def _table(headers: list[str], rows: list[list]) -> str:
    if not rows:
        return "_No data._\n"
    esc = lambda v: str(v).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(esc(v) for v in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def _filter_line(F: dict) -> str:
    bits = [f"{F['start']} → {F['end']}"]
    bits.append(", ".join(F["region"]) if F.get("region") else "all markets")
    bits.append(f"{len(F['topic'])} topics" if F.get("topic") else "all topics")
    if F.get("goal"):
        bits.append("goals: " + ", ".join(F["goal"]))
    if F.get("persona"):
        bits.append("personas: " + ", ".join(F["persona"]))
    return " · ".join(bits)


def _topic_table(con, F: dict) -> pd.DataFrame:
    w, a = metrics._filters(F)
    return con.execute(f"""
        SELECT r.topic, count(*) AS answers, avg(r.mentioned::INT) AS visibility, avg(r.position) AS avg_position
        FROM runs r WHERE {w} AND r.topic IS NOT NULL GROUP BY 1 HAVING count(*) >= 5
        ORDER BY visibility DESC""", a).fetchdf()


def _insights(k: dict, kp: dict | None, comp: pd.DataFrame, kinds: pd.DataFrame, topics: pd.DataFrame,
              acc: pd.DataFrame, own: str) -> list[str]:
    out: list[str] = []
    v = k["visibility"]
    if v is None or not k["answers"]:
        return ["No answers in this period and filter selection."]
    if kp and kp.get("visibility") is not None and kp["answers"]:
        d = (v - kp["visibility"]) * 100
        trend = "up" if d > 0.5 else "down" if d < -0.5 else "flat"
        out.append(f"Visibility is **{_pct(v)}**, {trend} {abs(d):.1f} pp against the comparison period "
                   f"({_pct(kp['visibility'])}).")
    else:
        out.append(f"Visibility is **{_pct(v)}** across {k['answers']:,} answers.")
    if k.get("avg_position") is not None and not pd.isna(k["avg_position"]):
        out.append(f"When named, {own} sits at an average position of **{_num(k['avg_position'])}** among the brands listed.")
    rivals = comp[comp["brand"] != own]
    if not comp.empty and not rivals.empty:
        top = rivals.iloc[0]
        me = comp[comp["brand"] == own]
        if not me.empty and top["visibility"] > me.iloc[0]["visibility"]:
            out.append(f"**{top['brand']}** is named more often than {own} ({_pct(top['visibility'])} vs "
                       f"{_pct(me.iloc[0]['visibility'])} of answers).")
        elif not me.empty:
            out.append(f"{own} leads the field; the nearest rival is **{top['brand']}** at {_pct(top['visibility'])}.")
    if k.get("positive_share") is not None:
        out.append(f"Of answers the judge scored, **{_pct(k['positive_share'])}** recommend {own} (championed or "
                   f"shortlisted) and **{_pct(k['negative_share'])}** frame it negatively (mixed or discouraged).")
    if not topics.empty and len(topics) >= 2:
        best, worst = topics.iloc[0], topics.iloc[-1]
        out.append(f"Strongest topic: **{best['topic']}** ({_pct(best['visibility'])}). Weakest: "
                   f"**{worst['topic']}** ({_pct(worst['visibility'])}).")
    if k.get("citation_share") is not None and not pd.isna(k["citation_share"]):
        out.append(f"**{_pct(k['citation_share'])}** of citations point to your own domains.")
    wrong = acc[acc["verdict"].isin(["incorrect", "outdated"])] if not acc.empty else acc
    if not wrong.empty:
        out.append(f"ChatGPT made **{int(wrong['times'].sum())}** wrong or outdated claims about {own} "
                   f"({len(wrong)} distinct).")
    return out


def _recommendations(k: dict, kp: dict | None, comp: pd.DataFrame, kinds: pd.DataFrame, topics: pd.DataFrame,
                     acc: pd.DataFrame, prompts: pd.DataFrame, own: str) -> list[tuple[str, str]]:
    """(headline, detail) pairs, most urgent first."""
    recs: list[tuple[str, str]] = []
    wrong = acc[acc["verdict"].isin(["incorrect", "outdated"])] if not acc.empty else acc
    if not wrong.empty:
        top = wrong.sort_values("times", ascending=False).iloc[0]
        share = (wrong["own_cited_share"] * wrong["times"]).sum() / wrong["times"].sum()
        where = ("your own pages were cited in most of them, so check those pages first" if share >= 0.5
                 else "they mostly came from third-party sources, so the fix is outreach and corrected docs/schema")
        recs.append(("Fix inaccurate claims",
                     f"\"{top['claim']}\" ({top['verdict']}) appeared {int(top['times'])} times; {where}."))
    neg = k.get("negative_share")
    if neg is not None and neg >= 0.1:
        recs.append(("Address negative framing",
                     f"{_pct(neg)} of scored answers frame {own} as mixed or discouraged. Open the Tier ladder for "
                     "the quotes and fix the sources they rely on."))
    if kp and kp.get("visibility") is not None and k["visibility"] is not None \
            and (k["visibility"] - kp["visibility"]) * 100 <= -2:
        recs.append(("Investigate the visibility drop",
                     f"Visibility fell {abs((k['visibility'] - kp['visibility']) * 100):.1f} pp. Compare the weekly "
                     "table below with the annotations and with the prompts whose action is Refresh or Create."))
    if not topics.empty:
        weak = topics[topics["visibility"] < 0.5 * max(k["visibility"] or 0, 0.01)].tail(3)
        if not weak.empty:
            recs.append(("Build content for weak topics",
                         "Visibility is well below your average in: " + ", ".join(
                             f"{r.topic} ({_pct(r.visibility, 0)})" for r in weak.itertuples()) + "."))
    if not kinds.empty:
        third = kinds[~kinds["kind"].str.startswith(("own", "docs", "competitor"))]
        lists = third[third["kind"].isin(["listicle/comparison", "review", "community"])]["n"].sum()
        tot = kinds["n"].sum()
        if tot and lists / tot >= 0.2:
            recs.append(("Earn a place in third-party lists and reviews",
                         f"{_pct(lists / tot, 0)} of citations are listicles, comparisons, reviews or community "
                         "threads. See the top cited domains below and pitch the ones that leave you out."))
    if not comp.empty:
        rivals = comp[comp["brand"] != own]
        me = comp[comp["brand"] == own]
        if not rivals.empty and not me.empty and rivals.iloc[0]["visibility"] > me.iloc[0]["visibility"]:
            recs.append((f"Win against {rivals.iloc[0]['brand']}",
                         f"It is named in {_pct(rivals.iloc[0]['visibility'], 0)} of answers vs your "
                         f"{_pct(me.iloc[0]['visibility'], 0)}. Publish head-to-head comparison pages and check the "
                         "prompts below where it is named and you are not."))
    if not prompts.empty and "action" in prompts:
        todo = prompts[prompts["action"].notna() & (prompts["priority"] <= 2)]
        if len(todo):
            counts = todo["action"].value_counts()
            recs.append(("Work the priority prompts",
                         "Priority 1-2 actions: " + ", ".join(f"{n} × {a}" for a, n in counts.items()) +
                         ". The list is below."))
    if k.get("claims_checked") == 0 or k.get("positive_share") is None:
        recs.append(("Run the judge", "Some answers aren't scored yet, so tier and accuracy are incomplete. "
                                      "Run `uv run trydecoding analyze`."))
    return recs or [("Keep going", "Nothing needs urgent attention in this period.")]


def build(con, F: dict, PREV: dict | None = None, max_prompts: int = 15) -> str:
    """Markdown report for the period in F, compared with PREV when given. Call metrics.apply_views first."""
    S = config.load()
    own = S.own_brand
    k = metrics.kpis(con, F)
    kp = metrics.kpis(con, PREV) if PREV else None
    comp = metrics.competitors(con, F, top=10)
    kinds = metrics.citation_kinds(con, F)
    doms = metrics.citation_domains(con, F, top=10)
    tiers = metrics.tiers(con, F)
    acc = metrics.accuracy_issues(con, F)
    weekly = metrics.daily(con, F, grain="week")
    topics = _topic_table(con, F)
    prompts = metrics.prompts_table(con, F)
    fan = metrics.fanout(con, F, top=10)

    L: list[str] = []
    L.append(f"# AI visibility report: {own}")
    L.append(f"_{_filter_line(F)}_  \n_Generated {dt.date.today()}"
             + (f" · compared with {PREV['start']} → {PREV['end']}_" if PREV else "_") + "\n")

    L.append("## Summary\n")
    L += [f"- {x}" for x in _insights(k, kp, comp, kinds, topics, acc, own)]
    L.append("")

    L.append("## Recommendations\n")
    for i, (h, d) in enumerate(_recommendations(k, kp, comp, kinds, topics, acc, prompts, own), 1):
        L.append(f"{i}. **{h}.** {d}")
    L.append("")

    L.append("## Key metrics\n")
    rows = []
    for name, key, kind in [("Answers", "answers", "n"), ("Visibility", "visibility", "pct"),
                            ("Share of voice", "share_of_voice", "pct"), ("Average position (lower is better)",
                                                                          "avg_position", "pos"),
                            ("Citation share", "citation_share", "pct"), ("Recommended (positive tiers)",
                                                                          "positive_share", "pct"),
                            ("Framed negatively", "negative_share", "pct"), ("Claim accuracy", "accuracy", "pct")]:
        c, p = k.get(key), (kp or {}).get(key)
        if kind == "n":
            rows.append([name, f"{c:,}" if c is not None else "–", f"{p:,}" if p is not None else "–", "–"])
        elif kind == "pos":
            ch = "–" if c is None or p is None or pd.isna(c) or pd.isna(p) else f"{c - p:+.2f}"
            rows.append([name, _num(c, 2), _num(p, 2), ch])
        else:
            rows.append([name, _pct(c), _pct(p), _pp(c, p)])
    L.append(_table(["Metric", "This period", "Comparison", "Change"], rows))

    L.append("## Recommendation tiers\n")
    t = tiers.groupby("tier")["n"].sum()
    tot = t.sum()
    L.append(_table(["Tier", "Answers", "Share"],
                    [[TIER_LABEL[x], int(t[x]), _pct(t[x] / tot)] for x in metrics.TIER_ORDER
                     if x in t.index and tot]))

    if not weekly.empty:
        L.append("## Trend by week\n")
        L.append(_table(["Week of", "Answers", "Visibility", "Share of voice", "Avg. position", "Citation share"],
                        [[str(r.date)[:10], int(r.answers), _pct(r.visibility), _pct(r.share_of_voice),
                          _num(r.avg_position), _pct(r.citation_share)] for r in weekly.itertuples()]))

    if not topics.empty:
        L.append("## Visibility by topic\n")
        L.append("Topics with at least 5 answers, best first.\n")
        L.append(_table(["Topic", "Answers", "Visibility", "Avg. position"],
                        [[r.topic, int(r.answers), _pct(r.visibility), _num(r.avg_position)]
                         for r in topics.itertuples()]))

    L.append("## Competitors\n")
    L.append(_table(["Brand", "Answers naming it", "Visibility", "Share of voice", "Avg. position"],
                    [[("**" + r.brand + "**") if r.brand == own else r.brand, int(r.answers_named),
                      _pct(r.visibility), _pct(r.share_of_voice), _num(r.avg_position)] for r in comp.itertuples()]))

    L.append("## Citations\n")
    if not kinds.empty:
        kt = kinds["n"].sum()
        L.append(_table(["Kind", "Citations", "Share"], [[("**" + r.kind + "**") if str(r.kind).startswith("own") else r.kind,
                                      (f"**{int(r.n)}**" if str(r.kind).startswith("own") else int(r.n)),
                                      (f"**{_pct(r.n / kt)}**" if str(r.kind).startswith("own") else _pct(r.n / kt))]
                                     for r in kinds.itertuples()]))
    L.append("Top cited domains:\n")
    L.append(_table(["Domain", "Brand", "Kind", "Citations", "Prompts"],
                    [[("**" + r.domain + "** (yours)") if r.own else r.domain, r.brand if pd.notna(r.brand) else "–", r.kind if pd.notna(r.kind) else "–",
                      int(r.citations), int(r.prompts)] for r in doms.itertuples()]))

    L.append("## Accuracy\n")
    if acc.empty:
        L.append("_No claims checked in this period._\n")
    else:
        sums = acc.groupby("verdict")["times"].sum()
        L.append(_table(["Verdict", "Claims"], [[v.capitalize(), int(sums.get(v, 0))]
                                                 for v in ["correct", "incorrect", "outdated", "unverifiable"]]))
        wrong = acc[acc["verdict"].isin(["incorrect", "outdated"])].head(10)
        if not wrong.empty:
            L.append("Wrong or outdated claims:\n")
            L.append(_table(["Verdict", "Claim", "Times", "Your page cited", "Last seen"],
                            [[r.verdict, r.claim, int(r.times), _pct(r.own_cited_share, 0), str(r.last_seen)[:10]]
                             for r in wrong.itertuples()]))

    if not prompts.empty and "action" in prompts:
        todo = prompts[prompts["action"].notna()].sort_values(["priority", "visibility_period"]).head(max_prompts)
        counts = prompts["action"].value_counts()
        L.append("## Actions by prompt\n")
        L.append("Action mix across prompts (latest answer per prompt and market): "
                 + ", ".join(f"{a} {n}" for a, n in counts.items()) + ".\n")
        L.append(f"Top {len(todo)} by priority (1 = most urgent):\n")
        L.append(_table(["Prio", "Action", "Prompt", "Tier", "Visibility", "What to do"],
                        [[int(r.priority), r.action, r.prompt, TIER_LABEL.get(r.tier, r.tier),
                          _pct(r.visibility_period, 0), r.detail] for r in todo.itertuples()]))

    if not fan.empty:
        L.append("## Fan-out queries\n")
        L.append("Searches ChatGPT ran most often to build its answers (DataForSEO answers only):\n")
        L.append(_table(["Query", "Times", "Prompts", "Visibility when run"],
                        [[r.query, int(r.times), int(r.prompts), _pct(r.visibility_when_run, 0)]
                         for r in fan.itertuples()]))

    ann = annotations.load()
    ann = ann[(ann["date"] >= pd.Timestamp(F["start"])) & (ann["date"] <= pd.Timestamp(F["end"]))]
    if not ann.empty:
        L.append("## Annotations in this period\n")
        L.append(_table(["Date", "Event", "Kind", "Note"],
                        [[str(r.date)[:10], r.label, r.kind or "", r.note or ""] for r in ann.fillna("").itertuples()]))

    L.append("## Data notes\n")
    chg = con.execute("SELECT min(run_date) FROM runs WHERE source='dataforseo'").fetchone()[0]
    L.append(f"- Sources: Profound history and DataForSEO from {chg or 'n/a'}. Mention and position definitions differ "
             "slightly between them, so compare across the switch with care.")
    L.append("- Tier and accuracy come from the Claude judge and cover only answers that name you.")
    L.append("- Recommendations are rule-based on the numbers above; check them against context before acting.")
    return "\n".join(L) + "\n"
