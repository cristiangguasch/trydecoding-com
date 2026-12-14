"""DataForSEO cost estimate for daily ChatGPT tracking."""
from __future__ import annotations

import datetime as dt

from . import collector, config


def estimate(prompts_per_day: int | None = None) -> dict:
    s = config.load()
    n = prompts_per_day if prompts_per_day is not None else len(collector.planned_tasks(dt.date.today()))
    out = dict(tasks_per_day=n, tasks_per_week=n * 7, modes={})
    for mode, price in s["pricing_usd_per_task"].items():
        out["modes"][mode] = dict(per_task=price, per_day=n * price, per_week=n * 7 * price,
                                  per_month=n * 30 * price, per_year=n * 365 * price)
    by_region = {}
    for t in collector.planned_tasks(dt.date.today()):
        by_region[t["market"]["region"]] = by_region.get(t["market"]["region"], 0) + 1
    out["by_region"] = by_region
    return out


def judge_estimate(con=None, tasks_per_day: int | None = None) -> dict:
    """Claude judge cost: answers that name you per day x average cost per judged answer."""
    from . import db
    s = config.load()
    own_con = con is None
    con = con or db.connect(read_only=True)
    rate = con.execute("""SELECT avg(mentioned::INT) FROM runs
                          WHERE run_date >= (SELECT max(run_date) FROM runs) - INTERVAL 6 DAY""").fetchone()[0] or 0
    avg = con.execute("""SELECT avg(cost), count(*) FROM (SELECT cost FROM judgments
                         WHERE cost IS NOT NULL AND model = ? ORDER BY judged_at DESC LIMIT 200)""",
                      [s["judge"]["claude_model"]]).fetchone()
    if own_con:
        con.close()
    n = tasks_per_day if tasks_per_day is not None else len(collector.planned_tasks(dt.date.today()))
    # Measured average once there is enough history at the current settings; else the tested figure.
    tested = {"claude-haiku-5-5": 0.0022, "claude-sonnet-5-5": 0.033, "claude-opus-5-5": 0.07}  # measured per answer
    per_answer = avg[0] if avg[1] >= 50 else tested.get(s["judge"]["claude_model"], 0.07)
    judged_per_day = n * rate
    return dict(mention_rate=rate, judged_per_day=judged_per_day, per_answer=per_answer, measured_avg=avg[0],
                measured_n=avg[1], per_day=judged_per_day * per_answer, per_week=judged_per_day * per_answer * 7,
                per_month=judged_per_day * per_answer * 30, model=s["judge"]["claude_model"],
                effort=s["judge"].get("effort"))
