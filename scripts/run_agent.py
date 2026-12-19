"""Run the origination agent on one mandate and log the run.

Run from the project root:
    python -m scripts.run_agent "mandate text" [--as-of 2026-06-30] [--model MODEL]
        [--lp OPERF] (default: OPERF WSIB)
"""

import argparse
from datetime import date
from pathlib import Path

from src.agent import run_agent
from src.db import connect_readonly
from src.extract import DEFAULT_MODEL, make_client
from src.report import criteria, lp_lines, name_details, ranking_markdown
from src.runs import init_runs_db, runs_db_path, save_run
from src.tools import ALL_LPS

DB_PATH = Path("data/portfolio.db")
RUNS_DB_PATH = runs_db_path()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mandate_text")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Report date (default: latest).")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"Model for mandate parsing and the loop (default: {DEFAULT_MODEL}).")
    parser.add_argument("--lp", nargs="+", choices=list(ALL_LPS), default=list(ALL_LPS),
                        help="LPs whose positions are ranked (default: both).")
    args = parser.parse_args()

    conn = connect_readonly(DB_PATH)
    run = run_agent(args.mandate_text, make_client(), conn, model=args.model, as_of=args.as_of,
                    lps=args.lp)
    conn.close()

    runs_conn = init_runs_db(RUNS_DB_PATH)
    save_run(runs_conn, run)
    runs_conn.close()

    print(f"status: {run.status}" + (f" ({run.error})" if run.error else ""))
    print(f"\n{run.answer}\n")
    if ranking := ranking_markdown(run):
        applied, not_applied = criteria(run.mandate, name_details(run))
        print(f"Criteria applied: {' · '.join(applied) or 'none'}")
        print(f"Not applied: {' · '.join(not_applied) or 'none'}")
        print("\n".join(lp_lines(run)) + f"\n\n{ranking}\n")
    cost = "n/a (no price)" if run.cost_usd is None else f"${run.cost_usd:.4f}"
    print(
        f"run {run.run_id} | as_of {run.as_of} | {run.model} | {run.n_model_calls} model calls, "
        f"{len(run.steps)} tool calls | {run.input_tokens} in / {run.output_tokens} out tokens "
        f"| cost {cost} | {run.duration_s:.1f}s"
    )
    for step in run.steps:
        outcome = f"error: {step.error}" if step.error else "ok"
        print(f"  {step.name} {step.input} -> {outcome} ({step.duration_s:.2f}s)")


if __name__ == "__main__":
    main()
