"""Match the funds of another LP (WSIB) to OPERF funds: code first, Claude for what is left.

Identical normalized names are accepted by code, funds with no candidate are none, and
Claude chooses among the candidates of the others.
"""

import csv
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import NamedTuple

from anthropic import Anthropic
from anthropic.types import Usage

from src.managers import UNICODE_DASHES
from src.schemas import FundMatch, FundMatches

MAX_TOKENS = 16000
MODEL = "claude-sonnet-5-5"
PROMPT_PATH = Path("prompts/match_v1.md")
CACHE_PATH = Path(f"data/interim/fund_matches__{PROMPT_PATH.stem}__{MODEL}.json")
# First investment minus OPERF vintage, in years.
DATE_WINDOW = range(3)

ORDINALS = {w: i for i, w in enumerate(
    ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth",
     "tenth"], 1)}
_TENS, _UNITS = ["", "x", "xx"], ["", "i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix"]
ROMANS = {t + u: 10 * i + j for i, t in enumerate(_TENS) for j, u in enumerate(_UNITS) if t + u}
# Row labels added by WSIB to a fund name.
SECONDARY_RE = re.compile(r"[\s(-]+(wsib secondary|secondary purchase)\)?$")
SECOND_COMMITMENT_RE = re.compile(r"[\s(-]+second commitment\)?$")
LEGAL_RE = re.compile(
    r"[\s,]+(?:l\.?p\.?|llc|scsp|s\.c\.sp\.?|limited partnership)(?=[\s,]|$)")


class OperfFund(NamedTuple):
    fund_key: str
    fund_name: str
    vintage: int
    manager: str
    is_evergreen: bool
    names: frozenset[str]  # every name printed in the reports


class CodeMatch(NamedTuple):
    fund_key: str | None  # set only when code accepts the match
    candidates: list[OperfFund]  # for Claude; empty when code decided


def _clean(name: str) -> str:
    """Lowercase, plain letters and dashes, "Int'l" spelled out."""
    text = unicodedata.normalize("NFKD", name.translate(UNICODE_DASHES).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.replace("int'l", "international").split())


def is_secondary(name: str) -> bool:
    """True if the row is a purchase on the secondary market: its date is the purchase date."""
    return bool(SECONDARY_RE.search(_clean(name)))


def name_tokens(name: str) -> list[str]:
    """Words of a name, without row labels and legal suffixes; numerals become digits.

    The entity letter is kept apart: "VIII-B" and "VIIIb" both give "8", "b".
    """
    text = SECOND_COMMITMENT_RE.sub("", SECONDARY_RE.sub("", _clean(name)))
    tokens = []
    for word in re.findall(r"[a-z0-9&]+", LEGAL_RE.sub("", text).removeprefix("the ")):
        roman = re.fullmatch(r"([ivx]+)([a-h]?)", word)
        if word in ORDINALS:
            tokens.append(str(ORDINALS[word]))
        elif roman and roman[1] in ROMANS:
            tokens += [str(ROMANS[roman[1]])] + ([roman[2]] if roman[2] else [])
        else:
            tokens.append(word)
    return tokens


def same_name(a: str, b: str) -> bool:
    """Identical once normalized, whatever the word order ("Cinven Sixth Fund")."""
    return sorted(name_tokens(a)) == sorted(name_tokens(b))


def fund_number(name: str) -> int:
    """First number of the name, parentheses ignored; a name without one is the first fund."""
    tokens = name_tokens(re.sub(r"\(.*?\)", "", name))
    return next((int(t) for t in tokens if t.isdigit()), 1)


def _words(name: str) -> list[str]:
    return [t for t in name_tokens(name) if not t.isdigit()]


def same_manager(name: str, fund: OperfFund) -> bool:
    """First word shared with a name or the manager of the fund, or initials of a name."""
    brand = next(iter(_words(name)), "")
    known = [words for n in (*fund.names, fund.manager) if (words := _words(n))]
    return any(brand == words[0] for words in known) or (
        len(brand) >= 3 and any(brand == "".join(w[0] for w in words) for words in known))


def date_fits(name: str, first_investment: str | None, fund: OperfFund) -> bool:
    """The date never rules out an evergreen fund, a secondary purchase or an undated row."""
    if first_investment is None or fund.is_evergreen or is_secondary(name):
        return True
    return int(first_investment[:4]) - fund.vintage in DATE_WINDOW


def match_by_name(name: str, first_investment: str | None, funds: list[OperfFund]) -> CodeMatch:
    """Accept the only fund with the same name and a plausible date, or propose candidates."""
    same = [f for f in funds if any(same_name(name, n) for n in f.names)]
    if len(same) == 1 and date_fits(name, first_investment, same[0]):
        return CodeMatch(same[0].fund_key, [])
    return CodeMatch(None, find_candidates(name, first_investment, funds))


def same_manager_funds(name: str, funds: list[OperfFund]) -> list[OperfFund]:
    """Every fund of the manager, whatever its number or date (evaluation only)."""
    return [f for f in funds if same_manager(name, f)]


def find_candidates(
    name: str, first_investment: str | None, funds: list[OperfFund]
) -> list[OperfFund]:
    """Same name, or same manager, number and plausible date."""
    return [
        f for f in funds
        if any(same_name(name, n) for n in f.names)
        or (same_manager(name, f) and date_fits(name, first_investment, f)
            and fund_number(name) in {fund_number(n) for n in f.names})
    ]


def read_operf_funds(conn: sqlite3.Connection) -> list[OperfFund]:
    names: dict[str, set[str]] = {}
    for key, name in conn.execute("SELECT DISTINCT fund_key, fund_name FROM positions"):
        names.setdefault(key, set()).add(name)
    return [
        OperfFund(key, name, vintage, manager, bool(evergreen), frozenset(names[key]))
        for key, name, vintage, manager, evergreen in conn.execute(
            "SELECT fl.fund_key, fl.fund_name, fl.vintage, fp.manager, fp.is_evergreen "
            "FROM fund_latest fl JOIN fund_profiles fp ON fp.fund_key = fl.fund_key "
            "ORDER BY fl.fund_key")
    ]


def read_other_funds(conn: sqlite3.Connection) -> list[tuple[str, str, str | None]]:
    """(lp, fund name, date of first investment) of every fund of another LP, latest report."""
    rows = conn.execute("SELECT lp, fund_name, initial_investment_date FROM other_lp_positions "
                        "ORDER BY as_of, id")
    return [(lp, name, day) for (lp, name), day in
            {(lp, name): day for lp, name, day in rows}.items()]


def match_line(name: str, first_investment: str | None, candidates: list[OperfFund]) -> str:
    """One fund and its candidates, as sent to Claude."""
    label = "purchase date" if is_secondary(name) else "first investment"
    lines = [f"{name} | {label}: {first_investment or 'none yet'}"]
    lines += [f"  - {f.fund_key} | {f.fund_name} | {f.vintage} | {f.manager}" for f in candidates]
    return "\n".join(lines if candidates else [*lines, "  (no candidate)"])


def match_batch(
    funds: list[tuple[str, str | None, list[OperfFund]]], client: Anthropic, prompt: str,
    model: str = MODEL,
) -> tuple[list[FundMatch], Usage]:
    """One call for all the funds (name, date, candidates). Raise ValueError if a fund is
    missing or matched to a fund that was not proposed."""
    response = client.messages.parse(
        model=model,
        max_tokens=MAX_TOKENS,
        system=prompt,
        messages=[{"role": "user", "content": "\n\n".join(match_line(*f) for f in funds)}],
        output_format=FundMatches,
    )
    if response.parsed_output is None:
        raise ValueError(f"no parsed output (stop_reason={response.stop_reason})")
    matches = response.parsed_output.matches
    allowed = {name: {f.fund_key for f in candidates} for name, _, candidates in funds}
    if sorted(m.fund_name for m in matches) != sorted(allowed):
        raise ValueError("fund names do not match the input: "
                         f"{sorted({m.fund_name for m in matches} ^ set(allowed))}")
    wrong = [f"{m.fund_name} -> {m.fund_key}" for m in matches
             if m.fund_key is not None and m.fund_key not in allowed[m.fund_name]]
    if wrong:
        raise ValueError(f"matched to a fund that was not proposed: {wrong}")
    return matches, response.usage


def read_cache(path: Path) -> dict:
    if not path.exists():
        return {"calls": [], "matches": []}
    return json.loads(path.read_text(encoding="utf-8"))


def cached_match(cache: dict, lp: str, name: str, candidates: list[OperfFund]) -> dict | None:
    """Claude's answer for this fund, if it was given with the same candidates."""
    keys = [f.fund_key for f in candidates]
    return next((m for m in cache["matches"]
                 if (m["lp"], m["fund_name"], m["candidates"]) == (lp, name, keys)), None)


def read_corrections(
    path: Path, other_funds: set[tuple[str, str]], fund_keys: set[str]
) -> dict[tuple[str, str], dict]:
    """Manual decisions by (lp, fund_name). Raise ValueError on an unknown fund or match type."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(f)]
    corrections = {}
    for row in rows:
        fund = (row["lp"], row["fund_name"])
        is_none = row["fund_key"] == "none" and not row["match_type"]
        is_match = (row["fund_key"] in fund_keys
                    and row["match_type"] in ("same", "parallel_vehicle"))
        if fund not in other_funds or fund in corrections or not (is_none or is_match):
            raise ValueError(f"{path}: unknown or duplicate fund, fund_key or match_type: {row}")
        corrections[fund] = row
    return corrections


def decide_matches(conn: sqlite3.Connection, cache: dict, corrections_path: Path | None
                   ) -> tuple[list[dict], list[tuple[str, str, str | None, list[OperfFund]]]]:
    """(one fund_matches row per decided fund, funds still to send to Claude).

    Order: manual correction, code, Claude.
    """
    operf, others = read_operf_funds(conn), read_other_funds(conn)
    corrections = {} if corrections_path is None else read_corrections(
        corrections_path, {(lp, name) for lp, name, _ in others}, {f.fund_key for f in operf})
    decided, pending = [], []
    for lp, name, day in others:
        row = {"lp": lp, "fund_name": name, "fund_key": None, "match_type": None,
               "confidence": None, "method": "code", "reason": None}
        match = match_by_name(name, day, operf)
        answer = cached_match(cache, lp, name, match.candidates) if match.candidates else None
        if manual := corrections.get((lp, name)):
            if manual["fund_key"] != "none":
                row |= {"fund_key": manual["fund_key"], "match_type": manual["match_type"]}
            row |= {"method": "manual", "reason": manual["note"] or None}
        elif match.fund_key:
            row |= {"fund_key": match.fund_key, "match_type": "same"}
        elif answer:
            row |= {k: answer[k] for k in ("fund_key", "match_type", "confidence", "reason")}
            row["method"] = "claude"
        elif match.candidates:
            pending.append((lp, name, day, match.candidates))
            continue
        decided.append(row)
    return decided, pending
