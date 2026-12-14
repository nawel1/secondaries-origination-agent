"""Match the manager names of a mandate, in the buyer's words, to the stored managers."""

import csv
import sqlite3
from pathlib import Path
from typing import NamedTuple

from src.matching import name_tokens
from src.schemas import Mandate

ALIASES_PATH = Path("config/manager_aliases.csv")
UNKNOWN = "Unknown"  # stored when the manager of a fund could not be identified
# Words that do not tell managers apart, unless they come first ("Capital International").
GENERIC = {"capital", "partners", "partner", "group", "management", "company", "co", "equity",
           "private", "investment", "investments", "investors", "advisors", "advisers",
           "associates", "asset", "holdings", "fund", "funds", "ventures", "inc", "llc"}


class ResolvedManagers(NamedTuple):
    mandate: Mandate  # stored names; a name that cannot be used is in unsupported_criteria
    asked: dict[str, str]  # stored manager -> the buyer's words


def _tokens(name: str) -> list[str]:
    """Normalized words: no accents, legal suffixes or "and"."""
    return [t for t in name_tokens(name) if t not in ("&", "and")]


def _distinctive(name: str) -> list[str]:
    """Words of a name without the generic ones that follow the first word."""
    tokens = _tokens(name)
    return tokens[:1] + [t for t in tokens[1:] if t not in GENERIC]


def match_manager(asked: str, managers: set[str], aliases: dict[str, tuple[str, ...]]
                  ) -> list[str]:
    """Managers a buyer's wording can mean: none, one, or several (ambiguous). Only an ambiguous
    alias can name a manager that is not stored ("Morgan": J.P. Morgan).

    In this order: the same name once normalized, an alias, the same leading words. For the
    last one, the stored name starts with the buyer's words ("Warburg"), or only generic words
    differ ("Rhône Partners" for Rhône Capital). "Green Equity" is not Green Mountain Partners.
    """
    tokens = _tokens(asked)
    known = managers - {UNKNOWN}
    if same := [m for m in known if _tokens(m) == tokens]:
        return same
    if (meant := aliases.get(" ".join(tokens))) is not None:
        return list(meant) if len(meant) > 1 else [m for m in meant if m in known]
    if not set(tokens) - GENERIC:  # "Capital Partners" names nobody
        return []
    return sorted(m for m in known if _tokens(m)[: len(tokens)] == tokens
                  or _distinctive(m) == _distinctive(asked))


def read_managers(conn: sqlite3.Connection) -> set[str]:
    """Every stored manager, whichever LP holds its funds."""
    return {r[0] for r in conn.execute("SELECT DISTINCT manager FROM fund_profiles")}


def read_aliases(path: Path = ALIASES_PATH) -> dict[str, tuple[str, ...]]:
    """{normalized alias: the managers it can mean}.

    The manager column holds a stored manager, "none" when the name is another firm (no leading
    word match then), or several names separated by ";" when it is ambiguous.
    """
    with path.open(encoding="utf-8", newline="") as f:
        return {" ".join(_tokens(r["alias"])):
                () if r["manager"].strip() == "none"
                else tuple(m.strip() for m in r["manager"].split(";"))
                for r in csv.DictReader(f)}


def resolve_managers(mandate: Mandate, managers: set[str], aliases: dict[str, tuple[str, ...]]
                     ) -> ResolvedManagers:
    """Replace the buyer's manager names by stored ones.

    An unknown name is reported and never dropped in silence. An ambiguous name is not applied
    when it is asked for; when it is ruled out, every manager it can mean is excluded.
    """
    include, exclude, asked, problems = [], [], {}, []
    for name in mandate.include_managers:
        found = match_manager(name, managers, aliases)
        if len(found) == 1:
            include += found
            asked.setdefault(found[0], name)
        elif found:
            problems.append(f'manager "{name}": can be {", ".join(found)}; name one')
        else:
            problems.append(f'manager "{name}": no fund of this manager in the data')
    for name in mandate.exclude_managers:
        found = [m for m in match_manager(name, managers, aliases) if m in managers]
        exclude += found
        for manager in found:
            asked.setdefault(manager, name)
        if not found:
            problems.append(f'excluded manager "{name}": no fund of this manager in the data')
    if both := sorted(set(include) & set(exclude)):
        raise ValueError(f"manager both included and excluded: {', '.join(both)}")
    resolved = mandate.model_copy(update={
        "include_managers": list(dict.fromkeys(include)),
        "exclude_managers": list(dict.fromkeys(exclude)),
        "unsupported_criteria": [*mandate.unsupported_criteria, *problems],
    })
    return ResolvedManagers(resolved, asked)
