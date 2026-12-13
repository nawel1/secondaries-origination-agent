from collections import Counter

import pytest

from eval.make_match_sheet import (
    COLUMNS,
    NOT_BLIND,
    RULES,
    first_word,
    pick_held_out,
    pick_rows,
)

HARD = {
    "vehicle_letter": "Acme Fund VII-{}, L.P.", "ordinal_word": "Acme {} Sixth Fund",
    "extra_row": "Acme Fund {}, L.P. - WSIB Secondary", "no_number": "Acme {} Partners, L.P.",
    "abbreviation": "OCM Fund {}", "no_date": "Acme Future {} 9",
}


def _rows() -> list[dict]:
    def row(name, date="2020-01-31"):
        return {"lp": "WSIB", "fund_name": name, "initial_investment_date": date,
                "commitment_musd": 10.0, "source_file": "w.pdf", "source_page": 2}
    rows = [row(t.format(x), None if rule == "no_date" else "2020-01-31")
            for rule, t in HARD.items() for x in "ABC"]
    rows += [row(f"Acme Growth {i}") for i in range(30)] + [row(f"Zeta {i}") for i in range(10)]
    return rows + [row("Stone Point Fund IX, L.P."), row("Evergreen II, L.P.")]


def test_sheet_has_the_planned_samples_and_shows_no_answer():
    rows = pick_rows(_rows(), {"acme", "stone", "evergreen"})
    assert Counter(r["sample"] for r in rows) == {
        "random_shared": 20, "random_other": 8, "hard": 12}
    assert Counter(r["rule"] for r in rows if r["rule"]) == dict.fromkeys(RULES, 2)
    assert len({r["fund_name"] for r in rows}) == 40
    for r in rows:
        assert list(r) == COLUMNS
        assert r["operf_fund_key"] == r["match_type"] == r["unsure"] == r["note"] == ""
        if r["sample"] == "random_other":
            assert r["fund_name"].startswith(("Zeta", "OCM"))
    assert rows == pick_rows(_rows(), {"acme", "stone", "evergreen"})  # seeded


def test_funds_already_discussed_are_never_picked():
    names = {r["fund_name"] for r in pick_rows(_rows(), {"acme", "stone", "evergreen"})}
    assert not names & {"Stone Point Fund IX, L.P.", "Evergreen II, L.P."}


@pytest.mark.parametrize(("name", "excluded"), [
    ("GTCR Fund XII, L.P.", True), ("GTCR Fund XIII, L.P.", False),
    ("KKR European Fund V, L.P.", True), ("KKR European Fund IV, L.P.", False),
    ("Silver Lake Partners VI, L.P.", True), ("Silver Lake Partners V, L.P.", False),
    ("Evergreen Pacific Partners II, L.P.", False),
])
def test_exclusions_are_exact(name, excluded):
    assert bool(NOT_BLIND.search(name)) is excluded


@pytest.mark.parametrize(("name", "no_number"), [
    ("Palamon European Equity, L.P.", True), ("Oaktree Opportunities Fund Xb, L.P.", False),
    ("KKR 1993 Fund", False), ("Cinven Third Fund", False), ("TA XIV, L.P.", False),
])
def test_no_number_rule(name, no_number):
    assert bool(RULES["no_number"]({"fund_name": name})) is no_number


def test_first_word():
    assert first_word("The Eighth Cinven Fund") == "eighth"
    assert first_word("KKR Asian Fund, L.P.") == "kkr"


def test_held_out_sheet_leaves_out_every_fund_already_seen():
    rows = _rows() + [{**_rows()[0], "fund_name": n} for n in
                      ("Cinven Fund", "Acme Labelled", "Acme Left To Claude")]
    words = {"acme", "stone", "evergreen", "cinven"}
    excluded = {"Acme Labelled", "Acme Left To Claude"}
    picked = pick_held_out(rows, words, excluded)
    names = {r["fund_name"] for r in picked}
    assert Counter(r["sample"] for r in picked) == {"random_shared": 14, "random_other": 6}
    assert not names & (excluded | {"Cinven Fund", "Stone Point Fund IX, L.P."})
    assert all(list(r) == COLUMNS and r["operf_fund_key"] == "" for r in picked)
    assert picked == pick_held_out(rows, words, excluded)
