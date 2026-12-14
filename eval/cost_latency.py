"""Cost and latency report: agent runs (default: data/runs.db) and extraction (data/portfolio.db).

Run from the project root:
    python -m eval.cost_latency [--since ISO_DATETIME] [--runs-db PATH]
        [--agent-prompt agent_v5]
Both databases are opened read-only. No API call.
"""

import argparse
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean

from eval.mandate_eval import nearest_rank
from src.agent import PRICES_PER_MTOK, cost_usd
from src.db import connect_readonly
from src.runs import STATUSES

DB_PATH = Path("data/portfolio.db")
RUNS_DB_PATH = Path("data/runs.db")
OUT_PATH = Path("eval/results/cost_latency.md")
# Extraction columns the report would use if they were recorded.
EXTRACTION_OPTIONAL = ("cost_usd", "duration_s")


def parse_since(text: str) -> datetime:
    """ISO datetime; a value without a timezone is read as UTC."""
    value = datetime.fromisoformat(text)
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def load_runs(conn: sqlite3.Connection, since: datetime | None = None,
              agent_prompt: str | None = None) -> list[dict]:
    """Runs with their tool call count and group ("model, prompt (LPs)"), optionally only those
    started at or after since.

    The prompt and the LPs come from the ranking step; agent_prompt names the prompt of the runs
    saved before it was recorded. A run that stopped before the ranking (no_criteria) takes the
    group of the previous run of its model: in a batch, the same one.
    """
    rows = conn.execute(
        "SELECT r.*, COUNT(s.step_index) AS n_tool_calls, "
        "MAX(CASE WHEN s.name = 'score_positions' THEN s.input END) AS ranking FROM runs r "
        "LEFT JOIN run_steps s ON s.run_id = r.run_id "
        "GROUP BY r.run_id ORDER BY r.started_at"
    )
    runs, last_group = [], {}
    for r in rows:
        if r["ranking"]:
            ranking = json.loads(r["ranking"])
            # Recorded with the run; before that, in the ranking step; before that, nowhere.
            recorded = r["agent_prompt"] if "agent_prompt" in r.keys() else None  # noqa: SIM118
            prompt = recorded or ranking.get("agent_prompt", agent_prompt)
            lps = ranking.get("lps", ["OPERF"])  # runs saved before WSIB was ranked name no LP
            last_group[r["model"]] = (r["model"] + (f", {prompt}" if prompt else "")
                                      + f" ({' + '.join(lps)})")
        runs.append({**dict(r), "group": last_group.get(r["model"], r["model"])})
    if since is not None:
        runs = [r for r in runs if parse_since(r["started_at"]) >= since]
    return runs


def model_stats(runs: list[dict]) -> dict[str, dict]:
    """Counts per model, prompt and LPs, latency, cost and usage. Cost is None if any run has no price."""
    stats = {}
    for name in sorted({r["group"] for r in runs}):
        group = [r for r in runs if r["group"] == name]
        durations = [r["duration_s"] for r in group]
        costs = [r["cost_usd"] for r in group]
        priced = all(c is not None for c in costs)
        n_ok = sum(r["status"] == "ok" for r in group)
        stats[name] = {
            "n": len(group),
            "status": {s: sum(r["status"] == s for r in group) for s in STATUSES},
            "latency_p50": nearest_rank(durations, 0.5),
            "latency_p95": nearest_rank(durations, 0.95),
            "cost_mean": mean(costs) if priced else None,
            "cost_p50": nearest_rank(costs, 0.5) if priced else None,
            "cost_p95": nearest_rank(costs, 0.95) if priced else None,
            "cost_per_ok": sum(costs) / n_ok if priced and n_ok else None,
            "input_tokens_mean": mean(r["input_tokens"] for r in group),
            "output_tokens_mean": mean(r["output_tokens"] for r in group),
            "model_calls_mean": mean(r["n_model_calls"] for r in group),
            "tool_calls_mean": mean(r["n_tool_calls"] for r in group),
        }
    return stats


def extraction_report(conn: sqlite3.Connection,
                      prices: dict[str, tuple[float, float]] = PRICES_PER_MTOK) -> dict:
    """{"rows": [...], "missing": [...]}; cost is recomputed from tokens if not recorded."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(extraction_runs)")}
    if not columns:
        return {"rows": [], "missing": ["extraction_runs table"]}
    missing = [c for c in EXTRACTION_OPTIONAL if c not in columns]
    rows = []
    for r in conn.execute("SELECT * FROM extraction_runs ORDER BY source_file, created_at"):
        row = dict(r)
        if "cost_usd" not in columns:
            row["cost_usd"] = cost_usd(row["model"], row["input_tokens"],
                                       row["output_tokens"], prices)
        row.setdefault("duration_s", None)
        rows.append(row)
    return {"rows": rows, "missing": missing}


def _usd(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.4f}"


def _secs(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} s"


def render_markdown(stats: dict[str, dict], extraction: dict,
                    since: datetime | None = None, runs_db: Path = RUNS_DB_PATH) -> str:
    lines = ["# Cost and latency", "",
             f"## Agent runs ({runs_db.as_posix()})", "",
             *([f"Runs started at or after {since.isoformat()}."] if since else []),
             ("Latency and cost per run are over all runs, failed ones included. "
             "Cost per successful run = total cost of all runs / number of ok runs. "
             "n/a: no price for the model."), ""]
    if not stats:
        lines.append("No runs.")
    for model, s in stats.items():
        status = ", ".join(f"{k} {v}" for k, v in s["status"].items())
        n = f"(n={s['n']})"
        lines += [
            f"### {model}", "",
            f"- Runs: {s['n']} ({status})",
            f"- Latency p50 / p95: {_secs(s['latency_p50'])} / {_secs(s['latency_p95'])} {n}",
            (f"- Cost per run mean / p50 / p95: {_usd(s['cost_mean'])} / "
            f"{_usd(s['cost_p50'])} / {_usd(s['cost_p95'])} {n}"),
            (f"- Cost per successful run: {_usd(s['cost_per_ok'])} "
            f"({s['status']['ok']} ok of {s['n']})"),
            (f"- Mean tokens: {s['input_tokens_mean']:.0f} in / "
            f"{s['output_tokens_mean']:.0f} out"),
            (f"- Mean model calls / tool calls: {s['model_calls_mean']:.1f} / "
            f"{s['tool_calls_mean']:.1f}"),
            "",
        ]

    lines += ["## Extraction (data/portfolio.db, extraction_runs)", "",
              "WSIB reports are parsed by code (src/wsib.py): no model cost.", ""]
    missing = extraction["missing"]
    if "extraction_runs table" in missing:
        return "\n".join(lines + ["The extraction_runs table is missing.", ""])
    if missing:
        lines.append(f"Columns not recorded: {', '.join(missing)}.")
    if "cost_usd" in missing:
        lines.append("Cost is computed from the token counts at the current prices.")
    lines += ["", "| Report | Model | Prompt | Input tokens | Output tokens | Cost | Duration |",
              "|---|---|---|---|---|---|---|"]
    rows = extraction["rows"]
    for r in rows:
        lines.append(
            f"| {r['source_file']} | {r['model']} | {r['prompt_version']} | "
            f"{r['input_tokens']} | {r['output_tokens']} | {_usd(r['cost_usd'])} | "
            f"{_secs(r['duration_s'])} |"
        )
    costs = [r["cost_usd"] for r in rows]
    durations = [r["duration_s"] for r in rows]
    total_cost = sum(costs) if rows and None not in costs else None
    total_duration = sum(durations) if rows and None not in durations else None
    lines += [
        (f"| **Total ({len(rows)} rows)** | | | {sum(r['input_tokens'] for r in rows)} | "
        f"{sum(r['output_tokens'] for r in rows)} | {_usd(total_cost)} | "
        f"{_secs(total_duration)} |"),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", type=parse_since,
                        help="Only runs started at or after this ISO datetime (UTC if no zone).")
    parser.add_argument("--runs-db", type=Path, default=RUNS_DB_PATH)
    parser.add_argument("--agent-prompt",
                        help="Prompt of the runs saved before it was recorded, e.g. agent_v5.")
    args = parser.parse_args()

    runs_conn = connect_readonly(args.runs_db)
    conn = connect_readonly(DB_PATH)
    try:
        stats = model_stats(load_runs(runs_conn, args.since, args.agent_prompt))
        extraction = extraction_report(conn)
    finally:
        runs_conn.close()
        conn.close()
    report = render_markdown(stats, extraction, args.since, args.runs_db)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
