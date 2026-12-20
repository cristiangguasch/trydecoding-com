"""Loads the YAML/CSV config in config/. No secrets live here (see creds.py)."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
_LOCALE = re.compile(r"[a-z]{2}-[a-z]{2}")  # en-us, de-de: language segments in a docs path


def is_docs(domain: str) -> bool:
    """A documentation site rather than a product page: docs.*, learn.*, developer.* hosts or a /docs path."""
    host, _, path = domain.lower().partition("/")
    return host.startswith(("docs.", "learn.", "developer.", "developers.")) or path.startswith("docs")


@dataclass
class Brand:
    name: str
    aliases: list[str]
    own: bool = False
    competitor: bool = False
    domains: list[str] = field(default_factory=list)
    groups: dict[str, list[str]] = field(default_factory=dict)  # own brand: name group -> aliases
    case_sensitive: bool = False  # own brand only: match your names in their exact case (for common words)

    @property
    def page(self) -> tuple[str, bool] | None:
        """(where the brand lives, is it a docs site) for labels and favicons: its first `domains` entry that isn't a
        docs site, else its first entry. Keeps the path, so products on a shared host stay apart
        (bing.com/webmasters vs bing.com), and drops locale segments (en-us/)."""
        if not self.domains:
            return None
        pick = next((d for d in self.domains if not is_docs(d)), self.domains[0])
        parts = [x for x in pick.strip("/").split("/") if not _LOCALE.fullmatch(x.lower())]
        return "/".join(parts), is_docs(pick)

    @property
    def docs(self) -> list[str]:
        """Its documentation sites from `domains` (docs.*, learn.*, /docs), locale segments dropped, without repeats."""
        out = []
        for d in self.domains:
            if is_docs(d):
                clean = "/".join(x for x in d.strip("/").split("/") if not _LOCALE.fullmatch(x.lower()))
                if clean not in out:
                    out.append(clean)
        return out

    @property
    def page_host(self) -> str | None:
        """Host of `page`: the domain its favicon is saved under."""
        return self.page[0].split("/")[0].lower() if self.page else None


@dataclass
class Prompt:
    prompt_id: str
    topic: str
    tags: str
    regions: list[str]
    active: bool
    text: str


@dataclass
class Settings:
    raw: dict
    brands: list[Brand] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    def __getitem__(self, k):
        return self.raw[k]

    @property
    def own_brand(self) -> str:
        return self.raw["own_brand"]

    @property
    def own_domains(self) -> list[str]:
        return [d.lower() for d in self.raw["own_domains"]]

    @property
    def db_path(self) -> Path:
        return ROOT / self.raw["database"]

    @property
    def raw_dir(self) -> Path:
        return ROOT / self.raw["raw_dir"]

    @property
    def competitors(self) -> list[str]:
        return [b.name for b in self.brands if b.competitor]


@lru_cache(maxsize=1)
def load() -> Settings:
    raw = yaml.safe_load((CONFIG_DIR / "settings.yaml").read_text())
    braw = yaml.safe_load((CONFIG_DIR / "brands.yaml").read_text()) or {}
    brands = [
        Brand(name=k, own=bool(v.get("own")), competitor=bool(v.get("competitor")), domains=v.get("domains", []),
              groups=v.get("groups", {}), case_sensitive=bool(v.get("case_sensitive")),
              aliases=list(dict.fromkeys(v.get("aliases", [] if v.get("groups") else [k])
                                         + [a for g in v.get("groups", {}).values() for a in g])))
        for k, v in braw.items()
    ]
    facts = yaml.safe_load((CONFIG_DIR / "facts.yaml").read_text()) or {}
    return Settings(raw=raw, brands=brands, facts=facts)


def load_prompts(path: Path | None = None) -> list[Prompt]:
    path = path or CONFIG_DIR / "prompts.csv"
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            out.append(Prompt(
                prompt_id=r["prompt_id"], topic=r["topic"], tags=r["tags"],
                regions=[x for x in r["en_regions"].split("|") if x],
                active=r["active"].strip().lower() in ("true", "1", "yes"),
                text=r["text_en"].strip(),
            ))
    return out
