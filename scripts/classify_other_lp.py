"""Classify the funds only another LP (WSIB) holds, and export the answers for review.

Run from the project root: python -m scripts.classify_other_lp [--dry-run] [--max-cost USD]
Answers are cached after every batch: a second run only sends the funds still missing.
"""

import argparse
import csv
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.agent import PRICES_PER_MTOK, cost_usd
from src.classify import (
    MAX_TOKENS,
    MODEL,
    OTHER_LP_CACHE_PATH,
    OTHER_LP_PROMPT_PATH,
    other_lp_message,
    request_profiles,
)
from src.db import connect_readonly
from src.extract import load_prompt, make_client
from src.matching import name_tokens
from src.schemas import FundProfile

DB_PATH = Path("data/portfolio.db")
REVIEW_PATH = Path("data/eval/other_lp_profiles_review.csv")
BATCH_SIZE = 50
# Strategy suggested by a WSIB section; the other sections do not tell it.
SECTION_STRATEGY = {"Corporate Finance/Buyout": "buyout", "Growth Equity": "growth",
                    "Venture Capital": "venture", "Distressed Debt": "credit",
                    "Mezzanine": "credit", "Real Estate - Debt": "credit"}


def read_funds(conn: sqlite3.Connection) -> list[dict]:
    """Funds OPERF does not hold, from their latest report, by name: the funds of a manager
    are sent together."""
    rows = conn.execute(
        "SELECT fund_key, fund_name, vintage, section, nav_musd, MAX(as_of) FROM other_lp_funds "
        "WHERE held_by_operf = 0 GROUP BY fund_key ORDER BY fund_name COLLATE NOCASE")
    return [dict(r) for r in rows]


def read_series(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """(manager, series) of every classified fund, corrections applied."""
    return {tuple(r) for r in conn.execute("SELECT DISTINCT manager, series FROM fund_profiles")}


def read_cache(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"calls": [], "profiles": []}


def worst_cost(message: str, prompt: str) -> float:
    """Upper bound of one call: at least 2 characters per token, and the longest answer."""
    schema = json.dumps(FundProfile.model_json_schema())
    return cost_usd(MODEL, (len(message) + len(prompt) + 2 * len(schema)) // 2, MAX_TOKENS,
                    PRICES_PER_MTOK)


def classify_missing(funds: list[dict], series: set[tuple[str, str]], cache_path: Path,
                     max_cost: float) -> dict:
    """Send the funds not in the cache, by batches. A batch is sent only if the calls already
    recorded plus its worst case stay within max_cost. Each batch sees the series found by the
    previous ones."""
    cache = read_cache(cache_path)
    done = {p["fund_key"] for p in cache["profiles"]}
    missing = [f for f in funds if f["fund_key"] not in done]
    if not missing:
        return cache
    # No silent retry: a failed call could be billed without being counted.
    client = make_client().with_options(max_retries=0, timeout=300.0)
    prompt = load_prompt(OTHER_LP_PROMPT_PATH)
    for start in range(0, len(missing), BATCH_SIZE):
        batch = missing[start : start + BATCH_SIZE]
        known = series | {(p["manager"], p["series"]) for p in cache["profiles"]}
        message = other_lp_message(sorted(known), batch)
        spent = sum(c["cost_usd"] for c in cache["calls"])
        if spent + worst_cost(message, prompt) > max_cost:
            print(f"STOPPED at ${spent:.2f}: the next call could exceed ${max_cost:.2f}. "
                  f"{len(missing) - start} funds left")
            break
        profiles, usage = request_profiles(
            message, [f["fund_key"] for f in batch], client, prompt, MODEL)
        cost = cost_usd(MODEL, usage.input_tokens, usage.output_tokens, PRICES_PER_MTOK)
        cache["calls"].append({
            "created_at": datetime.now(UTC).isoformat(), "model": MODEL,
            "prompt_version": OTHER_LP_PROMPT_PATH.stem, "n_funds": len(batch),
            "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
            "cost_usd": cost})
        cache["profiles"] += [p.model_dump() for p in profiles]
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        print(f"classified {start + len(batch)}/{len(missing)}, ${spent + cost:.3f} so far")
    return cache


def find_doubts(fund: dict, profile: dict, series: set[tuple[str, str]]) -> list[str]:
    """Reasons to check an answer by hand. series: every (manager, series) in use."""
    doubts = []
    if profile["confidence"] == "low":
        doubts.append("low confidence")
    expected = next((s for prefix, s in SECTION_STRATEGY.items()
                     if fund["section"].startswith(prefix)), None)
    if expected and profile["strategy"] != expected:
        doubts.append(f"section suggests {expected}")
    if fund["section"] == "Co-Investment" and profile["vehicle_type"] != "co_investment":
        doubts.append("section suggests co_investment")
    if profile["is_evergreen"]:
        doubts.append("evergreen")
    # Two spellings of one series would hide a successor fund.
    words = name_tokens(profile["series"])
    doubts += [f"series also written {s!r} ({m})" for m, s in sorted(series)
               if name_tokens(s) == words and (m, s) != (profile["manager"], profile["series"])]
    return doubts


def review_rows(funds: list[dict], profiles: list[dict], series: set[tuple[str, str]]
                ) -> list[dict]:
    """Every answer with its doubts; first the funds that can be ranked (NAV) and need a check."""
    by_key = {p["fund_key"]: p for p in profiles}
    series = series | {(p["manager"], p["series"]) for p in profiles}
    rows = []
    for fund in funds:
        if not (profile := by_key.get(fund["fund_key"])):
            continue
        rows.append({
            "doubts": "; ".join(find_doubts(fund, profile, series)),
            "nav_musd": round(fund["nav_musd"], 1),
            "fund_name": fund["fund_name"], "first_investment": fund["vintage"],
            "section": fund["section"],
            **{k: v for k, v in profile.items() if k != "fund_key"},
            "fund_key": fund["fund_key"],
        })
    return sorted(rows, key=lambda r: (not r["doubts"] or r["nav_musd"] < 1, not r["doubts"],
                                       -r["nav_musd"]))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="print the input, call nothing")
    parser.add_argument("--max-cost", type=float, default=0.60, help="in USD, all calls together")
    args = parser.parse_args()

    conn = connect_readonly(DB_PATH)
    funds, series = read_funds(conn), read_series(conn)
    conn.close()
    if args.dry_run:
        done = {p["fund_key"] for p in read_cache(OTHER_LP_CACHE_PATH)["profiles"]}
        missing = [f for f in funds if f["fund_key"] not in done]
        print(other_lp_message(sorted(series), missing))
        print(f"\n{len(missing)} funds to send to {MODEL} ({OTHER_LP_PROMPT_PATH.stem})")
        return
    cache = classify_missing(funds, series, OTHER_LP_CACHE_PATH, args.max_cost)
    rows = review_rows(funds, cache["profiles"], series)
    if rows:
        with REVIEW_PATH.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {len(rows)} rows to {REVIEW_PATH}, {sum(bool(r['doubts']) for r in rows)} "
              "to check")


if __name__ == "__main__":
    main()
