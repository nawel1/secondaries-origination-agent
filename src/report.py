"""Views of a saved agent run, built only from its trace (never from the answer text)."""

import html

from src.agent import AgentRun
from src.schemas import Mandate

POSITION_FIELDS = ["manager", "vintage", "nav_musd", "tvpi_computed", "source_file", "source_page"]


def criteria(mandate: Mandate | None) -> tuple[list[str], list[str]]:
    """(criteria applied by the search, criteria that could not be applied)."""
    if mandate is None:
        return [], []
    applied = []
    for label, value in [
        ("Vintage from", mandate.vintage_min),
        ("Vintage up to", mandate.vintage_max),
        ("Age at least (years)", mandate.age_min_years),
        ("Age at most (years)", mandate.age_max_years),
        ("NAV at least ($M)", mandate.nav_min_musd),
        ("NAV at most ($M)", mandate.nav_max_musd),
    ]:
        if value is not None:
            applied.append(f"{label}: {value}")
    for label, values in [
        ("Strategies", mandate.strategies),
        ("Vehicle types", mandate.vehicle_types),
        ("Regions", mandate.regions),
    ]:
        if values:
            applied.append(f"{label}: {', '.join(values)}")
    return applied, list(mandate.unsupported_criteria)


def corrected_label(fields: list[str]) -> str:
    """Tooltip / marker text for a fund whose profile was corrected by hand."""
    return f"{', '.join(fields)} corrected by hand"


BADGE_STYLE = (
    "font-size:0.75em; padding:1px 6px; border-radius:8px; background:#fde68a; color:#78350f"
)


def fund_name_html(fund_name: str, corrected_fields: list[str]) -> str:
    """Fund name as HTML, with a "corrected" badge whose tooltip lists the fields.

    Every inserted value is escaped: fund names come from PDFs.
    """
    name = html.escape(fund_name)
    if not corrected_fields:
        return name
    tip = html.escape(corrected_label(corrected_fields))
    return f'{name} <span title="{tip}" style="{BADGE_STYLE}">corrected</span>'


def ranked_table(run: AgentRun) -> list[dict]:
    """Ranked funds of the run, from its last successful score_positions result.

    Empty if the run has no successful score_positions step.
    """
    outputs = [s.output for s in run.steps if s.name == "score_positions" and s.error is None]
    if outputs and isinstance(outputs[-1], dict):
        return [{"rank": i, **fund} for i, fund in enumerate(outputs[-1]["funds"], 1)]
    return _ranked_table_v1(run)


def _ranked_table_v1(run: AgentRun) -> list[dict]:
    """Runs saved when score_positions took fund_keys and returned a list of scores:
    merge the score steps and take the fund details from search_positions."""
    positions: dict[str, dict] = {}
    scores: dict[str, dict] = {}
    for step in run.steps:
        if step.error is not None:
            continue
        if step.name == "search_positions":
            positions.update({p["fund_key"]: p for p in step.output["positions"]})
        elif step.name == "score_positions":
            scores.update({s["fund_key"]: s for s in step.output})

    rows = []
    for key, score in scores.items():
        position = positions.get(key, {})
        rows.append({
            **score,
            **{f: position.get(f, score.get(f)) for f in POSITION_FIELDS},
            "corrected_fields": position.get("corrected_fields", []),
        })
    rows.sort(key=lambda r: (-r["score"], -(r["nav_musd"] or 0), r["fund_key"]))
    return [{"rank": i, **r} for i, r in enumerate(rows, 1)]


def _cell(text: object) -> str:
    """Make a value safe for a Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


RANKING_COLUMNS = ["#", "Fund", "Manager", "Vintage", "NAV ($M)", "Score", "Reasons", "Source"]


def _ranking_cells(r: dict) -> list:
    """Cells of one ranked_table row, in RANKING_COLUMNS order."""
    name = r["fund_name"]
    if r["corrected_fields"]:
        name += f" ({corrected_label(r['corrected_fields'])})"
    source = f"{r['source_file']} p.{r['source_page']}" if r["source_file"] else ""
    nav = f"{r['nav_musd']:.1f}" if r["nav_musd"] is not None else ""
    return [r["rank"], name, r["manager"] or "", r["vintage"], nav, f"{r['score']:.2f}",
            "; ".join(r["reasons"]), source]


def _table(columns: list[str], rows: list[list]) -> list[str]:
    """Markdown table lines."""
    return [
        "| " + " | ".join(columns) + " |",
        "|" + "---|" * len(columns),
        *("| " + " | ".join(_cell(c) for c in row) + " |" for row in rows),
    ]


def ranking_markdown(run: AgentRun) -> str:
    """The run's ranked table as Markdown; empty string if nothing was ranked."""
    rows = [_ranking_cells(r) for r in ranked_table(run)]
    return "\n".join(_table(RANKING_COLUMNS, rows)) if rows else ""


def export_markdown(run: AgentRun, validations: dict[str, dict]) -> str:
    """Shortlist of the run as Markdown, for sharing."""
    applied, not_applied = criteria(run.mandate)
    lines = ["# Secondaries shortlist", "", "## Mandate", ""]
    lines += [f"> {line}" for line in run.mandate_text.splitlines()] + [""]
    lines += ["## Criteria applied", ""] + [f"- {c}" for c in applied or ["none"]] + [""]
    lines += ["## Criteria not applied", ""] + [f"- {c}" for c in not_applied or ["none"]] + [""]

    lines += ["## Shortlisted funds", ""]
    shortlisted = [
        r for r in ranked_table(run)
        if validations.get(r["fund_key"], {}).get("decision") == "shortlist"
    ]
    if shortlisted:
        lines += _table(
            [*RANKING_COLUMNS, "Note"],
            [[*_ranking_cells(r), validations[r["fund_key"]]["note"]] for r in shortlisted],
        )
    else:
        lines.append("No fund shortlisted.")

    cost = "n/a" if run.cost_usd is None else f"${run.cost_usd:.4f}"
    lines += [
        "",
        "---",
        "",
        (f"Run {run.run_id} | report date {run.as_of} | model {run.model} | cost {cost} | "
        f"{run.started_at:%Y-%m-%d %H:%M} UTC"),
        "",
    ]
    return "\n".join(lines)
