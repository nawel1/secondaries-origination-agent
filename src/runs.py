"""Agent run log: a separate writable database (never operf.db)."""

import json
import sqlite3
from pathlib import Path

from src.agent import AgentRun

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    model TEXT NOT NULL,
    mandate_text TEXT NOT NULL,
    mandate TEXT,
    as_of TEXT,
    status TEXT NOT NULL CHECK (status IN ('ok', 'max_steps', 'error')),
    answer TEXT NOT NULL,
    error TEXT,
    n_model_calls INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost_usd REAL,
    duration_s REAL NOT NULL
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
"""


def init_runs_db(path: str | Path) -> sqlite3.Connection:
    """Open (or create) the runs database; existing runs are kept."""
    path = Path(path)
    if path.name == "operf.db":
        raise ValueError("runs must not be written to operf.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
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
