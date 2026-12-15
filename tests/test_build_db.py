import json
import sqlite3
from pathlib import Path

import pytest

from scripts import build_db
from scripts.build_db import apply_fund_aliases, check_allocation_dates
from src.db import (
    create_schema,
    insert_fund_match,
    insert_other_lp_position,
    insert_position,
)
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
        conn,
        _aliases(tmp_path, "old_fund_key,fund_key\nvip iv,vitruvian investment partnership iv\n"),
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
    path.write_text("lp,as_of,actual_pct\nOPERF,2026-03-31,23.0\nOPERF,2026-06-30,23.1\n"
                    "WSIB,2026-03-31,27.0\n", encoding="utf-8")
    return path


def test_allocation_row_for_every_report_passes(tmp_path):
    pdfs = [Path("operf_pe_2026Q1.pdf"), Path("operf_pe_2026Q2.pdf")]
    check_allocation_dates(pdfs, [], _allocation(tmp_path))


def test_wsib_needs_an_allocation_row_for_every_run_date_that_ranks_it(tmp_path):
    path = _allocation(tmp_path)
    q1, q2 = Path("operf_pe_2026Q1.pdf"), Path("operf_pe_2026Q2.pdf")
    check_allocation_dates([q1], [Path("wsib_2026Q1.pdf")], path)
    # A run at Q2 ranks WSIB from its Q1 report, with the target in force at Q2.
    with pytest.raises(ValueError, match=r"WSIB 2026-06-30 \(operf_pe_2026Q2.pdf\)"):
        check_allocation_dates([q1, q2], [Path("wsib_2026Q1.pdf")], path)
    with pytest.raises(ValueError, match=r"WSIB 2026-06-30 \(wsib_2026Q2.pdf\)"):
        check_allocation_dates([q1, q2], [Path("wsib_2026Q2.pdf")], path)


def test_allocation_config_gives_the_target_in_force_and_its_sources():
    conn = sqlite3.connect(":memory:")
    create_schema(conn)
    build_db.load_allocation(conn, build_db.ALLOCATION_PATH)
    conn.row_factory = sqlite3.Row
    wsib = conn.execute(
        "SELECT * FROM allocation WHERE lp = 'WSIB' AND as_of = '2026-06-30'").fetchone()
    assert (wsib["actual_pct"], wsib["target_pct"]) == (26.9, 27.0)
    assert (wsib["range_low_pct"], wsib["range_high_pct"]) == (22.0, 32.0)
    assert wsib["source"].endswith("qr063026.pdf")
    assert wsib["target_source"].endswith("2_10_050.pdf")
    assert "23.0% by 2029" in wsib["note"]
    operf = conn.execute("SELECT * FROM allocation WHERE lp = 'OPERF'").fetchall()
    assert all(r["note"] is None and r["target_source"] is None for r in operf)


def test_report_without_allocation_stops_the_build_before_anything_changes(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    for quarter in ("2026Q2", "2026Q3"):
        (raw / f"operf_pe_{quarter}.pdf").touch()
    db = tmp_path / "portfolio.db"
    db.write_bytes(b"existing database")
    monkeypatch.setattr(build_db, "RAW_DIR", raw)
    monkeypatch.setattr(build_db, "DB_PATH", db)
    monkeypatch.setattr(build_db, "WSIB_PATHS", [])
    monkeypatch.setattr(build_db, "ALLOCATION_PATH", _allocation(tmp_path))
    monkeypatch.setattr(build_db, "make_client", lambda: pytest.fail("API client requested"))

    message = r"no allocation row for OPERF 2026-09-30 \(operf_pe_2026Q3.pdf\)"
    with pytest.raises(ValueError, match=message):
        build_db.main()
    assert db.read_bytes() == b"existing database"


def _profiles(path: Path, *keys: str) -> Path:
    path.write_text(json.dumps({"profiles": [
        {"fund_key": k, "manager": "M", "series": k, "series_number": None, "strategy": "growth",
         "vehicle_type": "direct", "region": "other", "is_evergreen": False, "confidence": "low"}
        for k in keys]}), encoding="utf-8")
    return path


def test_profiles_of_both_caches_are_loaded_and_corrected(tmp_path):
    caches = [_profiles(tmp_path / "operf.json", "vip iv"),
              _profiles(tmp_path / "wsib.json", "wsib: bgh"), tmp_path / "absent.json"]
    corrections = tmp_path / "corrections.csv"
    corrections.write_text("fund_key,field,value\nwsib: bgh,region,asia\n"
                           "wsib: bgh,is_evergreen,true\n", encoding="utf-8")
    conn = _db()
    build_db.load_fund_profiles(conn, caches, corrections)
    rows = conn.execute("SELECT fund_key, region, is_evergreen, corrected_fields "
                        "FROM fund_profiles ORDER BY fund_key").fetchall()
    assert rows == [("vip iv", "other", 0, "[]"),
                    ("wsib: bgh", "asia", 1, '["is_evergreen", "region"]')]


def test_build_warns_about_funds_of_another_lp_to_classify(capsys):
    conn = _db()
    insert_other_lp_position(conn, make_position(lp="WSIB", fund_name="New Fund", vintage=None))
    insert_fund_match(conn, {"lp": "WSIB", "fund_name": "New Fund", "fund_key": None,
                             "match_type": None, "confidence": None, "method": "code",
                             "reason": None})
    build_db.load_other_lp_funds(conn)
    assert "1 funds to classify, WSIB cannot be scored" in capsys.readouterr().out


def test_alias_of_a_missing_manager_is_reported(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(build_db, "read_aliases", lambda: {
        "usv": ("Union Square Ventures",), "m": ("M", "Not stored"), "other": ()})
    empty = tmp_path / "corrections.csv"
    empty.write_text("fund_key,field,value\n", encoding="utf-8")
    build_db.load_fund_profiles(_db(), [_profiles(tmp_path / "p.json", "vip iv")], empty)
    assert "no such manager: Union Square Ventures\n" in capsys.readouterr().out
