"""DataForSEO AI Optimization extras: LLM Mentions and AI Keyword Data (both live, one task per call).

LLM Mentions: DataForSEO's own database of AI answers (ChatGPT: US, English only; Google AI Overviews), searched
for a keyword. Not our prompts: it shows where else a name comes up.
  Docs:  https://docs.dataforseo.com/v3/ai_optimization/llm_mentions/search_mentions/live/
  Price: $0.10 per request + $0.001 per row returned.

AI Keyword Data: estimated monthly AI search volume per keyword, with the last 12 months.
  Docs:  https://docs.dataforseo.com/v3/ai_optimization/ai_keyword_data/keywords_search_volume/live/
  Price: $0.01 per request + $0.0001 per keyword (up to 1,000 keywords per request).

The API call is made with no database lock held; the raw response is saved to data/raw first, then written in one
short transaction, so the dashboard and the judge are not blocked.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import uuid

import pandas as pd

from . import config, db

MENTIONS_PATH = "ai_optimization/llm_mentions/search_mentions/live"
KEYWORDS_PATH = "ai_optimization/ai_keyword_data/keywords_search_volume/live"
KEYWORDS_FILE = config.ROOT / "config" / "ai_keywords.txt"

SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_mention_searches (
    search_id VARCHAR PRIMARY KEY, keyword VARCHAR, platform VARCHAR, location_code INTEGER, language_code VARCHAR,
    searched_at TIMESTAMP, total_count BIGINT, rows INTEGER, cost DOUBLE, request JSON);
CREATE TABLE IF NOT EXISTS llm_mentions (
    search_id VARCHAR, rank INTEGER, platform VARCHAR, model_name VARCHAR, question VARCHAR, answer VARCHAR,
    ai_search_volume BIGINT, monthly_searches JSON, first_response_at VARCHAR, last_response_at VARCHAR,
    brand_entities VARCHAR[], brand_categories VARCHAR[], fan_out_queries VARCHAR[], source_domains VARCHAR[],
    sources JSON, is_web_search_based BOOLEAN);
CREATE TABLE IF NOT EXISTS ai_keyword_volume (
    keyword VARCHAR, location_code INTEGER, language_code VARCHAR, fetched_at TIMESTAMP,
    ai_search_volume BIGINT, monthly JSON, cost DOUBLE);
"""


def ensure_schema(con) -> None:
    con.execute(SCHEMA)


def _save_raw(kind: str, body: dict) -> str:
    d = config.load().raw_dir / kind
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}.json.gz"
    with gzip.open(p, "wt") as f:
        json.dump(body, f)
    return str(p)


def _client():
    from .dataforseo import DataForSEO
    return DataForSEO(timeout=200)


# ---------------- LLM Mentions ----------------
def search_mentions(keyword: str, platform: str = "chat_gpt", limit: int = 1000, scope: str = "any",
                    location_code: int = 2840, language_code: str = "en") -> dict:
    """One Search Mentions request: answers that contain `keyword`, highest AI search volume first."""
    task = {"target": [{"keyword": keyword, "search_scope": [scope]}],
            "platform": platform, "location_code": location_code, "language_code": language_code,
            "order_by": ["ai_search_volume,desc"], "limit": min(int(limit), 1000)}
    body = _client()._req("POST", MENTIONS_PATH, json=[task])
    raw = _save_raw("llm_mentions", body)
    t = body["tasks"][0]
    if t.get("status_code") != 20000:
        raise RuntimeError(f"LLM Mentions error {t.get('status_code')}: {t.get('status_message')}")
    res = (t.get("result") or [{}])[0] or {}
    items = res.get("items") or []
    sid = t["id"]
    rows = []
    for i, it in enumerate(items, 1):
        be = it.get("brand_entities") or []
        src = it.get("sources") or []
        rows.append(dict(
            search_id=sid, rank=i, platform=it.get("platform"), model_name=it.get("model_name"),
            question=it.get("question"), answer=it.get("answer"), ai_search_volume=it.get("ai_search_volume"),
            monthly_searches=json.dumps(it.get("monthly_searches") or []),
            first_response_at=it.get("first_response_at"), last_response_at=it.get("last_response_at"),
            brand_entities=[b.get("title") for b in be if b.get("title")],
            brand_categories=[b.get("category") or "" for b in be if b.get("title")],
            fan_out_queries=[q if isinstance(q, str) else json.dumps(q) for q in (it.get("fan_out_queries") or [])],
            source_domains=list(dict.fromkeys(s.get("domain") for s in src if s.get("domain"))),
            sources=json.dumps([{k: s.get(k) for k in ("rank", "title", "domain", "url")} for s in src]),
            is_web_search_based=it.get("is_web_search_based")))
    con = db.connect()
    try:
        ensure_schema(con)
        con.execute("BEGIN")
        con.execute("INSERT INTO llm_mention_searches VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [sid, keyword, platform, location_code, language_code, dt.datetime.now(),
                     res.get("total_count"), len(rows), t.get("cost"), json.dumps(task)])
        if rows:
            df = pd.DataFrame(rows)  # noqa: F841 (used in SQL)
            con.execute("INSERT INTO llm_mentions SELECT search_id, rank, platform, model_name, question, answer, "
                        "ai_search_volume, monthly_searches::JSON, first_response_at, last_response_at, brand_entities, "
                        "brand_categories, fan_out_queries, source_domains, sources::JSON, is_web_search_based FROM df")
        con.execute("COMMIT")
    finally:
        con.close()
    return {"keyword": keyword, "platform": platform, "total_in_database": res.get("total_count"),
            "rows_saved": len(rows), "cost_usd": t.get("cost"), "raw": raw}


# ---------------- AI Keyword Data ----------------
def read_keywords(path=KEYWORDS_FILE) -> list[str]:
    if not path.exists():
        return []
    out = [ln.strip() for ln in path.read_text().splitlines()]
    return list(dict.fromkeys(k for k in out if k and not k.startswith("#")))


def keyword_volume(keywords: list[str], location_code: int = 2840, language_code: str = "en",
                   dry_run: bool = False) -> dict:
    """AI search volume for up to 1,000 keywords per request (batched)."""
    kws = [k.lower()[:250] for k in keywords]
    batches = [kws[i:i + 1000] for i in range(0, len(kws), 1000)]
    est = round(0.01 * len(batches) + 0.0001 * len(kws), 4)
    if dry_run or not kws:
        return {"keywords": len(kws), "requests": len(batches), "estimated_cost_usd": est, "ran": False}
    client = _client()
    rows, cost = [], 0.0
    now = dt.datetime.now()
    for b in batches:
        body = client._req("POST", KEYWORDS_PATH, json=[{"keywords": b, "location_code": location_code,
                                                         "language_code": language_code}])
        _save_raw("ai_keyword_data", body)
        t = body["tasks"][0]
        if t.get("status_code") != 20000:
            raise RuntimeError(f"AI Keyword Data error {t.get('status_code')}: {t.get('status_message')}")
        cost += t.get("cost") or 0
        for r in t.get("result") or []:
            for it in r.get("items") or []:
                rows.append(dict(keyword=it.get("keyword"), location_code=location_code, language_code=language_code,
                                 fetched_at=now, ai_search_volume=it.get("ai_search_volume"),
                                 monthly=json.dumps(it.get("ai_monthly_searches") or []), cost=None))
    con = db.connect()
    try:
        ensure_schema(con)
        if rows:
            df = pd.DataFrame(rows)  # noqa: F841
            con.execute("INSERT INTO ai_keyword_volume SELECT keyword, location_code, language_code, fetched_at, "
                        "ai_search_volume, monthly::JSON, cost FROM df")
            con.execute("UPDATE ai_keyword_volume SET cost = ? WHERE fetched_at = ? AND keyword = ?",
                        [cost, now, rows[0]["keyword"]])  # whole run's cost, stored once
    finally:
        con.close()
    return {"keywords": len(kws), "rows_saved": len(rows), "cost_usd": round(cost, 4), "ran": True}
