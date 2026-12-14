"""Write a blank labelling sheet for the classification evaluation.

The sheet never contains the model's answer, so labels stay blind.
--wsib: 20 funds that only WSIB holds, drawn at random before classify_v4 is run.
Run from the project root: python -m eval.make_classification_sheet [--wsib]
"""

import argparse
import csv
import random
import re
import sqlite3
from pathlib import Path

from src.db import connect_readonly
from src.matching import name_tokens
from src.scoring import MIN_NAV_MUSD

DB_PATH = Path("data/portfolio.db")
FUNDS_PATH = Path("data/eval/classification_eval_funds.csv")
LABELS_PATH = Path("data/eval/classification_labels.csv")
COLUMNS = ["fund_key", "fund_name", "vintage", "latest_nav_musd",
           "strategy", "vehicle_type", "region", "unsure", "note"]
WSIB_LABELS_PATH = Path("data/eval/classification_labels_wsib.csv")
WSIB_COLUMNS = [*COLUMNS[:-2], "is_evergreen", *COLUMNS[-2:]]
WSIB_SEED, WSIB_N = 0, 20
# classify_v4 was written with these funds in mind, or names their series and its answer.
IN_PROMPT = re.compile(
    r"^(Advent International GPE|Blackstone Capital Partners|TCV|USV|Union Square|Sofinnova"
    r"|Crescent|GSO|EnCap|Pathway|Coller|KKR Asian Fund)\b|Evergreen")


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


def pick_wsib(conn: sqlite3.Connection) -> list[dict]:
    """Blank rows for WSIB_N random funds of the latest WSIB report that OPERF does not hold.

    The WSIB section is left out: Claude receives it, the labels must not depend on it.
    """
    pool = [dict(r) for r in conn.execute(
        "SELECT fund_key, fund_name, vintage, nav_musd AS latest_nav_musd FROM other_lp_funds "
        "WHERE lp = 'WSIB' AND held_by_operf = 0 AND nav_musd >= ? "
        "AND as_of = (SELECT MAX(as_of) FROM other_lp_funds WHERE lp = 'WSIB')",
        (MIN_NAV_MUSD,)) if not IN_PROMPT.search(r["fund_name"])]
    pool.sort(key=lambda r: " ".join(name_tokens(r["fund_name"])))  # the seed needs a fixed order
    picked = random.Random(WSIB_SEED).sample(pool, WSIB_N)
    blank = dict.fromkeys(WSIB_COLUMNS, "")
    return sorted(({**blank, **r} for r in picked), key=lambda r: r["fund_name"])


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
    parser = argparse.ArgumentParser()
    parser.add_argument("--wsib", action="store_true")
    args = parser.parse_args()
    if args.wsib:
        conn = connect_readonly(DB_PATH)
        rows = pick_wsib(conn)
        conn.close()
        write_sheet(WSIB_LABELS_PATH, rows, WSIB_COLUMNS)
        print(f"wrote {len(rows)} rows to {WSIB_LABELS_PATH}")
        return
    with FUNDS_PATH.open(encoding="utf-8", newline="") as f:
        funds = list(csv.DictReader(f))
    conn = connect_readonly(DB_PATH)
    navs = latest_navs(conn, [f["fund_key"] for f in funds])
    conn.close()
    write_sheet(LABELS_PATH, sheet_rows(funds, navs))
    print(f"wrote {len(funds)} rows to {LABELS_PATH}")


if __name__ == "__main__":
    main()
