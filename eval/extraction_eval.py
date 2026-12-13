"""Compare stored positions with values copied by hand from the PDFs.

Run from the project root: python -m eval.extraction_eval [--labels PATH]
portfolio.db is opened read-only. No API call.
"""

import argparse
import sqlite3
from pathlib import Path

from eval.classification_eval import read_csv
from eval.make_extraction_sheet import LABELS_PATH, RULES, row_key
from src.db import connect_readonly
from src.managers import fund_key

DB_PATH = Path("data/portfolio.db")
OUT_PATH = Path("eval/results/extraction_eval.md")
FIELDS = ["fund_name", "vintage", "sold", "commitment", "contributed", "distributed",
          "nav", "tvpi", "irr"]
STORED = {"fund_name": "fund_name", "vintage": "vintage", "sold": "sold_secondary",
          "commitment": "commitment_musd", "contributed": "contributed_musd",
          "distributed": "distributed_musd", "nav": "nav_musd",
          "tvpi": "tvpi_reported", "irr": "irr_reported_pct"}
AMOUNTS = {"commitment", "contributed", "distributed", "nav"}
AMOUNT_TOL = 0.1  # |label - stored| <= 0.1
TVPI_TOL = 0.01  # <= 0.01
IRR_TOL = 0.05  # < 0.05 (strict)
NM = {"nm", "n.m."}
SAMPLES = ["random", "hard"]

LABELLING_RULES = """\
- Find the row by report file, page and row position (1 = first fund row of the page).
- fund_name: copy the name as printed, without the "*" or "#" marker in front and
  without a stray footnote marker after it (e.g. the "1" in "Fund VI, L.P. 1").
- vintage: the year in the vintage column. sold: y if the row starts with "*", else n.
- Amounts (millions of USD) as printed: "$1,234.5", "1234.5", "($0.8)" or "-0.8".
  Parentheses mean negative.
- tvpi and irr as printed, with or without "x" / "%": "1.23x", "-2.8%".
  "NM" or "n.m." -> write nm. A single "n.m." with no TVPI means nm in both tvpi and irr.
- Leave a whole row empty to skip it; a partly filled row is an error.
"""

SAMPLE_NOTE = (
    "Random sample: 40 rows, seed 0, stratified: one row per report (22), then 18 drawn "
    "uniformly over the remaining rows. Hard rows: selected by rule on the PDF text, "
    "never overlapping the random rows."
)


def parse_number(text: str) -> float:
    """'$1,234.5' -> 1234.5; '($0.8)' -> -0.8; trailing 'x' or '%' is ignored."""
    t = text.strip().replace("$", "").replace(",", "").rstrip("x%").strip()
    negative = t.startswith("(") and t.endswith(")")
    value = float(t.strip("()"))
    return -value if negative else value


def parse_label(field: str, text: str):
    """Typed label value; nm -> None for tvpi and irr. Raises ValueError."""
    if field == "fund_name":
        return text
    if field == "vintage":
        return int(text)
    if field == "sold":
        if text.lower() not in ("y", "n"):
            raise ValueError("expected y or n")
        return text.lower() == "y"
    if field in ("tvpi", "irr") and text.lower() in NM:
        return None
    return parse_number(text)


def matches(field: str, label, stored) -> bool:
    if field == "fund_name":
        return fund_key(label) == fund_key(stored)
    if field == "sold":
        return label == bool(stored)
    if field == "vintage":
        return label == stored
    if label is None or stored is None:  # nm is stored as null
        return label is None and stored is None
    diff = round(abs(label - stored), 9)  # 1.1 - 1.0 is not exactly 0.1
    if field in AMOUNTS:
        return diff <= AMOUNT_TOL
    if field == "tvpi":
        return diff <= TVPI_TOL
    return diff < IRR_TOL


def is_filled(row: dict) -> bool:
    return any(row[f] for f in FIELDS)


def validate_labels(rows: list[dict]) -> dict[tuple, dict]:
    """Parsed labels of filled rows by row key; raise ValueError listing every problem."""
    errors, parsed = [], {}
    for line, row in enumerate(rows, 2):  # line 1 is the header
        if not is_filled(row):
            continue
        problems, values = [], {}
        for field in FIELDS:
            if not row[field]:
                problems.append(f"{field} is empty")
                continue
            try:
                values[field] = parse_label(field, row[field])
            except ValueError as e:
                problems.append(f"{field}={row[field]!r}: {e}")
        if problems:
            errors.append(f"line {line} ({row['source_file']} p.{row['page']} "
                          f"row {row['row_position']}): " + "; ".join(problems))
        parsed[row_key(row)] = values
    if errors:
        raise ValueError("invalid labels:\n" + "\n".join(errors))
    return parsed


def join_positions(conn: sqlite3.Connection, keys: list[tuple]) -> dict[tuple, dict | None]:
    """Position at each (file, page, row): the n-th by id on the page.

    None if the page's stored rows do not match its row lines in the text (unjoinable).
    """
    out = {}
    for file, page in sorted({(k[0], k[1]) for k in keys}):
        positions = [dict(r) for r in conn.execute(
            "SELECT * FROM positions WHERE source_file = ? AND source_page = ? ORDER BY id",
            (file, page))]
        in_text = conn.execute(
            "SELECT rows_in_text FROM source_pages WHERE source_file = ? AND page_number = ?",
            (file, page)).fetchone()
        ok = in_text is not None and in_text[0] == len(positions)
        for k in keys:
            if (k[0], k[1]) == (file, page):
                out[k] = positions[k[2] - 1] if ok and 1 <= k[2] <= len(positions) else None
    return out


def evaluate(rows: list[dict], positions: dict[tuple, dict | None]) -> dict:
    labels = validate_labels(rows)
    result = {
        "skipped": sum(not is_filled(r) for r in rows),
        "unjoinable": [],
        "by_sample": {s: {"rows": 0, "rows_correct": 0,
                          "fields": {f: [0, 0] for f in FIELDS}} for s in SAMPLES},
        "by_rule": {u: [0, 0] for u in RULES},  # [rows all correct, rows]
        "mismatches": [],
    }
    for row in rows:
        key = row_key(row)
        if key not in labels:
            continue
        position = positions.get(key)
        if position is None:
            result["unjoinable"].append(key)
            continue
        stats = result["by_sample"][row["sample"]]
        all_ok = True
        for field in FIELDS:
            stored = position[STORED[field]]
            ok = matches(field, labels[key][field], stored)
            stats["fields"][field][0] += ok
            stats["fields"][field][1] += 1
            if not ok:
                all_ok = False
                result["mismatches"].append(
                    {"key": key, "sample": row["sample"], "field": field,
                     "label": row[field], "extracted": stored})
        stats["rows"] += 1
        stats["rows_correct"] += all_ok
        if row["sample"] == "hard":
            result["by_rule"][row["rule"]][0] += all_ok
            result["by_rule"][row["rule"]][1] += 1
    return result


def _pct(k: int, n: int) -> str:
    return f"{k}/{n} ({k / n:.0%})" if n else "0/0"


def _fmt(field: str, value) -> str:
    if value is None:
        return "null (nm)"
    if field == "sold":
        return "y" if value else "n"
    return str(value)


def render_markdown(result: dict) -> str:
    lines = ["# Extraction evaluation", "", "## Labelling rules", "", LABELLING_RULES,
             "## Comparison", "",
             "- fund_name: same fund_key (case, spaces and dashes normalized).",
             ("- vintage: exact, against the vintage extracted for that position in that "
             "report (Oregon restates some vintages; fund_latest is not used)."),
             ("- sold: exact. Amounts: |label - stored| <= 0.1. TVPI: <= 0.01. "
             "IRR: < 0.05."),
             "- nm is stored as null: it matches only null, and a number never matches null.",
             "", SAMPLE_NOTE, "",
             (f"Skipped (unfilled) rows: {result['skipped']}. "
             f"Unjoinable rows (page rows do not match the text): {len(result['unjoinable'])}."),
             ""]
    for key in result["unjoinable"]:
        lines.append(f"- unjoinable: {key[0]} p.{key[1]} row {key[2]}")

    lines += ["## Accuracy", "", "| Field | " + " | ".join(SAMPLES) + " |",
              "|---|" + "---|" * len(SAMPLES)]
    for field in FIELDS:
        cells = [_pct(*result["by_sample"][s]["fields"][field]) for s in SAMPLES]
        lines.append(f"| {field} | " + " | ".join(cells) + " |")
    rows_cells = [_pct(result["by_sample"][s]["rows_correct"], result["by_sample"][s]["rows"])
                  for s in SAMPLES]
    lines += ["| **row (all fields correct)** | " + " | ".join(rows_cells) + " |", "",
              "### Hard rows by rule", "", "| Rule | Rows all correct |", "|---|---|"]
    for rule, (k, n) in result["by_rule"].items():
        lines.append(f"| {rule} | {_pct(k, n)} |")

    lines += ["", "## Mismatches", ""]
    if result["mismatches"]:
        lines += ["| Report | Page | Row | Sample | Field | Label | Extracted |",
                  "|---|---|---|---|---|---|---|"]
        for m in result["mismatches"]:
            file, page, pos = m["key"]
            lines.append(f"| {file} | {page} | {pos} | {m['sample']} | {m['field']} | "
                         f"{m['label']} | {_fmt(m['field'], m['extracted'])} |")
    else:
        lines.append("none")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", type=Path, default=LABELS_PATH)
    args = parser.parse_args()

    rows = read_csv(args.labels)
    conn = connect_readonly(DB_PATH)
    try:
        positions = join_positions(conn, [row_key(r) for r in rows])
    finally:
        conn.close()
    report = render_markdown(evaluate(rows, positions))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
