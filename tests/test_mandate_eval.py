from pathlib import Path
from types import SimpleNamespace

import pytest

from eval.mandate_eval import (
    compare,
    evaluate_case,
    load_cases,
    nearest_rank,
    render_markdown,
    report_path,
)
from src.agent import PRICES_AS_OF
from src.schemas import Mandate

EMPTY = {
    "vintage_min": None, "vintage_max": None, "age_min_years": None, "age_max_years": None,
    "nav_min_musd": None, "nav_max_musd": None, "strategies": [], "vehicle_types": [],
    "regions": [], "exclude_strategies": [], "exclude_vehicle_types": [], "exclude_regions": [],
}
PRICES = {"test-model": (3.0, 15.0)}


def _expected(**fields) -> dict:
    return {**EMPTY, **fields}


class FakeClient:
    """messages.parse returns the scripted Mandates in order, or raises an exception."""

    def __init__(self, outputs: list):
        self.outputs = list(outputs)
        self.messages = SimpleNamespace(parse=self._parse)

    def _parse(self, **kwargs):
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(parsed_output=out, stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=500, output_tokens=50))


def test_exact_match_passes():
    expected = _expected(vintage_min=2014, vintage_max=2018, nav_min_musd=100.0,
                         strategies=["buyout"])
    result = compare(expected, [], Mandate(**expected))
    assert result == {"diffs": {}, "added": []}


def test_set_fields_ignore_order():
    expected = _expected(strategies=["venture", "growth"], regions=["europe", "asia"])
    got = Mandate(strategies=["growth", "venture"], regions=["asia", "europe"])
    assert compare(expected, [], got)["diffs"] == {}


def test_missing_unsupported_keyword_fails():
    expected = _expected(strategies=["buyout"], regions=["europe"])
    got = Mandate(strategies=["buyout"], regions=["europe"],
                  unsupported_criteria=["Sector focus requested"])
    diffs = compare(expected, ["healthcare"], got)["diffs"]
    assert diffs == {"unsupported_criteria": (["healthcare"], ["Sector focus requested"])}

    got_ok = got.model_copy(update={"unsupported_criteria": ["HEALTHCARE sector"]})
    assert compare(expected, ["healthcare"], got_ok)["diffs"] == {}


def test_extra_filled_field_is_an_added_criterion():
    expected = _expected(strategies=["buyout"])
    got = Mandate(strategies=["buyout"], nav_min_musd=10.0,
                  unsupported_criteria=["something"])
    result = compare(expected, [], got)
    assert result["added"] == ["nav_min_musd", "unsupported_criteria"]
    assert set(result["diffs"]) == {"nav_min_musd", "unsupported_criteria"}


def test_exclusions_are_compared_as_sets_and_invented_ones_reported():
    expected = _expected(exclude_regions=["global", "asia"])
    assert compare(expected, [], Mandate(exclude_regions=["asia", "global"]))["diffs"] == {}

    result = compare(_expected(), [], Mandate(exclude_strategies=["venture"]))
    assert set(result["diffs"]) == {"exclude_strategies"}
    assert result["added"] == ["exclude_strategies"]


def test_report_path_depends_on_model_prompt_and_input():
    prompt = Path("prompts/mandate_v3.md")
    names = [report_path("m", prompt, Path(f"data/eval/{name}.jsonl")).name
             for name in ("mandates", "mandates_exclusions")]
    assert names == ["mandate_eval_m_mandate_v3_mandates.md",
                     "mandate_eval_m_mandate_v3_mandates_exclusions.md"]


def test_parse_error_is_reported_not_raised():
    cases = [
        {"id": 1, "text": "Buyout funds", "expected": _expected(strategies=["buyout"]),
         "unsupported_keywords": []},
        {"id": 2, "text": "Venture funds", "expected": _expected(strategies=["venture"]),
         "unsupported_keywords": []},
    ]
    client = FakeClient([ValueError("mandate not parsed"), Mandate(strategies=["venture"])])
    results = [evaluate_case(c, client, "test-model", prices=PRICES) for c in cases]

    assert results[0]["ok"] is False
    assert results[0]["error"] == "ValueError: mandate not parsed"
    assert results[1]["ok"] is True
    assert results[1]["cost_usd"] == (500 * 3.0 + 50 * 15.0) / 1_000_000

    md = render_markdown(results, "test-model", "mandate_v2")
    assert md.startswith("# Mandate parsing evaluation: test-model, prompt mandate_v2")
    assert "| 1 | Buyout funds | ERROR: ValueError: mandate not parsed |" in md
    assert "| strategies | 1/2 |" in md
    assert "- Mandates fully correct: 1/2" in md
    assert "- Parse errors: 1" in md


def test_nearest_rank_quantiles():
    values = [0.5, 0.1, 0.4, 0.2, 0.3]
    assert nearest_rank(values, 0.5) == 0.3
    assert nearest_rank(values, 0.95) == 0.5
    assert nearest_rank([], 0.5) is None


def test_managers_are_compared_whatever_the_writing():
    expected = {"include_managers": ["KKR", "Rhône Capital"]}
    assert compare(expected, [], Mandate(include_managers=["Rhone", "KKR"]))["diffs"] == {}
    for wrong in (["KKR"], ["KKR", "Apollo"], []):
        assert "include_managers" in compare(expected, [], Mandate(include_managers=wrong))["diffs"]


def test_a_field_the_case_does_not_name_must_stay_empty():
    result = compare({"strategies": ["buyout"]}, [],
                     Mandate(strategies=["buyout"], tvpi_min=1.5, include_managers=["KKR"]))
    assert set(result["diffs"]) == {"tvpi_min", "include_managers"}
    assert set(result["added"]) == {"tvpi_min", "include_managers"}


@pytest.mark.parametrize("name", ["mandates", "mandates_exclusions", "mandates_v5", "mandates_v6",
                                  "mandates_heldout_v7"])
def test_expected_outputs_are_valid_mandates(name):
    cases = load_cases(Path(f"data/eval/{name}.jsonl"))
    assert len({c["id"] for c in cases}) == len(cases)
    for case in cases:
        assert set(case["expected"]) <= set(Mandate.model_fields)
        Mandate(**case["expected"])


def test_funds_are_compared_without_generic_words():
    expected = {"include_funds": ["KKR Asian", "Rhone V"]}
    assert compare(expected, [], Mandate(
        include_funds=["Rhône Partners V", "KKR Asian funds"]))["diffs"] == {}
    for wrong in (["Rhone V"], ["KKR Asian", "Rhone IV"]):
        assert "include_funds" in compare(expected, [], Mandate(include_funds=wrong))["diffs"]


def test_report_says_one_case_is_noise_and_costs_are_indicative():
    md = render_markdown([], "test-model", "mandate_v7")
    assert "a difference of one case between two reports is within noise" in md
    assert "Costs are indicative" in md and f"as of {PRICES_AS_OF}" in md
