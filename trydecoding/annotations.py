"""Manual annotations (page launches, refreshes, campaigns) shown on the trend charts.

Kept in config/annotations.csv, not the database, so the dashboard can save them while a run holds the
database's write lock, and so they travel with the code.
"""
from __future__ import annotations

import pandas as pd

from . import config

FILE = config.ROOT / "config" / "annotations.csv"
COLS = ["date", "label", "kind", "note", "url"]
KINDS = ["New page", "Page refresh", "Campaign", "Outreach", "Product launch", "Technical fix", "Other"]


def load() -> pd.DataFrame:
    if not FILE.exists():
        return pd.DataFrame({c: pd.Series(dtype="object") for c in COLS}).assign(date=pd.Series(dtype="datetime64[ns]"))
    d = pd.read_csv(FILE, dtype=str).reindex(columns=COLS)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    return d.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)


def save(d: pd.DataFrame) -> int:
    d = d.reindex(columns=COLS).copy()
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date"])
    d = d[d["label"].fillna("").str.strip() != ""]
    d["date"] = d["date"].dt.strftime("%Y-%m-%d")
    d.sort_values("date").to_csv(FILE, index=False)
    return len(d)
