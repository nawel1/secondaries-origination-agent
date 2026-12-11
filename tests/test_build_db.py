import sqlite3

import pytest

from scripts.build_db import apply_fund_aliases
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
