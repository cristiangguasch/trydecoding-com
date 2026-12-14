"""AI TAM: how much AI demand sits behind each topic, and how much of it you win.

Method: there is no real AI query volume, so estimate it.
1. Seeds: for each clean topic (config/topics.csv), hand-picked head terms (config/tam_keywords.csv), plus the
   searches ChatGPT ran behind the scenes (fan-out queries) for that topic's prompts, most frequent first. These are
   short, real searches, unlike the long prompts. Branded searches (your own names), search operators and years
   are left out.
2. Demand: DataForSEO AI Keyword Data -> estimated monthly AI search volume per keyword (US, English).
3. Intent: DataForSEO Labs search intent -> informational / commercial / transactional / navigational.
   Navigational searches (looking for one site) are not counted as addressable demand.
4. The dashboard joins this with each topic's tiers: won = demand x positive share, at risk = demand x negative share,
   open = demand x share of answers that don't name you.

Costs: AI Keyword Data $0.01 per request + $0.0001 per keyword; search intent $0.012 per request + $0.00012 per keyword
(both up to 1,000 keywords per request). About $0.45 for 1,800 keywords.
"""
from __future__ import annotations

import datetime as dt
import re

import pandas as pd

from . import ai_data, config, db, extract, metrics

INTENT_PATH = "dataforseo_labs/google/search_intent/live"
SCHEMA = """
CREATE TABLE IF NOT EXISTS tam_seeds (built_at TIMESTAMP, category VARCHAR, topic VARCHAR, keyword VARCHAR,
                                      answers INTEGER);
CREATE TABLE IF NOT EXISTS keyword_intent (keyword VARCHAR, fetched_at TIMESTAMP, intent VARCHAR, probability DOUBLE,
                                           secondary VARCHAR[]);
"""
_YEAR = re.compile(r"\b(19|20)\d{2}\b")


def clean_query(q: str) -> str | None:
    """Fan-out query -> a keyword worth measuring, or None."""
    q = (q or "").strip().strip('"').lower()
    if not q or "site:" in q or "http" in q or re.search(r"\b(documentation|docs|official|reddit|github)\b", q):
        return None
    q = _YEAR.sub("", q)
    q = re.sub(r"[\"“”]", "", q)
    q = re.sub(r"\s+", " ", q).strip(" -–,.?")
    words = q.split()
    if len(words) < 2 or len(words) > 7 or len(q) > 90:  # short searches: AI volume is estimated from short questions
        return None
    if extract.own_names(q) or extract.own_names(q.title()):
        return None  # branded searches: sentiment, not addressable demand
    return q


def seeds(per_topic: int = 50, days: int = 90, region: str = "United States") -> pd.DataFrame:
    """Keywords per clean topic: hand-picked head terms (config/tam_keywords.csv), then the topic's most frequent
    short fan-out queries over the last `days` days (all history for topics that haven't run lately).
    Non-branded prompts only."""
    con = db.connect(read_only=True)
    try:
        metrics.apply_views(con)
        last = con.execute("SELECT max(run_date) FROM runs").fetchall()[0][0]
        f = con.execute("""SELECT category, topic, run_date, unnest(fanout) AS q FROM runs
                           WHERE fanout IS NOT NULL AND region = ?""", [region]).df()
    finally:
        con.close()
    f["keyword"] = f["q"].map(clean_query)
    f = f.dropna(subset=["keyword"])
    recent = f[pd.to_datetime(f["run_date"]) >= pd.Timestamp(last - dt.timedelta(days=days))]
    stale = set(f["topic"]) - set(recent["topic"].value_counts()[lambda x: x >= 20].index)
    f = pd.concat([recent[~recent["topic"].isin(stale)], f[f["topic"].isin(stale)]])
    f["sig"] = f["keyword"].map(lambda k: " ".join(sorted(set(k.split()))))  # "a b c" == "c a b"
    g = (f.groupby(["category", "topic", "sig"]).agg(keyword=("keyword", lambda x: x.value_counts().index[0]),
                                                     answers=("keyword", "size")).reset_index())
    g = g[g["answers"] >= 2]  # seen in at least two answers
    g = g.sort_values(["topic", "answers"], ascending=[True, False]).groupby("topic").head(per_topic)
    # hand-picked head terms per topic (config/tam_keywords.csv), e.g. "ledger database", "database per tenant"
    heads = pd.read_csv(config.ROOT / "config" / "tam_keywords.csv")
    heads["keyword"] = heads["keyword"].str.lower().str.strip()
    heads = heads.merge(g[["category", "topic"]].drop_duplicates(), on="topic", how="left").assign(answers=0)
    cats = metrics.prompt_topics().drop_duplicates("topic").set_index("topic")["category"]
    heads["category"] = heads["category"].fillna(heads["topic"].map(cats))
    g = pd.concat([heads, g[["category", "topic", "keyword", "answers"]]])
    return g.drop_duplicates(["topic", "keyword"]).reset_index(drop=True)


def cost(n_keywords: int) -> dict:
    req = -(-n_keywords // 1000)
    vol = 0.01 * req + 0.0001 * n_keywords
    intent = 0.012 * req + 0.00012 * n_keywords
    return {"keywords": n_keywords, "ai_volume_usd": round(vol, 3), "intent_usd": round(intent, 3),
            "total_usd": round(vol + intent, 2)}


def _intent(keywords: list[str]) -> list[dict]:
    from .dataforseo import DataForSEO
    client = DataForSEO(timeout=200)
    now, rows, spent = dt.datetime.now(), [], 0.0
    for i in range(0, len(keywords), 1000):
        body = client._req("POST", INTENT_PATH, json=[{"keywords": keywords[i:i + 1000], "language_code": "en"}])
        ai_data._save_raw("search_intent", body)
        t = body["tasks"][0]
        if t.get("status_code") != 20000:
            raise RuntimeError(f"Search intent error {t.get('status_code')}: {t.get('status_message')}")
        spent += t.get("cost") or 0
        for r in t.get("result") or []:
            for it in r.get("items") or []:
                ki = it.get("keyword_intent") or {}
                rows.append(dict(keyword=it.get("keyword"), fetched_at=now, intent=ki.get("label"),
                                 probability=ki.get("probability"),
                                 secondary=[x.get("label") for x in (it.get("secondary_keyword_intents") or [])
                                            if x.get("label")]))
    return rows, spent


def build(per_topic: int = 50, days: int = 90, dry_run: bool = False) -> dict:
    s = seeds(per_topic, days)
    kws = sorted(set(s["keyword"]))
    est = cost(len(kws))
    out = {"topics": int(s["topic"].nunique()), "seed_rows": len(s), **est}
    if dry_run:
        return {**out, "ran": False}
    vol = ai_data.keyword_volume(kws)                    # writes ai_keyword_volume
    intent_rows, intent_cost = _intent(kws)
    now = dt.datetime.now()
    con = db.connect()
    try:
        con.execute(SCHEMA)
        con.execute("BEGIN")
        sd = s.assign(built_at=now)[["built_at", "category", "topic", "keyword", "answers"]]  # noqa: F841
        con.execute("DELETE FROM tam_seeds")
        con.execute("INSERT INTO tam_seeds SELECT * FROM sd")
        if intent_rows:
            idf = pd.DataFrame(intent_rows)  # noqa: F841
            con.execute("INSERT INTO keyword_intent SELECT keyword, fetched_at, intent, probability, secondary FROM idf")
        con.execute("COMMIT")
    finally:
        con.close()
    return {**out, "ran": True, "ai_volume_rows": vol.get("rows_saved"), "intent_rows": len(intent_rows),
            "spent_usd": round((vol.get("cost_usd") or 0) + intent_cost, 3)}


def table(con, f: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(per-topic TAM with won / at risk / open, per-keyword detail) for the dashboard. `con` has apply_views()."""
    has = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    if not {"tam_seeds", "ai_keyword_volume"} <= has:
        return pd.DataFrame(), pd.DataFrame()
    intent_join = ("LEFT JOIN (SELECT keyword, intent, probability FROM keyword_intent QUALIFY row_number() OVER "
                   "(PARTITION BY keyword ORDER BY fetched_at DESC) = 1) i USING (keyword)"
                   if "keyword_intent" in has else "LEFT JOIN (SELECT NULL::VARCHAR keyword, NULL::VARCHAR intent, "
                   "NULL::DOUBLE probability) i USING (keyword)")
    kw = con.execute(f"""
        WITH v AS (SELECT keyword, ai_search_volume, monthly FROM ai_keyword_volume
                   QUALIFY row_number() OVER (PARTITION BY keyword ORDER BY fetched_at DESC) = 1)
        SELECT s.category, s.topic, s.keyword, s.answers, coalesce(v.ai_search_volume, 0) AS ai_volume, v.monthly,
               i.intent, i.probability,
               coalesce(i.intent, '') <> 'navigational' AS addressable
        FROM tam_seeds s LEFT JOIN v USING (keyword) {intent_join}""").df()
    if kw.empty:
        return pd.DataFrame(), kw
    w, a = metrics._filters({k: v for k, v in f.items() if k != "topic"})
    tiers = con.execute(f"""
        SELECT r.topic, count(*) AS answers,
               count(*) FILTER (NOT r.mentioned) AS not_named,
               count(*) FILTER (j.tier IN ('championed', 'shortlisted')) AS positive,
               count(*) FILTER (j.tier IN ('mixed', 'discouraged')) AS negative
        FROM runs r LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = ?
        WHERE {w} GROUP BY 1""", [config.load().own_brand, *a]).df()
    t = (kw[kw["addressable"]].groupby(["category", "topic"])
         .agg(demand=("ai_volume", "sum"), keywords=("keyword", "count"),
              with_volume=("ai_volume", lambda x: int((x > 0).sum())))
         .reset_index().merge(tiers, on="topic", how="left"))
    for c in ("answers", "not_named", "positive", "negative"):
        t[c] = t[c].fillna(0)
    n = t["answers"].where(t["answers"] > 0)
    t["visibility"] = 1 - t["not_named"] / n
    t["positive_share"], t["negative_share"] = t["positive"] / n, t["negative"] / n
    t["won"] = t["demand"] * t["positive_share"].fillna(0)
    t["at_risk"] = t["demand"] * t["negative_share"].fillna(0)
    t["open"] = t["demand"] * (1 - t["visibility"].fillna(0))
    t["other"] = (t["demand"] - t["won"] - t["at_risk"] - t["open"]).clip(lower=0)  # named: neutral / not scored
    t["opportunity"] = t["open"] + t["at_risk"]
    return t.sort_values("opportunity", ascending=False).reset_index(drop=True), kw
