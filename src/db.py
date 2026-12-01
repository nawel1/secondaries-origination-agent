"""SQLite storage: schema and small insert helpers."""

import json
import sqlite3

from src.managers import fund_key
from src.schemas import Position, ReportPage

# Flags kept for information only: they do not send a position to review.
INFORMATIONAL_FLAGS = {"contributed_above_commitment"}

SCHEMA = """
DROP VIEW IF EXISTS fund_latest;
DROP TABLE IF EXISTS source_pages;
DROP TABLE IF EXISTS positions;
DROP TABLE IF EXISTS rejected_rows;
DROP TABLE IF EXISTS allocation;
DROP TABLE IF EXISTS extraction_runs;

CREATE TABLE source_pages (
    source_file TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    as_of TEXT,
    text TEXT NOT NULL,
    rows_in_text INTEGER NOT NULL,
    rows_extracted INTEGER NOT NULL,
    PRIMARY KEY (source_file, page_number)
);

CREATE TABLE positions (
    id INTEGER PRIMARY KEY,
    fund_name TEXT NOT NULL,
    fund_key TEXT NOT NULL,
    vintage INTEGER NOT NULL,
    commitment_musd REAL NOT NULL,
    contributed_musd REAL NOT NULL,
    distributed_musd REAL NOT NULL,
    nav_musd REAL NOT NULL,
    tvpi_reported REAL,
    irr_reported_pct REAL,
    sold_secondary INTEGER NOT NULL,
    as_of TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_page INTEGER NOT NULL,
    flags TEXT NOT NULL,
    check_status TEXT NOT NULL CHECK (check_status IN ('ok', 'to_review'))
);

CREATE TABLE rejected_rows (
    source_file TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    row TEXT NOT NULL,
    error TEXT NOT NULL
);

CREATE TABLE allocation (
    as_of TEXT PRIMARY KEY,
    actual_pct REAL NOT NULL,
    target_pct REAL NOT NULL,
    range_low_pct REAL NOT NULL,
    range_high_pct REAL NOT NULL,
    source TEXT NOT NULL
);

CREATE TABLE extraction_runs (
    source_file TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

-- One row per fund: name and vintage from the latest report, first quarter sold.
CREATE VIEW fund_latest AS
WITH ranked AS (
    SELECT fund_key, fund_name, vintage, as_of,
           ROW_NUMBER() OVER (PARTITION BY fund_key ORDER BY as_of DESC, id) AS rn
    FROM positions
)
SELECT r.fund_key,
       r.fund_name,
       r.vintage,
       r.as_of AS latest_as_of,
       (SELECT MIN(p.as_of) FROM positions p
        WHERE p.fund_key = r.fund_key AND p.sold_secondary = 1) AS first_sold_as_of
FROM ranked r
WHERE r.rn = 1;
"""


def create_schema(conn: sqlite3.Connection) -> None:
    """Drop and recreate all tables."""
    conn.executescript(SCHEMA)


def insert_source_page(
    conn: sqlite3.Connection, page: ReportPage, rows_in_text: int, rows_extracted: int
) -> None:
    conn.execute(
        "INSERT INTO source_pages VALUES (?, ?, ?, ?, ?, ?)",
        (
            page.source_file,
            page.page_number,
            page.as_of.isoformat() if page.as_of else None,
            page.text,
            rows_in_text,
            rows_extracted,
        ),
    )


def needs_review(flags: list[str]) -> bool:
    """True if any flag is not informational."""
    return bool(set(flags) - INFORMATIONAL_FLAGS)


def insert_position(
    conn: sqlite3.Connection, position: Position, flags: list[str]
) -> None:
    """Insert one position; check_status is 'to_review' if needs_review(flags)."""
    row = position.model_dump(mode="json")
    row["fund_key"] = fund_key(position.fund_name)
    row["sold_secondary"] = int(position.sold_secondary)
    row["flags"] = json.dumps(flags)
    row["check_status"] = "to_review" if needs_review(flags) else "ok"
    columns = ", ".join(row)
    placeholders = ", ".join(f":{name}" for name in row)
    conn.execute(f"INSERT INTO positions ({columns}) VALUES ({placeholders})", row)


def insert_rejected_row(
    conn: sqlite3.Connection, source_file: str, page_number: int, row: dict, error: str
) -> None:
    conn.execute(
        "INSERT INTO rejected_rows VALUES (?, ?, ?, ?)",
        (source_file, page_number, json.dumps(row), error),
    )


def insert_allocation(conn: sqlite3.Connection, row: dict) -> None:
    """Insert one allocation row (keys match the allocation columns)."""
    conn.execute(
        "INSERT INTO allocation VALUES "
        "(:as_of, :actual_pct, :target_pct, :range_low_pct, :range_high_pct, :source)",
        row,
    )


def insert_extraction_run(
    conn: sqlite3.Connection,
    source_file: str,
    model: str,
    prompt_version: str,
    input_tokens: int,
    output_tokens: int,
    created_at: str,
) -> None:
    conn.execute(
        "INSERT INTO extraction_runs VALUES (?, ?, ?, ?, ?, ?)",
        (source_file, model, prompt_version, input_tokens, output_tokens, created_at),
    )
