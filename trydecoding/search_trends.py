"""Search Trends: Google Trends data through DataForSEO's Keywords Data API (explore, live).

Each group in config/search_trends.yaml is one request of up to 5 keywords, scaled against each other by Google
(0-100). We store the interest-over-time series and the related queries (top and rising) in DuckDB, one row per
keyword and date, so the dashboard reads them with no API call.
  Docs: https://docs.dataforseo.com/v3/keywords_data/google_trends/explore/live/
The raw response is saved to data/raw first, and the database is written in one short transaction afterwards, so the
dashboard and the judge are not blocked.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import uuid

import pandas as pd
import yaml

from . import config, db

PATH = "keywords_data/google_trends/explore/live"
FILE = config.ROOT / "config" / "search_trends.yaml"
EST_PER_REQUEST = 0.009  # list price of one live explore request; the real cost is read from each response

SCHEMA = """
CREATE TABLE IF NOT EXISTS search_trends (
    grp VARCHAR, keyword VARCHAR, date DATE, value DOUBLE, location_code INTEGER, language_code VARCHAR,
    fetched_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS search_trend_related (
    grp VARCHAR, keyword VARCHAR, kind VARCHAR, query VARCHAR, value BIGINT, location_code INTEGER,
    fetched_at TIMESTAMP);
CREATE TABLE IF NOT EXISTS search_trend_runs (
    fetched_at TIMESTAMP, grp VARCHAR, keywords VARCHAR[], cost DOUBLE, raw VARCHAR);
"""


def ensure_schema(con) -> None:
    con.execute(SCHEMA)
    try:  # tables made before big groups were rescaled hold whole numbers
        con.execute("ALTER TABLE search_trends ALTER value SET DATA TYPE DOUBLE")
    except Exception:  # noqa: BLE001
        pass


def n_requests(n_terms: int) -> int:
    """Requests for a group: one if it has up to 5 terms; else a first request (anchor + 4 terms), then each further
    request carries the anchor, a bridge term and 3 new terms."""
    return 1 if n_terms <= 5 else 1 + -(-(n_terms - 5) // 3)


def load_config(path=FILE) -> dict:
    cfg = yaml.safe_load(path.read_text()) if path.exists() else {}
    cfg = cfg or {}
    groups = {g: list(dict.fromkeys(k.strip() for k in (ks or []) if k and k.strip()))
              for g, ks in (cfg.get("groups") or {}).items()}
    groups = {g: ks for g, ks in groups.items() if ks}
    sections = {sec: [g for g in gs if g in groups] for sec, gs in (cfg.get("sections") or {}).items()}
    filed = {g for gs in sections.values() for g in gs}
    if any(g not in filed for g in groups):
        sections["Other"] = [g for g in groups if g not in filed]
    return dict(location_code=int(cfg.get("location_code", 2840)), language_code=cfg.get("language_code", "en"),
                years=int(cfg.get("years", 5)), anchor=cfg.get("anchor"), groups=groups, sections={k: v for k, v in sections.items() if v})


def _save_raw(body: dict) -> str:
    d = config.load().raw_dir / "search_trends"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{dt.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}.json.gz"
    with gzip.open(p, "wt") as f:
        json.dump(body, f)
    return str(p)


def parse(result: dict, keywords: list[str]) -> tuple[list[dict], list[dict]]:
    """(series rows, related rows) from one explore result. Values for missing weeks are skipped."""
    series, related = [], []
    for it in result.get("items") or []:
        t = it.get("type")
        if t == "google_trends_graph":
            kws = it.get("keywords") or keywords
            for pt in it.get("data") or []:
                d = pt.get("date_from")
                if not d or pt.get("missing_data"):
                    continue
                for k, v in zip(kws, pt.get("values") or []):
                    if v is not None:
                        series.append(dict(keyword=k, date=d, value=int(v)))
        elif t in ("google_trends_queries_list", "google_trends_topics_list"):
            kws = it.get("keywords") or keywords
            k = kws[0] if len(kws) == 1 else None
            data = it.get("data") or {}
            for kind in ("top", "rising"):
                for row in data.get(kind) or []:
                    label = row.get("query") or (row.get("topic_title") or "")
                    if t == "google_trends_topics_list" and row.get("topic_type"):
                        label = f"{label} ({row['topic_type']})"
                    related.append(dict(keyword=k, kind=f"{kind} {'queries' if 'queries' in t else 'topics'}",
                                        query=label, value=row.get("value")))
    return series, related


def run(dry_run: bool = False, groups: list[str] | None = None) -> dict:
    cfg = load_config()
    todo = {g: ks for g, ks in cfg["groups"].items() if not groups or g in groups}
    requests = sum(n_requests(len(ks)) for ks in todo.values())
    est = round(EST_PER_REQUEST * requests, 3)
    if dry_run or not todo:
        return {"groups": len(todo), "requests": requests, "keywords": sum(len(k) for k in todo.values()),
                "estimated_cost_usd": est, "ran": False}
    from .dataforseo import DataForSEO
    client = DataForSEO(timeout=200)
    end = dt.date.today()
    start = end.replace(year=end.year - cfg["years"]) if cfg["years"] else end - dt.timedelta(days=365)
    now = dt.datetime.now()
    fetched, cost = [], 0.0
    for g, all_kws in todo.items():
        series_all, related, raws, gcost = [], [], [], 0.0
        anchor = cfg["anchor"] if cfg["anchor"] in all_kws else all_kws[0]
        queue = [k for k in all_kws if k != anchor]
        batch = [anchor] + queue[:4] if len(all_kws) > 5 else list(all_kws)
        queue = queue[4:] if len(all_kws) > 5 else []
        first = True
        while True:
            body = client._req("POST", PATH, json=[dict(
                keywords=batch, location_code=cfg["location_code"], language_code=cfg["language_code"],
                date_from=str(start), date_to=str(end))])
            raws.append(_save_raw(body))
            t = body["tasks"][0]
            if t.get("status_code") != 20000:
                raise RuntimeError(f"Google Trends error for '{g}': {t.get('status_code')} {t.get('status_message')}")
            gcost += t.get("cost") or 0
            series = []
            for res in t.get("result") or []:
                s_, r_ = parse(res, batch)
                series += s_
                related += r_
            if first:  # the first request sets the group's scale
                series_all += series
            else:
                # Put this request on the group's scale through the shared terms (the anchor and the bridge): the
                # one that reads biggest here is used, since Google's whole numbers are coarsest for tiny terms.
                new = pd.DataFrame(series)
                ref = pd.DataFrame(series_all)
                best_f, best_m = 1.0, -1.0
                for k in batch[:2]:
                    m_new = new[new.keyword == k]["value"].mean() if len(new) else 0
                    m_ref = ref[ref.keyword == k]["value"].mean() if len(ref) else 0
                    if m_new and m_ref and m_new > best_m:
                        best_f, best_m = m_ref / m_new, m_new
                series_all += [dict(x, value=x["value"] * best_f) for x in series if x["keyword"] not in batch[:2]]
            first = False
            if not queue:
                break
            # Next request: anchor, the biggest term so far (a bridge to the bigger terms still to come) and 3 new.
            means = pd.DataFrame(series_all).groupby("keyword")["value"].mean() if series_all else pd.Series(dtype=float)
            means = means.drop(labels=[anchor], errors="ignore")
            bridge = means.idxmax() if len(means) else None
            batch = [anchor] + ([bridge] if bridge else []) + queue[:3 if bridge else 4]
            queue = queue[3 if bridge else 4:]
        cost += gcost
        fetched.append((g, all_kws, series_all, related, gcost, ",".join(raws)))
    con = db.connect()
    try:
        ensure_schema(con)
        for g, kws, series, related, c, raw in fetched:
            con.execute("DELETE FROM search_trends WHERE grp = ? AND location_code = ?", [g, cfg["location_code"]])
            con.execute("DELETE FROM search_trend_related WHERE grp = ? AND location_code = ?", [g, cfg["location_code"]])
            if series:
                df = pd.DataFrame(series).assign(grp=g, location_code=cfg["location_code"],  # noqa: F841
                                                 language_code=cfg["language_code"], fetched_at=now)
                con.execute("INSERT INTO search_trends SELECT grp, keyword, CAST(date AS DATE), value, location_code, "
                            "language_code, fetched_at FROM df")
            if related:
                dr = pd.DataFrame(related).assign(grp=g, location_code=cfg["location_code"], fetched_at=now)  # noqa: F841
                con.execute("INSERT INTO search_trend_related SELECT grp, keyword, kind, query, value, location_code, "
                            "fetched_at FROM dr")
            con.execute("INSERT INTO search_trend_runs VALUES (?, ?, ?, ?, ?)", [now, g, kws, c, raw])
    finally:
        con.close()
    return {"groups": len(todo), "requests": requests, "series_rows": sum(len(x[2]) for x in fetched),
            "related_rows": sum(len(x[3]) for x in fetched), "cost_usd": round(cost, 4), "ran": True}
