"""Compare hand labels with the WSIB -> OPERF fund matching, before any manual correction.

Three ways to match the same funds: the code alone, Claude alone (every fund is sent with all
the OPERF funds of its manager: no acceptance, number or date rule) and both, as in production.
Run from the project root: python -m eval.match_eval [--run-claude]
Without --run-claude nothing is sent: answers come from the caches.
"""

import argparse
import sqlite3
from pathlib import Path

from eval.classification_eval import is_unsure, read_csv
from eval.make_match_sheet import HELD_OUT_PATH, LABELS_PATH
from scripts.match_funds import match_and_cache
from src.db import connect_readonly
from src.matching import (
    CACHE_PATH,
    MODEL,
    PROMPT_PATH,
    cached_match,
    decide_matches,
    find_candidates,
    read_cache,
    read_operf_funds,
    same_manager_funds,
)

DB_PATH = Path("data/portfolio.db")
ABLATION_PATH = Path(f"data/interim/match_ablation__{PROMPT_PATH.stem}__{MODEL}.json")
OUT_PATH = Path("eval/results/match_eval.md")
METHODS = ["Code only", "Claude only", "Code + Claude"]
NO_MATCH = {"fund_key": None, "match_type": None}


def validate_labels(rows: list[dict], fund_keys: set[str]) -> None:
    """Raise ValueError listing every row with an invalid or missing label."""
    errors = []
    for line, row in enumerate(rows, 2):  # line 1 is the header
        key, kind = row["operf_fund_key"], row["match_type"]
        valid = (key == "none" and not kind) or (
            key in fund_keys and kind in ("same", "parallel_vehicle"))
        if not valid and not is_unsure(row):
            errors.append(f"line {line} ({row['fund_name']}): {key!r}, {kind!r}")
    if errors:
        raise ValueError("invalid labels:\n" + "\n".join(errors))


def predict(conn: sqlite3.Connection, rows: list[dict], cache: dict, ablation: dict
            ) -> dict[str, dict[str, dict | None]]:
    """Answer of each method by fund name; None when Claude's answer is not in the cache.

    The code alone answers no match for the funds it would send to Claude.
    """
    operf = read_operf_funds(conn)
    decided = {(r["lp"], r["fund_name"]): r for r in decide_matches(conn, cache, None)[0]}
    answers: dict[str, dict[str, dict | None]] = {m: {} for m in METHODS}
    for row in rows:
        name, both = row["fund_name"], decided.get((row["lp"], row["fund_name"]))
        candidates = same_manager_funds(name, operf)
        answers["Code only"][name] = both if both and both["method"] == "code" else NO_MATCH
        answers["Claude only"][name] = cached_match(ablation, row["lp"], name, candidates)
        answers["Code + Claude"][name] = both
    return answers


def score(rows: list[dict], answers: dict[str, dict | None]) -> dict | None:
    """Counts for one method; None if an answer is missing."""
    if any(answers[r["fund_name"]] is None for r in rows):
        return None
    counts = dict.fromkeys(("held", "matched", "correct", "wrong_fund", "not_held", "type_ok"), 0)
    for row in rows:
        answer = answers[row["fund_name"]]
        label, found = row["operf_fund_key"], answer["fund_key"]
        counts["held"] += label != "none"
        counts["matched"] += found is not None
        if found is None:
            continue
        counts["correct"] += found == label
        counts["not_held"] += label == "none"
        counts["wrong_fund"] += label not in ("none", found)
        counts["type_ok"] += found == label and answer["match_type"] == row["match_type"]
    return counts


def _ratio(k: int, n: int) -> str:
    return f"{k}/{n} ({100 * k / n:.0f}%)" if n else "n/a"


def score_table(rows: list[dict], answers: dict[str, dict[str, dict | None]]) -> list[str]:
    """One column per method."""
    scores = [score(rows, answers[m]) for m in METHODS]
    measures = [
        ("Precision (matches that are right)", lambda s: _ratio(s["correct"], s["matched"])),
        ("Recall (held funds that are found)", lambda s: _ratio(s["correct"], s["held"])),
        ("Matched to another fund", lambda s: str(s["wrong_fund"])),
        ("Matched, but OPERF does not hold it", lambda s: str(s["not_held"])),
        ("Match type, when the fund is right", lambda s: _ratio(s["type_ok"], s["correct"])),
    ]
    lines = [f"| | {' | '.join(METHODS)} |", "|---|---|---|---|"]
    return lines + [
        f"| {title} | " + " | ".join(show(s) if s else "not run" for s in scores) + " |"
        for title, show in measures
    ]


def render_set(title: str, rows: list[dict], answers: dict, proposed: dict[str, set[str]],
               to_claude: set[str]) -> list[str]:
    rows_known = [r for r in rows if not is_unsure(r)]
    groups = [("All", rows_known)] + [
        (g, sub) for g in ("random", "hard")
        if 0 < len(sub := [r for r in rows_known if r["sample"].startswith(g)]) < len(rows_known)]
    held = [r for r in rows_known if r["operf_fund_key"] != "none"]
    n_proposed = sum(r["operf_fund_key"] in proposed[r["fund_name"]] for r in held)
    lines = ["", f"## {title}", "",
             (f"{len(rows_known)} funds ({len(rows) - len(rows_known)} unsure, left out), "
             f"{len(held)} held by OPERF. The right fund is among the candidates for "
             f"{_ratio(n_proposed, len(held))}. In production the code decides "
             f"{sum(r['fund_name'] not in to_claude for r in rows_known)} of them and Claude "
             f"{sum(r['fund_name'] in to_claude for r in rows_known)}.")]
    for name, sub in groups:
        lines += ["", f"### {name} ({len(sub)} funds)", "", *score_table(sub, answers)]

    lines += ["", "### Errors", ""]
    errors = []
    for method in METHODS:
        for r in rows_known:
            answer = answers[method][r["fund_name"]]
            if answer is None:
                continue
            got = (answer["fund_key"] or "none", answer["match_type"] or "")
            if got != (r["operf_fund_key"], r["match_type"]):
                undecided = method == "Code only" and r["fund_name"] in to_claude
                errors.append(f"| {method} | {r['fund_name']} | {r['operf_fund_key']} "
                              f"{r['match_type']} | {' '.join(got).strip()}"
                              f"{' (left to Claude)' if undecided else ''} |")
    return lines + (["| Method | Fund | Label | Answer |", "|---|---|---|---|", *errors]
                    if errors else ["none"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-claude", action="store_true",
                        help="call the API for the labelled funds not yet in the ablation cache")
    args = parser.parse_args()

    conn = connect_readonly(DB_PATH)
    operf = read_operf_funds(conn)
    sets = [("First sheet (rules known to the author of the code)", read_csv(LABELS_PATH))]
    if HELD_OUT_PATH.exists():
        sets.append(("Held-out sheet (blind)", read_csv(HELD_OUT_PATH)))
    rows = [r for _, sheet in sets for r in sheet]
    validate_labels(rows, {f.fund_key for f in operf})
    candidates = {r["fund_name"]: same_manager_funds(r["fund_name"], operf) for r in rows}

    cache, ablation = read_cache(CACHE_PATH), read_cache(ABLATION_PATH)
    if args.run_claude:
        missing = [(r["lp"], r["fund_name"], r["initial_investment_date"] or None,
                    candidates[r["fund_name"]]) for r in rows
                   if cached_match(ablation, r["lp"], r["fund_name"],
                                   candidates[r["fund_name"]]) is None]
        if missing:
            ablation = match_and_cache(missing, ABLATION_PATH)

    answers = predict(conn, rows, cache, ablation)
    to_claude = {name for _, name, _, _ in
                 decide_matches(conn, {"calls": [], "matches": []}, None)[1]}
    proposed = {r["fund_name"]: {f.fund_key for f in find_candidates(
        r["fund_name"], r["initial_investment_date"] or None, operf)} for r in rows}
    lines = ["# WSIB -> OPERF fund matching evaluation", "",
             (f"Hand labels vs {PROMPT_PATH.stem} ({MODEL}) and the code, before any manual "
             "correction. Code only: the funds left to Claude count as not matched. Claude "
             "only: every fund is sent with all the OPERF funds of the same manager, whatever "
             "their number or date.")]
    for title, sheet in sets:
        lines += render_set(title, sheet, answers, proposed, to_claude)
    conn.close()
    report = "\n".join(lines) + "\n"
    OUT_PATH.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
