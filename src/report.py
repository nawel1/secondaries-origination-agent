"""Views of a saved agent run, built only from its trace (never from the answer text).

Exception: what other LPs hold (read_holdings) is looked up when the run is displayed.
"""

import re
from datetime import date
from urllib.parse import quote

from src.agent import AgentRun
from src.matching import LEGAL_RE, name_tokens
from src.schemas import Mandate

POSITION_FIELDS = ["manager", "region", "strategy", "vehicle_type", "is_evergreen", "vintage",
                   "nav_musd", "tvpi_computed", "source_file", "source_page"]
# Vehicle types worth showing: "direct" is the default.
VEHICLE_LABELS = {"co_investment": "co-invest", "fund_of_funds": "fund of funds",
                  "secondaries": "secondaries"}
SHORT_VEHICLES = {**VEHICLE_LABELS, "co_investment": "co-inv.", "fund_of_funds": "FoF"}
ALLOCATION_REASON = "PE allocation "
# Reasons of src/scoring.py as shown in the app table; the export keeps the full text.
SHORT_REASONS = {"no successor fund of the series in the portfolio": "no successor",
                 "evergreen fund": "evergreen"}
UNTESTED = ("The score was checked against OPERF's past sales only. WSIB does not mark sold funds, "
            "so its ranking could not be tested.")
# Width of a letter in the app table, in pixels (Source Sans, 14 px); 7 for the others.
LETTER_WIDTH = {c: width for width, letters in {
    3: " ij.,'·", 4: "lIf()-", 5: "tr", 6: "szxc", 8: "AhunbdpqPRCKBTZo", 9: "&DGUNHOQ",
    10: "wM", 12: "mW", 13: "…"}.items() for c in letters}
NAME_WIDTH = 137  # pixels of text that fit in the Fund column
MIN_HEAD = 44  # pixels kept for the start of a name cut in the middle
CORRECTED, CORRECTED_SHORT = " (corrected)", " (corr.)"
COMMON_WORDS = {"Fund", "Partners", "Partnership", "Capital", "L.P."}
FUND_NUMBER_RE = re.compile(r"(?:[IVX]+|\d+)[a-z]?(?:-\w+)?")
# Text shown for a source_link (the label is its query string).
SOURCE_LABEL_RE = r"\?(.*)#page="
SUPPORTED = ("Supported: strategy, region, vehicle type, vintage, fund age, NAV, TVPI, manager "
             "(include or exclude), fund name (include). Not supported: sectors, countries, prices "
             "and discounts.")
# Stored decision -> label shown in the app.
DECISION_LABELS = {"undecided": "undecided", "shortlist": "keep", "reject": "drop"}


def _region(region: str | None) -> str:
    """'north_america' -> 'North America'."""
    return (region or "").replace("_", " ").title()


def strategy_label(fund: dict, vehicles: dict[str, str] = VEHICLE_LABELS) -> str:
    """E.g. "Buyout", "Buyout · co-invest", "Growth · evergreen"; empty if not recorded."""
    if not fund.get("strategy"):
        return ""
    parts = [fund["strategy"].capitalize()]
    if vehicle := vehicles.get(fund.get("vehicle_type")):
        parts.append(vehicle)
    if fund.get("is_evergreen"):
        parts.append("evergreen")
    return " · ".join(parts)


def _count(n: int) -> str:
    return f"{n} candidate{'' if n == 1 else 's'}"


def name_details(run: AgentRun) -> dict[str, str]:
    """{stored manager or fund_key: how to show it}, with the buyer's words when they differ and
    what was found: "Rhône Capital (asked: Rhone; 3 candidates)",
    "Sixth Cinven Fund (asked: Cinven VI; 1 candidate; WSIB: not held)"."""
    step = next((s for s in run.steps if s.name == "score_positions" and s.error is None), None)
    if step is None or not isinstance(step.output, dict):
        return {}
    counts = step.output.get("manager_candidates", {})
    shown = {}
    for manager, asked in step.input.get("managers_asked", {}).items():
        notes = [f"asked: {asked}"] if asked.casefold() != manager.casefold() else []
        if manager in counts:
            notes.append(_count(counts[manager]))
        shown[manager] = manager + (f" ({'; '.join(notes)})" if notes else "")
    for key, fund in step.input.get("funds_asked", {}).items():
        notes = ([f"asked: {fund['asked']}"]
                 if fund["asked"].casefold() != fund["name"].casefold() else [])
        status = step.output.get("fund_status", {}).get(key, {})
        notes.append(_count(sum(s == "candidate" for s in status.values())))
        notes += [f"{lp}: {s}" for lp, s in status.items() if s != "candidate"]
        shown[key] = f"{fund['name']} ({'; '.join(notes)})"
    return shown


def criteria(mandate: Mandate | None, names: dict[str, str] | None = None
             ) -> tuple[list[str], list[str]]:
    """(criteria applied by the search, criteria that could not be applied).

    names: name_details of the run.
    """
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
        ("TVPI at least (x)", mandate.tvpi_min),
        ("TVPI at most (x)", mandate.tvpi_max),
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
    for label, values in [
        ("Managers", mandate.include_managers),
        # Added to the managers, when both are asked for.
        ("Or funds" if mandate.include_managers else "Funds", mandate.include_funds),
        ("Managers excluded", mandate.exclude_managers),
    ]:
        if values:
            applied.append(f"{label}: {', '.join((names or {}).get(v, v) for v in values)}")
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
        # Runs saved before WSIB was ranked have no lp.
        return [{"rank": i, "lp": "OPERF", **fund} for i, fund in enumerate(outputs[-1]["funds"], 1)]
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
    return [{"rank": i, "lp": "OPERF", **r} for i, r in enumerate(rows, 1)]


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

    The allocation is left out: it belongs to the LP and is shown by lp_lines. With a single
    fund nothing is shared: its reasons all stay with it.
    """
    reasons = [[x for x in r["reasons"] if not x.startswith(ALLOCATION_REASON)] for r in rows]
    if len(rows) < 2:
        return [], reasons
    shared = [x for x in reasons[0] if all(x in other for other in reasons)]
    return shared, [[x for x in own if x not in shared] for own in reasons]


def short_reason(reason: str) -> str:
    """"15 years old" -> "15 yrs", "no successor fund of ..." -> "no successor"."""
    return SHORT_REASONS.get(reason) or re.sub(r"^(\d+) years old$", r"\1 yrs", reason)


def lp_lines(run: AgentRun) -> list[str]:
    """One line per LP of the run: report, candidates, private equity allocation."""
    outputs = [s.output for s in run.steps if s.name == "score_positions" and s.error is None]
    lps = outputs[-1].get("lps") if outputs and isinstance(outputs[-1], dict) else None
    if lps is None:  # run saved before WSIB was ranked: the allocation is in the reasons
        return [f"OPERF: report {run.as_of} · private equity {x.removeprefix(ALLOCATION_REASON)}"
                for r in ranked_table(run)[:1] for x in r["reasons"]
                if x.startswith(ALLOCATION_REASON)]
    lines = []
    for lp in lps:
        if lp["report_date"] is None:
            lines.append(f"{lp['lp']}: no report on or before {run.as_of}, not ranked")
            continue
        note = f" ({lp['pe_target_note']})" if lp["pe_target_note"] else " target"
        lines.append(f"{lp['lp']}: report {lp['report_date']} · {lp['candidates']} candidates · "
                     f"private equity {lp['pe_allocation_pct']:.1f}% vs {lp['pe_target_pct']:.1f}%"
                     f"{note}")
    if any(lp["lp"] != "OPERF" and lp["report_date"] for lp in lps):
        lines.append(UNTESTED)
    return lines


def _short_source(fund: dict) -> str:
    """'operf_pe_2026Q2.pdf', 7 -> '26Q2 p.7', to keep the app table narrow."""
    if not fund["source_file"]:
        return ""
    quarter = fund["source_file"].removesuffix(".pdf").split("_")[-1]
    return f"{quarter[2:]} p.{fund['source_page']}"


def source_link(fund: dict) -> str:
    """Link to the page of the report PDF in the app's static folder (publish_reports).

    The address is relative, so that it also works under another base path. The short label goes
    in the query string, which the server ignores: the app shows it as the text of the link.
    """
    if not fund["source_file"]:
        return ""
    folder = fund["source_file"].split("_")[0]
    page = str(fund["source_page"]).split(",")[0]  # first page of a position on several pages
    return (f"app/static/{folder}/{fund['source_file']}?{quote(_short_source(fund))}"
            f"#page={page}")


def _width(text: str) -> int:
    """Width on screen, in pixels."""
    return sum(LETTER_WIDTH.get(c, 7) for c in text)


def _cut(text: str, room: int) -> str:
    """Start of text that fits in room, with an ellipsis."""
    while text and _width(text + "…") > room:
        text = text[:-1]
    return text.rstrip() + "…"


def short_name(name: str, room: int = NAME_WIDTH) -> str:
    """Name without its legal suffix; a long one is cut in the middle to keep the fund number.

    E.g. "Affinity Asia Pacific Fund IV, L.P." -> "Affinity Asia P… Fund IV".
    """
    name = re.sub(LEGAL_RE.pattern, "", name, flags=re.IGNORECASE).strip()
    if _width(name) <= room:
        return name
    words = name.split()
    number = next((i for i in range(len(words) - 1, 0, -1) if FUND_NUMBER_RE.fullmatch(words[i])),
                  None)
    if number and number < len(words) - 1 and len(_cut(name, room)) > len(
            " ".join(words[:number + 1])):
        return _cut(name, room)  # "Genstar VIII Oppor…": the number is in the part kept
    # The end to keep: from the number ("III-B"), or the last word.
    start = number or len(words) - 1
    if _width(" ".join(words[start:])) > room - MIN_HEAD:
        start = len(words) - 2  # "Series A"
    # With the word before it when it is short ("Fund IV") or tells two programs apart.
    longer = _width(" ".join(words[start - 1:]))
    if start > 1 and longer <= (room // 2 - 8 if words[start - 1] in COMMON_WORDS
                                else room - MIN_HEAD):
        start -= 1
    tail = " ".join(words[start:])
    return f"{_cut(name, max(room - _width(' ' + tail), MIN_HEAD))} {tail}"


def fund_label(fund: dict) -> str:
    """Short fund name, with the manager when the name does not contain its first word.

    The "(corrected)" marker comes before the manager, so that a cut-off cell keeps it; it is
    "(corr.)" after a long name.
    E.g. "KKR Asian Fund III", "NOAL (corrected) · BRG (formerly Novalpina Capital)".
    """
    name, manager = fund["fund_name"], fund["manager"]
    label = short_name(name)
    if fund["corrected_fields"]:
        fits = _width(label + CORRECTED) <= NAME_WIDTH
        label = (label + CORRECTED if fits else
                 short_name(name, NAME_WIDTH - _width(CORRECTED_SHORT)) + CORRECTED_SHORT)
    if not manager or manager == "Unknown" or name_tokens(manager)[0] in name_tokens(name):
        return label
    return f"{label} · {manager}"


def _other_holders(row: dict, holdings: list[dict]) -> list[tuple[dict, dict, bool]]:
    """(LP entry of holdings, its fund, parallel vehicle) for each other LP holding the fund."""
    own = next((h["funds"].get(row["fund_key"]) for h in holdings if h["lp"] == row["lp"]), None)
    return [(h, fund, fund["parallel"] or bool(own and own["parallel"])) for h in holdings
            if h["lp"] != row["lp"] and (fund := h["funds"].get(row["fund_key"]))]


def _holders_to_show(rows: list[dict], holdings: list[dict]) -> list[dict]:
    """LPs that can be another holder of one of the rows."""
    return [h for h in holdings if any(r["lp"] != h["lp"] for r in rows)]


def holders_line(rows: list[dict], holdings: list[dict], run_date: date,
                 marker: bool = False) -> str:
    """Explains the "Other holders" column. marker: explain the "*" of the app table."""
    others = _holders_to_show(rows, holdings)
    reports = [f"{h['lp']} (report {h['as_of']})" for h in others if h["as_of"]]
    parts = [f"no {h['lp']} report on or before {run_date}." for h in others if not h["as_of"]]
    if reports:
        held = [_other_holders(r, holdings) for r in rows]
        parts.append(f"{sum(map(bool, held))} of these {len(rows)} positions are also held by "
                     f"{' or '.join(reports)}. NAV in $M. Blank: no current position found.")
        parts += [f"{h['unmatched']} {h['lp']} funds are not matched yet."
                  for h in others if h["unmatched"]]
        if marker and any(parallel for x in held for _, _, parallel in x):
            parts.append("* parallel vehicle of the same fund.")
    return "Other holders: " + " ".join(parts) if parts else ""


def _holders(row: dict, holdings: list[dict]) -> str:
    """Short cell for the app: "WSIB 396.3", "WSIB 474.8*" for a parallel vehicle."""
    return "; ".join(f"{h['lp']} {fund['nav_musd']:,.1f}{'*' if parallel else ''}"
                     for h, fund, parallel in _other_holders(row, holdings))


def _holders_full(row: dict, holdings: list[dict]) -> str:
    """Export cell: NAV, report date, parallel vehicle, number of positions, sources."""
    cells = []
    for h, fund, parallel in _other_holders(row, holdings):
        positions = fund["positions"]
        parts = [f"{h['lp']} ${fund['nav_musd']:,.1f}M at {h['as_of']}"]
        if parallel:
            parts.append(f"parallel vehicle ({'; '.join(p['fund_name'] for p in positions)})")
        if len(positions) > 1:
            parts.append(f"{len(positions)} positions")
        sources = dict.fromkeys(f"{p['source_file']} p.{p['source_page']}" for p in positions)
        cells.append(", ".join([*parts, *sources]))
    return "; ".join(cells)


def position_key(row: dict) -> tuple[str, str]:
    """Key of a decision: the same fund at two LPs is two positions."""
    return row["lp"], row["fund_key"]


def shortlist_rows(rows: list[dict], validations: dict[tuple[str, str], dict],
                   holdings: list[dict] = ()) -> list[dict]:
    """ranked_table rows as shown in the app, with the saved decision and note.

    "Other holders" is there only if another LP has a report on or before the run's date.
    """
    show_holders = any(h["as_of"] for h in _holders_to_show(rows, holdings))
    _, own_reasons = split_reasons(rows)
    out = []
    for r, reasons in zip(rows, own_reasons, strict=True):
        saved = validations.get(position_key(r), {"decision": "undecided", "note": ""})
        out.append({
            "#": r["rank"],
            "Fund": fund_label(r),
            "LP": r["lp"],
            "Region": _region(r["region"]).replace("North ", "N. ").replace("Latin ", "L. "),
            "Strategy": strategy_label({**r, "is_evergreen": False}, SHORT_VEHICLES),
            "Vint.": r["vintage"],
            "NAV $M": r["nav_musd"],
            **({"Other holders": _holders(r, holdings)} if show_holders else {}),
            "TVPI": r["tvpi_computed"],
            "Score": r["score"],
            "Why": "; ".join(map(short_reason, reasons)),
            "Source": source_link(r),
            "Decision": DECISION_LABELS[saved["decision"]],
            "Note": saved["note"],
        })
    return out


def changed_validations(
    keys: list[tuple[str, str]], edited_rows: dict[int, dict],
    validations: dict[tuple[str, str], dict],
) -> list[tuple[tuple[str, str], str, str]]:
    """(position_key, decision, note) of the edited rows that differ from what is saved.

    edited_rows holds every edit since the table was opened: {row index: {column: value}}.
    """
    stored = {label: decision for decision, label in DECISION_LABELS.items()}
    changed = []
    for i, edit in edited_rows.items():
        key = keys[int(i)]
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


RANKING_COLUMNS = ["#", "Fund", "LP", "Manager", "Region", "Strategy", "Vintage", "NAV ($M)",
                   "TVPI", "Score", "Reasons", "Source"]


def _ranking_cells(r: dict) -> list:
    """Cells of one ranked_table row, in RANKING_COLUMNS order."""
    name = r["fund_name"]
    if r["corrected_fields"]:
        name += f" ({corrected_label(r['corrected_fields'])})"
    source = f"{r['source_file']} p.{r['source_page']}" if r["source_file"] else ""
    nav = f"{r['nav_musd']:.1f}" if r["nav_musd"] is not None else ""
    tvpi = f"{r['tvpi_computed']:.2f}x" if r["tvpi_computed"] is not None else ""
    first = " (first investment)" if r.get("vintage_source") == "first_investment" else ""
    return [r["rank"], name, r["lp"], r["manager"] or "", _region(r["region"]),
            strategy_label(r), f"{r['vintage']}{first}", nav, tvpi, f"{r['score']:.2f}", "; ".join(r["reasons"]), source]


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


def export_markdown(run: AgentRun, validations: dict[tuple[str, str], dict],
                    holdings: list[dict] = ()) -> str:
    """Shortlist of the run as Markdown, for sharing."""
    applied, not_applied = criteria(run.mandate, name_details(run))
    lines = ["# Secondaries shortlist", "", "## Mandate", ""]
    lines += [f"> {line}" for line in run.mandate_text.splitlines()] + [""]
    lines += ["## Criteria applied", ""] + [f"- {c}" for c in applied or ["none"]] + [""]
    if note := global_note(run.mandate):
        lines += [note, ""]
    lines += ["## Criteria not applied", ""] + [f"- {c}" for c in not_applied or ["none"]] + [""]

    if context := lp_lines(run):
        lines += ["## LPs ranked", ""] + [f"- {c}" for c in context] + [""]

    lines += ["## Shortlisted funds", ""]
    shortlisted = [
        r for r in ranked_table(run)
        if validations.get(position_key(r), {}).get("decision") == "shortlist"
    ]
    if shortlisted:
        if line := holders_line(shortlisted, holdings, run.as_of):
            lines += [line, ""]
        show = any(h["as_of"] for h in _holders_to_show(shortlisted, holdings))
        lines += _table(
            [*RANKING_COLUMNS, *(["Other holders"] if show else []), "Note"],
            [[*_ranking_cells(r), *([_holders_full(r, holdings)] if show else []),
              validations[position_key(r)]["note"]] for r in shortlisted],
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
