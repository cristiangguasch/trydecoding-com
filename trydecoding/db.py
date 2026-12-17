"""DuckDB schema and helpers."""
from __future__ import annotations

import duckdb
import pandas as pd

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id      VARCHAR PRIMARY KEY,
    source      VARCHAR,          -- 'profound' | 'dataforseo'
    platform    VARCHAR,          -- 'ChatGPT'
    run_date    DATE,
    prompt_id   VARCHAR,
    prompt      VARCHAR,
    topic       VARCHAR,
    tags        VARCHAR,
    region      VARCHAR,
    language    VARCHAR,
    response    VARCHAR,
    model       VARCHAR,
    mentioned   BOOLEAN,          -- own brand named in the answer
    position    INTEGER,          -- own brand's rank among brands named (1 = first), NULL if absent
    mentions    VARCHAR[],        -- brands named, in order of first appearance
    fanout      VARCHAR[],        -- fan-out (search) queries the model ran
    task_id     VARCHAR,
    cost        DOUBLE,
    created_at  TIMESTAMP DEFAULT current_timestamp
);
CREATE TABLE IF NOT EXISTS citations (
    run_id   VARCHAR,
    rank     INTEGER,
    url      VARCHAR,
    domain   VARCHAR,
    title    VARCHAR,
    is_own   BOOLEAN,
    brand    VARCHAR,             -- brand that owns the cited domain (brands.yaml), if any
    kind     VARCHAR              -- own | own (docs) | competitor | competitor (docs) | docs (other vendors) | other vendor | reference/research | listicle/comparison | review | video | community | news | other
);
CREATE TABLE IF NOT EXISTS tasks (
    task_id      VARCHAR PRIMARY KEY,
    run_date     DATE,
    prompt_id    VARCHAR,
    region       VARCHAR,
    posted_at    TIMESTAMP,
    status       VARCHAR,         -- posted | done | failed
    cost         DOUBLE,
    collected_at TIMESTAMP,
    error        VARCHAR
);
CREATE TABLE IF NOT EXISTS judgments (
    run_id    VARCHAR,
    brand     VARCHAR,
    tier      VARCHAR,            -- championed | shortlisted | neutral | mixed | discouraged | not_mentioned
    quote     VARCHAR,
    reason    VARCHAR,
    model     VARCHAR,
    judged_at TIMESTAMP DEFAULT current_timestamp,
    cost      DOUBLE,             -- judge cost in USD (list price), on the own-brand row
    PRIMARY KEY (run_id, brand)
);
CREATE TABLE IF NOT EXISTS claims (
    run_id  VARCHAR,
    claim   VARCHAR,
    verdict VARCHAR,              -- correct | incorrect | outdated | unverifiable
    fact_id VARCHAR,
    note    VARCHAR
);
CREATE TABLE IF NOT EXISTS actions (
    run_id     VARCHAR PRIMARY KEY,
    run_date   DATE,
    prompt_id  VARCHAR,
    region     VARCHAR,
    tier       VARCHAR,
    action     VARCHAR,           -- Protect | Compete | Give a reason | Refresh | Fix framing | Fix accuracy | Outreach | Create | Create video
    detail     VARCHAR,
    priority   INTEGER            -- 1 = highest
);
CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR);
CREATE INDEX IF NOT EXISTS idx_runs_date ON runs(run_date);
CREATE INDEX IF NOT EXISTS idx_cit_run ON citations(run_id);
"""


def connect(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    s = config.load()
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    import time
    tries = 30 if read_only else 150  # writers wait up to 5 min for the dashboard / another job
    for attempt in range(tries):  # another process (dashboard / daily run) may hold the file briefly
        try:
            con = duckdb.connect(str(s.db_path), read_only=read_only)
            break
        except duckdb.IOException:
            if attempt == tries - 1:
                raise
            time.sleep(2)
    if not read_only:
        con.execute(SCHEMA)
        con.execute("ALTER TABLE judgments ADD COLUMN IF NOT EXISTS cost DOUBLE")
        con.execute("ALTER TABLE citations ADD COLUMN IF NOT EXISTS brand VARCHAR")
        # Which of your name groups each answer uses (kept apart from runs: re-tagging rewrites only this table).
        con.execute("CREATE TABLE IF NOT EXISTS run_names (run_id VARCHAR PRIMARY KEY, own_names VARCHAR[])")
        # brands.yaml brands found in the answer text, the same way for every source (same-list share of voice)
        con.execute("ALTER TABLE run_names ADD COLUMN IF NOT EXISTS brands VARCHAR[]")
        # Brands the judge found that brands.yaml doesn't track (only for answers the judge scored).
        con.execute("CREATE TABLE IF NOT EXISTS other_brands (run_id VARCHAR, rank INTEGER, brand VARCHAR)")
    return con


def append(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict], or_ignore: bool = False) -> None:
    if not rows:
        return
    df = pd.DataFrame(rows)  # noqa: F841 (referenced by name in SQL)
    cols = ", ".join(df.columns)
    verb = "INSERT OR IGNORE" if or_ignore else "INSERT"
    con.execute(f"{verb} INTO {table} ({cols}) SELECT {cols} FROM df")
    if table == "runs" and "response" in df.columns:  # keep the name tags in step with new answers
        from . import extract
        names = pd.DataFrame({"run_id": df["run_id"],  # noqa: F841 (used in SQL)
                              "own_names": [extract.own_names(t or "") for t in df["response"]],
                              "brands": [extract.find_mentions(t or "", []) for t in df["response"]]})
        con.execute("INSERT OR REPLACE INTO run_names (run_id, own_names, brands) "
                    "SELECT run_id, own_names, brands FROM names")


def get_meta(con, key: str) -> str | None:
    r = con.execute("SELECT value FROM meta WHERE key = ?", [key]).fetchone()
    return r[0] if r else None


def set_meta(con, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", [key, value])
