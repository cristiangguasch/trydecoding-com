"""Agent readiness: can AI crawlers and agents read your site, trust it and act on it? (free HTTP checks)

Layers (from the post): rendering without JavaScript, crawler access, llms.txt and Markdown files, schema,
MCP tools and API endpoints. `run()` saves data/agent_readiness/agent_<date>.json; the dashboard reads them.
"""
from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import yaml

from . import config

CFG = config.ROOT / "config" / "agent_readiness.yaml"
OUT = config.ROOT / "data" / "agent_readiness"
BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def _fetch(url: str, ua: str = BROWSER, accept: str | None = None, timeout: int = 25) -> dict:
    h = {"User-Agent": ua}
    if accept:
        h["Accept"] = accept
    req = urllib.request.Request(url, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(3_000_000)
            return dict(status=r.status, type=r.headers.get("Content-Type", ""), body=body.decode("utf-8", "replace"),
                        final=r.geturl())
    except urllib.error.HTTPError as e:
        return dict(status=e.code, type=e.headers.get("Content-Type", "") if e.headers else "", body="", final=url)
    except Exception as e:  # noqa: BLE001
        return dict(status=0, type="", body="", final=url, error=str(e)[:120])


def _text(html: str) -> str:
    h = re.sub(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", html)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return re.sub(r"\s+", " ", htmllib.unescape(h)).strip()


def _schema_types(html: str) -> list[str]:
    types = []
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            types.append("(invalid JSON-LD)")
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                t = x.get("@type")
                types += t if isinstance(t, list) else [t] if t else []
                stack += [v for v in x.values() if isinstance(v, (dict, list))]
            elif isinstance(x, list):
                stack += x
    return sorted(set(map(str, types)))


def _page(name: str, url: str) -> dict:
    r = _fetch(url)
    html = r["body"]
    text = _text(html)
    h1 = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", html)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    desc = re.search(r'(?is)<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)', html)
    canon = re.search(r'(?is)<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']*)', html)
    md_url = url.rstrip("/") + ".md"
    md = _fetch(md_url)
    md_ok = md["status"] == 200 and ("markdown" in md["type"] or md["body"].lstrip().startswith("#"))
    neg = _fetch(url, accept="text/markdown")
    return dict(page=name, url=url, status=r["status"], final_url=r["final"],
                text_chars=len(text), h1=_text(h1.group(1))[:120] if h1 else "",
                title=_text(title.group(1))[:140] if title else "", meta_description=bool(desc and desc.group(1).strip()),
                canonical=canon.group(1) if canon else "",
                schema=_schema_types(html), markdown_url=md_url if md_ok else "",
                markdown_negotiation="markdown" in neg.get("type", ""),
                rendered=r["status"] == 200 and len(text) >= 1500 and bool(h1))


def _bots(cfg: dict, pages: dict) -> tuple:
    """robots.txt rules per bot and page, and the HTTP status each bot's user-agent gets on the home page."""
    hosts = sorted({f"{urlparse(u).scheme}://{urlparse(u).netloc}" for u in pages.values()})
    parsers = {}
    for h in hosts:
        rp = RobotFileParser()
        r = _fetch(h + "/robots.txt")
        rp.parse(r["body"].splitlines() if r["status"] == 200 else [])
        parsers[h] = (rp, r["status"], r["body"])
    rules, status = [], []
    home = next(iter(pages.values()))
    for bot, b in cfg["bots"].items():
        for name, url in pages.items():
            p = urlparse(url)
            rp, code, _ = parsers[f"{p.scheme}://{p.netloc}"]
            rules.append(dict(bot=bot, owner=b["owner"], role=b["role"], page=name,
                              allowed=True if code != 200 else rp.can_fetch(bot, url)))
        if b.get("ua"):
            r = _fetch(home, ua=b["ua"])
            status.append(dict(bot=bot, owner=b["owner"], role=b["role"], status=r["status"],
                               text_chars=len(_text(r["body"]))))
    named = {h: sorted(set(re.findall(r"(?im)^\s*user-agent:\s*(\S+)", body))) for h, (_, _, body) in parsers.items()}
    sitemaps = {h: re.findall(r"(?im)^\s*sitemap:\s*(\S+)", body) for h, (_, _, body) in parsers.items()}
    return rules, status, named, sitemaps


def _check(name: str, url: str) -> dict:
    r = _fetch(url)
    exists = r["status"] in (200, 401, 403, 405, 406)
    return dict(name=name, url=url, status=r["status"], type=r["type"].split(";")[0],
                bytes=len(r["body"]), exists=exists, needs_sign_in=r["status"] in (401, 403))


def run() -> dict:
    cfg = yaml.safe_load(CFG.read_text())
    pages = cfg["pages"]
    with ThreadPoolExecutor(8) as ex:
        page_rows = list(ex.map(lambda kv: _page(*kv), pages.items()))
        file_rows = list(ex.map(lambda kv: _check(*kv), cfg.get("files", {}).items()))
        action_rows = list(ex.map(lambda kv: _check(*kv), cfg.get("actions", {}).items()))
    rules, bot_status, named, sitemaps = _bots(cfg, pages)
    sm_rows = [dict(host=h, sitemap=u, status=_fetch(u)["status"]) for h, us in sitemaps.items() for u in us]
    out = dict(checked=dt.datetime.now().isoformat(timespec="seconds"), pages=page_rows, files=file_rows,
               actions=action_rows, robots=rules, bot_status=bot_status, robots_named=named, sitemaps=sm_rows)
    out["layers"] = layers(out)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"agent_{out['checked'][:10]}.json"
    path.write_text(json.dumps(out, indent=1))
    return dict(saved=str(path), **{l["layer"]: l["status"] for l in out["layers"]})


def layers(r: dict) -> list[dict]:
    """One status per layer: pass / partial / fail, with the reason."""
    pages, files, acts = r["pages"], {f["name"]: f for f in r["files"]}, r["actions"]
    def st(ok, n):  # noqa: E306
        return "pass" if ok == n else ("partial" if ok else "fail")
    ren = sum(p["rendered"] for p in pages)
    blocked = [x for x in r["robots"] if not x["allowed"]]
    bad_status = [b for b in r["bot_status"] if b["status"] != 200]
    sch = sum(bool(p["schema"]) for p in pages)
    md = sum(bool(p["markdown_url"]) for p in pages)
    llms = [f for n, f in files.items() if "llms" in n.lower()]
    mcp = [a for a in acts if "mcp" in a["name"].lower()]
    api = [a for a in acts if "mcp" not in a["name"].lower()]
    bad_sm = [s for s in r["sitemaps"] if s["status"] != 200]
    return [
        dict(layer="Rendering", why="Readable without running JavaScript", status=st(ren, len(pages)),
             detail=f"{ren}/{len(pages)} key pages serve their text and an H1 in the raw HTML"),
        dict(layer="Crawler access", why="AI crawlers and agents allowed in robots.txt and not blocked",
             status="pass" if not (blocked or bad_status or bad_sm) else ("partial" if len(blocked) < len(r["robots"]) else "fail"),
             detail=(f"{len(blocked)} bot × page rules disallow; " if blocked else "No AI bot disallowed on key pages; ")
                    + (", ".join(f"{b['bot']} gets {b['status']}" for b in bad_status) or "every bot user-agent gets 200")
                    + ("" if not bad_sm else f"; sitemap listed in robots.txt returns {bad_sm[0]['status']}: {bad_sm[0]['sitemap']}")),
        dict(layer="llms.txt", why="Not for discovery; possibly useful for agent actions",
             status=st(sum(f["status"] == 200 for f in llms), len(llms)),
             detail=", ".join(f"{f['name']}: {f['status']}" for f in llms)),
        dict(layer="Schema", why="Structured facts machines can trust", status=st(sch, len(pages)),
             detail=f"{sch}/{len(pages)} key pages have JSON-LD"),
        dict(layer="MCP tools", why="Let agents act on your product directly",
             status=st(sum(a["exists"] for a in mcp), len(mcp)) if mcp else "fail",
             detail=", ".join(f"{a['name']}: {a['status']}" + (" (sign-in)" if a["needs_sign_in"] else "") for a in mcp)),
        dict(layer="API endpoints", why="How an agent creates the cluster or pays",
             status=st(sum(a["exists"] for a in api), len(api)) if api else "fail",
             detail=", ".join(f"{a['name']}: {a['status']}" for a in api)),
        dict(layer="Markdown files", why="Clean, parseable versions of key content",
             status=st(md + sum(f["status"] == 200 for n, f in files.items() if "llms" not in n.lower()),
                       len(pages) + sum(1 for n in files if "llms" not in n.lower())),
             detail=f"{md}/{len(pages)} key pages have a .md version; "
                    + ", ".join(f"{n}: {f['status']}" for n, f in files.items() if "llms" not in n.lower())),
    ]


def saved() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(OUT.glob("agent_*.json"))] if OUT.exists() else []
