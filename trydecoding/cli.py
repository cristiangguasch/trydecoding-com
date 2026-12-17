"""Decoding command line. Run `uv run trydecoding --help`."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

from . import config

PLIST = Path.home() / "Library/LaunchAgents/com.trydecoding.daily.plist"


def _print(d):
    print(json.dumps(d, indent=2, default=str))


def cmd_creds(a):
    from . import creds
    if a.action == "set":
        creds.set_interactive()
    elif a.action == "delete":
        creds.delete()
    else:
        login, _ = creds.get()
        print(f"Credentials found for {login[:3]}***")


def cmd_check_api(a):
    from .dataforseo import DataForSEO
    c = DataForSEO()
    locs = {l.get("location_code") for l in c.locations()}
    langs = {l.get("language_code") for l in c.languages()}
    for m in config.load()["markets"]:
        print(f"{m['region']:<16} location {m['location_code']}: {'ok' if m['location_code'] in locs else 'NOT LISTED'}"
              f"   language {m['language_code']}: {'ok' if m['language_code'] in langs else 'NOT LISTED'}")


def cmd_import(a):
    from . import importer
    _print(importer.import_file(a.path, platforms=tuple(a.platform or ["ChatGPT"]), limit=a.limit))


def cmd_estimate(a):
    from . import cost
    e = cost.estimate(a.prompts_per_day)
    print(f"Tasks per day: {e['tasks_per_day']:,}  ({', '.join(f'{k}: {v}' for k, v in e['by_region'].items())})")
    print(f"{'mode':<10}{'per task':>10}{'per day':>10}{'per week':>11}{'per month':>11}{'per year':>11}")
    for m, v in e["modes"].items():
        print(f"{m:<10}{v['per_task']:>10.4f}{v['per_day']:>10.2f}{v['per_week']:>11.2f}{v['per_month']:>11.2f}{v['per_year']:>11.2f}")
    j = cost.judge_estimate(tasks_per_day=a.prompts_per_day)
    print(f"\nJudge ({j['model']}, effort {j['effort']}) via Claude Code: ~{j['judged_per_day']:.0f} answers/day name you "
          f"({j['mention_rate'] * 100:.0f}%) x ${j['per_answer']:.3f} = ${j['per_day']:.2f}/day, "
          f"${j['per_week']:.2f}/week, ${j['per_month']:.2f}/month (list price)")


def cmd_run(a):
    from . import collector
    day = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    if a.live:
        _print(collector.live(day, limit=a.limit, dry_run=a.dry_run, prompts=a.prompts))
    else:
        _print(collector.post(day, limit=a.limit, dry_run=a.dry_run, prompts=a.prompts))


def cmd_collect(a):
    from . import collector
    _print(collector.collect(wait=a.wait))


def cmd_analyze(a):
    from . import analyze
    _print(analyze.analyze(since=a.since, source=a.source, use_judge=not a.no_judge,
                           judge_since=a.judge_since, limit=a.limit, rescore=a.rescore,
                           limit_judged=a.limit_judged, judge_budget=a.judge_budget,
                           region=a.region, branded=a.branded, competitor=a.competitor, until=a.until))


def cmd_daily(a):
    from . import analyze, collector
    day = dt.date.today()
    if a.live:
        print(f"[{dt.datetime.now():%H:%M}] live mode: asking ChatGPT for {day} (up to ~2 min per answer, in parallel)")
        _print(collector.live(day, limit=a.limit, prompts=a.prompts))
    else:
        print(f"[{dt.datetime.now():%H:%M}] posting tasks for {day}")
        _print(collector.post(day, limit=a.limit, prompts=a.prompts))
        print(f"[{dt.datetime.now():%H:%M}] collecting (standard queue: up to ~45 min)")
        _print(collector.collect(wait=True))
    print(f"[{dt.datetime.now():%H:%M}] analysing")
    _print(analyze.analyze(source="dataforseo"))
    from . import judge, why_label
    if judge.available():
        print(f"[{dt.datetime.now():%H:%M}] labelling why new not-mentioned answers don't name you")
        try:
            _print(why_label.run())
        except Exception as e:  # labelling is extra: a failure here leaves the day's answers and tiers in place
            print(f"  why-label failed: {e}")
    else:
        print("  skipping why-label: judge not available")


def cmd_reparse(a):
    from . import collector
    print(f"Re-parsed {collector.reparse_raw()} raw responses. Run `trydecoding analyze --rescore --source dataforseo` next.")


def cmd_recount(a):
    from . import importer
    _print(importer.recount_mentions())
    print("Run `uv run trydecoding analyze --no-judge` next to refresh tiers and actions for them.")


def cmd_tag_names(a):
    from . import extract
    _print(extract.tag_own_names())


def cmd_reclassify(a):
    from . import db, extract
    con = db.connect()
    r = extract.reclassify_all(con)
    con.close()
    print(f"Re-tagged {r['urls']:,} distinct cited URLs.")
    for k in sorted(set(r["before"]) | set(r["after"]), key=lambda k: -r["after"].get(k, 0)):
        print(f"  {k:<22}{r['before'].get(k, 0):>10,} -> {r['after'].get(k, 0):>10,}")
    print("Run `uv run trydecoding analyze --rescore --no-judge` to refresh actions that depend on citations.")


def cmd_mentions(a):
    from . import ai_data
    for kw in a.keyword:
        _print(ai_data.search_mentions(kw, platform=a.llm, limit=a.limit, scope=a.scope))


def cmd_category_mentions(a):
    from . import categories
    _print(categories.run(limit=a.limit, platform=a.llm, only=a.term or None, dry_run=a.dry_run))


def cmd_why_label(a):
    from . import why_label
    _print(why_label.run(days=a.days, limit=a.limit, dry_run=a.dry_run))


def cmd_ai_keywords(a):
    from . import ai_data
    kws = ai_data.read_keywords(Path(a.file)) if a.file else ai_data.read_keywords()
    if not kws:
        raise SystemExit(f"No keywords. Add one per line to {ai_data.KEYWORDS_FILE} (or pass --file).")
    _print(ai_data.keyword_volume(kws, dry_run=a.dry_run))


def cmd_search_trends(a):
    from . import search_trends
    _print(search_trends.run(dry_run=a.dry_run, groups=a.group or None))


def cmd_tam(a):
    from . import tam
    _print(tam.build(per_topic=a.per_topic, days=a.days, dry_run=a.dry_run))


def cmd_site_index(a):
    from . import db, site
    con = db.connect(read_only=True)
    try:
        out = site.build(con)
    finally:
        con.close()
    print(json.dumps(out, indent=2))


def cmd_agent_check(a):
    from . import agentready
    print(json.dumps(agentready.run(), indent=2))


def cmd_dashboard(a):
    app = config.ROOT / "dashboard" / "app.py"
    sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app), "--server.headless", "true",
                              "--browser.gatherUsageStats", "false",
                              "--client.toolbarMode", "minimal"], cwd=config.ROOT))


def cmd_schedule(a):
    if a.action == "show":
        print(PLIST.read_text() if PLIST.exists() else "Not installed.")
        return
    if a.action == "uninstall":
        subprocess.call(["launchctl", "unload", str(PLIST)])
        PLIST.unlink(missing_ok=True)
        print("Removed daily schedule.")
        return
    hh, mm = (int(x) for x in a.at.split(":"))
    log = config.ROOT / "data" / "daily.log"
    log.parent.mkdir(exist_ok=True)
    uv = subprocess.check_output(["which", "uv"], text=True).strip()
    PLIST.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.trydecoding.daily</string>
  <key>ProgramArguments</key><array>
    <string>{uv}</string><string>run</string><string>--project</string><string>{config.ROOT}</string>
    <string>trydecoding</string><string>daily</string></array>
  <key>WorkingDirectory</key><string>{config.ROOT}</string>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hh}</integer><key>Minute</key><integer>{mm}</integer></dict>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict></plist>
""")
    subprocess.call(["launchctl", "unload", str(PLIST)], stderr=subprocess.DEVNULL)
    subprocess.check_call(["launchctl", "load", str(PLIST)])
    print(f"Daily run scheduled at {a.at} (runs when the Mac is awake; a missed run starts at next wake). Log: {log}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="trydecoding", description="Decoding: open-source AI visibility tracking and optimization (trydecoding.com)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("creds", help="store DataForSEO credentials in the macOS Keychain")
    s.add_argument("action", choices=["set", "check", "delete"]); s.set_defaults(fn=cmd_creds)

    s = sub.add_parser("check-api", help="free call: verify credentials and that markets are supported")
    s.set_defaults(fn=cmd_check_api)

    s = sub.add_parser("import-profound", help="stream a Profound export into DuckDB")
    s.add_argument("path"); s.add_argument("--platform", action="append", default=None)
    s.add_argument("--limit", type=int); s.set_defaults(fn=cmd_import)

    s = sub.add_parser("estimate", help="DataForSEO cost per day/week/month")
    s.add_argument("--prompts-per-day", type=int); s.set_defaults(fn=cmd_estimate)

    s = sub.add_parser("run", help="post today's tasks to DataForSEO")
    s.add_argument("--date"); s.add_argument("--limit", type=int, help="at most N tasks")
    s.add_argument("--prompts", type=int, help="only the first N prompts, in all their markets")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--live", action="store_true", help="live mode: answers come back right away, $0.004 each")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("collect", help="download finished tasks")
    s.add_argument("--wait", action="store_true"); s.set_defaults(fn=cmd_collect)

    s = sub.add_parser("analyze", help="tier, accuracy and actions")
    s.add_argument("--since"); s.add_argument("--until", help="last run date to analyse, e.g. 2026-05-31")
    s.add_argument("--source", choices=["profound", "dataforseo"])
    s.add_argument("--no-judge", action="store_true"); s.add_argument("--judge-since")
    s.add_argument("--limit", type=int); s.add_argument("--rescore", action="store_true")
    s.add_argument("--limit-judged", type=int, help="judge at most N answers (cost test)")
    s.add_argument("--region", help='only this market, e.g. "United States"')
    s.add_argument("--branded", action="store_true", help="only prompts that name your brand (sentiment)")
    s.add_argument("--competitor", action="store_true",
                   help="only competitor-sentiment prompts (scripts/add_competitor_sentiment_prompts.py)")
    s.add_argument("--judge-budget", type=float, help="override judge.daily_budget_usd for this run")
    s.set_defaults(fn=cmd_analyze)

    s = sub.add_parser("daily", help="run + collect + analyze (what the schedule runs)")
    s.add_argument("--limit", type=int, help="at most N tasks")
    s.add_argument("--prompts", type=int, help="only the first N prompts, in all their markets")
    s.add_argument("--live", action="store_true", help="live mode: answers come back right away, $0.004 each")
    s.set_defaults(fn=cmd_daily)

    s = sub.add_parser("reparse", help="rebuild DataForSEO rows from saved raw responses")
    s.set_defaults(fn=cmd_reparse)

    s = sub.add_parser("recount-mentions", help="count Profound answers that use your names as naming you")
    s.set_defaults(fn=cmd_recount)

    s = sub.add_parser("tag-names", help="re-tag which of your names each answer uses (after editing brands.yaml)")
    s.set_defaults(fn=cmd_tag_names)

    s = sub.add_parser("reclassify", help="re-tag stored citations after editing brands.yaml")
    s.set_defaults(fn=cmd_reclassify)

    s = sub.add_parser("mentions", help="LLM Mentions: where a name comes up in DataForSEO's AI answer database")
    s.add_argument("keyword", nargs="+", help='e.g. "Decoding" "trydecoding"')
    s.add_argument("--llm", choices=["chat_gpt", "google"], default="chat_gpt",
                   help="chat_gpt (US, English only) or google (AI Overviews)")
    s.add_argument("--limit", type=int, default=1000, help="rows to keep, highest AI search volume first (max 1000)")
    s.add_argument("--scope", default="any", choices=["any", "question", "answer", "brand_entities", "fan_out_queries"])
    s.set_defaults(fn=cmd_mentions)

    s = sub.add_parser("category-mentions",
                       help="LLM Mentions for every head term in config/category_terms.yaml (who gets named)")
    s.add_argument("--term", action="append", help="only this term (repeatable)")
    s.add_argument("--llm", choices=["chat_gpt", "google"], default=None, help="default: platform in the file")
    s.add_argument("--limit", type=int, default=None, help="answers kept per term (default: limit in the file)")
    s.add_argument("--dry-run", action="store_true", help="show the terms and the maximum cost, run nothing")
    s.set_defaults(fn=cmd_category_mentions)

    s = sub.add_parser("why-label", help="judge labels for why the latest not-mentioned answers don't name you")
    s.add_argument("--days", type=int, default=30, help="latest answer per prompt x market in the last N days")
    s.add_argument("--limit", type=int, default=None, help="label at most N answers")
    s.add_argument("--dry-run", action="store_true", help="show how many answers and the estimated cost, run nothing")
    s.set_defaults(fn=cmd_why_label)

    s = sub.add_parser("ai-keywords", help="AI Keyword Data: AI search volume for config/ai_keywords.txt")
    s.add_argument("--file", help="one keyword per line (default config/ai_keywords.txt)")
    s.add_argument("--dry-run", action="store_true", help="show the cost, call nothing")
    s.set_defaults(fn=cmd_ai_keywords)

    s = sub.add_parser("search-trends", help="Search Trends: Google Trends for config/search_trends.yaml (DataForSEO)")
    s.add_argument("--group", action="append", help="only this group (repeatable); default all")
    s.add_argument("--dry-run", action="store_true", help="show the cost, call nothing")
    s.set_defaults(fn=cmd_search_trends)

    s = sub.add_parser("tam", help="AI TAM: AI search volume and intent for each topic's fan-out queries")
    s.add_argument("--per-topic", type=int, default=50, help="most frequent fan-out queries kept per topic")
    s.add_argument("--days", type=int, default=90, help="fan-out queries from the last N days")
    s.add_argument("--dry-run", action="store_true", help="show the keywords and cost, call nothing")
    s.set_defaults(fn=cmd_tam)

    s = sub.add_parser("site-index", help="free: index your pages (sitemaps, llms.txt, cited pages) so actions name real URLs")
    s.set_defaults(fn=cmd_site_index)
    s = sub.add_parser("agent-check", help="free: agent readiness of your site (rendering, robots, llms.txt, schema, MCP, API)")
    s.set_defaults(fn=cmd_agent_check)

    s = sub.add_parser("dashboard", help="open the dashboard"); s.set_defaults(fn=cmd_dashboard)

    s = sub.add_parser("schedule", help="install/uninstall the daily macOS launchd job")
    s.add_argument("action", choices=["install", "uninstall", "show"]); s.add_argument("--at", default="06:00")
    s.set_defaults(fn=cmd_schedule)

    a = p.parse_args(argv)
    if getattr(a, "platform", "x") is None:
        a.platform = ["ChatGPT"]
    from .dataforseo import AuthError
    try:
        a.fn(a)
    except AuthError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
