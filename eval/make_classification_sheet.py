"""Write a blank labelling sheet for the classification evaluation.

The sheet never contains the model's answer, so labels stay blind.
Run from the project root: python -m eval.make_classification_sheet
"""

import csv
import sqlite3
from pathlib import Path

from src.db import connect_readonly

DB_PATH = Path("data/portfolio.db")
FUNDS_PATH = Path("data/eval/classification_eval_funds.csv")
LABELS_PATH = Path("data/eval/classification_labels.csv")
COLUMNS = ["fund_key", "fund_name", "vintage", "latest_nav_musd",
           "strategy", "vehicle_type", "region", "unsure", "note"]


def latest_navs(conn: sqlite3.Connection, fund_keys: list[str]) -> dict[str, float | None]:
    """NAV of each fund in its latest report (the row fund_latest picks)."""
    navs = {}
    for key in fund_keys:
        row = conn.execute(
            "SELECT p.nav_musd FROM fund_latest fl JOIN positions p "
            "ON p.fund_key = fl.fund_key AND p.as_of = fl.latest_as_of "
            "WHERE fl.fund_key = ? ORDER BY p.id LIMIT 1",
            (key,),
        ).fetchone()
        navs[key] = row[0] if row else None
    return navs


def sheet_rows(funds: list[dict], navs: dict[str, float | None]) -> list[dict]:
    """One row per fund; the label columns are left empty."""
    return [
        {
            "fund_key": f["fund_key"],
            "fund_name": f["fund_name"],
            "vintage": f["vintage"],
            "latest_nav_musd": "" if navs.get(f["fund_key"]) is None else navs[f["fund_key"]],
            "strategy": "", "vehicle_type": "", "region": "", "unsure": "", "note": "",
        }
        for f in funds
    ]


def write_sheet(path: Path, rows: list[dict], columns: list[str] = COLUMNS) -> None:
    """Create the labels file; refuse to overwrite an existing one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        f = path.open("x", encoding="utf-8", newline="")
    except FileExistsError:
        raise FileExistsError(f"{path} already exists: not overwriting labels") from None
    with f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    with FUNDS_PATH.open(encoding="utf-8", newline="") as f:
        funds = list(csv.DictReader(f))
    conn = connect_readonly(DB_PATH)
    navs = latest_navs(conn, [f["fund_key"] for f in funds])
    conn.close()
    write_sheet(LABELS_PATH, sheet_rows(funds, navs))
    print(f"wrote {len(funds)} rows to {LABELS_PATH}")


if __name__ == "__main__":
    main()
