"""Read-only tools for the agent. SQL values always go through "?" placeholders."""

import json
import sqlite3
from datetime import date

from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

from src.db import latest_report_date, read_scoring_inputs
from src.schemas import FundScore, Mandate
from src.scoring import is_candidate, score_funds


def _in(column: str, values: list) -> str:
    """'column IN (?, ?, ...)' with one placeholder per value."""
    return f"{column} IN ({', '.join('?' for _ in values)})"


# Input models


class SearchPositionsInput(BaseModel):
    mandate: Mandate = Field(description="Buyer criteria. Empty lists and nulls mean no filter.")
    as_of: date | None = Field(None, description="Report date (YYYY-MM-DD). Default: latest report.")
    limit: int = Field(50, ge=1, le=200, description="Maximum number of positions returned.")


class ScorePositionsInput(BaseModel):
    fund_keys: list[str] = Field(min_length=1, description="fund_key values from search_positions.")
    as_of: date | None = Field(None, description="Report date (YYYY-MM-DD). Default: latest report.")


class ManagerHistoryInput(BaseModel):
    manager: str = Field(min_length=1, description="Manager name, e.g. 'Advent International'.")


class SourcePageInput(BaseModel):
    source_file: str = Field(min_length=1, description="Source PDF file name, e.g. 'operf_pe_2026Q2.pdf'.")
    page_number: int = Field(ge=1, description="Page number in the PDF, starting at 1.")


# Tools


def search_positions(
    conn: sqlite3.Connection, mandate: Mandate, as_of: date | None = None, limit: int = 50
) -> dict:
    """Candidate positions (scoring.is_candidate) of one report matching the mandate,
    largest NAV first."""
    as_of = as_of or latest_report_date(conn)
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
    rows = [dict(r) for r in rows if is_candidate(r)]

    positions = []
    for position in rows[:limit]:
        del position["sold_secondary"]
        if position["is_evergreen"] is not None:
            position["is_evergreen"] = bool(position["is_evergreen"])
        position["corrected_fields"] = json.loads(position["corrected_fields"] or "[]")
        contributed = position["contributed_musd"]
        position["tvpi_computed"] = (
            round((position["distributed_musd"] + position["nav_musd"]) / contributed, 2)
            if contributed
            else None
        )
        positions.append(position)
    return {
        "as_of": as_of.isoformat(),
        "total": len(rows),
        "truncated": len(rows) > limit,
        "positions": positions,
    }


def score_positions(
    conn: sqlite3.Connection, fund_keys: list[str], as_of: date | None = None
) -> list[FundScore]:
    """Sale scores of the requested candidate funds, best first."""
    as_of = as_of or latest_report_date(conn)
    scores = score_funds(as_of, *read_scoring_inputs(conn, as_of))
    by_key = {s.fund_key: s for s in scores}
    missing = sorted(set(fund_keys) - set(by_key))
    if missing:
        raise ValueError(f"not candidates at {as_of}: {missing}")
    wanted = set(fund_keys)
    return [s for s in scores if s.fund_key in wanted]


def get_manager_history(conn: sqlite3.Connection, manager: str) -> dict:
    """All funds of a manager (case-insensitive), oldest vintage first.

    If none match, similar_managers lists up to 5 managers whose name contains the
    first word of the requested name.
    """
    manager = manager.strip()
    rows = conn.execute(
        "SELECT fl.fund_key, fl.fund_name, fp.series, fp.series_number, fl.vintage, "
        "(SELECT p.nav_musd FROM positions p WHERE p.fund_key = fl.fund_key "
        " AND p.as_of = fl.latest_as_of ORDER BY p.id LIMIT 1) AS latest_nav_musd, "
        "fl.latest_as_of, fl.first_sold_as_of "
        "FROM fund_profiles fp JOIN fund_latest fl ON fl.fund_key = fp.fund_key "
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
        ("Rule-based sale score (0 to 1) of candidate funds, with its signals and reasons. "
        "Higher means more likely to be sold."),
    ),
    "get_manager_history": (
        ManagerHistoryInput,
        get_manager_history,
        ("All funds of one manager in the OPERF portfolio, by vintage, with latest NAV and "
        "the first quarter a fund was reported sold. If no fund matches, funds is empty and "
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
