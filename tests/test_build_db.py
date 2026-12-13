import sqlite3
from pathlib import Path

import pytest

from scripts import build_db
from scripts.build_db import apply_fund_aliases, check_allocation_dates
from src.db import create_schema, insert_position
from tests.helpers import make_position


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    insert_position(conn, make_position(fund_name="VIP IV"), [])
    return conn


def _aliases(tmp_path, text: str):
    path = tmp_path / "fund_aliases.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_aliases_rename_fund_key(tmp_path):
    conn = _db()
    apply_fund_aliases(
        conn, _aliases(tmp_path, "old_fund_key,fund_key\nvip iv,vitruvian investment partnership iv\n")
    )
    keys = [r[0] for r in conn.execute("SELECT fund_key FROM positions")]
    assert keys == ["vitruvian investment partnership iv"]


def test_aliases_row_with_wrong_column_count_raises(tmp_path):
    path = _aliases(tmp_path, "old_fund_key,fund_key\nvip iv,vitruvian,extra\n")
    with pytest.raises(ValueError, match="line 2: expected 2 columns, got 3"):
        apply_fund_aliases(_db(), path)


def test_aliases_target_missing_from_positions_raises(tmp_path):
    path = _aliases(tmp_path, "old_fund_key,fund_key\nunknown fund,some target\n")
    with pytest.raises(ValueError, match="'some target' not found"):
        apply_fund_aliases(_db(), path)


def _allocation(tmp_path) -> Path:
    path = tmp_path / "allocation.csv"
    path.write_text("as_of,actual_pct\n2026-03-31,23.0\n2026-06-30,23.1\n", encoding="utf-8")
    return path


def test_allocation_row_for_every_report_passes(tmp_path):
    pdfs = [Path("operf_pe_2026Q1.pdf"), Path("operf_pe_2026Q2.pdf")]
    check_allocation_dates(pdfs, _allocation(tmp_path))


def test_report_without_allocation_stops_the_build_before_anything_changes(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    for quarter in ("2026Q2", "2026Q3"):
        (raw / f"operf_pe_{quarter}.pdf").touch()
    db = tmp_path / "portfolio.db"
    db.write_bytes(b"existing database")
    monkeypatch.setattr(build_db, "RAW_DIR", raw)
    monkeypatch.setattr(build_db, "DB_PATH", db)
    monkeypatch.setattr(build_db, "ALLOCATION_PATH", _allocation(tmp_path))
    monkeypatch.setattr(build_db, "make_client", lambda: pytest.fail("API client requested"))

    with pytest.raises(ValueError, match=r"no allocation row for 2026-09-30 \(operf_pe_2026Q3.pdf\)"):
        build_db.main()
    assert db.read_bytes() == b"existing database"
