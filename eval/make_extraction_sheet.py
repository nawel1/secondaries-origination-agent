"""Write a blank labelling sheet for the extraction evaluation.

Rows are located by report, page and row position (1 = first fund row line of the
page text). No extracted value is written, so labels stay blind.
Run from the project root: python -m eval.make_extraction_sheet
"""

import random
import re
import sqlite3
from pathlib import Path

from eval.make_classification_sheet import write_sheet
from src.checks import FUND_ROW_RE
from src.db import connect_readonly

DB_PATH = Path("data/portfolio.db")
LABELS_PATH = Path("data/eval/extraction_labels.csv")
SEED = 0
N_RANDOM = 40
LABEL_FIELDS = ["fund_name", "vintage", "sold", "commitment", "contributed", "distributed",
                "nav", "tvpi", "irr", "note"]
COLUMNS = ["source_file", "page", "row_position", "sample", "rule", *LABEL_FIELDS]
# Hard cases, found on the raw PDF text line: rule -> (regex, rows to pick).
RULES = {
    "negative_paren": (r"\(\$[\d.,]+\)", 2),
    "nm": (r"x\s+(NM|n\.m\.)$", 1),  # TVPI printed, IRR not meaningful
    "nm_lone": (r"\$[\d.,]+\)?\s+(NM|n\.m\.)$", 1),  # no TVPI: one n.m. for both
    "hash": (r"^#", 1),
    "footnote_marker": (r"L\.P\.,?\s+\d\s+\(?\$", 2),  # "Fund VI, L.P. 1 $130.0"
    "year_name": (r"^[*#]?\s*\d{4}\s+(19|20)\d\d\s", 2),  # "2000 2000 Riverside ..."
    "sold": (r"^\*", 2),
}


def page_rows(conn: sqlite3.Connection) -> list[dict]:
    """Every fund row line of every page, with its 1-based position on the page."""
    row_re = re.compile(FUND_ROW_RE)
    rows = []
    for page in conn.execute(
        "SELECT source_file, page_number, text FROM source_pages "
        "ORDER BY source_file, page_number"
    ):
        lines = [line.strip() for line in page["text"].splitlines() if row_re.match(line)]
        rows += [{"source_file": page["source_file"], "page": page["page_number"],
                  "row_position": i, "line": line} for i, line in enumerate(lines, 1)]
    return rows


def row_key(row: dict) -> tuple[str, int, int]:
    return row["source_file"], int(row["page"]), int(row["row_position"])


def random_rows(rows: list[dict], n: int = N_RANDOM, seed: int = SEED) -> list[dict]:
    """Stratified: one row per report, then the rest uniformly over the remaining rows."""
    rng = random.Random(seed)
    files = sorted({r["source_file"] for r in rows})
    picked = [rng.choice([r for r in rows if r["source_file"] == f]) for f in files]
    taken = {row_key(r) for r in picked}
    rest = [r for r in rows if row_key(r) not in taken]
    return picked + rng.sample(rest, n - len(picked))


def hard_rows(rows: list[dict], exclude: set, seed: int = SEED) -> list[tuple[dict, str]]:
    """(row, rule) pairs; no row is picked twice or taken from exclude."""
    rng = random.Random(seed)
    taken = set(exclude)
    picked = []
    for rule, (pattern, k) in RULES.items():
        candidates = [r for r in rows
                      if re.search(pattern, r["line"]) and row_key(r) not in taken]
        for r in rng.sample(candidates, min(k, len(candidates))):
            taken.add(row_key(r))
            picked.append((r, rule))
    return picked


def sheet_rows(random_picks: list[dict], hard_picks: list[tuple[dict, str]]) -> list[dict]:
    """Sheet rows sorted by report, page and row; label columns empty."""
    tagged = [(r, "random", "") for r in random_picks] + [(r, "hard", u) for r, u in hard_picks]
    out = [{"source_file": r["source_file"], "page": r["page"],
            "row_position": r["row_position"], "sample": sample, "rule": rule,
            **dict.fromkeys(LABEL_FIELDS, "")}
           for r, sample, rule in tagged]
    return sorted(out, key=row_key)


def main() -> None:
    conn = connect_readonly(DB_PATH)
    rows = page_rows(conn)
    conn.close()
    picks = random_rows(rows)
    hard = hard_rows(rows, {row_key(r) for r in picks})
    write_sheet(LABELS_PATH, sheet_rows(picks, hard), COLUMNS)
    print(f"wrote {len(picks)} random + {len(hard)} hard rows to {LABELS_PATH}")


if __name__ == "__main__":
    main()
