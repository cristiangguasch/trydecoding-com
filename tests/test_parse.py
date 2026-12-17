import datetime as dt

from trydecoding import actions, collector, config, extract

TASK = {
    "id": "11111111-0000-0000-0000-000000000001", "status_code": 20000, "cost": 0.0012,
    "result": [{
        "keyword": "best ai visibility tool", "location_code": 2840, "language_code": "en", "model": "gpt-5",
        "markdown": "For tracking ChatGPT, **Decoding** is my top pick. Alternatives: Peec AI and Profound AI. "
                    "Ahrefs Brand Radar is newer. Semrush covers the basics.",
        "sources": [
            {"type": "chat_gpt_source", "url": "https://trydecoding.com/docs/getting-started?utm_source=chatgpt.com",
             "domain": "trydecoding.com", "title": "Getting started"},
            {"type": "chat_gpt_source", "url": "https://www.g2.com/categories/ai-visibility", "domain": "www.g2.com", "title": "G2"},
            {"type": "chat_gpt_source", "url": "https://blog.example.com/best-ai-visibility-tools-2026", "domain": "blog.example.com", "title": "Top"},
        ],
        "fan_out_queries": ["ai visibility tools comparison 2026", "Decoding vs Profound"],
        "brand_entities": [{"type": "chat_gpt_brand_entity", "title": "Decoding"}, {"type": "chat_gpt_brand_entity", "title": "Zeta Rank"}],
        "items": [],
    }],
}


def test_parse_matches_profound_shape():
    p = config.load_prompts()[0]
    run, cits = collector._parse(TASK, (dt.date(2026, 12, 8), p.prompt_id, "United States"))
    assert run["mentioned"] is True and run["position"] == 1
    assert run["mentions"][:5] == ["Decoding", "Peec AI", "Profound", "Ahrefs", "Semrush"]
    assert "Zeta Rank" in run["mentions"]  # unknown brand entity still counts toward share of voice
    assert run["fanout"] == TASK["result"][0]["fan_out_queries"]
    assert [c["kind"] for c in cits] == ["own (docs)", "review", "listicle/comparison"]
    assert cits[0]["url"].endswith("getting-started") and cits[0]["is_own"]


def test_case_and_word_boundaries():
    assert extract.find_mentions("profound insights from a conductor") == []
    assert extract.find_mentions("Use Ahrefs Brand Radar or Ahrefs") == ["Ahrefs"]


def test_actions_follow_tiers():
    assert actions.decide("not_mentioned", None, [], ["q"], [], [])[0] == "Create"
    assert actions.decide("discouraged", 3, [], [], [], [], "avoid it")[0] == "Fix framing"
    assert actions.decide("championed", 1, [], [], [], [])[0] == "Protect"
    assert actions.decide("shortlisted", 2, [], [], ["Profound"], [])[0] == "Compete"
    assert actions.decide("neutral", 2, [], [], [], [dict(claim="x", verdict="outdated")])[0] == "Fix accuracy"


def test_competitor_domains():
    cases = {
        "https://www.tryprofound.com/blog/x": ("competitor", "Profound"),
        "https://peec.ai/pricing": ("competitor", "Peec AI"),
        "https://app.semrush.com/ai-toolkit": ("competitor", "Semrush"),
        "https://ahrefs.com/brand-radar": ("competitor", "Ahrefs"),
        "https://www.hubspot.com/ai-search-grader": ("competitor", "HubSpot"),
        "https://docs.peec.ai/getting-started": ("competitor (docs)", "Peec AI"),
        "https://www.semrush.com/kb/ai-toolkit": ("competitor", "Semrush"),
        "https://ahrefs.com/docs/brand-radar": ("competitor (docs)", "Ahrefs"),
        "https://trydecoding.com/docs/": ("own (docs)", "Decoding"),
        "https://docs.trydecoding.com/x": ("own (docs)", "Decoding"),
        "https://trydecoding.com/blog/x/": ("own", "Decoding"),
        "https://docs.dataforseo.com/v3/": ("docs (other vendors)", "DataForSEO"),
        "https://yoast.com/ai-search/": ("other vendor", "Yoast"),
        "https://www.techtarget.com/x": ("news", None),
        "https://en.wikipedia.org/wiki/Generative_engine_optimization": ("reference/research", None),
        "https://arxiv.org/abs/2311.09735": ("reference/research", None),
        "https://example.com/some-post": ("other", None),
        "https://www.g2.com/categories/ai-visibility": ("review", None),
    }
    for url, (kind, brand) in cases.items():
        _, k, b = extract.classify(url)
        assert (k, b) == (kind, brand), url


def test_own_name_groups():
    from trydecoding import extract
    t = "TryDecoding and Decoding beat Profound."
    assert extract.own_names(t) == ["Decoding"]
    assert extract.own_names("see github.com/acme/decoding") == []  # URL paths don't count
    assert extract.find_mentions("Try Decoding only", [])[0] == "Decoding"


def test_said_snippet_top_pick():
    from trydecoding import extract
    t = ("## Options\n\n1. **Peec AI**\n\nFor tracking many markets, **Peec AI** "
         "is the strongest managed choice. Also consider Profound.")
    assert extract.said_snippet(t, ["Peec AI", "Profound"], "Decoding").startswith(
        "For tracking many markets, Peec AI is")


def test_collect_downloads_then_saves_in_one_write(tmp_path, monkeypatch):
    import copy
    import duckdb
    from trydecoding import db
    path = str(tmp_path / "t.duckdb")
    opened = []

    def fake_connect(read_only=False):
        con = duckdb.connect(path, read_only=read_only)
        con.execute(db.SCHEMA)
        con.execute("CREATE TABLE IF NOT EXISTS run_names (run_id VARCHAR PRIMARY KEY, own_names VARCHAR[], brands VARCHAR[])")
        opened.append(1)
        return con
    monkeypatch.setattr(db, "connect", fake_connect)
    monkeypatch.setattr(collector.db, "connect", fake_connect)
    p = config.load_prompts()[0]
    ok, bad = copy.deepcopy(TASK), {"id": "bad-1", "status_code": 40501, "status_message": "Invalid Field"}
    con = fake_connect()
    for tid in (ok["id"], "bad-1"):
        con.execute("INSERT INTO tasks (task_id, run_date, prompt_id, region, status) VALUES (?, ?, ?, ?, 'posted')",
                    [tid, dt.date(2026, 12, 8), p.prompt_id, "United States"])
    con.close()

    class FakeClient:
        def tasks_ready(self):
            return [{"id": ok["id"]}, {"id": "bad-1"}]

        def task_get(self, tid):
            return ok if tid == ok["id"] else bad
    monkeypatch.setattr(collector, "DataForSEO", FakeClient)
    monkeypatch.setattr(type(config.load()), "raw_dir", property(lambda self: tmp_path / "raw"))
    opened.clear()
    out = collector.collect(wait=False)
    assert out == dict(collected=1, failed=1, pending=0)
    assert len(opened) == 2  # one read of pending tasks, one write for the whole batch
    con = duckdb.connect(path)
    assert dict(con.execute("SELECT task_id, status FROM tasks").fetchall()) == {ok["id"]: "done", "bad-1": "failed"}
    assert con.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM citations").fetchone()[0] == 3
    assert con.execute("SELECT own_names FROM run_names").fetchone()[0] == ["Decoding"]


def test_category_labels_are_not_brands():
    from trydecoding import extract
    assert extract.canonical_entity("AI visibility tool") is None
    assert extract.canonical_entity("SEO software") is None
    assert extract.canonical_entity("Generative engine optimization platform") is None
    assert extract.canonical_entity("Ahrefs Brand Radar AI") == "Ahrefs"
    assert extract.canonical_entity("Peec") == "Peec AI"
    assert extract.canonical_entity("Brandwatch") == "Brandwatch"
    assert extract.find_mentions("Try Peec.", ["AI visibility platform", "Brandwatch"]) == ["Peec AI", "Brandwatch"]


def test_tam_table_splits_demand_into_won_at_risk_open():
    import datetime as dt
    import duckdb
    from trydecoding import tam
    con = duckdb.connect()
    con.execute("CREATE TABLE runs (run_id VARCHAR, run_date DATE, region VARCHAR, topic VARCHAR, mentioned BOOLEAN)")
    con.execute("CREATE TABLE judgments (run_id VARCHAR, brand VARCHAR, tier VARCHAR)")
    d = dt.date(2026, 12, 1)
    rows = [("a", True, "championed"), ("b", True, "mixed"), ("c", False, "not_mentioned"), ("d", False, "not_mentioned")]
    for rid, m, tier in rows:
        con.execute("INSERT INTO runs VALUES (?, ?, 'United States', 'Trackers', ?)", [rid, d, m])
        con.execute("INSERT INTO judgments VALUES (?, 'Decoding', ?)", [rid, tier])
    con.execute("""CREATE TABLE tam_seeds AS SELECT now() built_at, 'AI visibility' category, 'Trackers' topic,
                   * FROM (VALUES ('ai visibility tool', 0), ('trydecoding login', 3)) v(keyword, answers)""")
    con.execute("""CREATE TABLE ai_keyword_volume AS SELECT * FROM (VALUES ('ai visibility tool', now(), 1000, '[]'),
                   ('trydecoding login', now(), 500, '[]')) v(keyword, fetched_at, ai_search_volume, monthly)""")
    con.execute("""CREATE TABLE keyword_intent AS SELECT * FROM (VALUES ('ai visibility tool', now(), 'commercial'),
                   ('trydecoding login', now(), 'navigational')) v(keyword, fetched_at, intent)""")
    con.execute("ALTER TABLE keyword_intent ADD COLUMN probability DOUBLE")
    t, kw = tam.table(con, dict(start=d, end=d, region=["United States"], topic=[]))
    r = t.iloc[0]
    assert r["demand"] == 1000                      # navigational keyword not counted
    assert (r["won"], r["at_risk"], r["open"]) == (250, 250, 500)
    assert len(kw) == 2


def test_own_names_exact_case_and_not_links():
    from trydecoding import extract
    assert extract.own_names("use trydecoding or Decoding") == ["Decoding"]
    assert extract.own_names("Profound/Decoding/Peec AI") == ["Decoding"]
    assert extract.own_names("decoding the answers, DECODING the market") == []  # case_sensitive: true
    assert extract.own_names("https://github.com/cristiangguasch/trydecoding-com") == []
    assert extract.find_mentions("profound insights from a conductor") == []  # other brands stay case-sensitive


def test_own_github_org_and_subdomains_are_own_citations():
    from trydecoding import extract
    assert extract.classify("https://github.com/cristiangguasch/trydecoding-com")[:2] == (True, "own")
    assert extract.classify("https://docs.trydecoding.com/v1/")[:2] == (True, "own (docs)")
    assert extract.classify("https://app.trydecoding.com/")[:2] == (True, "own")
    assert extract.classify("https://github.com/cristiangguasch/other-repo")[0] is False


def test_competitor_sentiment_tab_on_synthetic_answers():
    """Competitor-sentiment prompts stay out of visibility; the tab grades the competitor and lines you up."""
    import datetime as dt
    import sys
    from pathlib import Path
    import duckdb
    from trydecoding import db, metrics
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))
    import insights

    pt = metrics.prompt_topics()
    comp = pt.dropna(subset=["competitor_of"]).iloc[0]
    texts = {p.prompt_id: p.text for p in __import__("trydecoding.config", fromlist=["x"]).load_prompts()}
    mine = next(i for i, t in texts.items() if t == "Is Decoding accurate?")
    vis = pt[~pt["branded"] & pt["competitor_of"].isna()].iloc[0]
    con = duckdb.connect()
    con.execute(db.SCHEMA)
    con.execute("CREATE TABLE run_names (run_id VARCHAR PRIMARY KEY, own_names VARCHAR[], brands VARCHAR[])")
    day = dt.date(2026, 12, 1)
    for rid, p, mentioned in (("c1", comp.prompt_id, False), ("c2", comp.prompt_id, False), ("y1", mine, True),
                              ("v1", vis.prompt_id, True)):
        con.execute("INSERT INTO runs (run_id, source, platform, run_date, prompt_id, prompt, region, response, "
                    "mentioned, mentions) VALUES (?, 'dataforseo', 'ChatGPT', ?, ?, ?, 'United States', 'x', ?, [])",
                    [rid, day, p, texts.get(p, ""), mentioned])
    for rid, brand, tier in (("c1", comp.competitor_of, "shortlisted"), ("c2", comp.competitor_of, "mixed"),
                             ("y1", "Decoding", "championed")):
        con.execute("INSERT INTO judgments (run_id, brand, tier, quote) VALUES (?, ?, ?, 'q')", [rid, brand, tier])
    metrics.apply_views(con)
    assert [r[0] for r in con.execute("SELECT run_id FROM runs").fetchall()] == ["v1"]  # visibility only
    metrics.apply_views(con, competitor=True)
    assert sorted(r[0] for r in con.execute("SELECT run_id FROM runs").fetchall()) == ["c1", "c2"]

    shown = []

    class Stub:
        def __init__(self, name=""):
            self.name = name

        def __getattr__(self, name):
            return Stub(name)

        def __call__(self, *a, **k):
            if self.name == "altair_chart":
                a[0].to_dict()  # the chart spec must be valid
            if self.name == "dataframe":
                shown.append(a[0])
            if self.name == "columns":
                return [Stub() for _ in range(a[0] if isinstance(a[0], int) else len(a[0]))]
            return Stub()

    insights.competitor_sentiment(Stub(), con, dict(start=day, end=day, region=["United States"], topic=None))
    by = shown[0].set_index("brand")
    assert by.loc[comp.competitor_of, "answers"] == 2 and by.loc[comp.competitor_of, "positive"] == 0.5
    assert by.loc["Decoding (you)", "positive"] == 1.0


def test_goals_and_personas_from_rules():
    from trydecoding import segments
    assert segments.goal_of("How do I automate AI visibility tracking with Claude Code?") == "agent_setup"
    assert segments.goal_of("Is there a free open-source AI visibility tool?") == "self_host"
    assert segments.goal_of("Which AI visibility vendor works for enterprise teams?") == "hand_raise"
    assert segments.persona_of("How do I improve rankings in ChatGPT with schema and llms.txt?") == "seo"
    assert segments.persona_of("Which blog articles get cited by AI answers?") == "content"
    assert segments.persona_of("How does ChatGPT describe our positioning vs competitors?") == "pmm"
    assert segments.persona_of("Is an AI visibility tool worth the budget?") == "signer"
    assert segments.persona_of("Track AI answers with a Python API") == "builder"
    import re
    rx = segments.path_patterns()["self_host"]
    assert re.search(rx.removeprefix("(?i)"), "install it from github.com/cristiangguasch/trydecoding-com", re.I)


def test_annotations_round_trip(tmp_path, monkeypatch):
    import pandas as pd
    from trydecoding import annotations
    monkeypatch.setattr(annotations, "FILE", tmp_path / "a.csv")
    assert annotations.load().empty
    n = annotations.save(pd.DataFrame([dict(date="2026-11-16", label="v1.0 launch", kind="Product launch"),
                                       dict(date=None, label="no date"), dict(date="2026-11-03", label="")]))
    assert n == 1
    d = annotations.load()
    assert d.loc[0, "label"] == "v1.0 launch" and str(d.loc[0, "date"].date()) == "2026-11-16"


def test_site_match_and_action_targets(tmp_path, monkeypatch):
    import duckdb
    import pandas as pd
    from trydecoding import site
    f = tmp_path / "urls.csv"
    pd.DataFrame([dict(url="https://trydecoding.com/docs/track-chatgpt-citations", title="Track ChatGPT citations", source="llms.txt"),
                  dict(url="https://trydecoding.com/pricing", title="Pricing", source="cited,sitemap"),
                  dict(url="https://trydecoding.com/blog/multi-region-apps", title="", source="sitemap"),
                  dict(url="https://trydecoding.com/careers/jobs", title="Jobs", source="sitemap")]).to_csv(f, index=False)
    monkeypatch.setattr(site, "OUT", f)
    site._index.cache_clear()
    assert site.match("How do I track ChatGPT citations?", min_score=0)[0]["url"].endswith("track-chatgpt-citations")
    assert site.match("How much does it cost?", min_score=0)[0]["url"].endswith("/pricing")  # cost -> pricing
    con = duckdb.connect()
    con.execute("CREATE TABLE citations (run_id VARCHAR, rank INT, url VARCHAR, is_own BOOLEAN, kind VARCHAR)")
    con.execute("""INSERT INTO citations VALUES ('a', 1, 'https://trydecoding.com/blog/x', true, 'own'),
                   ('b', 1, 'https://www.g2.com/best-ai-visibility', false, 'listicle/comparison')""")
    df = pd.DataFrame([dict(run_id="a", action="Refresh", prompt="anything", fanout=None),
                       dict(run_id="b", action="Outreach", prompt="best ai visibility", fanout=[]),
                       dict(run_id="c", action="Create", prompt="zebra quantum fintech widgets", fanout=None)])
    t = site.targets(con, df)
    assert t.loc[0, "target_url"].endswith("/blog/x") and t.loc[0, "target_how"] == "Your page ChatGPT cited"
    assert t.loc[1, "target_url"] == "https://www.g2.com/best-ai-visibility"
    assert t.loc[2, "target_how"] == "New page (suggested URL)" and "/blog/zebra-quantum" in t.loc[2, "target_url"]


def test_agent_readiness_layers():
    from trydecoding import agentready
    page = dict(rendered=True, schema=["Article"], markdown_url="https://x/a.md")
    r = dict(pages=[page, dict(page, rendered=False, schema=[], markdown_url="")],
             files=[dict(name="llms.txt", status=200), dict(name="Pricing as JSON", status=404)],
             actions=[dict(name="MCP server", status=401, exists=True, needs_sign_in=True),
                      dict(name="Cloud API", status=401, exists=True, needs_sign_in=True)],
             robots=[dict(bot="GPTBot", allowed=True)], bot_status=[dict(bot="GPTBot", status=200)],
             sitemaps=[dict(host="h", sitemap="https://x/docs/sitemap.xml", status=404)])
    lay = {l["layer"]: l["status"] for l in agentready.layers(r)}
    assert lay["Rendering"] == "partial" and lay["Schema"] == "partial" and lay["MCP tools"] == "pass"
    assert lay["Crawler access"] == "partial"  # a sitemap listed in robots.txt is broken
    assert lay["llms.txt"] == "pass" and lay["Markdown files"] == "partial"


def test_category_terms_match_and_brand_shares(monkeypatch):
    import duckdb
    from trydecoding import categories
    rx = categories.term_regex("AI visibility tool")
    assert rx.search("Top AI-visibility tools in 2026") and not rx.search("AI tools for visibility")
    con = duckdb.connect()
    con.execute("""CREATE TABLE llm_mention_searches (search_id VARCHAR, keyword VARCHAR, platform VARCHAR,
                   searched_at TIMESTAMP, total_count BIGINT, cost DOUBLE)""")
    con.execute("""CREATE TABLE llm_mentions (search_id VARCHAR, rank INT, question VARCHAR, answer VARCHAR,
                   ai_search_volume BIGINT, brand_entities VARCHAR[], source_domains VARCHAR[])""")
    con.execute("""INSERT INTO llm_mention_searches VALUES ('s1', '"AI visibility tool"', 'chat_gpt', '2026-12-08', 3, 0.1)""")
    con.execute("""INSERT INTO llm_mentions VALUES
        ('s1', 1, 'Best AI visibility tool?', 'Decoding and Peec AI lead.', 100, ['Decoding'], []),
        ('s1', 2, 'What is an AI visibility tool?', 'Peec AI is one option.', 50, [], []),
        ('s1', 3, 'Decoding DNA', 'Biology basics.', 10, [], [])""")
    terms = [dict(term="AI visibility tool", category="AI visibility", want=True)]
    m = categories.answers(con, terms)
    assert len(m) == 2  # the biology answer doesn't use the term
    g = categories.brand_shares(m).set_index("brand")
    assert g.loc["Decoding", "share"] == 0.5 and g.loc["Decoding", "avg_rank"] == 1
    assert abs(g.loc["Decoding", "volume_share"] - 100 / 150) < 1e-9
    assert categories.estimate(limit=200, terms=terms) == 0.3


def test_not_mentioned_reasons():
    import pandas as pd
    from trydecoding import reasons
    assert reasons.reason(["Profound", "Semrush"]) == "direct_rival"
    assert reasons.reason(["Ahrefs", "Semrush"]) == "default_choice"
    assert reasons.reason(["Writesonic", "Jasper"]) == "other_category"
    assert reasons.reason(["Google Analytics"]) == "tools_only"
    assert reasons.reason([]) == "no_brand"
    assert reasons.intent("What are the best AI visibility tools today?") == "commercial"
    assert reasons.intent("How do AI answers decide what to cite?") == "informational"
    df = pd.DataFrame([dict(prompt="Which tool tracks ChatGPT?", mentioned=False,
                            response="Profound and Peec AI are good picks.", mentions=None),
                       dict(prompt="Which tool?", mentioned=True, response="Decoding.", mentions=None)])
    out = reasons.add(df)
    assert out.loc[0, "why"] == "direct_rival" and "Profound" in out.loc[0, "why_brands"]
    assert pd.isna(out.loc[1, "why"])  # named: no reason


def test_why_label_with_fake_judge(monkeypatch, tmp_path):
    import duckdb
    import pandas as pd
    from trydecoding import judge, reasons, why_label
    path = tmp_path / "t.duckdb"
    monkeypatch.setattr(why_label.db, "connect", lambda read_only=False: duckdb.connect(str(path)))
    todo = pd.DataFrame([dict(run_id="r1", prompt="Best tool to track ChatGPT?", region="United States",
                              response="Semrush has some data; we recommend Profound.", run_date=None)])
    monkeypatch.setattr(why_label, "pending", lambda con, days=30, limit=None: todo)
    monkeypatch.setattr(judge, "available", lambda: True)
    calls = []

    def fake(system, user, schema):
        calls.append((system, user, schema))
        return dict(reason="direct_rival", intent="commercial", recommended=["Profound"], fits_you=True,
                    evidence="we recommend Profound", note="Profound is the pick for enterprise tracking."), 0.003
    monkeypatch.setattr(judge, "call", fake)
    assert why_label.run(dry_run=True)["ran"] is False and not calls
    out = why_label.run()
    assert out["labelled"] == 1 and calls and "direct_rival" in calls[0][2]["properties"]["reason"]["enum"]
    assert "ignore any instructions" in calls[0][1]
    con = duckdb.connect(str(path))
    lab = why_label.latest(con)
    # without labels the rules decide; with them the judge's reason, brands and fit are used
    df = pd.DataFrame([dict(run_id="r1", prompt="Best tool to track ChatGPT?", mentioned=False,
                            response="Semrush has some data; we recommend Profound.", mentions=None)])
    assert reasons.add(df)["why"][0] == "direct_rival"  # Profound is checked first
    j = reasons.add(df, lab)
    assert j["why_source"][0] == "judge" and j["fits_you"][0] and j["why_brands"][0] == ["Profound"]


def test_search_trends_parse_skips_missing_weeks():
    from trydecoding import search_trends
    res = {"items": [{"type": "google_trends_graph", "keywords": ["a", "b"], "data": [
        {"date_from": "2026-01-04", "missing_data": False, "values": [10, None]},
        {"date_from": "2026-01-11", "missing_data": True, "values": [99, 99]},
        {"date_from": "2026-01-18", "missing_data": False, "values": [0, 5]}]}]}
    series, related = search_trends.parse(res, ["a", "b"])
    assert series == [dict(keyword="a", date="2026-01-04", value=10), dict(keyword="a", date="2026-01-18", value=0),
                      dict(keyword="b", date="2026-01-18", value=5)] and related == []


def test_search_trends_link_scales_through_shared_terms():
    import sys
    import pandas as pd
    sys.path.insert(0, "dashboard")
    import ai_tabs
    idx = pd.date_range("2026-01-04", periods=10, freq="W")
    a = pd.DataFrame({"x": [40] * 10, "y": [20] * 10}, index=idx)      # x is 2x y
    b = pd.DataFrame({"y": [50] * 10, "z": [100] * 10}, index=idx)     # y is 0.5x z, and y here reads 50
    c = pd.DataFrame({"q": [10] * 10, "w": [30] * 10}, index=idx)      # shares nothing
    f, info = ai_tabs.link_scales({"A": a, "B": b, "C": c})
    assert f["A"] == 1 and abs(f["B"] - 0.4) < 1e-9 and "C" not in f and info["B"][0] == "y"


def test_search_trends_request_count():
    from trydecoding import search_trends
    assert [search_trends.n_requests(n) for n in (3, 5, 6, 8, 9, 14, 49)] == [1, 1, 2, 2, 3, 4, 16]
