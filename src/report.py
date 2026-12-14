"""Views of a saved agent run, built only from its trace (never from the answer text).

Exception: what other LPs hold (read_other_holdings) is looked up when the run is displayed.
"""

from datetime import date

from src.agent import AgentRun
from src.matching import name_tokens
from src.schemas import Mandate

POSITION_FIELDS = ["manager", "region", "strategy", "vehicle_type", "is_evergreen", "vintage",
                   "nav_musd", "tvpi_computed", "source_file", "source_page"]
# Vehicle types worth showing: "direct" is the default.
VEHICLE_LABELS = {"co_investment": "co-invest", "fund_of_funds": "fund of funds",
                  "secondaries": "secondaries"}
# Stored decision -> label shown in the app.
DECISION_LABELS = {"undecided": "undecided", "shortlist": "keep", "reject": "drop"}


def _region(region: str | None) -> str:
    """'north_america' -> 'North America'."""
    return (region or "").replace("_", " ").title()


def strategy_label(fund: dict) -> str:
    """E.g. "Buyout", "Buyout · co-invest", "Growth · evergreen"; empty if not recorded."""
    if not fund.get("strategy"):
        return ""
    parts = [fund["strategy"].capitalize()]
    if vehicle := VEHICLE_LABELS.get(fund.get("vehicle_type")):
        parts.append(vehicle)
    if fund.get("is_evergreen"):
        parts.append("evergreen")
    return " · ".join(parts)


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
        ("Strategies excluded", mandate.exclude_strategies),
        ("Vehicle types", mandate.vehicle_types),
        ("Vehicle types excluded", mandate.exclude_vehicle_types),
        ("Regions", [_region(r) for r in mandate.regions]),
        ("Regions excluded", [_region(r) for r in mandate.exclude_regions]),
    ]:
        if values:
            applied.append(f"{label}: {', '.join(values).replace('_', ' ')}")
    return applied, list(mandate.unsupported_criteria)


def global_note(mandate: Mandate | None) -> str | None:
    """Warning that global funds pass a region exclusion; None if none can be in the ranking."""
    if mandate is None or not mandate.exclude_regions or "global" in mandate.exclude_regions:
        return None
    if mandate.regions and "global" not in mandate.regions:
        return None
    return "Global funds are kept: they may have some exposure to the excluded regions."


def corrected_label(fields: list[str]) -> str:
    """Marker text for a fund whose profile was corrected by hand."""
    return f"{', '.join(fields)} corrected by hand"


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


def candidate_total(run: AgentRun) -> int | None:
    """Candidates matching the mandate, from the last ranking (or search, for older runs)."""
    total = None
    for step in run.steps:
        if step.error is None and isinstance(step.output, dict):
            if step.name == "score_positions":
                total = step.output["total_candidates"]
            elif step.name == "search_positions":
                total = step.output["total"]
    return total


def coverage(run: AgentRun) -> str:
    """How many candidates the ranking covers, e.g. "Top 10 of 157"."""
    n, total = len(ranked_table(run)), candidate_total(run)
    if not n:
        return "No matching candidate" if total == 0 else "No ranking"
    last = [s.output for s in run.steps if s.name == "score_positions" and s.error is None][-1]
    if isinstance(last, list) and total is not None and n < total:
        # Older runs: the model chose which funds to score, so these are not the top n.
        return f"{n} of {total} candidates ranked (older run, may miss better funds)"
    return f"Top {n} of {n if total is None else total}"


def split_reasons(rows: list[dict]) -> tuple[list[str], list[list[str]]]:
    """(reasons identical across all funds, the other reasons of each fund).

    With a single fund nothing is shared: its reasons all stay with it.
    """
    if len(rows) < 2:
        return [], [list(r["reasons"]) for r in rows]
    shared = [x for x in rows[0]["reasons"] if all(x in r["reasons"] for r in rows)]
    return shared, [[x for x in r["reasons"] if x not in shared] for r in rows]


def _short_source(fund: dict) -> str:
    """'operf_pe_2026Q2.pdf', 7 -> '2026Q2 p.7', to keep the app table narrow."""
    if not fund["source_file"]:
        return ""
    quarter = fund["source_file"].removeprefix("operf_pe_").removesuffix(".pdf")
    return f"{quarter} p.{fund['source_page']}"


def fund_label(fund: dict) -> str:
    """Fund name, with the manager when the name does not contain its first word.

    The "(corrected)" marker comes before the manager, so that a cut-off cell keeps it.
    E.g. "KKR Asian Fund III", "NOAL (corrected) · BRG (formerly Novalpina Capital)".
    """
    name, manager = fund["fund_name"], fund["manager"]
    label = name + (" (corrected)" if fund["corrected_fields"] else "")
    if not manager or manager == "Unknown" or name_tokens(manager)[0] in name_tokens(name):
        return label
    return f"{label} · {manager}"


def held_by_line(rows: list[dict], holdings: list[dict], run_date: date,
                 marker: bool = False) -> str:
    """Which other LPs hold the funds of rows, and from which report.

    marker: explain the "*" of the app table.
    """
    parts = []
    for h in holdings:
        lp = h["lp"]
        if h["as_of"] is None:
            parts.append(f"no {lp} report on or before {run_date}.")
            continue
        n = sum(r["fund_key"] in h["funds"] for r in rows)
        parts.append(f"{lp} (report {h['as_of']}) holds {n} of these {len(rows)} funds. "
                     f"{lp}'s NAV in $M. Blank: no current {lp} position found.")
        if h["unmatched"]:
            parts.append(f"{h['unmatched']} {lp} funds are not matched yet.")
    if not parts:
        return ""
    if marker and any(h["funds"].get(r["fund_key"], {}).get("parallel")
                      for h in holdings for r in rows):
        parts.append("* parallel vehicle of the same fund.")
    return "Also held by: " + " ".join(parts)


def _held_by(fund_key: str, holdings: list[dict]) -> str:
    """Short cell for the app: "WSIB 396.3", "WSIB 474.8*" for a parallel vehicle."""
    return "; ".join(
        f"{h['lp']} {fund['nav_musd']:,.1f}{'*' if fund['parallel'] else ''}"
        for h in holdings if (fund := h["funds"].get(fund_key)))


def _held_by_full(fund_key: str, holdings: list[dict]) -> str:
    """Export cell: NAV, report date, parallel vehicle, number of positions, sources."""
    cells = []
    for h in holdings:
        if not (fund := h["funds"].get(fund_key)):
            continue
        positions = fund["positions"]
        parts = [f"{h['lp']} ${fund['nav_musd']:,.1f}M at {h['as_of']}"]
        if fund["parallel"]:
            parts.append(f"parallel vehicle ({'; '.join(p['fund_name'] for p in positions)})")
        if len(positions) > 1:
            parts.append(f"{len(positions)} positions")
        sources = dict.fromkeys(f"{p['source_file']} p.{p['source_page']}" for p in positions)
        cells.append(", ".join([*parts, *sources]))
    return "; ".join(cells)


def shortlist_rows(rows: list[dict], validations: dict[str, dict],
                   holdings: list[dict] = ()) -> list[dict]:
    """ranked_table rows as shown in the app, with the saved decision and note.

    "Also held by" is there only if another LP has a report on or before the run's date.
    """
    show_held = any(h["as_of"] for h in holdings)
    _, own_reasons = split_reasons(rows)
    out = []
    for r, reasons in zip(rows, own_reasons, strict=True):
        saved = validations.get(r["fund_key"], {"decision": "undecided", "note": ""})
        out.append({
            "#": r["rank"],
            "Fund": fund_label(r),
            "Region": _region(r["region"]),
            "Strategy": strategy_label(r),
            "Vintage": r["vintage"],
            "NAV $M": r["nav_musd"],
            **({"Also held by": _held_by(r["fund_key"], holdings)} if show_held else {}),
            "TVPI": r["tvpi_computed"],
            "Score": r["score"],
            "Why": "; ".join(reasons),
            "Source": _short_source(r),
            "Decision": DECISION_LABELS[saved["decision"]],
            "Note": saved["note"],
        })
    return out


def changed_validations(
    fund_keys: list[str], edited_rows: dict[int, dict], validations: dict[str, dict]
) -> list[tuple[str, str, str]]:
    """(fund_key, decision, note) of the edited rows that differ from what is saved.

    edited_rows holds every edit since the table was opened: {row index: {column: value}}.
    """
    stored = {label: decision for decision, label in DECISION_LABELS.items()}
    changed = []
    for i, edit in edited_rows.items():
        key = fund_keys[int(i)]
        saved = validations.get(key, {"decision": "undecided", "note": ""})
        decision = stored[edit["Decision"]] if edit.get("Decision") else saved["decision"]
        note = (edit["Note"] or "") if "Note" in edit else saved["note"]
        if (decision, note) != (saved["decision"], saved["note"]):
            changed.append((key, decision, note))
    return changed


def plain(text: str) -> str:
    """Escape "$" for Streamlit, which renders text between two "$" as a formula."""
    return text.replace("$", "\\$")


def _cell(text: object) -> str:
    """Make a value safe for a Markdown table cell."""
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


RANKING_COLUMNS = ["#", "Fund", "Manager", "Region", "Strategy", "Vintage", "NAV ($M)", "TVPI",
                   "Score", "Reasons", "Source"]


def _ranking_cells(r: dict) -> list:
    """Cells of one ranked_table row, in RANKING_COLUMNS order."""
    name = r["fund_name"]
    if r["corrected_fields"]:
        name += f" ({corrected_label(r['corrected_fields'])})"
    source = f"{r['source_file']} p.{r['source_page']}" if r["source_file"] else ""
    nav = f"{r['nav_musd']:.1f}" if r["nav_musd"] is not None else ""
    tvpi = f"{r['tvpi_computed']:.2f}x" if r["tvpi_computed"] is not None else ""
    return [r["rank"], name, r["manager"] or "", _region(r["region"]), strategy_label(r),
            r["vintage"], nav, tvpi, f"{r['score']:.2f}", "; ".join(r["reasons"]), source]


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


def export_markdown(run: AgentRun, validations: dict[str, dict],
                    holdings: list[dict] = ()) -> str:
    """Shortlist of the run as Markdown, for sharing."""
    applied, not_applied = criteria(run.mandate)
    lines = ["# Secondaries shortlist", "", "## Mandate", ""]
    lines += [f"> {line}" for line in run.mandate_text.splitlines()] + [""]
    lines += ["## Criteria applied", ""] + [f"- {c}" for c in applied or ["none"]] + [""]
    if note := global_note(run.mandate):
        lines += [note, ""]
    lines += ["## Criteria not applied", ""] + [f"- {c}" for c in not_applied or ["none"]] + [""]

    lines += ["## Shortlisted funds", ""]
    shortlisted = [
        r for r in ranked_table(run)
        if validations.get(r["fund_key"], {}).get("decision") == "shortlist"
    ]
    if shortlisted:
        if line := held_by_line(shortlisted, holdings, run.as_of):
            lines += [line, ""]
        show_held = any(h["as_of"] for h in holdings)
        lines += _table(
            [*RANKING_COLUMNS, *(["Also held by"] if show_held else []), "Note"],
            [[*_ranking_cells(r),
              *([_held_by_full(r["fund_key"], holdings)] if show_held else []),
              validations[r["fund_key"]]["note"]] for r in shortlisted],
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
