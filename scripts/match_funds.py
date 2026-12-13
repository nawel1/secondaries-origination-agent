"""Send the WSIB funds that code cannot match to Claude, and export its answers for review.

Run from the project root: python -m scripts.match_funds [--dry-run]
"""

import argparse
import csv
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.db import connect_readonly
from src.extract import load_prompt, make_client
from src.matching import (
    CACHE_PATH,
    MODEL,
    PROMPT_PATH,
    OperfFund,
    decide_matches,
    match_batch,
    match_line,
    read_cache,
)

DB_PATH = Path("data/portfolio.db")
REVIEW_PATH = Path("data/eval/fund_matches_review.csv")
REVIEW_COLUMNS = ["lp", "fund_name", "initial_investment_date", "nav_musd", "operf_fund_name",
                  "vintage", "fund_key", "match_type", "confidence", "reason"]


def match_and_cache(
    funds: list[tuple[str, str, str | None, list[OperfFund]]], cache_path: Path
) -> dict:
    """One call for all the funds (lp, name, date, candidates); add the answers to the cache."""
    matches, usage = match_batch([f[1:] for f in funds], make_client(), load_prompt(PROMPT_PATH))
    by_name = {m.fund_name: m for m in matches}
    new = [{"lp": lp, **by_name[name].model_dump(), "candidates": [c.fund_key for c in candidates]}
           for lp, name, _, candidates in funds]
    cache = read_cache(cache_path)
    replaced = {(m["lp"], m["fund_name"]) for m in new}
    cache["matches"] = [m for m in cache["matches"]
                        if (m["lp"], m["fund_name"]) not in replaced] + new
    cache["calls"].append({
        "created_at": datetime.now(UTC).isoformat(), "model": MODEL,
        "prompt_version": PROMPT_PATH.stem, "n_funds": len(funds),
        "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
    })
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return cache


def export_review(conn: sqlite3.Connection, decided: list[dict], path: Path) -> None:
    """Every answer of Claude, before corrections, with both funds side by side."""
    rows = []
    for match in decided:
        if match["method"] != "claude":
            continue
        other = conn.execute(
            "SELECT initial_investment_date, nav_musd FROM other_lp_positions "
            "WHERE lp = :lp AND fund_name = :fund_name ORDER BY as_of DESC", match).fetchone()
        operf = conn.execute(
            "SELECT fund_name AS operf_fund_name, vintage FROM fund_latest "
            "WHERE fund_key = :fund_key", match).fetchone()
        row = {**match, **dict(other), **(dict(operf) if operf else {})}
        rows.append({c: row.get(c) for c in REVIEW_COLUMNS} |
                    {"fund_key": match["fund_key"] or "none"})
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=REVIEW_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="print the input, call nothing")
    args = parser.parse_args()

    conn = connect_readonly(DB_PATH)
    cache = read_cache(CACHE_PATH)
    _, pending = decide_matches(conn, cache, None)
    print(f"{len(pending)} funds to send to {MODEL} ({PROMPT_PATH.stem})")
    if args.dry_run:
        print("\n\n".join(match_line(*f[1:]) for f in pending))
        return
    if pending:
        cache = match_and_cache(pending, CACHE_PATH)
    export_review(conn, decide_matches(conn, cache, None)[0], REVIEW_PATH)
    conn.close()


if __name__ == "__main__":
    main()
