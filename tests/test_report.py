from datetime import UTC, date, datetime

import pytest

from src.agent import AgentRun, AgentStep
from src.report import (
    DECISION_LABELS,
    candidate_total,
    changed_validations,
    coverage,
    criteria,
    export_markdown,
    plain,
    ranked_table,
    ranking_markdown,
    region_notes,
    shortlist_rows,
    split_reasons,
)
from src.runs import DECISIONS, init_runs_db, load_run, save_run
from src.schemas import Mandate


def _position(fund_key: str, nav: float, **extra) -> dict:
    return {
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
        "allocation_pressure": 0.4,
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


SCORED_RUN = _run([
    AgentStep(name="search_positions", input={"mandate": {}}, duration_s=0.1, output={
        "as_of": "2026-06-30", "total": 3, "truncated": False,
        "positions": [
            _position("fund a", 50.0, corrected_fields=["series"]),
            _position("fund b", 80.0),  # older run: no corrected_fields
            _position("fund c", 20.0, corrected_fields=[]),
        ],
    }),
    AgentStep(name="score_positions", input={"fund_keys": ["fund x"]}, duration_s=0.1,
              error="ValueError: not candidates"),
    AgentStep(name="score_positions", input={"fund_keys": ["fund a", "fund b", "fund c"]},
              duration_s=0.1,
              output=[_score("fund b", 80.0, 0.7), _score("fund a", 50.0, 0.7),
                      _score("fund c", 20.0, 0.9)]),
], answer="Fund Z is the best match.")

NO_MATCH_RUN = _run([
    AgentStep(name="search_positions", input={"mandate": {}}, duration_s=0.1,
              output={"as_of": "2026-06-30", "total": 0, "truncated": False, "positions": []}),
], answer="No fund matches.")


def test_ranked_table_from_stored_run(tmp_path):
    conn = init_runs_db(tmp_path / "runs.db")
    save_run(conn, SCORED_RUN)
    rows = ranked_table(load_run(conn, "run-1"))

    # score desc, then NAV desc on ties; never from the answer text ("Fund Z")
    assert [r["fund_key"] for r in rows] == ["fund c", "fund b", "fund a"]
    assert [r["rank"] for r in rows] == [1, 2, 3]
    top = rows[0]
    assert top["manager"] == "Manager fund c"
    assert (top["source_file"], top["source_page"]) == ("operf_pe_2026Q2.pdf", 2)
    assert top["tvpi_computed"] == 1.5
    assert top["reasons"][0] == "12 years old"
    assert rows[2]["corrected_fields"] == ["series"]
    assert rows[1]["corrected_fields"] == []


def _ranking_step(*funds: dict) -> AgentStep:
    """A score_positions step as saved since the tool ranks every candidate."""
    return AgentStep(name="score_positions", input={"mandate": {}}, duration_s=0.1, output={
        "as_of": "2026-06-30", "total_matched": 90, "total_candidates": 80, "funds": list(funds),
    })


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
    report = export_markdown(run, {"fund c": {"decision": "shortlist", "note": "call"}})
    assert "| 1 | Fund C (series corrected by hand) | Manager fund c |" in report
    assert "operf_pe_2026Q2.pdf p.2" in report


def test_ranked_table_empty_without_score_step():
    assert ranked_table(NO_MATCH_RUN) == []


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


KEPT = "Global funds are kept: they may have some exposure to the excluded regions."
OTHER = 'Region "Other" means Latin America in this portfolio.'


@pytest.mark.parametrize(("mandate", "notes"), [
    (Mandate(exclude_regions=["north_america"]), [KEPT]),
    (Mandate(regions=["global"], exclude_regions=["asia"]), [KEPT]),
    (Mandate(exclude_regions=["asia", "global"]), []),  # global excluded by name
    (Mandate(regions=["europe"], exclude_regions=["asia"]), []),  # global already out
    (Mandate(regions=["other"]), [OTHER]),
    (Mandate(exclude_regions=["other"]), [OTHER, KEPT]),
    (Mandate(exclude_strategies=["other"]), []),  # strategy "other" is not a region
    (Mandate(regions=["asia"]), []),
    (None, []),
])
def test_region_notes_only_when_relevant(mandate, notes):
    assert region_notes(mandate) == notes
    md = export_markdown(_run([]).model_copy(update={"mandate": mandate}), {})
    assert [n for n in (OTHER, KEPT) if n in md] == notes


def test_export_markdown_with_shortlisted_funds():
    validations = {
        "fund a": {"decision": "shortlist", "note": "call GP | ask for discount"},
        "fund b": {"decision": "reject", "note": "too large"},
        "fund c": {"decision": "shortlist", "note": ""},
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
    assert lines[0] == "| # | Fund | Manager | Vintage | NAV ($M) | Score | Reasons | Source |"
    assert lines[2].startswith("| 1 | Fund C | Manager fund c | 2014 | 20.0 | 0.90 | 12 years old;")
    assert lines[4].endswith("| operf_pe_2026Q2.pdf p.2 |")
    assert len(lines) == 5
    assert ranking_markdown(NO_MATCH_RUN) == ""


def test_export_markdown_without_shortlisted_funds():
    md = export_markdown(NO_MATCH_RUN, {})
    assert "No fund shortlisted." in md
    assert "| # | Fund |" not in md


# App table

ALLOCATION = "PE allocation 23.1% vs 20.0% target"
NO_SUCCESSOR = "no successor fund of the series in the portfolio"


def _reasons(*per_fund: list[str]) -> list[dict]:
    return [{"reasons": list(reasons)} for reasons in per_fund]


def test_split_reasons_moves_only_reasons_shared_by_every_fund():
    shared, own = split_reasons(_reasons(
        ["12 years old", NO_SUCCESSOR, ALLOCATION],
        ["11 years old", ALLOCATION],
        ["12 years old", NO_SUCCESSOR, ALLOCATION],
    ))
    assert shared == [ALLOCATION]
    assert own == [["12 years old", NO_SUCCESSOR], ["11 years old"], ["12 years old", NO_SUCCESSOR]]


def test_split_reasons_several_shared_keep_their_order():
    shared, own = split_reasons(_reasons(
        ["12 years old", NO_SUCCESSOR, ALLOCATION], ["11 years old", NO_SUCCESSOR, ALLOCATION]))
    assert shared == [NO_SUCCESSOR, ALLOCATION]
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
    saved = {"fund b": {"decision": "shortlist", "note": "call GP"}}
    first, second = shortlist_rows(ranked_table(_new_run()), saved)
    assert first == {
        "#": 1, "Fund": "Fund C (corrected)", "Manager": "Manager fund c",
        "Region": "North America", "Vintage": 2014, "NAV $M": 20.0, "TVPI": 1.5, "Score": 0.9,
        "Why": "12 years old", "Source": "operf_pe_2026Q2.pdf p.2",
        "Decision": "undecided", "Note": "",
    }
    assert (second["Fund"], second["Why"]) == ("Fund B", "9 years old")
    assert (second["Decision"], second["Note"]) == ("keep", "call GP")


def test_shortlist_rows_old_run_takes_details_from_the_search():
    rows = shortlist_rows(ranked_table(SCORED_RUN), {"fund a": {"decision": "reject", "note": ""}})
    assert [(r["#"], r["Fund"], r["Region"], r["Decision"]) for r in rows] == [
        (1, "Fund C", "North America", "undecided"),
        (2, "Fund B", "North America", "undecided"),
        (3, "Fund A (corrected)", "North America", "drop"),
    ]


def test_candidate_total_new_old_and_unranked_runs():
    assert candidate_total(_new_run()) == 80
    assert candidate_total(SCORED_RUN) == 3
    assert candidate_total(NO_MATCH_RUN) == 0
    assert candidate_total(_run([])) is None


def test_coverage_never_calls_a_partial_old_ranking_the_top():
    assert coverage(_new_run()) == "Top 2 of 80"
    assert coverage(SCORED_RUN) == "Top 3 of 3"
    assert coverage(NO_MATCH_RUN) == "No matching candidate"
    assert coverage(_run([])) == "No ranking"
    search, _, scores = SCORED_RUN.steps
    partial = _run([search, scores.model_copy(update={"output": scores.output[:2]})])
    assert coverage(partial) == "2 of 3 candidates ranked (older run, may miss better funds)"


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
