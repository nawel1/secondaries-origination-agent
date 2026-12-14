from datetime import date
from pathlib import Path

from src.ingest import parse_as_of, read_pages

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "operf"


def test_parse_as_of_finds_date():
    assert parse_as_of("As of June 30, 2026") == date(2026, 6, 30)


def test_parse_as_of_without_date_returns_none():
    assert parse_as_of("Oregon Public Employees Retirement Fund") is None


def test_read_pages_first_page_of_2026q2():
    pages = read_pages(RAW_DIR / "operf_pe_2026Q2.pdf")
    first = pages[0]
    assert first.source_file == "operf_pe_2026Q2.pdf"
    assert first.page_number == 1
    assert first.as_of == date(2026, 6, 30)
    assert "BDCM Opportunity Fund" in first.text


def test_parse_as_of_without_day_returns_none():
    assert parse_as_of("As of September, 2025") is None


def test_read_pages_all_pages_have_the_same_as_of():
    pages = read_pages(RAW_DIR / "operf_pe_2026Q2.pdf")
    assert all(page.as_of == date(2026, 6, 30) for page in pages)
