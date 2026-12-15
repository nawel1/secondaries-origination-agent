"""Read-only queries behind the agent: ranking and manager history.

SQL values always go through "?" placeholders."""

import json
import sqlite3
from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel, Field

from src.db import latest_lp_reports, latest_report_date, read_scoring_inputs
from src.schemas import FundScore, Mandate
from src.scoring import MIN_NAV_MUSD, latest_allocation, score_funds

ALL_LPS = ("OPERF", "WSIB")  # default LPs everywhere: library, app, command line, batch


def _in(column: str, values: list) -> str:
    """'column IN (?, ?, ...)' with one placeholder per value."""
    return f"{column} IN ({', '.join('?' for _ in values)})"


def _tvpi(row: dict) -> float | None:
    """Computed TVPI, rounded as it is shown; None without paid-in capital."""
    if not row["contributed_musd"]:
        return None
    return round((row["distributed_musd"] + row["nav_musd"]) / row["contributed_musd"], 2)


def _tvpi_fits(row: dict, mandate: Mandate) -> bool:
    """Bounds included. A position without a TVPI never passes a TVPI filter."""
    low, high = mandate.tvpi_min, mandate.tvpi_max
    if low is None and high is None:
        return True
    tvpi = _tvpi(row)
    return tvpi is not None and (low is None or tvpi >= low) and (high is None or tvpi <= high)


def lp_reports(conn: sqlite3.Connection, as_of: date) -> dict[str, date | None]:
    """{LP: date of the report used at as_of}: that date for OPERF, the latest one on or before
    it for another LP, None if there is none (also when the LP has no report at all)."""
    return {**dict.fromkeys(ALL_LPS), "OPERF": as_of, **latest_lp_reports(conn, as_of)}


def _matching_rows(conn: sqlite3.Connection, mandate: Mandate, as_of: date,
                   lp: str = "OPERF", report: date | None = None) -> list[dict]:
    """All positions of one LP's report matching the mandate, largest NAV first.

    report: date of the LP's report (default: as_of). Ages are always counted at as_of.
    Includes sold and small positions: score_funds keeps only the candidates.
    """
    where = ["p.as_of = ?"]
    params: list = [(report or as_of).isoformat()]
    if lp == "OPERF":
        table, vintage = ("positions p JOIN fund_latest fl ON fl.fund_key = p.fund_key",
                          "fl.vintage")
        extra = "p.sold_secondary, p.source_page"
    else:
        table, vintage = "other_lp_funds p", "p.vintage"
        extra = "p.vintage_source, p.source_pages"
        where.append("p.lp = ?")
        params.append(lp)
    # Age as in the score: as_of.year - vintage.
    age_min, age_max = mandate.age_min_years, mandate.age_max_years
    for condition, value in [
        (f"{vintage} >= ?", mandate.vintage_min),
        (f"{vintage} <= ?", mandate.vintage_max),
        (f"{vintage} <= ?", None if age_min is None else as_of.year - age_min),
        (f"{vintage} >= ?", None if age_max is None else as_of.year - age_max),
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
        ("fp.manager", [], mandate.exclude_managers),
    ]:
        if values:
            where.append(_in(column, values))
            params += values
        if excluded:  # only the named values: a "global" fund is kept
            where.append(f"NOT {_in(column, excluded)}")
            params += excluded
    # The funds asked for by name are added to those of the managers asked for.
    if wanted := [(c, v) for c, v in (("fp.manager", mandate.include_managers),
                                      ("p.fund_key", mandate.include_funds)) if v]:
        where.append("(" + " OR ".join(_in(c, v) for c, v in wanted) + ")")
        params += [x for _, v in wanted for x in v]

    rows = conn.execute(
        f"SELECT p.fund_key, p.fund_name, {vintage}, fp.manager, fp.strategy, fp.vehicle_type, "
        "fp.region, fp.is_evergreen, fp.corrected_fields, p.commitment_musd, p.contributed_musd, "
        f"p.distributed_musd, p.nav_musd, p.source_file, {extra} "
        f"FROM {table} "
        "LEFT JOIN fund_profiles fp ON fp.fund_key = p.fund_key "
        f"WHERE {' AND '.join(where)} "
        "ORDER BY p.nav_musd DESC, p.fund_key",
        params,
    ).fetchall()
    return [row for r in rows if _tvpi_fits(row := dict(r), mandate)]


def _with_source_page(row: dict) -> dict:
    """source_pages (JSON list, other LPs) -> source_page: 3, or "2, 3" for a position made of
    several rows of the report."""
    if "source_pages" not in row:
        return row
    pages = json.loads(row["source_pages"])
    return {**{k: v for k, v in row.items() if k != "source_pages"},
            "source_page": pages[0] if len(pages) == 1 else ", ".join(map(str, pages))}


def _round_money(fund: dict) -> dict:
    """Amounts in $M to one decimal, as in the table: the model copies what it is given."""
    return {k: round(v, 1) if k.endswith("_musd") and isinstance(v, float) else v
            for k, v in fund.items()}


def _public_position(row: dict) -> dict:
    """A matching row as returned to the agent, with its computed TVPI."""
    position = {k: v for k, v in row.items() if k != "sold_secondary"}
    if position["is_evergreen"] is not None:
        position["is_evergreen"] = bool(position["is_evergreen"])
    position = _with_source_page(position)
    position["corrected_fields"] = json.loads(position["corrected_fields"] or "[]")
    position["tvpi_computed"] = _tvpi(position)
    return position


def score_positions(
    conn: sqlite3.Connection, mandate: Mandate, as_of: date | None = None, top_n: int = 10,
    lps: Sequence[str] = ALL_LPS,
) -> dict:
    """Rank every candidate of the chosen LPs matching the mandate by sale score; return the best
    top_n. A fund held by two LPs is two positions. "lps" in the result: context of each LP, only
    its name and a null report_date when it has no report yet. The managers of the mandate are
    stored names (resolve_managers), its funds are fund_keys (resolve_funds); manager_candidates
    counts the candidates of each manager, fund_status says what each LP holds of each fund."""
    as_of = as_of or latest_report_date(conn)
    reports = lp_reports(conn, as_of)
    matched = {(lp, r["fund_key"]): r for lp in lps if reports[lp]
               for r in _matching_rows(conn, mandate, as_of, lp, reports[lp])}
    # Score the whole report: a successor fund may lie outside the mandate filters.
    scores = [(lp, s) for lp, s in score_lps(conn, as_of, lps) if (lp, s.fund_key) in matched]
    candidates = {(lp, s.fund_key) for lp, s in scores}
    return {
        "as_of": as_of.isoformat(),
        "lps": [_lp_context(conn, lp, as_of, reports[lp], sum(x == lp for x, _ in scores))
                for lp in lps],
        "total_matched": len(matched),
        "total_candidates": len(scores),
        **({"manager_candidates": {m: sum(matched[lp, s.fund_key]["manager"] == m
                                          for lp, s in scores)
                                   for m in mandate.include_managers}}
           if mandate.include_managers else {}),
        **({"fund_status": {key: {lp: _fund_status(conn, key, lp, reports[lp],
                                                   (lp, key) in candidates) for lp in lps}
                            for key in mandate.include_funds}} if mandate.include_funds else {}),
        "funds": [_round_money({"lp": lp, **s.model_dump(),
                                **_public_position(matched[lp, s.fund_key])})
                  for lp, s in scores[:top_n]],
    }


def _fund_status(conn: sqlite3.Connection, key: str, lp: str, report: date | None,
                 is_candidate: bool) -> str:
    """Why a fund asked for by name is in the ranking of one LP, or not."""
    if is_candidate:
        return "candidate"
    if report is None:
        return "no report yet"
    if lp == "OPERF":
        row = conn.execute("SELECT nav_musd, sold_secondary FROM positions WHERE fund_key = ? "
                           "AND as_of = ?", (key, report.isoformat())).fetchone()
    else:
        row = conn.execute("SELECT nav_musd, 0 FROM other_lp_funds WHERE fund_key = ? AND lp = ? "
                           "AND as_of = ?", (key, lp, report.isoformat())).fetchone()
    if row is None:
        return "not held"
    nav, sold = row
    if sold:
        return "marked sold"
    if nav < MIN_NAV_MUSD:
        return f"NAV below ${MIN_NAV_MUSD:g}M"
    return "ruled out by another criterion"


def _lp_context(conn: sqlite3.Connection, lp: str, as_of: date, report: date | None,
                n_candidates: int) -> dict:
    if report is None:
        return {"lp": lp, "report_date": None}
    allocation = latest_allocation(read_scoring_inputs(conn, as_of, lp)[2], as_of)
    return {"lp": lp, "report_date": report.isoformat(), "candidates": n_candidates,
            "pe_allocation_pct": allocation["actual_pct"],
            "pe_target_pct": allocation["target_pct"], "pe_target_note": allocation["note"]}


def score_lps(conn: sqlite3.Connection, as_of: date,
              lps: Sequence[str] | None = None) -> list[tuple[str, FundScore]]:
    """(LP, score) of every candidate of the chosen LPs (default: all), best first.

    Each LP is scored on its own portfolio (its successor funds); the allocation is not part of
    the score. An LP without a report on or before as_of is left out.
    """
    reports = lp_reports(conn, as_of)
    scores = [(lp, s) for lp in (reports if lps is None else lps) if reports[lp]
              for s in score_funds(as_of, *read_scoring_inputs(conn, as_of, lp)[:2])]
    return sorted(scores, key=lambda x: (-x[1].score, -x[1].nav_musd, x[1].fund_key, x[0]))


def _other_lp_history(conn: sqlite3.Connection, manager: str, lp: str, report: date
                      ) -> list[dict]:
    """Funds of a manager in one report of another LP, as in get_manager_history."""
    rows = conn.execute(
        "SELECT o.lp, o.fund_key, o.fund_name, fp.series, fp.series_number, o.vintage, "
        "o.vintage_source, o.nav_musd AS latest_nav_musd, o.as_of AS latest_as_of, "
        "o.source_file, o.source_pages "
        "FROM other_lp_funds o JOIN fund_profiles fp ON fp.fund_key = o.fund_key "
        "WHERE fp.manager = ? COLLATE NOCASE AND o.lp = ? AND o.as_of = ? "
        "ORDER BY o.vintage IS NULL, o.vintage, o.fund_key",
        (manager, lp, report.isoformat()),
    )
    return [_with_source_page(dict(r)) for r in rows]


def get_manager_history(conn: sqlite3.Connection, manager: str,
                        lps: Sequence[str] = ALL_LPS, as_of: date | None = None) -> dict:
    """All funds of a manager (case-insensitive) held by the chosen LPs, oldest vintage first
    for each LP. Only reports dated as_of (default: the latest) or earlier are read.

    source_file and source_page locate the latest row of each fund (latest_nav_musd).
    If none match, similar_managers lists up to 5 managers whose name contains the
    first word of the requested name.
    """
    manager = manager.strip()
    as_of = as_of or latest_report_date(conn)
    until = as_of.isoformat()
    rows = conn.execute(
        "SELECT p.fund_key, p.fund_name, fp.series, fp.series_number, p.vintage, "
        "p.nav_musd AS latest_nav_musd, p.as_of AS latest_as_of, "
        "(SELECT MIN(s.as_of) FROM positions s WHERE s.fund_key = p.fund_key "
        " AND s.sold_secondary = 1 AND s.as_of <= ?) AS first_sold_as_of, "
        "p.source_file, p.source_page "
        "FROM fund_profiles fp JOIN positions p ON p.id = "
        "(SELECT id FROM positions WHERE fund_key = fp.fund_key AND as_of <= ? "
        " ORDER BY as_of DESC, id LIMIT 1) "
        "WHERE fp.manager = ? COLLATE NOCASE "
        "ORDER BY p.vintage, p.fund_key",
        (until, until, manager),
    ).fetchall() if "OPERF" in lps else []
    funds = [{"lp": "OPERF", **dict(r)} for r in rows]
    reports = lp_reports(conn, as_of)
    others = {lp: reports[lp] for lp in lps if lp != "OPERF" and reports[lp]}
    for lp, report in others.items():
        funds += _other_lp_history(conn, manager, lp, report)
    similar: list[str] = []
    if not funds and manager.split():
        word = manager.split()[0]
        # Escape LIKE wildcards so "%" or "_" in the name match literally.
        escaped = word.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        similar = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT fp.manager FROM fund_profiles fp "
                "WHERE fp.manager LIKE ? ESCAPE '!' AND ("
                "(? AND fp.fund_key IN (SELECT fund_key FROM positions WHERE as_of <= ?)) "
                "OR fp.fund_key IN (SELECT fund_key FROM other_lp_funds "
                f"WHERE as_of <= ? AND {_in('lp', list(others))})) "
                "ORDER BY fp.manager LIMIT 5",
                (f"%{escaped}%", "OPERF" in lps, until, until, *others),
            )
        ]
    return {"manager": manager, "funds": [_round_money(f) for f in funds],
            "similar_managers": similar}


class ManagerHistoryInput(BaseModel):
    manager: str = Field(min_length=1, description="Manager name, e.g. 'Advent International'.")


# The only tool given to the model.
MANAGER_HISTORY_TOOL = {
    "name": "get_manager_history",
    "description": (
        "All funds of one manager held by the LPs of the ranking, one row per LP and fund, by "
        "vintage, with latest NAV, the source file and page of that latest row, and for OPERF "
        "the first quarter a fund was reported sold. If no fund matches, funds is empty and "
        "similar_managers suggests close manager names."
    ),
    "input_schema": ManagerHistoryInput.model_json_schema(),
}
