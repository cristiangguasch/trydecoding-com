"""Competitor judging, recommendation share coverage and the docs breakdown, on a small made-up database."""
import copy
import datetime as dt

import pytest

from trydecoding import analyze, config, db, judge, metrics

TODAY = dt.date.today()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """The example config with its database in a temp folder and a fake judge that shortlists every brand."""
    real = config.load()
    s = copy.copy(real)
    s.raw = copy.deepcopy(real.raw)
    s.raw["database"] = str(tmp_path / "t.duckdb")
    monkeypatch.setattr(config, "load", lambda: s)
    monkeypatch.setattr(judge, "available", lambda: True)
    calls = []

    def fake(prompt, response, own, competitors):
        calls.append((response, list(competitors)))
        return dict(own=dict(tier="championed", quote="", reason=""), claims=[dict(claim="x", verdict="correct")],
                    competitors=[dict(brand=c, tier="shortlisted", quote="") for c in competitors], other_brands=[],
                    _cost=0.0)

    monkeypatch.setattr(judge, "judge", fake)
    s.calls = calls
    return s


def _run(i, text, mentioned, mentions):
    return dict(run_id=f"r{i}", source="dataforseo", platform="ChatGPT", run_date=TODAY, prompt_id=f"p{i}", prompt="q",
                topic="T", tags="", region="United States", response=text, mentioned=mentioned,
                position=1 if mentioned else None, mentions=mentions, fanout=[])


def _seed():
    con = db.connect()
    db.append(con, "runs", [_run(1, "Decoding or Semrush.", True, ["Decoding", "Semrush"]),
                            _run(2, "Try Ahrefs.", False, []),  # only the text match finds Ahrefs
                            _run(3, "Use a spreadsheet.", False, [])])
    con.close()


def test_competitors_everywhere_judges_answers_without_you(settings):
    settings["judge"]["competitors_everywhere"] = True
    _seed()
    assert analyze.analyze()["judged"] == 2
    assert dict(settings.calls)["Try Ahrefs."] == ["Ahrefs"]
    con = db.connect()
    tiers = {(r, b): t for r, b, t in con.execute("SELECT run_id, brand, tier FROM judgments").fetchall()}
    assert tiers[("r2", "Decoding")] == "not_mentioned" and tiers[("r2", "Ahrefs")] == "shortlisted"
    assert con.execute("SELECT DISTINCT run_id FROM claims").fetchall() == [("r1",)]  # none kept where you're absent
    con.close()
    assert analyze.analyze()["judged"] == 0  # already judged: not paid for twice


def test_competitors_everywhere_off_leaves_those_answers_alone(settings):
    settings["judge"]["competitors_everywhere"] = False
    _seed()
    assert analyze.analyze()["judged"] == 1
    # Turning it on later picks up the skipped answer.
    settings["judge"]["competitors_everywhere"] = True
    assert analyze.analyze()["judged"] == 1


def test_docs_site_and_split(settings):
    _seed()
    analyze.analyze()
    con = db.connect()
    db.append(con, "citations", [dict(run_id="r1", rank=i, url=u, domain=d, title="", is_own=False, brand="Semrush", kind="")
                                 for i, (u, d) in enumerate([("https://www.semrush.com/en-us/docs/a", "www.semrush.com"),
                                                             ("https://docs.semrush.com/b", "docs.semrush.com"),
                                                             ("https://semrush.com/pricing", "semrush.com")])])
    f = dict(start=TODAY, end=TODAY)
    sites = metrics.docs_sites(con, f, min_n=1)
    assert set(sites["site"]) == {"semrush.com/docs", "docs.semrush.com"}
    tiers, cites = metrics.docs_split(con, f)
    assert tiers.query("brand == 'Semrush'")["docs"].tolist() == [True]
    assert cites.iloc[0][["docs", "other"]].tolist() == [2, 1]
    con.close()


def test_brand_page_prefers_the_product_page():
    b = config.Brand("X", [], domains=["docs.example.com/en-us/x", "example.com/x"])
    assert b.page == ("example.com/x", False) and b.docs == ["docs.example.com/x"] and b.page_host == "example.com"
    assert config.Brand("Y", [], domains=["learn.example.com"]).page == ("learn.example.com", True)
