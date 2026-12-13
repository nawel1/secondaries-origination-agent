"""Build data/portfolio.db from every quarterly report in data/raw/.

Run from the project root: python -m scripts.build_db
"""

import csv
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from src.checks import check_position, count_fund_rows, expected_as_of
from src.classify import CACHE_PATH as PROFILES_CACHE_PATH
from src.db import (
    create_schema,
    insert_allocation,
    insert_extraction_run,
    insert_fund_profile,
    insert_position,
    insert_rejected_row,
    insert_source_page,
    needs_review,
)
from src.extract import DEFAULT_MODEL, extract_page_with_usage, load_prompt, make_client
from src.ingest import read_pages
from src.profiles import apply_corrections, corrected_fields
from src.schemas import FundProfile, Position, ReportPage

RAW_DIR = Path("data/raw")
INTERIM_DIR = Path("data/interim")
DB_PATH = Path("data/portfolio.db")
PROMPT_PATH = Path("prompts/extract_v1.md")
ALLOCATION_PATH = Path("config/allocation.csv")
ALIASES_PATH = Path("config/fund_aliases.csv")
CORRECTIONS_PATH = Path("data/eval/fund_profiles_corrections.csv")


def cache_path(pdf_path: Path, prompt_path: Path, model: str) -> Path:
    return INTERIM_DIR / f"{pdf_path.stem}__{prompt_path.stem}__{model}.json"


def extract_report(pages: list[ReportPage], prompt: str, model: str) -> dict:
    """Call Claude on every page; return the cache content."""
    client = make_client()
    cached_pages = []
    for page in pages:
        positions, rejected, usage = extract_page_with_usage(page, client, prompt, model)
        cached_pages.append(
            {
                "page_number": page.page_number,
                "positions": [p.model_dump(mode="json") for p in positions],
                "rejected": rejected,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
            }
        )
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "model": model,
        "prompt_version": PROMPT_PATH.stem,
        "pages": cached_pages,
    }


def load_or_extract(pdf_path: Path, pages: list[ReportPage], model: str) -> tuple[dict, bool]:
    """Return (cache content, was_cached)."""
    path = cache_path(pdf_path, PROMPT_PATH, model)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8")), True
    cache = extract_report(pages, load_prompt(PROMPT_PATH), model)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return cache, False


def page_flags(page: ReportPage, rows_in_text: int, rows_extracted: int) -> list[str]:
    """Flags that apply to every position of a page."""
    flags = []
    if page.as_of != expected_as_of(page.source_file):
        flags.append("as_of_mismatch")
    if rows_in_text != rows_extracted:
        flags.append("row_count_mismatch")
    return flags


def load_report(conn: sqlite3.Connection, pdf_path: Path, model: str) -> None:
    pages = read_pages(pdf_path)
    cache, was_cached = load_or_extract(pdf_path, pages, model)
    cached_by_page = {c["page_number"]: c for c in cache["pages"]}
    n_positions = n_rejected = n_review = tokens_in = tokens_out = 0

    for page in pages:
        cached = cached_by_page[page.page_number]
        positions = [Position.model_validate(p) for p in cached["positions"]]
        rows_in_text = count_fund_rows(page)
        insert_source_page(conn, page, rows_in_text, len(positions))
        extra_flags = page_flags(page, rows_in_text, len(positions))
        for position in positions:
            flags = check_position(position) + extra_flags
            insert_position(conn, position, flags)
            n_review += needs_review(flags)
        for r in cached["rejected"]:
            insert_rejected_row(conn, page.source_file, page.page_number, r["row"], r["error"])
        n_positions += len(positions)
        n_rejected += len(cached["rejected"])
        tokens_in += cached["input_tokens"]
        tokens_out += cached["output_tokens"]

    insert_extraction_run(
        conn, pdf_path.name, cache["model"], cache["prompt_version"],
        tokens_in, tokens_out, cache["created_at"],
    )
    tokens = "cached" if was_cached else f"{tokens_in} in / {tokens_out} out tokens"
    print(
        f"{pdf_path.name}: {n_positions} positions, {n_rejected} rejected, "
        f"{n_review} to_review, {tokens}"
    )


def check_allocation_dates(pdf_paths: list[Path], csv_path: Path) -> None:
    """Raise ValueError if a report has no allocation row: the score would silently use an
    older one."""
    with csv_path.open(encoding="utf-8", newline="") as f:
        dates = {row["as_of"].strip() for row in csv.DictReader(f)}
    missing = [p.name for p in pdf_paths if expected_as_of(p.name).isoformat() not in dates]
    if missing:
        rows = ", ".join(f"{expected_as_of(name)} ({name})" for name in missing)
        raise ValueError(f"{csv_path}: no allocation row for {rows}. Add it, then run build_db.")


def load_allocation(conn: sqlite3.Connection, csv_path: Path) -> None:
    with csv_path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            insert_allocation(conn, {k.strip(): v.strip() for k, v in row.items()})


def apply_fund_aliases(conn: sqlite3.Connection, csv_path: Path) -> None:
    """Replace old fund keys (e.g. after a fund rename) with their alias target.

    Raises ValueError if a row does not have exactly 2 columns, or if a target
    fund_key is not in positions after aliasing.
    """
    with csv_path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    for line, row in enumerate(rows, 1):
        if len(row) != 2:
            raise ValueError(f"{csv_path} line {line}: expected 2 columns, got {len(row)}: {row}")
    targets = []
    for old, new in rows[1:]:
        old, new = old.strip(), new.strip()
        conn.execute("UPDATE positions SET fund_key = ? WHERE fund_key = ?", (new, old))
        targets.append(new)
    for new in targets:
        if not conn.execute("SELECT 1 FROM positions WHERE fund_key = ?", (new,)).fetchone():
            raise ValueError(f"{csv_path}: alias target {new!r} not found in positions")


def load_fund_profiles(
    conn: sqlite3.Connection, cache_path: Path, corrections_path: Path
) -> None:
    """Insert cached profiles with manual corrections applied."""
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    profiles = [FundProfile.model_validate(p) for p in cache["profiles"]]
    with corrections_path.open(encoding="utf-8", newline="") as f:
        corrections = list(csv.DictReader(f))
    n_corrected = 0
    for original, profile in zip(profiles, apply_corrections(profiles, corrections), strict=True):
        fields = corrected_fields(original, profile)
        insert_fund_profile(conn, profile, fields)
        n_corrected += bool(fields)
    print(f"fund_profiles: {len(profiles)} rows, {n_corrected} funds corrected")


def main() -> None:
    pdf_paths = sorted(RAW_DIR.glob("*.pdf"))
    check_allocation_dates(pdf_paths, ALLOCATION_PATH)  # before any API call or table drop
    conn = sqlite3.connect(DB_PATH)
    with conn:
        create_schema(conn)
        for pdf_path in pdf_paths:
            load_report(conn, pdf_path, DEFAULT_MODEL)
        apply_fund_aliases(conn, ALIASES_PATH)
        load_fund_profiles(conn, PROFILES_CACHE_PATH, CORRECTIONS_PATH)
        load_allocation(conn, ALLOCATION_PATH)
    conn.close()
    print(f"Database written to {DB_PATH}")


if __name__ == "__main__":
    main()
