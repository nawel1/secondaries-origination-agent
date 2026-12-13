"""Classify every fund in fund_latest and export a CSV for human review.

Run from the project root: python -m scripts.classify_funds
"""

import csv
import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from src.classify import CACHE_PATH, MODEL, PROMPT_PATH, classify_batch
from src.extract import load_prompt, make_client
from src.schemas import FundProfile

DB_PATH = Path("data/portfolio.db")
BATCH_SIZE = 50
REVIEW_PATH = Path("data/eval/fund_profiles_review.csv")
CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}
COUNT_FIELDS = ["strategy", "vehicle_type", "region", "confidence"]


def read_funds(db_path: Path) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT fund_key, fund_name, vintage FROM fund_latest").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def classify_all(funds: list[dict]) -> list[FundProfile]:
    client = make_client()
    prompt = load_prompt(PROMPT_PATH)
    lines = [f"{f['fund_key']} | {f['fund_name']} | {f['vintage']}" for f in funds]
    profiles: list[FundProfile] = []
    for start in range(0, len(lines), BATCH_SIZE):
        profiles += classify_batch(lines[start : start + BATCH_SIZE], client, prompt, MODEL)
        print(f"classified {len(profiles)}/{len(lines)}")
    return profiles


def reconcile(
    cached: list[FundProfile], fund_keys: list[str]
) -> tuple[list[FundProfile], int, list[str]]:
    """Return (cached profiles still in fund_keys, number dropped, keys to classify)."""
    current = set(fund_keys)
    kept = [p for p in cached if p.fund_key in current]
    kept_keys = {p.fund_key for p in kept}
    missing = [k for k in fund_keys if k not in kept_keys]
    return kept, len(cached) - len(kept), missing


def load_or_classify(funds: list[dict]) -> list[FundProfile]:
    """Reuse cached profiles, drop stale ones, classify only missing funds."""
    cache = {}
    if CACHE_PATH.exists():
        cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    cached = [FundProfile.model_validate(p) for p in cache.get("profiles", [])]

    kept, n_dropped, missing = reconcile(cached, [f["fund_key"] for f in funds])
    missing_set = set(missing)
    new = classify_all([f for f in funds if f["fund_key"] in missing_set]) if missing else []
    profiles = kept + new
    print(f"profiles: {len(kept)} reused, {n_dropped} dropped, {len(new)} newly classified")

    if n_dropped or new or not CACHE_PATH.exists():
        now = datetime.now(UTC).isoformat()
        versions = cache.get("prompt_versions") or [cache.get("prompt_version", PROMPT_PATH.stem)]
        if new and PROMPT_PATH.stem not in versions:
            versions = [*versions, PROMPT_PATH.stem]
        cache = {
            "created_at": cache.get("created_at", now),
            "updated_at": now,
            "model": MODEL,
            "prompt_versions": versions,
            "profiles": [p.model_dump() for p in profiles],
        }
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return profiles


def export_review(funds: list[dict], profiles: list[FundProfile], path: Path) -> None:
    """Write profiles with fund_name and vintage, low confidence first."""
    by_key = {f["fund_key"]: f for f in funds}
    rows = [
        {
            "confidence": p.confidence,
            "fund_key": p.fund_key,
            "fund_name": by_key[p.fund_key]["fund_name"],
            "vintage": by_key[p.fund_key]["vintage"],
            **p.model_dump(exclude={"fund_key", "confidence"}),
        }
        for p in profiles
    ]
    rows.sort(key=lambda r: (CONFIDENCE_ORDER[r["confidence"]], r["fund_key"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {path}")


def print_counts(profiles: list[FundProfile]) -> None:
    for field in COUNT_FIELDS:
        counts = Counter(getattr(p, field) for p in profiles)
        print(f"\n{field}:")
        for value, n in counts.most_common():
            print(f"  {value:<15} {n}")


def main() -> None:
    funds = read_funds(DB_PATH)
    profiles = load_or_classify(funds)
    export_review(funds, profiles, REVIEW_PATH)
    print_counts(profiles)


if __name__ == "__main__":
    main()
