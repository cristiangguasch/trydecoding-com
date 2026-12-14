"""Category head terms in LLM Mentions: which brands real AI answers name for "AI visibility tool", "GEO
tool" and the other categories in config/category_terms.yaml.

Each run is one LLM Mentions search per term (trydecoding.ai_data.search_mentions), kept as a dated snapshot in
llm_mention_searches, so re-running shows the trend. Brands are found with the same matching as everywhere else
(brands.yaml names in the text plus DataForSEO's brand entities, category labels dropped).
"""
from __future__ import annotations

import re

import pandas as pd
import yaml

from . import config, extract

FILE = config.ROOT / "config" / "category_terms.yaml"
PRICE_PER_SEARCH, PRICE_PER_ROW = 0.10, 0.001


def load() -> dict:
    d = yaml.safe_load(FILE.read_text()) if FILE.exists() else {}
    d = d or {}
    d.setdefault("platform", "chat_gpt")
    d.setdefault("limit", 200)
    d["terms"] = [t for t in (d.get("terms") or []) if t.get("term")]
    return d


def term_regex(term: str) -> re.Pattern:
    """The term itself, any case, hyphen or space between words, optional plural: 'AI visibility tool'
    matches 'AI-visibility tools'."""
    words = [re.escape(w) for w in re.split(r"[\s-]+", term.strip()) if w]
    return re.compile(r"(?<![\w-])" + r"[\s-]+".join(words) + r"(?:s|es)?(?![\w-])", re.I)


def phrase(term: str) -> str:
    return '"' + term.strip().strip('"') + '"'


def estimate(limit: int | None = None, terms: list[dict] | None = None) -> float:
    d = load()
    n = len(terms if terms is not None else d["terms"])
    return round(n * (PRICE_PER_SEARCH + PRICE_PER_ROW * int(limit or d["limit"])), 2)


def run(limit: int | None = None, platform: str | None = None, only: list[str] | None = None,
        dry_run: bool = False) -> dict:
    from . import ai_data
    d = load()
    terms = [t for t in d["terms"] if not only or t["term"].lower() in {o.lower() for o in only}]
    limit, platform = int(limit or d["limit"]), platform or d["platform"]
    out = {"terms": len(terms), "limit": limit, "platform": platform, "max_cost_usd": estimate(limit, terms)}
    if dry_run:
        return out | {"ran": False, "list": [t["term"] for t in terms]}
    cost, done = 0.0, []
    for t in terms:
        # in quotes: DataForSEO then matches the phrase, not each word anywhere in the answer
        r = ai_data.search_mentions(phrase(t["term"]), platform=platform, limit=limit)
        cost += r.get("cost_usd") or 0
        done.append({"term": t["term"], "in_database": r.get("total_in_database"), "kept": r.get("rows_saved")})
    return out | {"ran": True, "cost_usd": round(cost, 4), "results": done}


def answers(con, terms: list[dict] | None = None) -> pd.DataFrame:
    """One row per (search, answer) for category-term searches that use the term itself, with the brands named."""
    terms = terms if terms is not None else load()["terms"]
    if not terms:
        return pd.DataFrame()
    meta = pd.DataFrame(terms)
    meta["key"] = meta["term"].str.lower()
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'llm_mention_searches'"
                       ).fetchone()[0]:
        return pd.DataFrame()
    # Quoted (phrase) searches only: unquoted ones match each word anywhere and are mostly off-topic. One search
    # per term and day (the latest), so a re-run the same day replaces the earlier one.
    m = con.execute("""WITH s AS (
                           SELECT lower(trim(keyword, '"')) AS key, search_id, platform, searched_at, total_count,
                                  row_number() OVER (PARTITION BY lower(keyword), CAST(searched_at AS DATE)
                                                     ORDER BY searched_at DESC) AS n
                           FROM llm_mention_searches WHERE keyword LIKE '"%"')
                       SELECT s.key, s.search_id, s.platform AS search_platform, s.searched_at, s.total_count, m.rank,
                              m.question, m.answer, m.ai_search_volume, m.brand_entities, m.source_domains
                       FROM s JOIN llm_mentions m USING (search_id)
                       WHERE s.n = 1 AND s.key IN (SELECT unnest(?))""", [meta["key"].tolist()]).df()
    if m.empty:
        return m
    m = m.merge(meta[["key", "term", "category", "want"]], on="key")
    rx = {k: term_regex(t) for k, t in zip(meta["key"], meta["term"])}
    m["uses_term"] = [bool(rx[k].search(f"{q or ''} {a or ''}")) for k, q, a in zip(m["key"], m["question"], m["answer"])]
    m = m[m["uses_term"]].copy()
    m["brands"] = [extract.find_mentions(a or "", list(b) if b is not None else [])
                   for a, b in zip(m["answer"], m["brand_entities"])]
    m["ai_search_volume"] = m["ai_search_volume"].fillna(0).astype(int)
    m["snapshot"] = pd.to_datetime(m["searched_at"]).dt.date
    return m


def brand_shares(m: pd.DataFrame) -> pd.DataFrame:
    """Per term × snapshot × brand: answers naming the brand, share of answers, share of AI search volume, avg rank."""
    if m.empty:
        return pd.DataFrame()
    base = m.groupby(["term", "category", "want", "snapshot"]).agg(
        answers=("answer", "size"), volume=("ai_search_volume", "sum")).reset_index()
    e = m[["term", "snapshot", "brands", "ai_search_volume"]].copy()
    e["pos"] = e["brands"].map(lambda b: list(range(1, len(b) + 1)))
    e = e.explode(["brands", "pos"]).dropna(subset=["brands"]).rename(columns={"brands": "brand"})
    if e.empty:
        return pd.DataFrame()
    g = e.groupby(["term", "snapshot", "brand"]).agg(named=("pos", "size"), named_volume=("ai_search_volume", "sum"),
                                                     avg_rank=("pos", "mean")).reset_index()
    g = g.merge(base, on=["term", "snapshot"])
    g["share"] = g["named"] / g["answers"]
    g["volume_share"] = g["named_volume"] / g["volume"].where(g["volume"] > 0)
    return g
