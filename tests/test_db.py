import json
import sqlite3
from datetime import date

import pytest

from src.db import (
    create_schema,
    insert_allocation,
    insert_fund_match,
    insert_fund_profile,
    insert_other_lp_position,
    insert_position,
    read_holdings,
    read_scoring_inputs,
    report_dates,
)
from src.schemas import FundProfile
from tests.helpers import make_position


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_schema(conn)
    return conn


def test_insert_position_with_flags_and_read_back():
    conn = _db()
    position = make_position(
        fund_name="BDCM Opportunity Fund",
        vintage=2001,
        commitment_musd=50.0,
        contributed_musd=115.2,
        distributed_musd=167.8,
        nav_musd=-3.5,
        tvpi_reported=1.43,
        irr_reported_pct=19.8,
        sold_secondary=True,
    )
    insert_position(conn, position, ["negative_nav", "contributed_above_commitment"])

    row = conn.execute("SELECT * FROM positions").fetchone()
    assert row["fund_name"] == "BDCM Opportunity Fund"
    assert row["nav_musd"] == -3.5
    assert row["sold_secondary"] == 1
    assert row["as_of"] == "2026-06-30"
    assert row["source_file"] == "operf_pe_2026Q2.pdf"
    assert json.loads(row["flags"]) == ["negative_nav", "contributed_above_commitment"]
    assert row["check_status"] == "to_review"


def test_insert_position_without_flags_is_ok():
    conn = _db()
    insert_position(conn, make_position(), [])
    row = conn.execute("SELECT flags, check_status FROM positions").fetchone()
    assert json.loads(row["flags"]) == []
    assert row["check_status"] == "ok"


def test_contributed_above_commitment_alone_is_ok():
    conn = _db()
    insert_position(conn, make_position(), ["contributed_above_commitment"])
    row = conn.execute("SELECT flags, check_status FROM positions").fetchone()
    assert json.loads(row["flags"]) == ["contributed_above_commitment"]
    assert row["check_status"] == "ok"


def test_fund_latest_uses_latest_name_and_first_sale():
    conn = _db()
    q1 = date(2026, 3, 31)
    q2 = date(2026, 6, 30)
    insert_position(
        conn, make_position(fund_name="Encap Fund X", vintage=2015, as_of=q1), []
    )
    insert_position(
        conn,
        make_position(
            fund_name="EnCap Fund X", vintage=2016, as_of=q2, sold_secondary=True
        ),
        [],
    )
    insert_position(conn, make_position(fund_name="Other Fund", as_of=q2), [])

    rows = {r["fund_key"]: r for r in conn.execute("SELECT * FROM fund_latest")}
    assert len(rows) == 2
    encap = rows["encap fund x"]
    assert (encap["fund_name"], encap["vintage"]) == ("EnCap Fund X", 2016)
    assert encap["first_sold_as_of"] == "2026-06-30"
    assert rows["other fund"]["first_sold_as_of"] is None


def test_read_scoring_inputs_returns_only_requested_report():
    conn = _db()
    q1, q2 = date(2026, 3, 31), date(2026, 6, 30)
    insert_position(conn, make_position(as_of=q1, nav_musd=240.0), [])
    insert_position(conn, make_position(as_of=q2, sold_secondary=True), [])
    insert_fund_profile(
        conn,
        FundProfile(
            fund_key="advent international gpe x",
            manager="Advent International",
            series="Advent International GPE",
            series_number=10,
            strategy="buyout",
            vehicle_type="direct",
            region="global",
            is_evergreen=True,
            confidence="high",
        ),
        [],
    )
    insert_allocation(
        conn,
        {"as_of": "2026-06-30", "actual_pct": 23.1, "target_pct": 20.0,
         "range_low_pct": 15.0, "range_high_pct": 27.5, "source": "test"},
    )

    positions, profiles, allocation = read_scoring_inputs(conn, q2)

    assert positions == [
        {
            "fund_key": "advent international gpe x",
            "fund_name": "Advent International GPE X",
            "vintage": 2022,
            "nav_musd": 246.5,
            "sold_secondary": True,
        }
    ]
    assert profiles["advent international gpe x"].is_evergreen is True
    assert allocation[0]["as_of"] == q2


def test_report_dates_distinct_newest_first():
    conn = _db()
    for as_of in [date(2026, 3, 31), date(2026, 6, 30), date(2026, 3, 31)]:
        insert_position(conn, make_position(as_of=as_of), [])
    assert report_dates(conn) == [date(2026, 6, 30), date(2026, 3, 31)]


def test_each_lp_goes_to_its_own_table():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    operf = make_position()
    wsib = make_position(lp="WSIB", vintage=None, initial_investment_date=date(2022, 9, 26),
                         section="Growth Equity", unfunded_musd=60.4)
    insert_position(conn, operf, [])
    insert_other_lp_position(conn, wsib)
    assert conn.execute("SELECT COUNT(*) FROM fund_latest").fetchone()[0] == 1
    row = conn.execute("SELECT lp, initial_investment_date, nav_musd FROM other_lp_positions")
    assert row.fetchall() == [("WSIB", "2022-09-26", 246.5)]

    with pytest.raises(ValueError, match="other_lp_positions"):
        insert_position(conn, wsib, [])
    with pytest.raises(ValueError, match="positions table"):
        insert_other_lp_position(conn, operf)


def _add_wsib(conn, name: str, nav: float, key: str | None, kind: str | None = "same",
              as_of: date = date(2026, 6, 30), page: int = 2) -> None:
    insert_other_lp_position(conn, make_position(
        lp="WSIB", fund_name=name, vintage=None, nav_musd=nav, as_of=as_of,
        source_file="wsib.pdf", source_page=page))
    conn.execute("DELETE FROM fund_matches WHERE fund_name = ?", (name,))
    insert_fund_match(conn, {
        "lp": "WSIB", "fund_name": name, "fund_key": key, "match_type": kind if key else None,
        "confidence": None, "method": "code", "reason": None})


def test_other_holdings_sum_rows_and_keep_positive_totals():
    conn = _db()
    _add_wsib(conn, "Fund A", 89.1, "fund a")
    _add_wsib(conn, "Fund A - Second Commitment", 51.4, "fund a", "parallel_vehicle", page=3)
    _add_wsib(conn, "Fund B", 0.0, "fund b")
    _add_wsib(conn, "Fund C", -4.7, "fund c")
    _add_wsib(conn, "Fund D", 10.0, None)  # decided: not held by OPERF
    _add_wsib(conn, "Fund E", 10.0, "fund e")
    conn.execute("DELETE FROM fund_matches WHERE fund_name = 'Fund E'")  # still to be matched

    _, wsib = read_holdings(conn, date(2026, 6, 30))
    assert (wsib["lp"], wsib["as_of"], wsib["unmatched"]) == ("WSIB", date(2026, 6, 30), 1)
    assert list(wsib["funds"]) == ["fund a"]
    fund = wsib["funds"]["fund a"]
    assert fund["nav_musd"] == pytest.approx(140.5)
    assert fund["parallel"] is True
    assert [p["source_page"] for p in fund["positions"]] == [2, 3]


@pytest.mark.parametrize(("run_date", "report", "nav"), [
    (date(2025, 9, 30), None, None),  # before the first report
    (date(2025, 12, 31), date(2025, 12, 31), 1.0),
    (date(2026, 3, 31), date(2025, 12, 31), 1.0),  # never the later report
    (date(2026, 6, 30), date(2026, 6, 30), 2.0),
    (date(2026, 9, 30), date(2026, 6, 30), 2.0),
])
def test_other_holdings_use_the_latest_report_up_to_the_run_date(run_date, report, nav):
    conn = _db()
    _add_wsib(conn, "Fund A", 1.0, "fund a", as_of=date(2025, 12, 31))
    _add_wsib(conn, "Fund A", 2.0, "fund a", as_of=date(2026, 6, 30))
    _, wsib = read_holdings(conn, run_date)
    assert wsib["as_of"] == report
    assert wsib["funds"].get("fund a", {}).get("nav_musd") == nav


def test_other_holdings_without_another_lp():
    [operf] = read_holdings(_db(), date(2026, 6, 30))
    assert (operf["lp"], operf["funds"]) == ("OPERF", {})


def test_operf_holdings_leave_out_sold_and_empty_positions():
    conn = _db()
    for name, nav, sold in (("Fund A", 5.0, False), ("Fund B", 0.0, False), ("Fund C", 3.0, True)):
        insert_position(conn, make_position(fund_name=name, nav_musd=nav, sold_secondary=sold), [])
    [operf] = read_holdings(conn, date(2026, 6, 30))
    assert list(operf["funds"]) == ["fund a"]
    assert operf["funds"]["fund a"]["positions"][0]["source_file"] == "operf_pe_2026Q2.pdf"
    assert read_holdings(conn, date(2026, 3, 31))[0]["funds"] == {}  # never a later report


def test_operf_holdings_give_the_first_quarter_marked_sold():
    conn = _db()
    for as_of, name, nav, sold in ((date(2021, 3, 31), "Fund S", 0.0, True),
                                   (date(2021, 6, 30), "Fund S", 0.0, True),
                                   (date(2026, 3, 31), "Fund T", 0.0, True),
                                   (date(2026, 6, 30), "Fund H", 5.0, False)):
        insert_position(conn, make_position(fund_name=name, nav_musd=nav, as_of=as_of,
                                            sold_secondary=sold), [])
    [operf] = read_holdings(conn, date(2026, 6, 30))
    assert operf["sold"] == {"fund s": date(2021, 3, 31), "fund t": date(2026, 3, 31)}
    assert read_holdings(conn, date(2025, 12, 31))[0]["sold"] == {"fund s": date(2021, 3, 31)}


def test_other_lps_have_no_sold_marker():
    conn = _db()
    _add_wsib(conn, "Fund A", 0.0, "fund a")
    _, wsib = read_holdings(conn, date(2026, 6, 30))
    assert wsib["sold"] == {}


def test_readers_leave_the_caller_connection_as_it_is():
    conn = _db()
    conn.row_factory = None
    read_holdings(conn, date(2026, 6, 30))
    read_scoring_inputs(conn, date(2026, 6, 30))
    assert conn.row_factory is None
