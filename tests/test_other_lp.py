import json
import sqlite3
from datetime import date

import pytest

from scripts.build_db import load_other_lp_funds
from src.db import (
    create_schema,
    insert_allocation,
    insert_fund_match,
    insert_other_lp_position,
    insert_position,
    read_other_lp_funds,
    read_scoring_inputs,
)
from src.other_lp import group_funds, other_lp_key
from tests.helpers import make_position


def _row(name: str, first: str | None, nav: float = 10.0, key: str | None = None,
         page: int = 2, match_type: str | None = None) -> dict:
    return {
        "lp": "WSIB", "as_of": "2026-06-30", "fund_name": name, "section": "Growth Equity",
        "initial_investment_date": first, "commitment_musd": 20.0, "contributed_musd": 18.0,
        "distributed_musd": 5.0, "nav_musd": nav, "source_file": "wsib_2026Q2.pdf",
        "source_page": page, "fund_key": key,
        "match_type": match_type or ("same" if key else None),
    }


@pytest.mark.parametrize(("name", "key"), [
    ("Bridgepoint Europe IV, L.P.", "wsib: bridgepoint europe iv"),
    ("Bridgepoint Europe IV, L.P. (Secondary Purchase)", "wsib: bridgepoint europe iv"),
    ("Francisco Partners, L.P. - WSIB Secondary", "wsib: francisco partners"),
    ("KKR North America Fund XI, L.P. - Second Commitment", "wsib: kkr north america fund xi"),
    ("First Reserve Fund VIII, L.P.", "wsib: first reserve fund viii"),  # a name, not a number
    ("KKR Asian Fund IV SCSp", "wsib: kkr asian fund iv"),
    ("HarbourVest Int'l PEP IV - Direct Fund L.P.", "wsib: harbourvest int'l pep iv - direct fund"),
])
def test_key_drops_row_labels_and_legal_suffixes_only(name, key):
    assert other_lp_key("WSIB", name) == key


def test_secondary_purchase_is_added_up_but_never_gives_the_vintage():
    [fund] = group_funds([
        _row("Bridgepoint Europe IV, L.P. (Secondary Purchase)", "2007-02-25", nav=2.9, page=3),
        _row("Bridgepoint Europe IV, L.P.", "2008-11-14", nav=11.7),
    ], {})
    assert fund["fund_name"] == "Bridgepoint Europe IV, L.P."
    assert (fund["vintage"], fund["vintage_source"]) == (2008, "first_investment")
    assert fund["nav_musd"] == pytest.approx(14.6)
    assert fund["commitment_musd"] == 40.0
    assert (fund["n_rows"], json.loads(fund["source_pages"])) == (2, [2, 3])


def test_fund_held_by_operf_takes_its_key_and_vintage():
    [fund] = group_funds([
        _row("KKR North America Fund XI, L.P. - Second Commitment", "2013-07-26", key="kkr xi"),
        _row("KKR North America Fund XI, L.P.", "2013-04-11", key="kkr xi"),
    ], {"kkr xi": 2012})
    assert fund["fund_key"] == "kkr xi"
    assert fund["fund_name"] == "KKR North America Fund XI, L.P."
    assert (fund["vintage"], fund["vintage_source"]) == (2012, "operf")
    assert (fund["held_by_operf"], fund["parallel"]) == (1, 0)


def test_no_vintage_without_a_first_investment_date():
    undated, secondary = group_funds([
        _row("Fund X, L.P.", None, nav=0.0),
        _row("Fund IV, L.P. - WSIB Secondary", "2011-09-23"),
    ], {})
    assert (undated["vintage"], undated["vintage_source"]) == (None, None)
    assert secondary["vintage"] is None


def _db(*reports: date) -> sqlite3.Connection:
    """OPERF holds Fund A; WSIB holds Fund A (parallel vehicle) and Fund B in each report."""
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    insert_position(conn, make_position(fund_name="Fund A", vintage=2014), [])
    for i, as_of in enumerate(reports, 1):
        for name in ("Fund A-1", "Fund B"):
            insert_other_lp_position(conn, make_position(
                lp="WSIB", fund_name=name, vintage=None, nav_musd=float(i), as_of=as_of,
                initial_investment_date=date(2015, 1, 5), source_file="wsib.pdf"))
    for name, key, kind in (("Fund A-1", "fund a", "parallel_vehicle"), ("Fund B", None, None)):
        insert_fund_match(conn, {"lp": "WSIB", "fund_name": name, "fund_key": key,
                                 "match_type": kind, "confidence": None, "method": "code",
                                 "reason": None})
    load_other_lp_funds(conn)
    return conn


@pytest.mark.parametrize(("run_date", "report", "nav"), [
    (date(2025, 9, 30), None, None),  # before the first report: nothing to rank
    (date(2025, 12, 31), "2025-12-31", 1.0),
    (date(2026, 3, 31), "2025-12-31", 1.0),  # never the later report
    (date(2026, 6, 30), "2026-06-30", 2.0),
    (date(2026, 9, 30), "2026-06-30", 2.0),
])
def test_funds_come_from_the_latest_report_up_to_the_run_date(run_date, report, nav):
    funds = read_other_lp_funds(_db(date(2025, 12, 31), date(2026, 6, 30)), run_date)
    expected = [("fund a", report, nav), ("wsib: fund b", report, nav)] if report else []
    assert [(f["fund_key"], f["as_of"], f["nav_musd"]) for f in funds] == expected


def test_built_funds_keep_vintage_source_and_parallel_marker():
    shared, own = read_other_lp_funds(_db(date(2026, 6, 30)), date(2026, 6, 30))
    assert (shared["vintage"], shared["vintage_source"], shared["parallel"]) == (2014, "operf", 1)
    assert (own["vintage"], own["vintage_source"], own["parallel"]) == (
        2015, "first_investment", 0)
    assert own["source_pages"] == [1]


def test_operf_score_never_reads_the_allocation_of_another_lp():
    conn = _db(date(2026, 6, 30))
    for lp, actual in (("OPERF", 23.1), ("WSIB", 26.9)):
        insert_allocation(conn, {
            "lp": lp, "as_of": "2026-06-30", "actual_pct": actual, "target_pct": 20.0,
            "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "x"})
    positions, _, allocation = read_scoring_inputs(conn, date(2026, 6, 30))
    assert [a["actual_pct"] for a in allocation] == [23.1]
    assert [p["fund_key"] for p in positions] == ["fund a"]
