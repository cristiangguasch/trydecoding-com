"""Scores runs: recommendation tier (+ competitor tiers), accuracy claims, and next action."""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

from . import actions, config, db, extract, judge


def analyze(since: str | None = None, source: str | None = None, use_judge: bool = True,
            judge_since: str | None = None, limit: int | None = None, rescore: bool = False, region: str | None = None,
            limit_judged: int | None = None, judge_budget: float | None = None, branded: bool = False,
            competitor: bool = False, until: str | None = None) -> dict:
    s = config.load()
    own = s.own_brand
    comp = set(s.competitors)
    con = db.connect()
    judge_on = use_judge and judge.available()
    judge_since = dt.date.fromisoformat(judge_since) if judge_since else dt.date.today() - dt.timedelta(days=7)

    from . import metrics
    pt = metrics.prompt_topics()
    # Competitor-sentiment prompts ("Is Profound accurate?"): judged whether or not the answer names you,
    # grading the competitor the prompt asks about.
    subject = dict(pt.dropna(subset=["competitor_of"])[["prompt_id", "competitor_of"]].itertuples(index=False))
    # judge.competitors_everywhere: also judge answers that don't name you but name a competitor, so competitor tiers
    # come from every answer, not only the ones that name you (recommendation share without estimates).
    # Competitors are found in each source's own mentions plus run_names.brands (brands.yaml names matched in the
    # text): imported Profound mentions use Profound's brand list, which can leave out brands you track.
    everywhere = bool(s["judge"].get("competitors_everywhere", False))
    where, args = ["1=1"], []
    if since:
        where.append("r.run_date >= ?"); args.append(since)
    if until:
        where.append("r.run_date <= ?"); args.append(until)
    if source:
        where.append("r.source = ?"); args.append(source)
    if region:
        where.append("r.region = ?"); args.append(region)
    if competitor:  # only competitor-sentiment prompts (Competitor sentiment tab)
        where.append("r.prompt_id IN (SELECT unnest(?))"); args.append(list(subject))
    if branded:  # only prompts that name your brand (Brand sentiment tab)
        where.append("r.prompt_id IN (SELECT unnest(?))"); args.append(pt.loc[pt["branded"], "prompt_id"].tolist())
    if not rescore:
        # Not yet analysed, or mentioned-but-unscored runs the judge can now score.
        cond = "a.run_id IS NULL"
        if judge_on:
            cond += (" OR (r.run_date >= ? AND ((r.mentioned AND j.run_id IS NULL) OR"
                     " (r.prompt_id IN (SELECT unnest(?)) AND (j.run_id IS NULL OR j.model = 'rule'))"
                     + (" OR (NOT r.mentioned AND list_has_any(list_concat(r.mentions, coalesce(n.brands, []::VARCHAR[])), ?)"
                        " AND (j.run_id IS NULL OR j.model = 'rule'))"
                        if everywhere else "") + "))")
            args += [judge_since, list(subject)] + ([sorted(comp)] if everywhere else [])
        where.append(f"({cond})")
    sql = f"""
        SELECT r.run_id, r.run_date, r.prompt_id, r.region, r.prompt, r.response, r.mentioned, r.position,
               r.mentions, r.fanout, coalesce(n.brands, []::VARCHAR[]) AS names
        FROM runs r
        LEFT JOIN run_names n ON n.run_id = r.run_id
        LEFT JOIN actions a ON a.run_id = r.run_id
        LEFT JOIN judgments j ON j.run_id = r.run_id AND j.brand = '{own.replace("'", "''")}'
        WHERE {' AND '.join(where)}
        ORDER BY r.run_date DESC
        {f'LIMIT {int(limit)}' if limit else ''}"""
    runs = con.execute(sql, args).fetchdf()
    if runs.empty:
        con.close()
        return dict(analysed=0, judged=0, judge_available=judge_on)

    ids = runs["run_id"].tolist()
    con.execute("CREATE OR REPLACE TEMP TABLE _ids AS SELECT unnest(?) AS run_id", [ids])
    cits = con.execute("SELECT c.* FROM citations c JOIN _ids USING (run_id)").fetchdf()
    cit_by = {k: g.to_dict("records") for k, g in cits.groupby("run_id")} if not cits.empty else {}
    _ej = con.execute("SELECT j.run_id, j.tier, j.quote, j.model FROM judgments j JOIN _ids USING (run_id) "
                      "WHERE j.brand = ?", [own]).fetchall()
    existing_j = {r[0]: (r[1], r[2]) for r in _ej}
    judged_before = {r[0] for r in _ej if r[3] != "rule"}  # a 'rule' row is just "not named", not a judge score
    existing_bad = {}
    for rid, claim, verdict in con.execute(
            "SELECT c.run_id, c.claim, c.verdict FROM claims c JOIN _ids USING (run_id) "
            "WHERE c.verdict IN ('incorrect','outdated')").fetchall():
        existing_bad.setdefault(rid, []).append(dict(claim=claim, verdict=verdict))
    con.close()  # judging can take hours: hold the database only while writing, so the dashboard can read

    # 1) Judge in parallel, in chunks, saving as we go (a crash loses at most one chunk).
    def _date(x):
        return x.date() if hasattr(x, "date") else x

    def _tracked(r) -> list[str]:
        """Brands named in the answer: the source's own mentions, then brands.yaml names found in the text."""
        return list(dict.fromkeys((list(r.mentions) if r.mentions is not None else [])
                                  + (list(r.names) if r.names is not None else [])))

    def _grade(r) -> list[str]:
        """Competitors to grade: the one a competitor-sentiment prompt asks about first, then others named."""
        named = [m for m in _tracked(r) if m in comp]
        first = [subject[r.prompt_id]] if r.prompt_id in subject else []
        return list(dict.fromkeys(first + named))[: max(s["judge"]["max_competitors"], len(first))]

    def _names_comp(r) -> bool:
        return everywhere and any(m in comp for m in _tracked(r))

    need = [r for r in runs.itertuples(index=False)
            if judge_on and (r.mentioned or r.prompt_id in subject or _names_comp(r)) and r.response
            and _date(r.run_date) >= judge_since and (rescore or r.run_id not in judged_before)]
    if limit_judged is not None:
        need = need[:limit_judged]
    results, spent, judged, failed = {}, 0.0, 0, 0
    budget = judge_budget if judge_budget is not None else s["judge"].get("daily_budget_usd")
    model = judge.model_name()
    if need:
        print(f"  judging {len(need):,} answers with {model} ({s['judge']['concurrency']} in parallel)", flush=True)
    with ThreadPoolExecutor(max_workers=s["judge"]["concurrency"]) as pool:
        for k in range(0, len(need), 40):
            if budget and spent >= budget:
                print(f"  judge budget ${budget:.2f} reached; {len(need) - k:,} answers left unscored for the next run")
                break
            chunk = need[k:k + 40]
            futs = {pool.submit(judge.judge, r.prompt, r.response, own, _grade(r)): r for r in chunk}
            j_rows, c_rows, o_rows = [], [], []
            for fut in as_completed(futs):
                r = futs[fut]
                try:
                    out = fut.result()
                except Exception as e:  # keep going; the run stays unscored and is retried next time
                    failed += 1
                    print(f"  judge failed on {r.run_id}: {str(e)[:200]}")
                    continue
                judged += 1
                spent += out.get("_cost") or 0
                if not r.mentioned and r.prompt_id not in subject:
                    # Judged for its competitors only: the brand matcher found no name of yours, so your tier stays
                    # not_mentioned (as for visibility) and no claims about you are kept.
                    out["own"] = dict(tier="not_mentioned", quote="", reason="Brand absent")
                    out["claims"] = []
                results[r.run_id] = out
                j_rows.append(dict(run_id=r.run_id, brand=own, tier=out["own"]["tier"], quote=out["own"]["quote"],
                                   reason=out["own"]["reason"], model=model, cost=out.get("_cost")))
                seen = {own}
                for c in out["competitors"]:
                    if c["brand"] not in seen:  # the judge can list a brand twice; keep its first tier
                        seen.add(c["brand"])
                        j_rows.append(dict(run_id=r.run_id, brand=c["brand"], tier=c["tier"], quote=c["quote"],
                                           reason="", model=model, cost=None))
                for c in out["claims"]:
                    c_rows.append(dict(run_id=r.run_id, **c))
                tracked = set(r.mentions if r.mentions is not None else [])
                others = [b for b in out.get("other_brands", [])
                          if b not in tracked and not extract.find_mentions(b, [])  # drop tracked brands/aliases
                          and not extract.is_generic_label(b)]  # and categories ("AI visibility tool")
                for i, b in enumerate(dict.fromkeys(others), 1):
                    o_rows.append(dict(run_id=r.run_id, rank=i, brand=b))
            ids_done = list({row["run_id"] for row in j_rows})
            if ids_done:
                con = db.connect()
                con.execute("CREATE OR REPLACE TEMP TABLE _j AS SELECT unnest(?) AS run_id", [ids_done])
                con.execute("DELETE FROM judgments WHERE run_id IN (SELECT run_id FROM _j)")
                con.execute("DELETE FROM claims WHERE run_id IN (SELECT run_id FROM _j)")
                con.execute("DELETE FROM other_brands WHERE run_id IN (SELECT run_id FROM _j)")
                db.append(con, "judgments", j_rows)
                db.append(con, "claims", c_rows)
                db.append(con, "other_brands", o_rows)
                con.close()
            print(f"  judged {judged:,}/{len(need):,} · failed {failed} · ${spent:.2f}", flush=True)

    # 2) Tier -> action for every selected run.
    con = db.connect()
    act_rows, j_rows, c_rows = [], [], []
    for i, r in enumerate(runs.itertuples(index=False), 1):
        mentions = list(r.mentions) if r.mentions is not None else []
        fanout = list(r.fanout) if r.fanout is not None else []
        rc = cit_by.get(r.run_id, [])
        run_date = _date(r.run_date)
        tier, quote, bad = None, "", existing_bad.get(r.run_id, [])
        if not r.mentioned:
            tier = "not_mentioned"
            if r.run_id not in existing_j and r.run_id not in results:  # the judge already wrote one
                j_rows.append(dict(run_id=r.run_id, brand=own, tier=tier, quote="", reason="Brand absent", model="rule"))
        elif r.run_id in results:
            out = results[r.run_id]
            tier, quote = out["own"]["tier"], out["own"]["quote"]
            bad = [c for c in out["claims"] if c["verdict"] in ("incorrect", "outdated")]
        elif r.run_id in existing_j:
            tier, quote = existing_j[r.run_id]
        pos = None if pd.isna(r.position) else int(r.position)
        if pos is not None:
            ahead = [m for m in mentions[: int(pos) - 1] if m in comp]
        else:
            ahead = [m for m in mentions if m in comp][:2]
        action, detail, prio = actions.decide(tier or "unscored", int(pos) if pos else None, rc, fanout, ahead, bad, quote)
        act_rows.append(dict(run_id=r.run_id, run_date=run_date, prompt_id=r.prompt_id, region=r.region,
                             tier=tier or "unscored", action=action, detail=detail, priority=prio))
        if len(act_rows) >= 5000:
            _flush(con, act_rows, j_rows, c_rows)
            print(f"  actions {i:,}/{len(runs):,}", flush=True)
    _flush(con, act_rows, j_rows, c_rows)
    con.close()
    return dict(analysed=len(runs), judged=judged, judge_failed=failed, judge_cost_usd=round(spent, 2),
                judge_available=judge_on)


def _flush(con, act_rows, j_rows, c_rows):
    if act_rows:
        con.execute("CREATE OR REPLACE TEMP TABLE _a AS SELECT unnest(?) AS run_id", [[a["run_id"] for a in act_rows]])
        con.execute("DELETE FROM actions WHERE run_id IN (SELECT run_id FROM _a)")
    db.append(con, "actions", act_rows)
    db.append(con, "judgments", j_rows, or_ignore=True)
    db.append(con, "claims", c_rows)
    act_rows.clear(); j_rows.clear(); c_rows.clear()
