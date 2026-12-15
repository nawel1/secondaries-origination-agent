import re
from datetime import UTC, date, datetime
from urllib.parse import unquote

import pytest

from src.agent import AgentRun, AgentStep
from src.report import (
    APP_LP_DEFAULT,
    DECISION_LABELS,
    SOURCE_LABEL_RE,
    SUPPORTED,
    WSIB_AGE_NOTE,
    candidate_total,
    changed_validations,
    corrected_caption,
    coverage,
    criteria,
    export_markdown,
    fund_label,
    global_note,
    holders_line,
    lp_choices,
    lp_lines,
    name_details,
    plain,
    ranked_table,
    ranking_markdown,
    short_name,
    short_reason,
    shortlist_rows,
    source_link,
    split_reasons,
    strategy_label,
    tie_note,
)
from src.runs import DECISIONS, init_runs_db, load_run, save_run
from src.schemas import Mandate
from src.tools import ALL_LPS


def _position(fund_key: str, nav: float, **extra) -> dict:
    return {
        "lp": "OPERF",
        "fund_key": fund_key,
        "fund_name": fund_key.title(),
        "vintage": 2014,
        "manager": "Manager " + fund_key,
        "nav_musd": nav,
        "region": "north_america",
        "tvpi_computed": 1.5,
        "source_file": "operf_pe_2026Q2.pdf",
        "source_page": 2,
        **extra,
    }


def _score(fund_key: str, nav: float, score: float) -> dict:
    return {
        "fund_key": fund_key,
        "fund_name": fund_key.title(),
        "vintage": 2014,
        "nav_musd": nav,
        "age_signal": 1.0,
        "non_reup_signal": 1.0,
        "score": score,
        "reasons": ["12 years old", "no successor fund of the series in the portfolio"],
    }


def _run(steps: list[AgentStep], answer: str = "See table.") -> AgentRun:
    return AgentRun(
        run_id="run-1",
        started_at=datetime(2026, 12, 11, 9, 30, tzinfo=UTC),
        model="test-model",
        mandate_text="Buyout, older than 10 years\nNo healthcare",
        mandate=Mandate(strategies=["buyout"], age_min_years=10,
                        unsupported_criteria=["no healthcare"]),
        as_of=date(2026, 6, 30),
        answer=answer,
        steps=steps,
        cost_usd=0.0123,
    )


OPERF_CONTEXT = {"lp": "OPERF", "report_date": "2026-06-30", "candidates": 3,
                 "pe_allocation_pct": 23.1, "pe_target_pct": 20.0, "pe_target_note": None}


def _ranking_step(*funds: dict, total: int = 80) -> AgentStep:
    """A score_positions step as saved by the agent: every candidate ranked, best first."""
    return AgentStep(name="score_positions", input={"mandate": {}}, duration_s=0.1, output={
        "as_of": "2026-06-30", "lps": [OPERF_CONTEXT], "total_matched": total + 10,
        "total_candidates": total, "funds": list(funds)})


def _fund(key: str, nav: float, score: float, **extra) -> dict:
    return {**_score(key, nav, score), **_position(key, nav, **extra)}


SCORED_RUN = _run([
    AgentStep(name="score_positions", input={}, duration_s=0.1,
              error="ValueError: not candidates"),
    _ranking_step(_fund("fund c", 20.0, 0.9, corrected_fields=[]),
                  _fund("fund b", 80.0, 0.7, corrected_fields=[]),
                  _fund("fund a", 50.0, 0.7, corrected_fields=["series"]), total=3),
], answer="Fund Z is the best match.")

NO_MATCH_RUN = _run([_ranking_step(total=0)], answer="No fund matches.")


def test_ranked_table_from_stored_run(tmp_path):
    conn = init_runs_db(tmp_path / "runs.db")
    save_run(conn, SCORED_RUN)
    rows = ranked_table(load_run(conn, "run-1"))

    # in the order of the ranking, never from the answer text ("Fund Z")
    assert [r["fund_key"] for r in rows] == ["fund c", "fund b", "fund a"]
    assert [r["rank"] for r in rows] == [1, 2, 3]
    top = rows[0]
    assert top["manager"] == "Manager fund c"
    assert (top["source_file"], top["source_page"]) == ("operf_pe_2026Q2.pdf", 2)
    assert top["tvpi_computed"] == 1.5
    assert top["reasons"][0] == "12 years old"
    assert rows[2]["corrected_fields"] == ["series"]
    assert rows[1]["corrected_fields"] == []


def test_ranked_table_uses_only_the_last_successful_ranking(tmp_path):
    fund_c, fund_b = (
        {**_score(key, nav, score), **_position(key, nav, corrected_fields=["series"])}
        for key, nav, score in [("fund c", 20.0, 0.9), ("fund b", 80.0, 0.7)]
    )
    failed = AgentStep(name="score_positions", input={}, duration_s=0.1, error="ValueError: x")
    run = _run([
        _ranking_step({**_score("fund a", 50.0, 1.0), **_position("fund a", 50.0)}),
        _ranking_step(fund_c, fund_b),
        failed,
    ])
    conn = init_runs_db(tmp_path / "runs.db")
    save_run(conn, run)
    rows = ranked_table(load_run(conn, "run-1"))

    # No search step: the details come from the ranking itself.
    assert [(r["rank"], r["fund_key"], r["manager"]) for r in rows] == [
        (1, "fund c", "Manager fund c"), (2, "fund b", "Manager fund b")
    ]
    assert rows[0]["corrected_fields"] == ["series"]
    report = export_markdown(run, {("OPERF", "fund c"): {"decision": "shortlist", "note": "call"}})
    assert "| 1 | Fund C (series corrected by hand) | OPERF | Manager fund c |" in report
    assert "operf_pe_2026Q2.pdf p.2" in report


def test_ranked_table_empty_without_ranked_fund():
    assert ranked_table(NO_MATCH_RUN) == []
    assert ranked_table(_run([])) == []


def test_criteria_applied_and_not_applied():
    applied, not_applied = criteria(SCORED_RUN.mandate)
    assert applied == ["Age at least (years): 10", "Strategies: buyout"]
    assert not_applied == ["no healthcare"]
    assert criteria(None) == ([], [])


def test_criteria_show_exclusions_and_readable_labels():
    applied, _ = criteria(Mandate(
        strategies=["buyout"], exclude_strategies=["credit"],
        vehicle_types=["fund_of_funds"], exclude_vehicle_types=["co_investment"],
        regions=["europe", "global"], exclude_regions=["north_america"],
    ))
    assert applied == [
        "Strategies: buyout", "Strategies excluded: credit",
        "Vehicle types: fund of funds", "Vehicle types excluded: co investment",
        "Regions: Europe, Global", "Regions excluded: North America",
    ]


NOTE = "Global funds are kept: they may have some exposure to the excluded regions."


@pytest.mark.parametrize(("mandate", "shown"), [
    (Mandate(exclude_regions=["north_america"]), True),
    (Mandate(regions=["global"], exclude_regions=["asia"]), True),
    (Mandate(exclude_regions=["asia", "global"]), False),  # global excluded by name
    (Mandate(regions=["europe"], exclude_regions=["asia"]), False),  # global already out
    (Mandate(exclude_strategies=["venture"]), False),
    (Mandate(regions=["asia"]), False),
    (None, False),
])
def test_global_note_only_when_global_funds_can_be_ranked(mandate, shown):
    assert global_note(mandate) == (NOTE if shown else None)
    md = export_markdown(_run([]).model_copy(update={"mandate": mandate}), {})
    assert (NOTE in md) is shown


def test_latin_america_label_and_old_runs_with_region_other(tmp_path):
    applied, _ = criteria(Mandate(exclude_regions=["latin_america"]))
    assert applied == ["Regions excluded: Latin America"]

    # Runs saved before latin_america existed still load and export.
    old = _run([]).model_copy(update={"mandate": Mandate(regions=["other"])})
    conn = init_runs_db(tmp_path / "runs.db")
    save_run(conn, old)
    loaded = load_run(conn, "run-1")
    assert loaded.mandate.regions == ["other"]
    assert "- Regions: Other" in export_markdown(loaded, {})


def test_export_markdown_with_shortlisted_funds():
    validations = {
        ("OPERF", "fund a"): {"decision": "shortlist", "note": "call GP | ask for discount"},
        ("OPERF", "fund b"): {"decision": "reject", "note": "too large"},
        ("OPERF", "fund c"): {"decision": "shortlist", "note": ""},
    }
    md = export_markdown(SCORED_RUN, validations)

    assert "> Buyout, older than 10 years\n> No healthcare" in md
    assert "- Strategies: buyout" in md
    assert "## Criteria not applied\n\n- no healthcare" in md
    assert "| 1 | Fund C |" in md
    assert "| 3 | Fund A (series corrected by hand) |" in md
    assert "call GP \\| ask for discount" in md
    assert "Fund B" not in md
    assert "operf_pe_2026Q2.pdf p.2" in md
    assert "Run run-1 | report date 2026-06-30 | model test-model | cost $0.0123" in md


def test_ranking_markdown_lists_every_ranked_fund():
    lines = ranking_markdown(SCORED_RUN).splitlines()
    assert lines[0] == (
        "| # | Fund | LP | Manager | Region | Strategy | Vintage | NAV ($M) | TVPI | Score "
        "| Score reasons | Source |"
    )
    assert lines[2].startswith("| 1 | Fund C | OPERF | Manager fund c | North America |  | 2014 "
                               "| 20.0 | 1.50x | 0.90 | 12 years old;")
    assert lines[4].endswith("| operf_pe_2026Q2.pdf p.2 |")
    assert len(lines) == 5
    assert ranking_markdown(NO_MATCH_RUN) == ""


def test_ranking_markdown_leaves_a_missing_tvpi_empty():
    fund = {**_score("fund c", 20.0, 0.9), **_position("fund c", 20.0, corrected_fields=[])}
    run = _run([_ranking_step({**fund, "tvpi_computed": None})])
    assert "| 20.0 |  | 0.90 |" in ranking_markdown(run)


def test_export_markdown_without_shortlisted_funds():
    md = export_markdown(NO_MATCH_RUN, {})
    assert "No fund shortlisted." in md
    assert "| # | Fund |" not in md


# App table

NO_SUCCESSOR = "no successor fund of the series in the portfolio"


def _reasons(*per_fund: list[str]) -> list[dict]:
    return [{"reasons": list(reasons)} for reasons in per_fund]


def test_split_reasons_moves_only_reasons_shared_by_every_fund():
    shared, own = split_reasons(_reasons(
        ["12 years old", NO_SUCCESSOR],
        ["11 years old"],
        ["12 years old", NO_SUCCESSOR],
    ))
    assert shared == []
    assert own == [["12 years old", NO_SUCCESSOR], ["11 years old"], ["12 years old", NO_SUCCESSOR]]


def test_split_reasons_several_shared_keep_their_order():
    shared, own = split_reasons(_reasons(
        ["12 years old", NO_SUCCESSOR], ["11 years old", NO_SUCCESSOR]))
    assert shared == [NO_SUCCESSOR]
    assert own == [["12 years old"], ["11 years old"]]


def test_split_reasons_without_shared_reasons():
    assert split_reasons(_reasons(["a"], ["b"])) == ([], [["a"], ["b"]])
    assert split_reasons(_reasons(["a", "b"])) == ([], [["a", "b"]])  # single fund
    assert split_reasons([]) == ([], [])


def _new_run() -> AgentRun:
    return _run([_ranking_step(
        {**_score("fund c", 20.0, 0.9), **_position("fund c", 20.0, corrected_fields=["series"])},
        {**_score("fund b", 80.0, 0.7), **_position("fund b", 80.0, corrected_fields=[]),
         "reasons": ["9 years old", NO_SUCCESSOR]},
    )])


def test_shortlist_rows_new_run():
    saved = {("OPERF", "fund b"): {"decision": "shortlist", "note": "call GP"}}
    first, second = shortlist_rows(ranked_table(_new_run()), saved)
    assert first == {
        "#": 1, "Fund": "¹ Fund C · Manager fund c", "LP": "OPERF",
        "Region": "N. America", "Strategy": "", "Vint.": 2014, "NAV $M": 20.0, "TVPI": 1.5,
        "Score": 0.9, "Score reasons": "12 yrs",
        "Source": "app/static/operf/operf_pe_2026Q2.pdf?26Q2%20p.2#page=2",
        "Decision": "undecided", "Note": "",
    }
    assert (second["Fund"], second["Score reasons"]) == ("Fund B · Manager fund b", "9 yrs")
    assert (second["Decision"], second["Note"]) == ("keep", "call GP")


def test_shortlist_rows_carry_the_saved_decision():
    saved = {("OPERF", "fund a"): {"decision": "reject", "note": ""}}
    rows = shortlist_rows(ranked_table(SCORED_RUN), saved)
    assert [(r["#"], r["Fund"], r["Region"], r["Decision"]) for r in rows] == [
        (1, "Fund C · Manager fund c", "N. America", "undecided"),
        (2, "Fund B · Manager fund b", "N. America", "undecided"),
        (3, "¹ Fund A · Manager fund a", "N. America", "drop"),
    ]


@pytest.mark.parametrize(("name", "manager", "label"), [
    ("NOAL", "BRG (formerly Novalpina Capital)", "NOAL · BRG (formerly Novalpina Capital)"),
    ("USV 2016", "Union Square Ventures", "USV 2016 · Union Square Ventures"),
    ("WLR Recovery Fund V", "WL Ross & Co.", "WLR Recovery Fund V · WL Ross & Co."),
    ("KKR Asian Fund III", "KKR", "KKR Asian Fund III"),
    ("Apax VIII USD", "Apax Partners", "Apax VIII USD"),
    ("Riverside Fund IV", "The Riverside Company", "Riverside Fund IV"),
    ("Asia Pacific Trust", "Unknown", "Asia Pacific Trust"),
])
def test_fund_label_adds_the_manager_only_when_the_name_lacks_it(name, manager, label):
    fund = {"fund_name": name, "manager": manager, "corrected_fields": []}
    assert fund_label(fund) == label


@pytest.mark.parametrize(("name", "short"), [
    ("Permira V, L.P.", "Permira V"),
    ("GTCR Fund XIV LP", "GTCR Fund XIV"),
    ("Fund X L.P.", "Fund X"),
    ("KKR Asian Fund III", "KKR Asian Fund III"),
    ("Affinity Asia Pacific Fund IV, L.P.", "Affinity Asia Pacific Fund IV"),
    ("Pathway Private Equity Fund III-Co Series A", "Pathway Private Equity Fund III-Co Series A"),
    ("Genstar VIII Opportunities Fund", "Genstar VIII Opportunities Fund"),
])
def test_short_name_drops_the_suffix_and_never_cuts_the_name(name, short):
    assert short_name(name) == short


def test_corrected_name_starts_with_the_marker_and_the_export_keeps_its_wording():
    fund = {**_score("x", 50.0, 0.7), **_position("x", 50.0, corrected_fields=["region"]),
            "fund_name": "Warburg Pincus Global Growth 14, L.P.", "manager": "Warburg Pincus"}
    run = _run([_ranking_step(fund)])
    label = shortlist_rows(ranked_table(run), {})[0]["Fund"]
    assert label == "¹ Warburg Pincus Global Growth 14"
    assert "Warburg Pincus Global Growth 14, L.P. (region corrected by hand)" in (
        ranking_markdown(run))


@pytest.mark.parametrize(("source_file", "page", "link"), [
    ("wsib_2026Q2.pdf", 4, "app/static/wsib/wsib_2026Q2.pdf?26Q2%20p.4#page=4"),
    ("operf_pe_2024Q1.pdf", 12, "app/static/operf/operf_pe_2024Q1.pdf?24Q1%20p.12#page=12"),
    ("wsib_2026Q2.pdf", "2, 3", "app/static/wsib/wsib_2026Q2.pdf?26Q2%20p.2%2C%203#page=2"),
    (None, None, ""),  # old run, no data
])
def test_source_link_opens_the_page_and_carries_the_short_label(source_file, page, link):
    assert source_link({"source_file": source_file, "source_page": page}) == link
    if link:
        label = unquote(re.search(SOURCE_LABEL_RE, link)[1])
        assert label == f"{source_file[-10:-4]} p.{page}"[-len(label):]
        assert re.fullmatch(r"\d\dQ\d p\.[\d, ]+", label)


@pytest.mark.parametrize(("name", "manager", "label"), [
    ("NOAL", "BRG (formerly Novalpina Capital)",
     "¹ NOAL · BRG (formerly Novalpina Capital)"),
    ("KKR II", "KKR", "¹ KKR II"),
])
def test_fund_label_puts_the_corrected_marker_before_the_name(name, manager, label):
    fund = {"fund_name": name, "manager": manager, "corrected_fields": ["series"]}
    assert fund_label(fund) == label


RUN_DATE = date(2026, 6, 30)


def _wsib(as_of: date | None = date(2026, 6, 30), unmatched: int = 0, **funds: dict) -> list[dict]:
    return [{"lp": "WSIB", "as_of": as_of, "unmatched": unmatched,
             "funds": {k.replace("_", " "): f for k, f in funds.items()}}]


def _operf(**funds: dict) -> list[dict]:
    return [{"lp": "OPERF", "as_of": date(2026, 6, 30), "unmatched": 0,
             "funds": {k.replace("_", " "): f for k, f in funds.items()}}]


def _held(nav: float, *pages: int, parallel: bool = False) -> dict:
    return {"nav_musd": nav, "parallel": parallel, "positions": [
        {"fund_name": f"Vehicle {p}", "source_file": "lp.pdf", "source_page": p} for p in pages]}


SHORTLIST_ALL = {(lp, f"fund {x}"): {"decision": "shortlist", "note": f"{lp} {x}"}
                 for x in "abc" for lp in ("OPERF", "WSIB")}


@pytest.mark.parametrize("make_run", [lambda: SCORED_RUN, _new_run])
def test_other_holders_in_table_and_export(make_run):
    run = make_run()
    rows = ranked_table(run)
    holdings = _operf(fund_c=_held(20.0, 2)) + _wsib(
        fund_c=_held(1474.83, 5, parallel=True), fund_b=_held(140.48, 2, 3), fund_z=_held(9.0, 1))
    table = shortlist_rows(rows, {}, holdings)
    assert [r["Other holders"] for r in table][:2] == ["WSIB 1,474.8*", "WSIB 140.5"]
    assert all(r["Other holders"] == "" for r in table[2:])  # fund a
    # Only a column is added: same funds, same order, same scores.
    assert [{k: v for k, v in r.items() if k != "Other holders"} for r in table] == (
        shortlist_rows(rows, {}))

    md = export_markdown(run, SHORTLIST_ALL, holdings)
    assert "| Source | Other holders | Note |" in md
    assert ("| WSIB $1,474.8M at 2026-06-30, parallel vehicle (Vehicle 5), lp.pdf p.5 |") in md
    assert "| WSIB $140.5M at 2026-06-30, 2 positions, lp.pdf p.2, lp.pdf p.3 |" in md
    assert (f"2 of these {len(rows)} positions are also held by WSIB (report 2026-06-30)." in md)
    assert "| OPERF | Manager fund c |" in md  # the export keeps the Manager column


def _lp_fund(lp: str, key: str, score: float, **extra) -> dict:
    return {**_score(key, 50.0, score), **_position(key, 50.0, corrected_fields=[]), "lp": lp,
            "reasons": ["15 years old", NO_SUCCESSOR], **extra}


OPERF_LP = {"lp": "OPERF", "report_date": "2026-06-30", "candidates": 18,
            "pe_allocation_pct": 23.1, "pe_target_pct": 20.0, "pe_target_note": None}
WSIB_LP = {"lp": "WSIB", "report_date": "2026-06-30", "candidates": 25, "pe_allocation_pct": 26.9,
           "pe_target_pct": 27.0, "pe_target_note": "target for 2026; falls to 23.0% by 2029"}


def _two_lp_run(*lps: dict) -> AgentRun:
    step = _ranking_step(
        _lp_fund("OPERF", "fund a", 0.7),
        _lp_fund("WSIB", "fund a", 0.5, source_file="wsib_2026Q2.pdf", source_page="2, 3"),
        _lp_fund("WSIB", "fund b", 0.4, vintage_source="first_investment",
                 reasons=["13 years old", "evergreen fund"]))
    step.output["lps"] = list(lps or (OPERF_LP, WSIB_LP))
    return _run([step])


def test_fund_at_two_lps_is_two_positions_with_their_own_holder_and_decision():
    run = _two_lp_run()
    holdings = _operf(fund_a=_held(300.0, 7)) + _wsib(fund_a=_held(70.0, 2, parallel=True))
    saved = {("WSIB", "fund a"): {"decision": "shortlist", "note": "WSIB only"}}
    operf, wsib, other = shortlist_rows(ranked_table(run), saved, holdings)
    assert [r["LP"] for r in (operf, wsib, other)] == ["OPERF", "WSIB", "WSIB"]
    # Each row shows the other LP, and both sides are marked as parallel vehicles.
    assert (operf["Other holders"], wsib["Other holders"]) == ("WSIB 70.0*", "OPERF 300.0*")
    assert other["Other holders"] == ""
    assert (operf["Decision"], wsib["Decision"], wsib["Note"]) == ("undecided", "keep", "WSIB only")
    assert (wsib["Score reasons"], other["Score reasons"]) == (
        "15 yrs; no successor", "13 yrs; evergreen")
    line = holders_line(ranked_table(run), holdings, RUN_DATE)
    assert line.startswith("Other holders: 2 of these 3 positions are also held by "
                           "OPERF (report 2026-06-30) or WSIB (report 2026-06-30).")

    md = export_markdown(run, saved, holdings)
    assert "| 2 | Fund A | WSIB |" in md and "| 1 | Fund A |" not in md
    assert "wsib_2026Q2.pdf p.2, 3" in md
    assert NO_SUCCESSOR in md  # the export keeps the full reasons
    assert "2014 (first investment)" in ranking_markdown(run)


def test_lp_lines():
    operf, wsib, untested, ages = lp_lines(_two_lp_run())
    assert operf == ("OPERF: report 2026-06-30 · 18 candidates · private equity 23.1% vs 20.0% "
                     "target")
    assert wsib == ("WSIB: report 2026-06-30 · 25 candidates · private equity 26.9% vs 27.0% "
                    "(target for 2026; falls to 23.0% by 2029)")
    assert "could not be tested" in untested
    assert ages == WSIB_AGE_NOTE  # both LPs in one ranking
    # The note is only for a ranking of both LPs.
    assert lp_lines(_two_lp_run(OPERF_LP, {"lp": "WSIB", "report_date": None}))[1:] == [
        "WSIB: no report on or before 2026-06-30, not ranked"]
    assert WSIB_AGE_NOTE not in lp_lines(_two_lp_run(WSIB_LP))
    assert WSIB_AGE_NOTE not in lp_lines(_two_lp_run(OPERF_LP))
    assert WSIB_AGE_NOTE in export_markdown(_two_lp_run(), {})
    assert lp_lines(_run([])) == []


def test_allocation_is_on_the_lp_line_not_in_the_score_reasons():
    fund = {**_score("fund c", 20.0, 0.9), **_position("fund c", 20.0, corrected_fields=[]),
            "reasons": ["12 years old"]}
    run = _run([_ranking_step(fund)])
    assert lp_lines(run) == [
        "OPERF: report 2026-06-30 · 3 candidates · private equity 23.1% vs 20.0% target"]
    assert shortlist_rows(ranked_table(run), {})[0]["Score reasons"] == "12 yrs"


@pytest.mark.parametrize(("reason", "short"), [
    ("15 years old", "15 yrs"), (NO_SUCCESSOR, "no successor"), ("evergreen fund", "evergreen"),
    ("another reason", "another reason"),
])
def test_short_reason(reason, short):
    assert short_reason(reason) == short


def test_other_holders_line():
    rows = ranked_table(_new_run())
    plain_only = holders_line(rows, _wsib(fund_b=_held(1.0, 2)), RUN_DATE, marker=True)
    assert plain_only == (
        "Other holders: 1 of these 2 positions are also held by WSIB (report 2026-06-30). "
        "NAV in $M. Blank: no current position found.")
    parallel = _wsib(unmatched=3, fund_b=_held(1.0, 2, parallel=True))
    assert holders_line(rows, parallel, RUN_DATE, marker=True).endswith(
        "3 WSIB funds are not matched yet. * parallel vehicle of the same fund.")
    assert "*" not in holders_line(rows, parallel, RUN_DATE)  # the export says it in words
    assert holders_line(rows, [], RUN_DATE) == ""


def test_run_dated_before_every_report_of_the_other_lp():
    run = _new_run().model_copy(update={"as_of": date(2024, 3, 31)})
    holdings = _operf() + _wsib(as_of=None)
    line = "Other holders: no WSIB report on or before 2024-03-31."
    assert holders_line(ranked_table(run), holdings, run.as_of, marker=True) == line
    assert "Other holders" not in shortlist_rows(ranked_table(run), {}, holdings)[0]
    md = export_markdown(run, SHORTLIST_ALL, holdings)
    assert line in md
    assert "| Source | Note |" in md


@pytest.mark.parametrize(("fund", "label"), [
    ({"strategy": "buyout", "vehicle_type": "direct", "is_evergreen": False}, "Buyout"),
    ({"strategy": "buyout", "vehicle_type": "co_investment", "is_evergreen": False},
     "Buyout · co-invest"),
    ({"strategy": "venture", "vehicle_type": "fund_of_funds", "is_evergreen": False},
     "Venture · fund of funds"),
    ({"strategy": "other", "vehicle_type": "secondaries", "is_evergreen": False},
     "Other · secondaries"),
    ({"strategy": "growth", "vehicle_type": "direct", "is_evergreen": True}, "Growth · evergreen"),
    ({"strategy": "buyout", "vehicle_type": "co_investment", "is_evergreen": True},
     "Buyout · co-invest · evergreen"),
    ({"strategy": None, "vehicle_type": None, "is_evergreen": None}, ""),  # old run, no data
    ({}, ""),
])
def test_strategy_label(fund, label):
    assert strategy_label(fund) == label


def test_strategy_shown_in_table_and_export():
    details = {"strategy": "buyout", "vehicle_type": "co_investment", "is_evergreen": False}
    position = _position("fund c", 20.0, corrected_fields=[], **details)
    run = _run([_ranking_step({**_score("fund c", 20.0, 0.9), **position})])
    [row] = shortlist_rows(ranked_table(run), {})
    assert list(row)[2:5] == ["LP", "Region", "Strategy"]
    assert row["Strategy"] == "Buyout · co-inv."
    md = export_markdown(run, {("OPERF", "fund c"): {"decision": "shortlist", "note": ""}})
    assert ("| 1 | Fund C | OPERF | Manager fund c | North America | Buyout · co-invest | 2014 |"
            in md)


def test_candidate_total_ranked_and_unranked_runs():
    assert candidate_total(_new_run()) == 80
    assert candidate_total(SCORED_RUN) == 3
    assert candidate_total(NO_MATCH_RUN) == 0
    assert candidate_total(_run([])) is None


def test_coverage():
    assert coverage(_new_run()) == "Top 2 of 80"
    assert coverage(SCORED_RUN) == "Top 3 of 3"
    assert coverage(NO_MATCH_RUN) == "No matching candidate"
    assert coverage(_run([])) == "No ranking"


def test_decision_labels_cover_the_stored_decisions():
    assert set(DECISION_LABELS) == set(DECISIONS)
    assert len(set(DECISION_LABELS.values())) == len(DECISIONS)


def test_changed_validations_returns_only_rows_that_differ():
    keys = ["fund a", "fund b", "fund c", "fund d"]
    saved = {"fund a": {"decision": "shortlist", "note": "old"},
             "fund b": {"decision": "reject", "note": "too large"}}
    edited = {
        0: {"Decision": "keep"},  # already saved by an earlier edit
        1: {"Note": None},  # cleared: the decision is kept
        2: {"Decision": "drop", "Note": "no"},
        3: {"Note": "call GP"},
    }
    assert changed_validations(keys, edited, saved) == [
        ("fund b", "reject", ""), ("fund c", "reject", "no"), ("fund d", "undecided", "call GP"),
    ]
    assert changed_validations(keys, {}, saved) == []


def test_plain_escapes_dollars():
    assert plain("NAV $10M to $20M") == "NAV \\$10M to \\$20M"


def test_criteria_show_managers_and_tvpi():
    mandate = Mandate(include_managers=["Rhône Capital", "KKR"], exclude_managers=["TPG"],
                      tvpi_min=1.5, tvpi_max=2.0)
    step = _ranking_step()
    step.input = {"managers_asked": {"Rhône Capital": "Rhone", "KKR": "KKR", "TPG": "TPG Capital"}}
    step.output["manager_candidates"] = {"Rhône Capital": 3, "KKR": 0}
    run = _run([step]).model_copy(update={"mandate": mandate})
    applied, _ = criteria(run.mandate, name_details(run))
    assert applied == [
        "TVPI at least (x): 1.5", "TVPI at most (x): 2.0",
        "Managers: Rhône Capital (asked: Rhone; 3 candidates), KKR (0 candidates)",
        "Managers excluded: TPG (asked: TPG Capital)"]
    assert f"- {applied[2]}" in export_markdown(run, {})
    assert name_details(SCORED_RUN) == {}  # runs saved before the filter existed


def test_help_line_names_every_kind_of_filter():
    for word in ("strategy", "region", "vehicle type", "vintage", "age", "NAV", "TVPI", "manager",
                 "fund name"):
        assert word in SUPPORTED


def test_criteria_show_the_funds_asked_for():
    mandate = Mandate(include_managers=["KKR"], include_funds=["rhone v", "cinven vi"])
    step = _ranking_step()
    step.input = {"managers_asked": {"KKR": "KKR"}, "funds_asked": {
        "rhone v": {"name": "Rhône Partners V", "asked": "Rhone V"},
        "cinven vi": {"name": "Sixth Cinven Fund", "asked": "Sixth Cinven Fund"}}}
    step.output |= {"manager_candidates": {"KKR": 2}, "fund_status": {
        "rhone v": {"OPERF": "candidate", "WSIB": "candidate"},
        "cinven vi": {"OPERF": "candidate", "WSIB": "not held"}}}
    run = _run([step]).model_copy(update={"mandate": mandate})
    applied, _ = criteria(run.mandate, name_details(run))
    funds = ("Rhône Partners V (asked: Rhone V; 2 candidates), "
             "Sixth Cinven Fund (1 candidate; WSIB: not held)")
    assert applied == ["Managers: KKR (2 candidates)", f"Or funds: {funds}"]
    assert f"- Or funds: {funds}" in export_markdown(run, {})
    alone = mandate.model_copy(update={"include_managers": []})
    assert criteria(alone, name_details(run))[0] == [f"Funds: {funds}"]


def test_caption_explains_the_marker_only_when_a_row_has_it():
    fund = {**_score("x", 50.0, 0.7), **_position("x", 50.0, corrected_fields=["region"])}
    rows = ranked_table(_run([_ranking_step(fund)]))
    assert corrected_caption(rows) == "¹: classification corrected by hand"
    assert shortlist_rows(rows, {})[0]["Fund"].startswith("¹ ")
    plain = {**fund, "corrected_fields": []}
    assert corrected_caption(ranked_table(_run([_ranking_step(plain)]))) == ""


def test_app_ranks_all_lps_by_default():
    choices = lp_choices(["OPERF", "WSIB"])
    assert choices == {"OPERF": ("OPERF",), "WSIB": ("WSIB",), "All": ("OPERF", "WSIB")}
    assert choices[APP_LP_DEFAULT] == ("OPERF", "WSIB") == ALL_LPS


def test_other_holders_show_that_operf_sold_the_fund():
    run = _two_lp_run()
    holdings = [{**_operf()[0], "sold": {"fund b": date(2021, 3, 31)}}] + _wsib()
    rows = ranked_table(run)
    table = shortlist_rows(rows, {}, holdings)
    assert [r["Other holders"] for r in table] == ["", "", "OPERF sold"]
    # Context only: same funds, same order, same scores.
    assert [r["Score"] for r in table] == [r["Score"] for r in shortlist_rows(rows, {})]
    line = holders_line(rows, holdings, RUN_DATE)
    assert ("OPERF sold: OPERF's reports mark the fund sold; the export gives the first report "
            "that marks it. Context only: the score does not change.") in line
    assert line.endswith("Blank: no current position found.")
    assert "| OPERF sold (first marked 2021Q1) |" in export_markdown(run, {
        ("WSIB", "fund b"): {"decision": "shortlist", "note": ""}}, holdings)


def test_caption_mentions_sales_only_when_a_row_shows_one():
    run = _two_lp_run()
    line = holders_line(ranked_table(run), _operf() + _wsib(), RUN_DATE)
    assert "sold" not in line


def test_tie_note_only_when_two_rows_shown_have_the_same_score():
    rows = ranked_table(SCORED_RUN)  # fund b and fund a: 0.7, ordered by NAV (80, then 50)
    assert [(r["fund_key"], r["score"], r["nav_musd"]) for r in rows[1:]] == [
        ("fund b", 0.7, 80.0), ("fund a", 0.7, 50.0)]
    assert tie_note(rows) == "Equal scores are ordered by NAV, largest first."
    assert tie_note(rows[:2]) == ""
    both = {("OPERF", k): {"decision": "shortlist", "note": ""} for k in ("fund a", "fund b")}
    assert "Equal scores are ordered by NAV, largest first." in export_markdown(SCORED_RUN, both)
    one = {("OPERF", "fund a"): {"decision": "shortlist", "note": ""}}
    assert "Equal scores" not in export_markdown(SCORED_RUN, one)
