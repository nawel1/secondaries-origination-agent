"""Print the top funds by sale score.

Run from the project root: python -m scripts.score [--as-of 2026-06-30] [--top 20]
"""

import argparse
import sqlite3
from datetime import date
from pathlib import Path

from src.db import latest_report_date, read_scoring_inputs
from src.scoring import score_funds

DB_PATH = Path("data/portfolio.db")
TOP_N = 20


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, help="Report date (default: latest).")
    parser.add_argument("--top", type=int, default=TOP_N, help=f"Funds to print (default: {TOP_N}).")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    as_of = args.as_of or latest_report_date(conn)
    positions, profiles, allocation = read_scoring_inputs(conn, as_of)
    conn.close()
    if not positions:
        raise SystemExit(f"no report at {as_of}")

    scores = score_funds(as_of, positions, profiles, allocation)
    print(f"as_of {as_of}: {len(scores)} candidates, top {args.top}\n")
    for i, s in enumerate(scores[:args.top], 1):
        print(
            f"{i:>2}. {s.score:.2f}  age {s.age_signal:.2f}  non_reup {s.non_reup_signal:.0f}  "
            f"NAV {s.nav_musd:>7.1f}  {s.fund_name} ({s.vintage})"
        )
        print(f"    {'; '.join(s.reasons)}")


if __name__ == "__main__":
    main()
