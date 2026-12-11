from types import SimpleNamespace

from eval.mandate_eval import compare, evaluate_case, nearest_rank, render_markdown
from src.schemas import Mandate

EMPTY = {
    "vintage_min": None, "vintage_max": None, "age_min_years": None, "age_max_years": None,
    "nav_min_musd": None, "nav_max_musd": None, "strategies": [], "vehicle_types": [],
    "regions": [],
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
