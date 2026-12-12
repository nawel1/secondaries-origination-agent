"""Agent run log: a separate writable database (never operf.db)."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from src.agent import AgentRun, AgentStep

DECISIONS = ("shortlist", "reject", "undecided")
STATUSES = get_args(AgentRun.model_fields["status"].annotation)
_STATUS_SQL = ", ".join(f"'{s}'" for s in STATUSES)

RUNS_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    model TEXT NOT NULL,
    mandate_text TEXT NOT NULL,
    mandate TEXT,
    as_of TEXT,
    status TEXT NOT NULL CHECK (status IN ({statuses})),
    answer TEXT NOT NULL,
    error TEXT,
    n_model_calls INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL,
    duration_s REAL NOT NULL
);
"""

SCHEMA = RUNS_TABLE.format(name="runs", statuses=_STATUS_SQL) + """
CREATE TABLE IF NOT EXISTS run_steps (
    run_id TEXT NOT NULL REFERENCES runs (run_id),
    step_index INTEGER NOT NULL,
    name TEXT NOT NULL,
    input TEXT NOT NULL,
    output TEXT,
    error TEXT,
    duration_s REAL NOT NULL,
    PRIMARY KEY (run_id, step_index)
);

CREATE TABLE IF NOT EXISTS validations (
    run_id TEXT NOT NULL REFERENCES runs (run_id),
    fund_key TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('shortlist', 'reject', 'undecided')),
    note TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, fund_key)
);
"""


def init_runs_db(path: str | Path) -> sqlite3.Connection:
    """Open (or create) the runs database; existing runs are kept."""
    path = Path(path)
    if path.name == "operf.db":
        raise ValueError("runs must not be written to operf.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate_status_check(conn)
    return conn


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("runs", "run_steps", "validations")}


def _migrate_status_check(conn: sqlite3.Connection) -> None:
    """Rebuild runs if its CHECK lacks a status (SQLite's documented table rebuild)."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'runs'").fetchone()[0]
    if all(f"'{s}'" in sql for s in STATUSES):
        return
    before = _counts(conn)
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        try:
            conn.execute(RUNS_TABLE.format(name="runs_new", statuses=_STATUS_SQL))
            conn.execute("INSERT INTO runs_new SELECT * FROM runs")
            conn.execute("DROP TABLE runs")
            conn.execute("ALTER TABLE runs_new RENAME TO runs")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise RuntimeError("runs migration: foreign key check failed")
            after = _counts(conn)
            if after != before:
                raise RuntimeError(f"runs migration: row counts {before} -> {after}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def save_run(conn: sqlite3.Connection, run: AgentRun) -> None:
    """Insert one run and its steps in a single transaction."""
    row = run.model_dump(mode="json", exclude={"steps"})
    row["mandate"] = json.dumps(row["mandate"]) if row["mandate"] is not None else None
    with conn:
        columns = ", ".join(row)
        placeholders = ", ".join(f":{name}" for name in row)
        conn.execute(f"INSERT INTO runs ({columns}) VALUES ({placeholders})", row)
        for i, step in enumerate(run.steps):
            conn.execute(
                "INSERT INTO run_steps VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    run.run_id, i, step.name, json.dumps(step.input),
                    None if step.error else json.dumps(step.output),
                    step.error, step.duration_s,
                ),
            )


def load_run(conn: sqlite3.Connection, run_id: str) -> AgentRun:
    """Rebuild a saved run with its steps."""
    row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise ValueError(f"run not found: {run_id}")
    data = dict(row)
    data["mandate"] = json.loads(data["mandate"]) if data["mandate"] is not None else None
    steps = [
        AgentStep(
            name=r["name"],
            input=json.loads(r["input"]),
            output=json.loads(r["output"]) if r["output"] is not None else None,
            error=r["error"],
            duration_s=r["duration_s"],
        )
        for r in conn.execute(
            "SELECT * FROM run_steps WHERE run_id = ? ORDER BY step_index", (run_id,)
        )
    ]
    return AgentRun(**data, steps=steps)


def list_runs(conn: sqlite3.Connection) -> list[dict]:
    """Saved runs, newest first."""
    rows = conn.execute(
        "SELECT run_id, started_at, mandate_text, status, cost_usd FROM runs "
        "ORDER BY started_at DESC, run_id"
    )
    return [dict(r) for r in rows]


def save_validation(
    conn: sqlite3.Connection, run_id: str, fund_key: str, decision: str, note: str = ""
) -> None:
    """Insert or replace the analyst's decision on one fund of a run."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, got {decision!r}")
    with conn:
        conn.execute(
            "INSERT INTO validations (run_id, fund_key, decision, note, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (run_id, fund_key) DO UPDATE SET "
            "decision = excluded.decision, note = excluded.note, "
            "updated_at = excluded.updated_at",
            (run_id, fund_key, decision, note, datetime.now(UTC).isoformat()),
        )


def get_validations(conn: sqlite3.Connection, run_id: str) -> dict[str, dict]:
    """{fund_key: {"decision", "note", "updated_at"}} for one run."""
    rows = conn.execute(
        "SELECT fund_key, decision, note, updated_at FROM validations WHERE run_id = ?",
        (run_id,),
    )
    return {r["fund_key"]: {k: r[k] for k in ("decision", "note", "updated_at")} for r in rows}
