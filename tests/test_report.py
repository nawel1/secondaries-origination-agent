from datetime import UTC, date, datetime

from src.agent import AgentRun, AgentStep
from src.report import (
    criteria,
    export_markdown,
    fund_name_html,
    ranked_table,
    ranking_markdown,
)
from src.runs import init_runs_db, load_run, save_run
from src.schemas import Mandate


def _position(fund_key: str, nav: float, **extra) -> dict:
    return {
        "fund_key": fund_key,
        "fund_name": fund_key.title(),
        "vintage": 2014,
        "manager": "Manager " + fund_key,
        "nav_musd": nav,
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


def test_fund_name_html_without_correction_is_escaped_name_only():
    assert fund_name_html("Fund <A> & Co", []) == "Fund &lt;A&gt; &amp; Co"


def test_fund_name_html_escapes_name_and_tooltip():
    out = fund_name_html('<script>alert(1)</script> "Fund"', ['series"><img src=x onerror=1>'])

    assert "<script>" not in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &quot;Fund&quot;" in out
    # the tooltip cannot close the title attribute or open a tag
    assert 'title="series&quot;&gt;&lt;img src=x onerror=1&gt; corrected by hand"' in out
    assert "<img" not in out
    assert out.count("<span") == 1 and out.endswith(">corrected</span>")
