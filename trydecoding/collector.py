"""Daily ChatGPT collection through DataForSEO's standard queue."""
from __future__ import annotations

import datetime as dt
import gzip
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import config, db, extract
from .dataforseo import PENDING_CODES, DataForSEO


def planned_tasks(run_date: dt.date, limit: int | None = None, prompts: int | None = None) -> list[dict]:
    """Every active prompt x market whose region is in the prompt's en_regions, for one day.
    `limit` caps tasks; `prompts` keeps only the first N active prompts (each in all its markets)."""
    s = config.load()
    out = []
    active = [p for p in config.load_prompts() if p.active]
    for p in active[:prompts] if prompts else active:
        for m in s["markets"]:
            if m["region"] in p.regions:
                out.append(dict(prompt=p, market=m, run_date=run_date))
    return out[:limit] if limit else out


def price_per_task(live: bool = False) -> float:
    s = config.load()
    if live:
        return s["pricing_usd_per_task"]["live"]
    return s["pricing_usd_per_task"]["priority" if s["dataforseo"]["priority"] == 2 else "standard"]


def post(run_date: dt.date, limit: int | None = None, dry_run: bool = False, prompts: int | None = None) -> dict:
    s = config.load()
    con = db.connect()
    done = {(r[0], r[1]) for r in con.execute(
        "SELECT prompt_id, region FROM tasks WHERE run_date = ? AND status IN ('posted','done')", [run_date]).fetchall()}
    todo = [t for t in planned_tasks(run_date, limit, prompts) if (t["prompt"].prompt_id, t["market"]["region"]) not in done]
    est = len(todo) * price_per_task()
    summary = dict(run_date=str(run_date), to_post=len(todo), already_posted=len(done), estimated_usd=round(est, 4))
    if dry_run or not todo:
        con.close()
        return summary
    budget = s["dataforseo"]["daily_budget_usd"]
    if est > budget:
        con.close()
        raise SystemExit(f"Estimated ${est:.2f} is above daily_budget_usd ${budget:.2f} (config/settings.yaml).")

    client = DataForSEO()
    posted = 0
    for i in range(0, len(todo), 100):
        chunk = todo[i:i + 100]
        body = [dict(
            keyword=t["prompt"].text,
            location_code=t["market"]["location_code"],
            language_code=t["market"]["language_code"],
            priority=s["dataforseo"]["priority"],
            force_web_search=s["dataforseo"]["force_web_search"],
            tag=f"trydecoding|{run_date}|{t['prompt'].prompt_id}|{t['market']['region']}",
        ) for t in chunk]
        res = client.task_post(body)
        rows = []
        for t, r in zip(chunk, res):
            ok = r.get("status_code") == 20100
            rows.append(dict(task_id=r.get("id"), run_date=run_date, prompt_id=t["prompt"].prompt_id,
                             region=t["market"]["region"], posted_at=dt.datetime.now(),
                             status="posted" if ok else "failed", cost=r.get("cost"),
                             collected_at=None, error=None if ok else f"{r.get('status_code')} {r.get('status_message')}"))
            posted += ok
        db.append(con, "tasks", rows, or_ignore=True)
    if not db.get_meta(con, "tracking_change_date"):
        db.set_meta(con, "tracking_change_date", s["tracking_change_date"] or str(run_date))
    con.close()
    summary["posted"] = posted
    return summary


def _parse(task: dict, meta: tuple) -> tuple[dict, list[dict]]:
    """Turn a task_get/advanced task into a runs row and its citations."""
    s = config.load()
    run_date, prompt_id, region = meta
    prompts = {p.prompt_id: p for p in config.load_prompts()}
    p = prompts.get(prompt_id)
    res = (task.get("result") or [{}])[0] or {}
    md = res.get("markdown") or "\n\n".join(i.get("markdown") or "" for i in res.get("items") or [])
    entities = [e.get("title") for e in res.get("brand_entities") or []]
    mentions = extract.find_mentions(md, entities)
    run_id = task["id"]
    run = dict(
        run_id=run_id, source="dataforseo", platform="ChatGPT", run_date=run_date, prompt_id=prompt_id,
        prompt=p.text if p else res.get("keyword"), topic=p.topic if p else None, tags=p.tags if p else None,
        region=region, language=res.get("language_code") or "en", response=md, model=res.get("model"),
        mentioned=s.own_brand in mentions, position=extract.own_position(mentions), mentions=mentions,
        fanout=[q for q in res.get("fan_out_queries") or [] if q], task_id=run_id, cost=task.get("cost"),
    )
    cits, seen = [], set()
    for src in res.get("sources") or []:
        url = extract.clean_url(src.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        dom = extract.domain_of(url) or (src.get("domain") or "")
        is_own, kind, brand = extract.classify(url, dom)
        cits.append(dict(run_id=run_id, rank=len(cits) + 1, url=url, domain=dom, title=src.get("title"),
                         is_own=is_own, kind=kind, brand=brand))
    return run, cits


def collect(wait: bool = False) -> dict:
    s = config.load()
    con = db.connect()
    pending = {r[0]: (r[1], r[2], r[3]) for r in con.execute(
        "SELECT task_id, run_date, prompt_id, region FROM tasks WHERE status = 'posted'").fetchall()}
    con.close()  # reopened only while writing, so the dashboard can read during the wait
    if not pending:
        return dict(collected=0, pending=0)
    client = DataForSEO()
    collected = failed = 0
    deadline = time.time() + s["dataforseo"]["poll_timeout_minutes"] * 60
    raw_dir = s.raw_dir
    first_pass = True
    while pending:
        ready = {t["id"] for t in client.tasks_ready() if t.get("id") in pending}
        # tasks_ready only lists the last 3 days; ask older tasks directly once.
        if first_pass:
            ready |= {tid for tid, m in pending.items() if (dt.date.today() - m[0]).days >= 2}
            first_pass = False
        # Download first (10 at a time, no database lock), then save everything in one short write,
        # so the dashboard and the judge are never blocked while answers download.
        got = []
        if ready:
            with ThreadPoolExecutor(10) as pool:
                for tid, task in zip(ready, pool.map(client.task_get, list(ready))):
                    if task.get("status_code") not in PENDING_CODES:
                        got.append((tid, task))
        if got:
            runs, cits, done, bad = [], [], [], []
            for tid, task in got:
                meta = pending.pop(tid)
                code = task.get("status_code")
                if code != 20000:
                    bad.append(dict(task_id=tid, error=f"{code} {task.get('status_message')}"))
                    continue
                day_dir = raw_dir / str(meta[0])
                day_dir.mkdir(parents=True, exist_ok=True)
                with gzip.open(day_dir / f"{tid}.json.gz", "wt", encoding="utf-8") as f:
                    json.dump(task, f)
                run, c = _parse(task, meta)
                runs.append(run)
                cits.extend(c)
                done.append(dict(task_id=tid, cost=task.get("cost")))
            import pandas as pd
            done_df, bad_df = pd.DataFrame(done or [{"task_id": None, "cost": None}]), pd.DataFrame(  # noqa: F841
                bad or [{"task_id": None, "error": None}])
            con = db.connect()
            con.execute("BEGIN")
            db.append(con, "runs", runs, or_ignore=True)
            con.execute("DELETE FROM citations WHERE run_id IN (SELECT task_id FROM done_df)")
            db.append(con, "citations", cits)
            con.execute("""UPDATE tasks SET status='done', collected_at=now(), cost=coalesce(d.cost, tasks.cost)
                           FROM done_df d WHERE tasks.task_id = d.task_id""")
            con.execute("""UPDATE tasks SET status='failed', error=b.error, collected_at=now()
                           FROM bad_df b WHERE tasks.task_id = b.task_id""")
            con.execute("COMMIT")
            con.close()
            collected += len(done)
            failed += len(bad)
        print(f"  collected {collected}, failed {failed}, waiting on {len(pending)}", flush=True)
        if not wait or not pending or time.time() > deadline:
            break
        time.sleep(s["dataforseo"]["poll_every_seconds"])
    return dict(collected=collected, failed=failed, pending=len(pending))


def reparse_raw() -> int:
    """Rebuild DataForSEO runs/citations from saved raw files (after changing brands.yaml)."""
    s = config.load()
    con = db.connect()
    meta = {r[0]: (r[1], r[2], r[3]) for r in con.execute(
        "SELECT task_id, run_date, prompt_id, region FROM tasks WHERE status='done'").fetchall()}
    n = 0
    for path in sorted(s.raw_dir.glob("*/*.json.gz")):
        tid = path.name.removesuffix(".json.gz")
        if tid not in meta:
            continue
        with gzip.open(path, "rt", encoding="utf-8") as f:
            task = json.load(f)
        run, cits = _parse(task, meta[tid])
        con.execute("DELETE FROM runs WHERE run_id = ?", [tid])
        con.execute("DELETE FROM citations WHERE run_id = ?", [tid])
        db.append(con, "runs", [run])
        db.append(con, "citations", cits)
        n += 1
    con.close()
    return n


def _save(con, task: dict, meta: tuple) -> None:
    """Store one finished task: raw file, runs row, citations, task status."""
    tid = task["id"]
    day_dir = config.load().raw_dir / str(meta[0])
    day_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(day_dir / f"{tid}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(task, f)
    run, cits = _parse(task, meta)
    db.append(con, "runs", [run], or_ignore=True)
    con.execute("DELETE FROM citations WHERE run_id = ?", [tid])
    db.append(con, "citations", cits)


def live(run_date: dt.date, limit: int | None = None, prompts: int | None = None, dry_run: bool = False) -> dict:
    """Live mode: each prompt is answered in its own request (up to ~2 min), in parallel. No queue, no polling."""
    s = config.load()
    con = db.connect()
    done = {(r[0], r[1]) for r in con.execute(
        "SELECT prompt_id, region FROM tasks WHERE run_date = ? AND status IN ('posted','done')", [run_date]).fetchall()}
    con.close()
    todo = [t for t in planned_tasks(run_date, limit, prompts) if (t["prompt"].prompt_id, t["market"]["region"]) not in done]
    est = len(todo) * price_per_task(live=True)
    summary = dict(run_date=str(run_date), mode="live", to_run=len(todo), already_run=len(done), estimated_usd=round(est, 4))
    if dry_run or not todo:
        return summary
    budget = s["dataforseo"]["daily_budget_usd"]
    if est > budget:
        raise SystemExit(f"Estimated ${est:.2f} is above daily_budget_usd ${budget:.2f} (config/settings.yaml).")

    client = DataForSEO()
    workers = int(s["dataforseo"].get("live_concurrency", 10))

    def one(t):
        body = dict(keyword=t["prompt"].text, location_code=t["market"]["location_code"],
                    language_code=t["market"]["language_code"], force_web_search=s["dataforseo"]["force_web_search"],
                    tag=f"trydecoding|{run_date}|{t['prompt'].prompt_id}|{t['market']['region']}")
        try:
            return t, client.live(body), None
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001 - one failed prompt should not stop the run
            return t, None, str(e)

    ok = failed = 0
    spent = 0.0
    batch = []

    def flush():
        if not batch:
            return
        con = db.connect()
        for t, task, err in batch:
            meta = (run_date, t["prompt"].prompt_id, t["market"]["region"])
            good = task is not None and task.get("status_code") == 20000
            tid = (task or {}).get("id") or f"live-failed-{run_date}-{meta[1]}-{meta[2]}"
            if good:
                _save(con, task, meta)
            db.append(con, "tasks", [dict(
                task_id=tid, run_date=run_date, prompt_id=meta[1], region=meta[2], posted_at=dt.datetime.now(),
                status="done" if good else "failed", cost=(task or {}).get("cost"),
                collected_at=dt.datetime.now(),
                error=None if good else (err or f"{task.get('status_code')} {task.get('status_message')}"))],
                or_ignore=True)
        if not db.get_meta(con, "tracking_change_date"):
            db.set_meta(con, "tracking_change_date", s["tracking_change_date"] or str(run_date))
        con.close()
        batch.clear()

    with ThreadPoolExecutor(workers) as pool:
        futs = [pool.submit(one, t) for t in todo]
        for i, f in enumerate(as_completed(futs), 1):
            t, task, err = f.result()
            good = task is not None and task.get("status_code") == 20000
            ok += good
            failed += not good
            spent += (task or {}).get("cost") or 0
            batch.append((t, task, err))
            if len(batch) >= 25 or i == len(todo):
                flush()
                print(f"  live: {i}/{len(todo)} answered · ok {ok} · failed {failed} · ${spent:.3f}", flush=True)
    flush()
    summary.update(collected=ok, failed=failed, cost_usd=round(spent, 4))
    return summary
