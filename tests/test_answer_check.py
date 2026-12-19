from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from eval import answer_check
from eval.answer_check import ERRORS, TO_READ, check_answer, render_markdown
from src.agent import AgentRun, AgentStep
from src.extract import load_prompt
from src.runs import init_runs_db, save_run
from src.schemas import Mandate

OPERF, WSIB = "operf_pe_2026Q2.pdf", "wsib_2026Q2.pdf"


def _fund(lp: str, name: str, vintage: int, nav: float, page: int, source: str = OPERF) -> dict:
    return {"lp": lp, "fund_name": name, "manager": name.split()[0] + " Capital",
            "vintage": vintage, "nav_musd": nav, "tvpi_computed": 2.09, "score": 0.656,
            "commitment_musd": 250.0, "contributed_musd": 257.3, "distributed_musd": 281.7,
            "age_signal": 0.86, "non_reup_signal": 1.0, "source_file": source,
            "source_page": page, "reasons": ["11 years old"]}


def _run(answer: str) -> AgentRun:
    ranking = {"as_of": "2026-06-30", "total_candidates": 43, "lps": [
        {"lp": "OPERF", "report_date": "2026-06-30", "candidates": 18, "pe_allocation_pct": 23.1,
         "pe_target_pct": 20.0, "pe_target_note": None},
        {"lp": "WSIB", "report_date": "2026-06-30", "candidates": 25, "pe_allocation_pct": 26.9,
         "pe_target_pct": 27.0, "pe_target_note": "target for 2026; falls to 23.0% by 2029"}],
        "funds": [_fund("OPERF", "Rhône Partners V", 2015, 256.5, 7),
                  _fund("OPERF", "MBK Partners Fund IV", 2017, 199.9, 5),
                  _fund("OPERF", "Capital International Private Equity Fund VI", 2011, 2.5, 2)]}
    history = {"manager": "KKR", "similar_managers": [], "funds": [
        {"lp": "WSIB", "fund_name": "KKR Asian Fund IV SCSp", "vintage": 2021,
         "series_number": 4, "latest_nav_musd": 494.236, "first_sold_as_of": "2021-03-31",
         "source_file": WSIB, "source_page": 3}]}
    return AgentRun(
        run_id="r", started_at=datetime(2026, 12, 14, tzinfo=UTC), model="m",
        agent_prompt="agent_v6",
        mandate_text="Buyout, at least 8 years old, NAV above $50M",
        mandate=Mandate(strategies=["buyout"], age_min_years=8, nav_min_musd=50.0),
        as_of=date(2026, 6, 30), answer=answer, steps=[
            AgentStep(name="score_positions", input={"lps": ["OPERF", "WSIB"]}, output=ranking,
                      duration_s=0.1),
            AgentStep(name="get_manager_history", input={}, output=history, duration_s=0.1)])


def _found(answer: str) -> list[tuple[str, str]]:
    return [(f.kind, f.value) for f in check_answer(_run(answer))[0]]


@pytest.mark.parametrize("answer", [
    ("**Rhône Partners V (OPERF).** 11 years old, NAV $256.5M, TVPI 2.09 "
     "(operf_pe_2026Q2.pdf, p. 7)."),
    "**Rhône Partners V**\n\n- NAV is $256.5M, rank 1, score 0.66.\n- $281.7M on $257.3M.",
    "WSIB holds KKR Asian Fund IV (2021, NAV $494.2M, wsib_2026Q2.pdf p.3), sold 2021-03-31.",
    "OPERF is at 23.1% against a 20.0% target. WSIB's falls to 23.0% by 2029.",
    "Criteria: at least 8 years old, NAV above $50M. 43 candidates.",
    # A name made of common words still names its fund.
    ("**Capital International Private Equity Fund VI** has a NAV of $2.5M "
     "(operf_pe_2026Q2.pdf, p. 2)."),
    "This is the highest-ranked position.",
])
def test_correct_answers_raise_nothing(answer):
    assert _found(answer) == []


@pytest.mark.parametrize(("answer", "finding"), [
    ("Rhône Partners V is nearly 80% distributed.", ("percentage not in the data", "80")),
    ("Rhône Partners V was first invested in 2014.", ("figure not in the data", "2014")),
    ("Rhône Partners V has a NAV of $256.4M.", ("figure not in the data", "256.4")),
    ("MBK Partners Fund IV has a NAV of $256.5M.", ("figure of another fund", "256.5")),
    ("Rhône Partners V was sold on 2025-12-31.", ("date not in the data", "2025-12-31")),
    ("Rhône Partners V (operf_pe_2026Q2.pdf, p. 5).",
     ("citation of another fund", "operf_pe_2026Q2.pdf p.5")),
    ("OPERF is at 23.1% against a 20.0% target (operf_pe_2026Q2.pdf).",
     ("allocation cited to a report", OPERF)),
    ("Rhône Partners V has a tvpi_computed of 2.09.", ("internal field name", "tvpi_computed")),
    ("Rhône Partners V is the oldest.", ("comparison or group statement", "oldest")),
    ("These funds are 9 to 11 years old.", ("comparison or group statement", "9 to 11 years")),
    ("It is a 2017 fund, an earlier, more active vintage.",
     ("comparison or group statement", "earlier, more active vintage")),
    ("OPERF stopped investing with Rhône.", ("decision of the LP", "stopped investing")),
])
def test_each_kind_of_problem_is_found(answer, finding):
    assert finding in _found(answer)
    assert finding[0] in {**ERRORS, **TO_READ}


@pytest.mark.parametrize("written", ["31 March 2021", "March 31, 2021", "March 2021"])
def test_date_written_in_words_is_checked_as_a_date(written):
    assert _found(f"KKR Asian Fund IV was first marked sold as of {written}.") == []


def test_wrong_date_written_in_words_is_an_error():
    assert _found("KKR Asian Fund IV was first marked sold as of 30 June 2022.") == [
        ("date not in the data", "30 June 2022")]


@pytest.mark.parametrize("answer", [
    # Both were missed at first (agent_v6, mandates 4 and 6).
    "A PE allocation of 23.1% against a 20.0% target (OPERF report, operf_pe_2026Q2.pdf, p. 7).",
    'The reason "PE allocation 23.1% vs 20.0% target" from OPERF\'s report (operf_pe_2026Q2.pdf).',
])
def test_allocation_citation_is_found_behind_a_few_words(answer):
    assert ("allocation cited to a report", OPERF) in _found("Rhône Partners V. " + answer)


def test_citation_of_another_figure_after_the_allocation_is_not_an_error():
    answer = ("Rhône Partners V: 23.1% against a 20.0% target, with a NAV of $256.5M "
              "(operf_pe_2026Q2.pdf, p. 7).")
    assert _found(answer) == []


def test_bullets_are_about_the_fund_of_their_heading():
    answer = ("**MBK Partners Fund IV**\n- NAV is $256.5M.\n\n"
              "**Rhône Partners V**\n- NAV is $256.5M.")
    assert _found(answer) == [("figure of another fund", "256.5")]


def test_report_separates_errors_from_what_must_be_read():
    findings, counts = check_answer(_run("Rhône Partners V is the oldest, 80% distributed."))
    report = render_markdown([{"group": "m, agent_v5 (OPERF)", "mandate": "Buyout | x",
                               "findings": findings, "counts": counts}], Path("data/x.db"))
    assert "| m, agent_v5 (OPERF) | 1 | 1 | 0 | 1 | 1 | 1 |" in report
    assert report.index("Percentage not in the data (1)") < report.index("## To read")
    assert report.index("## To read") < report.index("Comparison or group statement (1)")
    assert "Buyout \\| x" in report


def test_main_reads_the_chosen_database_and_skips_runs_without_notes(tmp_path, monkeypatch):
    db, out = tmp_path / "runs.db", tmp_path / "check.md"
    conn = init_runs_db(db)
    save_run(conn, _run("Rhône Partners V is nearly 80% distributed."))
    save_run(conn, _run("").model_copy(update={"run_id": "n", "status": "no_criteria",
                                              "steps": []}))
    conn.close()
    monkeypatch.setattr("sys.argv", ["x", "--runs-db", str(db), "--out", str(out)])
    answer_check.main()
    assert ("| m, agent_v6 (OPERF + WSIB) | 1 | 1 | 0 | 1 | 1 | 0 |"
            in out.read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["agent_v6", "agent_v7"])
def test_agent_prompt_gives_no_example_year_and_forbids_calculations(name):
    prompt = load_prompt(Path(f"prompts/{name}.md"))
    assert "2014" not in prompt
    assert "Never calculate" in prompt


def test_a_negative_figure_is_rounded_as_its_value():
    run = _run("TowerBrook Investors VII has a NAV of -$0.4M (wsib_2026Q2.pdf, p. 4).")
    run.steps[1].output["funds"].append(
        {"lp": "WSIB", "fund_name": "TowerBrook Investors VII, L.P.", "vintage": 2026,
         "series_number": 7, "latest_nav_musd": -0.446735, "first_sold_as_of": None,
         "source_file": WSIB, "source_page": 4})
    assert check_answer(run)[0] == []
    run.answer = run.answer.replace("-$0.4M", "$0.4M")  # the sign is checked too
    assert [(f.kind, f.value) for f in check_answer(run)[0]] == [("figure not in the data", "0.4")]


def test_a_hyphen_between_two_figures_is_not_a_minus_sign():
    # 256.5 is read as positive: only 255, which is not in the data, is found.
    assert _found("Rhône Partners V: NAV $255-256.5M.") == [("figure not in the data", "255")]


def test_report_states_what_the_check_cannot_prove():
    md = render_markdown([], Path("data/runs.db"))
    assert "within noise" in md
    assert "even if it is quoted under the wrong label" in md
