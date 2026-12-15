import pytest

from src.fund_filter import KnownFund, match_fund, resolve_funds
from src.schemas import Mandate


def _fund(name: str, manager: str, series: str, *other_names: str) -> KnownFund:
    return KnownFund(name, frozenset({name, *other_names}), (manager, series))


FUNDS = {
    "rhone iv": _fund("Rhône Partners IV", "Rhône Capital", "Rhône Partners"),
    "rhone v": _fund("Rhône Partners V", "Rhône Capital", "Rhône Partners",
                     "Rhone Partners V, L.P."),
    "kkr na xi": _fund("KKR North America Fund XI", "KKR", "KKR Fund"),
    "kkr mill": _fund("KKR Millennium Fund", "KKR", "KKR Fund"),
    "asian": _fund("KKR Asian Fund", "KKR", "KKR Asian Fund"),
    "asian ii": _fund("KKR Asian Fund II", "KKR", "KKR Asian Fund"),
    "asian iii": _fund("KKR Asian Fund III", "KKR", "KKR Asian Fund"),
    "cinven vi": _fund("Sixth Cinven Fund", "Cinven", "Cinven Fund"),
    "sixth i": _fund("Sixth Street Growth Partners", "Sixth Street",
                     "Sixth Street Growth Partners"),
    "sixth ii": _fund("Sixth Street Growth Partners II, L.P.", "Sixth Street",
                      "Sixth Street Growth Partners"),
    "pathway iii": _fund("Pathway Private Equity Fund III", "Pathway", "Pathway Fund"),
    "pathway co": _fund("Pathway Private Equity Fund III-Co", "Pathway", "Pathway Co-Investment"),
    "bridge vi": _fund("Bridgepoint Europe VI", "Bridgepoint", "Bridgepoint Europe"),
    "bridge side": _fund("Bridgepoint Europe VI (Sidecar)", "Bridgepoint", "Bridgepoint Europe"),
    "gpe viii": _fund("Advent International GPE VIII-B, L.P.", "Advent", "Advent GPE"),
    "noal": _fund("NOAL", "BRG", "Novalpina", "Novalpina Capital Fund I"),
    "evergreen": _fund("Evergreen Park Investment Fund, L.P.", "Fisher Lynch", "Evergreen Park"),
}


@pytest.mark.parametrize(("asked", "found"), [
    ("KKR North America Fund XI", ["kkr na xi"]),
    ("KKR North America XI", ["kkr na xi"]),
    ("Rhone V", ["rhone v"]),
    ("Rhône Capital Fund 5", ["rhone v"]),
    ("Cinven VI", ["cinven vi"]),
    ("The Sixth Cinven Fund", ["cinven vi"]),
    ("Novalpina Capital Fund I", ["noal"]),  # an older printed name
    ("Evergreen Park", ["evergreen"]),
    ("KKR Millennium", ["kkr mill"]),  # no number, but no other fund is called so
    ("Pathway Private Equity Fund III", ["pathway iii"]),  # the full name wins
    ("Bridgepoint Europe VI", ["bridge vi"]),
    # A family, unless the first fund is asked for
    ("KKR Asian Fund", ["asian", "asian ii", "asian iii"]),
    ("KKR Asian funds", ["asian", "asian ii", "asian iii"]),
    ("KKR Asian Fund I", ["asian"]),
    ("KKR Asian III", ["asian iii"]),
    ("Sixth Street Growth Partners", ["sixth i", "sixth ii"]),  # "Sixth" is not its number
    ("Sixth Street Growth II", ["sixth ii"]),
    # Ambiguous
    ("Pathway III", ["pathway iii", "pathway co"]),
    # Not found
    ("Bridgepoint VI", []),
    ("BCP VII", []),
    ("KKR North America Fund XX", []),
    ("Fund V", []),
    ("", []),
])
def test_match_fund(asked, found):
    assert match_fund(asked, FUNDS).found == found


@pytest.mark.parametrize(("asked", "closest"), [
    ("Bridgepoint VI", ["bridge vi", "bridge side"]),
    ("Advent GPE VIII", ["gpe viii"]),
    ("BCP VII", []),
    ("Rhone V", []),  # found: nothing to suggest
])
def test_closest_funds_are_only_suggested(asked, closest):
    assert match_fund(asked, FUNDS).closest == closest


def test_every_printed_name_finds_its_own_fund():
    for key, fund in FUNDS.items():
        for name in fund.names:
            assert key in match_fund(name, FUNDS).found


def test_names_become_keys_and_problems_are_reported():
    mandate = Mandate(include_funds=["Rhone V", "KKR Asian", "Bridgepoint VI", "BCP VII",
                                     "Rhône Partners V"], unsupported_criteria=["healthcare"])
    resolved, asked = resolve_funds(mandate, FUNDS)
    assert resolved.include_funds == ["rhone v"]
    assert asked == {"rhone v": {"name": "Rhône Partners V", "asked": "Rhone V"}}
    assert resolved.unsupported_criteria == [
        "healthcare",
        ('fund "KKR Asian": can be KKR Asian Fund, KKR Asian Fund II, KKR Asian Fund III; '
         'name one, with its number ("I" for the first)'),
        ('fund "Bridgepoint VI": no fund of this name; closest: Bridgepoint Europe VI, '
         "Bridgepoint Europe VI (Sidecar)"),
        'fund "BCP VII": no fund of this name in the data']


def test_long_lists_are_cut():
    funds = {str(i): _fund(f"Acme Growth {i}", "Acme", "Acme Growth") for i in range(1, 9)}
    funds["0"] = _fund("Acme Growth", "Acme", "Acme Growth")
    [problem] = resolve_funds(Mandate(include_funds=["Acme Growth"]), funds)[0].unsupported_criteria
    assert "Acme Growth 4 and 4 more; name one" in problem
