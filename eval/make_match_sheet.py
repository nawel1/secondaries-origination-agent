"""Write the blank labelling sheets for the WSIB -> OPERF fund matching evaluation.

First sheet: rows drawn from the WSIB names alone, before any matching code was written.
Held-out sheet (--held-out): 20 other funds, drawn once the code and the prompt are frozen.
The sheets show no candidate; match_operf_funds.csv lists every OPERF fund, to copy the right
fund_key.
Run from the project root: python -m eval.make_match_sheet [--held-out]
"""

import argparse
import csv
import random
import re
import sqlite3
from pathlib import Path

from eval.make_classification_sheet import write_sheet
from src.db import connect_readonly
from src.matching import decide_matches

DB_PATH = Path("data/portfolio.db")
LABELS_PATH = Path("data/eval/match_labels.csv")
HELD_OUT_PATH = Path("data/eval/match_labels_heldout.csv")
OPERF_FUNDS_PATH = Path("data/eval/match_operf_funds.csv")
SEED = 0
N_SHARED, N_OTHER, N_PER_RULE = 20, 8, 2
HELD_OUT_SEED, HELD_OUT_SHARED, HELD_OUT_OTHER = 1, 14, 6  # same proportions
GIVEN = ["lp", "fund_name", "initial_investment_date", "commitment_musd", "source_file",
         "source_page"]
COLUMNS = [*GIVEN, "sample", "rule", "operf_fund_key", "match_type", "unsure", "note"]

# Funds whose OPERF counterpart (or absence) was discussed before labelling: not blind.
NOT_BLIND = re.compile(
    r"^(Stone Point|Menlo Inflection III|Menlo Ventures XI,|KKR European Fund (III|V),"
    r"|KKR E2|KKR North America Fund XIV|TPG Partners X,|Public Pension|Rhone|Cinven Fifth"
    r"|The Eighth Cinven|OCM Opportunities Fund VII-B|HarbourVest Int'l PEP III - Partnership"
    r"|GTCR Fund XII,|TA XIV|Advent International GPE VII-B|Advent Latin American .* VI-H"
    r"|Silver Lake Partners VI,|General Catalyst Group XII,|Evergreen (Park|I|II|III|IV)\b"
    r"|Pathway Portfolio|Spark Capital IX|Bridgepoint Europe VIII|Charterhouse .* VIII)"
)
# Named while the matching was planned and written: left out of the held-out sheet.
DISCUSSED = re.compile(
    r"^(KKR European Fund,|KKR Millennium|KKR North America Fund XI,|Cinven Fund$"
    r"|Advent Latin American .* VII |Asia Opportunity Fund II,|Silver Lake Partners,"
    r"|Fisher Lynch Co-Investment Partnership II,)"
)
NUMBER = r"\d|\b[IVX]+[a-z]?\b|\b(First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth)\b"
# Hard cases, found on the WSIB name alone.
RULES = {
    "vehicle_letter": lambda r: re.search(r"\b[IVX]+-[A-Z]\b", r["fund_name"]),
    "ordinal_word": lambda r: re.search(
        r"(Second|Third|Fourth|Sixth|Seventh) Fund\b", r["fund_name"]),
    "extra_row": lambda r: re.search(
        r"Secondary|Second Commitment|- Co-Investment$|- Note$", r["fund_name"]),
    "no_number": lambda r: not re.search(NUMBER, r["fund_name"]),
    "abbreviation": lambda r: re.search(
        r"^(HIPEP|OCM|PSG|WCAS|TWCP|FFL|GEI|CHS|DCPF)\b|Int'l", r["fund_name"]),
    "no_date": lambda r: r["initial_investment_date"] is None,
}


def first_word(name: str) -> str:
    """First word of a fund or manager name, the closest thing to a manager in both reports."""
    words = re.findall(r"\w+", name.lower().removeprefix("the "))
    return words[0] if words else ""


def pick_rows(rows: list[dict], operf_words: set[str], seed: int = SEED) -> list[dict]:
    """Hard cases by rule, then random rows with and without a first word known to OPERF."""
    rng = random.Random(seed)
    pool = [r for r in rows if not NOT_BLIND.search(r["fund_name"])]
    shared = [r for r in pool if first_word(r["fund_name"]) in operf_words]
    shared_names = {r["fund_name"] for r in shared}
    other = [r for r in pool if r["fund_name"] not in shared_names]
    picked: dict[str, dict] = {}

    def draw(candidates: list[dict], n: int, sample: str, rule: str = "") -> None:
        free = [r for r in candidates if r["fund_name"] not in picked]
        for r in rng.sample(free, n):
            picked[r["fund_name"]] = {**r, "sample": sample, "rule": rule}

    for rule, applies in RULES.items():
        source = pool if rule == "abbreviation" else shared  # abbreviations hide the manager
        draw([r for r in source if applies(r)], N_PER_RULE, "hard", rule)
    draw(shared, N_SHARED, "random_shared")
    draw(other, N_OTHER, "random_other")
    blank = dict.fromkeys(COLUMNS, "")
    return sorted(({**blank, **r} for r in picked.values()), key=lambda r: r["fund_name"])


def pick_held_out(rows: list[dict], operf_words: set[str], excluded: set[str]) -> list[dict]:
    """Random rows among the funds never labelled, discussed or listed with a candidate."""
    rng = random.Random(HELD_OUT_SEED)
    pool = [r for r in rows if r["fund_name"] not in excluded
            and not NOT_BLIND.search(r["fund_name"]) and not DISCUSSED.search(r["fund_name"])]
    shared = [r for r in pool if first_word(r["fund_name"]) in operf_words]
    other = [r for r in pool if first_word(r["fund_name"]) not in operf_words]
    blank = dict.fromkeys(COLUMNS, "")
    picked = [{**blank, **r, "sample": sample}
              for sample, source, n in (("random_shared", shared, HELD_OUT_SHARED),
                                        ("random_other", other, HELD_OUT_OTHER))
              for r in rng.sample(source, n)]
    return sorted(picked, key=lambda r: r["fund_name"])


def read_funds(conn: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    """(rows of the latest WSIB report, OPERF funds)."""
    wsib = conn.execute(
        f"SELECT {', '.join(GIVEN)} FROM other_lp_positions WHERE lp = 'WSIB' AND as_of = "
        "(SELECT MAX(as_of) FROM other_lp_positions WHERE lp = 'WSIB') ORDER BY id"
    )
    operf = conn.execute(
        "SELECT fl.fund_name, fl.vintage, fp.manager, fl.fund_key FROM fund_latest fl "
        "JOIN fund_profiles fp ON fp.fund_key = fl.fund_key ORDER BY fl.fund_key"
    )
    return [dict(r) for r in wsib], [dict(r) for r in operf]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--held-out", action="store_true")
    args = parser.parse_args()
    conn = connect_readonly(DB_PATH)
    wsib, operf = read_funds(conn)
    to_claude = {name for _, name, _, _ in
                 decide_matches(conn, {"calls": [], "matches": []}, None)[1]}
    conn.close()
    words = {first_word(f[c]) for f in operf for c in ("fund_name", "manager")}
    if args.held_out:
        with LABELS_PATH.open(encoding="utf-8", newline="") as f:
            labelled = {r["fund_name"] for r in csv.DictReader(f)}
        rows = pick_held_out(wsib, words, labelled | to_claude)
        write_sheet(HELD_OUT_PATH, rows, COLUMNS)
        print(f"wrote {len(rows)} rows to {HELD_OUT_PATH}")  # no name: the sheet stays blind
        return
    rows = pick_rows(wsib, words)
    write_sheet(LABELS_PATH, rows, COLUMNS)
    with OPERF_FUNDS_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(operf[0]))
        writer.writeheader()
        writer.writerows(operf)
    print(f"wrote {len(rows)} rows to {LABELS_PATH} and {len(operf)} funds to {OPERF_FUNDS_PATH}")


if __name__ == "__main__":
    main()
