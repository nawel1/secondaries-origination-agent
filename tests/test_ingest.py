import tomllib
from datetime import date
from pathlib import Path

from src.ingest import parse_as_of, publish_reports, read_pages

REPO = Path(__file__).resolve().parent.parent
RAW_DIR = REPO / "data" / "raw" / "operf"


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


def test_publish_reports_copies_only_new_or_changed_pdfs(tmp_path):
    raw, static = tmp_path / "raw", tmp_path / "static"
    for name in ("operf/operf_pe_2026Q2.pdf", "wsib/wsib_2026Q2.pdf", "other/secret.pdf"):
        (raw / name).parent.mkdir(parents=True)
        (raw / name).write_bytes(b"v1")
    assert publish_reports(raw, static) == 2
    assert (static / "wsib" / "wsib_2026Q2.pdf").read_bytes() == b"v1"
    assert not (static / "other").exists()  # only the report folders are served
    assert publish_reports(raw, static) == 0

    (raw / "operf" / "operf_pe_2026Q2.pdf").write_bytes(b"version 2")
    assert publish_reports(raw, static) == 1
    assert (static / "operf" / "operf_pe_2026Q2.pdf").read_bytes() == b"version 2"
    assert (raw / "wsib" / "wsib_2026Q2.pdf").read_bytes() == b"v1"


def test_static_serving_is_enabled_for_the_app():
    config = tomllib.loads((REPO / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert config["server"]["enableStaticServing"] is True
