import pytest

from src.manager_filter import match_manager, read_aliases, resolve_managers
from src.schemas import Mandate

MANAGERS = {
    "Accel-KKR", "Affinity Equity Partners", "Alvarez & Marsal Capital",
    "Baring Private Equity Asia", "Blackstone", "Boston Ventures", "Morgan Stanley",
    "Olympus Partners", "Phoenix Partners",
    "BRG (formerly Novalpina Capital)", "Capital International", "Carlyle Group",
    "Clayton, Dubilier & Rice", "General Atlantic", "General Catalyst", "Green Mountain Partners",
    "KKR", "Leonard Green & Partners", "Oak Hill Advisors", "Oak Hill Capital",
    "Oak Investment Partners", "Providence Equity Partners", "PSG", "Rhône Capital",
    "Southern Cross Group", "TPG", "Union Square Ventures", "Unknown", "Warburg Pincus",
}
OAK = ["Oak Hill Advisors", "Oak Hill Capital", "Oak Investment Partners"]
ALIASES = read_aliases()


@pytest.mark.parametrize(("asked", "found"), [
    ("Rhône Capital", ["Rhône Capital"]),
    ("rhone capital", ["Rhône Capital"]),
    ("Rhone", ["Rhône Capital"]),
    ("Rhône Partners", ["Rhône Capital"]),
    ("Affinity", ["Affinity Equity Partners"]),
    ("Blackstone Group", ["Blackstone"]),
    ("The Carlyle Group, L.P.", ["Carlyle Group"]),
    ("TPG Capital", ["TPG"]),
    ("Warburg", ["Warburg Pincus"]),
    ("Clayton Dubilier and Rice", ["Clayton, Dubilier & Rice"]),
    ("KKR", ["KKR"]),  # not Accel-KKR
    # Aliases
    ("Kohlberg Kravis Roberts", ["KKR"]),
    ("USV", ["Union Square Ventures"]),
    ("A&M", ["Alvarez & Marsal Capital"]),
    ("Novalpina", ["BRG (formerly Novalpina Capital)"]),
    ("Green Equity", ["Leonard Green & Partners"]),  # not Green Mountain Partners
    ("BPEA EQT", ["Baring Private Equity Asia"]),
    ("EQT Private Capital Asia", ["Baring Private Equity Asia"]),
    ("Baring Asia", ["Baring Private Equity Asia"]),
    # PSG, a former Providence business, is a manager of its own
    ("PSG", ["PSG"]),
    ("Providence Strategic Growth", ["PSG"]),
    ("Providence", ["Providence Equity Partners"]),
    ("Providence Equity", ["Providence Equity Partners"]),
    # Other firms, or an ambiguous name, whatever the leading words say
    ("Olympus Capital", []),
    ("Boston Capital", []),
    ("Phoenix Capital", []),
    ("Morgan", ["Morgan Stanley", "J.P. Morgan"]),
    ("Olympus", ["Olympus Partners"]),
    ("Phoenix Partners", ["Phoenix Partners"]),
    ("Morgan Stanley", ["Morgan Stanley"]),
    ("J.P. Morgan", []),
    # Ambiguous
    ("Oak", OAK),
    ("Oak Hill", OAK[:2]),
    ("Oak Hill Partners", OAK[:2]),
    ("General", ["General Atlantic", "General Catalyst"]),
    # Exact names win over the ambiguity
    ("Oak Hill Capital", ["Oak Hill Capital"]),
    ("Capital International", ["Capital International"]),
    # Unknown
    ("EQT", []),  # the whole group, not only its former Baring Asia business
    ("Southern Capital", []),  # not Southern Cross Group
    ("TPG Growth", []),
    ("Capital Partners", []),
    ("Unknown", []),
    ("", []),
])
def test_match_manager(asked, found):
    assert match_manager(asked, MANAGERS, ALIASES) == found


def test_every_manager_matches_itself_only():
    for manager in MANAGERS - {"Unknown"}:
        assert match_manager(manager, MANAGERS, ALIASES) == [manager]


def test_asked_names_become_stored_names_and_problems_are_reported():
    mandate = Mandate(include_managers=["Rhone", "EQT", "Oak", "KKR"],
                      unsupported_criteria=["healthcare"])
    resolved, asked = resolve_managers(mandate, MANAGERS, ALIASES)
    assert resolved.include_managers == ["Rhône Capital", "KKR"]
    assert asked == {"Rhône Capital": "Rhone", "KKR": "KKR"}
    assert resolved.unsupported_criteria == [
        "healthcare", 'manager "EQT": no fund of this manager in the data',
        f'manager "Oak": can be {", ".join(OAK)}; name one']


def test_an_ambiguous_exclusion_rules_out_every_possible_manager():
    resolved, asked = resolve_managers(Mandate(exclude_managers=["Oak", "EQT"]), MANAGERS, ALIASES)
    assert resolved.exclude_managers == OAK
    assert asked == dict.fromkeys(OAK, "Oak")
    assert resolved.unsupported_criteria == [
        'excluded manager "EQT": no fund of this manager in the data']


def test_ambiguous_alias_with_a_manager_that_is_not_stored():
    resolved, _ = resolve_managers(Mandate(include_managers=["Morgan"]), MANAGERS, ALIASES)
    assert resolved.include_managers == []
    assert resolved.unsupported_criteria == [
        'manager "Morgan": can be Morgan Stanley, J.P. Morgan; name one']
    # Ruled out: only the stored one can be excluded.
    resolved, asked = resolve_managers(Mandate(exclude_managers=["Morgan"]), MANAGERS, ALIASES)
    assert resolved.exclude_managers == ["Morgan Stanley"]
    assert asked == {"Morgan Stanley": "Morgan"}


def test_the_same_manager_twice_and_on_both_sides():
    resolved, _ = resolve_managers(
        Mandate(include_managers=["KKR", "Kohlberg Kravis Roberts"]), MANAGERS, ALIASES)
    assert resolved.include_managers == ["KKR"]
    with pytest.raises(ValueError, match="both included and excluded: KKR"):
        resolve_managers(Mandate(include_managers=["KKR"], exclude_managers=["KKR"]),
                         MANAGERS, ALIASES)
