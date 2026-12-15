"""Run the full agent on every eval mandate and log each run (default: in data/runs.db).

Run from the project root:
    python -m eval.run_mandate_batch --model MODEL [--input data/eval/mandates.jsonl]
        [--lp OPERF] [--runs-db PATH]   (default: both LPs)
Each mandate is a full agent run (several API calls).
"""

import argparse
import sqlite3
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from anthropic import Anthropic

from eval.mandate_eval import INPUT_PATH, load_cases
from src.agent import AgentRun, run_agent
from src.db import connect_readonly
from src.extract import DEFAULT_MODEL, make_client
from src.runs import init_runs_db, save_run
from src.tools import ALL_LPS

DB_PATH = Path("data/portfolio.db")
RUNS_DB_PATH = Path("data/runs.db")


def run_line(case_id: object, run: AgentRun) -> str:
    cost = "n/a" if run.cost_usd is None else f"${run.cost_usd:.4f}"
    return f"#{case_id} {run.run_id} | {run.status} | {run.duration_s:.1f}s | {cost}"


def run_batch(cases: list[dict], client: Anthropic, conn: sqlite3.Connection,
              runs_conn: sqlite3.Connection, model: str,
              as_of: date | None = None, lps: Sequence[str] = ALL_LPS) -> list[AgentRun]:
    """One run per mandate, in order; every run is saved, failed ones included."""
    runs = []
    for case in cases:
        run = run_agent(case["text"], client, conn, model=model, as_of=as_of, lps=lps)
        save_run(runs_conn, run)
        print(run_line(case["id"], run), flush=True)
        runs.append(run)
    return runs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--input", type=Path, default=INPUT_PATH)
    parser.add_argument("--as-of", type=date.fromisoformat, help="Report date (default: latest).")
    parser.add_argument("--lp", nargs="+", choices=list(ALL_LPS), default=list(ALL_LPS),
                        help="LPs whose positions are ranked (default: both).")
    parser.add_argument("--runs-db", type=Path, default=RUNS_DB_PATH)
    args = parser.parse_args()

    started = datetime.now(UTC).isoformat()
    conn = connect_readonly(DB_PATH)
    runs_conn = init_runs_db(args.runs_db)
    try:
        run_batch(load_cases(args.input), make_client(), conn, runs_conn, args.model,
                  args.as_of, args.lp)
    finally:
        conn.close()
        runs_conn.close()
    print(f"\nbatch started at {started}")
    print(f'report: python -m eval.cost_latency --runs-db {args.runs_db} --since "{started}"')


if __name__ == "__main__":
    main()
