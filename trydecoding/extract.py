"""Deterministic extraction: brand mentions and position, and citation classification."""
from __future__ import annotations

import re
from functools import lru_cache
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from . import config


@lru_cache(maxsize=1)
def _alias_pattern() -> tuple[re.Pattern, dict[str, str]]:
    """One regex over every alias, longest first, so 'Ahrefs Brand Radar' is Ahrefs (not a
    separate 'Brand Radar') and 'Profound AI' wins over 'Profound'. Case-sensitive (brands are proper nouns, and
    Profound or Conductor are also common words), except your own names, which match in any case unless
    `case_sensitive: true`. Use _owner_of() to map a match to its brand."""
    owner, own = {}, set()
    for b in config.load().brands:
        for a in b.aliases:
            owner.setdefault(a, b.name)
            if b.own:
                own.add(a)
    alts = sorted(owner, key=len, reverse=True)
    rx = re.compile(r"(?<![\w.-])(?:" + "|".join(f"(?i:{re.escape(a)})" if a in own else re.escape(a) for a in alts)
                    + r")(?![\w-])")
    for a in own:
        owner.setdefault(a.lower(), owner[a])
    return rx, owner


def _owner_of(owner: dict[str, str], match: str) -> str:
    return owner.get(match) or owner[match.lower()]


# URLs and domain paths ("https://…", "github.com/acme/decoding") are blanked before matching names, so a
# link is not counted as naming a brand. Same-length blanks keep the positions of everything else.
_URL_RX = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")


def _no_urls(text: str) -> str:
    return _URL_RX.sub(lambda m: " " * len(m.group(0)), text)


@lru_cache(maxsize=1)
def _own_pattern() -> tuple[re.Pattern | None, dict[str, str]]:
    """Your aliases -> name group (e.g. Decoding, Decoding Cloud), longest first,
    so 'Decoding Cloud' counts as Decoding Cloud only."""
    group, exact = {}, False
    for b in config.load().brands:
        if b.own:
            exact = exact or b.case_sensitive
            for g, names in (b.groups or {b.name: b.aliases}).items():
                for a in names:
                    group.setdefault(a, g)
    if not group:
        return None, {}
    alts = sorted(group, key=len, reverse=True)
    if exact:  # `case_sensitive: true` in brands.yaml: your names are common words ("Decoding" vs "decoding")
        return re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(a) for a in alts) + r")(?![\w-])"), group
    group |= {a.lower(): g for a, g in list(group.items()) if a.lower() not in group}  # any case
    return re.compile(r"(?<![\w.-])(?:" + "|".join(re.escape(a) for a in alts) + r")(?![\w-])", re.I), group


def own_names(text: str) -> list[str]:
    """Which of your name groups an answer uses, in order of first appearance."""
    rx, group = _own_pattern()
    if not rx or not text:
        return []
    return list(dict.fromkeys(group.get(m.group(0)) or group[m.group(0).lower()] for m in rx.finditer(_no_urls(text))))


# Words that only describe a kind of product. A DataForSEO "brand entity" made only of these (e.g. "AI visibility
# tool", "Generative engine optimization platform", "SEO software") is a category, not a brand, and is not counted.
GENERIC_WORDS = set("""
a an and the for by of with on in as to via
sql nosql newsql rdbms dbms oltp olap htap acid
database databases db dbaas relational transactional analytical document documents key value key-value wide column
wide-column graph vector time series time-series columnar row object search cache caching in-memory memory embedded
multi-model model multi-region region regions global globally distributed decentralized scalable horizontally
horizontal vertical elastic resilient high availability highly available fault tolerant fault-tolerant consistent
strongly strong eventual
managed fully serverless cloud cloud-native native hybrid on-premises on-prem self-hosted hosted hosting open source
open-source free commercial enterprise proprietary modern next-generation legacy traditional new
platform platforms service services solution solutions system systems engine engines storage store stores data
warehouse warehouses lake lakehouse mart backend back-end server servers cluster clusters infrastructure stack tool
tools framework library layer api interface instance instances provider providers vendor vendors offering product
products software technology application applications app apps
change capture cdc migration replication streaming stream event events message messaging queue queues pipeline
pipelines integration etl elt analytics monitoring observability management backup recovery security
postgresql postgres postgresql-compatible postgres-compatible mysql mysql-compatible sqlite sqlite-compatible
compatible wire-compatible wire protocol ai ai-native edge mobile web real-time realtime low-latency latency
visibility geo aeo llm llms seo optimization optimisation tracking tracker trackers generative engine engines answer
answers brand brands mention mentions citation citations share voice rank ranking rankings marketing content agency
agencies keyword keywords insights intelligence prompt prompts audit audits suite toolkit reporting dashboard
""".split())


def is_generic_label(name: str) -> bool:
    """True for category labels such as "AI visibility tool" or "SEO software" (no brand name in them)."""
    toks = [t for t in re.split(r"[\s/(),.&+]+", (name or "").lower()) if t]
    if len(toks) == 1 and toks[0] in ("sqlite", "mysql", "postgresql", "postgres"):  # a product on its own
        return False
    return bool(toks) and all(t in GENERIC_WORDS for t in toks)


def canonical_entity(ent: str) -> str | None:
    """A DataForSEO brand entity -> brands.yaml brand name, its own name, or None if it is only a category label.

    "Peec" -> "Peec AI" (an alias); "AI visibility tool" -> None; "Ahrefs Brand Radar AI" -> "Ahrefs"
    (a tracked brand's name inside a product name); "Google Search Ads" -> itself (untracked brand).
    """
    ent = (ent or "").strip()
    if not ent:
        return None
    known_lower = {a.lower(): b.name for b in config.load().brands for a in b.aliases + [b.name]}
    if ent.lower() in known_lower:
        return known_lower[ent.lower()]
    if is_generic_label(ent):
        return None
    rx, owner = _alias_pattern()
    m = rx.search(ent)
    return _owner_of(owner, m.group(0)) if m else ent


def find_mentions(text: str, extra_entities: list[str] | None = None) -> list[str]:
    """Brands named in `text`, ordered by first appearance (Profound-style).

    `extra_entities` are brand names DataForSEO detected (brand_entities). Category labels ("AI visibility
    tool") are dropped, product names are credited to their tracked brand, and other brands not in brands.yaml
    are added under their own name, so share of voice counts every brand, as Profound does.
    """
    text = text or ""
    first: dict[str, int] = {}
    rx, owner = _alias_pattern()
    for m in rx.finditer(_no_urls(text)):  # leftmost-longest, non-overlapping; links don't count
        first.setdefault(_owner_of(owner, m.group(0)), m.start())
    for ent in extra_entities or []:
        ent = (ent or "").strip()
        canon = canonical_entity(ent)
        if canon is None or canon in first:  # a category label, or a brand already found in the text
            continue
        idx = text.find(ent)
        first[canon] = idx if idx >= 0 else len(text) + len(first)
    return [n for n, _ in sorted(first.items(), key=lambda kv: kv[1])]


def own_position(mentions: list[str]) -> int | None:
    own = config.load().own_brand
    return mentions.index(own) + 1 if own in mentions else None


# ---------- citations ----------

_REVIEW = ("g2.com", "gartner.com", "trustradius.com", "capterra.com", "peerspot.com", "softwareadvice.com",
           "getapp.com", "forrester.com", "dbdb.io", "db-engines.com", "stackshare.io")
_VIDEO = ("youtube.com", "youtu.be", "vimeo.com")
_COMMUNITY = ("reddit.com", "stackoverflow.com", "stackexchange.com", "news.ycombinator.com", "dev.to",
              "medium.com", "hashnode.", "quora.com", "dzone.com", "substack.com", "linkedin.com", "github.com")
_NEWS = ("techcrunch.com", "theregister.com", "infoworld.com", "zdnet.com", "venturebeat.com", "forbes.com",
         "thenewstack.io", "siliconangle.com", "businesswire.com", "prnewswire.com", "techtarget.com", "itpro.com",
         "techradar.com", "infoq.com", "wsj.com", "reuters.com", "wired.com", "bloomberg.com", "cnbc.com",
         "theverge.com", "arstechnica.com", "computerworld.com", "cio.com", "networkworld.com", "itprotoday.com",
         "geekwire.com", "fastcompany.com", "nytimes.com")
# Encyclopedias, papers and standards bodies: neutral reference material, not vendor content.
_REFERENCE = ("wikipedia.org", "wikimedia.org", "arxiv.org", "acm.org", "ieee.org", "ncbi.nlm.nih.gov", "nature.com",
              "sciencedirect.com", "springer.com", "researchgate.net", "semanticscholar.org", "owasp.org",
              "pcisecuritystandards.org", "nist.gov", "iso.org", "rfc-editor.org", "ietf.org", "w3.org",
              "britannica.com")
_REFERENCE_TLD = (".gov", ".edu", ".ac.uk", ".europa.eu")
_LIST_RX = re.compile(r"(\bvs\b|-vs-|versus|alternative|comparison|compare|best-|/best|top-\d|top-|ranking|leading)", re.I)


def clean_url(url: str) -> str:
    """Drop tracking params such as ?utm_source=chatgpt.com."""
    try:
        p = urlsplit(url)
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
        return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment))
    except ValueError:
        return url


def domain_of(url: str) -> str:
    try:
        d = urlsplit(url).netloc.lower()
    except ValueError:
        return ""
    return d[4:] if d.startswith("www.") else d


@lru_cache(maxsize=1)
def _competitor_tokens() -> list[str]:
    toks = set()
    for b in config.load().brands:
        if b.competitor:
            for a in b.aliases:
                t = re.sub(r"[^a-z0-9]", "", a.lower())
                if len(t) >= 5:
                    toks.add(t)
    return sorted(toks)


@lru_cache(maxsize=1)
def _domain_rules() -> list[tuple[str, str, str, bool, bool]]:
    """(host, path_prefix, brand, own, competitor) from brands.yaml, most specific first."""
    rules = []
    for b in config.load().brands:
        doms = list(b.domains) + (config.load().own_domains if b.own else [])
        for entry in doms:
            host, _, path = entry.lower().strip().partition("/")
            host = host[4:] if host.startswith("www.") else host
            rules.append((host, "/" + path if path else "", b.name, b.own, b.competitor))
    # Longer path first, then longer host, so "ahrefs.com/brand-radar" beats "ahrefs.com".
    return sorted(set(rules), key=lambda r: (len(r[1]), len(r[0])), reverse=True)


def brand_for(url: str, domain: str | None = None) -> tuple[str, bool, bool] | None:
    """Which brand owns a cited URL: (brand, own, competitor), or None."""
    d = (domain or domain_of(url)).lower()
    d = d[4:] if d.startswith("www.") else d
    path = (urlsplit(url).path.lower() if url else "") or "/"
    for host, prefix, brand, own, comp in _domain_rules():
        if (d == host or d.endswith("." + host)) and (not prefix or path.startswith(prefix)):
            return brand, own, comp
    return None


_DOCS_HOSTS = ("docs", "doc", "documentation", "developer", "developers")
_DOCS_FULL_HOSTS = ("learn.microsoft.com",)  # elsewhere a "learn." host is usually training or courses, not docs
_DOCS_PATH_RX = re.compile(r"(^|/)(docs?|documentation|manual)(/|$)")


def is_docs_page(url: str, domain: str) -> bool:
    """A documentation page: a docs-style host (docs.semrush.com, learn.microsoft.com, developers.google.com) or a
    docs directory in the path (trydecoding.com/docs/, ahrefs.com/docs/, python.org/doc/)."""
    d = domain.lower()
    d = d[4:] if d.startswith("www.") else d
    if d.split(".")[0] in _DOCS_HOSTS or d in _DOCS_FULL_HOSTS:
        return True
    return bool(_DOCS_PATH_RX.search(urlsplit(url).path.lower())) if url else False


def classify(url: str, domain: str | None = None) -> tuple[bool, str, str | None]:
    """Returns (is_own, kind, brand). Brand domains (brands.yaml) win over URL-shape guesses, so
    docs.aws.amazon.com is a competitor page, not generic docs."""
    s = config.load()
    domain = domain or domain_of(url)
    d = domain.lower()
    own_kind = "own (docs)" if is_docs_page(url, d) else "own"
    if any(d == o or d.endswith("." + o) for o in s.own_domains):
        return True, own_kind, s.own_brand
    owner = brand_for(url, d)
    if owner and owner[1]:
        return True, own_kind, owner[0]
    if owner and owner[2]:
        return False, ("competitor (docs)" if is_docs_page(url, d) else "competitor"), owner[0]
    brand = owner[0] if owner else None
    path = urlsplit(url).path.lower() if url else ""
    if any(x in d for x in _VIDEO):
        return False, "video", brand
    if any(x in d for x in _REVIEW):
        return False, "review", brand
    if any(x in d for x in _COMMUNITY):
        return False, "community", brand
    if any(x in d for x in _NEWS):
        return False, "news", brand
    if any(d == x or d.endswith("." + x) for x in _REFERENCE) or d.endswith(_REFERENCE_TLD):
        return False, "reference/research", brand
    flat = re.sub(r"[^a-z0-9]", "", d)
    if not owner and any(t in flat for t in _competitor_tokens()):  # fallback for vendors without domains listed
        return False, ("competitor (docs)" if is_docs_page(url, d) else "competitor"), None
    if _LIST_RX.search(path):
        return False, "listicle/comparison", brand
    if is_docs_page(url, d) or "/documentation" in path:
        return False, "docs (other vendors)", brand
    if brand:  # a tracked non-competitor vendor (DataForSEO, Yoast...): its own marketing or blog pages
        return False, "other vendor", brand
    return False, "other", brand


def reclassify_all(con) -> dict:
    """Re-tag every stored citation (kind, is_own, brand) with the current brands.yaml. No API calls."""
    import pandas as pd
    urls = con.execute("SELECT DISTINCT url, domain FROM citations").fetchall()
    rows = []
    for url, dom in urls:
        is_own, kind, brand = classify(url or "", dom)
        rows.append((url, is_own, kind, brand))
    df = pd.DataFrame(rows, columns=["url", "is_own", "kind", "brand"])  # noqa: F841
    con.execute("CREATE OR REPLACE TEMP TABLE _cls AS SELECT * FROM df")
    before = dict(con.execute("SELECT kind, count(*) FROM citations GROUP BY 1").fetchall())
    con.execute("""UPDATE citations c SET is_own = x.is_own, kind = x.kind, brand = x.brand
                   FROM _cls x WHERE c.url = x.url""")
    after = dict(con.execute("SELECT kind, count(*) FROM citations GROUP BY 1").fetchall())
    return dict(urls=len(rows), before=before, after=after)


def tag_own_names(batch: int = 20000) -> dict:
    """Fill run_names for every stored answer: which of your name groups it uses, and which brands.yaml brands
    it names (for the same-list share of voice). Run after editing brands.yaml. Reads in batches with short
    read-only connections, then writes in one short step, so the dashboard and the judge are barely blocked."""
    import pandas as pd
    from . import db
    db.connect().close()  # creates the table / column if missing
    ids, names, brands, last = [], [], [], ""
    while True:
        con = db.connect(read_only=True)
        rows = con.execute("SELECT run_id, response FROM runs WHERE run_id > ? ORDER BY run_id LIMIT ?",
                           [last, batch]).fetchall()
        con.close()
        if not rows:
            break
        for rid, text in rows:
            ids.append(rid)
            names.append(own_names(text or ""))
            brands.append(find_mentions(text or "", []))
        last = rows[-1][0]
        print(f"  tagged {len(ids):,} answers", flush=True)
    tagged = pd.DataFrame({"run_id": ids, "own_names": names, "brands": brands})  # noqa: F841 (used in SQL)
    con = db.connect()
    con.execute("BEGIN")
    con.execute("DELETE FROM run_names")
    con.execute("INSERT INTO run_names (run_id, own_names, brands) SELECT run_id, own_names, brands FROM tagged")
    con.execute("COMMIT")
    out = dict(answers=len(ids), with_a_name=int(sum(1 for n in names if n)),
               flagged_without_a_name=con.execute("""SELECT count(*) FROM runs r LEFT JOIN run_names n USING (run_id)
                   WHERE r.mentioned AND len(coalesce(n.own_names, [])) = 0""").fetchone()[0],
               named_not_flagged=con.execute("""SELECT count(*) FROM runs r JOIN run_names n USING (run_id)
                   WHERE NOT r.mentioned AND len(n.own_names) > 0""").fetchone()[0])
    con.close()
    return out


_MD = re.compile(r"\*\*|__|`|^#+\s*|^\s*[-*]\s+|^\s*\d+\.\s+|\[([^\]]+)\]\([^)]+\)", re.M)


def _clean(s: str) -> str:
    s = _MD.sub(lambda m: m.group(1) or "", s)
    return re.sub(r"\s+", " ", s.replace("|", " ")).strip()


def said_snippet(text: str, mentions: list[str] | None, own: str | None = None, max_words: int = 30,
                 prompt: str = "") -> str:
    """What the answer says about its top pick: the first sentence naming the first brand other than yours
    (and other than brands the prompt itself names, e.g. "migrate from Sybase"), verbatim (markdown removed),
    cut to max_words. Falls back to the answer's first sentence."""
    if not text:
        return ""
    own = own or config.load().own_brand
    aliases = {b.name: b.aliases for b in config.load().brands}
    in_prompt = set(find_mentions(prompt or "", [])) | {m for m in (mentions or []) if m and m in (prompt or "")}
    order = list(dict.fromkeys(find_mentions(text, []) + list(mentions or [])))
    target = next((m for m in order if m != own and m not in in_prompt), None)
    names = aliases.get(target, [target]) if target else []
    lines = [ln for ln in text.splitlines() if "|" not in ln]  # skip markdown table rows
    parts = [p for p in re.split(r"(?<=[.!?])\s+|\n+", "\n".join(lines)) if p.strip()]
    pick = None
    if names:
        rx = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![\w-])")
        for p in parts:
            c = _clean(p)
            if rx.search(c) and len(c.split()) >= 4:  # skip bare headings like "1. Profound"
                pick = c
                break
        if pick is None:
            pick = next((_clean(p) for p in parts if rx.search(_clean(p))), None)
    if pick is None:
        pick = next((_clean(p) for p in parts if len(_clean(p).split()) >= 6), _clean(parts[0]) if parts else "")
    words = pick.split()
    return " ".join(words[:max_words]) + ("…" if len(words) > max_words else "")
