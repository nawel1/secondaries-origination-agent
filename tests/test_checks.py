from datetime import date
from pathlib import Path

import pytest

from src.checks import (
    check_position,
    check_totals,
    count_fund_rows,
    expected_as_of,
    implied_roc,
    total_tolerance,
)
from src.ingest import read_pages
from src.schemas import PrintedTotal, ReportPage
from tests.helpers import make_position

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "operf"


def test_check_position_default_has_no_flags():
    assert check_position(make_position()) == []


def test_check_position_bdcm_negative_nav_and_overcalled():
    p = make_position(
        fund_name="BDCM Opportunity Fund",
        vintage=2001,
        commitment_musd=50.0,
        contributed_musd=115.2,
        distributed_musd=167.8,
        nav_musd=-3.5,
        tvpi_reported=1.43,
        irr_reported_pct=19.8,
    )
    assert check_position(p) == ["negative_nav", "contributed_above_commitment"]


def test_check_position_tvpi_mismatch():
    assert check_position(make_position(tvpi_reported=2.50)) == ["tvpi_mismatch"]


def _roc_position(tvpi: float):
    # C=100, D=80, NAV=60: (D + NAV) / C = 1.40
    return make_position(
        commitment_musd=100.0,
        contributed_musd=100.0,
        distributed_musd=80.0,
        nav_musd=60.0,
        tvpi_reported=tvpi,
    )


def test_implied_roc():
    # (100 * 1.5 - 80 - 60) / 0.5 = 20
    assert implied_roc(_roc_position(1.50)) == pytest.approx(20.0)


def test_check_position_tvpi_net_of_roc_passes():
    # R = 20: (80 - 20 + 60) / (100 - 20) = 1.50
    assert check_position(_roc_position(1.50)) == []


def test_check_position_tvpi_with_negative_roc_is_flagged():
    # R = (130 - 140) / 0.3 = -33.3: impossible
    assert check_position(_roc_position(1.30)) == ["tvpi_mismatch"]


def test_check_position_unfunded_fund_has_no_flags():
    p = make_position(
        fund_name="Advent International GPE XI SCSp",
        vintage=2025,
        commitment_musd=250.0,
        contributed_musd=0.0,
        distributed_musd=0.0,
        nav_musd=0.0,
        tvpi_reported=None,
        irr_reported_pct=None,
    )
    assert check_position(p) == []


def test_expected_as_of_from_file_name():
    assert expected_as_of("operf_pe_2026Q2.pdf") == date(2026, 6, 30)


def test_count_fund_rows_page1_of_2026q2():
    page1 = read_pages(RAW_DIR / "operf_pe_2026Q2.pdf")[0]
    assert count_fund_rows(page1) == 53


def test_count_fund_rows_accepts_star_and_hash_markers():
    text = (
        "Vintage Fund Commitment\n"
        "2015 Plain Fund $10.0 $9.0\n"
        "*2012 Sold Fund $20.0 $18.0\n"
        "# 2008 Old Report Fund $30.0 $29.0\n"
        "Total $60.0\n"
    )
    page = ReportPage(source_file="operf_pe_2021Q1.pdf", page_number=1, text=text)
    assert count_fund_rows(page) == 3


def test_total_tolerance_is_statistical_for_operf_and_worst_case_for_wsib():
    assert total_tolerance("OPERF", 399) == pytest.approx(4 * 0.05 / 3**0.5 * 20)  # $2.3M
    assert total_tolerance("OPERF", 1) == pytest.approx(0.1)  # never above the worst case
    assert total_tolerance("WSIB", 480) == pytest.approx(481 * 0.5e-6)


@pytest.mark.parametrize(("gap", "n_messages"), [(2.2, 0), (-2.2, 0), (2.5, 1), (-2.5, 1)])
def test_operf_total_gap_beyond_rounding_is_reported(gap, n_messages):
    rows = [make_position()] * 399
    amounts = {f: 399 * getattr(rows[0], f)
               for f in ("commitment_musd", "contributed_musd", "distributed_musd", "nav_musd")}
    total = PrintedTotal(**{**amounts, "nav_musd": amounts["nav_musd"] + gap})
    messages = check_totals(rows, [total])
    assert len(messages) == n_messages
    assert all("portfolio nav_musd" in m for m in messages)
