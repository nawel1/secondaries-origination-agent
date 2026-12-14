"""Read-only queries behind the agent: ranking and manager history. SQL values always go through "?" placeholders."""

import json
import sqlite3
from datetime import date

from pydantic import BaseModel, Field

from src.db import latest_lp_reports, latest_report_date, read_scoring_inputs
from src.schemas import FundScore, Mandate
from src.scoring import score_funds


def _in(column: str, values: list) -> str:
    """'column IN (?, ?, ...)' with one placeholder per value."""
    return f"{column} IN ({', '.join('?' for _ in values)})"


def _matching_rows(conn: sqlite3.Connection, mandate: Mandate, as_of: date) -> list[dict]:
    """All positions of one report matching the mandate, largest NAV first.

    Includes sold and small positions: score_funds keeps only the candidates.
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
    for column, values, excluded in [
        ("fp.strategy", mandate.strategies, mandate.exclude_strategies),
        ("fp.vehicle_type", mandate.vehicle_types, mandate.exclude_vehicle_types),
        ("fp.region", mandate.regions, mandate.exclude_regions),
    ]:
        if values:
            where.append(_in(column, values))
            params += values
        if excluded:  # only the named values: a "global" fund is kept
            where.append(f"NOT {_in(column, excluded)}")
            params += excluded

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


def score_lps(conn: sqlite3.Connection, as_of: date) -> list[tuple[str, FundScore]]:
    """(LP, score) of every candidate of every LP, best first.

    Each LP is scored on its own: its allocation, its successor funds. Another LP than OPERF is
    left out when all its reports are later than as_of. Not used by the agent yet.
    """
    lps = ["OPERF", *(lp for lp, report in latest_lp_reports(conn, as_of).items() if report)]
    scores = [(lp, s) for lp in lps
              for s in score_funds(as_of, *read_scoring_inputs(conn, as_of, lp))]
    return sorted(scores, key=lambda x: (-x[1].score, -x[1].nav_musd, x[1].fund_key, x[0]))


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
                "SELECT DISTINCT fp.manager FROM fund_profiles fp "
                "JOIN fund_latest fl ON fl.fund_key = fp.fund_key "  # OPERF funds only
                "WHERE fp.manager LIKE ? ESCAPE '!' ORDER BY fp.manager LIMIT 5",
                (f"%{escaped}%",),
            )
        ]
    return {"manager": manager, "funds": [dict(r) for r in rows], "similar_managers": similar}


class ManagerHistoryInput(BaseModel):
    manager: str = Field(min_length=1, description="Manager name, e.g. 'Advent International'.")


# The only tool given to the model.
MANAGER_HISTORY_TOOL = {
    "name": "get_manager_history",
    "description": (
        "All funds of one manager in the OPERF portfolio, by vintage, with latest NAV, "
        "the source file and page of that latest row, and the first quarter a fund was "
        "reported sold. If no fund matches, funds is empty and "
        "similar_managers suggests close manager names."
    ),
    "input_schema": ManagerHistoryInput.model_json_schema(),
}
