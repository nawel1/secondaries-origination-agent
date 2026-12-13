import json
import sqlite3
from datetime import date

import pytest

from src.db import (
    create_schema,
    insert_allocation,
    insert_fund_profile,
    insert_other_lp_position,
    insert_position,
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
