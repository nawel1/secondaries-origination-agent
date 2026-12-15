"""Print the top funds by sale score, all LPs together.

Run from the project root: python -m scripts.score [--as-of 2026-06-30] [--top 20]
"""

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from src.db import connect_readonly, latest_report_date, report_dates
from src.tools import score_lps

DB_PATH = Path("data/portfolio.db")
TOP_N = 20


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat, help="Report date (default: latest).")
    parser.add_argument("--top", type=int, default=TOP_N,
                        help=f"Funds to print (default: {TOP_N}).")
    args = parser.parse_args()

    conn = connect_readonly(DB_PATH)
    as_of = args.as_of or latest_report_date(conn)
    if as_of not in report_dates(conn):
        raise SystemExit(f"no report at {as_of}")
    scores = score_lps(conn, as_of)
    conn.close()

    counts = Counter(lp for lp, _ in scores)
    print(f"as_of {as_of}: {len(scores)} candidates "
          f"({', '.join(f'{n} {lp}' for lp, n in counts.items())}), top {args.top}\n")
    for i, (lp, s) in enumerate(scores[:args.top], 1):
        print(
            f"{i:>2}. {s.score:.2f}  age {s.age_signal:.2f}  non_reup {s.non_reup_signal:.0f}  "
            f"NAV {s.nav_musd:>7.1f}  {lp:<5}  {s.fund_name} ({s.vintage})"
        )
        print(f"    {'; '.join(s.reasons)}")


if __name__ == "__main__":
    main()
