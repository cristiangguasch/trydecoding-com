"""Business goal and persona for every prompt, and whether an answer gives the buyer the path to the goal.

Rules live in config/goals.yaml (words checked in order, first match wins). No paid calls.
"""
from __future__ import annotations

import re
from functools import lru_cache

import yaml

from . import config

FILE = config.ROOT / "config" / "goals.yaml"


@lru_cache(maxsize=1)
def _load(mtime: float) -> dict:
    return yaml.safe_load(FILE.read_text()) if FILE.exists() else {}


def load() -> dict:
    return _load(FILE.stat().st_mtime if FILE.exists() else 0.0)


def _rx(words: list[str]) -> re.Pattern | None:
    words = [w for w in words or [] if w]
    if not words:
        return None
    # word start only, so "rag" doesn't match "storage" but "consolidat" still matches "consolidation"
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(w.lower()) for w in words) + ")", re.I)


def goal_labels() -> dict[str, str]:
    return {g["id"]: g["label"] for g in load().get("goals", [])}


def persona_labels() -> dict[str, str]:
    return {p["id"]: p["label"] for p in load().get("personas", [])}


def goal_of(prompt: str, category: str | None = None) -> str:
    cfg = load()
    text = (prompt or "").lower()
    for g in cfg.get("goals", []):
        rx = _rx(g.get("words"))
        if (rx and rx.search(text)) or (category and category in (g.get("categories") or [])):
            return g["id"]
    return cfg.get("default_goal", "hand_raise")


def persona_of(prompt: str) -> str:
    cfg = load()
    text = (prompt or "").lower()
    for p in cfg.get("personas", []):
        rx = _rx(p.get("words"))
        if rx and rx.search(text):
            return p["id"]
    return cfg.get("default_persona", "builder")


def path_patterns() -> dict[str, str]:
    """goal id -> a regex (DuckDB-compatible) that finds the goal's next step in an answer."""
    out = {}
    for g in load().get("goals", []):
        words = [w.lower() for w in g.get("path") or [] if w]
        if words:  # RE2 (DuckDB): escape metacharacters only, word boundaries on both sides
            esc = lambda w: re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", w)  # noqa: E731
            out[g["id"]] = r"(?i)\b(" + "|".join(esc(w) for w in words) + r")\b"
    return out
