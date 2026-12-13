import sqlite3

import pytest

from eval.extraction_eval import (
    FIELDS,
    evaluate,
    join_positions,
    matches,
    parse_label,
    parse_number,
    render_markdown,
    validate_labels,
)
from eval.make_classification_sheet import write_sheet
from eval.make_extraction_sheet import (
    COLUMNS,
    hard_rows,
    page_rows,
    random_rows,
    row_key,
    sheet_rows,
)
from src.db import connect_readonly, create_schema, insert_position
from tests.helpers import SOURCE_FILE, make_position

PAGE_TEXT = """Oregon Public Employees Retirement Fund
Vintage Capital Total
2022 Advent International GPE X $200.0 $139.6 $2.1 $246.5 1.78x 29.0%
* 2007 Asia Opportunity Fund III $150.0 $156.5 $140.6 ($0.8) 0.87x -2.8%
# 2021 Union Square Ventures 2021 $15.0 $0.0 $0.0 $0.0 0.00x NM
2025 Advent Global Technology III $100.0 $0.0 $0.0 $0.0 n.m.
Total Portfolio $465.0
"""
STORED = [  # the four rows of PAGE_TEXT, in order
    make_position(),
    make_position(fund_name="Asia Opportunity Fund III", vintage=2007, commitment_musd=150.0,
                  contributed_musd=156.5, distributed_musd=140.6, nav_musd=-0.8,
                  tvpi_reported=0.87, irr_reported_pct=-2.8, sold_secondary=True),
    make_position(fund_name="Union Square Ventures 2021", vintage=2021, commitment_musd=15.0,
                  contributed_musd=0.0, distributed_musd=0.0, nav_musd=0.0,
                  tvpi_reported=0.0, irr_reported_pct=None),
    make_position(fund_name="Advent Global Technology III", vintage=2025,
                  commitment_musd=100.0, contributed_musd=0.0, distributed_musd=0.0,
                  nav_musd=0.0, tvpi_reported=None, irr_reported_pct=None),
]
LABELS = [  # what a careful labeller writes for the same rows
    ["Advent International GPE X", "2022", "n", "$200.0", "139.6", "2.1", "246.5", "1.78x",
     "29.0%"],
    ["Asia Opportunity Fund III", "2007", "y", "150.0", "156.5", "140.6", "($0.8)", "0.87",
     "-2.8"],
    ["Union Square Ventures 2021", "2021", "n", "15.0", "0.0", "0.0", "0.0", "0.00x", "NM"],
    ["Advent Global Technology III", "2025", "n", "100.0", "0", "0", "0", "nm", "n.m."],
]


def _label_row(pos: int, values: list[str] | None, sample="random", rule="",
               page=1) -> dict:
    row = {"source_file": SOURCE_FILE, "page": str(page), "row_position": str(pos),
           "sample": sample, "rule": rule, "note": ""}
    row.update(dict(zip(FIELDS, values or [""] * len(FIELDS), strict=True)))
    return row


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "portfolio.db"
    w = sqlite3.connect(path)
    create_schema(w)
    w.execute("INSERT INTO source_pages VALUES (?, 1, '2026-06-30', ?, 4, 4)",
              (SOURCE_FILE, PAGE_TEXT))
    for p in STORED:
        insert_position(w, p, [])
    # Page 2: the text has 2 row lines but only one position was stored.
    w.execute("INSERT INTO source_pages VALUES (?, 2, '2026-06-30', ?, 2, 1)",
              (SOURCE_FILE, "2019 A $1.0\n2020 B $2.0\n"))
    insert_position(w, make_position(fund_name="B", source_page=2), [])
    w.commit()
    w.close()
    ro = connect_readonly(path)
    yield ro
    ro.close()


# Parsing and comparison

def test_parse_number_formats():
    assert parse_number("$1,234.5") == 1234.5
    assert parse_number("($0.8)") == -0.8
    assert parse_number("(0.8)") == -0.8
    assert parse_number("-0.8") == -0.8
    assert parse_number("1.78x") == 1.78
    assert parse_number("-2.8%") == -2.8
    with pytest.raises(ValueError):
        parse_number("abc")


def test_nm_label_is_null_for_tvpi_and_irr_only():
    assert parse_label("tvpi", "NM") is None
    assert parse_label("irr", "n.m.") is None
    with pytest.raises(ValueError):
        parse_label("nav", "nm")
    with pytest.raises(ValueError):
        parse_label("sold", "yes")


def test_amount_tolerance_is_0_1_inclusive():
    assert matches("nav", 1.1, 1.0)  # float 1.1 - 1.0 > 0.1 without rounding
    assert matches("nav", -0.8, -0.9)
    assert not matches("nav", 1.11, 1.0)


def test_tvpi_tolerance_is_0_01_inclusive():
    assert matches("tvpi", 1.79, 1.78)
    assert not matches("tvpi", 1.80, 1.78)


def test_irr_tolerance_is_strictly_below_0_05():
    assert matches("irr", 29.04, 29.0)
    assert not matches("irr", 29.05, 29.0)
    assert not matches("irr", 2.8, -2.8)  # sign error


def test_nm_matches_only_null():
    assert matches("irr", None, None)
    assert not matches("irr", None, 12.0)
    assert not matches("tvpi", 0.0, None)


def test_fund_name_uses_fund_key_normalization():
    assert matches("fund_name", "ADVENT  International GPE X", "Advent International GPE X")
    assert matches("fund_name", "Fund III – Flex", "Fund III - Flex")  # en dash
    assert not matches("fund_name", "Advent International GPE X 1",
                       "Advent International GPE X")


def test_vintage_and_sold_exact():
    assert matches("vintage", 2015, 2015)
    assert not matches("vintage", 2016, 2015)
    assert matches("sold", True, 1)
    assert not matches("sold", False, 1)


# Validation and skipped rows

def test_unfilled_rows_are_skipped_and_partial_rows_rejected():
    assert validate_labels([_label_row(1, None)]) == {}
    partial = LABELS[0][:-1] + [""]
    with pytest.raises(ValueError, match="irr is empty"):
        validate_labels([_label_row(1, partial)])
    bad = LABELS[0][:2] + ["maybe"] + LABELS[0][3:]
    with pytest.raises(ValueError, match="sold='maybe'"):
        validate_labels([_label_row(1, bad)])


# Join and evaluation

def test_join_by_row_position_and_unjoinable_page(conn):
    keys = [(SOURCE_FILE, 1, 2), (SOURCE_FILE, 1, 4), (SOURCE_FILE, 2, 1)]
    joined = join_positions(conn, keys)
    assert joined[keys[0]]["fund_name"] == "Asia Opportunity Fund III"
    assert joined[keys[1]]["fund_name"] == "Advent Global Technology III"
    assert joined[keys[2]] is None  # stored rows do not match the text on page 2


def test_evaluate_all_correct_with_skipped_and_unjoinable(conn):
    rows = [_label_row(i, LABELS[i - 1]) for i in (1, 2)]
    rows += [_label_row(3, LABELS[2], "hard", "hash"), _label_row(4, LABELS[3], "hard", "nm_lone")]
    rows += [_label_row(1, None, "hard", "sold", page=2)]  # unfilled
    rows += [_label_row(2, LABELS[0], page=2)]  # filled but unjoinable
    result = evaluate(rows, join_positions(conn, [row_key(r) for r in rows]))

    assert result["skipped"] == 1
    assert result["unjoinable"] == [(SOURCE_FILE, 2, 2)]
    assert result["mismatches"] == []
    rnd, hard = result["by_sample"]["random"], result["by_sample"]["hard"]
    assert (rnd["rows"], rnd["rows_correct"], hard["rows"], hard["rows_correct"]) == (2, 2, 2, 2)
    assert rnd["fields"]["nav"] == [2, 2]
    assert result["by_rule"]["hash"] == [1, 1]
    assert result["by_rule"]["sold"] == [0, 0]
    report = render_markdown(result)
    assert "Skipped (unfilled) rows: 1. Unjoinable rows" in report
    assert "| **row (all fields correct)** | 2/2 (100%) | 2/2 (100%) |" in report


def test_mismatches_listed_with_label_and_extracted(conn):
    wrong = LABELS[1][:6] + ["$0.8"] + LABELS[1][7:-1] + ["2.8%"]  # sign lost twice
    rows = [_label_row(2, wrong), _label_row(4, LABELS[3][:-2] + ["0.00x", "nm"])]
    result = evaluate(rows, join_positions(conn, [row_key(r) for r in rows]))

    got = [(m["key"][2], m["field"], m["label"], m["extracted"]) for m in result["mismatches"]]
    assert got == [(2, "nav", "$0.8", -0.8), (2, "irr", "2.8%", -2.8), (4, "tvpi", "0.00x", None)]
    assert result["by_sample"]["random"]["rows_correct"] == 0
    assert result["by_sample"]["random"]["fields"]["fund_name"] == [2, 2]
    report = render_markdown(result)
    assert f"| {SOURCE_FILE} | 1 | 4 | random | tvpi | 0.00x | null (nm) |" in report


# Sheet

def _text_rows():
    """Row lines of 3 reports with 5 rows each, including hard cases."""
    lines = ["2010 Fund A $1.0", "* 2008 Sold Fund $1.0", "2009 Fund B ($0.5) 0.9x -1.0%",
             "2000 2000 Riverside Fund $1.0", "2019 Fund C $1.0 1.1x NM"]
    return [{"source_file": f"r{i}.pdf", "page": 1, "row_position": j, "line": line}
            for i in range(3) for j, line in enumerate(lines, 1)]


def test_page_rows_positions_follow_the_text(conn):
    rows = [r for r in page_rows(conn) if r["page"] == 1]
    assert [(r["row_position"], r["line"][:6]) for r in rows] == [
        (1, "2022 A"), (2, "* 2007"), (3, "# 2021"), (4, "2025 A")]


def test_random_rows_stratified_and_seeded():
    rows = _text_rows()
    picks = random_rows(rows, n=5, seed=0)
    assert len({row_key(r) for r in picks}) == 5
    assert {r["source_file"] for r in picks[:3]} == {"r0.pdf", "r1.pdf", "r2.pdf"}
    assert picks == random_rows(rows, n=5, seed=0)


def test_hard_rows_never_overlap_random_rows():
    rows = _text_rows()
    picks = random_rows(rows, n=5, seed=0)
    hard = hard_rows(rows, {row_key(r) for r in picks})
    keys = [row_key(r) for r, _ in hard]
    assert len(set(keys)) == len(keys)
    assert not set(keys) & {row_key(r) for r in picks}
    rules = {u for _, u in hard}
    assert {"sold", "negative_paren", "year_name", "nm"} <= rules
    for r, u in hard:
        if u == "sold":
            assert r["line"].startswith("*")


def test_sheet_is_blind_and_not_overwritten(tmp_path):
    rows = _text_rows()
    sheet = sheet_rows(random_rows(rows, n=4), [(rows[1], "sold")])
    assert list(sheet[0]) == COLUMNS
    assert all(r[f] == "" for r in sheet for f in FIELDS)
    path = tmp_path / "labels.csv"
    write_sheet(path, sheet, COLUMNS)
    with pytest.raises(FileExistsError):
        write_sheet(path, sheet, COLUMNS)
