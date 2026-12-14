"""Stream a Profound export (one big JSON object: {"filters": ..., "data": [...]}) into DuckDB.

The 15 GB file is never loaded whole: ijson walks it item by item.
Profound's own measurements (mentions, position, mentioned?) are kept as they are, so history stays
comparable with what Profound reported.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import ijson

from . import config, db, extract

BATCH = 5000


def _prompt_id(text: str) -> str:
    return hashlib.sha1((text or "").strip().encode()).hexdigest()[:10]


def _position(v: str) -> int | None:
    v = (v or "").strip().lstrip("#")
    return int(v) if v.isdigit() else None


def import_file(path: str | Path, platforms: tuple[str, ...] = ("ChatGPT",), limit: int | None = None) -> dict:
    con = db.connect()
    seen = kept = 0
    runs, cits = [], []
    t0 = time.time()
    existing = {r[0] for r in con.execute("SELECT run_id FROM runs WHERE source = 'profound'").fetchall()}

    def flush():
        db.append(con, "runs", runs, or_ignore=True)
        db.append(con, "citations", cits)
        runs.clear()
        cits.clear()

    with open(path, "rb") as f:
        for item in ijson.items(f, "data.item"):
            seen += 1
            if item.get("platform") not in platforms:
                continue
            rid = item.get("run_id") or f"profound-{seen}"
            if rid in existing:
                continue
            existing.add(rid)
            mentions = [m.strip() for m in (item.get("mentions") or "").split(",") if m.strip()]
            sq = (item.get("search_queries") or "").strip()
            runs.append(dict(
                run_id=rid, source="profound", platform=item.get("platform"),
                run_date=item.get("date"), prompt_id=_prompt_id(item.get("prompt")), prompt=item.get("prompt"),
                topic=item.get("topic"), tags=item.get("tags"), region=item.get("region"), language="en",
                response=item.get("response"), model=None,
                mentioned=(item.get("mentioned?") == "Yes"), position=_position(item.get("position")),
                mentions=mentions, fanout=[sq] if sq else [], task_id=None, cost=None,
            ))
            rank = 0
            for i in range(1, 100):
                k = f"citation_{i}"
                if k not in item:
                    break
                url = (item.get(k) or "").strip()
                if not url:
                    continue
                rank += 1
                url = extract.clean_url(url)
                dom = extract.domain_of(url)
                is_own, kind, brand = extract.classify(url, dom)
                cits.append(dict(run_id=rid, rank=rank, url=url, domain=dom, title=None, is_own=is_own, kind=kind,
                                 brand=brand))
            kept += 1
            if len(runs) >= BATCH:
                flush()
                print(f"  {kept:,} rows imported ({seen:,} read, {time.time() - t0:,.0f}s)", flush=True)
            if limit and kept >= limit:
                break
    flush()
    first, last = con.execute("SELECT min(run_date), max(run_date) FROM runs WHERE source='profound'").fetchone()
    con.close()
    return dict(read=seen, imported=kept, first=str(first), last=str(last), seconds=round(time.time() - t0))


def recount_mentions() -> dict:
    """Profound answers that use one of your names (runs_names) but that Profound did not flag as naming you:
    mark them as naming you, put your brand into their mentions list in text order, and set the position.
    Their old 'not mentioned' tier and action are removed so `trydecoding analyze` recomputes them."""
    s = config.load()
    own = s.own_brand
    con = db.connect()
    rows = con.execute("""SELECT r.run_id, r.response, r.mentions FROM runs r JOIN run_names n USING (run_id)
                          WHERE r.source = 'profound' AND NOT r.mentioned AND len(n.own_names) > 0""").fetchall()
    fixes = []
    for rid, text, mentions in rows:
        mentions = [m for m in (mentions or []) if m != own]
        order = extract.find_mentions(text or "", [])
        before = order[: order.index(own)] if own in order else []
        pos = sum(1 for m in mentions if m in before) + 1
        fixes.append(dict(run_id=rid, mentions=mentions[: pos - 1] + [own] + mentions[pos - 1:], position=pos))
    if fixes:
        import pandas as pd
        fx = pd.DataFrame(fixes)  # noqa: F841 (used in SQL)
        con.execute("BEGIN")
        con.execute("CREATE OR REPLACE TEMP TABLE fx AS SELECT * FROM fx")
        con.execute("""CREATE OR REPLACE TEMP TABLE newrows AS
                       SELECT r.* REPLACE (true AS mentioned, f.position AS position, f.mentions AS mentions)
                       FROM runs r JOIN fx f USING (run_id)""")
        con.execute("DELETE FROM runs WHERE run_id IN (SELECT run_id FROM fx)")
        con.execute("INSERT INTO runs SELECT * FROM newrows")
        con.execute("DELETE FROM judgments WHERE run_id IN (SELECT run_id FROM fx) AND brand = ? AND model = 'rule'", [own])
        con.execute("DELETE FROM actions WHERE run_id IN (SELECT run_id FROM fx)")
        con.execute("COMMIT")
    con.close()
    return dict(now_counted=len(fixes))
