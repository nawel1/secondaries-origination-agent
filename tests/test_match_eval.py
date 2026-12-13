import pytest

from eval.match_eval import METHODS, render_set, score, validate_labels


def _row(name, key, kind="", sample="random_shared", unsure=""):
    return {"lp": "WSIB", "fund_name": name, "operf_fund_key": key, "match_type": kind,
            "sample": sample, "unsure": unsure}


def _answer(key=None, kind=None):
    return {"fund_key": key, "match_type": kind}


ROWS = [_row("A", "a", "same"), _row("B", "b", "parallel_vehicle"), _row("C", "c", "same"),
        _row("D", "d", "same"), _row("E", "none"), _row("F", "none", sample="hard")]
ANSWERS = {"A": _answer("a", "same"), "B": _answer("b", "same"), "C": _answer("x", "same"),
           "D": _answer(), "E": _answer("e", "same"), "F": _answer()}


def test_score_separates_the_kinds_of_error():
    assert score(ROWS, ANSWERS) == {"held": 4, "matched": 4, "correct": 2, "wrong_fund": 1,
                                    "not_held": 1, "type_ok": 1}


def test_method_with_a_missing_answer_is_not_scored():
    assert score(ROWS, {**ANSWERS, "A": None}) is None


def test_report_shows_three_methods_and_leaves_out_unsure_rows():
    rows = [*ROWS, _row("U", "", unsure="yes")]
    missing = dict.fromkeys([r["fund_name"] for r in rows])
    answers = {METHODS[0]: {**ANSWERS, "U": _answer()}, METHODS[1]: missing,
               METHODS[2]: {**ANSWERS, "U": _answer()}}
    proposed = {r["fund_name"]: {r["operf_fund_key"]} for r in rows}
    report = "\n".join(render_set("Sheet", rows, answers, proposed, {"D"}))
    assert "| | Code only | Claude only | Code + Claude |" in report
    assert "| Precision (matches that are right) | 2/4 (50%) | not run | 2/4 (50%) |" in report
    assert "6 funds (1 unsure, left out), 4 held by OPERF" in report
    assert "| Code only | D | d same | none (left to Claude) |" in report


@pytest.mark.parametrize("row", [
    _row("A", ""), _row("A", "unknown", "same"), _row("A", "a"), _row("A", "none", "same"),
])
def test_invalid_labels_raise(row):
    with pytest.raises(ValueError, match="invalid labels"):
        validate_labels([row], {"a"})


def test_valid_labels_pass():
    validate_labels([_row("A", "a", "same"), _row("B", "none"), _row("C", "", unsure="yes")], {"a"})
