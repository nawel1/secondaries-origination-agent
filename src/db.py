"""SQLite storage: schema and small insert helpers."""

import json
import sqlite3
from datetime import date
from pathlib import Path

from src.managers import fund_key
from src.schemas import FundProfile, Position, ReportPage

# Flags kept for information only: they do not send a position to review.
INFORMATIONAL_FLAGS = {"contributed_above_commitment"}

SCHEMA = """
DROP VIEW IF EXISTS fund_latest;
DROP TABLE IF EXISTS source_pages;
DROP TABLE IF EXISTS positions;
DROP TABLE IF EXISTS rejected_rows;
DROP TABLE IF EXISTS allocation;
DROP TABLE IF EXISTS extraction_runs;
DROP TABLE IF EXISTS fund_profiles;
DROP TABLE IF EXISTS other_lp_positions;
DROP TABLE IF EXISTS fund_matches;
DROP TABLE IF EXISTS other_lp_funds;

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

-- Positions of other LPs (WSIB), kept apart from OPERF's. They are ranked once added up by
-- fund in other_lp_funds.
CREATE TABLE other_lp_positions (
    id INTEGER PRIMARY KEY,
    lp TEXT NOT NULL,
    fund_name TEXT NOT NULL,
    initial_investment_date TEXT,
    section TEXT,
    commitment_musd REAL NOT NULL,
    contributed_musd REAL NOT NULL,
    unfunded_musd REAL,
    distributed_musd REAL NOT NULL,
    nav_musd REAL NOT NULL,
    tvpi_reported REAL,
    irr_reported_pct REAL,
    note TEXT,
    as_of TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_page INTEGER NOT NULL,
    UNIQUE (lp, as_of, fund_name)
);

-- OPERF fund of each fund of another LP. fund_key is null when OPERF does not hold it;
-- a fund still to be matched has no row.
CREATE TABLE fund_matches (
    lp TEXT NOT NULL,
    fund_name TEXT NOT NULL,
    fund_key TEXT,
    match_type TEXT CHECK (match_type IN ('same', 'parallel_vehicle')),
    confidence TEXT,
    method TEXT NOT NULL CHECK (method IN ('code', 'claude', 'manual')),
    reason TEXT,
    PRIMARY KEY (lp, fund_name),
    CHECK ((fund_key IS NULL) = (match_type IS NULL))
);

-- One row per fund of another LP and report: its other_lp_positions rows added up
-- (src/other_lp.py). fund_key is the OPERF one when OPERF holds the fund too.
CREATE TABLE other_lp_funds (
    lp TEXT NOT NULL,
    as_of TEXT NOT NULL,
    fund_key TEXT NOT NULL,
    fund_name TEXT NOT NULL,
    section TEXT,
    vintage INTEGER,
    vintage_source TEXT CHECK (vintage_source IN ('operf', 'first_investment')),
    held_by_operf INTEGER NOT NULL,
    parallel INTEGER NOT NULL,
    commitment_musd REAL NOT NULL,
    contributed_musd REAL NOT NULL,
    distributed_musd REAL NOT NULL,
    nav_musd REAL NOT NULL,
    n_rows INTEGER NOT NULL,
    source_file TEXT NOT NULL,
    source_pages TEXT NOT NULL,
    PRIMARY KEY (lp, as_of, fund_key),
    CHECK ((vintage IS NULL) = (vintage_source IS NULL))
);

CREATE TABLE rejected_rows (
    source_file TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    row TEXT NOT NULL,
    error TEXT NOT NULL
);

-- target_source: document of the target when it is not in source. note: shown with the figures.
CREATE TABLE allocation (
    lp TEXT NOT NULL,
    as_of TEXT NOT NULL,
    actual_pct REAL NOT NULL,
    target_pct REAL NOT NULL,
    range_low_pct REAL NOT NULL,
    range_high_pct REAL NOT NULL,
    source TEXT NOT NULL,
    target_source TEXT,
    note TEXT,
    PRIMARY KEY (lp, as_of)
);

CREATE TABLE extraction_runs (
    source_file TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

-- Classification of each fund (joins positions and fund_latest on fund_key).
CREATE TABLE fund_profiles (
    fund_key TEXT PRIMARY KEY,
    manager TEXT NOT NULL,
    series TEXT NOT NULL,
    series_number INTEGER,
    strategy TEXT NOT NULL,
    vehicle_type TEXT NOT NULL,
    region TEXT NOT NULL,
    is_evergreen INTEGER NOT NULL,
    confidence TEXT NOT NULL,
    corrected_fields TEXT NOT NULL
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


def insert_other_lp_position(conn: sqlite3.Connection, position: Position) -> None:
    """Insert one position of another LP than OPERF."""
    if position.lp == "OPERF":
        raise ValueError("OPERF positions go to the positions table")
    row = position.model_dump(mode="json", exclude={"vintage", "sold_secondary"})
    columns = ", ".join(row)
    placeholders = ", ".join(f":{name}" for name in row)
    conn.execute(f"INSERT INTO other_lp_positions ({columns}) VALUES ({placeholders})", row)


def insert_fund_match(conn: sqlite3.Connection, row: dict) -> None:
    conn.execute(
        "INSERT INTO fund_matches VALUES "
        "(:lp, :fund_name, :fund_key, :match_type, :confidence, :method, :reason)",
        row,
    )


def insert_position(
    conn: sqlite3.Connection, position: Position, flags: list[str]
) -> None:
    """Insert one OPERF position; check_status is 'to_review' if needs_review(flags)."""
    if position.lp != "OPERF":  # everything in this table can be ranked
        raise ValueError(f"{position.lp} positions go to other_lp_positions")
    row = position.model_dump(mode="json", exclude={
        "lp", "initial_investment_date", "section", "unfunded_musd", "note"})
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
    """Insert one allocation row (keys match the allocation columns); OPERF if no lp."""
    conn.execute(
        "INSERT INTO allocation VALUES (:lp, :as_of, :actual_pct, :target_pct, :range_low_pct, "
        ":range_high_pct, :source, :target_source, :note)",
        {"lp": "OPERF", "target_source": None, "note": None, **row},
    )


def insert_other_lp_fund(conn: sqlite3.Connection, row: dict) -> None:
    columns = ", ".join(row)
    placeholders = ", ".join(f":{name}" for name in row)
    conn.execute(f"INSERT INTO other_lp_funds ({columns}) VALUES ({placeholders})", row)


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


def insert_fund_profile(
    conn: sqlite3.Connection, profile: FundProfile, corrected_fields: list[str]
) -> None:
    """Insert one fund profile; corrected_fields is stored as a JSON list."""
    row = profile.model_dump()
    row["is_evergreen"] = int(profile.is_evergreen)
    row["corrected_fields"] = json.dumps(corrected_fields)
    columns = ", ".join(row)
    placeholders = ", ".join(f":{name}" for name in row)
    conn.execute(f"INSERT INTO fund_profiles ({columns}) VALUES ({placeholders})", row)


def latest_report_date(conn: sqlite3.Connection) -> date:
    return date.fromisoformat(conn.execute("SELECT MAX(as_of) FROM positions").fetchone()[0])


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    """Rows readable by column name, without changing the caller's connection."""
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(sql, params).fetchall()


def report_dates(conn: sqlite3.Connection) -> list[date]:
    """Distinct report dates, newest first."""
    rows = conn.execute("SELECT DISTINCT as_of FROM positions ORDER BY as_of DESC")
    return [date.fromisoformat(r[0]) for r in rows]


def read_scoring_inputs(
    conn: sqlite3.Connection, as_of: date, lp: str = "OPERF"
) -> tuple[list[dict], dict[str, FundProfile], list[dict]]:
    """Positions of one LP, fund profiles by fund_key, allocation rows of that LP.

    OPERF: its report at as_of. Another LP: its latest report on or before as_of; a vintage can
    be null (nothing invested yet).
    """
    positions = [
        {**{k: f[k] for k in ("fund_key", "fund_name", "vintage", "nav_musd")},
         "sold_secondary": False}  # no marker in these reports: a sold fund has no NAV left
        for f in read_other_lp_funds(conn, as_of) if f["lp"] == lp
    ] if lp != "OPERF" else [
        {**dict(r), "sold_secondary": bool(r["sold_secondary"])}
        for r in _rows(conn,
            "SELECT fund_key, fund_name, vintage, nav_musd, sold_secondary "
            "FROM positions WHERE as_of = ?",
            (as_of.isoformat(),),
        )
    ]
    profiles = {}
    for r in _rows(conn, "SELECT * FROM fund_profiles"):
        data = {k: r[k] for k in FundProfile.model_fields}
        profiles[r["fund_key"]] = FundProfile(**{**data, "is_evergreen": bool(r["is_evergreen"])})
    allocation = [
        {**dict(r), "as_of": date.fromisoformat(r["as_of"])}
        for r in _rows(conn,
            "SELECT as_of, actual_pct, target_pct, range_high_pct, note FROM allocation "
            "WHERE lp = ?", (lp,)
        )
    ]
    return positions, profiles, allocation


def latest_lp_reports(conn: sqlite3.Connection, as_of: date) -> dict[str, date | None]:
    """{other LP: date of its latest report on or before as_of}; None if all are later."""
    rows = conn.execute(
        "SELECT lp, MAX(CASE WHEN as_of <= ? THEN as_of END) FROM other_lp_positions "
        "GROUP BY lp ORDER BY lp",
        (as_of.isoformat(),),
    )
    return {lp: date.fromisoformat(report) if report else None for lp, report in rows}


def read_other_lp_funds(conn: sqlite3.Connection, as_of: date) -> list[dict]:
    """Funds of the other LPs, each LP from its latest report on or before as_of."""
    funds = []
    for lp, report in latest_lp_reports(conn, as_of).items():
        rows = _rows(conn,
            "SELECT * FROM other_lp_funds WHERE lp = ? AND as_of = ? ORDER BY fund_key",
            (lp, report.isoformat() if report else None),
        )
        funds += [{**dict(r), "source_pages": json.loads(r["source_pages"])} for r in rows]
    return funds


def read_holdings(conn: sqlite3.Connection, as_of: date) -> list[dict]:
    """What each LP holds: OPERF at as_of, another LP from its latest report dated as_of or
    earlier.

    One item per LP: {"lp", "as_of", "unmatched", "funds"}. as_of is None when every report is
    later. unmatched counts the funds with no row in fund_matches. funds: {OPERF fund_key:
    {"nav_musd", "parallel", "positions"}}, with the NAV of all its rows added up and only if
    it is positive; parallel is True if any row is a parallel vehicle. sold: {fund_key: first
    report that marked it sold}, for the funds OPERF no longer holds (WSIB marks no sale).
    """
    operf = {
        r["fund_key"]: {"nav_musd": r["nav_musd"], "parallel": False, "positions": [
            {k: r[k] for k in ("fund_name", "source_file", "source_page")}]}
        for r in _rows(conn, "SELECT * FROM positions WHERE as_of = ? AND nav_musd > 0 "
                              "AND sold_secondary = 0", (as_of.isoformat(),))}
    sold = {
        r[0]: date.fromisoformat(r[1])
        for r in _rows(conn, "SELECT fund_key, MIN(as_of) FROM positions WHERE sold_secondary = 1 "
                              "AND as_of <= ? GROUP BY fund_key", (as_of.isoformat(),))
        if r[0] not in operf}
    holdings = [{"lp": "OPERF", "as_of": as_of, "unmatched": 0, "funds": operf, "sold": sold}]
    for lp, report in latest_lp_reports(conn, as_of).items():
        rows = _rows(conn,
            "SELECT o.fund_name, o.nav_musd, o.source_file, o.source_page, "
            "m.fund_key, m.match_type, m.method "
            "FROM other_lp_positions o "
            "LEFT JOIN fund_matches m ON m.lp = o.lp AND m.fund_name = o.fund_name "
            "WHERE o.lp = ? AND o.as_of = ? ORDER BY o.id",
            (lp, report.isoformat() if report else None),
        )
        funds: dict[str, dict] = {}
        for r in rows:
            if r["fund_key"] is None:
                continue
            fund = funds.setdefault(
                r["fund_key"], {"nav_musd": 0.0, "parallel": False, "positions": []})
            fund["nav_musd"] += r["nav_musd"]
            fund["parallel"] |= r["match_type"] == "parallel_vehicle"
            fund["positions"].append(
                {k: r[k] for k in ("fund_name", "source_file", "source_page")})
        holdings.append({
            "lp": lp,
            "as_of": report,
            "unmatched": sum(r["method"] is None for r in rows),
            "funds": {k: f for k, f in funds.items() if f["nav_musd"] > 0},
            "sold": {},
        })
    return holdings


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    """Open an existing database read-only; rows are sqlite3.Row."""
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn
