"""Match the fund names of a mandate, in the buyer's words, to the funds the LPs hold."""

import sqlite3
from collections import Counter
from typing import NamedTuple

from src.matching import name_tokens
from src.schemas import Mandate

# Words a buyer often leaves out of a fund name: "Rhone V" for Rhône Partners V.
GENERIC = {"fund", "funds", "partners", "capital", "equity", "private", "investors", "investment",
           "investments", "partnership", "lp", "of", "ventures", "group", "co"}
MAX_NAMES = 5  # names listed for an ambiguous or unknown fund


class KnownFund(NamedTuple):
    name: str  # latest printed name
    names: frozenset[str]  # every name printed in the reports of the LPs
    series: tuple[str, str]  # manager, series


class FundMatch(NamedTuple):
    found: list[str]  # fund_keys: one is a match, several are ambiguous
    closest: list[str]  # when none is found: funds with all the buyer's words


class ResolvedFunds(NamedTuple):
    mandate: Mandate  # fund_keys in include_funds; other names are in unsupported_criteria
    asked: dict[str, dict[str, str]]  # fund_key -> {"name": stored name, "asked": buyer's words}


def _full(name: str) -> list[str]:
    return sorted(name_tokens(name))


def core_words(name: str) -> list[str]:
    """Words of a fund name that tell funds apart, in no particular order."""
    return [t for t in _full(name) if t not in GENERIC]


def match_fund(asked: str, funds: dict[str, KnownFund]) -> FundMatch:
    """In this order: the same name once normalized, then the same name without generic words.

    A name without a number is the first fund of its series ("KKR Asian Fund"), but a buyer can
    mean the whole family: it is ambiguous with the funds of the series whose names contain it.
    "KKR Millennium" is not: no other fund is called so.
    """
    full, core = _full(asked), core_words(asked)
    if not any(not t.isdigit() for t in core):  # "Fund V" names nothing
        return FundMatch([], [])

    def same(words: list[str], key_of) -> list[str]:
        return [k for k, f in funds.items() if any(key_of(n) == words for n in f.names)]

    def containing() -> list[str]:
        return [k for k, f in funds.items()
                if any(set(core) <= set(name_tokens(n)) for n in f.names)]

    found = same(full, _full) or same(core, core_words)
    if not found and "1" in full:  # "Fund I" for a first fund printed without its number
        without = [t for t in full if t != "1"]
        return FundMatch(same(without, _full) or same(core_words(" ".join(without)), core_words),
                         [])
    if len(found) == 1:
        series = funds[found[0]].series
        # "Sixth Street VI": the series has a number too.
        in_series = Counter(name_tokens(series[1]))
        if not any(t.isdigit() for t in (Counter(full) - in_series)):
            found = [k for k in containing() if funds[k].series == series]
    return FundMatch(found, [] if found else containing())


def read_funds(conn: sqlite3.Connection) -> dict[str, KnownFund]:
    """{fund_key: fund} for every fund of every LP, whatever its NAV."""
    names: dict[str, list[str]] = {}
    for key, name in conn.execute(
            "SELECT fund_key, fund_name FROM other_lp_funds UNION ALL "
            "SELECT m.fund_key, m.fund_name FROM fund_matches m WHERE m.fund_key IS NOT NULL "
            "UNION ALL SELECT fund_key, fund_name FROM (SELECT * FROM positions ORDER BY as_of)"):
        names.setdefault(key, []).append(name)  # latest OPERF name last
    series = {key: (manager, s) for key, manager, s in
              conn.execute("SELECT fund_key, manager, series FROM fund_profiles")}
    return {key: KnownFund(n[-1], frozenset(n), series.get(key, ("", key)))
            for key, n in names.items()}


def _listed(keys: list[str], funds: dict[str, KnownFund]) -> str:
    names = sorted(funds[k].name for k in keys)
    more = f" and {len(names) - MAX_NAMES} more" if len(names) > MAX_NAMES else ""
    return ", ".join(names[:MAX_NAMES]) + more


def resolve_funds(mandate: Mandate, funds: dict[str, KnownFund]) -> ResolvedFunds:
    """Replace the buyer's fund names by fund_keys. An unknown or ambiguous name is reported, with
    the funds it can mean, and never dropped in silence."""
    asked, problems = {}, []
    for name in mandate.include_funds:
        found, closest = match_fund(name, funds)
        if len(found) == 1:
            asked.setdefault(found[0], {"name": funds[found[0]].name, "asked": name})
        elif found:
            problems.append(f'fund "{name}": can be {_listed(found, funds)}; name one, '
                            'with its number ("I" for the first)')
        elif closest:
            problems.append(f'fund "{name}": no fund of this name; closest: '
                            f"{_listed(closest, funds)}")
        else:
            problems.append(f'fund "{name}": no fund of this name in the data')
    resolved = mandate.model_copy(update={
        "include_funds": list(asked),
        "unsupported_criteria": [*mandate.unsupported_criteria, *problems],
    })
    return ResolvedFunds(resolved, asked)
