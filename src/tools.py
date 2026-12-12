"""Read-only tools for the agent. SQL values always go through "?" placeholders."""

import json
import sqlite3
from datetime import date

from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

from src.db import latest_report_date, read_scoring_inputs
from src.schemas import Mandate
from src.scoring import is_candidate, score_funds


def _in(column: str, values: list) -> str:
    """'column IN (?, ?, ...)' with one placeholder per value."""
    return f"{column} IN ({', '.join('?' for _ in values)})"


# Input models


class PositionFilter(BaseModel):
    """Filters shared by search_positions and score_positions."""

    mandate: Mandate = Field(description="Buyer criteria. Empty lists and nulls mean no filter.")
    as_of: date | None = Field(None, description="Report date (YYYY-MM-DD). Default: latest report.")


class SearchPositionsInput(PositionFilter):
    limit: int = Field(50, ge=1, le=200, description="Maximum number of positions returned.")


class ScorePositionsInput(PositionFilter):
    top_n: int = Field(10, ge=1, le=50, description="Number of best-scored funds returned.")


class ManagerHistoryInput(BaseModel):
    manager: str = Field(min_length=1, description="Manager name, e.g. 'Advent International'.")


class SourcePageInput(BaseModel):
    source_file: str = Field(min_length=1, description="Source PDF file name, e.g. 'operf_pe_2026Q2.pdf'.")
    page_number: int = Field(ge=1, description="Page number in the PDF, starting at 1.")


# Tools


def _matching_rows(conn: sqlite3.Connection, mandate: Mandate, as_of: date) -> list[dict]:
    """All positions of one report matching the mandate, largest NAV first.

    Includes sold and small positions: callers apply is_candidate.
    """
    where = ["p.as_of = ?"]
    params: list = [as_of.isoformat()]
    # Age as in the score: as_of.year - vintage.
    age_min, age_max = mandate.age_min_years, mandate.age_max_years
    for condition, value in [
        ("fl.vintage >= ?", mandate.vintage_min),
        ("fl.vintage <= ?", mandate.vintage_max),
        ("fl.vintage <= ?", None if age_min is None else as_of.year - age_min),
        ("fl.vintage >= ?", None if age_max is None else as_of.year - age_max),
        ("p.nav_musd >= ?", mandate.nav_min_musd),
        ("p.nav_musd <= ?", mandate.nav_max_musd),
    ]:
        if value is not None:
            where.append(condition)
            params.append(value)
    for column, values in [
        ("fp.strategy", mandate.strategies),
        ("fp.vehicle_type", mandate.vehicle_types),
        ("fp.region", mandate.regions),
    ]:
        if values:
            where.append(_in(column, values))
            params += values

    rows = conn.execute(
        "SELECT p.fund_key, p.fund_name, fl.vintage, fp.manager, fp.strategy, fp.vehicle_type, "
        "fp.region, fp.is_evergreen, fp.corrected_fields, p.commitment_musd, p.contributed_musd, "
        "p.distributed_musd, p.nav_musd, p.sold_secondary, p.source_file, p.source_page "
        "FROM positions p "
        "JOIN fund_latest fl ON fl.fund_key = p.fund_key "
        "LEFT JOIN fund_profiles fp ON fp.fund_key = p.fund_key "
        f"WHERE {' AND '.join(where)} "
        "ORDER BY p.nav_musd DESC, p.fund_key",
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def _public_position(row: dict) -> dict:
    """A matching row as returned to the agent, with its computed TVPI."""
    position = {k: v for k, v in row.items() if k != "sold_secondary"}
    if position["is_evergreen"] is not None:
        position["is_evergreen"] = bool(position["is_evergreen"])
    position["corrected_fields"] = json.loads(position["corrected_fields"] or "[]")
    contributed = position["contributed_musd"]
    position["tvpi_computed"] = (
        round((position["distributed_musd"] + position["nav_musd"]) / contributed, 2)
        if contributed
        else None
    )
    return position


def search_positions(
    conn: sqlite3.Connection, mandate: Mandate, as_of: date | None = None, limit: int = 50
) -> dict:
    """Candidate positions (scoring.is_candidate) of one report matching the mandate,
    largest NAV first."""
    as_of = as_of or latest_report_date(conn)
    rows = [r for r in _matching_rows(conn, mandate, as_of) if is_candidate(r)]
    return {
        "as_of": as_of.isoformat(),
        "total": len(rows),
        "truncated": len(rows) > limit,
        "positions": [_public_position(r) for r in rows[:limit]],
    }


def score_positions(
    conn: sqlite3.Connection, mandate: Mandate, as_of: date | None = None, top_n: int = 10
) -> dict:
    """Rank every candidate matching the mandate by sale score; return the best top_n."""
    as_of = as_of or latest_report_date(conn)
    matched = {r["fund_key"]: r for r in _matching_rows(conn, mandate, as_of)}
    # Score the whole report: a successor fund may lie outside the mandate filters.
    scores = [s for s in score_funds(as_of, *read_scoring_inputs(conn, as_of))
              if s.fund_key in matched]
    return {
        "as_of": as_of.isoformat(),
        "total_matched": len(matched),
        "total_candidates": len(scores),
        "funds": [{**s.model_dump(), **_public_position(matched[s.fund_key])}
                  for s in scores[:top_n]],
    }


def get_manager_history(conn: sqlite3.Connection, manager: str) -> dict:
    """All funds of a manager (case-insensitive), oldest vintage first.

    source_file and source_page locate the latest row of each fund (latest_nav_musd).
    If none match, similar_managers lists up to 5 managers whose name contains the
    first word of the requested name.
    """
    manager = manager.strip()
    rows = conn.execute(
        "SELECT fl.fund_key, fl.fund_name, fp.series, fp.series_number, fl.vintage, "
        "p.nav_musd AS latest_nav_musd, fl.latest_as_of, fl.first_sold_as_of, "
        "p.source_file, p.source_page "
        "FROM fund_profiles fp JOIN fund_latest fl ON fl.fund_key = fp.fund_key "
        "JOIN positions p ON p.id = (SELECT id FROM positions WHERE fund_key = fl.fund_key "
        " AND as_of = fl.latest_as_of ORDER BY id LIMIT 1) "
        "WHERE fp.manager = ? COLLATE NOCASE "
        "ORDER BY fl.vintage, fl.fund_key",
        (manager,),
    ).fetchall()
    similar: list[str] = []
    if not rows and manager.split():
        word = manager.split()[0]
        # Escape LIKE wildcards so "%" or "_" in the name match literally.
        escaped = word.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        similar = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT manager FROM fund_profiles "
                "WHERE manager LIKE ? ESCAPE '!' ORDER BY manager LIMIT 5",
                (f"%{escaped}%",),
            )
        ]
    return {"manager": manager, "funds": [dict(r) for r in rows], "similar_managers": similar}


def get_source_page(conn: sqlite3.Connection, source_file: str, page_number: int) -> dict:
    """Raw text of one report page."""
    row = conn.execute(
        "SELECT source_file, page_number, as_of, text FROM source_pages "
        "WHERE source_file = ? AND page_number = ?",
        (source_file, page_number),
    ).fetchone()
    if row is None:
        raise ValueError(f"page not found: {source_file} p.{page_number}")
    return dict(row)


# Registry

_TOOLS = {
    "search_positions": (
        SearchPositionsInput,
        search_positions,
        ("Find candidate positions (NAV >= 1 $M, not sold) in one OPERF report that match a "
        "buyer mandate. Returns amounts in $M, a TVPI computed from the amounts, and the "
        "source file and page of each row."),
    ),
    "score_positions": (
        ScorePositionsInput,
        score_positions,
        ("Rank every candidate position (NAV >= 1 $M, not sold) that matches a buyer mandate by "
        "rule-based sale score (0 to 1, higher means more likely to be sold) and return the best "
        "top_n, with signals, reasons, fund details, and source file and page. total_matched "
        "counts the positions matching the mandate, total_candidates those that were ranked."),
    ),
    "get_manager_history": (
        ManagerHistoryInput,
        get_manager_history,
        ("All funds of one manager in the OPERF portfolio, by vintage, with latest NAV, "
        "the source file and page of that latest row, and the first quarter a fund was "
        "reported sold. If no fund matches, funds is empty and "
        "similar_managers suggests close manager names."),
    ),
    "get_source_page": (
        SourcePageInput,
        get_source_page,
        "Raw text of one page of a source report, to quote or check a figure.",
    ),
}

TOOLS = [
    {"name": name, "description": description, "input_schema": model.model_json_schema()}
    for name, (model, _, description) in _TOOLS.items()
]


def run_tool(conn: sqlite3.Connection, name: str, tool_input: dict) -> object:
    """Validate tool_input, run the tool, return a JSON-serializable result."""
    if name not in _TOOLS:
        raise ValueError(f"unknown tool: {name!r}")
    model, function, _ = _TOOLS[name]
    args = model.model_validate(tool_input)
    return to_jsonable_python(function(conn, **dict(args)))
