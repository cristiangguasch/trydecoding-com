"""Why an answer doesn't name you, from the brands it names instead (config/not_mentioned.yaml). Free rules, no
model call: direct rival, default choice, another kind of database, non-database tools only, or no brand at all;
plus whether the prompt has commercial or informational intent.

Brands come from the answer text and DataForSEO's brand entities, matched to brands.yaml names
(extract.find_mentions), so Profound's "Amazon Web Services" and DataForSEO's "AWS" count the same.
"""
from __future__ import annotations

import re

import pandas as pd
import yaml

from . import config, extract

FILE = config.ROOT / "config" / "not_mentioned.yaml"
_cache: dict = {}


def load() -> dict:
    m = FILE.stat().st_mtime if FILE.exists() else 0
    if _cache.get("mtime") != m:
        _cache.update(mtime=m, cfg=(yaml.safe_load(FILE.read_text()) if FILE.exists() else {}) or {})
    return _cache["cfg"]


def labels() -> dict[str, str]:
    return {r["id"]: r["label"] for r in load().get("reasons", [])}


def info() -> pd.DataFrame:
    return pd.DataFrame([{k: r.get(k, "") for k in ("id", "label", "meaning", "todo")}
                         for r in load().get("reasons", [])])


def intent(prompt: str) -> str:
    t = f" {(prompt or '').lower()} "
    words = load().get("commercial_words") or []
    rx = re.compile("|".join(re.escape(w) if w.startswith(" ") or w.endswith(" ") else
                             r"(?<![a-z])" + re.escape(w) + r"(?![a-z])" for w in words))
    return "commercial" if words and rx.search(t) else "informational"


def reason(brands: list[str]) -> str:
    """First reason whose brand list overlaps the brands named; 'tools_only' takes any other brand."""
    own = config.load().own_brand
    b = {x for x in brands if x and x != own}
    for r in load().get("reasons", []):
        if r["id"] == "no_brand":
            if not b:
                return "no_brand"
            continue
        if r["id"] == "tools_only":
            if b:
                return "tools_only"
            continue
        if b & set(r.get("brands") or []):
            return r["id"]
    return "no_brand" if not b else "tools_only"


def named_brands(response: str, mentions) -> list[str]:
    return extract.find_mentions(response or "", [m for m in (list(mentions) if mentions is not None else []) if m])


def add(df: pd.DataFrame, judged: pd.DataFrame | None = None) -> pd.DataFrame:
    """Adds `why` (reason id, None when you're named), `why_label`, `why_brands` (the brands behind the reason) and
    `intent` to a frame with prompt, mentioned, response and mentions columns.

    With `judged` (trydecoding.why_label.latest: judge labels by run_id), labelled answers take the judge's reason, intent
    and recommended brands, plus `fits_you`, `evidence` and `note`; `why_source` says judge or rules."""
    df = df.copy()
    cfg = {r["id"]: set(r.get("brands") or []) for r in load().get("reasons", [])}
    own = config.load().own_brand
    whys, wb = [], []
    for named, resp, ments in zip(df["mentioned"], df["response"], df["mentions"]):
        if bool(named):
            whys.append(None)
            wb.append([])
            continue
        b = [x for x in named_brands(resp, ments) if x != own]
        w = reason(b)
        whys.append(w)
        wb.append([x for x in b if x in cfg.get(w, set())] if cfg.get(w) else b)
    df["why"], df["why_brands"] = whys, wb
    df["intent"] = df["prompt"].map(intent)
    df["why_source"] = [None if w is None else "rules" for w in whys]
    df["fits_you"], df["evidence"], df["note"] = None, "", ""
    if judged is not None and not judged.empty and "run_id" in df.columns:
        lab = judged.set_index("run_id")
        hit = df["run_id"].isin(lab.index) & df["why"].notna()
        if hit.any():
            ids = df.loc[hit, "run_id"]
            df.loc[hit, "why"] = ids.map(lab["reason"]).values
            df.loc[hit, "intent"] = ids.map(lab["intent"]).fillna(df.loc[hit, "intent"]).values
            df.loc[hit, "why_brands"] = pd.Series([list(x) if x is not None else [] for x in ids.map(lab["recommended"])],
                                                  index=df.index[hit])
            df.loc[hit, "fits_you"] = ids.map(lab["fits_you"]).values
            df.loc[hit, "evidence"] = ids.map(lab["evidence"]).fillna("").values
            df.loc[hit, "note"] = ids.map(lab["note"]).fillna("").values
            df.loc[hit, "why_source"] = "judge"
    df["why_label"] = df["why"].map(labels())
    return df
