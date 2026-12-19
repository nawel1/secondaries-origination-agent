"""Agent run log: a separate writable database (never portfolio.db)."""

import json
import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from src.agent import AgentRun, AgentStep

DECISIONS = ("shortlist", "reject", "undecided")
STATUSES = get_args(AgentRun.model_fields["status"].annotation)
_STATUS_SQL = ", ".join(f"'{s}'" for s in STATUSES)

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    model TEXT NOT NULL,
    mandate_text TEXT NOT NULL,
    mandate TEXT,
    as_of TEXT,
    status TEXT NOT NULL CHECK (status IN ({_STATUS_SQL})),
    answer TEXT NOT NULL,
    error TEXT,
    n_model_calls INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL,
    duration_s REAL NOT NULL,
    mandate_prompt TEXT,
    agent_prompt TEXT
);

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
    lp TEXT NOT NULL,
    fund_key TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('shortlist', 'reject', 'undecided')),
    note TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, lp, fund_key)
);
"""


DEFAULT_RUNS_DB = Path("data/runs.db")


def runs_db_path() -> Path:
    """The runs database: RUNS_DB if set (a mounted volume in Docker), else data/runs.db."""
    return Path(os.environ.get("RUNS_DB") or DEFAULT_RUNS_DB)


def init_runs_db(path: str | Path) -> sqlite3.Connection:
    """Open (or create) the runs database; existing runs are kept."""
    path = Path(path)
    if path.name == "portfolio.db":
        raise ValueError("runs must not be written to portfolio.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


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


def past_runs(conn: sqlite3.Connection, examples_path: str | Path
              ) -> tuple[list[dict], sqlite3.Connection | None]:
    """(runs to list, read-only connection to the example runs, None without them).

    The saved runs, newest first, then the example runs shipped with the repository, each
    marked "example": True, so that a clone without an API key has runs to open.
    """
    runs = list_runs(conn)
    if not Path(examples_path).exists():
        return runs, None
    examples = sqlite3.connect(Path(examples_path).resolve().as_uri() + "?mode=ro", uri=True)
    examples.row_factory = sqlite3.Row
    return runs + [{**r, "example": True} for r in list_runs(examples)], examples


def save_validation(
    conn: sqlite3.Connection, run_id: str, lp: str, fund_key: str, decision: str, note: str = ""
) -> None:
    """Insert or replace the analyst's decision on one position (LP and fund) of a run."""
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, got {decision!r}")
    with conn:
        conn.execute(
            "INSERT INTO validations (run_id, lp, fund_key, decision, note, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (run_id, lp, fund_key) DO UPDATE SET "
            "decision = excluded.decision, note = excluded.note, "
            "updated_at = excluded.updated_at",
            (run_id, lp, fund_key, decision, note, datetime.now(UTC).isoformat()),
        )


def get_validations(conn: sqlite3.Connection, run_id: str) -> dict[tuple[str, str], dict]:
    """{(lp, fund_key): {"decision", "note", "updated_at"}} for one run."""
    rows = conn.execute(
        "SELECT lp, fund_key, decision, note, updated_at FROM validations WHERE run_id = ?",
        (run_id,),
    )
    return {(r["lp"], r["fund_key"]): {k: r[k] for k in ("decision", "note", "updated_at")}
            for r in rows}
