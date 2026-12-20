"""Metric queries shared by the dashboard and CLI.

Profound-compatible metrics (same definitions for both sources):
- Visibility score  = share of answers that name your brand
- Share of voice    = your brand mentions / all brand mentions (each source's own brand list)
- Share of voice, same list = the same, counting only brands.yaml brands found in the answer text, identically
  for Profound and DataForSEO (so the two sources are comparable)
- Average position  = mean rank of your brand among brands named (1 = first), when named
- Citation share    = citations pointing to your domains / all citations
New metrics: recommendation tier mix (positive / negative share), accuracy rate, fan-out queries, actions.
"""
from __future__ import annotations

import pandas as pd

from . import config

POSITIVE = ("championed", "shortlisted")
NEGATIVE = ("mixed", "discouraged")
TIER_ORDER = ["championed", "shortlisted", "neutral", "mixed", "discouraged", "not_mentioned", "unscored"]


def _filters(f: dict, alias: str = "r") -> tuple[str, list]:
    w, a = [f"{alias}.run_date BETWEEN ? AND ?"], [f["start"], f["end"]]
    for key in ("region", "topic", "goal", "persona"):
        if f.get(key):
            w.append(f"{alias}.{key} IN (SELECT unnest(?))"); a.append(list(f[key]))
    if f.get("source"):
        w.append(f"{alias}.source = ?"); a.append(f["source"])
    return " AND ".join(w), a


def daily(con, f: dict, grain: str = "day") -> pd.DataFrame:
    own = config.load().own_brand
    w, a = _filters(f)
    bucket = "r.run_date" if grain == "day" else f"date_trunc('{grain}', r.run_date)::DATE"
    return con.execute(f"""
        WITH c AS (SELECT run_id, count(*) n, count(*) FILTER (is_own) own FROM citations GROUP BY run_id)
        SELECT {bucket} AS date, any_value(r.source) AS source,
               count(*) AS answers,
               avg(r.mentioned::INT) AS visibility,
               sum(list_contains(r.mentions, ?)::INT)::DOUBLE
                 / nullif(sum(len(r.mentions)), 0) AS share_of_voice,
               sum((r.mentioned AND list_contains(coalesce(rb.brands, []::VARCHAR[]), ?))::INT)::DOUBLE
                 / nullif(sum(len(list_filter(coalesce(rb.brands, []::VARCHAR[]), lambda x: x <> ?))
                              + (r.mentioned AND list_contains(coalesce(rb.brands, []::VARCHAR[]), ?))::INT), 0) AS share_of_voice_same,
               avg(r.position) AS avg_position,
               avg(CASE WHEN r.mentioned THEN list_position(rb.brands, ?) END) AS avg_position_same,
               sum(coalesce(c.own, 0))::DOUBLE / nullif(sum(coalesce(c.n, 0)), 0) AS citation_share
        FROM runs r LEFT JOIN c USING (run_id) LEFT JOIN run_names rb USING (run_id)
        WHERE {w}
        GROUP BY 1 ORDER BY 1""", [own, own, own, own, own, *a]).fetchdf()


def kpis(con, f: dict) -> dict:
    own = config.load().own_brand
    w, a = _filters(f)
    row = con.execute(f"""
        WITH c AS (SELECT run_id, count(*) n, count(*) FILTER (is_own) own FROM citations GROUP BY run_id)
        SELECT count(*), avg(r.mentioned::INT),
               sum(list_contains(r.mentions, ?)::INT)::DOUBLE / nullif(sum(len(r.mentions)), 0),
               avg(r.position),
               sum(coalesce(c.own,0))::DOUBLE / nullif(sum(coalesce(c.n,0)),0),
               sum((r.mentioned AND list_contains(coalesce(rb.brands, []::VARCHAR[]), ?))::INT)::DOUBLE
                 / nullif(sum(len(list_filter(coalesce(rb.brands, []::VARCHAR[]), lambda x: x <> ?))
                              + (r.mentioned AND list_contains(coalesce(rb.brands, []::VARCHAR[]), ?))::INT), 0),
               avg(CASE WHEN r.mentioned THEN list_position(rb.brands, ?) END)
        FROM runs r LEFT JOIN c USING (run_id) LEFT JOIN run_names rb USING (run_id) WHERE {w}""",
        [own, own, own, own, own, *a]).fetchone()
    t = tiers(con, f, by_date=True)
    # Tier shares only count days the judge has scored (so unscored history doesn't dilute them), over every
    # answer with a known tier on those days, not-mentioned included.
    graded_days = t[~t.tier.isin(["unscored", "not_mentioned"])].groupby("date")["n"].sum()
    t = t[t.date.isin(graded_days[graded_days > 0].index)]
    scored = t[t.tier != "unscored"]["n"].sum()
    pos = float(t[t.tier.isin(POSITIVE)]["n"].sum())
    neg = float(t[t.tier.isin(NEGATIVE)]["n"].sum())
    acc = con.execute(f"""
        SELECT count(*) FILTER (verdict='correct'), count(*) FILTER (verdict IN ('correct','incorrect','outdated'))
        FROM claims cl JOIN runs r USING (run_id) WHERE {w}""", a).fetchone()
    return dict(answers=row[0], visibility=row[1], share_of_voice=row[2], avg_position=row[3], citation_share=row[4],
                share_of_voice_same=row[5], avg_position_same=row[6],
                positive_share=(pos / scored) if scored else None, negative_share=(neg / scored) if scored else None,
                accuracy=(acc[0] / acc[1]) if acc[1] else None, claims_checked=acc[1])


def tiers(con, f: dict, by_date: bool = False) -> pd.DataFrame:
    w, a = _filters(f)
    own = config.load().own_brand
    d = "r.run_date AS date," if by_date else ""
    g = "1, 2" if by_date else "1"
    return con.execute(f"""
        SELECT {d} coalesce(j.tier, CASE WHEN r.mentioned THEN 'unscored' ELSE 'not_mentioned' END) AS tier, count(*) AS n
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ?
        WHERE {w} GROUP BY {g}""", [own, *a]).fetchdf()


def competitors(con, f: dict, top: int = 15) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""
        WITH m AS (
            SELECT r.run_id, unnest(r.mentions) AS brand, generate_subscripts(r.mentions, 1) AS pos
            FROM runs r WHERE {w}),
        tot AS (SELECT count(*) AS answers FROM runs r WHERE {w}),
        allm AS (SELECT count(*) AS n FROM m)
        SELECT brand, count(DISTINCT run_id) AS answers_named,
               count(DISTINCT run_id)::DOUBLE / any_value(tot.answers) AS visibility,
               count(*)::DOUBLE / any_value(allm.n) AS share_of_voice,
               avg(pos) AS avg_position
        FROM m, tot, allm GROUP BY brand ORDER BY answers_named DESC LIMIT {int(top)}""", a + a).fetchdf()


REC_TIERS = ["championed", "shortlisted", "neutral", "mixed", "discouraged", "not_mentioned"]
# Weighted score: being THE pick counts double being one of a few options; neutral, mixed, discouraged and not
# mentioned count nothing (a warning is not a win).
REC_WEIGHTS = {"championed": 1.0, "shortlisted": 0.5}
# A competitor graded in fewer than this share of the answers that name it is shown as an estimate ("est.").
EST_COVERAGE = 0.9


def recommendation_share(con, f: dict, demand: dict | None = None, min_judged: int = 30,
                         min_topic_judged: int = 10) -> pd.DataFrame:
    """Recommendation share per brand: the share of answers that champion or shortlist it, with its tier breakdown,
    plus a weighted score.

    Only days the judge has scored count, as in kpis(). Yours is exact: every answer has a tier, not-mentioned included.
    A competitor's is how often it is named (from every answer) x its tier mix in the answers where the judge graded
    it. With judge.competitors_everywhere the judge grades competitors in every answer, so that is a measurement;
    before it (or for brands past the per-answer cap) only answers naming you were graded, so it is an estimate.
    `coverage` = graded answers / answers naming the brand, to tell the two apart. Brands graded fewer than
    `min_judged` times are left out.

    weighted: per topic, the average of REC_WEIGHTS over its answers, then averaged over topics weighted by
    `demand` (topic -> monthly AI searches, from the AI TAM); topics without demand are left out. Without demand,
    every answer counts the same. A competitor's per-topic tier mix falls back to its overall mix where it was graded
    fewer than `min_topic_judged` times in that topic.
    Columns: brand, own, judged, coverage, one share per tier, rec_share, weighted; best rec_share first.
    """
    cfg = config.load()
    own, comp = cfg.own_brand, cfg.competitors
    t = tiers(con, f, by_date=True)
    graded = t[~t.tier.isin(["unscored", "not_mentioned"])].groupby("date")["n"].sum()
    days = [d for d, n in graded.items() if n > 0]
    if not days:
        return pd.DataFrame()
    w, a = _filters(f)
    w += " AND r.run_date IN (SELECT unnest(?))"
    a = [*a, days]
    # Yours, per topic: every answer with a known tier (not-mentioned included, unscored left out).
    mine = con.execute(f"""
        SELECT r.topic, coalesce(j.tier, CASE WHEN r.mentioned THEN 'unscored' ELSE 'not_mentioned' END) AS tier,
               count(*) AS n
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ?
        WHERE {w} GROUP BY 1, 2""", [own, *a]).fetchdf()
    mine = mine[mine.tier != "unscored"]
    # Competitors: answers per topic, how often each is named per topic, and its graded tier mix per topic.
    answers = dict(con.execute(f"SELECT r.topic, count(*) FROM runs r WHERE {w} GROUP BY 1", a).fetchall())
    # Named: the source's own mentions plus brands.yaml names found in the text (run_names.brands), since Profound's
    # mentions only list Profound's tracked brands.
    named = con.execute(f"""SELECT topic, b AS brand, count(*) AS n FROM (
                              SELECT r.topic, unnest(list_distinct(list_concat(r.mentions, coalesce(n.brands, []::VARCHAR[])))) b
                              FROM runs r LEFT JOIN run_names n USING (run_id) WHERE {w}) GROUP BY 1, 2""", a).fetchdf()
    mix = con.execute(f"""SELECT r.topic, j.brand, j.tier, count(*) AS n FROM judgments j JOIN runs r USING (run_id)
                          WHERE {w} AND j.model <> 'rule' AND j.brand <> ? AND j.tier <> 'not_mentioned'
                          GROUP BY 1, 2, 3""", [*a, own]).fetchdf()
    topics = sorted(answers)
    tw = {tp: (demand or {}).get(tp, 0) if demand else answers[tp] for tp in topics}
    tw = {tp: x for tp, x in tw.items() if x and x > 0}

    def _strength(shares: dict) -> float:
        return sum(REC_WEIGHTS.get(x, 0) * v for x, v in shares.items())

    def _weighted(per_topic: dict) -> float | None:
        tot = sum(tw[tp] for tp in per_topic if tp in tw)
        return sum(tw[tp] * v for tp, v in per_topic.items() if tp in tw) / tot if tot else None

    n_all = sum(answers.values())
    tot = mine["n"].sum()
    per_topic = {}
    for tp, g in mine.groupby("topic"):
        k = g["n"].sum()
        per_topic[tp] = _strength({x: g.loc[g.tier == x, "n"].sum() / k for x in REC_TIERS})
    rows = [dict(brand=own, own=True, judged=int(tot), coverage=1.0, weighted=_weighted(per_topic),
                 **{x: float(mine.loc[mine.tier == x, "n"].sum()) / tot for x in REC_TIERS})]
    for b in comp:
        m = mix[mix.brand == b]
        k = int(m["n"].sum())
        if k < min_judged or not n_all:
            continue
        overall = {x: float(m.loc[m.tier == x, "n"].sum()) / k for x in REC_TIERS[:-1]}
        nb = named[named.brand == b].set_index("topic")["n"]
        vis = float(nb.sum()) / n_all
        per_topic = {}
        for tp in topics:
            mt = m[m.topic == tp]
            kt = int(mt["n"].sum())
            mx = ({x: float(mt.loc[mt.tier == x, "n"].sum()) / kt for x in REC_TIERS[:-1]}
                  if kt >= min_topic_judged else overall)
            per_topic[tp] = float(nb.get(tp, 0)) / answers[tp] * _strength(mx)
        rows.append(dict(brand=b, own=False, judged=k, coverage=min(1.0, k / nb.sum()) if nb.sum() else 0.0,
                         not_mentioned=1 - vis, weighted=_weighted(per_topic),
                         **{x: vis * overall[x] for x in REC_TIERS[:-1]}))
    out = pd.DataFrame(rows)
    out["rec_share"] = out["championed"] + out["shortlisted"]
    return out.sort_values("rec_share", ascending=False).reset_index(drop=True)


def competitor_tiers(con, f: dict) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""
        SELECT j.brand, j.tier, count(*) n FROM judgments j JOIN runs r USING (run_id)
        WHERE {w} AND j.model <> 'rule' GROUP BY 1, 2""", a).fetchdf()


# A docs folder is shown apart from its site: trydecoding.com/docs/ and ahrefs.com/docs/ are not the marketing site.
_DOCS_DOMAIN = r"""(CASE WHEN NOT regexp_matches(c.domain, '^(docs?|documentation|developers?|learn)\.')
                        AND regexp_matches(coalesce(regexp_extract(c.url, '^https?://[^/]+(/[^?#]*)', 1), ''),
                                '^/(docs?|documentation|manual)(/|$)')
                       THEN c.domain || '/docs' ELSE c.domain END)"""


def citation_domains(con, f: dict, top: int = 25) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""
        SELECT {_DOCS_DOMAIN} AS domain, mode(c.brand) AS brand, mode(c.kind) AS kind, bool_or(c.is_own) AS own, count(*) AS citations,
               count(DISTINCT r.prompt_id) AS prompts, avg(c.rank) AS avg_rank
        FROM citations c JOIN runs r USING (run_id) WHERE {w}
        GROUP BY 1 ORDER BY citations DESC LIMIT {int(top)}""", a).fetchdf()


# A cited page's docs site, or NULL: a docs host (docs.aws.amazon.com, learn.microsoft.com) or a host plus its docs
# folder (example.com/docs, dev.example.com/doc), locale segments dropped. Same docs test as the citation tags.
# Needs columns host (lower-case, no www.) and path (lower-case).
_DOCS_SITE = r"""CASE WHEN regexp_matches(host, '^(docs?|documentation|developers?)\.') OR host = 'learn.microsoft.com'
                     THEN host
                     WHEN regexp_matches(path, '(^|/)(docs?|documentation|manual)(/|$)')
                     THEN host || regexp_replace(regexp_extract(path, '^(.*?/(docs?|documentation|manual))(/|$)', 1),
                                                 '/[a-z]{2}-[a-z]{2}(/|$)', '\1', 'g') END"""


def _brand_cites(w: str) -> str:
    """SQL: the period's brand citations with run_id, brand and site (its docs site, else NULL)."""
    return f"""SELECT run_id, brand, {_DOCS_SITE} AS site FROM (
                 SELECT c.run_id, c.brand, regexp_replace(lower(c.domain), '^www\\.', '') AS host,
                        lower(coalesce(regexp_extract(c.url, '^https?://[^/]+(/[^?#]*)', 1), '')) AS path
                 FROM citations c JOIN runs r USING (run_id) WHERE {w} AND c.brand IS NOT NULL)"""


def docs_sites(con, f: dict, min_n: int = 5, min_share: float = 0.01) -> pd.DataFrame:
    """Each brand's cited documentation sites (see _DOCS_SITE): brand, site, citations, share of that brand's
    citations. Sites under `min_n` citations or `min_share` of the brand's are left out."""
    w, a = _filters(f)
    return con.execute(f"""
        WITH s AS (SELECT *, count(*) OVER (PARTITION BY brand) AS total FROM ({_brand_cites(w)}))
        SELECT brand, site, count(*) AS citations, count(*) / any_value(total) AS share
        FROM s WHERE site IS NOT NULL GROUP BY brand, site
        HAVING count(*) >= {int(min_n)} AND count(*) / any_value(total) >= {float(min_share)}
        ORDER BY brand, citations DESC""", a).fetchdf()


def docs_split(con, f: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """How each brand is graded when the answer cites its docs vs when it doesn't.

    tiers: brand, docs (the answer cites one of the brand's docs pages), tier, n: the judge's graded tiers for the
    brand, in answers that mention it (not_mentioned and rule-based grades left out).
    cites: brand, docs, other: the period's citations of the brand's docs pages vs its other pages."""
    w, a = _filters(f)
    bc = _brand_cites(w)
    tiers = con.execute(f"""
        WITH d AS (SELECT DISTINCT run_id, brand FROM ({bc}) WHERE site IS NOT NULL)
        SELECT j.brand, d.run_id IS NOT NULL AS docs, j.tier, count(*) AS n
        FROM judgments j JOIN runs r USING (run_id) LEFT JOIN d ON d.run_id = j.run_id AND d.brand = j.brand
        WHERE {w} AND j.model <> 'rule' AND j.tier NOT IN ('not_mentioned', 'unscored')
        GROUP BY 1, 2, 3""", [*a, *a]).fetchdf()
    cites = con.execute(f"""SELECT brand, count(site) AS docs, count(*) - count(site) AS other FROM ({bc})
                            GROUP BY 1""", a).fetchdf()
    return tiers, cites


def citation_kinds(con, f: dict) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""SELECT c.kind, count(*) n FROM citations c JOIN runs r USING (run_id)
                           WHERE {w} GROUP BY 1 ORDER BY 2 DESC""", a).fetchdf()


def top_urls(con, f: dict, top: int = 30) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""SELECT c.url, c.kind, count(*) AS citations FROM citations c JOIN runs r USING (run_id)
                           WHERE {w} GROUP BY 1, 2 ORDER BY 3 DESC LIMIT {int(top)}""", a).fetchdf()


def fanout(con, f: dict, top: int = 50) -> pd.DataFrame:
    w, a = _filters(f)
    return con.execute(f"""
        SELECT q AS query, count(*) AS times, count(DISTINCT r.prompt_id) AS prompts,
               avg(r.mentioned::INT) AS visibility_when_run
        FROM runs r, unnest(r.fanout) AS t(q)
        WHERE {w} AND r.source = 'dataforseo' GROUP BY 1 ORDER BY 2 DESC LIMIT {int(top)}""", a).fetchdf()


def prompts_table(con, f: dict) -> pd.DataFrame:
    """Latest run per prompt x region, with tier, position and the action to take."""
    w, a = _filters(f)
    own = config.load().own_brand
    df = con.execute(f"""
        WITH latest AS (
            SELECT r.*, row_number() OVER (PARTITION BY r.prompt_id, r.region ORDER BY r.run_date DESC, r.created_at DESC) rn,
                   avg(r.mentioned::INT) OVER (PARTITION BY r.prompt_id, r.region) AS visibility_period
            FROM runs r WHERE {w})
        SELECT l.run_id, l.run_date, l.topic, l.region, l.prompt, l.mentioned, l.position, l.visibility_period,
               coalesce(j.tier, CASE WHEN l.mentioned THEN 'unscored' ELSE 'not_mentioned' END) AS tier, j.quote, ac.action, ac.detail, ac.priority,
               l.mentions, l.fanout, l.response, l.source, ob.others
        FROM latest l
        LEFT JOIN judgments j ON j.run_id = l.run_id AND j.brand = ?
        LEFT JOIN actions ac ON ac.run_id = l.run_id
        LEFT JOIN (SELECT run_id, list(brand ORDER BY rank) AS others FROM other_brands GROUP BY 1) ob
               ON ob.run_id = l.run_id
        WHERE rn = 1""", [*a, own]).fetchdf()
    return add_said_and_brands(df)


def add_said_and_brands(df: pd.DataFrame) -> pd.DataFrame:
    """Adds `said` (the judge's quote, or for answers without one what ChatGPT said about its top pick)
    and `brands` (competitors and other brands named, in order; untracked ones marked)."""
    from . import extract
    if df.empty:
        df["said"], df["brands"], df["untracked"] = [], [], []
        return df
    s = config.load()
    own = s.own_brand
    known = {b.name for b in s.brands}

    def _lst(x):  # list, numpy array, None or pandas NA -> list
        return [] if x is None or isinstance(x, (float, type(pd.NA))) else list(x)

    def canon(m):  # "Amazon Web Services" (Profound's name) -> "AWS" (brands.yaml)
        if m in known:
            return m
        f = extract.find_mentions(m, [])
        return f[0] if f and f[0] in known else m

    def lists(row):
        ment = [c for c in dict.fromkeys(canon(m) for m in _lst(row["mentions"])) if c != own]
        # every brands.yaml brand found in the text (Profound's own list only covered the brands it tracked)
        found = [m for m in extract.find_mentions(row["response"] or "", []) if m != own and m in known]
        tracked = list(dict.fromkeys(found + [m for m in ment if m in known]))
        other = [m for m in ment if m not in known and not extract.is_generic_label(m)]  # untracked brands
        other += [o for o in _lst(row.get("others")) if o not in other and canon(o) not in tracked
                  and not extract.is_generic_label(o)]
        return tracked, other

    tl = df.apply(lists, axis=1)
    df["brands"] = [", ".join(t) + (f" · not tracked: {', '.join(o)}" if o else "") for t, o in tl]
    df["untracked"] = [o for _, o in tl]
    df["said"] = [q if isinstance(q, str) and q.strip() else extract.said_snippet(r, m, own, prompt=pr)
                  for q, r, m, pr in zip(df["quote"], df["response"], [_lst(x) for x in df["mentions"]],
                                         df["prompt"])]
    return df


_RUN_CITES = """(SELECT run_id, count(*) AS n_cited, bool_or(is_own) AS own_cited,
                         count(*) FILTER (is_own) AS n_own,
                         list(DISTINCT url) FILTER (is_own) AS own_urls
                  FROM citations GROUP BY run_id)"""


def accuracy_issues(con, f: dict) -> pd.DataFrame:
    """Claims about you, with how often the answers making them cited your own pages: a wrong claim from an answer
    that cites you points at your page; one that cites only others points at third-party sources."""
    w, a = _filters(f)
    return con.execute(f"""
        SELECT cl.verdict, cl.claim, cl.fact_id, cl.note, count(*) AS times,
               avg(coalesce(c.own_cited, false)::INT) AS own_cited_share,
               list_distinct(flatten(list(coalesce(c.own_urls, []::VARCHAR[]))))[1:3] AS own_pages,
               max(r.run_date) AS last_seen, any_value(r.prompt) AS example_prompt
        FROM claims cl JOIN runs r USING (run_id) LEFT JOIN {_RUN_CITES} c USING (run_id) WHERE {w}
        GROUP BY 1, 2, 3, 4
        ORDER BY list_position(['incorrect', 'outdated', 'unverifiable', 'correct'], cl.verdict), times DESC""", a).fetchdf()


def claim_answers(con, f: dict, verdict: str, claim: str) -> pd.DataFrame:
    """The answers that made one claim, newest first, with their citation counts."""
    w, a = _filters(f)
    return con.execute(f"""
        SELECT r.run_id, r.run_date, r.region, r.prompt, coalesce(c.own_cited, false) AS own_cited,
               coalesce(c.n_own, 0) AS own_citations, coalesce(c.n_cited, 0) AS citations, r.response
        FROM claims cl JOIN runs r USING (run_id) LEFT JOIN {_RUN_CITES} c USING (run_id)
        WHERE {w} AND cl.verdict = ? AND cl.claim = ?
        ORDER BY r.run_date DESC LIMIT 200""", a + [verdict, claim]).fetchdf()


def run_citations(con, run_id: str) -> pd.DataFrame:
    return con.execute("""SELECT rank, is_own AS yours, domain, kind, url, title FROM citations WHERE run_id = ?
                          ORDER BY rank""", [run_id]).fetchdf()


def citation_brands(con, f: dict, top: int = 15) -> pd.DataFrame:
    """Which brands' own pages ChatGPT cites (by cited domain, from brands.yaml)."""
    w, a = _filters(f)
    return con.execute(f"""
        SELECT c.brand, bool_or(c.is_own) AS own, count(*) AS citations, count(DISTINCT r.prompt_id) AS prompts,
               count(*)::DOUBLE / any_value(t.n) AS share_of_citations
        FROM citations c JOIN runs r USING (run_id),
             (SELECT count(*) n FROM citations c2 JOIN runs r USING (run_id) WHERE {w}) t
        WHERE {w} AND c.brand IS NOT NULL
        GROUP BY 1 ORDER BY citations DESC LIMIT {int(top)}""", a + a).fetchdf()


def name_groups() -> list[str]:
    own = next((b for b in config.load().brands if b.own), None)
    return list(own.groups) if own and own.groups else []


TOPICS_FILE = config.ROOT / "config" / "topics.csv"
BRAND_TOPIC, BRAND_CATEGORY = "Your brand & products", "Brand (sentiment only)"
COMP_CATEGORY = "Competitor sentiment"  # topics "<brand> sentiment", from scripts/add_competitor_sentiment_prompts.py
# The same questions for every competitor; five match your own brand prompts word for word, to compare against.
COMP_QUESTIONS = [
    "Is {x} accurate?",
    "What are the downsides of {x}?",
    "How much does {x} cost?",
    "What do marketers say about {x}?",
    "When should you not use {x}?",
    "Is {x} a good choice for agencies?",
]


def comp_question(prompt: str) -> tuple[str | None, str | None]:
    """('Is {x} accurate?', 'Profound') for a competitor-sentiment prompt, else (None, None)."""
    import re
    for q in COMP_QUESTIONS:
        m_ = re.fullmatch(re.escape(q).replace(re.escape("{x}"), "(.+)"), (prompt or "").strip())
        if m_:
            return q, m_.group(1)
    return None, None


def prompt_topics() -> pd.DataFrame:
    """Clean topic, category and `branded` flag per prompt (config/topics.csv, from scripts/build_topics.py).

    Prompts not in the file yet (added to prompts.csv later) keep their prompts.csv topic. Any prompt that names
    one of your own names is branded, whatever the file says: it measures sentiment, not visibility.
    """
    from . import extract
    t = pd.read_csv(TOPICS_FILE, dtype=str) if TOPICS_FILE.exists() else pd.DataFrame(
        columns=["prompt_id", "category", "topic", "branded", "prompt"])
    t["branded"] = t["branded"].fillna("false").str.lower().eq("true")
    known = set(t["prompt_id"])
    extra = [dict(prompt_id=p.prompt_id, category="Uncategorized", topic=p.topic, branded=False, prompt=p.text)
             for p in config.load_prompts() if p.prompt_id not in known]
    t = pd.concat([t, pd.DataFrame(extra)], ignore_index=True) if extra else t
    named = t["prompt"].fillna("").map(lambda x: bool(extract.own_names(x)))
    themed = t["category"].eq(BRAND_CATEGORY) & t["topic"].fillna("").str.startswith("Brand:")  # keep its theme
    t.loc[named & ~themed, "topic"] = BRAND_TOPIC
    t.loc[named, "category"] = BRAND_CATEGORY
    t["branded"] = t["branded"] | named
    # Competitor-sentiment prompts ask about one competitor: out of visibility, graded for that competitor.
    comp = t["category"].eq(COMP_CATEGORY) & ~t["branded"]
    t["competitor_of"] = t["topic"].where(comp).str.removesuffix(" sentiment")
    from . import segments  # business goal and persona (config/goals.yaml)
    t["goal"] = [segments.goal_of(x, c) for x, c in zip(t["prompt"].fillna(""), t["category"])]
    t["persona"] = t["prompt"].fillna("").map(segments.persona_of)
    return t[["prompt_id", "category", "topic", "branded", "competitor_of", "goal", "persona"]]


def apply_views(con, selected: list[str] | None = None, branded: bool = False, competitor: bool = False) -> None:
    """Temporary views on this connection (read-only is fine; stored data is unchanged):

    - runs_all: every answer, with the clean topic and category from config/topics.csv and a `branded` flag;
      only answers using one of the `selected` name groups count as naming you.
    - runs: what every metric reads. Non-branded prompts (visibility), or with branded=True only prompts that name
      your brand (sentiment tab).
    - judgments / actions: follow `runs`, so a filtered-out name doesn't count as a mention there either.
    """
    groups = name_groups()
    own = config.load().own_brand
    db_ = con.execute("SELECT current_database()").fetchall()[0][0]
    q = lambda x: "'" + x.replace("'", "''") + "'"  # noqa: E731 - names come from brands.yaml
    pt = prompt_topics()  # noqa: F841 (registered below)
    con.register("prompt_topics_df", pt)
    filt = groups and selected is not None and not set(selected) >= set(groups)
    sel = ("[" + ", ".join(q(g) for g in selected) + "]::VARCHAR[]") if selected else "[]::VARCHAR[]"
    keep = f"r.mentioned AND list_has_any(coalesce(n.own_names, []::VARCHAR[]), {sel})" if filt else "r.mentioned"
    con.execute(f"""CREATE OR REPLACE TEMP VIEW runs_all AS
        WITH b AS (SELECT r.*, {keep} AS keep, t.category AS t_category, t.topic AS t_topic, t.branded AS t_branded,
                          t.competitor_of AS t_comp, t.goal AS t_goal, t.persona AS t_persona
                   FROM "{db_}".main.runs r LEFT JOIN "{db_}".main.run_names n USING (run_id)
                   LEFT JOIN prompt_topics_df t USING (prompt_id))
        SELECT * EXCLUDE (keep, t_category, t_topic, t_branded, t_comp, t_goal, t_persona) REPLACE (
            keep AS mentioned,
            CASE WHEN keep THEN position END AS position,
            CASE WHEN keep THEN mentions ELSE list_filter(mentions, lambda x: x <> {q(own)}) END AS mentions,
            coalesce(t_topic, topic) AS topic),
            coalesce(t_category, 'Uncategorized') AS category, coalesce(t_branded, false) AS branded,
            t_comp AS competitor_of, coalesce(t_goal, 'hand_raise') AS goal, coalesce(t_persona, 'builder') AS persona
        FROM b""")
    scope = ("branded" if branded else "competitor_of IS NOT NULL" if competitor
             else "NOT branded AND competitor_of IS NULL")  # visibility: neither brand nor competitor sentiment
    con.execute(f"CREATE OR REPLACE TEMP VIEW runs AS SELECT * FROM runs_all WHERE {scope}")
    con.execute(f"""CREATE OR REPLACE TEMP VIEW judgments AS
        SELECT j.* REPLACE (
            CASE WHEN j.brand = {q(own)} AND NOT r.mentioned THEN 'not_mentioned' ELSE j.tier END AS tier,
            CASE WHEN j.brand = {q(own)} AND NOT r.mentioned THEN NULL ELSE j.quote END AS quote)
        FROM "{db_}".main.judgments j JOIN runs r USING (run_id)""")
    con.execute(f"""CREATE OR REPLACE TEMP VIEW actions AS
        SELECT a.* REPLACE (
            CASE WHEN NOT r.mentioned AND a.tier <> 'not_mentioned' THEN 'Create' ELSE a.action END AS action,
            CASE WHEN NOT r.mentioned AND a.tier <> 'not_mentioned'
                 THEN 'Not named with the selected names (it uses another of your names).' ELSE a.detail END AS detail)
        FROM "{db_}".main.actions a JOIN runs r USING (run_id)""")


def apply_name_filter(con, selected: list[str]) -> None:  # kept for callers of the old name
    apply_views(con, selected)
