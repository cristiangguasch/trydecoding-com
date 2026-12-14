"""Your own pages, so each action names a real URL ("refresh /docs/stable/…", "create a page for …").

`trydecoding site-index` builds data/site/urls.csv (free): the sitemaps listed in robots.txt, the links in llms.txt and
every page of yours ChatGPT has cited (with its title). `match()` ranks those pages for a prompt by word overlap.
"""
from __future__ import annotations

import math
import re
import urllib.request
from collections import Counter
from functools import lru_cache
from urllib.parse import urlparse

import pandas as pd

from . import config

OUT = config.ROOT / "data" / "site" / "urls.csv"
UA = "Mozilla/5.0 (compatible; trydecoding-site-index/1.0)"
STOP = set("""a an and are as at be best by can do does for from how i in is it its my of on or our should the to
what when where which who why with you your vs versus top good use using www com docs stable blog html v26 v25 v24 page much many need help make get like most more than
have has there their them into about over under also just only very really any some""".split())


SYN = {"cost": "pricing", "costs": "pricing", "price": "pricing", "prices": "pricing", "expensive": "pricing",
       "cheap": "pricing", "cheapest": "pricing", "postgresql": "postgres", "pg": "postgres", "k8s": "kubernetes",
       "regions": "region", "regional": "region", "georeplication": "region", "agents": "agent", "agentic": "agent",
       "migrate": "migration", "migrating": "migration", "tenant": "tenancy", "tenants": "tenancy",
       "multitenant": "tenancy", "multitenancy": "tenancy"}


def _get(url: str, timeout: int = 30) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:  # noqa: BLE001 - network errors: report as status 0
        return 0, ""


def _sitemap_urls(url: str, depth: int = 0) -> list[str]:
    code, body = _get(url)
    if code != 200 or depth > 2:
        return []
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)
    if "<sitemapindex" in body:
        return [u for loc in locs for u in _sitemap_urls(loc, depth + 1)]
    return locs


def build(con=None) -> dict:
    s = config.load()
    own = next(b for b in s.brands if b.own)
    site = "https://" + next(d for d in own.domains if "/" not in d).removeprefix("www.")
    home = site.replace("https://", "https://www.")
    code, robots = _get(home + "/robots.txt")
    maps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots) or [home + "/sitemap.xml"]
    rows, report = [], {}
    for m in maps:
        u = _sitemap_urls(m)
        report[m] = len(u)
        rows += [dict(url=x, title="", source="sitemap") for x in u]
    docs = "https://docs." + site.removeprefix("https://")
    for llms_url in (home + "/llms.txt", docs + "/llms.txt"):  # agent instructions and the docs index
        code, llms = _get(llms_url)
        lk = re.findall(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", llms) if code == 200 else []
        bare = set(re.findall(r"https?://[^\s)>\"'`]+", llms)) - {u for _, u in lk} if code == 200 else set()
        report[llms_url] = len(lk) + len(bare)
        rows += [dict(url=u, title=t, source="llms.txt") for t, u in lk]
        rows += [dict(url=u.rstrip(".,:;"), title="", source="llms.txt") for u in bare]
    for m in (docs + "/sitemap.xml",):
        u = _sitemap_urls(m)
        report[m] = len(u)
        rows += [dict(url=x, title="", source="sitemap") for x in u]
    if con is not None:  # every own page ChatGPT cited, with the title it showed
        c = con.execute("""SELECT url, mode(title) AS title FROM citations WHERE is_own AND url IS NOT NULL
                           GROUP BY 1""").fetchdf()
        report["cited"] = len(c)
        rows += [dict(url=u, title=t or "", source="cited") for u, t in c.itertuples(index=False)]
    d = pd.DataFrame(rows)
    d["url"] = (d["url"].str.split("#").str[0].str.split("?").str[0]
                .str.replace(r"(\.html|\.md|/)$", "", regex=True))
    hosts = [x.split("/")[0].removeprefix("www.") for x in own.domains]
    d = d[d["url"].map(lambda u: any(h == x or h.endswith("." + x)
                                     for h in [u.split("://")[-1].split("/")[0].removeprefix("www.")] for x in hosts))]
    d = (d.sort_values("title", key=lambda x: x.fillna("").str.len(), ascending=False)
          .groupby("url", as_index=False).agg(title=("title", "first"), source=("source", lambda x: ",".join(sorted(set(x))))))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT, index=False)
    _index.cache_clear()
    return dict(pages=len(d), **report)


def _words(text: str) -> list[str]:
    w = re.findall(r"[a-z0-9]+", (text or "").lower())
    w = [SYN.get(x, x) for x in w]
    return [x[:-1] if len(x) > 4 and x.endswith("s") else x for x in w if x not in STOP and len(x) > 1]


@lru_cache(maxsize=1)
def _index(mtime: float = 0.0):
    if not OUT.exists():
        return None
    d = pd.read_csv(OUT, dtype=str).fillna("")
    d["path"] = d["url"].map(lambda u: urlparse(u).path)
    # Skip pages no action should point at.
    d = d[~d["path"].str.contains(r"/(?:careers|press|events?|webinars|tags|page|author|thank-you|cluster/|clusters|v\d+\.\d+/)",
                                 regex=True)]
    d["cited"] = d["source"].str.contains("cited")
    d["words"] = [set(_words(p.replace("-", " ").replace("/", " ") + " " + t)) for p, t in zip(d["path"], d["title"])]
    df = Counter(w for ws in d["words"] for w in ws)
    n = len(d)
    idf = {w: math.log((n + 1) / (c + 0.5)) for w, c in df.items()}
    return d.reset_index(drop=True), idf


def index():
    return _index(OUT.stat().st_mtime if OUT.exists() else 0.0)


def match(text: str, k: int = 3, min_score: float = 3.5) -> list[dict]:
    """Your best-matching pages for a prompt (plus its fan-out queries): [{url, title, score}], best first."""
    ix = index()
    if ix is None:
        return []
    d, idf = ix
    q = set(_words(text))
    if not q:
        return []
    # idf overlap, a little shorter-page normalisation, and a nudge for pages ChatGPT already cites
    scores = [sum(idf.get(w, 0) for w in q & ws) * (1.15 if c else 1.0) / max(len(ws), 1) ** 0.15
              for ws, c in zip(d["words"], d["cited"])]
    top = sorted(range(len(scores)), key=lambda i: -scores[i])[:k]
    import statistics
    mid = statistics.median(idf.values()) if idf else 1.0
    mass = sum(idf.get(w, mid) for w in q) or 1.0  # words no page uses (e.g. a rival's name) still count
    # coverage: how much of the question's (idf-weighted) meaning the page's URL and title cover
    return [dict(url=d.at[i, "url"], title=d.at[i, "title"], score=round(scores[i], 1),
                 coverage=round(sum(idf.get(w, 0) for w in q & d.at[i, "words"]) / mass, 2))
            for i in top if scores[i] >= min_score]


def slug(text: str) -> str:
    return "-".join(_words(text)[:7])


ON_PAGE = {"Fix accuracy", "Fix framing", "Refresh", "Give a reason", "Protect", "Compete", "Create video"}
THIRD_KINDS = ("listicle/comparison", "review", "community", "news", "video")


def targets(con, df: pd.DataFrame) -> pd.DataFrame:
    """Adds the real URL each action points at: `target_url`, `target_how` and `outreach` (third-party pages).

    Pages ChatGPT cited in that answer come first (that's the page it read); otherwise your closest page from the
    site index; "Create" with no close page suggests a new URL. Outreach lists the third-party lists and reviews the
    answer leaned on."""
    if df.empty:
        return df.assign(target_url=[], target_how=[], outreach=[])
    ids = df["run_id"].tolist()
    c = con.execute(f"""
        SELECT run_id,
               arg_min(url, rank) FILTER (is_own) AS own_url,
               list(url ORDER BY rank) FILTER (NOT is_own AND kind IN {THIRD_KINDS}) AS third
        FROM citations WHERE run_id IN (SELECT unnest(?)) GROUP BY 1""", [ids]).fetchdf().set_index("run_id")
    s = config.load()
    home = "https://www." + next(d for d in next(b for b in s.brands if b.own).domains
                                 if "/" not in d).removeprefix("www.")
    urls, hows, outs = [], [], []
    for run_id, action, prompt, fanout in df[["run_id", "action", "prompt", "fanout"]].itertuples(index=False):
        own = c["own_url"].get(run_id) if run_id in c.index else None
        third = c["third"].get(run_id) if run_id in c.index else None
        third = list(dict.fromkeys(third))[:3] if hasattr(third, "__len__") and not isinstance(third, str) else []
        best = [m for m in match(prompt, k=1) if m["coverage"] >= 0.3]
        url = how = None
        if action in ON_PAGE:
            if isinstance(own, str):
                url, how = own, "Your page ChatGPT cited"
            elif best:
                url, how = best[0]["url"], "Your closest page"
            else:
                how = "No close page of yours: create one"
        elif action == "Create":
            if best and best[0]["score"] >= 10:
                url, how = best[0]["url"], "Closest page: extend it, or create a new one"
            else:
                url, how = f"{home}/blog/{slug(prompt)}", "New page (suggested URL)"
        elif action == "Outreach":
            url, how = (third[0], "Third-party page to get into") if third else (None, None)
        urls.append(url); hows.append(how); outs.append(third)
    return df.assign(target_url=urls, target_how=hows, outreach=outs)
